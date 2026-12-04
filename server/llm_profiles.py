"""Perfis do painel, destinos aprovados e seleção durável da próxima sessão."""

import hashlib
import json
import logging
import os
import re
import tempfile
from dataclasses import asdict, dataclass, field, replace
from threading import Lock
from urllib.parse import urlsplit
from uuid import uuid4

from config import validate_url
from providers import PROVIDERS, ProviderConfig, tool_calling_capability
from tools.registry import ArgumentError, decode_json

logger = logging.getLogger(__name__)
MAX_BYTES = 256 * 1024
MAX_PROFILES = 20
LOCAL_PROVIDERS = {"ollama", "custom"}
FORM_FIELDS = {"id", "name", "provider", "destination", "model", "credential", "api_key", "tools_requested"}


class ProfileError(ValueError):
    def __init__(self, code, status=422):
        super().__init__(code)
        self.status = status


@dataclass(frozen=True)
class Destination:
    id: str
    url: str = field(repr=False)
    label: str
    environment: bool


@dataclass(frozen=True)
class LLMProfile:
    id: str
    name: str
    provider: str
    destination: str
    model: str
    credential: str
    api_key: str = field(repr=False)
    tools_requested: bool = False
    text_test: str = "untested"
    tools_test: str = "untested"

    @property
    def connection(self):
        return self.provider, self.destination, self.model, self.credential, self.api_key


@dataclass(frozen=True)
class Selection:
    profile: LLMProfile
    scope: str


@dataclass(frozen=True)
class Snapshot:
    revision: str = field(default_factory=lambda: uuid4().hex)
    profiles: tuple[LLMProfile, ...] = ()
    selected: Selection | None = None
    runtime: object = field(default=None, repr=False)


def identifier(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[a-f0-9]{32}", value))


def text_value(value, maximum, *, required=True):
    if not isinstance(value, str):
        raise ProfileError("llm_profile_fields_invalid")
    value = value.strip()
    if len(value) > maximum or required and not value or not all(char.isprintable() for char in value):
        raise ProfileError("llm_profile_fields_invalid")
    return value


def register_destination(destinations, provider, url, *, environment=False):
    try:
        parsed = urlsplit(validate_url(url, "LLM_PROFILE_ALLOWED_ENDPOINTS"))
        if provider != "webhook" and parsed.query:
            return
    except ValueError:
        return
    key = hashlib.sha256(f"{provider}\n{url}".encode()).hexdigest()[:32]
    if key in destinations[provider]:
        return
    source = "Configuração do servidor" if environment else f"Destino aprovado {len(destinations[provider]) + 1}"
    host = parsed.hostname
    port = f":{parsed.port}" if parsed.port else ""
    destinations[provider][key] = Destination(key, url, f"{source} · {host}{port}", environment)


class LLMProfiles:
    def __init__(self, data_dir):
        self.path = data_dir / "llm_profiles.local.json"
        self.destinations = {key: {} for key in PROVIDERS}
        for key, provider in PROVIDERS.items():
            register_destination(self.destinations, key, provider.base_url, environment=True)
        for entry in os.getenv("LLM_PROFILE_ALLOWED_ENDPOINTS", "").split(",")[:40]:
            provider, separator, url = entry.strip().partition("=")
            if separator and provider in {"ollama", "custom", "webhook"}:
                register_destination(self.destinations, provider, url.strip())
        self.current = Snapshot()
        self.base = None
        self.warning = ""
        self._load_error = False
        self._lock = Lock()
        self._build_runtime = None

    @property
    def runtime(self):
        return self.current.runtime

    def _destination(self, provider, key):
        destination = self.destinations.get(provider, {}).get(key)
        if destination is None:
            raise ProfileError("llm_profile_destination_blocked")
        return destination

    def provider_config(self, profile):
        destination = self._destination(profile.provider, profile.destination)
        environment = PROVIDERS[profile.provider]
        key = profile.api_key if profile.credential == "stored" else (
            environment.api_key if profile.credential == "environment" and destination.environment else "")
        if (profile.credential in {"environment", "stored"} and not key
                or profile.provider not in LOCAL_PROVIDERS and not key
                or key and not all(33 <= ord(char) <= 126 for char in key)):
            raise ProfileError("llm_profile_credential_required")
        return ProviderConfig(environment.name, destination.url, key, profile.model, environment.description,
                              profile.provider, profile.tools_requested and profile.tools_test == "ok")

    def _profile_from_form(self, document, previous):
        if not isinstance(document, dict) or set(document) != FORM_FIELDS:
            raise ProfileError("llm_profile_fields_invalid")
        name = text_value(document["name"], 60)
        provider = text_value(document["provider"], 16)
        destination = text_value(document["destination"], 32)
        model = "webhook" if provider == "webhook" else text_value(document["model"], 160)
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./:@+-]*", model):
            raise ProfileError("llm_profile_model_invalid")
        route = self._destination(provider, destination)
        credential = document["credential"]
        if (credential not in ("environment", "stored", "none")
                or type(document["tools_requested"]) is not bool):
            raise ProfileError("llm_profile_fields_invalid")
        if (credential == "environment" and not route.environment
                or credential == "none" and provider not in LOCAL_PROVIDERS):
            raise ProfileError("llm_profile_credential_required")
        key = text_value(document["api_key"], 1024, required=False)
        if credential == "stored":
            if not key and previous and previous.credential == "stored" and (
                    provider, destination) == (previous.provider, previous.destination):
                key = previous.api_key
            if not key or not all(33 <= ord(char) <= 126 for char in key):
                raise ProfileError("llm_profile_credential_required")
        else:
            key = ""
        profile = LLMProfile(previous.id if previous else uuid4().hex, name, provider,
                             destination, model, credential, key, document["tools_requested"])
        if previous and profile.connection == previous.connection:
            profile = replace(profile, text_test=previous.text_test, tools_test=previous.tools_test)
        return profile

    def _read_saved(self, row):
        profile = LLMProfile(**row)
        if (not identifier(profile.id) or not identifier(profile.destination)
                or profile.provider not in PROVIDERS or type(profile.tools_requested) is not bool
                or profile.credential not in ("stored", "environment", "none")):
            raise ProfileError("llm_profiles_storage_invalid")
        text_value(profile.name, 60)
        text_value(profile.model, 160)
        text_value(profile.api_key, 1024, required=False)
        if (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./:@+-]*", profile.model)
                or profile.provider == "webhook" and profile.model != "webhook"):
            raise ProfileError("llm_profiles_storage_invalid")
        for code in (profile.text_test, profile.tools_test):
            if not isinstance(code, str) or not re.fullmatch(r"[a-z0-9_]{1,64}", code):
                raise ProfileError("llm_profiles_storage_invalid")
        return profile

    def _prepare(self, selection):
        try:
            return self._build_runtime(self.provider_config(selection.profile), selection.scope)
        except ProfileError:
            raise
        except Exception:
            raise ProfileError("llm_profile_initialization_failed", 503) from None

    def load(self, base, build_runtime):
        with self._lock:
            self.base = base
            self._build_runtime = build_runtime
            self.current = Snapshot()
            self.warning = ""
            self._load_error = False
            try:
                with self.path.open("rb") as stream:
                    raw = stream.read(MAX_BYTES + 1)
                if len(raw) > MAX_BYTES:
                    raise ProfileError("llm_profiles_storage_invalid")
                document = decode_json(raw)
                rows = document["profiles"]
                if not isinstance(rows, list) or len(rows) > MAX_PROFILES:
                    raise ProfileError("llm_profiles_storage_invalid")
                profiles = tuple(self._read_saved(row) for row in rows)
                ids = {profile.id for profile in profiles}
                if len(ids) != len(profiles):
                    raise ProfileError("llm_profiles_storage_invalid")
                saved = document["selected"]
                selected = Selection(self._read_saved(saved["profile"]), saved["scope"]) if saved else None
                if selected and (selected.profile.id not in ids or not identifier(selected.scope)
                                 or selected.profile.text_test != "ok"):
                    raise ProfileError("llm_profiles_storage_invalid")
            except FileNotFoundError:
                return
            except (OSError, ArgumentError, ProfileError, TypeError, KeyError):
                self._load_error = True
                self.warning = "llm_profiles_storage_unavailable"
                logger.warning("Perfis de IA indisponíveis. Configuração base em uso.")
                return
            try:
                self.current = Snapshot(profiles=profiles, selected=selected,
                                        runtime=self._prepare(selected) if selected else None)
            except ProfileError as error:
                self.current = Snapshot(profiles=profiles, selected=selected)
                self.warning = str(error)
                logger.warning("Perfil selecionado indisponível. Configuração base em uso.")

    def public_profile(self, item):
        endpoint = self.destinations[item.provider].get(item.destination)
        return {"id": item.id, "name": item.name, "provider": item.provider, "model": item.model,
                "destination": item.destination, "destination_available": endpoint is not None,
                "credential": item.credential, "has_key": bool(item.api_key) if item.credential == "stored"
                else bool(item.credential == "environment" and endpoint and endpoint.environment
                          and PROVIDERS[item.provider].api_key),
                "tools_requested": item.tools_requested, "text_test": item.text_test,
                "tools_test": "unsupported" if item.provider == "webhook" else item.tools_test}

    def panel_data(self):
        snapshot = self.current
        effective = snapshot.runtime.llm.provider if snapshot.runtime else self.base
        tool_ready, tool_reason = tool_calling_capability(effective) if effective else (False, "server_starting")
        providers = [{"id": key, "name": provider.name, "model": provider.model,
                      "optional_credential": key in LOCAL_PROVIDERS,
                      "destinations": [{"id": item.id, "label": item.label,
                                        "environment_key": bool(item.environment and provider.api_key)}
                                       for item in self.destinations[key].values()]}
                     for key, provider in PROVIDERS.items()]
        return {"revision": snapshot.revision, "profiles": [self.public_profile(item) for item in snapshot.profiles],
                "selected": self.public_profile(snapshot.selected.profile) if snapshot.selected and snapshot.runtime else None,
                "saved_selection_id": snapshot.selected.profile.id if snapshot.selected else None,
                "selection_has_draft": bool(snapshot.selected and snapshot.selected.profile not in snapshot.profiles),
                "base": {"provider": self.base.name, "model": self.base.model} if self.base else None,
                "providers": providers, "max_profiles": MAX_PROFILES, "warning": self.warning or None,
                "tool_calling": {"available": tool_ready, "reason": tool_reason},
                "storage_locked": self._load_error}

    def _check(self, revision):
        if self._load_error:
            raise ProfileError("llm_profiles_storage_unavailable", 503)
        if revision != self.current.revision:
            raise ProfileError("llm_profiles_revision_conflict", 409)

    def _find(self, profile_id):
        for profile in self.current.profiles:
            if profile.id == profile_id:
                return profile
        raise ProfileError("llm_profile_not_found", 404)

    def _write(self, profiles, selected, runtime):
        payload = json.dumps({"profiles": [asdict(item) for item in profiles],
                              "selected": asdict(selected) if selected else None},
                             ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(payload) > MAX_BYTES:
            raise ProfileError("llm_profiles_size_limit", 413)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=self.path.parent, suffix=".local.tmp",
                                             mode="wb", delete=False) as stream:
                temporary = stream.name
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        finally:
            if temporary and os.path.exists(temporary):
                os.unlink(temporary)
        self.current = Snapshot(profiles=profiles, selected=selected, runtime=runtime)
        if not selected or runtime:
            self.warning = ""

    def save(self, revision, document):
        with self._lock:
            self._check(revision)
            if not isinstance(document, dict) or not isinstance(document.get("id"), str):
                raise ProfileError("llm_profile_fields_invalid")
            previous = self._find(document["id"]) if document["id"] else None
            snapshot = self.current
            if previous is None and len(snapshot.profiles) >= MAX_PROFILES:
                raise ProfileError("llm_profile_limit")
            profile = self._profile_from_form(document, previous)
            if previous:
                updated = tuple(profile if item is previous else item for item in snapshot.profiles)
            else:
                updated = (*snapshot.profiles, profile)
            self._write(updated, snapshot.selected, snapshot.runtime)

    def delete(self, revision, profile_id):
        with self._lock:
            self._check(revision)
            profile = self._find(profile_id)
            snapshot = self.current
            remaining = tuple(item for item in snapshot.profiles if item is not profile)
            if snapshot.selected and snapshot.selected.profile.id == profile_id:
                self._write(remaining, None, None)
            else:
                self._write(remaining, snapshot.selected, snapshot.runtime)

    def activate(self, revision, profile_id):
        with self._lock:
            self._check(revision)
            profile = self._find(profile_id)
            if profile.text_test != "ok":
                raise ProfileError("llm_profile_test_text_required", 409)
            active = Selection(profile, uuid4().hex)
            runtime = self._prepare(active)
            self._write(self.current.profiles, active, runtime)

    def restore(self, revision):
        with self._lock:
            self._check(revision)
            self._write(self.current.profiles, None, None)

    def probe_target(self, revision, profile_id):
        with self._lock:
            self._check(revision)
            return self.provider_config(self._find(profile_id))

    def save_probe(self, revision, profile_id, kind, result):
        with self._lock:
            self._check(revision)
            profile = self._find(profile_id)
            tested = replace(profile, **{"text_test" if kind == "text" else "tools_test": result})
            snapshot = self.current
            updated = tuple(tested if item is profile else item for item in snapshot.profiles)
            self._write(updated, snapshot.selected, snapshot.runtime)

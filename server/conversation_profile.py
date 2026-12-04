"""Personalidade e fatos cadastrados, com leitura imutável no turno."""

import json
import logging
import os
import re
import tempfile
import unicodedata
from dataclasses import asdict, dataclass, field
from threading import Lock
from uuid import uuid4

from tools.registry import ArgumentError, decode_json

logger = logging.getLogger(__name__)
MAX_PROFILE_BYTES = 512 * 1024
MAX_FACTS = 100
MAX_CONTEXT_BYTES = 2048
MAX_CONTEXT_FACTS = 4
EXACT_TAG_SCORE = 8
PERSONA_LIMITS = {"tone": 120, "behavior": 1000, "preferences": 600}
TOKEN_RX = re.compile(r"[a-z0-9]+")
FOLLOWUP_RX = re.compile(r"\b(?:ele|ela|dele|dela|deles|delas|disso|nisso)\b")
STOP_WORDS = frozenset("""
    agora ajuda ainda algum alguma alguem aqui assim ate bem boa bom cada caso como com consigo
    coisa coisas da das de do dos ela elas ele eles em entao era essa esse esta este estou
    eu fala fale faz fazer feito fica favorito favorita favoritos favoritas gosto idade isso isto ja
    juvenal la lhe mais mas me meu meus minha minhas muito na nao nas nem no nome nomes nos
    o os onde outra outro para pela pelo
    pode poderia por porque pra preciso qual quais quando quanto que quer quero saber sei sem
    sera ser seu seus sim sobre sua suas tambem tem tenho ter tipo toda todo um uma vai vamos voce voces
""".split())


class ProfileError(ValueError):
    pass


def folded(value):
    normalized = unicodedata.normalize("NFKD", value.casefold())
    return " ".join(TOKEN_RX.findall("".join(char for char in normalized
                                         if not unicodedata.combining(char))))


def terms(value):
    return {word for word in value.split() if len(word) >= 2 and word not in STOP_WORDS}


def field_text(value, limit, *, multiline=False, required=False):
    if not isinstance(value, str):
        raise ProfileError("profile_fields_invalid")
    value = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    if (len(value) > limit or required and not value or
            any(not char.isprintable() and not (multiline and char in "\n\t") for char in value)):
        raise ProfileError("profile_text_invalid")
    return value


@dataclass(frozen=True)
class Personality:
    tone: str = ""
    behavior: str = ""
    preferences: str = ""

    @classmethod
    def parse(cls, document):
        if not isinstance(document, dict) or set(document) != set(PERSONA_LIMITS):
            raise ProfileError("profile_fields_invalid")
        personality = cls(**{key: field_text(document[key], limit, multiline=key != "tone")
                             for key, limit in PERSONA_LIMITS.items()})
        if len(json.dumps(asdict(personality), ensure_ascii=False).encode("utf-8")) > 4096:
            raise ProfileError("profile_text_invalid")
        return personality

    def instructions(self):
        guidance = {label: value for label, value in
                    (("tom", self.tone), ("comportamento", self.behavior), ("preferências", self.preferences))
                    if value}
        if not guidance:
            return ""
        return ("\nAjustes de personalidade cadastrados pelo administrador. Use-os para adaptar o estilo "
                "e o comportamento na conversa. Preserve as regras de voz, veracidade, permissões, "
                "confirmações e validações de ferramentas do servidor.\n"
                + json.dumps(guidance, ensure_ascii=False))


@dataclass(frozen=True)
class Fact:
    key: str
    detail: str
    tags: tuple[str, ...]
    enabled: bool

    @classmethod
    def parse(cls, document):
        if (not isinstance(document, dict) or set(document) != {"key", "detail", "tags", "enabled"}
                or type(document["enabled"]) is not bool):
            raise ProfileError("profile_fields_invalid")
        key = field_text(document["key"], 80, required=True)
        detail = field_text(document["detail"], 400, multiline=True, required=True)
        raw_tags = document["tags"]
        if not isinstance(raw_tags, list) or len(raw_tags) > 6:
            raise ProfileError("profile_tags_invalid")
        tags = tuple(field_text(value, 32, required=True) for value in raw_tags)
        normalized_tags = {folded(value) for value in tags}
        if not folded(key):
            raise ProfileError("profile_text_invalid")
        if "" in normalized_tags or len(normalized_tags) != len(tags) or any("," in tag for tag in tags):
            raise ProfileError("profile_tags_invalid")
        return cls(key, detail, tags, document["enabled"])

    def score(self, phrase, words):
        key = folded(self.key)
        padded = f" {phrase} "
        if f" {key} " in padded and terms(key):
            return 12 + len(terms(key))
        tags = tuple(filter(terms, (folded(tag) for tag in self.tags)))
        if any(f" {tag} " in padded for tag in tags):
            return EXACT_TAG_SCORE
        matches = words & terms(" ".join((key, *tags)))
        if matches:
            return min(len(matches) + 3, EXACT_TAG_SCORE - 1)
        detail_matches = words & terms(folded(self.detail))
        return min(len(detail_matches) - 1, 3) if len(detail_matches) >= 2 else 0


@dataclass(frozen=True)
class Profile:
    revision: str = field(default_factory=lambda: uuid4().hex)
    personality: Personality = field(default_factory=Personality)
    facts: tuple[Fact, ...] = ()

    @classmethod
    def parse(cls, document):
        if not isinstance(document, dict) or set(document) != {"revision", "personality", "facts"}:
            raise ProfileError("profile_fields_invalid")
        revision = document["revision"]
        if not isinstance(revision, str) or not re.fullmatch(r"[a-f0-9]{32}", revision):
            raise ProfileError("profile_fields_invalid")
        personality = Personality.parse(document["personality"])
        raw_facts = document["facts"]
        if not isinstance(raw_facts, list) or len(raw_facts) > MAX_FACTS:
            raise ProfileError("profile_fact_limit")
        facts = tuple(Fact.parse(item) for item in raw_facts)
        keys = [folded(item.key) for item in facts]
        if len(set(keys)) != len(keys):
            raise ProfileError("profile_duplicate_key")
        return cls(revision, personality, facts)

    def relevant_facts(self, text, history):
        enabled = [fact for fact in self.facts if fact.enabled]
        if not enabled:
            return ""

        def rank(phrase):
            words = terms(phrase)
            ranked = [(fact.score(phrase, words), fact) for fact in enabled]
            return sorted(ranked, key=lambda item: item[0], reverse=True)

        query = folded(text)
        ranked = rank(query)
        if not ranked[0][0] and len(query.split()) <= 8 and FOLLOWUP_RX.search(query):
            previous = next((item["content"] for item in reversed(history[-8:])
                             if item["role"] == "user" and isinstance(item.get("content"), str)), "")
            if previous:
                ranked = rank(folded(previous))
        selected = []
        context = ""
        for score, fact in ranked[:MAX_CONTEXT_FACTS]:
            if not score:
                break
            entry = {"chave": fact.key, "detalhe": fact.detail}
            encoded = json.dumps([*selected, entry], ensure_ascii=False, separators=(",", ":"))
            if len(encoded.encode("utf-8")) <= MAX_CONTEXT_BYTES:
                selected.append(entry)
                context = encoded
        return context


class ConversationProfiles:
    def __init__(self, data_dir):
        self.path = data_dir / "conversation_profile.local.json"
        self.current = Profile()
        self.warning = ""
        self._lock = Lock()

    def load(self):
        with self._lock:
            try:
                with self.path.open("rb") as source:
                    raw = source.read(MAX_PROFILE_BYTES + 1)
                if len(raw) > MAX_PROFILE_BYTES:
                    raise ProfileError("profile_size_limit")
                self.current = Profile.parse(decode_json(raw))
            except FileNotFoundError:
                self.current = Profile()
            except (OSError, ProfileError, ArgumentError):
                self.current = Profile()
                self.warning = "profile_storage_unavailable"
                logger.warning("Perfil de conversa indisponível; usando o prompt base.")
                return
            self.warning = ""

    def save(self, document):
        proposed = Profile.parse(document)
        with self._lock:
            if self.warning:
                raise OSError("profile_storage_unavailable")
            if proposed.revision != self.current.revision:
                raise ProfileError("profile_revision_conflict")
            profile = Profile(uuid4().hex, proposed.personality, proposed.facts)
            payload = json.dumps(asdict(profile), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            if len(payload) > MAX_PROFILE_BYTES:
                raise ProfileError("profile_size_limit")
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
            self.current = profile
            return profile

    def panel_data(self, profile):
        persona = asdict(profile.personality)
        return {**asdict(profile), "source": "panel" if any(persona.values()) else "base",
                "max_facts": MAX_FACTS, "warning": self.warning or None}

    def remember(self, document):
        fact = Fact.parse(document)
        for _ in range(2):
            current = self.current
            if self.warning:
                raise OSError("profile_storage_unavailable")
            existing = next((item for item in current.facts if folded(item.key) == folded(fact.key)), None)
            if existing is not None:
                if existing.enabled and existing.detail == fact.detail:
                    return False
                raise ProfileError("profile_duplicate_key")
            proposed = {**asdict(current), "facts": [
                {**asdict(item), "tags": list(item.tags)} for item in (*current.facts, fact)]}
            try:
                self.save(proposed)
                return True
            except ProfileError as error:
                if str(error) != "profile_revision_conflict":
                    raise
        raise ProfileError("profile_revision_conflict")

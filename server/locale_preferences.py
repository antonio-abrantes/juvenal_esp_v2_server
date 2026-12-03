"""Localidade e relógio do servidor, com leitura imutável por sessão."""

import json
import logging
import os
import re
import tempfile
from dataclasses import dataclass
from datetime import datetime
from threading import Lock
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

logger = logging.getLogger(__name__)
FIELDS = {"city", "region", "country", "timezone"}
MAX_BYTES = 2048


class LocaleError(ValueError):
    pass


def checked_zone(key):
    if not re.fullmatch(r"[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+)*", key) or len(key) > 80:
        raise LocaleError("locale_timezone_invalid")
    try:
        return ZoneInfo(key)
    except ZoneInfoNotFoundError:
        try:
            ZoneInfo("UTC")
        except ZoneInfoNotFoundError:
            raise LocaleError("locale_timezone_data_missing") from None
        raise LocaleError("locale_timezone_invalid") from None


@dataclass(frozen=True)
class ServerLocale:
    city: str = ""
    region: str = ""
    country: str = ""
    timezone: str = ""
    zone: ZoneInfo | None = None
    source: str = "base"
    issue: str = ""

    @property
    def location(self):
        return ", ".join(value for value in (self.city, self.region, self.country) if value)

    def now(self):
        return datetime.now(self.zone) if self.zone else datetime.now().astimezone()

    @classmethod
    def base(cls):
        raw = os.getenv("WEATHER_DEFAULT_LOCATION", "").strip()
        if len(raw) > 120 or any(ord(char) < 32 for char in raw):
            raw = ""
        city, region, country = ([part.strip() for part in raw.split(",", 2)] + ["", ""])[:3]
        key = os.getenv("JUVENAL_TIMEZONE", "").strip() or os.getenv("TZ", "").strip()
        try:
            zone = checked_zone(key) if key else None
            return cls(city, region, country, key, zone)
        except LocaleError as error:
            logger.warning("Fuso base indisponível (%s); usando o relógio do sistema.", error)
            return cls(city, region, country, issue=str(error))

    @classmethod
    def from_document(cls, document):
        if not isinstance(document, dict) or set(document) != FIELDS:
            raise LocaleError("locale_fields_invalid")
        values = {}
        for field, limit in (("city", 64), ("region", 40), ("country", 40), ("timezone", 80)):
            value = document[field]
            if not isinstance(value, str) or len(value) > limit or any(not ch.isprintable() for ch in value):
                raise LocaleError("locale_fields_invalid")
            values[field] = value.strip()
        for field in ("city", "region", "country"):
            value = values[field]
            if value and (not any(ch.isalpha() for ch in value)
                          or not all(ch.isalnum() or ch in " -.'’()" for ch in value)):
                raise LocaleError("locale_place_invalid")
        country = values["country"]
        if re.fullmatch(r"[A-Za-z]{2}", country):
            country = country.upper()
        if not values["city"] and (values["region"] or country):
            raise LocaleError("locale_city_required")
        key = values["timezone"]
        return cls(values["city"], values["region"], country, key,
                   checked_zone(key) if key else None, "panel")

    def document(self):
        return {field: getattr(self, field) for field in sorted(FIELDS)}


class LocalePreferences:
    def __init__(self, data_dir):
        self.path = data_dir / "server_locale.json"
        self._base = ServerLocale.base()
        self.current = self._base
        self._write_lock = Lock()
        self.storage_error = ""

    def load(self):
        try:
            with self.path.open("rb") as stream:
                raw = stream.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise LocaleError("locale_fields_invalid")
            self.current = ServerLocale.from_document(json.loads(raw))
        except FileNotFoundError:
            pass
        except (OSError, ValueError, RecursionError) as error:
            self.storage_error = str(error) if isinstance(error, LocaleError) else "locale_storage_unavailable"
            logger.warning("Preferências de localização indisponíveis (%s); usando a configuração base.",
                           self.storage_error)

    def save(self, document):
        preference = ServerLocale.from_document(document)
        with self._write_lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = None
            try:
                with tempfile.NamedTemporaryFile(dir=self.path.parent, mode="w", encoding="utf-8",
                                                 delete=False) as stream:
                    temporary = stream.name
                    json.dump(preference.document(), stream, ensure_ascii=False)
                os.replace(temporary, self.path)
            finally:
                if temporary and os.path.exists(temporary):
                    os.unlink(temporary)
            self.current = preference
            self.storage_error = ""
            return preference

    def reset(self):
        with self._write_lock:
            self.path.unlink(missing_ok=True)
            self.current = self._base
            self.storage_error = ""
            return self.current

    def panel_data(self, preference):
        now = preference.now()
        return {**preference.document(), "source": preference.source,
                "time": now.isoformat(timespec="seconds"),
                "timezone_label": preference.timezone or now.tzname(),
                "warning": self.storage_error or preference.issue or None}

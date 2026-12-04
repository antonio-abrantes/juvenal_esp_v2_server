"""Preferência de retenção. O conteúdo da conversa permanece em RAM."""

import json
import logging
import os
import tempfile
from pathlib import Path
from threading import Lock

from config import MAX_CONTEXT_TTL_SECONDS

logger = logging.getLogger(__name__)
MIN_SECONDS = 60
MAX_FILE_BYTES = 256


class ContextPreferences:
    def __init__(self, data_dir, base_seconds):
        self.path = data_dir / "context_preferences.json"
        self.base_seconds = base_seconds
        self.saved_seconds = None
        self.warning = None
        self._lock = Lock()

    @staticmethod
    def _duration(value):
        if type(value) is not int or not MIN_SECONDS <= value <= MAX_CONTEXT_TTL_SECONDS:
            raise ValueError("context_retention_invalid")
        return value

    def load(self):
        try:
            with self.path.open("rb") as stream:
                raw = stream.read(MAX_FILE_BYTES + 1)
            if len(raw) > MAX_FILE_BYTES:
                raise ValueError()
            data = json.loads(raw)
            if type(data) is not dict or set(data) != {"ttl_seconds"}:
                raise ValueError()
            self.saved_seconds = self._duration(data["ttl_seconds"])
        except FileNotFoundError:
            pass
        except (OSError, ValueError, RecursionError):
            self.saved_seconds = None
            self.warning = "context_storage_unavailable"
            logger.warning("Retenção de contexto indisponível. Usando o padrão do servidor.")

    def save(self, value):
        with self._lock:
            if value is None:
                self.path.unlink(missing_ok=True)
            else:
                value = self._duration(value)
                self.path.parent.mkdir(parents=True, exist_ok=True)
                temporary = None
                try:
                    with tempfile.NamedTemporaryFile(dir=self.path.parent, mode="w", encoding="utf-8",
                                                     delete=False) as stream:
                        temporary = stream.name
                        json.dump({"ttl_seconds": value}, stream)
                    os.replace(temporary, self.path)
                finally:
                    if temporary is not None:
                        Path(temporary).unlink(missing_ok=True)
            self.saved_seconds = value
            self.warning = None

    def effective(self, automation_available):
        saved = self.saved_seconds
        return saved if automation_available and saved is not None else self.base_seconds

    def panel_data(self, automation_available):
        with self._lock:
            return {"base_seconds": self.base_seconds, "saved_seconds": self.saved_seconds,
                    "effective_seconds": self.effective(automation_available),
                    "automation_available": automation_available, "warning": self.warning,
                    "min_seconds": MIN_SECONDS, "max_seconds": MAX_CONTEXT_TTL_SECONDS}

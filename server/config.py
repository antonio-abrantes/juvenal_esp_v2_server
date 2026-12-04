"""Configuração única, carregada antes dos módulos que usam o ambiente."""

import logging
import math
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MAX_CONTEXT_TTL_SECONDS = 7 * 24 * 60 * 60
ENV_FILE = Path(os.getenv("JUVENAL_ENV_FILE", str(PROJECT_ROOT / ".env"))).expanduser()
if not ENV_FILE.is_absolute():
    ENV_FILE = PROJECT_ROOT / ENV_FILE
load_dotenv(ENV_FILE, override=False)


def flag(name: str, default: bool = False) -> bool:
    value = os.getenv(name, str(default)).strip().lower()
    if value not in {"true", "false", "1", "0", "yes", "no"}:
        raise ValueError(f"{name}: use true ou false")
    return value in {"true", "1", "yes"}


def number(name: str, default: float, maximum: float, minimum: float = 0.001) -> float:
    try:
        value = float(os.getenv(name, str(default)))
    except ValueError:
        raise ValueError(f"{name}: número inválido") from None
    if not math.isfinite(value) or not minimum <= value <= maximum:
        raise ValueError(f"{name}: valor fora dos limites")
    return value


def integer(name: str, default: int, maximum: int, minimum: int = 1) -> int:
    value = number(name, default, maximum, minimum)
    if value != int(value):
        raise ValueError(f"{name}: inteiro obrigatório")
    return int(value)


def local_device(name: str):
    value = os.getenv(name, "").strip()
    return int(value) if value.isdigit() else None


def whisper_options():
    return {"model_size": os.getenv("WHISPER_MODEL_SIZE", "base"),
            "language": os.getenv("WHISPER_LANGUAGE", "pt"),
            "device": os.getenv("WHISPER_DEVICE", "cpu"),
            "compute_type": os.getenv("WHISPER_COMPUTE_TYPE", "int8")}


def asr_backend():
    return os.getenv("ASR_BACKEND", "whisper").strip().lower()


def parakeet_model():
    return os.getenv("PARAKEET_MODEL", "alefiury/parakeet-tdt-v3-ptBR-30s-onnx").strip()


def tts_selection():
    return os.getenv("TTS_BACKEND", "piper"), os.getenv("PIPER_MODEL", "pt_PT-tugao-medium")


def tts_options():
    backend, model = tts_selection()
    return {"backend": backend, "model_name": model,
            "models_dir": str(PROJECT_ROOT / "models"),
            "length_scale": number("PIPER_LENGTH_SCALE", 1, 10),
            "volume": number("PIPER_VOLUME", 1, 10, 0),
            "use_cuda": flag("PIPER_USE_CUDA", False),
            "output_device": local_device("AUDIO_OUTPUT_DEVICE")}


def project_path(value: str) -> Path:
    path = Path(value).expanduser()
    # Caminho legado ../models era relativo a server/, não à raiz do projeto.
    if value.replace("\\", "/").startswith("../models/"):
        path = Path(value.replace("\\", "/")[3:])
    return path.resolve() if path.is_absolute() else (PROJECT_ROOT / path).resolve()


def validate_url(value: str, name: str) -> str:
    try:
        parsed = urlsplit(value)
        valid = (parsed.scheme in {"http", "https"} and parsed.hostname
                 and not parsed.username and not parsed.password and not parsed.fragment
                 and not any(ord(c) <= 32 for c in value))
        parsed.port
    except ValueError:
        valid = False
    if not valid:
        raise ValueError(f"{name}: URL HTTP(S) inválida")
    return value


@dataclass(frozen=True)
class Settings:
    output_mode: str
    legacy_endpoint: bool
    endpoint_url: str
    endpoint_format: str
    endpoint_key: str
    endpoint_auth_header: str
    endpoint_auth_prefix: str
    endpoint_timeout: float
    endpoint_statuses: tuple[int, ...]
    endpoint_log_response: bool
    log_transcripts: bool
    local_voice_enabled: bool
    stt_enabled: bool
    data_dir: Path
    prompt_path: Path
    wake_model: Path
    history_messages: int
    history_bytes: int
    context_ttl: float
    max_contexts: int
    text_bytes: int
    token_queue_bytes: int
    llm_timeout: float
    interaction_timeout: float
    delivery_timeout: float
    conversation_timeout: float
    conversation_idle_timeout: float
    voice_opening_filter: bool
    esp_silence_timeout: float
    idle_enabled: bool
    idle_message: str
    panel_username: str
    panel_password: str
    esp_token: str
    esp_device_id: str
    host: str
    port: int

    @classmethod
    def from_environment(cls):
        mode = os.getenv("AUDIO_OUTPUT_MODE", "").strip().lower()
        legacy_url = os.getenv("TTS_HA_WEBHOOK_URL", "").strip()
        legacy = not mode and bool(legacy_url)
        mode = mode or "local"
        if mode not in {"local", "endpoint", "esp32"}:
            raise ValueError("AUDIO_OUTPUT_MODE: use local, endpoint ou esp32")
        url = os.getenv("AUDIO_TEXT_ENDPOINT_URL", "").strip()
        if legacy:
            url = legacy_url
        endpoint_active = mode == "endpoint" or legacy
        if endpoint_active:
            validate_url(url, "AUDIO_TEXT_ENDPOINT_URL")
        fmt = os.getenv("AUDIO_TEXT_ENDPOINT_FORMAT", "json").strip().lower() if endpoint_active else "json"
        if fmt not in {"json", "text"}:
            raise ValueError("AUDIO_TEXT_ENDPOINT_FORMAT: use json ou text")
        key = os.getenv("AUDIO_TEXT_ENDPOINT_API_KEY", "") if endpoint_active else ""
        header = os.getenv("AUDIO_TEXT_ENDPOINT_AUTH_HEADER", "").strip() if endpoint_active else ""
        prefix = os.getenv("AUDIO_TEXT_ENDPOINT_AUTH_PREFIX", "") if endpoint_active else ""
        if (header and not re.fullmatch(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+", header)
                or any(c in key + prefix for c in "\r\n")):
            raise ValueError("Autenticação do endpoint inválida")
        if key and not header:
            raise ValueError("Defina AUDIO_TEXT_ENDPOINT_AUTH_HEADER ao fornecer API Key")
        if header.lower() in {"content-type", "content-length", "host", "transfer-encoding"}:
            raise ValueError("Header reservado não pode autenticar o endpoint")
        try:
            statuses = tuple(int(s.strip()) for s in (os.getenv(
                "AUDIO_TEXT_ENDPOINT_SUCCESS_STATUSES", "200,201,202")
                if endpoint_active else "200,201,202").split(","))
        except ValueError:
            raise ValueError("AUDIO_TEXT_ENDPOINT_SUCCESS_STATUSES inválido") from None
        if not statuses or any(s < 200 or s >= 300 for s in statuses):
            raise ValueError("Status de aceite do endpoint deve ser 2xx")
        username = os.getenv("PANEL_USERNAME", "")
        password = os.getenv("PANEL_PASSWORD", "")
        if bool(username) != bool(password):
            raise ValueError("PANEL_USERNAME e PANEL_PASSWORD devem ser definidos juntos")
        try:
            voice_opening_filter = flag("VOICE_OPENING_FILTER_ENABLED", True)
        except ValueError:
            voice_opening_filter = False
            logging.getLogger(__name__).warning("VOICE_OPENING_FILTER_ENABLED inválido; filtro inicial desativado.")
        return cls(
            output_mode=mode, legacy_endpoint=legacy, endpoint_url=url,
            endpoint_format=fmt, endpoint_key=key, endpoint_auth_header=header,
            endpoint_auth_prefix=prefix,
            endpoint_timeout=number("AUDIO_TEXT_ENDPOINT_TIMEOUT_SECONDS", 10, 60) if endpoint_active else 10,
            endpoint_statuses=statuses,
            endpoint_log_response=flag("AUDIO_TEXT_ENDPOINT_LOG_RESPONSE", False),
            log_transcripts=flag("LOG_TRANSCRIPTS", False),
            local_voice_enabled=flag("LOCAL_VOICE_ENABLED", True),
            stt_enabled=flag("STT_ENABLED", True),
            data_dir=project_path(os.getenv("JUVENAL_DATA_DIR", "data")),
            prompt_path=project_path(os.getenv("SYSTEM_PROMPT_PATH", "configs/system_prompt.md")),
            wake_model=project_path(os.getenv("WAKE_WORD_MODEL", "models/juvehnal.tflite")),
            history_messages=integer("CONTEXT_MAX_MESSAGES", 20, 100, 2),
            history_bytes=integer("CONTEXT_MAX_BYTES", 65536, 1048576, 1024),
            context_ttl=number("CONTEXT_TTL_SECONDS", 1800, MAX_CONTEXT_TTL_SECONDS),
            max_contexts=integer("CONTEXT_MAX_COUNT", 8, 64),
            text_bytes=integer("RESPONSE_MAX_BYTES", 32768, 131072, 256),
            token_queue_bytes=integer("TOKEN_QUEUE_MAX_BYTES", 65536, 262144, 1024),
            llm_timeout=number("LLM_TIMEOUT_SECONDS", 60, 120),
            interaction_timeout=number("INTERACTION_TIMEOUT_SECONDS", 180, 600),
            delivery_timeout=number("DELIVERY_TIMEOUT_SECONDS", 60, 120),
            conversation_timeout=number("CONVERSATION_TIMEOUT", 15, 120),
            conversation_idle_timeout=number("CONVERSATION_IDLE_TIMEOUT_SECONDS", 10, 3600, .1),
            voice_opening_filter=voice_opening_filter,
            esp_silence_timeout=number("ESP_SILENCE_TIMEOUT", 1.8, 10),
            idle_enabled=flag("IDLE_MESSAGE_ENABLED", True),
            idle_message=os.getenv("IDLE_MESSAGE", "Estou voltando ao modo de espera. Me chame quando precisar!"),
            panel_username=username, panel_password=password,
            esp_token=os.getenv("ESP_DEVICE_TOKEN", ""),
            esp_device_id=os.getenv("ESP_DEVICE_ID", "juvenal"),
            host=os.getenv("JUVENAL_HOST", "0.0.0.0"),
            port=integer("JUVENAL_PORT", 8000, 65535),
        )


settings = Settings.from_environment()


@dataclass(frozen=True)
class ToolSettings:
    enabled: bool = False
    provider_confirmed: bool = False
    provider: str = ""
    model: str = ""
    adapter: str = "openai-chat-completions"
    timeout: float = 15
    confirmation_ttl: float = 60
    max_rounds: int = 3
    max_calls: int = 4
    catalog_bytes: int = 262144
    catalog_entries: int = 200
    error: str = ""

    @classmethod
    def from_environment(cls):
        try:
            return cls(
                enabled=flag("TOOLS_ENABLED"),
                provider_confirmed=flag("LLM_TOOL_CALLING_CONFIRMED"),
                provider=os.getenv("LLM_TOOL_CALLING_PROVIDER", "").strip().lower(),
                model=os.getenv("LLM_TOOL_CALLING_MODEL", "").strip(),
                adapter=os.getenv("LLM_TOOL_CALLING_ADAPTER", "openai-chat-completions").strip(),
                timeout=number("TOOL_TIMEOUT_SECONDS", 15, 15),
                confirmation_ttl=number("TOOL_CONFIRMATION_TTL_SECONDS", 60, 300),
                max_rounds=integer("TOOL_MAX_ROUNDS", 3, 3),
                max_calls=integer("TOOL_MAX_CALLS", 4, 4),
                catalog_bytes=integer("AUTOMATION_CATALOG_MAX_BYTES", 262144, 262144, 1024),
                catalog_entries=integer("AUTOMATION_CATALOG_MAX_ENTRIES", 200, 200))
        except ValueError:
            # Configuração de tools inválida desabilita ações, sem derrubar a conversa.
            return cls(error="tool_configuration_invalid")


tool_settings = ToolSettings.from_environment()


@dataclass(frozen=True)
class HomeAssistantSettings:
    enabled: bool = True
    mode: str = "api"
    api_endpoint: str = ""
    api_token: str = field(default="", repr=False)
    agent_id: str = "conversation.extended_openai_conversation_2"
    text_endpoint: str = ""
    text_field: str = "mensagem"
    text_key: str = field(default="", repr=False)
    text_auth_header: str = ""
    text_auth_prefix: str = ""
    timeout: float = 30
    log_content: bool = False
    require_catalog: bool = False
    error: str = ""

    @classmethod
    def from_environment(cls):
        enabled = True
        mode = "api"
        try:
            enabled = flag("HASS_ENABLED", True)
            mode = os.getenv("HASS_MODE", "api").strip().lower()
            if mode not in {"api", "text_endpoint"}:
                raise ValueError()
            api = os.getenv("HASS_API_ENDPOINT", "").strip().rstrip("/")
            token = os.getenv("HASS_API_TOKEN", "").strip()
            agent = os.getenv("HASS_AGENT_ID", "conversation.extended_openai_conversation_2").strip()
            url = os.getenv("HASS_TEXT_ENDPOINT_URL", "").strip()
            field = os.getenv("HASS_TEXT_ENDPOINT_FIELD", "mensagem").strip()
            key = os.getenv("HASS_TEXT_ENDPOINT_API_KEY", "")
            header = os.getenv("HASS_TEXT_ENDPOINT_AUTH_HEADER", "").strip()
            prefix = os.getenv("HASS_TEXT_ENDPOINT_AUTH_PREFIX", "")
            if enabled and mode == "api":
                if api:
                    validate_url(api, "HASS_API_ENDPOINT")
                    # Aceitar raiz ou rota completa; nunca duplicar o sufixo.
                    parsed = urlsplit(api)
                    if parsed.path not in {"", "/api/conversation/process"} or parsed.query or parsed.fragment:
                        raise ValueError()
                if (any(c in token for c in "\r\n") or not re.fullmatch(
                        r"conversation\.[A-Za-z0-9_]{1,128}", agent)):
                    raise ValueError()
            if enabled and mode == "text_endpoint":
                if url:
                    validate_url(url, "HASS_TEXT_ENDPOINT_URL")
                if (not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", field)
                        or header and not re.fullmatch(r"[!#$%&'*+.^_\x60|~0-9A-Za-z-]+", header)
                        or any(c in key + prefix for c in "\r\n") or key and not header
                        or header.lower() in {"host", "content-type", "content-length", "transfer-encoding"}):
                    raise ValueError()
            return cls(enabled, mode, api, token, agent, url, field, key, header, prefix,
                       number("HASS_REQUEST_TIMEOUT_SECONDS", 30, 120, .1),
                       flag("HASS_LOG_CONTENT", False),
                       flag("HASS_REQUIRE_CATALOG", False))
        except ValueError:
            return cls(enabled=enabled, mode=mode, error="hass_configuration_invalid")

    def availability(self):
        if not self.enabled:
            return False, "hass_disabled"
        if self.error:
            return False, self.error
        if self.mode == "api" and not (self.api_endpoint and self.api_token):
            return False, "hass_api_configuration_missing"
        if self.mode == "text_endpoint" and not self.text_endpoint:
            return False, "hass_text_endpoint_missing"
        return True, ""

    @property
    def conversation_url(self):
        suffix = "/api/conversation/process"
        return self.api_endpoint if self.api_endpoint.endswith(suffix) else self.api_endpoint + suffix


hass_settings = HomeAssistantSettings.from_environment()


@dataclass(frozen=True)
class ESPSettings:
    legacy_enabled: bool
    vad_start_rms: int
    vad_end_rms: int
    silence_seconds: float
    max_input_seconds: float
    playback_seconds: float
    handshake_seconds: float

    @classmethod
    def from_environment(cls):
        start = integer("ESP_VAD_START_RMS", 300, 32767)
        end = integer("ESP_VAD_END_RMS", 100, 32767, 0)
        if end > start:
            raise ValueError("ESP_VAD_END_RMS deve ser menor que ESP_VAD_START_RMS")
        return cls(
            legacy_enabled=flag("ESP_LEGACY_ENABLED", False),
            vad_start_rms=start, vad_end_rms=end,
            silence_seconds=number("ESP_VAD_SILENCE_SECONDS", 1.8, 5),
            max_input_seconds=number("ESP_MAX_INPUT_SECONDS", 30, 30),
            playback_seconds=number("ESP_MAX_PLAYBACK_SECONDS", 60, 60),
            handshake_seconds=number("ESP_HANDSHAKE_SECONDS", 5, 10))


esp_settings = ESPSettings.from_environment()


@dataclass(frozen=True)
class EventsSettings:
    """Recepção de eventos opcional; configuração inválida não derruba a conversa."""

    enabled: bool = False
    api_key: str = field(default="", repr=False)
    device_id: str = ""
    humanize_default: bool = True
    ttl_seconds: int = 300
    queue_max: int = 100
    retention_days: int = 7
    actions_enabled: bool = False
    log_content: bool = False
    error: str = ""

    @classmethod
    def from_environment(cls):
        enabled = False
        try:
            enabled = flag("EVENTS_ENABLED", False)
            # Módulo desligado não depende de seus campos opcionais.
            if not enabled:
                return cls()
            key = os.getenv("EVENTS_API_KEY", "")
            if len(key) > 1024 or any(not 33 <= ord(char) <= 126 for char in key):
                raise ValueError("events_api_key_invalid")
            device = os.getenv("EVENTS_DEFAULT_DEVICE_ID", "").strip() or settings.esp_device_id
            if (not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", device)
                    or device != settings.esp_device_id):
                raise ValueError("events_device_invalid")
            return cls(
                enabled=True, api_key=key, device_id=device,
                humanize_default=flag("EVENTS_HUMANIZE_DEFAULT", True),
                ttl_seconds=integer("EVENTS_DEFAULT_TTL_SECONDS", 300, 86400),
                queue_max=integer("EVENTS_QUEUE_MAX", 100, 1000),
                retention_days=integer("EVENTS_RETENTION_DAYS", 7, 30),
                actions_enabled=flag("EVENTS_ACTIONS_ENABLED", False),
                log_content=flag("EVENTS_LOG_CONTENT", False))
        except (ValueError, TypeError):
            return cls(enabled=enabled, error="events_configuration_invalid")


events_settings = EventsSettings.from_environment()

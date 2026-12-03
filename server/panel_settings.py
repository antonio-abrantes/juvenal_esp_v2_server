"""Visão administrativa dos valores configurados e capacidades observadas."""

import re

from config import asr_backend, hass_settings, parakeet_model, settings, tts_selection, whisper_options
from diagnostics import redact_text


def model_label(value):
    value = value.strip().replace("\\", "/")
    if "://" in value:
        return ""
    if value.startswith(("/", ".")) or value.count("/") > 1 or re.match(r"^[A-Za-z]:/", value):
        value = value.rsplit("/", 1)[-1]
    value, _ = redact_text(value, limit=120)
    return " ".join(value.split())


def setting(key, value, status, *, source="base", reason=""):
    reason = reason if reason and re.fullmatch(r"[a-z][a-z0-9_]{0,79}", reason) else ""
    return {"key": key, "value": value, "status": status, "source": source, "reason": reason}


def availability(enabled, available):
    if not enabled:
        return "disabled"
    return "ready" if available else "unavailable"


async def effective_settings(engine, transcriber, states):
    runtime = engine.selected_runtime if engine else None
    provider = runtime.llm.provider if runtime else None
    llm_source = "panel" if runtime and runtime.scope != "base" else "base"
    backend = asr_backend()
    models = {"whisper": whisper_options()["model_size"], "parakeet": parakeet_model()}
    asr_model = models.get(backend, "")
    if transcriber is not None:
        backend, asr_model = transcriber.diagnostics.backend, transcriber.diagnostics.model
    asr_name = {"whisper": "Whisper", "parakeet": "Parakeet"}.get(backend, "")
    tts_backend, tts_model = tts_selection()
    tts_name = {"piper": "Piper", "pyttsx3": "Voz do sistema"}.get(tts_backend, "")
    tts_loaded = states["tts"]
    tts_enabled = (settings.output_mode in {"local", "esp32"} or tts_loaded or
                   states["event_tts_enabled"] or states["ha_tts_enabled"])
    hass = (await runtime.tools.hass.capability() if runtime else
            {"available": False, "reason": "server_starting"})
    events = states["events"]
    event_status = availability(events["enabled"], events["available"])
    output_value = {"local": "Áudio no servidor", "esp32": "Áudio no ESP32",
                    "endpoint": "Endpoint de texto"}[settings.output_mode]
    if settings.legacy_endpoint:
        output_value = "Modo legado (ESP por endpoint, demais entradas locais)"
    output_ready = settings.output_mode == "endpoint" or states["output_tts"]
    return [
        setting("llm", " · ".join(filter(None, (provider.name, model_label(provider.model)))) if provider else "",
                "configured" if provider else "unavailable", source=llm_source),
        setting("asr", " · ".join(filter(None, (asr_name, model_label(asr_model)))),
                availability(settings.stt_enabled, transcriber is not None)),
        setting("tts", " · ".join(filter(None, (tts_name, model_label(tts_model) if tts_backend == "piper" else ""))),
                availability(tts_enabled, tts_loaded)),
        setting("output", output_value, availability(True, output_ready)),
        setting("home_assistant", {"api": "API direta", "text_endpoint": "Endpoint de texto"}.get(hass_settings.mode, ""),
                availability(hass_settings.enabled, hass["available"]), source=llm_source, reason=hass["reason"]),
        setting("events", "", event_status, reason=events["reason"]),
        setting("event_actions", "", availability(events["enabled"] and states["event_actions_enabled"],
                                                   events["actions_available"]), reason=events["actions_reason"]),
        setting("event_delivery", "", availability(events["enabled"], events["delivery_available"]),
                reason=events["delivery_reason"]),
        setting("esp_control", "", "online" if states["esp_control"] else "unobserved", source="device"),
        setting("esp_voice", "", "online" if states["esp_voice"] else "unobserved", source="device"),
    ]

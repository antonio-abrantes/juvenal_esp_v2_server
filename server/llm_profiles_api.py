"""Administração autenticada e sondagens sintéticas dos perfis de IA."""

import asyncio
import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.requests import ClientDisconnect

from config import flag
from llm_client import LLMClient, LLMError
from llm_profiles import ProfileError
from panel_auth import panel_write_allowed
from runtime import SingleWorker
from tools.registry import ArgumentError, decode_json

logger = logging.getLogger(__name__)

PROBE_TOOL = {
    "type": "function", "function": {
        "name": "juvenal_probe",
        "description": "Verificação sintética de formato, sem executar nenhuma ação.",
        "parameters": {
            "type": "object", "properties": {"check": {"type": "string", "enum": ["ok"]}},
            "required": ["check"], "additionalProperties": False,
        },
    },
}


async def probe_provider(provider, kind, worker):
    if kind == "tools" and provider.provider_id == "webhook":
        return "unsupported"
    client = LLMClient(provider=provider)
    client.worker = worker
    reply = {}
    schemas = (PROBE_TOOL,) if kind == "tools" else ()
    text = ("Chame exatamente a função juvenal_probe com o argumento check igual a ok."
            if kind == "tools" else "Responda: Juvenal OK.")
    stream = client.chat(text, timeout=12, tool_schemas=schemas, reply=reply,
                         system_prompt="Verificação técnica de um provedor. Siga o pedido sintético.")
    try:
        async for _ in stream:
            pass
    except LLMError as error:
        return str(error)
    finally:
        await stream.aclose()
    if kind == "text":
        return "ok" if reply.get("content", "").strip() else "probe_unexpected_response"
    calls = reply.get("tool_calls", [])
    return ("ok" if len(calls) == 1 and calls[0].name == "juvenal_probe"
            and calls[0].arguments == {"check": "ok"} else "probe_unexpected_tool")


def create_llm_profiles_router(profiles, authenticated, has_credentials, session_status):
    router = APIRouter(prefix="/api/panel/llm-profiles")
    probe_lock = asyncio.Lock()
    probe_worker = SingleWorker()
    try:
        require_https = flag("LLM_PROFILES_REQUIRE_HTTPS", False)
    except ValueError:
        require_https = True
        logger.warning("LLM_PROFILES_REQUIRE_HTTPS inválida. Administração de perfis exige HTTPS.")

    def reply(data, status=200, headers=None):
        return JSONResponse(data, status_code=status,
                            headers={"Cache-Control": "no-store", **(headers or {})})

    def transport_allowed(request):
        return not require_https or request.url.scheme == "https"

    def denial(request, write=False):
        if not has_credentials():
            return reply({"error": "panel_credentials_required"}, 503)
        if not authenticated(request.headers):
            return reply({"error": "panel_unauthorized"}, 401,
                         {"WWW-Authenticate": 'Basic realm="Juvenal"'})
        if write and not transport_allowed(request):
            return reply({"error": "llm_profiles_https_required"}, 403)
        if write and not panel_write_allowed(request, "x-juvenal-llm-profiles"):
            return reply({"error": "panel_origin_rejected"}, 403)
        return None

    def panel_data(request):
        return {**profiles.panel_data(), **session_status(), "writable": transport_allowed(request)}

    async def change(request, operation, *args):
        try:
            await asyncio.to_thread(operation, *args)
        except ProfileError as error:
            return reply({"error": str(error)}, error.status)
        except OSError:
            return reply({"error": "llm_profiles_storage_unavailable"}, 503)
        return reply(panel_data(request))

    @router.get("")
    async def read_profiles(request: Request):
        blocked = denial(request)
        return blocked if blocked is not None else reply(panel_data(request))

    @router.put("")
    async def save_profile(request: Request):
        blocked = denial(request, write=True)
        if blocked is not None:
            return blocked
        if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
            return reply({"error": "llm_profile_json_required"}, 415)
        body = bytearray()
        try:
            async with asyncio.timeout(5):
                async for chunk in request.stream():
                    if len(body) + len(chunk) > 8192:
                        return reply({"error": "llm_profiles_size_limit"}, 413)
                    body.extend(chunk)
            data = decode_json(body)
        except ArgumentError:
            return reply({"error": "llm_profile_fields_invalid"}, 422)
        except TimeoutError:
            return reply({"error": "llm_profile_body_timeout"}, 408)
        except ClientDisconnect:
            return reply({"error": "llm_profile_client_disconnected"}, 400)
        if not isinstance(data, dict) or set(data) != {"revision", "profile"}:
            return reply({"error": "llm_profile_fields_invalid"}, 422)
        return await change(request, profiles.save, data["revision"], data["profile"])

    @router.post("/restore")
    async def restore(request: Request):
        blocked = denial(request, write=True)
        if blocked is not None:
            return blocked
        return await change(request, profiles.restore, request.query_params.get("revision"))

    @router.post("/{profile_id}/activate")
    async def activate(profile_id: str, request: Request):
        blocked = denial(request, write=True)
        if blocked is not None:
            return blocked
        return await change(request, profiles.activate, request.query_params.get("revision"), profile_id)

    @router.delete("/{profile_id}")
    async def delete(profile_id: str, request: Request):
        blocked = denial(request, write=True)
        if blocked is not None:
            return blocked
        return await change(request, profiles.delete, request.query_params.get("revision"), profile_id)

    @router.post("/{profile_id}/probe/{kind}")
    async def probe(profile_id: str, kind: str, request: Request):
        blocked = denial(request, write=True)
        if blocked is not None:
            return blocked
        if kind not in {"text", "tools"}:
            return reply({"error": "llm_profile_probe_invalid"}, 422)
        if probe_lock.locked() or probe_worker.busy:
            return reply({"error": "llm_profile_probe_busy"}, 409)
        revision = request.query_params.get("revision")
        async with probe_lock:
            try:
                target = await asyncio.to_thread(profiles.probe_target, revision, profile_id)
            except ProfileError as error:
                return reply({"error": str(error)}, error.status)
            try:
                outcome = await probe_provider(target, kind, probe_worker)
            except Exception:
                outcome = "probe_initialization_failed"
            return await change(request, profiles.save_probe, revision, profile_id, kind, outcome)

    return router

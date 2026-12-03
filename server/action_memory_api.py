"""Revisão das associações de ação pelo painel autenticado."""

import asyncio

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.requests import ClientDisconnect

from action_memory import ActionMemoryError
from config import hass_settings
from panel_auth import panel_write_allowed
from tools.registry import ArgumentError, decode_json


def create_action_memory_router(memory, authenticated, has_credentials):
    router = APIRouter(prefix="/api/panel/action-memory")

    def reply(data, status=200, headers=None):
        return JSONResponse(data, status_code=status,
                            headers={"Cache-Control": "no-store", **(headers or {})})

    def denial(request, write=False):
        if not has_credentials():
            return reply({"error": "panel_credentials_required"}, 503)
        if not authenticated(request.headers):
            return reply({"error": "panel_unauthorized"}, 401,
                         {"WWW-Authenticate": 'Basic realm="Juvenal"'})
        if write and not panel_write_allowed(request, "x-juvenal-action-memory"):
            return reply({"error": "panel_origin_rejected"}, 403)
        return None

    def panel_reply(data):
        learning = hass_settings.mode == "api" and hass_settings.availability()[0]
        return reply({**data, "learning": learning})

    @router.get("")
    async def read(request: Request):
        blocked = denial(request)
        if blocked is not None:
            return blocked
        try:
            return panel_reply(await asyncio.to_thread(memory.panel_data))
        except ActionMemoryError as error:
            return reply({"error": str(error)}, error.status)

    @router.patch("/{item_id}")
    @router.delete("/{item_id}")
    async def revise(item_id: str, request: Request):
        blocked = denial(request, write=True)
        if blocked is not None:
            return blocked
        if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
            return reply({"error": "action_memory_json_required"}, 415)
        body = bytearray()
        try:
            async with asyncio.timeout(5):
                async for chunk in request.stream():
                    if len(body) + len(chunk) > 1024:
                        return reply({"error": "action_memory_size_limit"}, 413)
                    body.extend(chunk)
            fields = decode_json(body)
            delete = request.method == "DELETE"
            expected = {"revision"} if delete else {"revision", "alias", "status"}
            if type(fields) is not dict or set(fields) != expected:
                return reply({"error": "action_memory_invalid"}, 422)
            data = await asyncio.to_thread(memory.edit, item_id, fields["revision"], None if delete else fields)
        except ArgumentError:
            return reply({"error": "action_memory_invalid"}, 422)
        except TimeoutError:
            return reply({"error": "action_memory_body_timeout"}, 408)
        except ClientDisconnect:
            return reply({"error": "action_memory_client_disconnected"}, 400)
        except ActionMemoryError as error:
            return reply({"error": str(error)}, error.status)
        return panel_reply(data)

    return router

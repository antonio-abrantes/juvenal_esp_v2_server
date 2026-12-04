"""Consulta e edição de localização usando a autorização do painel."""

import asyncio

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.requests import ClientDisconnect

from locale_preferences import MAX_BYTES, LocaleError
from panel_auth import panel_write_allowed
from tools.registry import ArgumentError, decode_json


def create_locale_router(preferences, authenticated, has_credentials):
    router = APIRouter(prefix="/api/panel/locale")

    def reply(data, status=200, headers=None):
        return JSONResponse(data, status_code=status,
                            headers={"Cache-Control": "no-store", **(headers or {})})

    def denial(request, write=False):
        if not has_credentials():
            return reply({"error": "panel_credentials_required"}, 503)
        if not authenticated(request.headers):
            return reply({"error": "panel_unauthorized"}, 401,
                         {"WWW-Authenticate": 'Basic realm="Juvenal"'})
        if write and not panel_write_allowed(request, "x-juvenal-locale"):
            return reply({"error": "panel_origin_rejected"}, 403)
        return None

    @router.get("")
    async def read_locale(request: Request):
        blocked = denial(request)
        if blocked is not None:
            return blocked
        return reply(preferences.panel_data(preferences.current))

    @router.put("")
    async def write_locale(request: Request):
        blocked = denial(request, write=True)
        if blocked is not None:
            return blocked
        if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
            return reply({"error": "locale_json_required"}, 415)
        body = bytearray()
        try:
            async with asyncio.timeout(5):
                async for chunk in request.stream():
                    if len(body) + len(chunk) > MAX_BYTES:
                        return reply({"error": "locale_body_limit"}, 413)
                    body.extend(chunk)
            document = decode_json(body)
            preference = await asyncio.to_thread(preferences.save, document)
        except ArgumentError:
            return reply({"error": "locale_fields_invalid"}, 422)
        except LocaleError as error:
            return reply({"error": str(error)}, 422)
        except TimeoutError:
            return reply({"error": "locale_body_timeout"}, 408)
        except ClientDisconnect:
            return reply({"error": "locale_client_disconnected"}, 400)
        except OSError:
            return reply({"error": "locale_storage_unavailable"}, 503)
        return reply(preferences.panel_data(preference))

    @router.delete("")
    async def restore_locale(request: Request):
        blocked = denial(request, write=True)
        if blocked is not None:
            return blocked
        try:
            preference = await asyncio.to_thread(preferences.reset)
        except OSError:
            return reply({"error": "locale_storage_unavailable"}, 503)
        return reply(preferences.panel_data(preference))

    return router

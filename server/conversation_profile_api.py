"""Administração da personalidade e dos fatos fornecidos para conversa."""

import asyncio

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.requests import ClientDisconnect

from conversation_profile import MAX_PROFILE_BYTES, ProfileError
from panel_auth import panel_write_allowed
from tools.registry import ArgumentError, decode_json


def create_profile_router(profiles, authenticated, has_credentials):
    router = APIRouter(prefix="/api/panel/personalidade")

    def reply(data, status=200, headers=None):
        return JSONResponse(data, status_code=status,
                            headers={"Cache-Control": "no-store", **(headers or {})})

    def denial(request, write=False):
        if not has_credentials():
            return reply({"error": "panel_credentials_required"}, 503)
        if not authenticated(request.headers):
            return reply({"error": "panel_unauthorized"}, 401,
                         {"WWW-Authenticate": 'Basic realm="Juvenal"'})
        if write and not panel_write_allowed(request, "x-juvenal-personality"):
            return reply({"error": "panel_origin_rejected"}, 403)
        return None

    @router.get("")
    async def read_profile(request: Request):
        blocked = denial(request)
        if blocked is not None:
            return blocked
        return reply(profiles.panel_data(profiles.current))

    @router.put("")
    async def write_profile(request: Request):
        blocked = denial(request, write=True)
        if blocked is not None:
            return blocked
        content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            return reply({"error": "profile_json_required"}, 415)
        body = bytearray()
        try:
            async with asyncio.timeout(5):
                async for chunk in request.stream():
                    if len(body) + len(chunk) > MAX_PROFILE_BYTES:
                        return reply({"error": "profile_size_limit"}, 413)
                    body.extend(chunk)
            profile = await asyncio.to_thread(profiles.save, decode_json(body))
        except ArgumentError:
            return reply({"error": "profile_fields_invalid"}, 422)
        except ProfileError as error:
            code = str(error)
            return reply({"error": code}, 409 if code == "profile_revision_conflict" else 422)
        except TimeoutError:
            return reply({"error": "profile_body_timeout"}, 408)
        except ClientDisconnect:
            return reply({"error": "profile_client_disconnected"}, 400)
        except OSError:
            return reply({"error": "profile_storage_unavailable"}, 503)
        return reply(profiles.panel_data(profile))

    return router

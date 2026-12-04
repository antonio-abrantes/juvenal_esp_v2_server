"""Gerenciamento de lembretes no painel autenticado."""

import asyncio
import re

from fastapi import APIRouter, Request
from starlette.requests import ClientDisconnect

from events_api import response
from panel_auth import panel_write_allowed
from reminders import ReminderError
from tools.registry import ArgumentError, decode_json

ID = re.compile(r"[0-9a-f]{32}")


def create_reminders_router(reminders, authenticated, has_credentials):
    router = APIRouter(prefix="/api/panel/reminders")

    def denial(request, write=False):
        if not has_credentials():
            return response({"error": "panel_credentials_required"}, 503)
        if not authenticated(request.headers):
            reply = response({"error": "panel_unauthorized"}, 401)
            reply.headers["WWW-Authenticate"] = 'Basic realm="Juvenal"'
            return reply
        if write and not panel_write_allowed(request, "x-juvenal-reminders"):
            return response({"error": "panel_origin_rejected"}, 403)
        return None

    @router.get("")
    async def read(request: Request):
        blocked = denial(request)
        if blocked is not None:
            return blocked
        try:
            rows = await reminders.list()
            return response({"reminders": [reminders.public(row) for row in rows],
                "timezone": reminders.get_locale().timezone,
                "delivery_reason": reminders.delivery_reason()})
        except ReminderError as error:
            return response({"error": str(error)}, error.status)

    @router.post("")
    @router.patch("/{item_id}")
    @router.delete("/{item_id}")
    async def write(request: Request, item_id: str = ""):
        blocked = denial(request, write=True)
        if blocked is not None:
            return blocked
        method = request.method
        if method != "POST" and not ID.fullmatch(item_id):
            return response({"error": "reminder_not_found"}, 404)
        if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
            return response({"error": "reminder_json_required"}, 415)
        try:
            body = bytearray()
            async with asyncio.timeout(5):
                async for chunk in request.stream():
                    if len(body) + len(chunk) > 2048:
                        return response({"error": "reminder_body_limit"}, 413)
                    body.extend(chunk)
            data = decode_json(body)
            expected = {"text", "when"} if method != "DELETE" else set()
            if method != "POST":
                expected.add("revision")
            if type(data) is not dict or set(data) != expected:
                raise ArgumentError("reminder_invalid")
            revision = data.get("revision")
            if method != "POST" and (not isinstance(revision, str) or not ID.fullmatch(revision)):
                raise ArgumentError("reminder_invalid")
            if method == "DELETE":
                await reminders.delete(item_id, revision)
                return response({"deleted": True})
            row = await reminders.save(data["text"], reminders.when(data["when"]),
                                       reminder_id=item_id or None, revision=revision)
            return response({"reminder": reminders.public(row)}, 201 if method == "POST" else 200)
        except ArgumentError:
            return response({"error": "reminder_invalid"}, 422)
        except TimeoutError:
            return response({"error": "reminder_body_timeout"}, 408)
        except ClientDisconnect:
            return response({"error": "reminder_client_disconnected"}, 400)
        except ReminderError as error:
            return response({"error": str(error)}, error.status)

    return router

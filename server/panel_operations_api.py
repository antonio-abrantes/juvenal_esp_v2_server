"""Diagnóstico e configuração efetiva com acesso administrativo."""

import asyncio
import re

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from panel_auth import panel_write_allowed
from panel_diagnostics import LEVELS, MAX_RETENTION_DAYS, SOURCES, STORAGE_ERRORS


def create_operations_router(diagnostics, effective_settings, authenticated, has_credentials, *,
                             context_preferences, context_automation_available):
    router = APIRouter(prefix="/api/panel")

    def reply(data, status=200, headers=None):
        return JSONResponse(data, status_code=status,
                            headers={"Cache-Control": "no-store", **(headers or {})})

    def denial(request, write=False, marker="x-juvenal-diagnostics"):
        if not has_credentials():
            return reply({"error": "panel_credentials_required"}, 503)
        if not authenticated(request.headers):
            return reply({"error": "panel_unauthorized"}, 401,
                         {"WWW-Authenticate": 'Basic realm="Juvenal"'})
        if write and not panel_write_allowed(request, marker):
            return reply({"error": "panel_origin_rejected"}, 403)
        return None

    @router.get("/settings")
    async def read_settings(request: Request):
        blocked = denial(request)
        if blocked is not None:
            return blocked
        return reply({"items": await effective_settings()})

    @router.get("/diagnostics")
    async def read_diagnostics(request: Request):
        blocked = denial(request)
        if blocked is not None:
            return blocked
        params = request.query_params
        hours = params.get("hours", "0")
        level, source = params.get("level", ""), params.get("source", "")
        search, before = params.get("q", "").strip(), params.get("before", "")
        if (hours not in {"0", "1", "24", "168", "720"}
                or level and level not in LEVELS or source and source not in SOURCES.values()
                or len(search) > 120 or search and not search.isprintable()
                or before and not re.fullmatch(r"[0-9]{1,15}:[0-9]{1,18}", before)):
            return reply({"error": "diagnostic_filter_invalid"}, 422)
        cursor = tuple(map(int, before.split(":"))) if before else None
        if not diagnostics.ready:
            return reply({"error": "diagnostic_storage_unavailable"}, 503)
        try:
            return reply(await diagnostics.call(diagnostics.page, int(hours), level, source, search, cursor))
        except STORAGE_ERRORS:
            return reply({"error": "diagnostic_storage_unavailable"}, 503)

    @router.put("/diagnostics/retention")
    @router.delete("/diagnostics/retention")
    async def write_retention(request: Request):
        blocked = denial(request, write=True)
        if blocked is not None:
            return blocked
        days = None
        if request.method == "PUT":
            raw = request.query_params.get("days", "")
            if not re.fullmatch(r"[0-9]{1,2}", raw) or not 1 <= int(raw) <= MAX_RETENTION_DAYS:
                return reply({"error": "diagnostic_retention_invalid"}, 422)
            days = int(raw)
        if not diagnostics.ready:
            return reply({"error": "diagnostic_storage_unavailable"}, 503)
        try:
            return reply(await diagnostics.call(diagnostics.set_retention, days))
        except STORAGE_ERRORS:
            return reply({"error": "diagnostic_storage_unavailable"}, 503)

    @router.get("/diagnostics/retention")
    async def read_retention(request: Request):
        blocked = denial(request)
        if blocked is not None:
            return blocked
        if not diagnostics.ready:
            return reply({"error": "diagnostic_storage_unavailable"}, 503)
        try:
            return reply(await diagnostics.call(diagnostics.storage_summary))
        except STORAGE_ERRORS:
            return reply({"error": "diagnostic_storage_unavailable"}, 503)

    @router.get("/context/retention")
    @router.put("/context/retention")
    @router.delete("/context/retention")
    async def context_retention(request: Request):
        blocked = denial(request, write=request.method != "GET", marker="x-juvenal-context")
        if blocked is not None:
            return blocked
        try:
            if request.method == "PUT":
                raw = request.query_params.get("seconds", "")
                if not re.fullmatch(r"[0-9]{1,6}", raw):
                    return reply({"error": "context_retention_invalid"}, 422)
                await asyncio.to_thread(context_preferences.save, int(raw))
            elif request.method == "DELETE":
                await asyncio.to_thread(context_preferences.save, None)
        except ValueError:
            return reply({"error": "context_retention_invalid"}, 422)
        except OSError:
            return reply({"error": "context_storage_unavailable"}, 503)
        available = context_automation_available()
        return reply(await asyncio.to_thread(context_preferences.panel_data, available))

    return router

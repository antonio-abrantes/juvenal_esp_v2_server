"""Controles de áudio do dispositivo ESP32 configurado no servidor."""

import asyncio
import base64
import http.client
import ipaddress
import json
import os
import time

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.requests import ClientDisconnect

from panel_auth import panel_write_allowed
from tools.registry import ArgumentError, decode_json

LAN_NETWORKS = tuple(ipaddress.IPv4Network(network) for network in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
LIMITS = {"volume": (0, 100), "mic_gain_percent": (50, 250)}


class AudioControlError(ValueError):
    def __init__(self, code, status):
        super().__init__(code)
        self.status = status


def integer_in_range(value, minimum, maximum):
    return type(value) is int and minimum <= value <= maximum


class ESPAudio:
    def __init__(self):
        self.host = os.getenv("ESP_AUDIO_DEVICE_IP", "").strip()
        username = os.getenv("ESP_AUDIO_USERNAME", "")
        password = os.getenv("ESP_AUDIO_PASSWORD", "")
        self.error = None
        self.authorization = ""
        try:
            address = ipaddress.IPv4Address(self.host)
        except ValueError:
            address = None
        if not all((self.host, username, password)):
            self.error = "esp_audio_not_configured"
        elif (address is None or not any(address in network for network in LAN_NETWORKS)
              or ":" in username or any(char in username + password for char in "\r\n\0")):
            self.error = "esp_audio_configuration_invalid"
        else:
            encoded = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
            if len(encoded) + len("Basic ") >= 220:
                self.error = "esp_audio_configuration_invalid"
            else:
                self.authorization = "Basic " + encoded
        self.lock = asyncio.Lock()
        self.snapshot = None
        self.checked_at = self.last_write = float("-inf")

    def _request(self, values=None):
        if self.error:
            raise AudioControlError(self.error, 503)
        connection = http.client.HTTPConnection(self.host, 80, timeout=1.25)
        headers = {"Authorization": self.authorization, "Accept": "application/json", "Connection": "close"}
        try:
            if values is None:
                connection.request("GET", "/api/volume", headers=headers)
            else:
                headers.update({"Content-Type": "application/json", "X-Juvenal-UI": "1"})
                connection.request("POST", "/api/volume", body=json.dumps(values), headers=headers)
            with connection.getresponse() as response:
                if response.status in {401, 403}:
                    raise AudioControlError("esp_audio_auth_failed", 502)
                if response.status == 404:
                    raise AudioControlError("esp_audio_unavailable", 502)
                if response.status != 200:
                    raise AudioControlError("esp_audio_request_failed", 502)
                if values is None:
                    body = response.read(1025)
        except (OSError, http.client.HTTPException):
            raise AudioControlError("esp_audio_offline", 502) from None
        finally:
            connection.close()
        if values is None:
            try:
                return self._parse_status(decode_json(body) if len(body) <= 1024 else None)
            except ArgumentError:
                raise AudioControlError("esp_audio_invalid_response", 502) from None
        return None

    @staticmethod
    def _parse_status(data):
        if (not isinstance(data, dict) or not integer_in_range(data.get("volume"), 0, 100)
                or type(data.get("persisted")) is not bool):
            raise AudioControlError("esp_audio_invalid_response", 502)
        gain = data.get("mic_gain")
        if gain is not None:
            if (not isinstance(gain, dict) or type(gain.get("persisted")) is not bool
                    or any(not integer_in_range(gain.get(key), *LIMITS["mic_gain_percent"])
                           for key in ("min", "max", "percent", "default"))
                    or gain["min"] >= gain["max"]
                    or any(not gain["min"] <= gain[key] <= gain["max"] for key in ("percent", "default"))):
                raise AudioControlError("esp_audio_invalid_response", 502)
            gain = {key: gain[key] for key in ("min", "max", "percent", "default", "persisted")}
        return {"volume": data["volume"], "persisted": data["persisted"], "mic_gain": gain}

    async def _read(self, fresh=False):
        if fresh or self.snapshot is None or time.monotonic() - self.checked_at >= 1:
            self.snapshot = await asyncio.to_thread(self._request)
            self.checked_at = time.monotonic()
        return self.snapshot

    async def read(self):
        async with self.lock:
            return await self._read()

    async def change(self, values):
        field, value = next(iter(values.items()))
        async with self.lock:
            if time.monotonic() - self.last_write < 0.75:
                raise AudioControlError("esp_audio_rate_limited", 429)
            if field == "mic_gain_percent":
                gain = (await self._read())["mic_gain"]
                if gain is None:
                    raise AudioControlError("esp_audio_gain_unsupported", 409)
                if not integer_in_range(value, gain["min"], gain["max"]):
                    raise AudioControlError("esp_audio_invalid_value", 422)
            self.last_write = time.monotonic()
            self.snapshot = None
            await asyncio.to_thread(self._request, values)
            try:
                return await self._read(fresh=True)
            except AudioControlError:
                raise AudioControlError("esp_audio_readback_unavailable", 502) from None


def create_esp_audio_router(device, authenticated, has_credentials):
    router = APIRouter(prefix="/api/panel/esp-audio")

    def reply(data, status=200, headers=None):
        return JSONResponse(data, status_code=status,
                            headers={"Cache-Control": "no-store", **(headers or {})})

    @router.get("")
    @router.post("")
    async def audio(request: Request):
        if not has_credentials():
            return reply({"error": "panel_credentials_required"}, 503)
        if not authenticated(request.headers):
            return reply({"error": "panel_unauthorized"}, 401,
                         {"WWW-Authenticate": 'Basic realm="Juvenal"'})
        try:
            if request.method == "GET":
                return reply(await device.read())
            if not panel_write_allowed(request, "x-juvenal-esp-audio"):
                return reply({"error": "panel_origin_rejected"}, 403)
            if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
                return reply({"error": "esp_audio_json_required"}, 415)
            body = bytearray()
            async with asyncio.timeout(3):
                async for chunk in request.stream():
                    if len(body) + len(chunk) > 128:
                        return reply({"error": "esp_audio_body_limit"}, 413)
                    body.extend(chunk)
            values = decode_json(body)
            if (not isinstance(values, dict) or len(values) != 1 or any(
                    field not in LIMITS or not integer_in_range(value, *LIMITS[field])
                    for field, value in values.items())):
                return reply({"error": "esp_audio_invalid_value"}, 422)
            return reply(await device.change(values))
        except ArgumentError:
            return reply({"error": "esp_audio_invalid_value"}, 422)
        except TimeoutError:
            return reply({"error": "esp_audio_body_timeout"}, 408)
        except ClientDisconnect:
            return reply({"error": "esp_audio_client_disconnected"}, 400)
        except AudioControlError as error:
            return reply({"error": str(error)}, error.status)

    return router

"""Juvenal Server: núcleo comum, saídas e ferramentas com catálogo administrável."""

import asyncio
import base64
import hmac
import ipaddress
import json
import logging
from contextlib import asynccontextmanager
from urllib.parse import urlsplit
from uuid import uuid4

from config import PROJECT_ROOT, settings, esp_settings, hass_settings, events_settings, number, tts_options
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from action_memory import ActionMemory
from action_memory_api import create_action_memory_router
from conversation import ConversationEngine, ConversationRuntime
from conversation_profile import ConversationProfiles
from conversation_profile_api import create_profile_router
from automation_catalog import CatalogStore
from catalog_api import create_catalog_router
from context_preferences import ContextPreferences
from legacy_esp import serve_legacy_esp
from locale_api import create_locale_router
from locale_preferences import LocalePreferences
from llm_client import LLMClient
from llm_profiles import LLMProfiles
from llm_profiles_api import create_llm_profiles_router
from response_output import ResponseOutput
from runtime import CapacityBusy
from diagnostics import PANEL_LOG, log_text
from panel_diagnostics import PanelDiagnostics
from panel_operations_api import create_operations_router
from panel_settings import effective_settings
from tools.coordinator import ToolsCoordinator
from tools.personal_memory import ReminderConfirmation
from esp_audio import ESPAudio, create_esp_audio_router
from esp_transport import ESPTransport
from events_api import EventsAPI
from event_actions import EventActions
from device_control import DeviceControl
from notification_transport import NotificationTransport
from reminders import Reminders
from reminders_api import create_reminders_router
from voice_opening import discard_opening_transcript

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s")
logger = logging.getLogger("juvenal")
engine = None
transcriber = None
wake_detector = None
connected_clients = set()
device_clients = set()
tasks = set()
agent_state = "idle"
resume_task = None
catalog = CatalogStore(settings.data_dir)
locales = LocalePreferences(settings.data_dir)
context_preferences = ContextPreferences(settings.data_dir, settings.context_ttl)
profiles = ConversationProfiles(settings.data_dir)
llm_profiles = LLMProfiles(settings.data_dir)
action_memory = ActionMemory(settings.data_dir)
esp_audio = ESPAudio()
panel_diagnostics = PanelDiagnostics(settings.data_dir)
esp_transport = None
events_api = EventsAPI(settings.data_dir, events_settings)
device_control = DeviceControl(events_api, settings.esp_token)


def spawn(coroutine, name):
    task = asyncio.create_task(coroutine, name=name)
    tasks.add(task)
    def finished(item):
        tasks.discard(item)
        if not item.cancelled() and item.exception():
            logger.warning("Tarefa %s terminou com falha controlada", name, extra=PANEL_LOG)
    task.add_done_callback(finished)
    return task


async def broadcast(event):
    async def send(ws):
        try:
            if event.get("event") == "esp_input_level" and not can_operate(ws):
                return
            await asyncio.wait_for(ws.send_json(event), 2)
        except Exception:
            connected_clients.discard(ws)
    await asyncio.gather(*(send(ws) for ws in list(connected_clients)))


async def set_state(state):
    global agent_state
    agent_state = state
    await broadcast({"event": "state_change", "state": state})


def panel_authenticated(headers):
    if not settings.panel_username:
        return True
    expected = "Basic " + base64.b64encode(
        f"{settings.panel_username}:{settings.panel_password}".encode()).decode()
    return hmac.compare_digest(headers.get("authorization", "").encode("utf-8"),
                               expected.encode("utf-8"))


def can_operate(ws):
    origin = ws.headers.get("origin")
    if origin:
        parsed = urlsplit(origin)
        if parsed.scheme not in {"http", "https"} or parsed.netloc != ws.headers.get("host"):
            return False
    if settings.panel_username:
        return panel_authenticated(ws.headers)
    try:
        return ipaddress.ip_address(ws.client.host).is_loopback
    except (ValueError, AttributeError):
        return False


async def admit(origin, identity):
    session = engine.begin(origin, identity)
    try:
        if wake_detector:
            wake_detector.pause()
            await wake_detector.wait_paused()
        return session
    except BaseException:
        engine.release(session)
        await return_to_idle()
        raise


async def return_to_idle():
    global resume_task
    if engine.closing or engine.active is not None:
        return
    if engine.workers_busy:
        await set_state("processing")
        if resume_task is None or resume_task.done():
            async def resume_when_free():
                while engine.workers_busy and not engine.closing:
                    await asyncio.sleep(.1)
                if not engine.closing:
                    await return_to_idle()
            resume_task = spawn(resume_when_free(), "wait-residual-worker")
        return
    await set_state("idle")
    if wake_detector:
        wake_detector.resume()


notifications = NotificationTransport(device_control, admit, return_to_idle)
event_actions = EventActions(events_api, admit, return_to_idle, action_memory)
reminders = Reminders(settings.data_dir, lambda: locales.current, events_api, notifications, admit, return_to_idle)
events_api.delivery_capability = notifications.capability
events_api.validate_delivery = notifications.validate_delivery
events_api.action_capability = event_actions.capability


async def local_listen(session, initial_prompt, *, opening_deadline=None):
    if transcriber is None or not settings.local_voice_enabled:
        raise RuntimeError("local_voice_unavailable")
    await set_state("listening")
    wait = min(settings.conversation_timeout, session.remaining)
    if opening_deadline is not None:
        wait = min(wait, opening_deadline - asyncio.get_running_loop().time())
        if wait <= 0:
            return None
    texts = []
    def partial(text):
        if opening_deadline is None and not session.cancelled:
            spawn(engine.event(session, "transcript_partial", text=text), "asr-feedback")
    def final(text):
        if not session.cancelled:
            texts.append(text)
            if opening_deadline is None:
                spawn(engine.event(session, "transcript_final", text=text), "asr-final")
    try:
        done = await transcriber.start_session(partial, final, lambda: None,
            max_wait_for_speech=wait,
            initial_prompt=initial_prompt)
        await asyncio.wait_for(done.wait(), min(95, session.remaining))
        if transcriber.last_error:
            raise RuntimeError(transcriber.last_error)
        session.check()
        return " ".join(texts).strip() or None
    finally:
        await transcriber.stop_session()


async def converse(session, listen, *, filter_opening=False):
    turns = 0
    last_text = None
    opening_deadline = None
    try:
        await engine.event(session, "wake_word")
        await set_state("wake")
        await engine.event(session, "conversation_start")
        if filter_opening:
            opening_deadline = asyncio.get_running_loop().time() + settings.conversation_timeout
        while True:
            session.check()
            await set_state("listening")
            opening = filter_opening and turns == 0
            user_text = (await listen(session, last_text, opening_deadline=opening_deadline)
                         if opening else await listen(session, last_text))
            if not user_text:
                if opening and asyncio.get_running_loop().time() < opening_deadline:
                    continue
                if not opening and settings.idle_enabled and settings.idle_message:
                    await engine.announce(settings.idle_message, session)
                break
            if opening and discard_opening_transcript(user_text, session):
                continue
            result = await engine.process_turn(user_text, session, voice_input=True)
            if result.status == "ignored":
                continue
            turns += 1
            if result.status != "complete" or result.dismissal:
                break
            last_text = user_text
            # Sem confirmação de fala do receptor, não abrir escuta automaticamente.
            if engine.output.mode_for(session) == "endpoint" and not settings.legacy_endpoint:
                break
    except asyncio.CancelledError:
        raise
    except Exception:
        await engine.event(session, "error", code="interaction_failed")
        logger.warning("Interação %s interrompida", session.session_id)
    finally:
        engine.release(session)
        await engine.event(session, "conversation_end", turns=turns)
        await return_to_idle()


async def text_turn(session, text):
    try:
        await engine.process_turn(text, session)
    finally:
        engine.release(session)
        await return_to_idle()


async def on_wake_word_detected():
    try:
        session = await admit("local", "local")
    except CapacityBusy:
        return
    await converse(session, local_listen, filter_opening=settings.voice_opening_filter)


def build_profile_runtime(provider, scope):
    return ConversationRuntime(LLMClient(provider=provider),
                               ToolsCoordinator(catalog, provider, lambda: locales.current,
                                                action_memory, profiles, reminders), scope)


def context_automation_available():
    return engine is not None and engine.selected_runtime.tools.hass.context_available("web:operator")


@asynccontextmanager
async def server_lifespan():
    global engine, transcriber, wake_detector, esp_transport
    await asyncio.to_thread(locales.load)
    await asyncio.to_thread(profiles.load)
    await asyncio.to_thread(context_preferences.load)
    output = ResponseOutput()
    llm = LLMClient()
    await asyncio.to_thread(llm_profiles.load, llm.provider, build_profile_runtime)
    if settings.legacy_endpoint:
        logger.warning("Compatibilidade TTS_HA_WEBHOOK_URL ativa: ESP textual, demais entradas locais. "
                       "Migre explicitamente AUDIO_OUTPUT_MODE; nenhum valor secreto será exibido.")
    # HA direto responde no ESP mesmo quando a conversa geral usa saída endpoint.
    ha_playback = (hass_settings.availability()[0] and hass_settings.mode == "api"
                   and bool(settings.esp_token))
    if settings.output_mode in {"local", "esp32"} or ha_playback:
        try:
            from tts import create_tts_engine
            options = tts_options()
            if settings.output_mode == "esp32" or ha_playback:
                if options["backend"] != "piper":
                    raise ValueError("esp32_requires_piper")
                if settings.output_mode != "local":
                    options["output_device"] = None
            output.engine = await asyncio.to_thread(create_tts_engine, **options)
        except Exception:
            logger.warning("Motor de saída indisponível; veja dependências/modelo. Sem fallback de destino.",
                           extra=PANEL_LOG)
    if settings.stt_enabled:
        try:
            from transcriber import create_transcriber
            transcriber = await asyncio.to_thread(create_transcriber)
        except Exception as error:
            logger.warning("STT indisponível (%s): %s; confira ASR_BACKEND, dependências e modelo. "
                           "Sem troca automática de backend; entrada textual continua disponível.",
                           type(error).__name__, log_text(error, limit=1024),
                           extra={"panel_diagnostic": "STT indisponível. Confira o backend, modelo e dependências."})
    tools = ToolsCoordinator(catalog, llm.provider, lambda: locales.current, action_memory, profiles, reminders)
    engine = ConversationEngine(llm, output, broadcast, set_state, transcriber,
                                tools=tools, locale_preferences=locales, conversation_profiles=profiles,
                                llm_profiles=llm_profiles, context_preferences=context_preferences)
    esp_transport = ESPTransport(engine, transcriber, admit, return_to_idle)
    capability = await engine.selected_runtime.tools.capability()
    logger.info("Consultas internet: %s", capability["internet"])
    logger.info("Home Assistant: habilitado=%s modo=%s exige_catalogo=%s log_conteudo=%s",
                hass_settings.enabled, hass_settings.mode, hass_settings.require_catalog,
                hass_settings.log_content)
    logger.info("Ferramentas: disponíveis=%s motivo=%s",
                capability["available"], capability["reason"] or "ready")
    try:
        await action_memory.start()
        if settings.local_voice_enabled and transcriber is not None:
            try:
                from wake_word import MicroWakeWordDetector
                wake_detector = MicroWakeWordDetector(
                    str(settings.wake_model), number("WAKE_WORD_THRESHOLD", .97, 1, 0))
                loop = asyncio.get_running_loop()
                def detected():
                    loop.call_soon_threadsafe(
                        lambda: spawn(on_wake_word_detected(), "local-conversation")
                        if not engine.closing else None)
                wake_detector.start_listening(detected)
            except Exception:
                logger.warning("Wake local indisponível; início manual continua disponível.", extra=PANEL_LOG)
        events_api.start()
        notifications.start(engine)
        event_actions.start(engine)
        await reminders.start(engine)
        logger.info("Juvenal pronto: saída=%s entrada_local=%s stt=%s",
                    settings.output_mode, settings.local_voice_enabled, transcriber is not None,
                    extra=PANEL_LOG)
        yield
    finally:
        engine.closing = True
        events_api.closing = True
        if engine.active:
            engine.active.cancelled = True
        engine.cancel()
        await reminders.close()
        await event_actions.close()
        try:
            await asyncio.wait_for(esp_transport.shutdown(), 2)
        except TimeoutError:
            logger.warning("Prazo de encerramento das conexões ESP atingido")
        try:
            await notifications.close()
        except Exception:
            logger.warning("Falha ao encerrar a entrega de avisos")
        try:
            await device_control.close()
        except Exception:
            logger.warning("Falha ao encerrar o controle de eventos")
        try:
            await events_api.close()
        except Exception:
            logger.warning("Falha ao encerrar eventos; preservando cleanup da conversa")
        if wake_detector:
            await asyncio.to_thread(wake_detector.stop)
        for task in list(tasks):
            task.cancel()
        if tasks:
            await asyncio.gather(*list(tasks), return_exceptions=True)
        await action_memory.close()
        if transcriber:
            await transcriber.stop_session()
        for ws in list(connected_clients | device_clients):
            try:
                await asyncio.wait_for(ws.close(code=1001), 2)
            except Exception:
                pass
        connected_clients.clear()
        device_clients.clear()
        logger.info("Juvenal encerrando sem repetir ações ou entregas", extra=PANEL_LOG)


@asynccontextmanager
async def lifespan(app):
    async with panel_diagnostics.capture(), server_lifespan():
        yield


async def read_panel_settings():
    output_engine = engine.output.engine if engine else None
    return await effective_settings(engine, transcriber, {
        "tts": output_engine is not None or notifications.speech is not None,
        "output_tts": (output_engine is not None and (settings.output_mode != "esp32"
                      or hasattr(output_engine, "synthesize_pcm"))),
        "ha_tts_enabled": hass_settings.availability()[0] and hass_settings.mode == "api"
                          and bool(settings.esp_token),
        "event_tts_enabled": events_settings.enabled and bool(settings.esp_token),
        "events": events_api.capability(),
        "event_actions_enabled": events_settings.actions_enabled,
        "esp_control": device_control.online,
        "esp_voice": bool(device_clients or esp_transport and esp_transport.connections),
    })


def llm_session_status():
    session = engine.active if engine else None
    if not session or session.origin in {"notification", "event_action"}:
        return {"running": None}
    provider = session.runtime.llm.provider
    return {"running": {"provider": provider.name, "model": provider.model,
                        "uses_selection": session.runtime is engine.selected_runtime}}


app = FastAPI(title="Juvenal Server", lifespan=lifespan)
app.include_router(create_catalog_router(
    catalog, panel_authenticated, lambda: engine.selected_runtime.tools if engine else None))
app.include_router(create_locale_router(
    locales, panel_authenticated, lambda: bool(settings.panel_username)))
app.include_router(create_profile_router(
    profiles, panel_authenticated, lambda: bool(settings.panel_username)))
app.include_router(create_llm_profiles_router(
    llm_profiles, panel_authenticated, lambda: bool(settings.panel_username), llm_session_status))
app.include_router(create_action_memory_router(
    action_memory, panel_authenticated, lambda: bool(settings.panel_username)))
app.include_router(create_reminders_router(
    reminders, panel_authenticated, lambda: bool(settings.panel_username)))
app.include_router(create_esp_audio_router(
    esp_audio, panel_authenticated, lambda: bool(settings.panel_username)))
app.include_router(create_operations_router(
    panel_diagnostics, read_panel_settings, panel_authenticated, lambda: bool(settings.panel_username),
    context_preferences=context_preferences,
    context_automation_available=context_automation_available))
app.include_router(events_api.router())
app.include_router(events_api.panel_router(
    panel_authenticated, lambda: bool(settings.panel_username), device_control,
    lambda: bool(engine and (engine.active or engine.workers_busy))))
frontend_dir = PROJECT_ROOT / "frontend"
app.mount("/static", StaticFiles(directory=str(frontend_dir)), name="static")


@app.get("/")
@app.get("/automacoes")
@app.get("/personalidade")
@app.get("/ias-e-modelos")
@app.get("/memoria")
@app.get("/lembretes")
@app.get("/configuracoes")
@app.get("/diagnostico")
async def serve_index(request: Request):
    if not panel_authenticated(request.headers):
        return Response(status_code=401, headers={"WWW-Authenticate": 'Basic realm="Juvenal"'})
    return FileResponse(frontend_dir / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/localizacao", include_in_schema=False)
async def redirect_locale_page():
    return RedirectResponse("/configuracoes")


@app.get("/health")
async def health():
    output = engine.output if engine else None
    tool_capability = (await engine.selected_runtime.tools.capability() if engine else
                       {"available": False, "reason": "server_starting", "catalog_valid": False})
    return {"status": "ok" if engine and not engine.closing else "starting",
            "state": agent_state, "llm": engine is not None,
            "asr": transcriber is not None, "tts": bool(output and output.engine),
            "wake_word": bool(wake_detector and wake_detector.is_listening()), "clients": len(connected_clients),
            "output_mode": settings.output_mode, "legacy_output": settings.legacy_endpoint,
            "busy": bool(engine and (engine.active or engine.workers_busy)),
            "capabilities": {"text_input": True, "local_voice": settings.local_voice_enabled,
                             "esp_legacy_input": bool(esp_settings.legacy_enabled and settings.esp_token
                                                      and transcriber is not None),
                             "esp_playback": bool(output and output.engine
                                 and hasattr(output.engine, "synthesize_pcm")),
                             "ws_v1": bool(settings.esp_token and transcriber is not None),
                             "tools": tool_capability, "events": {
                                 **events_api.capability(), "control": device_control.capability()}}}


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    if not panel_authenticated(ws.headers) or len(connected_clients) >= 16:
        await ws.close(code=1008)
        return
    await ws.accept()
    connected_clients.add(ws)
    identity = "web:operator" if can_operate(ws) else "web:" + uuid4().hex
    reminder_confirmation = ReminderConfirmation()
    control_context = "local" if settings.local_voice_enabled else "web"
    task = None
    await ws.send_json({"event": "connected", "state": agent_state})
    try:
        while True:
            raw = await ws.receive_text()
            if len(raw.encode("utf-8")) > settings.text_bytes * 2:
                await ws.close(code=1009)
                break
            try:
                message = json.loads(raw)
                if not isinstance(message, dict):
                    raise ValueError()
            except ValueError:
                await ws.send_json({"event": "error", "code": "invalid_control"})
                continue
            if not can_operate(ws):
                await ws.send_json({"event": "error", "code": "panel_control_requires_auth"})
                continue
            action = message.get("action")
            try:
                if action == "clear_history":
                    target = message.get("context", control_context)
                    if target not in {"local", "web"}:
                        raise ValueError("invalid_context")
                    engine.clear("local" if target == "local" else identity)
                    if target == "web":
                        reminder_confirmation.pending = None
                    await ws.send_json({"event": "history_cleared"})
                elif action == "send_text":
                    text = message.get("text", "")
                    if not isinstance(text, str) or not text.strip():
                        continue
                    if len(text.encode("utf-8")) > settings.text_bytes:
                        raise ValueError("input_text_limit")
                    session = await admit("web", identity)
                    session.reminder_confirmation = reminder_confirmation
                    control_context = "web"
                    task = spawn(text_turn(session, text), "web-text-turn")
                elif action == "wake":
                    if not settings.local_voice_enabled or transcriber is None:
                        raise ValueError("local_voice_unavailable")
                    session = await admit("local", "local")
                    control_context = "local"
                    task = spawn(converse(session, local_listen), "web-local-conversation")
            except CapacityBusy:
                await ws.send_json({"event": "busy"})
            except ValueError:
                await ws.send_json({"event": "error", "code": "invalid_or_unavailable_action"})
    except WebSocketDisconnect:
        pass
    except Exception:
        logger.warning("Conexão do painel encerrada")
    finally:
        connected_clients.discard(ws)
        reminder_confirmation.pending = None
        if task and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


@app.websocket("/ws/esp/control")
async def websocket_esp_control(ws: WebSocket):
    await device_control.serve(ws)


@app.websocket("/ws/esp/notify")
async def websocket_esp_notification(ws: WebSocket):
    await notifications.serve(ws)


@app.websocket("/ws/esp")
async def websocket_esp(ws: WebSocket):
    if esp_transport is None:
        await ws.close(code=1013)
        return
    await esp_transport.serve(ws)


@app.websocket("/ws/esp/legacy")
async def websocket_esp_legacy(ws: WebSocket):
    if not esp_settings.legacy_enabled or not settings.esp_token:
        await ws.close(code=1008)
        return
    if len(device_clients) >= 8:
        await ws.close(code=1008)
        return
    device_clients.add(ws)
    try:
        await serve_legacy_esp(ws, transcriber, admit, converse, broadcast, spawn)
    finally:
        device_clients.discard(ws)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=settings.host, port=settings.port, reload=False,
                ws_max_size=max(8192, settings.text_bytes * 2), ws_max_queue=4, log_level="info")

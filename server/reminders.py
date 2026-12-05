"""Cadastro local e despacho dos lembretes pontuais."""

import asyncio
import logging
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timezone
from uuid import uuid4

from config import settings
from events_schema import EventError, request_fingerprint
from runtime import CapacityBusy

logger = logging.getLogger(__name__)
DELIVERY_WINDOW = 86400
MAX_REMINDERS = 500
RETRY_SECONDS = 15


class ReminderError(ValueError):
    def __init__(self, code, status=422):
        super().__init__(code)
        self.status = status


class Reminders:
    def __init__(self, data_dir, get_locale, events, notifications, admit, return_idle):
        self.path = data_dir / "reminders.sqlite3"
        self.get_locale = get_locale
        self.events, self.notifications = events, notifications
        self.admit, self.return_idle = admit, return_idle
        self.changed = asyncio.Event()
        self.engine = None
        self.worker = None
        self.ready = False

    def _database(self, operation, *args):
        try:
            with closing(sqlite3.connect(self.path, timeout=2)) as connection, connection:
                connection.row_factory = sqlite3.Row
                cursor = connection.execute(operation, args)
                return [dict(row) for row in cursor.fetchall()] if cursor.description else cursor.rowcount
        except (OSError, sqlite3.Error):
            raise ReminderError("reminder_storage_unavailable", 503) from None

    async def query(self, operation, *args):
        if not self.ready:
            raise ReminderError("reminder_storage_unavailable", 503)
        return await asyncio.to_thread(self._database, operation, *args)

    async def start(self, engine):
        self.engine = engine
        try:
            await asyncio.to_thread(self.path.parent.mkdir, parents=True, exist_ok=True)
            await asyncio.to_thread(self._database, """CREATE TABLE IF NOT EXISTS reminders (
                id TEXT PRIMARY KEY, revision TEXT NOT NULL, text TEXT NOT NULL,
                due_at INTEGER NOT NULL, next_at REAL NOT NULL, status TEXT NOT NULL,
                channel TEXT NOT NULL DEFAULT '', job_id TEXT NOT NULL DEFAULT '',
                attempt INTEGER NOT NULL DEFAULT 0,
                UNIQUE(text, due_at))""")
            await asyncio.to_thread(self._database, """UPDATE reminders SET status='unknown'
                WHERE status='sending' AND channel!='esp32'""")
        except (OSError, ReminderError):
            logger.warning("Armazenamento dos lembretes indisponível")
            return
        self.ready = True
        self.worker = asyncio.create_task(self.run(), name="reminders")

    async def close(self):
        if self.worker is not None:
            self.worker.cancel()
            await asyncio.gather(self.worker, return_exceptions=True)
        self.ready = False

    def when(self, value, *, locale=None):
        if not isinstance(value, str) or not 16 <= len(value) <= 32 or value[10:11] != "T":
            raise ReminderError("reminder_date_invalid")
        try:
            date = datetime.fromisoformat(value)
            if date.tzinfo is None:
                zone = (locale or self.get_locale()).zone
                if zone is not None:
                    first, second = date.replace(tzinfo=zone), date.replace(tzinfo=zone, fold=1)
                    if first.utcoffset() != second.utcoffset():
                        raise ReminderError("reminder_date_ambiguous")
                    date = first
                else:
                    date = date.astimezone()
            return int(date.timestamp())
        except (OverflowError, OSError, ValueError) as error:
            if isinstance(error, ReminderError):
                raise
            raise ReminderError("reminder_date_invalid") from None

    def local_date(self, stamp, *, locale=None):
        zone = (locale or self.get_locale()).zone
        return datetime.fromtimestamp(stamp, timezone.utc).astimezone(zone)

    def public(self, row):
        local = self.local_date(row["due_at"])
        return {"id": row["id"], "revision": row["revision"], "text": row["text"],
                "status": row["status"], "when": local.isoformat(timespec="seconds"),
                "local_when": local.replace(tzinfo=None).isoformat(timespec="seconds")}

    async def list(self):
        return await self.query("""SELECT * FROM reminders
            ORDER BY status NOT IN ('scheduled','sending'), due_at, id""")

    async def search(self, *, start_at, end_at, statuses):
        filters, parameters = [], []
        if start_at is not None:
            filters.append("due_at >= ? AND due_at < ?")
            parameters.extend((start_at, end_at))
        if statuses:
            placeholders = ", ".join("?" for _ in statuses)
            filters.append(f"status IN ({placeholders})")
            parameters.extend(statuses)
        where = " WHERE " + " AND ".join(filters) if filters else ""
        return await self.query("SELECT id, text, due_at, status FROM reminders" + where +
                                " ORDER BY due_at, id", *parameters)

    async def save(self, text, due_at, *, reminder_id=None, revision=None):
        if not isinstance(text, str) or not (text := text.strip()) or len(text) > 240 or not text.isprintable():
            raise ReminderError("reminder_text_invalid")
        if len(text.encode("utf-8")) > settings.text_bytes - 110:
            raise ReminderError("reminder_text_invalid")
        if not time.time() < due_at <= time.time() + 315360000:
            raise ReminderError("reminder_due_out_of_range")
        try:
            if reminder_id is None:
                rows = await self.query("""INSERT INTO reminders (id,revision,text,due_at,next_at,status)
                    SELECT ?,?,?,?,?,'scheduled' WHERE (SELECT count(*) FROM reminders) < ?
                    ON CONFLICT(text,due_at) DO NOTHING RETURNING *""",
                    uuid4().hex, uuid4().hex, text, due_at, due_at, MAX_REMINDERS)
                if not rows:
                    rows = await self.query("SELECT * FROM reminders WHERE text=? AND due_at=?", text, due_at)
                    if rows and rows[0]["status"] != "scheduled":
                        raise ReminderError("reminder_conflict", 409)
                    if not rows:
                        raise ReminderError("reminder_limit", 409)
            else:
                rows = await self.query("""UPDATE OR IGNORE reminders
                    SET revision=?,text=?,due_at=?,next_at=?
                    WHERE id=? AND revision=? AND status='scheduled' RETURNING *""",
                    uuid4().hex, text, due_at, due_at, reminder_id, revision)
                if not rows:
                    raise ReminderError("reminder_conflict", 409)
            return rows[0]
        finally:
            self.changed.set()

    async def delete(self, reminder_id, revision, status=None):
        count = await self.query("""DELETE FROM reminders WHERE id=? AND revision=?
            AND status!='sending' AND (? IS NULL OR status=?)""", reminder_id, revision, status, status)
        if not count:
            raise ReminderError("reminder_conflict", 409)
        self.changed.set()

    def delivery_reason(self):
        if self.engine is None:
            return "reminder_storage_unavailable"
        if settings.output_mode == "esp32":
            return self.events.unavailable() or self.notifications.capability()[1]
        if settings.output_mode == "endpoint":
            return None if settings.endpoint_url else "endpoint_not_configured"
        return None if self.engine.output.engine else "local_output_unavailable"

    async def run(self):
        while True:
            self.changed.clear()
            try:
                following = await self.query("""SELECT * FROM reminders
                    WHERE status IN ('scheduled','sending') ORDER BY next_at,id LIMIT 1""")
                if not following:
                    await self.changed.wait()
                    continue
                item = following[0]
                delay = min(300, item["next_at"] - time.time())
                if delay <= 0:
                    await self.dispatch(item)
                    continue
            except (EventError, ReminderError) as error:
                logger.warning("Agenda de lembretes temporariamente indisponível (%s)", str(error))
                delay = RETRY_SECONDS
            except Exception as error:
                logger.warning("Agenda de lembretes interrompida (%s)", type(error).__name__)
                delay = RETRY_SECONDS
            try:
                await asyncio.wait_for(self.changed.wait(), delay)
            except TimeoutError:
                pass

    async def transition(self, item, status, *, channel="", job_id="", wait=0, retry=False):
        return await self.query("""UPDATE reminders SET status=?,channel=?,job_id=?,next_at=?,attempt=attempt+?
            WHERE id=? AND revision=? AND status=?""",
            status, channel, job_id, time.time() + wait, int(retry), item["id"], item["revision"], item["status"])

    def notification(self, item):
        return {"schema_version": 1, "event_id": f'reminder-{item["id"]}-{item["attempt"]}',
                "kind": "notification", "text": "Lembrete. " + item["text"], "humanize": False,
                "expires_in_seconds": 120}

    async def dispatch(self, item):
        if item["status"] == "sending":
            await self.track_notification(item)
            return
        if time.time() >= item["due_at"] + DELIVERY_WINDOW:
            await self.transition(item, "expired")
            return
        if self.delivery_reason() or self.engine.active is not None or self.engine.workers_busy:
            await self.transition(item, "scheduled", wait=RETRY_SECONDS)
            return
        mode = settings.output_mode
        session = None
        if mode != "esp32":
            try:
                session = await self.admit("reminder", "reminder:server")
            except CapacityBusy:
                await self.transition(item, "scheduled", wait=RETRY_SECONDS)
                return
        try:
            if not await self.transition(item, "sending", channel=mode):
                return
            item.update(status="sending", channel=mode)
            if mode == "esp32":
                try:
                    job = await self.events.enqueue(self.notification(item), source="reminder")
                except EventError:
                    await self.transition(item, "scheduled", wait=RETRY_SECONDS)
                    return
                await self.transition(item, "sending", channel=mode, job_id=job["job_id"], wait=3)
            else:
                result = await self.engine.announce("Lembrete. " + item["text"], session)
                status = result.status if result.ok else (
                    "unknown" if result.error.endswith("_unknown") else "failed")
                await self.transition(item, status)
        except asyncio.CancelledError:
            raise
        except ReminderError:
            raise
        except Exception as error:
            logger.warning("Entrega de lembrete interrompida (%s)", type(error).__name__)
            await self.transition(item, "unknown")
        finally:
            if session is not None:
                self.engine.release(session)
                await self.return_idle()

    async def track_notification(self, item):
        if item["channel"] != "esp32":
            await self.transition(item, "unknown")
            return
        if not self.events.store.ready:
            status = "unknown" if time.time() >= item["due_at"] + DELIVERY_WINDOW else "sending"
            await self.transition(item, status, channel="esp32", job_id=item["job_id"], wait=RETRY_SECONDS)
            return
        job_id = item["job_id"]
        try:
            if not job_id:
                document = self.notification(item)
                duplicate = await self.events.store.duplicate(
                    document["event_id"], request_fingerprint(document), source="reminder")
                if duplicate is None:
                    await self.transition(item, "unknown")
                    return
                job_id = duplicate["job_id"]
            job = await self.events.store.get(job_id, source="reminder")
        except EventError as error:
            if error.code != "event_not_found":
                await self.transition(item, "sending", channel="esp32", job_id=job_id, wait=RETRY_SECONDS)
            else:
                await self.transition(item, "unknown")
            return
        if job["status"] in {"queued", "delivering"}:
            await self.transition(item, "sending", channel="esp32", job_id=job_id, wait=3)
        elif job["status"] == "expired" and time.time() < item["due_at"] + DELIVERY_WINDOW:
            # A fila só expira jobs que ainda não começaram a entrega.
            await self.transition(item, "scheduled", wait=RETRY_SECONDS, retry=True)
        else:
            status = {"played": "delivered", "failed": "failed", "expired": "expired"}.get(job["status"], "unknown")
            await self.transition(item, status)

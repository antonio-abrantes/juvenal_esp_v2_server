"""Fila SQLite privada e registro durável dos resultados de ação e entrega."""

import asyncio
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import uuid4

from diagnostics import PANEL_LOG
from events_schema import EventError

logger = logging.getLogger(__name__)
SCHEMA_VERSION = 1
RESULT_LEVEL = {"failed": logging.ERROR, "unknown": logging.WARNING, "expired": logging.WARNING}


def utc_text(stamp):
    if stamp is None:
        return None
    return datetime.fromtimestamp(stamp, timezone.utc).isoformat().replace("+00:00", "Z")


class EventsStore:
    def __init__(self, data_dir, config):
        self.path = data_dir / "events" / "events.sqlite3"
        self.config = config
        self.ready = False
        self.closing = False
        self.error = ""
        self.pending_jobs = 0
        self._executor = None
        self._connection = None
        self._pending = set()

    async def _call(self, operation, *args, internal=False):
        if self._executor is None or self.closing and not internal:
            raise EventError("events_store_unavailable", 503, 5)
        # Cancelamento do HTTP não libera capacidade de trabalho SQL ainda em execução.
        if len(self._pending) >= 8 and not internal:
            raise EventError("events_store_busy", 503, 2)
        future = asyncio.get_running_loop().run_in_executor(self._executor, operation, *args)
        self._pending.add(future)

        def finished(item):
            self._pending.discard(item)
            if not item.cancelled():
                item.exception()

        future.add_done_callback(finished)
        return await asyncio.shield(future)

    @contextmanager
    def _transaction(self):
        connection = self._connection
        connection.execute("BEGIN IMMEDIATE")
        try:
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise

    def _sweep(self, now):
        # Expiração de fila não representa efeito iniciado ou tentativa de entrega.
        connection = self._connection
        with self._transaction():
            expired = connection.execute("""SELECT job_id FROM events
                WHERE status='queued' AND expires_at<=?""", (now,)).fetchall()
            connection.execute("""UPDATE events SET status='expired',
                error='event_expired', finished_at=expires_at, updated_at=?, payload_json=NULL,
                action_code=CASE WHEN action_status='pending' THEN 'event_expired' ELSE action_code END,
                action_status=CASE WHEN action_status='pending' THEN 'not_executed' ELSE action_status END,
                delivery_status=CASE WHEN kind='command' AND action_status<>'pending'
                    THEN 'expired' ELSE delivery_status END
                WHERE status='queued' AND expires_at<=?""", (now, now))
            connection.execute("DELETE FROM events WHERE finished_at IS NOT NULL AND finished_at<=?",
                               (now - self.config.retention_days * 86400,))
            connection.execute("""DELETE FROM event_prepared WHERE job_id IN
                (SELECT job_id FROM events WHERE finished_at IS NOT NULL)""")
        for row in expired:
            logger.warning("Evento %s: fila=expired; prazo atingido", row["job_id"], extra=PANEL_LOG)
        self.pending_jobs = connection.execute(
            "SELECT COUNT(*) FROM events WHERE finished_at IS NULL").fetchone()[0]

    def _open(self):
        # Import opcional: instalações sem sqlite3 degradam só a capacidade de eventos.
        import sqlite3
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if os.name != "nt":
            os.chmod(self.path.parent, 0o700)
        descriptor = os.open(self.path, os.O_CREAT | os.O_WRONLY, 0o600)
        os.close(descriptor)
        if os.name != "nt":
            os.chmod(self.path, 0o600)
        connection = sqlite3.connect(self.path, timeout=2, isolation_level=None)
        self._connection = connection
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout=2000")
        connection.execute("PRAGMA foreign_keys=ON")
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if version not in {0, SCHEMA_VERSION}:
            raise EventError("events_schema_unsupported", 503)
        # Journal convencional simplifica persistência/backup nativo; não exige WAL.
        connection.execute("PRAGMA journal_mode=DELETE")
        connection.execute("PRAGMA synchronous=FULL")
        with self._transaction():
            connection.execute("""CREATE TABLE IF NOT EXISTS events (
                job_id TEXT PRIMARY KEY,
                source TEXT NOT NULL,
                event_id TEXT NOT NULL,
                payload_hash TEXT NOT NULL,
                request_hash TEXT NOT NULL,
                payload_json TEXT,
                kind TEXT NOT NULL,
                device_id TEXT NOT NULL,
                expression TEXT NOT NULL,
                humanize INTEGER,
                received_at REAL NOT NULL,
                expires_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                status TEXT NOT NULL,
                action_status TEXT NOT NULL,
                action_code TEXT,
                delivery_status TEXT NOT NULL,
                error TEXT NOT NULL DEFAULT '',
                effect_started_at REAL,
                finished_at REAL,
                UNIQUE(source, event_id)
            )""")
            connection.execute("CREATE INDEX IF NOT EXISTS events_expiry ON events(status, expires_at)")
            connection.execute("CREATE INDEX IF NOT EXISTS events_retention ON events(finished_at)")
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(events)")}
            if "humanization" not in columns:
                connection.execute("ALTER TABLE events ADD COLUMN humanization TEXT")
            if "action_code" not in columns:
                connection.execute("ALTER TABLE events ADD COLUMN action_code TEXT")
            connection.execute("""CREATE TABLE IF NOT EXISTS event_control_attempts (
                job_id TEXT PRIMARY KEY REFERENCES events(job_id) ON DELETE CASCADE,
                attempts INTEGER NOT NULL,
                retry_at REAL NOT NULL
            )""")
            connection.execute("""DELETE FROM event_control_attempts WHERE NOT EXISTS (
                SELECT 1 FROM events WHERE events.job_id=event_control_attempts.job_id
            )""")
            connection.execute("""CREATE TABLE IF NOT EXISTS event_prepared (
                job_id TEXT PRIMARY KEY REFERENCES events(job_id) ON DELETE CASCADE,
                text TEXT NOT NULL, humanization TEXT NOT NULL, local_date TEXT NOT NULL
            )""")
            connection.execute("PRAGMA user_version=1")
            now = time.time()
            connection.execute("""UPDATE events SET status='unknown',action_status='unknown',
                action_code='event_action_interrupted',delivery_status='not_requested',
                error='event_action_interrupted',finished_at=?,updated_at=?,payload_json=NULL
                WHERE status='executing' AND action_status='executing'""", (now, now))
            connection.execute("""UPDATE events SET status='unknown',
                delivery_status='unknown', error='events_interrupted_unknown', finished_at=?, updated_at=?,
                payload_json=NULL WHERE finished_at IS NULL
                AND (effect_started_at IS NOT NULL OR status='delivering')""", (now, now))
            connection.execute("""UPDATE events SET status='queued', updated_at=?
                WHERE status IN ('preparing','offered') AND effect_started_at IS NULL
                AND finished_at IS NULL""", (now,))
        self._sweep(time.time())

    def _guard(self, operation, *args):
        try:
            result = operation(*args)
            self.error = ""
            return result
        except EventError:
            raise
        except Exception as error:
            self.error = "events_storage_unavailable"
            logger.warning("Armazenamento de eventos indisponível (%s); sem expor dados/SQL",
                           type(error).__name__, extra=PANEL_LOG)
            raise EventError(self.error, 503, 5) from None

    async def start(self):
        try:
            self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="juvenal-events")
            await self._call(self._guard, self._open, internal=True)
            self.ready = True
        except EventError as error:
            self.error = error.code
            await self.close()
        except Exception as error:
            self.error = "events_storage_unavailable"
            logger.warning("Não foi possível iniciar o worker de eventos (%s)", type(error).__name__)
            await self.close()

    def _insert(self, submission, source):
        now = time.time()
        self._sweep(now)
        document = submission.document
        with self._transaction() as connection:
            previous = connection.execute(
                "SELECT job_id,status,payload_hash,request_hash FROM events WHERE source=? AND event_id=?",
                (source, document["event_id"])).fetchone()
            if previous is not None:
                if (previous["payload_hash"] != submission.payload_hash
                        and previous["request_hash"] != submission.request_hash):
                    raise EventError("event_id_conflict", 409)
                return {"job_id": previous["job_id"], "status": previous["status"], "duplicate": True}
            count = connection.execute(
                "SELECT COUNT(*) FROM events WHERE finished_at IS NULL").fetchone()[0]
            if count >= self.config.queue_max:
                raise EventError("queue_full", 503, 5)
            job_id = uuid4().hex
            connection.execute("""INSERT INTO events (
                job_id,source,event_id,payload_hash,request_hash,payload_json,kind,device_id,
                expression,humanize,received_at,expires_at,updated_at,status,action_status,delivery_status)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,'queued',?,'not_started')""",
                (job_id, source, document["event_id"], submission.payload_hash, submission.request_hash,
                 submission.payload_json, document["kind"], document["device_id"], document["expression"],
                 int(document["humanize"]) if "humanize" in document else None,
                 now, now + document["expires_in_seconds"], now,
                 "pending" if document["kind"] == "command" else "not_requested"))
        self.pending_jobs = count + 1
        return {"job_id": job_id, "status": "queued", "duplicate": False}

    async def submit(self, submission, *, source="default"):
        return await self._call(self._guard, self._insert, submission, source)

    def _duplicate(self, event_id, request_hash, source):
        self._sweep(time.time())
        row = self._connection.execute("""SELECT job_id,status FROM events
            WHERE source=? AND event_id=? AND request_hash=?""",
            (source, event_id, request_hash)).fetchone()
        return ({"job_id": row["job_id"], "status": row["status"], "duplicate": True}
                if row is not None else None)

    async def duplicate(self, event_id, request_hash, *, source="default"):
        return await self._call(self._guard, self._duplicate, event_id, request_hash, source)

    def _read(self, job_id, source):
        self._sweep(time.time())
        row = self._connection.execute(
            """SELECT job_id,event_id,kind,device_id,expression,humanize,received_at,expires_at,
                updated_at,finished_at,status,action_status,action_code,delivery_status,error,payload_json,humanization
                FROM events WHERE job_id=? AND source=?""", (job_id, source)).fetchone()
        if row is None:
            raise EventError("event_not_found", 404)
        result = {key: row[key] for key in (
            "job_id", "event_id", "kind", "device_id", "expression", "status",
            "action_status", "delivery_status")}
        if row["kind"] == "command":
            result["action_code"] = row["action_code"]
        result["humanize"] = bool(row["humanize"]) if row["humanize"] is not None else None
        result["error"] = row["error"] or None
        result["humanization"] = row["humanization"]
        for key in ("received_at", "expires_at", "updated_at", "finished_at"):
            result[key] = utc_text(row[key])
        if self.config.log_content and row["payload_json"] is not None:
            import json
            result["content"] = json.loads(row["payload_json"])
        return result

    async def get(self, job_id, *, source="default"):
        return await self._call(self._guard, self._read, job_id, source)

    def _next_command(self):
        row = self._connection.execute("""SELECT job_id,payload_json,expires_at FROM events
            WHERE kind='command' AND status='queued' AND action_status='pending' AND expires_at>?
            ORDER BY received_at,rowid LIMIT 1""", (time.time(),)).fetchone()
        return dict(row) if row is not None else None

    async def next_command(self):
        return await self._call(self._guard, self._next_command)

    def _begin_action(self, job_id):
        now = time.time()
        with self._transaction() as connection:
            changed = connection.execute("""UPDATE events SET status='executing',
                action_status='executing',updated_at=? WHERE job_id=? AND kind='command'
                AND status='queued' AND action_status='pending' AND expires_at>?""", (now, job_id, now))
            return changed.rowcount == 1

    async def begin_action(self, job_id):
        return await self._call(self._guard, self._begin_action, job_id)

    def _finish_action(self, job_id, action_status, code, speech):
        now = time.time()
        with self._transaction() as connection:
            row = connection.execute("""SELECT expires_at FROM events WHERE job_id=?
                AND status='executing' AND action_status='executing'""", (job_id,)).fetchone()
            if row is None:
                return False
            if speech and row["expires_at"] > now:
                status, delivery, error = "queued", "not_started", ""
                connection.execute("""INSERT INTO event_prepared(job_id,text,humanization,local_date)
                    VALUES(?,?,'direct','')""", (job_id, speech))
            elif speech:
                status, delivery, error = "expired", "expired", "event_expired"
            elif action_status == "accepted_external":
                status, delivery, error = "accepted_external", "accepted_external", ""
            else:
                status = "unknown" if action_status == "unknown" else "failed"
                delivery, error = "not_requested", code
            finished = None if status == "queued" else now
            connection.execute("""UPDATE events SET status=?,action_status=?,action_code=?,
                delivery_status=?,error=?,finished_at=?,updated_at=? WHERE job_id=?""",
                (status, action_status, code, delivery, error, finished, now, job_id))
        if finished is not None:
            self.pending_jobs = max(0, self.pending_jobs - 1)
        logger.log(RESULT_LEVEL.get(status, logging.INFO),
                   "Evento %s: ação=%s; entrega=%s; fila=%s; motivo=%s",
                   job_id, action_status, delivery, status, code, extra=PANEL_LOG)
        return True

    async def finish_action(self, job_id, action_status, code, speech=""):
        return await self._call(self._guard, self._finish_action, job_id, action_status, code, speech)

    def _take_control_offer(self, device_id, expressions, playback, delivery):
        if not expressions:
            return None
        now = time.time()
        slots = ",".join("?" for _ in expressions)
        with self._transaction() as connection:
            row = connection.execute(f"""SELECT e.job_id,e.kind,e.expression,e.expires_at,
                e.payload_json,e.received_at,p.text AS prepared_text,p.humanization,p.local_date,
                CASE WHEN e.delivery_status='control_confirmed' THEN 0 ELSE COALESCE(a.attempts,0) END AS attempts
                FROM events AS e
                LEFT JOIN event_control_attempts AS a ON a.job_id=e.job_id
                LEFT JOIN event_prepared AS p ON p.job_id=e.job_id
                WHERE e.device_id=? AND e.status='queued'
                AND (e.delivery_status='not_started' OR (? AND e.delivery_status='control_confirmed'))
                AND e.expires_at>? AND (e.kind='reaction' OR (? AND (
                    e.kind='notification' OR (e.kind='command' AND ? AND p.text IS NOT NULL))))
                AND e.expression IN ({slots})
                AND (e.delivery_status='control_confirmed' OR (COALESCE(a.attempts,0)<3 AND COALESCE(a.retry_at,0)<=?))
                ORDER BY e.received_at,e.rowid LIMIT 1""",
                (device_id, int(delivery), now, int(playback), int(delivery),
                 *expressions, now)).fetchone()
            if row is None:
                return None
            attempts = row["attempts"] + 1
            connection.execute("""INSERT INTO event_control_attempts(job_id,attempts,retry_at)
                VALUES(?,?,?) ON CONFLICT(job_id) DO UPDATE SET
                attempts=excluded.attempts,retry_at=excluded.retry_at""",
                (row["job_id"], attempts, now + 5 + 2 ** attempts))
            if delivery:
                connection.execute("""UPDATE events SET delivery_status='not_started',updated_at=?
                    WHERE job_id=?""", (now, row["job_id"]))
            return dict(row)

    async def take_control_offer(self, device_id, expressions, playback, delivery=False):
        return await self._call(self._guard, self._take_control_offer, device_id, expressions, playback, delivery)

    def _confirm_control_offer(self, job_id):
        now = time.time()
        with self._transaction() as connection:
            result = connection.execute("""UPDATE events SET delivery_status='control_confirmed',
                updated_at=? WHERE job_id=? AND status='queued' AND delivery_status='not_started'
                AND expires_at>?""", (now, job_id, now))
            return result.rowcount == 1

    async def confirm_control_offer(self, job_id):
        return await self._call(self._guard, self._confirm_control_offer, job_id)

    def _save_prepared(self, job_id, text, mode, local_date):
        with self._transaction() as connection:
            connection.execute("""INSERT INTO event_prepared(job_id,text,humanization,local_date)
                SELECT job_id,?,?,? FROM events WHERE job_id=? AND status='queued'
                ON CONFLICT(job_id) DO UPDATE SET text=excluded.text,
                    humanization=excluded.humanization,local_date=excluded.local_date""",
                (text, mode, local_date, job_id))
            connection.execute("UPDATE events SET humanization=? WHERE job_id=? AND status='queued'",
                               (mode, job_id))

    async def save_prepared(self, job_id, text, mode, local_date):
        await self._call(self._guard, self._save_prepared, job_id, text, mode, local_date)

    def _begin_effect(self, job_id):
        now = time.time()
        with self._transaction() as connection:
            changed = connection.execute("""UPDATE events SET status='delivering',delivery_status='delivering',
                humanization=CASE WHEN kind='notification' AND humanize=0 THEN 'direct' ELSE humanization END,
                effect_started_at=?,updated_at=? WHERE job_id=? AND status='queued' AND expires_at>?""",
                (now, now, job_id, now))
            return changed.rowcount == 1

    async def begin_effect(self, job_id):
        return await self._call(self._guard, self._begin_effect, job_id)

    def _finish_delivery(self, job_id, status, error):
        now = time.time()
        with self._transaction() as connection:
            changed = connection.execute("""UPDATE events SET status=?,delivery_status=?,error=?,
                updated_at=?,finished_at=? WHERE job_id=? AND
                (status='delivering' OR (status='queued' AND ?='failed'))""",
                (status, status, error, now, now, job_id, status))
            if changed.rowcount:
                connection.execute("DELETE FROM event_prepared WHERE job_id=?", (job_id,))
        if changed.rowcount:
            self.pending_jobs = max(0, self.pending_jobs - 1)
            logger.log(RESULT_LEVEL.get(status, logging.INFO), "Evento %s: entrega=%s; motivo=%s",
                       job_id, status, error or "none", extra=PANEL_LOG)
        return changed.rowcount == 1

    async def finish_delivery(self, job_id, status, error=""):
        return await self._call(self._guard, self._finish_delivery, job_id, status, error)

    async def maintain(self):
        await self._call(self._guard, self._sweep, time.time())

    def _close(self):
        if self._connection is not None:
            self._connection.close()
            self._connection = None

    async def close(self):
        self.closing = True
        self.ready = False
        if self._executor is None:
            return
        try:
            await asyncio.wait_for(self._call(self._close, internal=True), 10)
        except (EventError, TimeoutError):
            logger.warning("Encerramento do worker de eventos pendente; sem repetir operações")
        finally:
            # O fechamento está enfileirado depois das operações SQL já submetidas.
            self._executor.shutdown(wait=False)
            self._executor = None

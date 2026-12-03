"""Cópia limitada dos logs técnicos selecionados para o painel."""

import asyncio
import logging
import os
import time
from contextlib import asynccontextmanager, closing, contextmanager
from queue import Empty, Full, Queue

from config import integer
from diagnostics import redact_text

try:
    import sqlite3
except ImportError:
    sqlite3 = None

STORAGE_ERRORS = (OSError, sqlite3.Error) if sqlite3 else (OSError,)

SOURCES = {
    "juvenal": "servidor",
    "conversation": "conversa",
    "voice_opening": "conversa",
    "transcriber": "audio",
    "esp_transport": "esp",
    "device_control": "esp",
    "events_store": "eventos",
    "events_api": "eventos",
    "notification_transport": "eventos",
    "tools.hass_client": "home_assistant",
}
LEVELS = ("INFO", "WARNING", "ERROR")
PAGE_SIZE = 40
MAX_RECORDS = 4096
DB_PAGE_SIZE = 4096
DB_PAGES = 1536
STORAGE_LIMIT = 16 * 1024 * 1024
MAX_RETENTION_DAYS = 90
DEFAULT_RETENTION_DAYS = 7


class DiagnosticHandler(logging.Handler):
    def __init__(self):
        super().__init__(logging.INFO)
        self.queue = Queue(maxsize=512)
        self.dropped = 0

    def discard(self, count):
        with self.lock:
            self.dropped += count

    def emit(self, record):
        source = SOURCES.get(record.name)
        marked = getattr(record, "panel_diagnostic", False)
        if not source or not marked:
            return
        template, args = (record.msg, record.args) if marked is True else (marked, ())
        try:
            self.queue.put_nowait((record.created, record.levelno, source, template, args))
        except Full:
            self.dropped += 1

    def drain(self):
        batch = []
        while len(batch) < self.queue.maxsize:
            try:
                created, levelno, source, template, args = self.queue.get_nowait()
            except Empty:
                break
            try:
                text, _ = redact_text(template % args if args else template, limit=512)
                message = " ".join(text.split()).encode("utf-8")[:480].decode("utf-8", "ignore")
                level = "ERROR" if levelno >= logging.ERROR else logging.getLevelName(levelno)
                batch.append((int(created * 1000), level, source, message))
            except (ValueError, TypeError):
                self.discard(1)
        return batch


class PanelDiagnostics:
    def __init__(self, data_dir):
        self.path = data_dir / "diagnostics" / "panel.sqlite3"
        self.handler = DiagnosticHandler()
        self.lock = asyncio.Lock()
        self.ready = False
        try:
            self.base_days = integer("DIAGNOSTICS_RETENTION_DAYS", DEFAULT_RETENTION_DAYS,
                                     MAX_RETENTION_DAYS)
        except ValueError:
            self.base_days = DEFAULT_RETENTION_DAYS
            logging.getLogger("juvenal").warning("Retenção de diagnóstico inválida; usando 7 dias.")

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path, timeout=1)) as db:
            db.row_factory = sqlite3.Row
            db.execute(f"PRAGMA page_size={DB_PAGE_SIZE}")
            page_size = db.execute("PRAGMA page_size").fetchone()[0]
            max_pages = db.execute(f"PRAGMA max_page_count={DB_PAGES}").fetchone()[0]
            if page_size != DB_PAGE_SIZE or max_pages > DB_PAGES:
                raise sqlite3.OperationalError("diagnostic_storage_limit")
            db.execute("PRAGMA temp_store=MEMORY")
            db.execute("PRAGMA secure_delete=ON")
            db.create_function("fold", 1, str.casefold, deterministic=True)
            yield db

    def initialize(self):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(self.path, os.O_CREAT | os.O_WRONLY, 0o600)
        os.close(fd)
        with self.connect() as db, db:
            db.execute("PRAGMA journal_mode=DELETE")
            db.execute("""CREATE TABLE IF NOT EXISTS entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT, stamp INTEGER NOT NULL,
                level TEXT NOT NULL, source TEXT NOT NULL, message TEXT NOT NULL)""")
            db.execute("CREATE INDEX IF NOT EXISTS entries_order ON entries(stamp DESC, id DESC)")
            db.execute("""CREATE TABLE IF NOT EXISTS retention (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                days INTEGER NOT NULL CHECK (days BETWEEN 1 AND 90))""")

    def retention(self, db):
        row = db.execute("SELECT days FROM retention WHERE id=1").fetchone()
        return (row["days"], "panel") if row else (self.base_days, "base")

    @staticmethod
    def cutoff(days):
        return int((time.time() - days * 86400) * 1000)

    def purge(self, db, days):
        db.execute("DELETE FROM entries WHERE stamp < ?", (self.cutoff(days),))

    def flush(self, purge_due):
        batch = self.handler.drain()
        if not batch and not purge_due:
            return
        try:
            with self.connect() as db, db:
                days, _ = self.retention(db)
                cutoff = self.cutoff(days)
                if purge_due:
                    self.purge(db, days)
                if batch:
                    db.executemany("INSERT INTO entries(stamp, level, source, message) VALUES (?,?,?,?)",
                                   (row for row in batch if row[0] >= cutoff))
                    db.execute("""DELETE FROM entries WHERE (stamp, id) <= (
                        SELECT stamp, id FROM entries ORDER BY stamp DESC, id DESC LIMIT 1 OFFSET ?)""",
                               (MAX_RECORDS,))
        except STORAGE_ERRORS:
            self.handler.discard(len(batch))
            raise

    def summary(self, db):
        days, source = self.retention(db)
        used = db.execute("PRAGMA page_count").fetchone()[0] * DB_PAGE_SIZE
        return {"days": days, "source": source, "base_days": self.base_days,
                "max_days": MAX_RETENTION_DAYS, "used_bytes": used,
                "limit_bytes": STORAGE_LIMIT, "max_records": MAX_RECORDS,
                "dropped": self.handler.dropped}

    def storage_summary(self):
        with self.connect() as db:
            return self.summary(db)

    def page(self, hours, level, source, search, cursor):
        with self.connect() as db, db:
            db.execute("BEGIN")
            summary = self.summary(db)
            cutoff = self.cutoff(summary["days"])
            if hours:
                cutoff = max(cutoff, self.cutoff(hours / 24))
            filters, values = ["stamp >= ?"], [cutoff]
            if level:
                filters.append("level = ?")
                values.append(level)
            if source:
                filters.append("source = ?")
                values.append(source)
            if search:
                filters.append("instr(fold(message), ?) > 0")
                values.append(search.casefold())
            if cursor:
                filters.append("(stamp, id) < (?, ?)")
                values.extend(cursor)
            where = " AND ".join(filters)
            rows = db.execute(f"""SELECT id, stamp, level, source, message FROM entries
                WHERE {where} ORDER BY stamp DESC, id DESC LIMIT ?""", (*values, PAGE_SIZE + 1)).fetchall()
            entries = [dict(row) for row in rows[:PAGE_SIZE]]
            for entry in entries:
                entry["message"], _ = redact_text(entry["message"], limit=480)
            next_cursor = None
            if len(rows) > PAGE_SIZE:
                last = entries[-1]
                next_cursor = f"{last['stamp']}:{last['id']}"
            return {"entries": entries, "next_cursor": next_cursor, "retention": summary}

    def set_retention(self, days):
        with self.connect() as db, db:
            if days is None:
                db.execute("DELETE FROM retention WHERE id=1")
            else:
                db.execute("""INSERT INTO retention(id, days) VALUES (1, ?)
                    ON CONFLICT(id) DO UPDATE SET days=excluded.days""", (days,))
            self.purge(db, self.retention(db)[0])
            return self.summary(db)

    async def call(self, operation, *args):
        async with self.lock:
            work = asyncio.create_task(asyncio.to_thread(operation, *args))
            try:
                return await asyncio.shield(work)
            except asyncio.CancelledError:
                await asyncio.gather(work, return_exceptions=True)
                raise

    async def collect(self):
        if sqlite3 is None:
            return
        next_purge = 0
        while True:
            try:
                if not self.ready:
                    await self.call(self.initialize)
                    next_purge = 0
                now = time.monotonic()
                await self.call(self.flush, now >= next_purge)
                if now >= next_purge:
                    next_purge = now + 60
                self.ready = True
            except STORAGE_ERRORS:
                self.ready = False
            await asyncio.sleep(1 if self.ready else 5)

    @asynccontextmanager
    async def capture(self):
        root = logging.getLogger()
        root.addHandler(self.handler)
        collector = asyncio.create_task(self.collect(), name="panel-diagnostics")
        try:
            yield
        finally:
            root.removeHandler(self.handler)
            collector.cancel()
            await asyncio.gather(collector, return_exceptions=True)
            try:
                if self.ready:
                    await self.call(self.flush, False)
            except STORAGE_ERRORS:
                pass
            finally:
                self.ready = False

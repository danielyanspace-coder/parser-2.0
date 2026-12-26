"""Private, human-reviewed incident reports. Never contacts reported domains."""
import hashlib
import hmac
import re
import sqlite3
import time
from pathlib import Path
from contextlib import contextmanager

CATEGORIES = {"phishing", "impersonation", "fake-shop", "other"}
STATUSES = {"new", "reviewing", "closed"}
DOMAIN = re.compile(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")

class RateLimit(Exception):
    pass

class Store:
    def __init__(self, path: str, secret: str):
        if len(secret) < 32:
            raise ValueError("REPORT_SECRET must contain at least 32 characters")
        self.path, self.secret = path, secret.encode()
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
            CREATE TABLE IF NOT EXISTS reports (
                id INTEGER PRIMARY KEY, actor TEXT NOT NULL, category TEXT NOT NULL,
                domain TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'new',
                created INTEGER NOT NULL, updated INTEGER NOT NULL,
                UNIQUE(actor, category, domain)
            );
            CREATE INDEX IF NOT EXISTS reports_actor_created ON reports(actor, created);
            CREATE TABLE IF NOT EXISTS audit (
                id INTEGER PRIMARY KEY, report_id INTEGER NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
                old_status TEXT NOT NULL, new_status TEXT NOT NULL,
                reason TEXT NOT NULL, created INTEGER NOT NULL
            );
            """)
    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()
    def submit(self, telegram_id: int, category: str, domain: str):
        if telegram_id <= 0 or category not in CATEGORIES:
            raise ValueError("invalid actor or category")
        domain = domain.strip().lower()
        if not DOMAIN.fullmatch(domain):
            raise ValueError("provide a domain only, not a URL or payment detail")
        actor = hmac.new(self.secret, str(telegram_id).encode(), hashlib.sha256).hexdigest()
        now = int(time.time())
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT id FROM reports WHERE actor=? AND category=? AND domain=?", (actor, category, domain)).fetchone()
            if existing:
                return existing["id"], False
            count = db.execute("SELECT count(*) FROM reports WHERE actor=? AND created>=?", (actor, now-86400)).fetchone()[0]
            if count >= 10:
                raise RateLimit()
            row = db.execute("INSERT INTO reports(actor, category, domain, created, updated) VALUES(?,?,?,?,?)", (actor, category, domain, now, now))
            return row.lastrowid, True
    def list(self, status=None, limit=100, offset=0):
        with self.connect() as db:
            query = "SELECT id, category, domain, status, created, updated FROM reports"
            args = []
            if status:
                if status not in STATUSES:
                    raise ValueError("invalid status")
                query += " WHERE status=?"
                args.append(status)
            return [dict(row) for row in db.execute(query+" ORDER BY id DESC LIMIT ? OFFSET ?", (*args, limit, offset))]
    def change(self, report_id: int, status: str, reason: str):
        if status not in STATUSES or not 1 <= len(reason.strip()) <= 250:
            raise ValueError("invalid status or reason")
        now = int(time.time())
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT status FROM reports WHERE id=?", (report_id,)).fetchone()
            if not row:
                raise KeyError(report_id)
            if row["status"] == status:
                return False
            db.execute("UPDATE reports SET status=?, updated=? WHERE id=?", (status, now, report_id))
            db.execute("INSERT INTO audit(report_id,old_status,new_status,reason,created) VALUES(?,?,?,?,?)", (report_id,row["status"],status,reason.strip(),now))
            return True
    def purge(self, days=90):
        if days < 1:
            raise ValueError("invalid retention")
        with self.connect() as db:
            return db.execute("DELETE FROM reports WHERE created<?", (int(time.time())-days*86400,)).rowcount
    def health(self):
        with self.connect() as db:
            return db.execute("SELECT 1").fetchone()[0] == 1

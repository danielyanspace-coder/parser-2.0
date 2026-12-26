"""Durable, offline fixture queue and accounting in non-monetary test credits."""
from contextlib import contextmanager
from dataclasses import dataclass
import sqlite3
import time
import uuid
from pathlib import Path
from .providers import FIXTURES, Status

class InvalidRequest(ValueError): pass
class InsufficientCredits(InvalidRequest): pass
class Conflict(InvalidRequest): pass

SCHEMA = '''
CREATE TABLE IF NOT EXISTS accounts (
 id TEXT PRIMARY KEY, available INTEGER NOT NULL DEFAULT 0 CHECK(available>=0),
 held INTEGER NOT NULL DEFAULT 0 CHECK(held>=0));
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value INTEGER NOT NULL);
INSERT OR IGNORE INTO settings VALUES ('price',20),('paused',0);
CREATE TABLE IF NOT EXISTS batches (
 id TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES accounts(id),
 request_key TEXT NOT NULL, created INTEGER NOT NULL,
 UNIQUE(account_id,request_key));
CREATE TABLE IF NOT EXISTS tasks (
 id INTEGER PRIMARY KEY, batch_id TEXT NOT NULL REFERENCES batches(id),
 position INTEGER NOT NULL, fixture TEXT NOT NULL, price INTEGER NOT NULL CHECK(price>0),
 state TEXT NOT NULL CHECK(state IN ('queued','running','done')),
 result TEXT CHECK(result IN ('OK','RISK','UNAVAILABLE')),
 lease TEXT, expires INTEGER, attempts INTEGER NOT NULL DEFAULT 0,
 UNIQUE(batch_id,position));
CREATE INDEX IF NOT EXISTS tasks_queue ON tasks(state,id);
CREATE TABLE IF NOT EXISTS ledger (
 id INTEGER PRIMARY KEY, account_id TEXT NOT NULL REFERENCES accounts(id),
 key TEXT NOT NULL UNIQUE, kind TEXT NOT NULL,
 available_delta INTEGER NOT NULL, held_delta INTEGER NOT NULL,
 reason TEXT NOT NULL, created INTEGER NOT NULL);
'''

@dataclass(frozen=True, slots=True)
class Claim:
    id: int
    fixture: str
    lease: str

class Store:
    def __init__(self, path: str | Path):
        self.path = str(path)
        with self.connect() as con:
            con.execute('PRAGMA journal_mode=WAL')
            con.executescript(SCHEMA)

    @contextmanager
    def connect(self):
        con = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        con.row_factory = sqlite3.Row
        con.execute('PRAGMA foreign_keys=ON')
        try: yield con
        finally: con.close()

    @contextmanager
    def tx(self):
        with self.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            try:
                yield con
                con.commit()
            except BaseException:
                con.rollback()
                raise

    @staticmethod
    def _entry(con, account, key, kind, a, h, reason):
        old = con.execute('SELECT account_id,kind,available_delta,held_delta,reason FROM ledger WHERE key=?',(key,)).fetchone()
        if old is not None:
            if tuple(old) != (account,kind,a,h,reason): raise Conflict('idempotency mismatch')
            return False
        con.execute('INSERT OR IGNORE INTO accounts(id) VALUES (?)',(account,))
        changed = con.execute('''UPDATE accounts SET available=available+?,held=held+?
            WHERE id=? AND available+?>=0 AND held+?>=0''',(a,h,account,a,h)).rowcount
        if changed != 1: raise InsufficientCredits('insufficient test credits')
        con.execute('''INSERT INTO ledger(account_id,key,kind,available_delta,held_delta,reason,created)
            VALUES (?,?,?,?,?,?,?)''',(account,key,kind,a,h,reason,int(time.time())))
        return True

    @staticmethod
    def _account(account):
        # Identity belongs to the test harness, not a real user/account number.
        if not isinstance(account,str) or not account.startswith('test-') or len(account)>64 or not account[5:].isalnum() or not account[5:].isascii():
            raise InvalidRequest('expected synthetic test identity')

    @staticmethod
    def _key(key):
        if not isinstance(key,str) or not key or len(key)>64 or not key.isascii() or not all(c.isalnum() or c in '-_' for c in key):
            raise InvalidRequest('invalid test request key')

    def credit(self, account, amount, key):
        self._account(account); self._key(key)
        if type(amount) is not int or not 1<=amount<=100000: raise InvalidRequest('invalid test credit amount')
        with self.tx() as con:
            return self._entry(con,account,'credit:'+key,'test_credit',amount,0,'synthetic test credit')

    def balance(self, account):
        self._account(account)
        with self.connect() as con:
            row=con.execute('SELECT available,held FROM accounts WHERE id=?',(account,)).fetchone()
            return dict(row) if row else {'available':0,'held':0}

    def settings(self, *, price=None, paused=None):
        if price is not None and (type(price) is not int or not 1<=price<=10000): raise InvalidRequest('invalid price')
        if paused is not None and type(paused) is not bool: raise InvalidRequest('invalid pause')
        with self.tx() as con:
            if price is not None: con.execute("UPDATE settings SET value=? WHERE key='price'",(price,))
            if paused is not None: con.execute("UPDATE settings SET value=? WHERE key='paused'",(int(paused),))
            return dict(con.execute('SELECT key,value FROM settings').fetchall())

    def submit(self, account, key, fixtures):
        self._account(account); self._key(key)
        if not isinstance(fixtures,list) or not 1<=len(fixtures)<=len(FIXTURES) or any(type(f) is not str or f not in FIXTURES for f in fixtures):
            raise InvalidRequest('only predefined synthetic fixture IDs are accepted')
        if len(set(fixtures))!=len(fixtures): raise InvalidRequest('duplicate fixture in batch')
        with self.tx() as con:
            old = con.execute('SELECT id FROM batches WHERE account_id=? AND request_key=?',(account,key)).fetchone()
            if old:
                batch=old['id']
                prior=[r[0] for r in con.execute('SELECT fixture FROM tasks WHERE batch_id=? ORDER BY position',(batch,))]
                if prior!=fixtures: raise Conflict('request key reused with different fixtures')
                return batch
            settings=dict(con.execute('SELECT key,value FROM settings').fetchall())
            if settings['paused']: raise InvalidRequest('test queue paused')
            price=settings['price']; batch=uuid.uuid4().hex
            self._entry(con,account,'hold:'+batch,'hold',-price*len(fixtures),price*len(fixtures),'batch reservation')
            con.execute('INSERT INTO batches VALUES (?,?,?,?)',(batch,account,key,int(time.time())))
            con.executemany("INSERT INTO tasks(batch_id,position,fixture,price,state) VALUES (?,?,?,?,'queued')",((batch,i,f,price) for i,f in enumerate(fixtures)))
            return batch

    def claim(self, seconds=30):
        if type(seconds) is not int or seconds<1: raise InvalidRequest('invalid lease')
        now=int(time.time()*1000)
        with self.tx() as con:
            if con.execute("SELECT value FROM settings WHERE key='paused'").fetchone()[0]: return None
            row=con.execute("SELECT id,fixture FROM tasks WHERE state='queued' ORDER BY id LIMIT 1").fetchone()
            if row is None: return None
            lease=uuid.uuid4().hex
            con.execute("UPDATE tasks SET state='running',lease=?,expires=?,attempts=attempts+1 WHERE id=?",(lease,now+seconds*1000,row['id']))
            return Claim(row['id'],row['fixture'],lease)

    def _finish(self, con, row, status):
        paid=status in (Status.OK,Status.RISK)
        p=row['price']
        self._entry(con,row['account_id'],f"finish:{row['id']}",'capture' if paid else 'release',0 if paid else p,-p,'task settlement')
        con.execute("UPDATE tasks SET state='done',result=?,lease=NULL,expires=NULL WHERE id=?",(str(status),row['id']))

    def finish(self, claim, status):
        status=Status(status)
        with self.tx() as con:
            row=con.execute('''SELECT t.*,b.account_id FROM tasks t JOIN batches b ON b.id=t.batch_id
                WHERE t.id=? AND t.state='running' AND t.lease=? AND t.expires>?''',(claim.id,claim.lease,int(time.time()*1000))).fetchone()
            if row is None: return False
            self._finish(con,row,status)
            return True

    def recover(self, *, now_ms=None, max_attempts=3):
        now=int(time.time()*1000) if now_ms is None else now_ms
        with self.tx() as con:
            rows=con.execute("""SELECT t.*, b.account_id FROM tasks t JOIN batches b ON b.id=t.batch_id
                WHERE t.state='running' AND t.expires<=?""",(now,)).fetchall()
            for row in rows:
                if row['attempts']>=max_attempts: self._finish(con,row,Status.UNAVAILABLE)
                else: con.execute("UPDATE tasks SET state='queued',lease=NULL,expires=NULL WHERE id=?",(row['id'],))
            return len(rows)

    def report(self, account, batch):
        self._account(account)
        with self.connect() as con:
            if not con.execute('SELECT 1 FROM batches WHERE id=? AND account_id=?',(batch,account)).fetchone(): raise InvalidRequest('batch not found')
            rows=[dict(r) for r in con.execute('SELECT position,fixture,price,state,result FROM tasks WHERE batch_id=? ORDER BY position',(batch,))]
            return {'tasks':rows,'total':len(rows),'complete':sum(r['state']=='done' for r in rows), 'spent':sum(r['price'] for r in rows if r['result'] in ('OK','RISK'))}

    def history(self, account, *, page=0, size=5):
        """Account-scoped, bounded page of synthetic batch summaries."""
        self._account(account)
        if type(page) is not int or not 0<=page<=1000 or type(size) is not int or not 1<=size<=20:
            raise InvalidRequest('invalid history page')
        with self.connect() as con:
            rows=con.execute("""SELECT b.id,b.created,COUNT(t.id) AS total,
                SUM(CASE WHEN t.state='done' THEN 1 ELSE 0 END) AS complete,
                SUM(CASE WHEN t.result IN ('OK','RISK') THEN t.price ELSE 0 END) AS spent
                FROM batches b JOIN tasks t ON t.batch_id=b.id WHERE b.account_id=?
                GROUP BY b.id ORDER BY b.created DESC,b.rowid DESC LIMIT ? OFFSET ?""",
                (account,size+1,page*size)).fetchall()
            return {'items':[dict(r) for r in rows[:size]],'page':page,'has_next':len(rows)>size}

    def audit(self):
        with self.connect() as con:
            issues=con.execute('''SELECT a.id FROM accounts a LEFT JOIN ledger l ON l.account_id=a.id GROUP BY a.id
              HAVING a.available<>COALESCE(SUM(l.available_delta),0) OR a.held<>COALESCE(SUM(l.held_delta),0)''').fetchall()
            holds=con.execute('''SELECT a.id FROM accounts a LEFT JOIN batches b ON b.account_id=a.id LEFT JOIN tasks t ON t.batch_id=b.id
                GROUP BY a.id HAVING a.held<>COALESCE(SUM(CASE WHEN t.state<>'done' THEN t.price ELSE 0 END),0)''').fetchall()
            return {'ledger_mismatches':len(issues),'hold_mismatches':len(holds)}

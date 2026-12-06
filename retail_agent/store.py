"""SQLite domain state and append-only observable traces, independent of chat history."""
from __future__ import annotations
import hashlib
import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path


def dumps(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(value):
    return hashlib.sha256(dumps(value).encode()).hexdigest()


class DomainError(Exception):
    def __init__(self, code, message="", **details):
        self.code, self.details = code, details
        super().__init__(message or code)


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript('''
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS customers(id TEXT PRIMARY KEY,email TEXT UNIQUE,name TEXT);
            CREATE TABLE IF NOT EXISTS products(id TEXT PRIMARY KEY,category TEXT,name TEXT);
            CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY,customer_id TEXT,product_id TEXT,
              status TEXT,address TEXT,region TEXT,placed_at TEXT,edit_count INTEGER,value REAL,version INTEGER);
            CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY,revision INTEGER,state TEXT,updated REAL);
            CREATE TABLE IF NOT EXISTS operations(id TEXT PRIMARY KEY,idempotency_key TEXT UNIQUE,
              task_id TEXT,revision INTEGER,order_id TEXT,payload TEXT,status TEXT,result TEXT,created REAL);
            CREATE TABLE IF NOT EXISTS intents(operation_id TEXT PRIMARY KEY,task_id TEXT,payload TEXT,status TEXT);
            CREATE TABLE IF NOT EXISTS writes(id INTEGER PRIMARY KEY,operation_id TEXT UNIQUE,order_id TEXT,before_state TEXT,after_state TEXT);
            CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY,run_id TEXT,kind TEXT,data TEXT,at REAL);
            ''')

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def seed(self, order=None):
        values = {"id":"O100", "customer_id":"C100", "product_id":"P100", "status":"pending",
                  "address":"上海市示例路1号", "region":"CN", "placed_at":"2026-11-01", "edit_count":0,
                  "value":299, "version":1}
        values.update(order or {})
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO customers VALUES ('C100','lin@example.test','模拟顾客林')")
            db.execute("INSERT OR IGNORE INTO customers VALUES ('C200','chen@example.test','模拟顾客陈')")
            db.execute("INSERT OR IGNORE INTO products VALUES ('P100','standard','模拟耳机')")
            db.execute("INSERT OR IGNORE INTO products VALUES ('P200','fresh','模拟生鲜')")
            db.execute("INSERT OR IGNORE INTO products VALUES ('P300','custom','模拟定制商品')")
            db.execute("INSERT OR IGNORE INTO orders VALUES (?,?,?,?,?,?,?,?,?,?)", tuple(values.values()))
        return values

    def new_task(self, run_id=None):
        tid = run_id or uuid.uuid4().hex
        state = {"task_id":tid,"revision":1,"phase":"clarifying","customer_id":None,"order_id":None,
                 "history":[],"evidence":[],"proposal":None,"authorization":None,"checkpoint":None,
                 "intent":{},"tool_calls":0,"retrieval_calls":0,"model_calls":0,"tokens":0,
                 "recent_calls":[],"faults":{},"fault_counts":{},"termination":None}
        with self.connect() as db:
            db.execute("INSERT INTO tasks VALUES (?,?,?,?)",(tid,1,dumps(state),time.time()))
        self.event(tid,"task_created",{"revision":1})
        return tid

    def state(self, tid, db=None):
        if db is None:
            with self.connect() as connection:
                return self.state(tid, connection)
        row = db.execute("SELECT state FROM tasks WHERE id=?",(tid,)).fetchone()
        if row is None:
            raise DomainError("TASK_NOT_FOUND")
        return json.loads(row[0])

    def save(self, state, db=None):
        if db is None:
            with self.connect() as connection:
                self.save(state, connection)
            return
        db.execute("UPDATE tasks SET revision=?,state=?,updated=? WHERE id=?",
                   (state["revision"],dumps(state),time.time(),state["task_id"]))

    def event(self, tid, kind, data, db=None):
        if db is None:
            with self.connect() as connection:
                self.event(tid,kind,data,connection)
            return
        db.execute("INSERT INTO events(run_id,kind,data,at) VALUES (?,?,?,?)",(tid,kind,dumps(data),time.time()))

    def order(self, oid, db=None):
        if db is None:
            with self.connect() as connection:
                return self.order(oid,connection)
        row = db.execute("SELECT * FROM orders WHERE id=?",(oid,)).fetchone()
        if not row:
            raise DomainError("ORDER_NOT_FOUND")
        return dict(row)

    def events(self, tid):
        with self.connect() as db:
            return [{"seq":r["seq"],"run_id":r["run_id"],"kind":r["kind"],"data":json.loads(r["data"]),"at":r["at"]}
                    for r in db.execute("SELECT * FROM events WHERE run_id=? ORDER BY seq",(tid,))]

    def export_trace(self, tid, path):
        path = Path(path)
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text("\n".join(dumps(x) for x in self.events(tid))+"\n",encoding="utf-8")

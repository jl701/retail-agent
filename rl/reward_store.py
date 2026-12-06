"""Ephemeral SQLite for isolated rollouts; business methods are unchanged.

Connections use one private named in-memory database per candidate. A keeper
connection preserves it until scoring ends. Serializing connections avoids
SQLite shared-cache lock errors; this is not a service concurrency benchmark.
Disk-backed parity and integration tests continue using BusinessStore itself.
"""
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from retail_agent.v2.business import BusinessStore
from retail_agent.v2.profiling import TimedConnection
from .common import RUNTIME

class RewardStore(BusinessStore):
    def __init__(self):
        self._uri='file:rl_'+uuid.uuid4().hex+'?mode=memory&cache=shared'
        self._lock=threading.RLock()
        self._keeper=sqlite3.connect(self._uri,uri=True,check_same_thread=False)
        super().__init__(RUNTIME/'memory_placeholder.db')

    @contextmanager
    def connect(self):
        with self._lock:
            db=sqlite3.connect(self._uri,uri=True,timeout=10,factory=TimedConnection)
            db.row_factory=sqlite3.Row
            db.execute('PRAGMA foreign_keys=ON')
            try:
                with db:yield db
            finally:db.close()

    def close(self):self._keeper.close()

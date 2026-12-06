"""Request-local SQLite instrumentation; no SQL text, arguments or credentials recorded."""
import sqlite3
import time
from contextvars import ContextVar

sql_profile=ContextVar('sql_profile',default=None)

class TimedConnection(sqlite3.Connection):
    def execute(self,sql,*args,**kwargs):
        started=time.perf_counter()
        try:return super().execute(sql,*args,**kwargs)
        finally:
            metrics=sql_profile.get()
            if metrics is not None:
                metrics.append(('begin_immediate_s' if sql.strip().upper().startswith('BEGIN IMMEDIATE') else 'sql_execute_s',time.perf_counter()-started))
    def __exit__(self,*args):
        started=time.perf_counter()
        try:return super().__exit__(*args)
        finally:
            metrics=sql_profile.get()
            if metrics is not None:metrics.append(('transaction_exit_s',time.perf_counter()-started))

def aggregate(samples):
    return {key:sum(value for name,value in samples if name==key) for key in ('begin_immediate_s','sql_execute_s','transaction_exit_s')}

"""Official DeepSeek transport with a durable, conservative RMB budget ledger.

No SDK retries: every attempt reserves its entire upper bound before transmission.
Unknown outcomes retain their full reservation, including across process restarts.
"""
from __future__ import annotations
import json
import os
import sqlite3
import time
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path
from contextlib import contextmanager
from urllib.request import Request, urlopen
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[1]
MODEL = "deepseek-flash"
PRICE_SOURCE = "https://api-docs.deepseek.com/zh-cn/quick_start/pricing/"
PRICE_VERIFIED = "2026-12-06"
MAX_INPUT = 24000


class BudgetExceeded(RuntimeError):
    pass


class ProviderError(RuntimeError):
    pass


class Ledger:
    def __init__(self, path=None, limit=50.0):
        self.path = Path(path or ROOT / "runtime" / "usage.db")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.limit = min(float(limit), 50.0)
        with self.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS usage (
              request_id TEXT PRIMARY KEY, run_id TEXT, phase TEXT, started REAL,
              reserved REAL, charge REAL, status TEXT, model TEXT, usage_json TEXT,
              latency REAL, price_json TEXT, error TEXT)""")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def reserve(self, run_id, phase, max_output, max_input=MAX_INPUT):
        # Input cap includes conservative protocol margin; all reservations use peak prices.
        if not isinstance(max_input,int) or not 1<=max_input<=128000:raise ValueError('Invalid input reservation cap')
        upper = (max_input * 2 + max_output * 8) / 1e6
        rid = uuid.uuid4().hex
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            used = db.execute("SELECT COALESCE(SUM(COALESCE(charge,reserved)),0) FROM usage").fetchone()[0]
            if used + upper > self.limit:
                raise BudgetExceeded(f"Budget guard: {used:.4f} + {upper:.4f} > {self.limit:.2f} RMB")
            db.execute("INSERT INTO usage VALUES (?,?,?,?,?,NULL,'reserved',?,NULL,NULL,NULL,NULL)",
                       (rid, run_id, phase, time.time(), upper, MODEL))
        return rid

    def settle(self, rid, response, elapsed):
        usage = response.get("usage") or {}
        if not all(k in usage for k in ("prompt_tokens", "completion_tokens")):
            self.fail(rid, "missing_usage", elapsed)
            raise ProviderError("Missing usage: reservation retained")
        prompt = int(usage["prompt_tokens"])
        output = int(usage["completion_tokens"])
        hit = min(prompt, int(usage.get("prompt_cache_hit_tokens", 0)))
        # Peak estimate always authoritative for hard-cap control; billed amount may be lower.
        prices = {"cache_hit": .04, "cache_miss": 2, "output": 8, "unit": "CNY/1M", "source": PRICE_SOURCE,
                  "verified": PRICE_VERIFIED, "basis": "conservative_peak"}
        cost = (hit * .04 + (prompt-hit)*2 + output*8) / 1e6
        with self.connect() as db:
            db.execute("UPDATE usage SET charge=?,status='settled',model=?,usage_json=?,latency=?,price_json=? WHERE request_id=?",
                       (cost, response.get("model", MODEL), json.dumps(usage), elapsed, json.dumps(prices), rid))
        return {"request_id": rid, "usage": usage, "cost_upper_cny": cost, "model": response.get("model"), "latency_s": elapsed}

    def fail(self, rid, code, elapsed):
        with self.connect() as db:
            db.execute("UPDATE usage SET status='unknown',error=?,latency=? WHERE request_id=?", (code,elapsed,rid))

    def summary(self):
        with self.connect() as db:
            rows = [dict(r) for r in db.execute("SELECT * FROM usage ORDER BY started")]
        cost = sum(r["charge"] if r["charge"] is not None else r["reserved"] for r in rows)
        return {"requests": len(rows), "conservative_spend_cny": cost, "remaining_cny": self.limit-cost,
                "unsettled": sum(r["status"] != "settled" for r in rows), "rows": rows}


class DeepSeek:
    def __init__(self, ledger=None, run_id="probe", phase="pilot", on_usage=None):
        self.ledger = ledger or Ledger()
        self.run_id, self.phase, self.on_usage = run_id, phase, on_usage

    def complete(self, messages, tools=None, max_tokens=700, thinking=False):
        key = os.environ.get("DEEPSEEK_API_KEY") or os.environ.get("INTERVIEW_API_KEY")
        if not key:
            raise ProviderError("Set DEEPSEEK_API_KEY or INTERVIEW_API_KEY in the process environment")
        body = {"model": MODEL, "messages": messages, "stream": False, "max_tokens": max_tokens,
                "thinking": {"type": "enabled" if thinking else "disabled"}, "temperature": 0}
        if tools:
            body["tools"] = tools
            body["parallel_tool_calls"] = False
        encoded = json.dumps(body, ensure_ascii=False).encode("utf-8")
        # UTF-8 byte count is deliberately stricter than token counting; reserve protocol margin.
        if len(encoded) + 2048 > MAX_INPUT:
            raise BudgetExceeded("Request exceeds conservative input byte/token cap")
        rid = self.ledger.reserve(self.run_id, self.phase, max_tokens)
        start = time.perf_counter()
        try:
            req = Request("https://api.deepseek.com/chat/completions", data=encoded,
                          headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
            with urlopen(req, timeout=60) as response:
                result = json.load(response)
        except Exception as exc:
            code = f"HTTP_{exc.code}" if isinstance(exc, HTTPError) else type(exc).__name__
            self.ledger.fail(rid, code, time.perf_counter()-start)
            # Never log request headers or vendor error bodies.
            raise ProviderError(f"DeepSeek request failed: {code}; reservation retained") from None
        meta = self.ledger.settle(rid, result, time.perf_counter()-start)
        if self.on_usage:
            self.on_usage(meta)
        return result, meta


if __name__ == "__main__":
    result, meta = DeepSeek().complete([{"role":"user","content":"Reply with READY only."}], max_tokens=16)
    report = {"verified_at": datetime.now(timezone(timedelta(hours=8))).isoformat(),
              "reply": result["choices"][0]["message"].get("content"), **meta}
    path = ROOT / "results" / "api_probe.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))

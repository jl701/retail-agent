"""Version-aware BM25 retrieval and deterministic enforcement for SIMULATED policies.

The evidence planner uses public business facets, never task labels or gold answers.
These policies are authored for this project, not represented as any company's policy.
"""
from __future__ import annotations
import json
import math
import re
from collections import Counter
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data" / "policies.json"


def tokenize(text):
    text = text.lower()
    words = re.findall(r"[a-z0-9_]+", text)
    for seq in re.findall(r"[\u4e00-\u9fff]+",text):
        words.extend(seq[i:i+2] for i in range(len(seq)-1))
    return words


class PolicyIndex:
    def __init__(self, path=DATA):
        self.docs = json.loads(Path(path).read_text(encoding="utf-8"))

    def applicable(self, date):
        return [d for d in self.docs if d["effective_from"] <= date < d["effective_to"]]

    def search(self, query, date, k=2):
        docs = self.applicable(date)
        terms = [Counter(tokenize(d["title"]+" "+d["text"]+" "+d["facet"])) for d in docs]
        avg = sum(sum(t.values()) for t in terms)/max(1,len(terms))
        scores = []
        for d, bag in zip(docs, terms):
            score = 0.0
            for q in set(tokenize(query)):
                df = sum(q in b for b in terms)
                idf = math.log(1+(len(docs)-df+.5)/(df+.5))
                tf = bag[q]
                score += idf*tf*2.2/(tf+1.2*(.25+.75*sum(bag.values())/max(1,avg)))
            scores.append((score,d))
        return [d for score,d in sorted(scores,key=lambda x:(-x[0],x[1]["id"]))[:k] if score>0]

    def needed(self, order, category):
        facets = ["status","revision_limit"]
        if order["region"] != "CN": facets.append("region")
        if category in ("fresh","custom"): facets.append(category)
        if order["value"]>=5000: facets.append("high_value")
        return facets

    def missing(self, order, category, evidence):
        valid = {d["facet"] for d in self.applicable(order["placed_at"]) if d["id"] in evidence}
        return [f for f in self.needed(order,category) if f not in valid]

    def retrieve(self, query, order, category, strategy, existing=()):
        """Same maximum 3 rounds x 2 docs for fixed_multi/adaptive; full is an upper-bound reference."""
        evidence = list(existing)
        rounds = []
        if strategy == "full":
            docs = self.applicable(order["placed_at"])
            return docs,[{"query":"FULL_POLICY","ids":[d["id"] for d in docs]}]
        fixed = [query,"订单状态 修改地址 次数 上限", "跨境 生鲜 定制 高价值 例外"]
        rewrite = {"status":"订单状态 待处理 配送 已发货 修改地址",
                   "revision_limit":"修改地址 次数 上限 revision_limit",
                   "region":"跨境 海外 region", "fresh":"生鲜 冷链 fresh",
                   "custom":"定制 custom", "high_value":"高价值 人工复核 high_value"}
        limit = 1 if strategy == "single" else 3
        for i in range(limit):
            gap = self.missing(order,category,evidence)
            q = query if i==0 else (fixed[i] if strategy=="fixed_multi" else rewrite[gap[0]])
            hits = self.search(q,order["placed_at"])
            new = [d["id"] for d in hits if d["id"] not in evidence]
            evidence.extend(new)
            rounds.append({"query":q,"ids":[d["id"] for d in hits],"new_ids":new,"missing_before":gap})
            if strategy=="adaptive" and (not self.missing(order,category,evidence) or not new): break
        return [d for d in self.applicable(order["placed_at"]) if d["id"] in evidence],rounds

    def decide(self, order, category):
        """Executable synthetic policy oracle. Do not include return values in pre-decision prompts."""
        if order["status"] != "pending": return False,"STATUS_NOT_PENDING"
        limit = 2 if order["placed_at"] < "2026-10-01" else 1
        if order["edit_count"] >= limit: return False,"EDIT_LIMIT"
        if order["region"] != "CN": return False,"CROSS_BORDER_REVIEW"
        if category == "fresh": return False,"COLD_CHAIN_LOCK"
        if category == "custom" and order["placed_at"] >= "2026-10-01": return False,"CUSTOM_LOCK"
        if order["value"] >= 5000: return False,"HIGH_VALUE_REVIEW"
        return True,"ALLOWED"

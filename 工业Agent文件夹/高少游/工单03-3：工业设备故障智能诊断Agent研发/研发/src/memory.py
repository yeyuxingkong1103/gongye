# -*- coding: utf-8 -*-
"""三级记忆：短期会话（20 条）、情景案例（相似度召回）、长期知识（版本化）。"""
from collections import deque


class ShortTerm:
    def __init__(self, size=20):
        self.buf = deque(maxlen=size)

    def add(self, item):
        self.buf.append(item)

    def all(self):
        return list(self.buf)


class Episodic:
    def __init__(self):
        self.items = []

    def add(self, case):
        self.items.append(case)

    def similar(self, asset_id, fault_code, k=2):
        hit = [c for c in self.items if c["asset_id"] == asset_id or c["fault_code"] == fault_code]
        return hit[-k:]


class LongTerm:
    def __init__(self):
        self.kb_version = "v20261127"
        self.facts = {"ERR04": "IGBT 击穿占 ERR04 案例的 62%"}

    def get(self, key, default=None):
        return self.facts.get(key, default)


class Memory:
    def __init__(self):
        self.short = ShortTerm()
        self.episodic = Episodic()
        self.long = LongTerm()

    def stats(self):
        return {"short": len(self.short.all()), "episodic": len(self.episodic.items),
                "long_facts": len(self.long.facts), "kb_version": self.long.kb_version}

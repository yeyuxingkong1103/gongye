# -*- coding: utf-8 -*-
"""知识飞轮：新案例入候选区，双人复核后合并，支持快照回滚。"""
import copy, json, time


class Flywheel:
    def __init__(self):
        self.live = []
        self.candidate = []
        self.snapshots = []

    def submit(self, case):
        item = dict(case, status="candidate", submitted_at=time.strftime("%Y-%m-%d %H:%M:%S"))
        self.candidate.append(item)
        return item

    def review(self, index, reviewers, approve=True):
        item = self.candidate[index]
        item["reviewers"] = reviewers
        item["status"] = "approved" if (approve and len(reviewers) >= 2) else "rejected"
        return item

    def merge(self, index):
        item = self.candidate[index]
        if item["status"] != "approved":
            raise ValueError("未通过双人复核，不能合并")
        self.snapshots.append(copy.deepcopy(self.live))
        self.live.append(dict(item, status="live"))
        return {"merged": len(self.live), "snapshot": len(self.snapshots)}

    def rollback(self):
        if not self.snapshots:
            return {"live": len(self.live), "rolled_back": False}
        self.live = self.snapshots.pop()
        return {"live": len(self.live), "rolled_back": True}

    def stats(self):
        return {"live": len(self.live), "candidate": len(self.candidate), "snapshots": len(self.snapshots)}

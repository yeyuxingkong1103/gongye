# -*- coding: utf-8 -*-
"""缓存：TTL、配置版本隔离与命中率统计。"""
from __future__ import annotations

import time

from wo032.common.cache import HotCache


def test_set_get_and_stats():
    cache = HotCache(namespace="test", ttl_s=60)
    cache.set({"q": "ERR04"}, {"hits": 3})
    assert cache.get({"q": "ERR04"}) == {"hits": 3}
    stats = cache.stats()
    assert stats["hits"] == 1 and stats["misses"] == 0
    assert stats["hit_rate"] == 1.0


def test_config_version_isolates_cache():
    cache = HotCache(namespace="test", ttl_s=60)
    cache.set({"q": "ERR04", "config_version": "v1"}, ["old"])
    assert cache.get({"q": "ERR04", "config_version": "v2"}) is None
    assert cache.get({"q": "ERR04", "config_version": "v1"}) == ["old"]


def test_ttl_expiry():
    cache = HotCache(namespace="test", ttl_s=0)
    cache.set({"q": "x"}, 1)
    time.sleep(0.05)
    assert cache.get({"q": "x"}) is None
    assert cache.stats()["misses"] == 1

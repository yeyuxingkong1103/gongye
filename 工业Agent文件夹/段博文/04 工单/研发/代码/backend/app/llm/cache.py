"""
高频问题结果缓存。

工业现场大量重复提问（如“门机报04怎么处理”），缓存可显著降低 72B 模型调用成本。
优先使用 Redis（多副本共享），未配置或不可达时自动降级为本地 SQLite，
并统计命中率与节省成本，供工单05 的成本看板与工单04 验收报告使用。
"""
import hashlib
import json
import logging
import threading
import time
from typing import Any, Dict, Optional

from app import config, database

logger = logging.getLogger(__name__)

_stat_lock = threading.Lock()
_STATS = {"hits": 0, "misses": 0}   # 进程级命中统计（多副本部署时以 Prometheus 汇总为准）


class ResultCache:
    """结果缓存门面：Redis 优先，SQLite 兜底。"""

    PREFIX = "agent:cache:"

    def __init__(self) -> None:
        self.redis = None
        self.backend = "sqlite"
        self._mem: Dict[str, tuple] = {}      # 进程内一级缓存：(过期时间, 值)
        self._mem_lock = threading.Lock()
        self._connect()

    def _connect(self) -> None:
        """探测 Redis；失败则降级。"""
        if not config.REDIS_URL:
            return
        try:
            import redis  # type: ignore
            client = redis.Redis.from_url(config.REDIS_URL, socket_timeout=1.5)
            client.ping()
            self.redis = client
            self.backend = "redis"
            logger.info("结果缓存：Redis 已连接")
        except Exception as exc:
            logger.warning("Redis 不可用，降级 SQLite 缓存：%s", exc)

    @staticmethod
    def make_key(model: str, profile: str, device_no: str, question: str) -> str:
        """缓存键：模型 + 检索档 + 设备 + 归一化问题 + 知识库版本。"""
        raw = f"{model}|{profile}|{device_no}|{question.strip().lower()}|{config.APP_VERSION}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]

    def get(self, key: str) -> Optional[Dict[str, Any]]:
        """读取缓存，过期视为未命中。

        一级缓存为进程内字典：压测显示 4 worker 共享 SQLite 时，每次命中都读库+写
        hits 会形成锁竞争，命中反而比不缓存更慢。因此热点结果先走内存，
        只有内存未命中时才查 Redis/SQLite，并回填内存。
        """
        now = time.time()
        with self._mem_lock:
            item = self._mem.get(key)
            if item and item[0] > now:
                self._incr_hit_inline()
                return item[1]
            if item:
                self._mem.pop(key, None)
        if self.redis is not None:
            try:
                value = self.redis.get(self.PREFIX + key)
                if value:
                    data = json.loads(value)
                    self._remember(key, data, config.CACHE_TTL)
                    self._incr_hit(key)
                    return data
                self._incr_miss()
                return None
            except Exception:
                pass
        try:
            row = database.query_one("SELECT * FROM cache_entries WHERE key=?", (key,))
            now = time.time()
            if not row or row["expires_at"] < now:
                self._incr_miss()
                return None
            database.execute("UPDATE cache_entries SET hits=hits+1 WHERE key=?", (key,))
            self._incr_hit(key, persist=False)
            data = json.loads(row["value_json"])
            self._remember(key, data, max(row["expires_at"] - now, 1))
            return data
        except Exception:
            # 缓存是旁路能力：数据库繁忙/锁竞争时按未命中处理，不影响诊断
            self._incr_miss()
            return None

    def _remember(self, key: str, value: Dict[str, Any], ttl: float) -> None:
        """写入进程内一级缓存，按条目上限做简单淘汰。"""
        with self._mem_lock:
            if len(self._mem) >= config.CACHE_MAX_ITEMS // 4:
                for old in list(self._mem)[: max(1, len(self._mem) // 10)]:
                    self._mem.pop(old, None)
            self._mem[key] = (time.time() + ttl, value)

    @staticmethod
    def _incr_hit_inline() -> None:
        """内存命中也计入进程级命中统计。"""
        with _stat_lock:
            _STATS["hits"] += 1

    def set(self, key: str, value: Dict[str, Any], ttl: Optional[int] = None) -> None:
        """写入缓存并做容量淘汰（LRU 口径：最早创建优先淘汰）。"""
        ttl = ttl or config.CACHE_TTL
        payload = json.dumps(value, ensure_ascii=False)
        self._remember(key, value, ttl)
        if self.redis is not None:
            try:
                self.redis.setex(self.PREFIX + key, ttl, payload)
                return
            except Exception:
                pass
        now = time.time()
        try:
            database.execute(
                """INSERT INTO cache_entries(key,value_json,created_at,expires_at,hits)
                   VALUES(?,?,?,?,0)
                   ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json,
                   created_at=excluded.created_at, expires_at=excluded.expires_at""",
                (key, payload, now, now + ttl),
            )
            total = database.query_one("SELECT COUNT(1) AS c FROM cache_entries")
            if total and total["c"] > config.CACHE_MAX_ITEMS:
                database.execute(
                    """DELETE FROM cache_entries WHERE key IN (
                       SELECT key FROM cache_entries ORDER BY created_at ASC LIMIT ?)""",
                    (total["c"] - config.CACHE_MAX_ITEMS,),
                )
        except Exception:
            # 写缓存失败只影响后续命中率，不影响本次诊断结果
            pass

    def _incr_hit(self, key: str, persist: bool = True) -> None:
        """记录命中；Redis 模式额外在 SQLite 统计表累计。"""
        with _stat_lock:
            _STATS["hits"] += 1
        if not persist:
            return
        database.execute(
            """INSERT INTO cache_entries(key,value_json,created_at,expires_at,hits)
               VALUES(?, '{}', 0, 0, 1)
               ON CONFLICT(key) DO UPDATE SET hits=hits+1""", (key,))

    @staticmethod
    def _incr_miss() -> None:
        """记录未命中。"""
        with _stat_lock:
            _STATS["misses"] += 1

    def stats(self) -> Dict[str, Any]:
        """命中统计：进程级命中/未命中 + 条目数。"""
        row = database.query_one("SELECT COUNT(1) AS n FROM cache_entries")
        entries = int(row["n"]) if row else 0
        with _stat_lock:
            hits, misses = _STATS["hits"], _STATS["misses"]
        return {"backend": self.backend, "hits": hits, "misses": misses, "entries": entries,
                "hit_rate": round(hits / max(hits + misses, 1), 4)}

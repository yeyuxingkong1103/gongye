"""SQLite 存储层：建表、从真实结果文件生成的种子数据导入、通用查询。"""
import json
import sqlite3
from datetime import datetime

# B6：10 张表 —— 原 9 张（账号/会话/知识/问题/Badcase/Trace/工单/请求日志）
# 新增 audit_events 结构化安全审计事件表（独立表，不改任何既有表结构）。
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  salt TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'inspector',
  display_name TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
  token TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL,
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS knowledge (
  case_id TEXT PRIMARY KEY,
  fault_code TEXT, symptom TEXT, root_cause TEXT, repair_action TEXT,
  safety TEXT, spare_part TEXT, source_section TEXT, confidence REAL DEFAULT 0.95
);
CREATE TABLE IF NOT EXISTS questions (
  test_id TEXT PRIMARY KEY,
  question TEXT, device_model TEXT, fault_code TEXT,
  ground_truth TEXT, expected_safety TEXT
);
CREATE TABLE IF NOT EXISTS badcases (
  badcase_id TEXT PRIMARY KEY,
  trace_id TEXT, question TEXT, error_type TEXT, severity TEXT,
  stage TEXT, status TEXT, remedy TEXT
);
CREATE TABLE IF NOT EXISTS traces (
  trace_id TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL DEFAULT 0,
  question TEXT, fault_code TEXT, device_model TEXT,
  confidence REAL, status TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS trace_spans (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  span_id TEXT, trace_id TEXT, node TEXT, node_name TEXT,
  duration_ms REAL, status TEXT, detail TEXT
);
CREATE TABLE IF NOT EXISTS workorders (
  workorder_id TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL,
  trace_id TEXT, device_id TEXT, fault_code TEXT, fault_type TEXT,
  status TEXT, confidence REAL, dedup_key TEXT UNIQUE,
  created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS request_logs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER, endpoint TEXT, latency_ms REAL,
  http_status INTEGER, alert TEXT, created_at TEXT
);
-- B6 安全审计：事件码 / 结果 / 主体 / 脱敏明细 / 脱敏路径 / 时间。
-- detail 与 path 由 LogRedactor 脱敏后写入，禁止明文口令、token、sharecode。
CREATE TABLE IF NOT EXISTS audit_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  event TEXT NOT NULL, outcome TEXT NOT NULL,
  actor TEXT, detail TEXT, path TEXT, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_logs_time ON request_logs(created_at);
CREATE INDEX IF NOT EXISTS idx_audit_event ON audit_events(event);
CREATE INDEX IF NOT EXISTS idx_audit_time ON audit_events(created_at);
CREATE INDEX IF NOT EXISTS idx_orders_user ON workorders(user_id);
CREATE INDEX IF NOT EXISTS idx_traces_user ON traces(user_id);
"""


class Database:
    """SQLite 封装。

    每次操作使用独立连接（http.server 为多线程），避免跨线程共享连接。
    所有写操作通过参数化 SQL，杜绝拼接注入。
    """

    def __init__(self, config):
        """初始化：确保目录、建表、按需灌入种子数据。

        参数:
            config: AppConfig 实例。
        """
        self.config = config.ensure_dirs()
        self._init_schema()
        self._seed_if_empty()

    def connect(self):
        """创建并返回带 Row 工厂的新连接。"""
        conn = sqlite3.connect(str(self.config.db_path), timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    @staticmethod
    def now():
        """返回 UTC ISO 时间字符串（统一时间口径）。"""
        return datetime.utcnow().isoformat(timespec="seconds") + "Z"

    def _init_schema(self):
        """幂等执行建表脚本。"""
        with self.connect() as conn:
            conn.executescript(SCHEMA)

    def execute(self, sql, params=()):
        """执行写语句并提交，返回 lastrowid。"""
        with self.connect() as conn:
            cur = conn.execute(sql, params)
            conn.commit()
            return cur.lastrowid

    def query(self, sql, params=()):
        """执行查询语句，返回 dict 列表。"""
        with self.connect() as conn:
            return [dict(r) for r in conn.execute(sql, params).fetchall()]

    def query_one(self, sql, params=()):
        """执行查询语句，返回首行 dict 或 None。"""
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def count(self, table, where="", params=()):
        """统计表行数；where 为调用方构造的受控条件片段。"""
        sql = "SELECT COUNT(*) AS n FROM " + table
        if where:
            sql += " WHERE " + where
        row = self.query_one(sql, params)
        return int(row["n"]) if row else 0

    def _seed_if_empty(self):
        """知识库为空时从 data/seed.json 导入真实历史数据（幂等）。"""
        if self.count("knowledge") > 0:
            return
        if not self.config.seed_path.exists():
            return
        with self.config.seed_path.open("r", encoding="utf-8") as fh:
            seed = json.load(fh)
        self._import_knowledge(seed.get("knowledge", []))
        self._import_questions(seed.get("questions", []))
        self._import_badcases(seed.get("badcases", []))
        self._import_traces(seed.get("traces", []))
        self._import_orders(seed.get("orders", []))

    def _import_knowledge(self, rows):
        """导入 50 条故障案例（来源 wo3_knowledge.json）。"""
        sql = ("INSERT OR IGNORE INTO knowledge "
               "(case_id,fault_code,symptom,root_cause,repair_action,safety,spare_part,"
               "source_section,confidence) VALUES (?,?,?,?,?,?,?,?,?)")
        for i, r in enumerate(rows):
            self.execute(sql, (
                r.get("case_id") or "CASE-%02d" % (i + 1), r.get("fault_code"),
                r.get("fault_symptom") or r.get("symptom"),
                r.get("root_cause"), r.get("repair_action"),
                r.get("safety_requirement") or r.get("safety"),
                r.get("spare_part_no") or r.get("spare_part"),
                r.get("source_section"), r.get("confidence", 0.95)))

    def _import_questions(self, rows):
        """导入 Golden Test Set 问题（来源 wo5_golden_test_set.jsonl）。"""
        sql = ("INSERT OR IGNORE INTO questions "
               "(test_id,question,device_model,fault_code,ground_truth,expected_safety) "
               "VALUES (?,?,?,?,?,?)")
        for r in rows:
            self.execute(sql, (r.get("test_id"), r.get("question"),
                               r.get("device_model"), r.get("fault_code"),
                               r.get("ground_truth"), r.get("expected_safety")))

    def _import_badcases(self, rows):
        """导入 Badcase 台账（来源 wo5_badcase_ledger.json）。"""
        sql = ("INSERT OR IGNORE INTO badcases "
               "(badcase_id,trace_id,question,error_type,severity,stage,status,remedy) "
               "VALUES (?,?,?,?,?,?,?,?)")
        for r in rows:
            self.execute(sql, (r.get("badcase_id"), r.get("trace_id"),
                               r.get("question"), r.get("error_type"),
                               r.get("severity"), r.get("stage"),
                               r.get("status"), r.get("remedy")))

    def _import_traces(self, rows):
        """导入工单05 的 6 条历史 Trace 及其节点（user_id=0 表示系统历史）。"""
        tsql = ("INSERT OR IGNORE INTO traces "
                "(trace_id,user_id,question,fault_code,device_model,confidence,status,created_at) "
                "VALUES (?,0,?,?,?,?,?,?)")
        ssql = ("INSERT INTO trace_spans "
                "(span_id,trace_id,node,node_name,duration_ms,status,detail) "
                "VALUES (?,?,?,?,?,?,?)")
        now = self.now()
        for t in rows:
            self.execute(tsql, (t.get("trace_id"), t.get("question"),
                                t.get("fault_code"), t.get("device_model"),
                                t.get("confidence", 0.9), t.get("status", "OK"), now))
            for s in t.get("spans", []):
                self.execute(ssql, (s.get("span_id"), t.get("trace_id"),
                                    s.get("node"), s.get("node_name"),
                                    s.get("duration_ms", 0), s.get("status", "OK"),
                                    json.dumps(s.get("records", {}), ensure_ascii=False)))

    def _import_orders(self, rows):
        """导入历史工单（来源 wo3_workorders.json，user_id=0 只读演示数据）。"""
        sql = ("INSERT OR IGNORE INTO workorders "
               "(workorder_id,user_id,trace_id,device_id,fault_code,fault_type,status,"
               "confidence,dedup_key,created_at,updated_at) VALUES (?,0,?,?,?,?,?,?,?,?,?)")
        now = self.now()
        for r in rows:
            wid = r.get("workorder_id")
            self.execute(sql, (wid, r.get("trace_id"), r.get("device_id"),
                               r.get("fault_code"), r.get("fault_type"),
                               r.get("status"), r.get("confidence_score", 0.9),
                               "HIST-" + str(wid), now, now))

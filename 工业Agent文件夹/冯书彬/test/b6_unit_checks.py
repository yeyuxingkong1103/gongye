"""E2 · B6 单元层验证（真实 SQLite / 真实文件，不模拟返回值）。

从 b6_security_verify.py 拆出以保证单文件 ≤300 行。四组单元验证：
  redactor      LogRedactor 五类规则矩阵 + 可排障信息保留 + 开关对照
  secret_source SecretSource env/*_FILE/缺省三来源 + 平台依赖如实声明
  audit_logger  AuditLogger 真实建库落库 + detail/path 脱敏
  scanner       SecretLeakScanner 检出明文(非恒真) + 脱敏文本放行

断言结果通过 record 回调交给主验证器统一落盘。
"""
import json
import tempfile
from pathlib import Path

from app.log_redactor import LogRedactor, REDACTED
from app.secret_guard import (SecretSource, SecretLeakScanner,
                              PLATFORM_NOTE)
from app.audit import AuditLogger
from app.config import AppConfig
from app.database import Database

B = chr(92)


class B6UnitChecks:
    """单元级验证集合；每条断言经 record(name, passed, detail) 上报。"""

    def __init__(self, record):
        """参数: record: 主验证器的断言回调，签名 (name, passed, detail)。"""
        self.record = record
        self.details = {}

    def _tmp_app(self, prefix):
        """构造指向临时目录的真实 AppConfig + Database（seed 不存在即无种子）。

        参数: prefix: 临时目录前缀。
        返回: (tmp Path, AppConfig, Database)。
        """
        tmp = Path(tempfile.mkdtemp(prefix=prefix))
        cfg = AppConfig(root=tmp)
        cfg.data_dir = tmp / "data"
        cfg.db_path = cfg.data_dir / "app.db"
        cfg.log_dir = tmp / "logs"
        cfg.log_path = cfg.log_dir / "webapp.log"
        cfg.redactor = LogRedactor(
            share_params=("sharecode",),
            path_roots={"DATA_DIR": cfg.data_dir, "APP_ROOT": tmp})
        return tmp, cfg, Database(cfg)

    def redactor(self):
        """LogRedactor：每类敏感面真被替换且保留可排障信息。"""
        root = B.join(["C:", "proj", "data"])
        r = LogRedactor(share_params=("sharecode", "ticket"),
                        path_roots={"DATA_DIR": root})
        # 每项含期望标记：值类用 ***REDACTED***；路径类用 {LABEL}（保留
        # 目录语义便于排障，故不能用统一标记断言）。
        samples = [
            ("query 分享码", "GET /api/health?sharecode=NOFAOCCA4S HTTP/1.1",
             "NOFAOCCA4S", REDACTED),
            ("query 自定义 ticket", "/api/x?ticket=TK-SECRET-99&limit=5",
             "TK-SECRET-99", REDACTED),
            ("Authorization Bearer", "Authorization: Bearer abcDEF123456789xyz",
             "abcDEF123456789xyz", REDACTED),
            ("自定义会话头", "X-Session-Token: sit_IZBB_SECRET_VALUE",
             "sit_IZBB_SECRET_VALUE", REDACTED),
            ("JSON 口令", '{"username":"u","password":"Hunter@2026"}',
             "Hunter@2026", REDACTED),
            ("key=value 口令", "password=Hunter@2026&user=x", "Hunter@2026",
             REDACTED),
            ("绝对路径", "db=" + root + B + "app.db", root, "{DATA_DIR}"),
        ]
        for label, text, secret, marker in samples:
            out = r.redact(text)
            self.record("U01 LogRedactor " + label,
                        secret not in out and marker in out, out[:150])
        self.record("U02 保留 HTTP 状态码/方法(可排障)",
                    "HTTP/1.1" in r.redact(samples[0][1]) and
                    "GET" in r.redact(samples[0][1]), "请求行结构未被整体抹除")
        self.record("U03 普通业务参数不被误伤",
                    "limit=5" in r.redact(samples[1][1]) and
                    "q=" in r.redact("/api/knowledge?q=%E8%B7%B3%E9%97%B8"),
                    "limit / q 保留原值")
        off = LogRedactor(enabled=False)
        self.record("U04 enabled=False 原样返回(对照)",
                    off.redact(samples[0][1]) == samples[0][1], "开关生效")
        self.details["redactor_counters"] = r.snapshot()

    def secret_source(self):
        """SecretSource：env / *_FILE / 缺省三来源与平台依赖如实声明。"""
        tmp = Path(tempfile.mkdtemp(prefix="b6_secret_"))
        f = tmp / "admin.txt"
        f.write_text("FileSecret@2026\n", encoding="utf-8")
        s = SecretSource({"BOOTSTRAP_ADMIN_PASSWORD": "EnvSecret@2026"})
        v, m = s.resolve("BOOTSTRAP_ADMIN_PASSWORD")
        self.record("U05 env 来源解析", v == "EnvSecret@2026" and
                    m["source"] == "env" and
                    "EnvSecret" not in json.dumps(m), "meta=%s" % m)
        s2 = SecretSource({"BOOTSTRAP_ADMIN_PASSWORD_FILE": str(f),
                           "BOOTSTRAP_ADMIN_PASSWORD": "ignored"})
        v2, m2 = s2.resolve("BOOTSTRAP_ADMIN_PASSWORD")
        self.record("U06 *_FILE 优先且 strip 换行",
                    v2 == "FileSecret@2026" and m2["source"] == "file" and
                    "FileSecret" not in json.dumps(m2), "meta=%s" % m2)
        v3, m3 = SecretSource({}).resolve("BOOTSTRAP_ADMIN_PASSWORD")
        self.record("U07 未注入则空串(默认不建账号)",
                    v3 == "" and m3["source"] == "none", "meta=%s" % m3)
        d = SecretSource.describe()
        self.record("U08 平台密钥管理服务如实标注未实现",
                    d["platform_implemented"] is False and
                    "未实现" in d["platform_dependency"] and
                    "Vault" in PLATFORM_NOTE, d["local_injection"])

    def audit_logger(self):
        """AuditLogger：真实 SQLite 落库，detail/path 全脱敏。"""
        _, cfg, db = self._tmp_app("b6_audit_")
        a = AuditLogger(db, cfg.redactor)
        ok = a.record("AUTH_LOGIN_DENIED", "DENIED", actor="tester",
                      detail={"password": "Plain@2026",
                              "token": "sit_SECRET99"},
                      path="/api/auth/login?sharecode=NOFAOCCA4S")
        rows = db.query("SELECT * FROM audit_events")
        blob = json.dumps(rows, ensure_ascii=False)
        self.record("U09 审计真实落库", ok and len(rows) == 1,
                    "rows=%d ok=%s" % (len(rows), ok))
        self.record("U10 detail/path 明文口令与分享码已脱敏",
                    all(x not in blob for x in
                        ("Plain@2026", "sit_SECRET99", "NOFAOCCA4S")) and
                    REDACTED in blob, blob[:170])
        self.record("U11 主体仅用户名不含凭据",
                    rows[0]["actor"] == "tester", rows[0]["actor"])
        self.record("U12 本地只读查询可用(不新增公网端点)",
                    a.query(limit=5)[0]["event"] == "AUTH_LOGIN_DENIED" and
                    a.summary()["total"] == 1, "query/summary 直连只读")

    def scanner(self):
        """SecretLeakScanner：检出明文(非恒真)、脱敏文本放行、设计内归类。"""
        tmp, cfg, db = self._tmp_app("b6_scan_")
        plain = tmp / "leak.log"
        plain.write_text("GET /api/health?sharecode=NOFAOCCA4S "
                         "password=Hunter@2026\n", encoding="utf-8")
        red = tmp / "clean.log"
        red.write_text(cfg.redactor.redact(plain.read_text(encoding="utf-8")),
                       encoding="utf-8")
        sc = SecretLeakScanner(db, cfg,
                               known_secrets=("NOFAOCCA4S", "Hunter@2026"),
                               redactor=cfg.redactor)
        bad = sc.scan_log(plain)
        good = sc.scan_log(red)
        self.record("U13 扫描器能检出明文日志(非恒真)",
                    bad["known_secret_hits"] >= 2 and not bad["ok"],
                    "hits=%d patterns=%s" % (bad["known_secret_hits"],
                                             bad["pattern_hits"]))
        self.record("U14 脱敏后日志放行",
                    good["known_secret_hits"] == 0 and good["ok"],
                    "hits=%d patterns=%s" % (good["known_secret_hits"],
                                             good["pattern_hits"]))
        dbrep = sc.scan_db()
        self.record("U15 设计内明文字段被如实归类(不谎报)",
                    dbrep["ok"] and "audit_events" in dbrep["tables"],
                    "tables=%d cols=%d" % (len(dbrep["tables"]),
                                           dbrep["columns_scanned"]))

    def run_all(self):
        """顺序执行四组单元验证，返回 details 供证据落盘。"""
        self.redactor()
        self.secret_source()
        self.audit_logger()
        self.scanner()
        return self.details

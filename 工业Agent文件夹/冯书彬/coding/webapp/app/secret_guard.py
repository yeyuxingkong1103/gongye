"""B6 · 密钥注入源与明文泄漏复核（T06 / E2 的本地可闭环部分之二）。

B6 原始问题：`.env.example` 只有占位符，但密钥可能随运行时目录残留（见 S3），
且「密钥管理服务注入 / 配置不入库」一直未落地。本模块拆成两层：

  SecretSource   —— 本地可闭环的密钥注入「接口」：
      支持环境变量与标准 *_FILE（Docker / K8s secret 挂载文件）两种来源，
      值只在内存中使用，绝不写日志、绝不入库、绝不回显。
      Vault / KMS 动态拉取依赖托管平台密钥管理能力，本环境未提供，
      如实标注 PLATFORM_NOTE，不实现、不模拟、不伪造。

  SecretLeakScanner —— 只读复核「配置不入库 / 日志不落明文」：
      以「已知明文集合 + 泄漏模式」扫描 SQLite 文本列、日志文件与运行时目录，
      只产出报告，不删除、不移动、不重写任何文件（用户明确要求历史不重写）。
      对设计内明文（sessions.token / users.password_hash / users.salt）
      单独归类，不谎报为泄漏，也不掩盖。

诚实边界：扫描是模式匹配，不能证明「绝对无泄漏」，只能证明「本次注入的
已知明文与常见泄漏模式未出现在被扫描面」，报告里逐项写明被扫描范围。
"""
import re
from pathlib import Path

# 平台依赖部分的统一声明，供 config / 文档 / 证据页引用，避免多处口径漂移。
PLATFORM_NOTE = (
    "Vault / KMS / 云密钥管理服务的动态拉取依赖托管平台能力；"
    "当前发布沙箱未提供该能力，未实现、未模拟、未伪造（B6 平台依赖部分，"
    "本地仅落地环境变量与 *_FILE 标准注入接口）"
)

# 设计内的数据库明文字段：不是「配置入库」，需单独归类说明。
# sessions.token 为服务端会话凭据，B4 的 export() 已明确排除 sessions 表；
# users.password_hash / salt 为 PBKDF2 派生结果与随机盐，非明文口令。
DESIGN_ALLOW = {
    ("sessions", "token"): "服务端会话凭据（B4 导出已排除 sessions 表）",
    ("users", "password_hash"): "PBKDF2-SHA256 派生哈希，非明文口令",
    ("users", "salt"): "每用户随机盐，非密钥",
}

# 常见明文泄漏模式：键名赋值、Bearer 令牌、私钥块、超长随机串。
LEAK_PATTERNS = (
    ("assigned_secret", re.compile(
        r"(?i)\b(?:password|passwd|pwd|token|secret|api_key|sharecode)"
        r"\s*[:=]\s*[\"']?[A-Za-z0-9_\-@!#$\.]{6,}")),
    ("bearer_token", re.compile(r"(?i)Bearer\s+[A-Za-z0-9_\-\.]{16,}")),
    ("private_key_block", re.compile(r"-----BEGIN [^-]*PRIVATE KEY-----")),
    # 收紧为「同时含小写字母与(数字/大写/-/_)的令牌形态」：真实
    # token_urlsafe 命中；纯小写 SHA256、全大写下划线代理标识
    # （SIMULATED_*/LOCAL_* 等公开口径常量）均不误报为泄漏。
    ("long_token", re.compile(
        r"\b(?=[A-Za-z0-9_\-]*[a-z])(?=[A-Za-z0-9_\-]*[A-Z0-9_\-])"
        r"[A-Za-z0-9_\-]{32,}\b")),
)

# 运行时目录中疑似密钥载体（只读列举，不读取内容、不删除）。
RISK_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".jks")
RISK_NAMES = (".env", "id_rsa", "id_ed25519", "credentials", "credentials.json")


class SecretSource:
    """密钥注入解析：优先 *_FILE 文件，其次环境变量；只暴露公开元信息。

    属性:
        env: 环境变量映射（可注入，便于测试）。
    """

    def __init__(self, env=None):
        """参数: env: 类 dict 环境变量映射，缺省读 os.environ。"""
        import os
        self.env = env if env is not None else os.environ

    def resolve(self, name, default=""):
        """解析一个密钥，返回 (value, meta)。

        优先级：NAME_FILE 指向的文件内容 > NAME 环境变量 > default。
        参数:
            name: 密钥变量名，如 BOOTSTRAP_ADMIN_PASSWORD。
            default: 均未配置时的回退值。
        返回: (str, dict)；meta 只含 source/present/length/file_name，
              **绝不含值**，可安全写日志与证据。
        """
        file_var = name + "_FILE"
        path = (self.env.get(file_var) or "").strip()
        if path:
            try:
                value = Path(path).read_text(encoding="utf-8").strip()
                return value, {"source": "file", "present": bool(value),
                               "length": len(value),
                               "file_name": Path(path).name}
            except OSError:
                return default, {"source": "file_unreadable", "present": False,
                                 "length": len(default), "file_name": Path(path).name}
        if name in self.env:
            value = self.env.get(name, "")
            return value, {"source": "env", "present": bool(value),
                           "length": len(value), "file_name": None}
        return default, {"source": "none", "present": bool(default),
                         "length": len(default), "file_name": None}

    @staticmethod
    def describe():
        """返回本模块的能力与平台依赖声明（公开信息，无密钥）。"""
        return {"local_injection": ["env", "*_FILE(secret mount)"],
                "platform_dependency": PLATFORM_NOTE,
                "platform_implemented": False}


class SecretLeakScanner:
    """只读扫描 SQLite / 日志 / 运行时目录，产出明文残留报告。

    属性:
        db: Database 实例。
        config: AppConfig 实例。
        known_secrets: 本次需重点复核的已知明文集合（测试注入）。
        redactor: 可选 LogRedactor，仅用于报告里附带脱敏规则命中数。
    """

    MAX_ROWS_PER_COLUMN = 500
    MAX_VALUE_CHARS = 2000

    def __init__(self, db, config, known_secrets=(), redactor=None):
        """参数:
            db: Database；config: AppConfig；
            known_secrets: 已知明文字符串序列；redactor: 可选脱敏器。
        """
        self.db = db
        self.config = config
        self.known_secrets = tuple(s for s in known_secrets if s and len(s) >= 4)
        self.redactor = redactor

    @staticmethod
    def _pattern_hits(text):
        """返回文本命中的泄漏模式名列表（去重）。"""
        return [name for name, pattern in LEAK_PATTERNS if pattern.search(text)]

    def _known_hits(self, text):
        """返回文本命中的已知明文个数（不回显明文内容）。"""
        return sum(1 for s in self.known_secrets if s in str(text))

    def scan_db(self):
        """扫描 SQLite 全部用户表文本列，返回逐列分类报告。

        返回: dict，含 tables / columns_scanned / design_allow / findings /
              known_secret_hits / ok。ok 表示「无设计外明文命中」。
        """
        tables = [r["name"] for r in self.db.query(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        findings, design, checked = [], [], 0
        known_total = 0
        for table in tables:
            cols = [r["name"] for r in self.db.query(
                "PRAGMA table_info(%s)" % table)]
            for col in cols:
                rows = self.db.query(
                    "SELECT CAST(%s AS TEXT) AS v FROM %s "
                    "WHERE %s IS NOT NULL LIMIT %d" %
                    (col, table, col, self.MAX_ROWS_PER_COLUMN))
                checked += 1
                label = DESIGN_ALLOW.get((table, col))
                if label:
                    # 设计内明文只登记归类，不参与泄漏判定（否则 sessions.token
                    # 会被「已知 token」误报）。这些字段的语义已在 DESIGN_ALLOW
                    # 逐条披露，扫描目标是「敏感值是否跑到设计外的列」。
                    if not any(d["table"] == table and d["column"] == col
                               for d in design):
                        design.append({"table": table, "column": col,
                                       "note": label})
                    continue
                for row in rows:
                    text = str(row["v"])[:self.MAX_VALUE_CHARS]
                    known = self._known_hits(text)
                    known_total += known
                    if known:
                        findings.append({"surface": "db", "table": table,
                                         "column": col,
                                         "reason": "known_plaintext_value",
                                         "count": known})
                    hits = self._pattern_hits(text)
                    if hits:
                        findings.append({"surface": "db", "table": table,
                                         "column": col,
                                         "reason": "pattern:" + ",".join(hits),
                                         "count": 1})
        return {"tables": tables, "columns_scanned": checked,
                "design_allow": design, "known_secret_hits": known_total,
                "findings": findings, "ok": not findings}

    def scan_log(self, log_path):
        """只读扫描单个日志文件，返回明文命中与模式命中统计。

        参数: log_path: 日志文件 Path；不存在时返回 missing=True（不算通过）。
        返回: dict，含 file / exists / bytes / known_secret_hits /
              pattern_hits / ok。
        """
        path = Path(log_path)
        info = {"file": str(path), "exists": path.is_file(),
                "bytes": path.stat().st_size if path.is_file() else 0,
                "known_secret_hits": 0, "pattern_hits": [], "ok": False}
        if not info["exists"]:
            info["reason"] = "log_file_not_found"
            return info
        text = path.read_text(encoding="utf-8", errors="replace")
        info["known_secret_hits"] = self._known_hits(text)
        info["pattern_hits"] = self._pattern_hits(text)
        info["ok"] = (info["known_secret_hits"] == 0 and
                      not info["pattern_hits"])
        return info

    def scan_tree(self, roots):
        """只读列举疑似密钥载体文件（不读取内容、不删除、不移动）。

        参数: roots: 目录路径序列。
        返回: dict，含 roots / suspicious / ok（suspicious 仅表示「需人工
              确认的载体」，不自动判定为泄漏，S3 阶段 B 待确认项在此披露）。
        """
        found = []
        for root in roots:
            base = Path(root)
            if not base.is_dir():
                continue
            for item in base.rglob("*"):
                if not item.is_file():
                    continue
                low = item.name.lower()
                if (low.endswith(RISK_SUFFIXES) or low in RISK_NAMES or
                        (low.startswith(".env") and not low.endswith(".example"))):
                    found.append({"file": str(item), "bytes": item.stat().st_size})
        return {"roots": [str(r) for r in roots], "suspicious": found,
                "note": "只读列举；S3 阶段 B 私钥处置需用户单独确认，本项不删不移"}

    def run(self, log_paths=(), tree_roots=()):
        """汇总三类扫描，返回统一报告 dict（不改动任何被扫描对象）。"""
        db_report = self.scan_db()
        logs = [self.scan_log(p) for p in log_paths]
        tree = self.scan_tree(tree_roots)
        return {
            "db": db_report,
            "logs": logs,
            "runtime_tree": tree,
            "redactor_counters": self.redactor.snapshot() if self.redactor else {},
            "known_secrets_count": len(self.known_secrets),
            "platform_note": PLATFORM_NOTE,
            "ok": (db_report["ok"] and all(x["ok"] for x in logs)),
            "scope_note": "仅覆盖本次注入的已知明文与 4 类常见泄漏模式；"
                          "运行时目录为只读列举，不代表已清理",
        }

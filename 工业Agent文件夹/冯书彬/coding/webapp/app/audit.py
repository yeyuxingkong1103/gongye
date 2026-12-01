"""B6 · 结构化安全审计（T06 / E2 的本地可闭环部分之三）。

改造前：应用只有 request_logs（诊断请求计数，服务监控看板），登录、注册、
登出、鉴权失败、提权拦截、调试端点访问等安全事件**没有任何可追溯记录**，
且日志里可能带完整请求行。B6 把「审计」从口号落成可查询的库表。

设计约束：
  1. 新增独立 audit_events 表，不改动任何既有 API 响应结构（保证默认零配置
     与线上 v1.2.5 逐字等价）；
  2. **不新增任何公网 HTTP 端点**——B2 已证明新增端点是攻击面，审计查询
     仅通过本地 CLI / 验证脚本读库，避免扩大线上暴露面；
  3. 所有写入 detail 一律先经 LogRedactor 脱敏，绝不写入明文口令、
     token、sharecode、绝对路径；
  4. 审计写入用 try/except 完全旁路：审计失败只记一次错误，绝不阻断业务。
"""
import json

from .log_redactor import REDACTED


class AuditLogger:
    """安全审计事件落库与只读查询。

    属性:
        db: Database 实例。
        redactor: LogRedactor 实例，用于 detail / path 脱敏。
        errors: list，审计写入失败记录（仅内存，供自检；不含敏感值）。
    """

    # 稳定事件码：便于后续做门禁 / 告警规则，不在运行期随意改名。
    EVENTS = (
        "SERVICE_START", "SERVICE_STOP", "BOOTSTRAP_ADMIN_CREATED",
        "AUTH_REGISTER_OK", "AUTH_REGISTER_DENIED", "AUTH_LOGIN_OK",
        "AUTH_LOGIN_DENIED", "AUTH_LOGOUT", "AUTH_UNAUTHORIZED",
        "AUTH_FORBIDDEN", "DEBUG_ENDPOINT_ACCESS", "DEBUG_ENDPOINT_DENIED",
        "SAFETY_INJECTION_BLOCKED", "BACKUP_SNAPSHOT", "SECRET_LEAK_SCAN",
    )

    def __init__(self, db, redactor):
        """参数: db: Database；redactor: LogRedactor（可为 None，退化为不脱敏）。"""
        self.db = db
        self.redactor = redactor
        self.errors = []

    def record(self, event, outcome="OK", actor="", detail=None, path=""):
        """写入一条审计事件，返回是否成功（失败不抛异常、不阻断业务）。

        参数:
            event: EVENTS 中的稳定事件码（未登记时按原样写入并标注 unknown）。
            outcome: OK / DENIED / BLOCKED / ERROR 等结果标签。
            actor: 主体标识，仅允许用户名或 anonymous，**禁止传 token / 口令**。
            detail: 附加信息 dict，序列化后统一脱敏。
            path: 请求路径，统一脱敏 query 值。
        返回: bool，是否成功写入。
        """
        payload = {
            "event": event if event in self.EVENTS else "UNKNOWN:" + str(event),
            "outcome": str(outcome),
            "actor": self._safe_actor(actor),
            "detail": self._scrub(detail),
            "path": self._scrub(path),
        }
        try:
            self.db.execute(
                "INSERT INTO audit_events "
                "(event,outcome,actor,detail,path,created_at) "
                "VALUES (?,?,?,?,?,?)",
                (payload["event"], payload["outcome"], payload["actor"],
                 payload["detail"], payload["path"], self.db.now()))
            return True
        except Exception as exc:  # 审计旁路：任何失败都不影响主流程
            self.errors.append({"event": event, "error": type(exc).__name__})
            return False

    def _safe_actor(self, actor):
        """主体标识清洗：只保留短用户名风格字符串，超长或含分隔符号则匿名化。

        参数: actor: 原始主体字符串。
        返回: str，安全主体标识（最长 64 字符）。
        """
        text = str(actor or "anonymous").strip()
        if not text or len(text) > 64 or any(c in text for c in " \t\r\n=,;\"'"):
            return "anonymous"
        return self._scrub(text)

    def _scrub(self, value):
        """把任意值序列化为 str 并脱敏；None 返回空串。

        参数: value: dict / str / 任意对象。
        返回: str，脱敏后的文本。
        """
        if value is None:
            return ""
        if isinstance(value, (dict, list, tuple)):
            text = json.dumps(value, ensure_ascii=False, default=str)
        else:
            text = str(value)
        return self.redactor.redact(text) if self.redactor else text

    def query(self, limit=50, event=None):
        """只读查询最近审计事件，返回 dict 列表（detail/path 已脱敏存储）。

        参数:
            limit: 返回条数，夹在 1–200。
            event: 可选事件码过滤。
        返回: list[dict]，按 id 倒序。
        """
        n = max(1, min(200, int(limit)))
        if event:
            return self.db.query(
                "SELECT * FROM audit_events WHERE event=? "
                "ORDER BY id DESC LIMIT ?", (event, n))
        return self.db.query(
            "SELECT * FROM audit_events ORDER BY id DESC LIMIT ?", (n,))

    def summary(self):
        """按事件码聚合计数，返回 {total, by_event, errors}。"""
        rows = self.db.query(
            "SELECT event, COUNT(*) AS n FROM audit_events GROUP BY event "
            "ORDER BY n DESC")
        return {"total": sum(r["n"] for r in rows),
                "by_event": {r["event"]: r["n"] for r in rows},
                "errors": list(self.errors)}

    @staticmethod
    def redaction_marker():
        """返回统一脱敏标记，供验证脚本断言 detail 中确已脱敏。"""
        return REDACTED

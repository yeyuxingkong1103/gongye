"""API 路由：路径解析、鉴权分发与统一响应封装。"""
import os

from .errors import ApiError


class ApiRouter:
    """把 (method, path, query, body, token) 分发到对应 Service。

    公开接口（health / meta / register / login）无需 token；其余接口先经
    AuthService.identify 取得身份，业务查询一律带 user_id 约束。
    B2 起 /api/debug/session 默认下线，显式开启时仍要求管理员身份。
    """

    def __init__(self, db, config, auth, diagnosis, workorders, monitor,
                 audit=None):
        """保存依赖引用。

        参数:
            db: Database；config: AppConfig；其余为各业务 Service 实例。
            audit: B6 可选 AuditLogger；None 时退化为不记审计（向后兼容）。
        """
        self.db = db
        self.config = config
        self.auth = auth
        self.diagnosis = diagnosis
        self.workorders = workorders
        self.monitor = monitor
        self.audit = audit

    def _record(self, event, outcome="OK", actor="", detail=None, path=""):
        """旁路记录审计（审计器缺省时静默跳过），绝不改变响应。"""
        if self.audit:
            self.audit.record(event, outcome, actor=actor, detail=detail,
                              path=path)

    @staticmethod
    def ok(data, status=200):
        """构造统一成功响应。"""
        return status, {"ok": True, "data": data}

    def handle(self, method, path, query, body, token):
        """路由主入口，返回 (http_status, response_dict)。

        可预期业务错误转 JSON；未知异常向上抛给 HTTP 层记录日志。
        """
        try:
            return self._dispatch(method, path, query, body, token)
        except ApiError as exc:
            return exc.status, exc.to_dict()

    def _dispatch(self, method, path, query, body, token):
        """按路径分发；未匹配返回 404。"""
        if method == "GET" and path == "/api/health":
            return self.ok({"status": "ok", "version": self.config.version,
                            "engine": self.config.engine, "port": self.config.port,
                            "storage": "SQLITE_FILE", "live_models": False})
        if method == "GET" and path == "/api/meta":
            return self.ok({"name": "工业设备故障智能诊断与工单管理平台",
                            "version": self.config.version,
                            "engine": self.config.engine,
                            "notice": "诊断推理为确定性本地代理，未接真实 LLM/SCADA/ERP/EAM"})
        if path.startswith("/api/auth/"):
            return self._auth_routes(method, path, body, token)

        user = self.auth.identify(token)
        if not user:
            # B6：匿名/失效会话访问受保护接口计入审计（path 已脱敏 query）。
            self._record("AUTH_UNAUTHORIZED", "DENIED", actor="anonymous",
                         detail={"reason": "invalid_or_expired_session"}, path=path)
            raise ApiError("UNAUTHORIZED", "登录已失效，请重新登录", 401)

        # B2：会话诊断端点默认下线；显式开启后仍要求管理员会话，
        # 未登录在上方统一 401，非管理员 403，杜绝匿名信息泄露。
        if method == "GET" and path == "/api/debug/session":
            if not self.config.debug_endpoint_enabled:
                raise ApiError("NOT_FOUND", "接口不存在: " + path, 404)
            if user.get("role") != "admin":
                self._record("DEBUG_ENDPOINT_DENIED", "DENIED",
                             actor=user.get("username", ""),
                             detail={"reason": "not_admin"}, path=path)
                raise ApiError("FORBIDDEN", "仅管理员可使用会话诊断", 403)
            self._record("DEBUG_ENDPOINT_ACCESS", "OK",
                         actor=user.get("username", ""),
                         detail={"reason": "admin_debug"}, path=path)
            return self.ok(self._debug_session(token))

        if method == "GET" and path == "/api/knowledge":
            return self.ok(self._knowledge(query))
        if method == "GET" and path == "/api/questions":
            return self.ok(self._questions(query))
        if method == "POST" and path == "/api/diagnosis":
            return self.ok(self.diagnosis.run(user, body))
        if method == "GET" and path == "/api/diagnosis/latest":
            return self.ok(self.diagnosis.latest(user))
        if method == "GET" and path.startswith("/api/traces/"):
            return self.ok(self.diagnosis.get_trace(user, path.rsplit("/", 1)[-1]))
        if method == "GET" and path == "/api/workorders":
            return self.ok(self.workorders.list(user))
        if method == "POST" and path == "/api/workorders":
            return self.ok(self.workorders.create(user, body))
        if method == "GET" and path.startswith("/api/workorders/"):
            return self.ok(self.workorders.get(user, path.rsplit("/", 1)[-1]))
        if method == "PATCH" and path.startswith("/api/workorders/") \
                and path.endswith("/status"):
            wid = path.split("/")[3]
            status = body.get("status")
            if not status:
                raise ApiError("MISSING_STATUS", "缺少目标状态")
            return self.ok(self.workorders.change_status(user, wid, str(status)))
        if method == "GET" and path == "/api/badcases":
            return self.ok(self._badcases(query))
        if method == "GET" and path == "/api/monitor/summary":
            return self.ok(self.monitor.summary())
        raise ApiError("NOT_FOUND", "接口不存在: " + path, 404)

    def _auth_routes(self, method, path, body, token):
        """账号相关路由；logout/me 依赖 token。

        B5 新增只读 /api/auth/config：返回当前生效的鉴权适配层公开配置，
        供运维与自动化验证 profile，不含任何密钥或 token。
        """
        if method == "GET" and path == "/api/auth/config":
            return self.ok(self.config.transport.client_config())
        if method == "POST" and path == "/api/auth/register":
            return self.ok(self.auth.register(body), 201)
        if method == "POST" and path == "/api/auth/login":
            return self.ok(self.auth.login(body))
        if method == "POST" and path == "/api/auth/logout":
            return self.ok(self.auth.logout(token))
        if method == "GET" and path == "/api/auth/me":
            user = self.auth.identify(token)
            if not user:
                raise ApiError("UNAUTHORIZED", "登录已失效", 401)
            return self.ok({"user": user})
        raise ApiError("NOT_FOUND", "接口不存在: " + path, 404)

    def _knowledge(self, query):
        """知识库检索：q 为空时返回前 N 条，q 非空时按现象/根因模糊匹配。"""
        q = (query.get("q") or [""])[0].strip()
        limit = self._limit(query)
        if q:
            like = "%" + q + "%"
            rows = self.db.query(
                "SELECT * FROM knowledge WHERE symptom LIKE ? OR root_cause LIKE ? "
                "OR source_section LIKE ? OR repair_action LIKE ? LIMIT ?",
                (like, like, like, like, limit))
        else:
            rows = self.db.query("SELECT * FROM knowledge LIMIT ?", (limit,))
        return {"items": rows, "total": self.db.count("knowledge"), "query": q}

    def _questions(self, query):
        """返回 Golden Test Set 示例问题（用于诊断页快捷提问）。"""
        limit = self._limit(query, default=12)
        rows = self.db.query("SELECT * FROM questions LIMIT ?", (limit,))
        return {"items": rows, "total": self.db.count("questions")}

    def _badcases(self, query):
        """Badcase 台账，支持按 error_type 过滤。"""
        etype = (query.get("error_type") or [""])[0].strip()
        limit = self._limit(query, default=50)
        if etype:
            rows = self.db.query(
                "SELECT * FROM badcases WHERE error_type=? LIMIT ?", (etype, limit))
        else:
            rows = self.db.query("SELECT * FROM badcases LIMIT ?", (limit,))
        dist = self.db.query(
            "SELECT error_type, COUNT(*) AS n FROM badcases GROUP BY error_type ORDER BY n DESC")
        return {"items": rows, "total": self.db.count("badcases"),
                "distribution": dist, "filter": etype}

    def _debug_session(self, token):
        """只读会话诊断（默认下线，仅显式开启且管理员鉴权通过可达）。

        参数:
            token: 从请求头提取的会话 token（不再接受 query 注入任意 token）。
        返回: 仅含 token 前缀与计数的诊断 dict，不泄露完整 token。
        """
        recent = self.db.query(
            "SELECT token FROM sessions ORDER BY created_at DESC LIMIT 5")
        return {
            "pid": os.getpid(),
            # B6：绝对路径不再对外返回，改为脱敏后的 {DATA_DIR} 标记；
            # 该端点默认下线且仅管理员可达，此改动不影响默认零配置行为。
            "db_path": self.config.redactor.redact_path(self.config.db_path),
            "sessions_count": self.db.count("sessions"),
            "recent_token_prefixes": [r["token"][:8] for r in recent],
            "header_prefix": token[:8],
            "identified": bool(self.auth.identify(token)),
        }

    @staticmethod
    def _limit(query, default=20):
        """解析 limit 参数并夹在 1–50，避免大结果集。"""
        try:
            n = int((query.get("limit") or [str(default)])[0])
        except ValueError:
            n = default
        return max(1, min(50, n))

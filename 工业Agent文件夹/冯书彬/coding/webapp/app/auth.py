"""账号与会话服务：PBKDF2 密码哈希、注册、登录、登出、鉴权。"""
import hashlib
import secrets
from datetime import datetime, timedelta

from .errors import ApiError


class AuthService:
    """账号体系。

    密码在服务端用 PBKDF2-SHA256 + 每用户随机盐派生，数据库不存明文；
    会话 token 存服务端 sessions 表，可随时失效；所有业务查询按 user_id 隔离。
    """

    ROLES = ("admin", "engineer", "inspector")
    # B1：历史公开演示账号名。线上沙箱可能复用旧 SQLite 文件，因此需要
    # 在登录与会话校验两处主动退役，而不是只删掉「创建」逻辑。
    LEGACY_DEMO_NAMES = ("admin", "engineer", "inspector")
    RESERVED_NAMES = ("admin", "engineer", "inspector", "root",
                      "administrator", "superuser")

    def __init__(self, db, config, audit=None):
        """初始化。

        参数:
            db: Database 实例。
            config: AppConfig 实例（读取会话有效期）。
            audit: B6 可选 AuditLogger；None 时退化为不记审计（向后兼容）。
        """
        self.db = db
        self.config = config
        self.audit = audit

    def _record(self, event, outcome="OK", actor="", detail=None):
        """旁路记录一条安全审计事件；审计器缺省或失败时静默跳过。

        参数:
            event: 事件码；outcome: 结果标签；actor: 主体（仅用户名）；
            detail: 附加 dict，**禁止含口令/token/请求体**。
        返回: None
        """
        if self.audit:
            self.audit.record(event, outcome, actor=actor, detail=detail)

    @staticmethod
    def _hash(password, salt):
        """PBKDF2-SHA256 派生（12 万次迭代）。参数与返回值均为 str。"""
        return hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt.encode("utf-8"), 120000
        ).hex()

    def register(self, payload):
        """注册账号，返回公开身份 dict；重名返回 409。

        B1 安全加固：公开分享链接上禁止通过注册自选 admin/engineer 提权，
        一律授予最低权限角色 inspector；管理员只能由部署者显式引导。
        参数: payload 含 username/password/display_name；返回公开身份 dict。
        """
        username = str(payload.get("username", "")).strip().lower()
        password = str(payload.get("password", ""))
        display = str(payload.get("display_name", "")).strip() or username
        role = "inspector"
        if not 3 <= len(username) <= 32:
            self._record("AUTH_REGISTER_DENIED", "DENIED", actor=username,
                         detail={"reason": "invalid_username"})
            raise ApiError("INVALID_USERNAME", "账号长度需为 3–32 个字符")
        if len(password) < 6:
            self._record("AUTH_REGISTER_DENIED", "DENIED", actor=username,
                         detail={"reason": "weak_password"})
            raise ApiError("WEAK_PASSWORD", "密码至少 6 位")
        reserved = set(self.RESERVED_NAMES) | {
            self.config.bootstrap_admin_username}
        if username in reserved:
            self._record("AUTH_REGISTER_DENIED", "DENIED", actor=username,
                         detail={"reason": "reserved_name"})
            raise ApiError("RESERVED_USERNAME", "该账号名为系统保留名称，请更换", 409)
        if self.db.query_one("SELECT id FROM users WHERE username=?", (username,)):
            self._record("AUTH_REGISTER_DENIED", "DENIED", actor=username,
                         detail={"reason": "user_exists"})
            raise ApiError("USER_EXISTS", "该账号已存在，请直接登录", 409)
        salt = secrets.token_hex(16)
        self.db.execute(
            "INSERT INTO users (username,password_hash,salt,role,display_name,created_at) "
            "VALUES (?,?,?,?,?,?)",
            (username, self._hash(password, salt), salt, role, display, self.db.now()))
        self._record("AUTH_REGISTER_OK", "OK", actor=username,
                     detail={"role": role})
        return {"username": username, "display_name": display, "role": role}

    def login(self, payload):
        """校验密码并签发会话，返回 {token, expires_at, user}。

        B1：历史公开演示账号名一律拒绝登录（不依赖数据库是否残留），
        避免沙箱复用旧 SQLite 时旧口令仍可进入。
        """
        username = str(payload.get("username", "")).strip().lower()
        password = str(payload.get("password", ""))
        if username in self.LEGACY_DEMO_NAMES:
            self._record("AUTH_LOGIN_DENIED", "DENIED", actor=username,
                         detail={"reason": "legacy_demo_name"})
            raise ApiError("BAD_CREDENTIALS", "账号或密码不正确", 401)
        row = self.db.query_one("SELECT * FROM users WHERE username=?", (username,))
        if not row or self._hash(password, row["salt"]) != row["password_hash"]:
            self._record("AUTH_LOGIN_DENIED", "DENIED", actor=username,
                         detail={"reason": "bad_credentials"})
            raise ApiError("BAD_CREDENTIALS", "账号或密码不正确", 401)
        token = secrets.token_urlsafe(32)
        expires = (datetime.utcnow() + timedelta(hours=self.config.session_ttl_hours)) \
            .isoformat(timespec="seconds") + "Z"
        self.db.execute(
            "INSERT INTO sessions (token,user_id,created_at,expires_at) VALUES (?,?,?,?)",
            (token, row["id"], self.db.now(), expires))
        # 审计只记主体与角色，绝不记 token / 口令（B6 硬约束）。
        self._record("AUTH_LOGIN_OK", "OK", actor=username,
                     detail={"role": row["role"]})
        return {"token": token, "expires_at": expires, "user": self._public(row)}

    def logout(self, token):
        """销毁会话（幂等），返回 {"logged_out": True}。"""
        self.db.execute("DELETE FROM sessions WHERE token=?", (token,))
        self._record("AUTH_LOGOUT", "OK", actor="session_owner")
        return {"logged_out": True}

    def ensure_bootstrap_admin(self):
        """按私有环境变量引导单个管理员账号（幂等），返回新增账号数。

        B1 修复：删除原 ensure_demo_accounts() 及 3 组公开演示口令。
        未设置 BOOTSTRAP_ADMIN_PASSWORD 时线上不预置任何账号，使用者
        在登录页自助注册（固定 inspector 角色）；口令仅来自部署环境，
        不写入源码、前端、文档、数据库明文或日志。
        """
        username = self.config.bootstrap_admin_username
        password = self.config.bootstrap_admin_password
        if not password or not username:
            return 0
        if self.db.query_one("SELECT id FROM users WHERE username=?", (username,)):
            return 0
        salt = secrets.token_hex(16)
        self.db.execute(
            "INSERT INTO users (username,password_hash,salt,role,display_name,created_at) "
            "VALUES (?,?,?,?,?,?)",
            (username, self._hash(password, salt), salt, "admin",
             "系统管理员", self.db.now()))
        # 只记来源类型（env / file），不记口令本身。
        self._record("BOOTSTRAP_ADMIN_CREATED", "OK", actor=username,
                     detail={"secret_source":
                             self.config.bootstrap_secret_meta["source"]})
        return 1

    def identify(self, token):
        """按 token 返回公开身份；无效、过期或历史演示账号返回 None。

        B1：旧演示账号已签发的会话在此立即失效，即使旧库未重建。
        """
        if not token:
            return None
        row = self.db.query_one(
            "SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id "
            "WHERE s.token=? AND s.expires_at>?", (token, self.db.now()))
        if row and row["username"] in self.LEGACY_DEMO_NAMES:
            return None
        return self._public(row) if row else None

    @staticmethod
    def _public(row):
        """过滤 password_hash / salt，只暴露前端需要的字段。"""
        return {"id": row["id"], "username": row["username"],
                "display_name": row["display_name"], "role": row["role"]}

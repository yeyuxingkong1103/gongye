"""运行配置：集中管理端口、路径、安全参数与代理口径声明。"""
import os
from pathlib import Path

from .auth_transport import AuthTransport
from .log_redactor import LogRedactor
from .secret_guard import SecretSource, PLATFORM_NOTE


class AppConfig:
    """应用配置对象。

    所有路径相对应用根目录解析，保证本地与发布沙箱（任意工作目录）行为一致。
    属性 port 优先取环境变量 PORT，这是发布平台注入单端口的硬性要求。
    """

    def __init__(self, root=None, port=None):
        """初始化配置。

        参数:
            root: 应用根目录 Path，缺省为本文件所在包的上一级。
            port: 监听端口，缺省读环境变量 PORT，再缺省 8899。
        """
        self.root = Path(root) if root else Path(__file__).resolve().parent.parent
        self.port = int(port or os.environ.get("PORT", "8899"))
        self.host = "0.0.0.0"
        self.static_dir = self.root / "static"
        # B4：数据目录可通过 APP_DATA_DIR 外置到持久化卷；seed.json 仍随应用发布。
        self.data_dir = Path(os.environ.get("APP_DATA_DIR") or
                             (self.root / "data"))
        self.db_path = self.data_dir / "app.db"
        self.seed_path = self.root / "data" / "seed.json"
        # B4：备份目录默认落在数据目录内（发布沙箱必定可写），运维可外置。
        self.backup_dir = Path(os.environ.get("APP_BACKUP_DIR") or
                               (self.data_dir / "backups"))
        # B6：日志目录可外置（发布沙箱 / 测试隔离）；缺省仍为 root/logs，
        # 与历史行为一致，不传该变量时逐字等价。
        self.log_dir = Path(os.environ.get("APP_LOG_DIR") or
                            (self.root / "logs"))
        self.log_path = self.log_dir / "webapp.log"
        self.session_ttl_hours = 12
        self.max_question_len = 500
        self.low_confidence = 0.75
        # 诚实声明：诊断引擎为确定性本地检索代理，不接真实大模型。
        self.engine = "LOCAL_RULE_PROXY_NO_LLM"
        self.version = "1.2.9"
        # B1 安全加固：线上默认不预置任何账号，源码/前端/文档不含明文口令。
        # B6：口令改由 SecretSource 解析，支持 BOOTSTRAP_ADMIN_PASSWORD_FILE
        # （Docker/K8s secret 挂载文件）；未注入时行为与 B1 完全一致（空串）。
        # meta 只含来源/长度等公开信息，绝不写日志、不入库、不进版本库。
        self.bootstrap_admin_username = os.environ.get(
            "BOOTSTRAP_ADMIN_USERNAME", "sysadmin").strip().lower()
        self.secret_source = SecretSource(os.environ)
        self.bootstrap_admin_password, self.bootstrap_secret_meta = \
            self.secret_source.resolve("BOOTSTRAP_ADMIN_PASSWORD")
        # 平台密钥管理服务（Vault/KMS）依赖托管平台能力，如实声明未实现。
        self.secret_platform_note = PLATFORM_NOTE
        # B2 安全加固：会话诊断端点默认下线，显式开启后仍要求管理员鉴权。
        self.debug_endpoint_enabled = os.environ.get("APP_DEBUG_ENDPOINT") == "1"
        # B5：鉴权传输适配层（platform/standard/custom）；零配置即线上等价。
        self.transport = AuthTransport.from_env()
        # B6：统一日志脱敏器。分享参数名随 B5 profile 动态注入（如 sharecode /
        # ticket），绝对路径映射为 {APP_ROOT}/{DATA_DIR} 等标记后写日志。
        self.redactor = LogRedactor(
            share_params=(self.transport.share_param,),
            path_roots={"APP_ROOT": self.root, "DATA_DIR": self.data_dir,
                        "BACKUP_DIR": self.backup_dir, "LOG_DIR": self.log_dir})

    @classmethod
    def from_env(cls):
        """从环境变量构造配置（发布沙箱注入 PORT）。返回 AppConfig 实例。"""
        return cls(port=os.environ.get("PORT"))

    def ensure_dirs(self):
        """幂等创建数据与日志目录，返回 self 便于链式调用。"""
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        return self

"""应用入口：单端口 HTTP 服务（绑定 0.0.0.0 / 读取 $PORT）。

同时提供静态 SPA 资源与 /api/* REST 接口。仅依赖 Python 标准库，
满足发布沙箱「一个 HTTP 端口、无外部数据库进程」的约束。
"""
import json
import traceback
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

from app.config import AppConfig
from app.database import Database
from app.auth import AuthService
from app.diagnosis import DiagnosisService
from app.workorder import WorkOrderService
from app.monitor import MonitorService
from app.router import ApiRouter
from app.errors import ApiError
from app.audit import AuditLogger
from app.secret_guard import SecretLeakScanner

MIME = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
}


class WebApplication:
    """依赖组装与服务器生命周期管理。"""

    def __init__(self, config):
        """构建存储与全部 Service，注入 ApiRouter。

        参数:
            config: AppConfig 实例。
        """
        self.config = config
        # B4：区分「复用已有库」与「沙箱重建后首次初始化」，前者启动前自动热备。
        pre_existing = config.db_path.exists()
        self.db = Database(config)
        # B6：审计器先于各 Service 构造，注入后由各 Service 记录安全事件。
        self.audit = AuditLogger(self.db, config.redactor)
        self.auth = AuthService(self.db, config, self.audit)
        # B1：不再预置公开演示账号；仅当部署者注入私有口令时引导管理员。
        self.auth.ensure_bootstrap_admin()
        self.diagnosis = DiagnosisService(self.db, config, self.audit)
        self.workorders = WorkOrderService(self.db, config)
        self.monitor = MonitorService(self.db, config)
        self.router = ApiRouter(self.db, config, self.auth, self.diagnosis,
                                self.workorders, self.monitor, self.audit)
        # B4：复用旧库时做一次幂等在线热备；备份失败只记录、绝不阻断服务启动。
        self.backup_note = {"skipped": True, "reason": "fresh_db"}
        if pre_existing:
            try:
                from data_backup import DataBackupManager
                self.backup_note = DataBackupManager(config).snapshot()
            except Exception as exc:
                self.backup_note = {"skipped": True,
                                    "reason": "backup_error:%s" % exc}

    def log(self, message):
        """追加一行带时间戳的日志并输出到 stdout；写入前统一经 B6 脱敏。

        参数:
            message: 任意日志内容（HTTP 请求行 / traceback / 启动信息等）。
        说明: 这是全应用唯一的日志出口，脱敏在此收口，覆盖所有调用方。
        """
        safe = self.config.redactor.redact(message)
        line = datetime.now().strftime("%Y-%m-%d %H:%M:%S") + " " + safe
        try:
            with self.config.log_path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            pass
        print(line, flush=True)

    def run(self):
        """启动线程化 HTTP 服务器并阻塞运行，直到 Ctrl+C。"""
        RequestHandler.app = self
        server = ThreadingHTTPServer((self.config.host, self.config.port), RequestHandler)
        server.daemon_threads = True
        # B6：START 行里的 db 绝对路径由脱敏器映射为 {DATA_DIR}；
        # 从这一行起所有日志（含异常 traceback、HTTP 请求行）都已脱敏。
        self.log("START host=%s port=%s engine=%s version=%s db=%s" %
                 (self.config.host, self.config.port, self.config.engine,
                  self.config.version, self.config.db_path))
        self.log("BACKUP %s" % json.dumps(self.backup_note, ensure_ascii=False))
        self.audit.record("SERVICE_START", "OK", actor="system",
                          detail={"port": self.config.port,
                                  "engine": self.config.engine,
                                  "secret_source":
                                      self.config.bootstrap_secret_meta["source"]})
        self._startup_security_scan()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            self.log("STOP requested")
        finally:
            server.server_close()
            self.audit.record("SERVICE_STOP", "OK", actor="system")
            self.log("STOP server closed")

    def _startup_security_scan(self):
        """启动时只读复核 DB 是否含明文配置 / 已知密钥，记录脱敏摘要。

        说明: 只把命中数与规则类别写入日志与审计，绝不打印任何明文值；
              扫描为模式匹配，结果如实写入 B6 证据，不宣称绝对无泄漏。
        """
        known = [self.config.bootstrap_admin_password] \
            if self.config.bootstrap_admin_password else []
        try:
            report = SecretLeakScanner(self.db, self.config,
                                       known_secrets=known,
                                       redactor=self.config.redactor).scan_db()
            self.audit.record("SECRET_LEAK_SCAN",
                              "OK" if report["ok"] else "ERROR", actor="system",
                              detail={"tables": len(report["tables"]),
                                      "columns": report["columns_scanned"],
                                      "findings": len(report["findings"]),
                                      "design_allow": len(report["design_allow"])})
            self.log("SECURITY_SCAN tables=%d columns=%d findings=%d "
                     "design_allow=%d" %
                     (len(report["tables"]), report["columns_scanned"],
                      len(report["findings"]), len(report["design_allow"])))
        except Exception as exc:
            # 自检失败不阻断服务：如实记录异常类型，不吞掉错误细节以外的信息。
            self.log("SECURITY_SCAN_ERROR type=%s" % type(exc).__name__)


class RequestHandler(BaseHTTPRequestHandler):
    """HTTP 请求处理：静态资源或 /api/* 转发给 ApiRouter。"""

    app = None
    server_version = "IndustrialAgent/1.2.9"
    protocol_version = "HTTP/1.1"

    def handle_one_request(self):
        """吞掉 keep-alive 下客户端提前关连引发的 ConnectionResetError。

        Windows 上浏览器/客户端复用连接后直接关闭会触发该异常，属正常断连，
        不应在 stderr 打印 traceback 污染服务日志。
        """
        try:
            super().handle_one_request()
        except (ConnectionResetError, BrokenPipeError):
            self.close_connection = True

    def do_GET(self):
        """处理 GET。"""
        self._dispatch("GET")

    def do_POST(self):
        """处理 POST。"""
        self._dispatch("POST")

    def do_PATCH(self):
        """处理 PATCH（工单状态流转）。"""
        self._dispatch("PATCH")

    def do_OPTIONS(self):
        """处理跨域预检。"""
        self._send(200, {}, b"")

    def _dispatch(self, method):
        """统一分发：解析路径与请求体，区分 API 与静态资源。"""
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)
        try:
            if path.startswith("/api/"):
                body = self._read_body() if method in ("POST", "PATCH") else {}
                token = self._token()
                status, payload = self.app.router.handle(method, path, query, body, token)
                self._json(status, payload)
            else:
                self._static(path)
        except ApiError as exc:
            self._json(exc.status, exc.to_dict())
        except Exception:
            self.app.log("ERROR " + traceback.format_exc())
            self._json(500, {"ok": False, "error": {
                "code": "INTERNAL_ERROR", "message": "服务内部错误，请查看服务日志"}})

    def _token(self):
        """提取会话 token：委托 B5 鉴权传输适配层按配置优先级提取。

        默认 platform profile 等价于「优先 X-Session-Token，回退 Authorization
        Bearer」；自有域名可切 standard 用标准 Bearer，无需改本文件。
        """
        return self.app.config.transport.extract_token(self.headers)

    def _read_body(self):
        """读取并解析 JSON 请求体；非法 JSON 返回 400 业务错误。"""
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise ApiError("BAD_JSON", "请求体不是合法 JSON", 400)
        if not isinstance(data, dict):
            raise ApiError("BAD_JSON", "请求体必须是 JSON 对象", 400)
        return data

    def _static(self, path):
        """提供静态文件；做目录穿越防护，根路径映射到 index.html。"""
        root = self.app.config.static_dir.resolve()
        rel = "index.html" if path in ("", "/") else path.lstrip("/")
        target = (root / rel).resolve()
        if not str(target).startswith(str(root)):
            self._send(403, {"Content-Type": "text/plain; charset=utf-8"},
                       "禁止访问".encode("utf-8"))
            return
        if target.is_dir():
            target = target / "index.html"
        if not target.is_file():
            self._send(404, {"Content-Type": "text/plain; charset=utf-8"},
                       "页面不存在".encode("utf-8"))
            return
        content = target.read_bytes()
        ctype = MIME.get(target.suffix.lower(), "application/octet-stream")
        # B5：仅对首页模板内联注入鉴权配置，避免「先拉配置才能发请求」的死锁；
        # 静态托管（占位符未替换）时前端 AuthConfig 自动回退 platform 默认值。
        if target.name == "index.html":
            marker = b"<!--__AUTH_CONFIG__-->"
            if marker in content:
                injected = self.app.config.transport.config_script().encode("utf-8")
                content = content.replace(marker, injected)
        self._send(200, {"Content-Type": ctype, "Cache-Control": "no-cache"}, content)

    def _json(self, status, payload):
        """序列化 JSON 响应。"""
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send(status, {"Content-Type": "application/json; charset=utf-8"}, data)

    def _send(self, status, headers, body):
        """写响应头与响应体，附带必要的 CORS 头。"""
        self.send_response(status)
        for key, value in headers.items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers",
                         self.app.config.transport.cors_allow_headers)
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PATCH, OPTIONS")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        """覆盖默认 stderr 日志，统一写入应用日志。"""
        if self.app:
            self.app.log("HTTP " + (fmt % args))


if __name__ == "__main__":
    WebApplication(AppConfig.from_env()).run()

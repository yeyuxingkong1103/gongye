"""E2 · B6 验证基础设施：独立服务进程、真实日志目录与只读 DB 访问。

复用 E1 的 free_port / Http，但额外支持 B6 新增环境变量：
APP_LOG_DIR（隔离日志目录）、BOOTSTRAP_ADMIN_PASSWORD_FILE（secret 挂载文件）、
APP_DEBUG_ENDPOINT。所有服务均用独立临时数据/日志目录，避免串扰与污染
仓库内已有日志（用户要求历史不重写）。
"""
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

# 需从父进程环境清除的键：保证「零配置」服务真的零配置。
CLEAN_KEYS = (
    "APP_AUTH_PROFILE", "APP_SHARE_PARAM", "APP_SESSION_HEADER",
    "APP_TOKEN_SCHEME", "APP_SESSION_FALLBACK", "APP_CORS_ALLOW_HEADERS",
    "APP_AUTH_HINT", "BOOTSTRAP_ADMIN_PASSWORD", "BOOTSTRAP_ADMIN_USERNAME",
    "BOOTSTRAP_ADMIN_PASSWORD_FILE", "APP_DEBUG_ENDPOINT", "APP_LOG_DIR",
    "APP_DATA_DIR", "APP_BACKUP_DIR",
)


def free_port():
    """向系统申请一个当前空闲的 TCP 端口。返回 int。"""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class B6Server:
    """管理一个 Web 应用子进程：启动、就绪探测、停止、日志与 DB 只读。"""

    def __init__(self, root, tag, env=None, bootstrap_secret=None,
                 debug=False, isolate_log=True):
        """参数:
            root: 项目根 Path。
            tag: 标签（用于临时目录命名）。
            env: 额外注入的环境变量 dict；None 表示零配置。
            bootstrap_secret: 非 None 时写入临时 secret 文件并用 *_FILE 注入。
            debug: 是否开启 APP_DEBUG_ENDPOINT=1。
            isolate_log: 是否把应用日志目录外置到临时区（B6 新增能力）。
        """
        self.root = Path(root)
        self.webapp = self.root / "coding" / "webapp"
        self.tag = tag
        self.env = dict(env or {})
        self.port = free_port()
        self.base = "http://127.0.0.1:%d" % self.port
        self.tmp = Path(tempfile.mkdtemp(prefix="b6_%s_" % tag))
        self.data = self.tmp / "data"
        self.backups = self.tmp / "backups"
        self.logs = self.tmp / "logs"
        self.data.mkdir(parents=True, exist_ok=True)
        self.logs.mkdir(parents=True, exist_ok=True)
        self.secret_file = self.tmp / "secrets" / "bootstrap_admin.txt"
        self.bootstrap_secret = bootstrap_secret
        if bootstrap_secret is not None:
            self.secret_file.parent.mkdir(parents=True, exist_ok=True)
            self.secret_file.write_text(bootstrap_secret, encoding="utf-8")
        self.debug = debug
        self.isolate_log = isolate_log
        self.stdout_log = self.tmp / "server.log"
        self.app_log = self.logs / "webapp.log"
        self.proc = None

    def _env(self):
        """构造子进程环境：先清除全部相关变量，再按需注入。"""
        env = dict(os.environ)
        for key in CLEAN_KEYS:
            env.pop(key, None)
        env.update({"PORT": str(self.port), "APP_DATA_DIR": str(self.data),
                    "APP_BACKUP_DIR": str(self.backups),
                    "PYTHONIOENCODING": "utf-8"})
        if self.isolate_log:
            env["APP_LOG_DIR"] = str(self.logs)
        if self.bootstrap_secret is not None:
            env["BOOTSTRAP_ADMIN_PASSWORD_FILE"] = str(self.secret_file)
        if self.debug:
            env["APP_DEBUG_ENDPOINT"] = "1"
        env.update(self.env)
        return env

    def start(self, timeout=40):
        """启动并轮询 /api/health；返回是否就绪。"""
        self.proc = subprocess.Popen(
            [sys.executable, "server.py"], cwd=str(self.webapp),
            env=self._env(), stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
        for _ in range(timeout * 4):
            try:
                with urllib.request.urlopen(self.base + "/api/health",
                                            timeout=2) as r:
                    if r.status == 200:
                        return True
            except Exception:
                if self.proc.poll() is not None:
                    break
            time.sleep(0.25)
        return False

    def stop(self):
        """停止服务并把真实 stdout 落盘，返回合并后的文本。"""
        if not self.proc:
            return ""
        self.proc.terminate()
        try:
            out, _ = self.proc.communicate(timeout=6)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            out, _ = self.proc.communicate()
        text = out or ""
        self.stdout_log.write_text(text, encoding="utf-8")
        return text

    def all_log_text(self):
        """返回应用日志 + stdout 日志的合并文本（均为真实产物）。"""
        parts = []
        for path in (self.app_log, self.stdout_log):
            if path.is_file():
                parts.append(path.read_text(encoding="utf-8", errors="replace"))
        return "\n".join(parts)

    def db_query(self, sql, params=()):
        """只读查询服务 SQLite 文件，返回 dict 列表。"""
        con = sqlite3.connect(str(self.data / "app.db"))
        con.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in con.execute(sql, params).fetchall()]
        finally:
            con.close()


class Http:
    """极简真实 HTTP 客户端：可完全自定义请求头。"""

    def __init__(self, base):
        """参数: base: 服务根地址。"""
        self.base = base.rstrip("/")

    def call(self, method, path, body=None, headers=None):
        """发起真实请求，返回 (status, payload, resp_headers)。"""
        hdrs = {"Content-Type": "application/json"}
        if headers:
            hdrs.update(headers)
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") \
            if body is not None else None
        req = urllib.request.Request(self.base + path, data=data,
                                     headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                raw, status, rh = (resp.read().decode("utf-8", "replace"),
                                   resp.status, dict(resp.headers))
        except urllib.error.HTTPError as exc:
            raw, status, rh = (exc.read().decode("utf-8", "replace"),
                               exc.code, dict(exc.headers))
        except urllib.error.URLError as exc:
            return 0, {"error": str(exc.reason)}, {}
        try:
            payload = json.loads(raw)
        except ValueError:
            payload = raw[:2000]
        return status, payload, rh

    @staticmethod
    def data(payload, key):
        """安全取统一响应体的 data 字段。"""
        if isinstance(payload, dict) and isinstance(payload.get("data"), dict):
            return payload["data"].get(key)
        return None

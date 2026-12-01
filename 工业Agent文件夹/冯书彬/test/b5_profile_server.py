"""B5 集成测试基础设施：服务进程管理与真实 HTTP 客户端。

被 test/b5_auth_verify.py 复用。所有请求均为真实 HTTP，不模拟响应。
每个 profile 用独立临时数据目录与动态空闲端口，避免串扰与端口冲突。
"""
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

# 需要从父进程环境中清除的变量，保证「零配置」profile 真正零配置。
AUTH_ENV_KEYS = ("APP_AUTH_PROFILE", "APP_SHARE_PARAM", "APP_SESSION_HEADER",
                 "APP_TOKEN_SCHEME", "APP_SESSION_FALLBACK",
                 "APP_CORS_ALLOW_HEADERS", "APP_AUTH_HINT")
CLEAN_KEYS = AUTH_ENV_KEYS + ("BOOTSTRAP_ADMIN_PASSWORD", "BOOTSTRAP_ADMIN_USERNAME",
                              "APP_DEBUG_ENDPOINT")


def free_port():
    """向系统申请一个当前空闲的 TCP 端口并返回端口号。"""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class ProfileServer:
    """管理单个 Web 应用子进程：启动、等待就绪、停止、日志留档。"""

    def __init__(self, root, tag, auth_env=None, keep_dir=None):
        """参数:
            root: 项目根 Path。
            tag: profile 标签，用于证据命名。
            auth_env: 注入的 APP_AUTH_* 变量 dict；None 表示零配置。
            keep_dir: 可选固定数据目录；None 表示用临时目录。
        """
        self.root = Path(root)
        self.webapp = self.root / "coding" / "webapp"
        self.tag = tag
        self.auth_env = auth_env or {}
        self.port = free_port()
        self.base = "http://127.0.0.1:%d" % self.port
        import tempfile
        self.tmp = Path(keep_dir) if keep_dir else Path(
            tempfile.mkdtemp(prefix="b5_%s_" % tag))
        self.data = self.tmp / "data"
        self.backups = self.tmp / "backups"
        self.data.mkdir(parents=True, exist_ok=True)
        self.log_path = self.tmp / "server.log"
        self.proc = None

    def _env(self):
        """构造子进程环境：先清除所有鉴权/引导变量，再按 profile 注入。"""
        env = dict(os.environ)
        for key in CLEAN_KEYS:
            env.pop(key, None)
        env.update({"PORT": str(self.port), "APP_DATA_DIR": str(self.data),
                    "APP_BACKUP_DIR": str(self.backups), "PYTHONIOENCODING": "utf-8"})
        env.update(self.auth_env)
        return env

    def start(self, timeout=40):
        """启动服务并轮询 /api/health；返回是否就绪。"""
        self.proc = subprocess.Popen(
            [sys.executable, "server.py"], cwd=str(self.webapp),
            env=self._env(), stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
        for _ in range(timeout * 4):
            try:
                with urllib.request.urlopen(self.base + "/api/health", timeout=2) as r:
                    if r.status == 200:
                        return True
            except Exception:
                if self.proc.poll() is not None:
                    break
            time.sleep(0.25)
        return False

    def stop(self):
        """停止服务并把真实 stdout/stderr 写入日志，返回日志文本。"""
        if not self.proc:
            return ""
        self.proc.terminate()
        try:
            out, _ = self.proc.communicate(timeout=6)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            out, _ = self.proc.communicate()
        self.log_path.write_text(out or "", encoding="utf-8")
        return out or ""


class Http:
    """极简真实 HTTP 客户端：可完全自定义请求头，返回状态/响应体/响应头。"""

    def __init__(self, base):
        """参数: base: 服务根地址。"""
        self.base = base.rstrip("/")

    def call(self, method, path, body=None, headers=None):
        """发起一次请求。

        参数:
            method: GET/POST/PATCH/OPTIONS。
            path: 以 / 开头的路径。
            body: dict 或 None。
            headers: 完整请求头 dict（调用方自行决定会话头名与封装方式）。
        返回: (status:int, payload:dict|str, resp_headers:dict)。
        """
        hdrs = {"Content-Type": "application/json"}
        if headers:
            hdrs.update(headers)
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") \
            if body is not None else None
        req = urllib.request.Request(self.base + path, data=data,
                                     headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                raw, status, rh = resp.read().decode("utf-8", "replace"), \
                    resp.status, dict(resp.headers)
        except urllib.error.HTTPError as exc:
            raw, status, rh = exc.read().decode("utf-8", "replace"), \
                exc.code, dict(exc.headers)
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

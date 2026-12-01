"""B4 真实持久化验证：注册 → 建单 → 备份/导出 → 模拟沙箱重建 → 导入恢复。

全程真实启动本地 HTTP 服务、真实发 HTTP 请求、真实调用 data_backup.py CLI，
不模拟任何响应。结果落盘 test/data/b4_persistence_verify.json。
用法：python test/b4_persistence_verify.py
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path


class HttpClient:
    """最小真实 HTTP 客户端：向本地服务发请求并返回 (状态码, 解析后载荷)。"""

    def __init__(self, base: str):
        """参数: base: 服务地址，如 http://127.0.0.1:8901。"""
        self.base = base

    def call(self, method: str, path: str, body=None, token="", timeout=10):
        """执行请求；HTTP 错误也返回其状态码与响应体。"""
        headers = {"Content-Type": "application/json"}
        if token:
            headers["X-Session-Token"] = token
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(self.base + path, data=data,
                                     headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status, raw = resp.status, resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            status, raw = exc.code, exc.read().decode("utf-8", "replace")
        try:
            payload = json.loads(raw)
        except ValueError:
            payload = raw[:300]
        return status, payload


class B4PersistenceVerifier:
    """B4 端到端验证器：管理临时数据目录、服务进程与全部断言。"""

    @staticmethod
    def _free_port() -> int:
        """向系统申请一个真实空闲端口，避免与本机其他程序冲突。"""
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            return sock.getsockname()[1]

    def __init__(self, root: Path = None):
        """参数: root: 项目根目录，缺省本文件上一级。"""
        self.root = Path(root) if root else Path(__file__).resolve().parent.parent
        self.webapp = self.root / "coding" / "webapp"
        self.tmp = Path(tempfile.mkdtemp(prefix="b4_persist_"))
        self.data_dir = self.tmp / "data"
        self.backup_dir = self.tmp / "backups"
        self.data_dir.mkdir(parents=True)
        self.backup_dir.mkdir(parents=True)
        self.db = self.data_dir / "app.db"
        self.port = self._free_port()
        self.http = HttpClient("http://127.0.0.1:%d" % self.port)
        self.server_out = self.tmp / "server.out"
        self.proc = None
        self.results = []
        self.username = "b4user_" + datetime.now().strftime("%H%M%S")
        self.password = "B4Test@2026"
        self.trace_id = ""
        self.order_id = ""
        self.backup_path = ""
        self.export_path = ""

    # ---------- 基础设施 ----------
    def case(self, name: str, passed: bool, detail: str) -> None:
        """记录一条断言结果。"""
        self.results.append({"name": name, "passed": bool(passed),
                             "detail": str(detail)})
        print("[%s] %s: %s" % ("PASS" if passed else "FAIL", name, detail))

    def _env(self) -> dict:
        """构造服务与 CLI 共用的环境变量（数据/备份目录外置到临时区）。"""
        env = dict(os.environ)
        env.update({"PORT": str(self.port), "APP_DATA_DIR": str(self.data_dir),
                    "APP_BACKUP_DIR": str(self.backup_dir)})
        return env

    def _cli(self, *args) -> dict:
        """真实调用 data_backup.py CLI 并解析其 JSON 输出。"""
        proc = subprocess.run([sys.executable, "data_backup.py", *args],
                              cwd=str(self.webapp), env=self._env(),
                              capture_output=True, text=True, timeout=60)
        if proc.returncode != 0:
            return {"cli_error": proc.stderr.strip()[:400]}
        return json.loads(proc.stdout)

    def _start(self) -> bool:
        """启动服务子进程并等待 /api/health 就绪；输出留档便于复核。"""
        with self.server_out.open("a", encoding="utf-8") as out:
            self.proc = subprocess.Popen(
                [sys.executable, "server.py"], cwd=str(self.webapp),
                env=self._env(), stdout=out, stderr=subprocess.STDOUT)
        for _ in range(40):
            if self.proc.poll() is not None:
                return False  # 进程已退出，日志见 server.out
            try:
                status, _ = self.http.call("GET", "/api/health")
                if status == 200:
                    return True
            except Exception:
                pass
            time.sleep(0.25)
        return False

    def _stop(self) -> None:
        """终止服务子进程并等待退出。"""
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None
        time.sleep(0.4)

    def _data(self, payload, key):
        """安全读取响应 data 字段。"""
        data = payload.get("data") if isinstance(payload, dict) else None
        return data.get(key) if isinstance(data, dict) else None

    # ---------- 主流程 ----------
    def run(self):
        """执行完整迁移验证并落盘证据，返回汇总 dict。"""
        try:
            self._execute()
        finally:
            self._stop()
        passed = sum(1 for r in self.results if r["passed"])
        out = {"schema": "b4.persistence_verify/v1",
               "time": datetime.now().isoformat(timespec="seconds"),
               "tmp_dir": str(self.tmp), "port": self.port,
               "server_log": str(self.server_out), "username": self.username,
               "checks": self.results, "passed": passed,
               "total": len(self.results),
               "conclusion": "PASS" if passed == len(self.results) else "FAIL"}
        dest = self.root / "test/data/b4_persistence_verify.json"
        dest.write_text(json.dumps(out, ensure_ascii=False, indent=2),
                        encoding="utf-8")
        return out

    def _execute(self):
        """按「真实业务 → 备份 → 销毁重建 → 导入 → 恢复」顺序执行断言。"""
        # 1) 首次启动（空数据目录，由 seed.json 初始化）
        ready = self._start()
        self.case("01 服务启动且 health=200", ready,
                  "port=%d log=%s" % (self.port, self.server_out))
        if not ready:
            raise RuntimeError("服务未就绪，日志见 %s" % self.server_out)
        st, reg = self.http.call("POST", "/api/auth/register",
                                 {"username": self.username,
                                  "password": self.password,
                                  "display_name": "B4迁移验证账号"})
        self.case("02 注册业务账号", st == 201, "HTTP %s role=%s" %
                  (st, self._data(reg, "role")))
        st, login = self.http.call("POST", "/api/auth/login",
                                   {"username": self.username,
                                    "password": self.password})
        token = self._data(login, "token") or ""
        self.case("03 登录签发 token", st == 200 and bool(token), "HTTP %s" % st)
        st, diag = self.http.call("POST", "/api/diagnosis",
                                  {"question": "SF/ERR 电机启动即跳闸是怎么回事？现场如何排查？"},
                                  token=token)
        self.trace_id = self._data(diag, "trace_id") or ""
        self.case("04 诊断生成 Trace", st == 200 and bool(self.trace_id),
                  "trace_id=%s" % self.trace_id[:24])
        st, order = self.http.call("POST", "/api/workorders", {
            "trace_id": self.trace_id, "fault_code": "SF/ERR",
            "confidence": self._data(diag, "confidence") or 0.9,
            "fault_type": "电机启动即跳闸", "device_id": "EQ-B4-VERIFY",
            "dedup_key": "B4-" + self.username}, token=token)
        wo = (order.get("data") or {}).get("workorder") or {}
        self.order_id = wo.get("workorder_id") or ""
        self.case("05 由诊断结果建单", st in (200, 201) and bool(self.order_id),
                  "HTTP %s order=%s" % (st, self.order_id))
        st, orders = self.http.call("GET", "/api/workorders", token=token)
        n_before = len(self._data(orders, "items") or
                       self._data(orders, "workorders") or [])
        self.case("06 工单列表可查", st == 200, "HTTP %s count=%s" % (st, n_before))

        # 2) 真实备份、幂等与校验
        snap = self._cli("backup", "--force")
        self.backup_path = snap.get("backup_dir", "")
        self.case("07 CLI 在线热备生成", bool(self.backup_path) and
                  Path(self.backup_path, "app.db").is_file(),
                  "dir=%s" % Path(self.backup_path).name)
        again = self._cli("backup")
        self.case("08 重复备份幂等跳过", again.get("skipped") is True,
                  "reason=%s" % again.get("reason"))
        verify = self._cli("verify", self.backup_path)
        self.case("09 备份 SHA256 + integrity_check", verify.get("ok") is True and
                  verify.get("integrity_check") == "ok",
                  "ok=%s integrity=%s" % (verify.get("ok"),
                                          verify.get("integrity_check")))
        exp = self._cli("export")
        self.export_path = exp.get("out", "")
        counts = exp.get("counts", {})
        self.case("10 业务数据导出", bool(self.export_path) and
                  counts.get("users", 0) >= 1 and counts.get("workorders", 0) >= 1,
                  "users=%s orders=%s traces=%s" %
                  (counts.get("users"), counts.get("workorders"),
                   counts.get("traces")))

        # 3) 模拟托管平台重新发布：销毁数据库并重启（seed 重建）
        self._stop()
        self.db.unlink(missing_ok=True)
        self.case("11 模拟沙箱重建：删除 app.db", not self.db.exists(),
                  "文件已移除")
        self.case("12 重建后服务可用", self._start(), "seed.json 重新初始化")
        st, old_login = self.http.call("POST", "/api/auth/login",
                                       {"username": self.username,
                                        "password": self.password})
        self.case("13 未迁移时旧账号确实丢失", st in (401, 403, 400),
                  "HTTP %s（证明数据确实被清空，非伪造）" % st)

        # 4) 导入业务数据迁移
        self._stop()
        imp = self._cli("import", self.export_path)
        self.case("14 业务导出导入成功", imp.get("ok") is True,
                  "inserted=%s" % imp.get("inserted"))
        self.case("15 导入前自动留可回滚备份",
                  bool(imp.get("pre_backup")) and
                  Path(imp["pre_backup"], "app.db").is_file(),
                  "dir=%s" % Path(imp.get("pre_backup", "")).name)
        self.case("16 迁移后服务重启", self._start(), "复用导入后的库")
        st, re_login = self.http.call("POST", "/api/auth/login",
                                      {"username": self.username,
                                       "password": self.password})
        token2 = self._data(re_login, "token") or ""
        self.case("17 旧账号迁移后可登录", st == 200 and bool(token2),
                  "HTTP %s" % st)
        st, orders2 = self.http.call("GET", "/api/workorders", token=token2)
        body = json.dumps(orders2, ensure_ascii=False)
        self.case("18 工单数据迁移后仍在",
                  st == 200 and bool(self.order_id) and self.order_id in body,
                  "order_id=%s 命中=%s" % (self.order_id,
                                          bool(self.order_id) and self.order_id in body))

        # 5) 整库恢复路径（真实校验 + 旧库另存）
        self._stop()
        restore = self._cli("restore", self.backup_path)
        self.case("19 整库恢复成功", restore.get("ok") is True and
                  restore.get("integrity_check") == "ok",
                  "old_db_saved=%s" % bool(restore.get("old_db_saved")))
        self.case("20 恢复后服务重启", self._start(), "整库恢复路径")
        st, final_login = self.http.call("POST", "/api/auth/login",
                                         {"username": self.username,
                                          "password": self.password})
        self.case("21 恢复后旧账号可登录", st == 200, "HTTP %s" % st)

        # 保留临时目录供复核；如需清理可手动删除，不自动删证据
        print("TMP_DIR", self.tmp)


if __name__ == "__main__":
    result = B4PersistenceVerifier().run()
    print("B4_VERIFY %d/%d -> %s" %
          (result["passed"], result["total"], result["conclusion"]))
    raise SystemExit(0 if result["conclusion"] == "PASS" else 1)

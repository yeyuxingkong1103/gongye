"""B1/B2 安全回归验证器（真实 HTTP 请求，不模拟响应、不伪造数字）。

两种模式：
  online —— 默认配置（线上/本地）验证两个风险确已消失：
    B1 旧公开演示口令 401、注册自选 admin 被降权、保留名不可抢注、
       登录页无明文口令；
    B2 /api/debug/session 匿名 401、已登录 404（默认下线）。
    并验证修复后正常路径仍可用：注册 → 登录 → me → 业务接口 → 登出。
  gate —— 显式开启 APP_DEBUG_ENDPOINT 且注入引导管理员的本地验证：
    管理员可访问诊断端点，普通账号 403、匿名 401，证明鉴权真实生效。

用法:
  python test/b1b2_verify.py online [base_url] [sharecode] [tag]
  python test/b1b2_verify.py gate <base_url> <admin_user> <admin_pass>
"""
import json
import secrets
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

DEFAULT_BASE = "http://127.0.0.1:8899"
DATA_DIR = Path(__file__).resolve().parent / "data"
LEGACY_ACCOUNTS = (("admin", "Admin@123"), ("engineer", "Engineer@123"),
                   ("inspector", "Inspector@123"))


class HttpClient:
    """极简真实 HTTP 客户端：自动附加 sharecode 与 X-Session-Token。"""

    def __init__(self, base, sharecode=""):
        """参数: base: 服务根地址；sharecode: 托管平台分享鉴权码。"""
        self.base = base.rstrip("/")
        self.sharecode = sharecode

    def url(self, path):
        """把 sharecode 合并进请求路径（本地无 sharecode 时原样返回）。"""
        if self.sharecode:
            sep = "&" if "?" in path else "?"
            path += sep + "sharecode=" + quote(self.sharecode)
        return self.base + path

    def call(self, method, path, body=None, token=None):
        """发起一次真实请求，返回 (status, payload)；payload 为 dict 或文本。"""
        headers = {"Content-Type": "application/json"}
        if token:
            headers["X-Session-Token"] = token
            headers["Authorization"] = "Bearer " + token
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") \
            if body is not None else None
        req = urllib.request.Request(self.url(path), data=data,
                                     headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                raw, status = resp.read().decode("utf-8", errors="replace"), resp.status
        except urllib.error.HTTPError as exc:
            raw, status = exc.read().decode("utf-8", errors="replace"), exc.code
        except urllib.error.URLError as exc:
            return 0, {"error": str(exc.reason)}
        try:
            payload = json.loads(raw)
        except ValueError:
            payload = raw[:2000]
        return status, payload


class CaseRunner:
    """用例记录与断言基类：统一 status/payload 检查与 JSON 证据落盘。"""

    def __init__(self, http, out_name):
        """参数: http: HttpClient；out_name: 证据文件名（写入 test/data）。"""
        self.http = http
        self.out = DATA_DIR / out_name
        self.results = []

    @staticmethod
    def data(payload, key):
        """安全取统一响应体的 data 字段。"""
        if isinstance(payload, dict) and isinstance(payload.get("data"), dict):
            return payload["data"].get(key)
        return None

    def case(self, name, method, path, body=None, token=None, check=None, expect=None):
        """执行一个用例；check 为 (status,payload)->(bool,detail)，或按 expect 判状态码。"""
        status, payload = self.http.call(method, path, body, token)
        if check:
            passed, detail = check(status, payload)
        else:
            target = expect if expect is not None else 200
            passed, detail = status == target, "HTTP %s / 期望 %s" % (status, target)
        self.results.append({"case": name, "method": method, "path": path,
                             "status": status, "passed": bool(passed),
                             "detail": str(detail)})
        return status, payload

    def save(self, extra=None):
        """写出真实结果 JSON，返回汇总 dict（口令不落盘）。"""
        passed = sum(1 for r in self.results if r["passed"])
        summary = {
            "base": self.http.base,
            "executed_at": datetime.utcnow().isoformat(timespec="seconds") + "Z",
            "total": len(self.results), "passed": passed,
            "failed": len(self.results) - passed,
            "all_passed": passed == len(self.results),
            "note": "真实 HTTP 请求结果，非模拟；默认配置为 B1/B2 修复后状态",
            "cases": self.results,
        }
        if extra:
            summary.update(extra)
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.out.write_text(json.dumps(summary, ensure_ascii=False, indent=2),
                            encoding="utf-8")
        return summary


class SecurityVerifier(CaseRunner):
    """默认配置下的 B1/B2 回归 + 正常业务路径验证。"""

    def __init__(self, base, sharecode="", tag="online"):
        """每次生成唯一测试账号，避免重复注册冲突；口令不写入证据。"""
        super().__init__(HttpClient(base, sharecode),
                         "b1b2_%s_verify.json" % tag)
        self.tag = tag
        self.user = "b1b2_" + secrets.token_hex(4)
        self.password = "B1b2@" + secrets.token_hex(4)
        self.token = ""

    def run(self):
        """顺序执行 15 个真实用例，返回汇总 dict。"""
        c = self.case
        c("01 健康检查", "GET", "/api/health",
          check=lambda s, p: (s == 200 and self.data(p, "status") == "ok",
                              "status=%s version=%s" %
                              (s, self.data(p, "version"))))
        c("02 登录页前端无明文演示口令", "GET", "/js/views-auth.js",
          check=lambda s, p: (s == 200 and isinstance(p, str)
                              and all(v not in p for v in
                                      ("Admin@123", "Engineer@123",
                                       "Inspector@123", "演示账号（点击")),
                              "views-auth.js 不含公开口令与一键填充"))
        for i, (user, pwd) in enumerate(LEGACY_ACCOUNTS, start=3):
            c("%02d 旧演示口令 %s 登录被拒" % (i, user), "POST",
              "/api/auth/login", body={"username": user, "password": pwd},
              expect=401)
        c("06 调试端点匿名访问被拦截", "GET", "/api/debug/session", expect=401)
        c("07 保留名 admin 注册被拒", "POST", "/api/auth/register",
          body={"username": "admin", "password": "Test@123456"}, expect=409)
        c("08 注册自选admin被强制降权", "POST", "/api/auth/register",
          body={"username": self.user, "password": self.password,
                "display_name": "B1B2回归", "role": "admin"},
          check=lambda s, p: (s == 201 and self.data(p, "role") == "inspector",
                              "role=%s" % self.data(p, "role")))
        st, payload = c("09 新账号登录成功", "POST", "/api/auth/login",
                        body={"username": self.user, "password": self.password},
                        check=lambda s, p: (s == 200 and bool(self.data(p, "token")),
                                            "签发 token"))
        self.token = self.data(payload, "token") or ""
        c("10 当前身份为 inspector", "GET", "/api/auth/me", token=self.token,
          check=lambda s, p: (s == 200 and
                              (self.data(p, "user") or {}).get("username") == self.user
                              and (self.data(p, "user") or {}).get("role") == "inspector",
                              "username=%s role=inspector" % self.user))
        c("11 调试端点默认下线（已登录也404）", "GET", "/api/debug/session",
          token=self.token, expect=404)
        c("12 业务接口未受影响", "GET", "/api/knowledge?q=%E8%B7%B3%E9%97%B8",
          token=self.token,
          check=lambda s, p: (s == 200 and len(self.data(p, "items") or []) > 0,
                              "知识检索命中 %s 条" %
                              len(self.data(p, "items") or [])))
        c("13 登出销毁会话", "POST", "/api/auth/logout", token=self.token,
          check=lambda s, p: (s == 200 and self.data(p, "logged_out") is True,
                              "logged_out"))
        c("14 登出后 token 失效", "GET", "/api/auth/me", token=self.token,
          expect=401)
        return self.save({"tag": self.tag, "account": self.user})


class DebugGateVerifier(CaseRunner):
    """显式开启诊断开关时的鉴权分支验证（本地第二实例）。"""

    def __init__(self, base, admin_user, admin_pass):
        """参数: admin_pass 仅用于本次请求，不写入任何证据文件。"""
        super().__init__(HttpClient(base), "b1b2_debug_gate.json")
        self.admin_user = admin_user
        self.admin_pass = admin_pass
        self.plain_user = "gate_" + secrets.token_hex(4)
        self.plain_pass = "Gate@" + secrets.token_hex(4)
        self.admin_token = ""
        self.plain_token = ""

    def run(self):
        """验证 admin 可达、普通账号 403、匿名 401，返回汇总 dict。"""
        c = self.case
        st, payload = c("01 引导管理员登录", "POST", "/api/auth/login",
                        body={"username": self.admin_user,
                              "password": self.admin_pass},
                        check=lambda s, p: (s == 200 and
                                            (self.data(p, "user") or {}).get("role")
                                            == "admin", "role=admin"))
        self.admin_token = self.data(payload, "token") or ""
        c("02 管理员可访问诊断端点", "GET", "/api/debug/session",
          token=self.admin_token,
          check=lambda s, p: (s == 200 and
                              isinstance(self.data(p, "sessions_count"), int),
                              "sessions_count=%s" %
                              self.data(p, "sessions_count")))
        c("03 注册普通账号", "POST", "/api/auth/register",
          body={"username": self.plain_user, "password": self.plain_pass},
          expect=201)
        st, payload = c("04 普通账号登录", "POST", "/api/auth/login",
                        body={"username": self.plain_user,
                              "password": self.plain_pass},
                        check=lambda s, p: (s == 200 and
                                            bool(self.data(p, "token")), "登录成功"))
        self.plain_token = self.data(payload, "token") or ""
        c("05 普通账号访问诊断端点被拒", "GET", "/api/debug/session",
          token=self.plain_token, expect=403)
        c("06 匿名访问诊断端点被拒", "GET", "/api/debug/session", expect=401)
        return self.save({"mode": "APP_DEBUG_ENDPOINT=1",
                          "admin_user": self.admin_user})


class Cli:
    """命令行分发：online 默认配置验证 / gate 开关鉴权验证。"""

    @staticmethod
    def main(argv):
        """参数: argv[1] 为模式，其余按模式解析；返回进程退出码。"""
        mode = argv[1] if len(argv) > 1 else "online"
        if mode == "gate":
            base = argv[2] if len(argv) > 2 else DEFAULT_BASE
            runner = DebugGateVerifier(base, argv[3], argv[4])
        else:
            base = argv[2] if len(argv) > 2 else DEFAULT_BASE
            code = argv[3] if len(argv) > 3 else ""
            tag = argv[4] if len(argv) > 4 else "online"
            runner = SecurityVerifier(base, code, tag)
        result = runner.run()
        for row in result["cases"]:
            print(("PASS " if row["passed"] else "FAIL ") + row["case"] +
                  " | " + row["detail"])
        print("SUMMARY %s/%s passed -> %s -> %s" %
              (result["passed"], result["total"],
               "ALL PASS" if result["all_passed"] else "HAS FAILURE",
               runner.out))
        return 0 if result["all_passed"] else 1


if __name__ == "__main__":
    sys.exit(Cli.main(sys.argv))

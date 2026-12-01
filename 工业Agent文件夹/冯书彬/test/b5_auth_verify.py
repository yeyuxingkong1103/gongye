"""E1 · B5 平台耦合改造真实集成验证。

三种 profile 各起一个独立服务，发真实 HTTP 请求，不模拟、不预写数字：
  A 默认零配置(platform) —— 复用历史 29+14 个用例证明与线上 v1.2.5 逐字等价；
  B standard(自有域名)   —— 标准 Authorization: Bearer，无分享参数；
  C custom(自定义平台)   —— 自定义会话头与分享参数名，禁用 Bearer 回退。
另验证：内联配置注入、CORS 允许头、token 提取优先级、静态托管回退。

用法: python test/b5_auth_verify.py
结果: test/data/b5_auth_verify.json
"""
import json
import re
import secrets
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from b5_profile_server import ProfileServer, Http  # noqa: E402
from wo6_api_selftest import ApiSelfTest  # noqa: E402
from b1b2_verify import SecurityVerifier  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "test" / "data"
PLATFORM_CORS = "Content-Type, Authorization, X-Session-Token"


class B5Verifier:
    """逐 profile 执行真实用例，收集断言并落盘 JSON 证据。"""

    def __init__(self):
        """初始化结果容器与临时目录列表。"""
        self.results = []
        self.servers = []
        self.details = {}

    def case(self, name, passed, detail=""):
        """记录一条断言。参数: name 名称; passed 布尔; detail 真实观测值。"""
        self.results.append({"name": name, "passed": bool(passed),
                             "detail": str(detail)[:200]})
        return passed

    def server(self, tag, env=None):
        """启动一个 profile 服务，失败时抛错并附真实日志。"""
        srv = ProfileServer(ROOT, tag, auth_env=env)
        self.servers.append(srv)
        if not srv.start():
            srv.stop()
            raise RuntimeError("%s 服务未就绪，日志: %s" %
                               (tag, srv.log_path.read_text(encoding="utf-8")[:1500]))
        return srv

    def profile(self, tag, env, expected, token_header, token_scheme,
                share_param, share_code):
        """通用 profile 验证：配置端点/内联注入/CORS/注册登录/令牌提取。

        参数:
            tag: 标签；env: 注入的 APP_AUTH_* dict；
            expected: 期望的 /api/auth/config dict 关键字段；
            token_header: 该 profile 应使用的会话头名；
            token_scheme: raw | Bearer；
            share_param: 期望的分享参数名（空串表示不附加）；
            share_code: 测试用分享码（仅本地验证参数透传，服务端不校验）。
        """
        srv = self.server(tag, env)
        http = Http(srv.base)
        p = tag + " · "
        # expected 中以下划线开头的键是「非 config 端点字段」的独立期望值，
        # 需从字段比对中剥离，否则会把测试期望误当成服务端返回值来断言。
        cfg_expected = {k: v for k, v in expected.items()
                        if not k.startswith("_")}
        cors_expected = expected["_cors"]
        st, cfg, _ = http.call("GET", "/api/auth/config")
        got = cfg.get("data", {}) if isinstance(cfg, dict) else {}
        for key, val in cfg_expected.items():
            self.case(p + "config.%s" % key, got.get(key) == val,
                      "实测=%s 期望=%s" % (got.get(key), val))
        self.case(p + "配置端点 200", st == 200, "HTTP %s" % st)

        # 内联注入：首页必须含 auth-config script，且不再含占位符。
        st, html, _ = http.call("GET", "/")
        text = html if isinstance(html, str) else ""
        m = re.search(r'<script id="auth-config"[^>]*>(.*?)</script>', text, re.S)
        injected = json.loads(m.group(1)) if m else {}
        self.case(p + "首页内联注入配置", bool(m) and
                  injected.get("profile") == expected["profile"],
                  "script=%s profile=%s" % (bool(m), injected.get("profile")))
        self.case(p + "占位符已被替换", "<!--__AUTH_CONFIG__-->" not in text,
                  "残留=%s" % ("<!--__AUTH_CONFIG__-->" in text))

        # CORS 允许头随 profile 变化。
        _, _, rh = http.call("GET", "/api/health")
        allow = rh.get("Access-Control-Allow-Headers", "")
        self.case(p + "CORS 允许头", allow == cors_expected,
                  "实测=%s" % allow)

        # 真实业务链路：注册 → 登录 → me → 业务接口。
        user = "b5_" + secrets.token_hex(4)
        password = "B5@" + secrets.token_hex(4)
        suffix = ("?" + share_param + "=" + share_code) if share_param else ""
        st, reg, _ = http.call("POST", "/api/auth/register" + suffix,
                               {"username": user, "password": password,
                                "display_name": "B5-" + tag})
        self.case(p + "注册成功", st == 201, "HTTP %s" % st)
        st, login, _ = http.call("POST", "/api/auth/login" + suffix,
                                 {"username": user, "password": password})
        token = Http.data(login, "token") or ""
        self.case(p + "登录签发 token", st == 200 and bool(token),
                  "HTTP %s token=%s" % (st, bool(token)))

        def hdr(tok):
            """按 profile 生成会话头 dict。"""
            val = ("Bearer " + tok) if token_scheme == "Bearer" else tok
            return {token_header: val}

        st, me, _ = http.call("GET", "/api/auth/me", headers=hdr(token))
        self.case(p + "正确会话头可鉴权", st == 200 and
                  (Http.data(me, "user") or {}).get("username") == user,
                  "HTTP %s" % st)
        st, know, _ = http.call("GET", "/api/knowledge?q=%E8%B7%B3%E9%97%B8",
                                headers=hdr(token))
        self.case(p + "业务接口可用", st == 200 and
                  len(Http.data(know, "items") or []) > 0, "HTTP %s" % st)
        return srv, http, token, hdr

    def verify_platform(self):
        """默认零配置：与线上 v1.2.5 逐字等价（含历史 43 个用例）。"""
        srv = self.server("platform", env=None)
        http = Http(srv.base)
        # 复用历史验证器，但输出重定向到 B5 专属证据文件，不覆盖历史。
        api = ApiSelfTest(base=srv.base, out=DATA / "b5_platform_api_selftest.json")
        r1 = api.run()
        self.case("platform · 历史 API 自测 29 例全通过",
                  r1["all_passed"] and r1["total"] == 29,
                  "%s/%s" % (r1["passed"], r1["total"]))
        sec = SecurityVerifier(base=srv.base, tag="b5platform")
        r2 = sec.run()
        self.case("platform · 历史 B1/B2 回归 14 例全通过",
                  r2["all_passed"] and r2["total"] == 14,
                  "%s/%s" % (r2["passed"], r2["total"]))
        self.details["platform_history"] = {
            "api_selftest": {"total": r1["total"], "passed": r1["passed"]},
            "security_regression": {"total": r2["total"], "passed": r2["passed"]}}

        st, cfg, _ = http.call("GET", "/api/auth/config")
        got = cfg.get("data", {})
        self.case("platform · config 预设逐字等价",
                  got == {"profile": "platform", "share_param": "sharecode",
                          "session_header": "X-Session-Token",
                          "token_scheme": "raw",
                          "auth_hint": "分享链接鉴权未通过（HTTP {status}），"
                                       "请用完整的分享链接重新打开页面"},
                  json.dumps(got, ensure_ascii=False)[:180])
        _, _, rh = http.call("GET", "/api/health")
        self.case("platform · CORS 逐字等价",
                  rh.get("Access-Control-Allow-Headers") == PLATFORM_CORS,
                  "实测=%s" % rh.get("Access-Control-Allow-Headers"))
        st, html, _ = http.call("GET", "/")
        self.case("platform · 首页已注入 platform 配置",
                  isinstance(html, str) and '"profile": "platform"' in html
                  and "<!--__AUTH_CONFIG__-->" not in html,
                  "HTTP %s" % st)

        # 令牌提取优先级：自定义头优先于 Bearer 回退。
        user = "b5_prio_" + secrets.token_hex(4)
        password = "B5@" + secrets.token_hex(4)
        http.call("POST", "/api/auth/register",
                  {"username": user, "password": password})
        _, login, _ = http.call("POST", "/api/auth/login",
                                {"username": user, "password": password})
        token = Http.data(login, "token") or ""
        st, _, _ = http.call("GET", "/api/auth/me",
                             headers={"X-Session-Token": token})
        self.case("platform · X-Session-Token 裸值可用", st == 200, "HTTP %s" % st)
        st, _, _ = http.call("GET", "/api/auth/me",
                             headers={"Authorization": "Bearer " + token})
        self.case("platform · Bearer 回退可用", st == 200, "HTTP %s" % st)
        st, _, _ = http.call("GET", "/api/auth/me",
                             headers={"X-Session-Token": token,
                                      "Authorization": "Bearer invalid"})
        self.case("platform · 自定义头优先", st == 200, "HTTP %s" % st)
        return srv

    def verify_standard(self):
        """standard：自有域名，标准 Bearer，无分享参数，不认自定义头。"""
        srv, http, token, hdr = self.profile(
            "standard", {"APP_AUTH_PROFILE": "standard"},
            {"profile": "standard", "share_param": "",
             "session_header": "Authorization", "token_scheme": "Bearer",
             "_cors": "Content-Type, Authorization"},
            "Authorization", "Bearer", "", "")
        p = "standard · "
        st, _, _ = http.call("GET", "/api/auth/me",
                             headers={"X-Session-Token": token})
        self.case(p + "旧自定义头不再被接受", st == 401, "HTTP %s" % st)
        st, _, _ = http.call("GET", "/api/auth/me",
                             headers={"Authorization": token})
        self.case(p + "裸值 Authorization 被拒", st == 401, "HTTP %s" % st)
        st, _, _ = http.call("GET", "/api/health?sharecode=whatever")
        self.case(p + "无分享参数亦正常", st == 200, "HTTP %s" % st)
        return srv

    def verify_custom(self):
        """custom：自定义头与分享参数名，禁用 Bearer 回退。"""
        env = {"APP_AUTH_PROFILE": "custom", "APP_SESSION_HEADER": "X-Api-Token",
               "APP_TOKEN_SCHEME": "raw", "APP_SHARE_PARAM": "ticket",
               "APP_SESSION_FALLBACK": "0"}
        srv, http, token, hdr = self.profile(
            "custom", env,
            {"profile": "custom", "share_param": "ticket",
             "session_header": "X-Api-Token", "token_scheme": "raw",
             "_cors": "Content-Type, X-Api-Token"},
            "X-Api-Token", "raw", "ticket", "TICKET-DEMO")
        p = "custom · "
        st, _, _ = http.call("GET", "/api/auth/me",
                             headers={"Authorization": "Bearer " + token})
        self.case(p + "标准 Bearer 被拒（回退已关闭）", st == 401, "HTTP %s" % st)
        st, _, _ = http.call("GET", "/api/auth/me",
                             headers={"X-Session-Token": token})
        self.case(p + "旧平台头被拒", st == 401, "HTTP %s" % st)
        return srv

    def run(self):
        """顺序执行三种 profile，清理所有子进程，落盘汇总 JSON。"""
        try:
            p = self.verify_platform()
            self.details["platform_port"] = p.port
            self.details["standard_port"] = self.verify_standard().port
            self.details["custom_port"] = self.verify_custom().port
        finally:
            for srv in self.servers:
                srv.stop()
        passed = sum(1 for r in self.results if r["passed"])
        out = {"schema": "b5.auth_verify/v1",
               "time": datetime.now().isoformat(timespec="seconds"),
               "total": len(self.results), "passed": passed,
               "failed": len(self.results) - passed,
               "all_passed": passed == len(self.results),
               "note": "三种 profile 各起独立服务，真实 HTTP 请求；未模拟响应",
               "details": self.details, "cases": self.results}
        DATA.mkdir(parents=True, exist_ok=True)
        (DATA / "b5_auth_verify.json").write_text(
            json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        return out


if __name__ == "__main__":
    result = B5Verifier().run()
    for row in result["cases"]:
        print(("PASS " if row["passed"] else "FAIL ") + row["name"] +
              " | " + row["detail"])
    print("SUMMARY %s/%s -> %s" %
          (result["passed"], result["total"],
           "ALL PASS" if result["all_passed"] else "HAS FAILURE"))
    sys.exit(0 if result["all_passed"] else 1)

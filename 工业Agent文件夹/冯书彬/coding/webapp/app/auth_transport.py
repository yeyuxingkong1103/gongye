"""B5 鉴权传输适配层：把托管平台相关的分享参数与会话头收敛为可配置 profile。

背景（工单06 / B5）：线上托管网关会改写 Authorization 头并强制要求
URL 携带 sharecode，因此历史代码把 'sharecode' 与 'X-Session-Token'
硬编码在前后端多处。迁移到自有域名或其他平台时必须逐处重写，属平台耦合。

本模块把这两个耦合点收敛为「预设 profile + 环境变量覆盖」：
  - profile=platform（默认，零配置）：与线上 v1.2.5 逐字等价；
  - profile=standard：自有域名，标准 Authorization: Bearer，无分享参数；
  - profile=custom：以 standard 为基底，全部由 APP_* 环境变量显式指定。

安全边界：client_config() 只输出公开参数名，绝不下发密钥、token 或内部路径。
"""
import json
import os


class AuthTransport:
    """会话令牌提取 / 分享参数 / CORS 允许头 / 前端提示的统一配置与实现。

    属性:
        profile: str，platform | standard | custom（实际生效标签）。
        share_param: str，URL 分享鉴权参数名；空串表示不附加。
        session_headers: tuple((header_name, scheme), ...)，按优先级尝试。
        cors_allow_headers: str，Access-Control-Allow-Headers 的值。
        auth_hint: str，前端鉴权失败提示模板，含 {status} 占位符。
    """

    # 两套预设：默认 platform 的取值必须与改动前的硬编码逐字一致。
    PRESETS = {
        "platform": {
            "share_param": "sharecode",
            "session_header": "X-Session-Token",
            "token_scheme": "raw",
            "fallback_bearer": True,
            "cors_allow_headers": "Content-Type, Authorization, X-Session-Token",
            "auth_hint": "分享链接鉴权未通过（HTTP {status}），"
                         "请用完整的分享链接重新打开页面",
        },
        "standard": {
            "share_param": "",
            "session_header": "Authorization",
            "token_scheme": "Bearer",
            "fallback_bearer": False,
            "cors_allow_headers": "Content-Type, Authorization",
            "auth_hint": "登录鉴权未通过（HTTP {status}），请重新登录",
        },
    }

    def __init__(self, env=None):
        """从环境映射构造配置。

        参数:
            env: 类 dict 的环境变量映射；缺省读 os.environ。
                 便于测试直接注入，不依赖进程全局状态。
        """
        src = env if env is not None else os.environ
        raw_profile = (src.get("APP_AUTH_PROFILE") or "platform").strip().lower()
        if raw_profile == "custom":
            base_name, self.profile = "standard", "custom"
        elif raw_profile in self.PRESETS:
            base_name, self.profile = raw_profile, raw_profile
        else:
            # 未知值安全回退，避免拼写错误导致线上行为意外改变。
            base_name, self.profile = "platform", "platform"
        preset = self.PRESETS[base_name]

        self.share_param = self._override(src, "APP_SHARE_PARAM",
                                          preset["share_param"])
        header = self._override(src, "APP_SESSION_HEADER",
                                preset["session_header"])
        scheme = self._norm_scheme(self._override(
            src, "APP_TOKEN_SCHEME", preset["token_scheme"]))
        fallback = self._bool(self._override(
            src, "APP_SESSION_FALLBACK", "1" if preset["fallback_bearer"] else "0"))
        self.session_headers = self._build_chain(header, scheme, fallback)
        self.cors_allow_headers = self._build_cors(
            src, preset, header, scheme, fallback)
        self.auth_hint = self._override(src, "APP_AUTH_HINT", preset["auth_hint"])

    @staticmethod
    def _override(src, key, default):
        """读取覆盖项；显式空串也算有效值（用于关闭分享参数）。"""
        return src[key] if key in src else default

    @staticmethod
    def _norm_scheme(value):
        """规范化令牌封装方式，仅允许 raw 与 Bearer 两种。"""
        return "Bearer" if str(value).strip().lower() in ("bearer", "1", "true") else "raw"

    @staticmethod
    def _bool(value):
        """把 1/true/yes/on 解析为 True，其余为 False。"""
        return str(value).strip().lower() in ("1", "true", "yes", "on")

    @staticmethod
    def _build_chain(header, scheme, fallback):
        """构造按优先级排列的 (请求头名, 封装方式) 候选链并去重。

        参数:
            header: 主会话头名。
            scheme: 主头封装方式 raw | Bearer。
            fallback: 是否追加标准 Authorization: Bearer 兜底。
        返回: tuple of (str, str)。
        """
        chain = [(header, scheme)]
        if fallback and header != "Authorization":
            chain.append(("Authorization", "Bearer"))
        seen, out = set(), []
        for name, sc in chain:
            if name not in seen:
                seen.add(name)
                out.append((name, sc))
        return tuple(out)

    def _build_cors(self, src, preset, header, scheme, fallback):
        """生成 CORS 允许头；默认未覆盖时返回预设常量以保证逐字等价。"""
        custom = src.get("APP_CORS_ALLOW_HEADERS")
        if custom is not None:
            return custom
        changed = (header != preset["session_header"] or
                   scheme != self._norm_scheme(preset["token_scheme"]) or
                   fallback != preset["fallback_bearer"])
        if not changed:
            return preset["cors_allow_headers"]
        names = ["Content-Type"]
        for name, _ in self.session_headers:
            if name not in names:
                names.append(name)
        return ", ".join(names)

    def extract_token(self, headers):
        """按候选链从请求头提取会话令牌，返回裸 token 或空串。

        参数:
            headers: 类 dict 的 HTTP 头集合（http.server 的 Message 亦可）。
        返回: str；Bearer 候选要求以 'Bearer ' 开头，raw 候选直接取值。
        """
        for name, scheme in self.session_headers:
            raw = (headers.get(name) or "").strip()
            if not raw:
                continue
            if scheme == "Bearer":
                if raw.startswith("Bearer "):
                    return raw[7:].strip()
                continue
            return raw
        return ""

    def client_config(self):
        """返回注入前端的公开配置 dict（不含任何密钥或 token）。"""
        head, scheme = self.session_headers[0]
        return {"profile": self.profile, "share_param": self.share_param,
                "session_header": head, "token_scheme": scheme,
                "auth_hint": self.auth_hint}

    def config_script(self):
        """渲染内联 JSON script 标签，供服务端替换 index.html 占位符。

        对 < > & 做 Unicode 转义，避免配置值中的 </script> 提前闭合标签。
        返回: str，完整 <script> 片段。
        """
        payload = json.dumps(self.client_config(), ensure_ascii=False)
        safe = (payload.replace("&", "\\u0026").replace("<", "\\u003c")
                       .replace(">", "\\u003e"))
        return ('<script id="auth-config" type="application/json">'
                + safe + '</script>')

    @classmethod
    def from_env(cls):
        """从进程环境变量构造实例（AppConfig 使用）。返回 AuthTransport。"""
        return cls(env=os.environ)

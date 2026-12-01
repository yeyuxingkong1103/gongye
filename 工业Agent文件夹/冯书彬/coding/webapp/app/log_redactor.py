"""B6 · 日志脱敏器（T06 / E2 的本地可闭环部分之一）。

背景（改造前真实缺陷）：server.RequestHandler.log_message() 把完整 HTTP
请求行写入 logs/webapp.log，本机实测该文件第 67/146 行已出现明文
`GET /api/health?sharecode=whatever`；ERROR 分支打印完整 traceback，
START 分支打印数据库绝对路径，均属敏感信息落盘面。

本模块提供统一脱敏入口：所有经 WebApplication.log() 输出（含 print 到
stdout）的文本，在写入前一律先过 LogRedactor.redact()。规则只替换「值」，
保留键名、路径标记、HTTP 状态码与错误码，保证脱敏后排障信息仍可用。

脱敏范围（纯本地规则，不依赖任何外部平台能力）：
  1. URL query 敏感参数值（含 B5 适配层动态 share_param，如 sharecode / ticket）；
  2. 会话与鉴权请求头值（Authorization / X-Session-Token / Cookie 等）；
  3. JSON 敏感键值（password / token / secret / private_key 等）；
  4. key=value / key: value 形式的敏感赋值；
  5. 应用根 / 数据目录 / 备份目录绝对路径 → 相对标记 {LABEL}。

诚实边界：正则脱敏无法保证覆盖未知形态的密钥，因此另配
secret_guard.SecretLeakScanner 用「已知明文集合 + 泄漏模式」做落盘后复核，
两层结果都写入 B6 证据，不宣称 100% 覆盖。
"""
import re

# 统一替换标记：保留键名 + 固定标记，便于人工识别「此处已脱敏」。
REDACTED = "***REDACTED***"


class LogRedactor:
    """把日志文本中的敏感值替换为固定标记，并按规则累计命中次数。

    属性:
        enabled: bool，False 时 redact() 原样返回（用于对照测试，非生产默认值）。
        counters: dict，累计 query/header/json/kv/path 五类规则命中次数。
        path_roots: list[(label, path)]，绝对路径 → {label} 的映射表。
    """

    # URL query 中视为敏感的参数名；B5 动态分享参数会在 __init__ 追加。
    BASE_QUERY_KEYS = (
        "token", "access_token", "refresh_token", "password", "pwd", "passwd",
        "secret", "api_key", "apikey", "key", "session", "session_token",
        "sharecode", "ticket", "code", "auth", "signature", "sign",
    )
    # JSON 对象中的敏感键（双引号形式）。
    JSON_KEYS = (
        "password", "password_hash", "salt", "token", "access_token",
        "session_token", "secret", "api_key", "private_key", "sharecode",
        "client_secret", "authorization",
    )
    # 请求头 / 头赋值中的敏感头名。
    HEADERS = (
        "Authorization", "X-Session-Token", "X-Api-Token", "Cookie",
        "Set-Cookie", "Proxy-Authorization",
    )
    # 通用 key=value / key: value 赋值中的敏感键。
    KV_KEYS = (
        "password", "passwd", "pwd", "token", "secret", "api_key",
        "sharecode", "ticket", "private_key",
    )

    def __init__(self, share_params=None, path_roots=None, enabled=True):
        """构造脱敏器。

        参数:
            share_params: 额外敏感 query 参数名序列（通常传 AuthTransport.share_param）。
            path_roots: {label: 绝对路径} 映射，用于把绝对路径替换为 {label}。
            enabled: 是否启用脱敏，默认 True。
        """
        self.enabled = bool(enabled)
        self.counters = {"query": 0, "header": 0, "json": 0, "kv": 0, "path": 0}
        shares = [str(s) for s in (share_params or ()) if s]
        self.query_keys = tuple(dict.fromkeys(
            list(self.BASE_QUERY_KEYS) + shares))
        # 四类正则：(?i) 必须置于模式串首位，符合 Python 3.11+ 语法要求。
        self._query_re = re.compile(
            r"(?i)([?&]\s*(?:%s)\s*=\s*)([^&\s\"'<>]+)" %
            "|".join(re.escape(k) for k in self.query_keys))
        self._header_re = re.compile(
            r"(?i)(\b(?:%s)\s*[:=]\s*)([^\r\n,;\"']+)" %
            "|".join(re.escape(h) for h in self.HEADERS))
        self._json_re = re.compile(
            r"(?i)(\"(?:%s)\"\s*:\s*\")((?:\\.|[^\"\\])*)(\")" %
            "|".join(re.escape(k) for k in self.JSON_KEYS))
        self._kv_re = re.compile(
            r"(?i)(\b(?:%s)\s*(?:=|:)\s*)([A-Za-z0-9_\-\.@!#$\/+=]{4,})" %
            "|".join(re.escape(k) for k in self.KV_KEYS))
        # 路径按长度降序替换，避免父目录先替换导致子目录标记错乱。
        self.path_roots = sorted(
            ((str(label), str(path)) for label, path in (path_roots or {}).items()
             if path),
            key=lambda item: len(item[1]), reverse=True)

    def redact(self, text):
        """对任意日志文本执行全部脱敏规则。

        参数:
            text: 待脱敏内容（任意对象，内部统一转 str）。
        返回: str，脱敏后的文本；同时累计 self.counters。
        """
        out = str(text)
        if not self.enabled:
            return out
        out = self._sub(self._query_re, out, "query")
        out = self._sub(self._header_re, out, "header")
        out = self._sub(self._json_re, out, "json", group3=True)
        out = self._sub(self._kv_re, out, "kv")
        out = self._redact_paths(out)
        return out

    def _sub(self, pattern, text, kind, group3=False):
        """执行单条正则替换并累计命中数；保留匹配中的前缀分组。

        参数:
            pattern: 已编译正则。
            text: 当前文本。
            kind: 规则类别键（query/header/json/kv）。
            group3: True 时保留第 3 分组（JSON 规则的收尾引号）。
        返回: str，替换后的文本。
        """
        def repl(match):
            """闭包：把敏感值分组替换为统一标记。"""
            tail = match.group(3) if group3 else ""
            return match.group(1) + REDACTED + tail

        replaced, count = pattern.subn(repl, text)
        self.counters[kind] += count
        return replaced

    def _redact_paths(self, text):
        """把已登记的绝对路径替换为 {LABEL} 标记（同时兼容 / 与 \\ 两种写法）。

        参数:
            text: 当前文本。
        返回: str，路径脱敏后的文本。
        """
        out = text
        for label, path in self.path_roots:
            variants = {path, path.replace("\\", "/")}
            for variant in variants:
                if variant and variant in out:
                    out = out.replace(variant, "{%s}" % label)
                    self.counters["path"] += 1
        return out

    def redact_path(self, path):
        """仅执行路径脱敏，供 API 响应中的路径字段单独调用。

        参数:
            path: 绝对路径字符串或 Path。
        返回: str，替换为 {LABEL} 后的相对标记（未登记则原样返回）。
        """
        return self._redact_paths(str(path))

    def snapshot(self):
        """返回当前累计命中数副本，供证据落盘；不重置计数器。"""
        return dict(self.counters)

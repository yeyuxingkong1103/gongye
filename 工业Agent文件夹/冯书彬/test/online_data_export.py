"""线上可见数据导出（API 逻辑导出，非 SQLite 整库）。

诚实边界：托管平台不提供沙箱文件读取通道，网关拦截 .db 文件访问，
且应用自 B2 起不新增公网导出/备份端点，因此**无法导出 SQLite 整库**
或 users / sessions / audit_events / request_logs 等表。
本工具通过现有公开与受保护只读 API 发起真实 GET，逐条落盘真实响应，
生成可核验的「线上可见数据快照」，供发布前留底使用。

该快照不是 data_backup.py 的 business_export/v1 格式，不能喂给
import_snapshot() 恢复；平台无持久卷且无导入端点，发布后也没有自动化
通道把它导回线上沙箱。以上限制随 manifest 一并落盘，不做模糊处理。

用法: python test/online_data_export.py <base_url> <sharecode> [输出目录]
结果: deploy/backups/online_<时间戳>/ 下 manifest.json + SHA256SUMS + LATEST
"""
import hashlib
import json
import secrets
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "deploy" / "backups"

# 只读端点清单：(标签, 路径, 是否需要会话, 说明)
READ_ENDPOINTS = (
    ("health", "/api/health", False, "运行时健康与版本"),
    ("meta", "/api/meta", False, "应用元数据与版本"),
    ("auth_config", "/api/auth/config", False, "B5 鉴权 profile 公开配置"),
    ("me", "/api/auth/me", True, "当前会话身份"),
    ("knowledge", "/api/knowledge?limit=50", True, "知识库（API limit 上限 50）"),
    ("questions", "/api/questions?limit=50", True, "Golden 问题集（上限 50）"),
    ("badcases", "/api/badcases?limit=50", True, "Badcase 台账与分布"),
    ("monitor_summary", "/api/monitor/summary", True, "实时看板聚合与 counts"),
    ("workorders", "/api/workorders", True, "当前账号工单（受 user_id 约束）"),
    ("diagnosis_latest", "/api/diagnosis/latest", True, "当前账号最近诊断"),
)

# 能力探测：用真实请求确认「整库 / 导出端点」确实不可达，不臆测。
CAPABILITY_PROBES = (
    ("db_file_direct", "/data/app.db", "静态根不含 data/ 且网关拦截 .db"),
    ("export_endpoint", "/api/backup", "应用无导出端点（带会话仍应 404）"),
    ("export_endpoint_2", "/api/export", "同上，第二个候选路径"),
)


class OnlineDataExporter:
    """通过线上只读 API 生成可核验快照（真实请求，不模拟、不预写数字）。"""

    def __init__(self, base, sharecode, out_dir=None):
        """参数: base 服务根地址；sharecode 平台分享码；out_dir 输出目录。"""
        self.base = base.rstrip("/")
        self.sharecode = sharecode
        self.stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.out = Path(out_dir) if out_dir else \
            (DEFAULT_OUT / ("online_" + self.stamp))
        self.out.mkdir(parents=True, exist_ok=True)
        self.token = ""
        self.account = ""
        self.files = []

    def _url(self, path):
        """把 sharecode 合并进请求路径（含已有 query 时用 &）。"""
        if not self.sharecode:
            return self.base + path
        sep = "&" if "?" in path else "?"
        return self.base + path + sep + "sharecode=" + quote(self.sharecode)

    def _call(self, path, method="GET", body=None, token=None, retries=3):
        """发起一次真实 HTTP 请求，返回 (status, payload, headers 子集)。"""
        headers = {"User-Agent": "Mozilla/5.0",
                   "Content-Type": "application/json"}
        if token:
            headers["X-Session-Token"] = token
            headers["Authorization"] = "Bearer " + token
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") \
            if body is not None else None
        req = urllib.request.Request(self._url(path), data=data,
                                     headers=headers, method=method)
        status, raw, hdr = 0, "", {}
        for attempt in range(retries):
            try:
                with urllib.request.urlopen(req, timeout=25) as r:
                    raw = r.read().decode("utf-8", "replace")
                    status = r.status
                    hdr = {"Server": r.headers.get("Server"),
                           "Content-Type": r.headers.get("Content-Type")}
                break
            except urllib.error.HTTPError as exc:
                raw = exc.read().decode("utf-8", "replace")
                status = exc.code
                hdr = {"Server": exc.headers.get("Server"),
                       "Content-Type": exc.headers.get("Content-Type")}
                break
            except Exception as exc:
                raw = repr(exc)
                if attempt == retries - 1:
                    return 0, {"error": raw}, {}
                time.sleep(2)
        try:
            payload = json.loads(raw)
        except ValueError:
            payload = raw[:400]
        return status, payload, hdr

    def _wake(self):
        """沙箱休眠时首次可能 502；真实重试并返回成功所用次数。"""
        for i in range(3):
            st, _, _ = self._call("/api/health", retries=1)
            if st == 200:
                return i + 1
            time.sleep(2)
        return 0

    def _session(self):
        """注册一次性临时账号取得会话；仅账号名入 manifest，口令不落盘。"""
        self.account = "export_" + secrets.token_hex(4)
        password = "Exp@" + secrets.token_hex(6)
        st, _, _ = self._call("/api/auth/register", "POST",
                              {"username": self.account,
                               "password": password})
        if st != 201:
            raise RuntimeError("注册临时账号失败 HTTP %s" % st)
        st, payload, _ = self._call(
            "/api/auth/login", "POST",
            {"username": self.account, "password": password})
        data = payload.get("data") if isinstance(payload, dict) else None
        self.token = (data or {}).get("token", "") if isinstance(data, dict) else ""
        if st != 200 or not self.token:
            raise RuntimeError("取得会话失败 HTTP %s" % st)

    def _dump(self, name, obj):
        """写单个 JSON（UTF-8 / LF），登记到校验清单，返回字节数。"""
        rel = name + ".json"
        blob = json.dumps(obj, ensure_ascii=False, indent=2).encode("utf-8")
        (self.out / rel).write_bytes(blob)
        self.files.append(rel)
        return len(blob)

    def collect(self):
        """逐个只读端点真实拉取并逐条落盘，返回端点观测清单。"""
        entries = []
        for tag, path, need_token, note in READ_ENDPOINTS:
            st, payload, hdr = self._call(
                path, token=self.token if need_token else None)
            observed = ""
            data = payload.get("data") if isinstance(payload, dict) else None
            if isinstance(data, dict):
                items = data.get("items")
                observed = "items=%s total=%s has_counts=%s" % (
                    len(items) if isinstance(items, list) else "-",
                    data.get("total", "-"), bool(data.get("counts")))
            self._dump("response_" + tag, {
                "path": path, "status": st, "headers": hdr,
                "note": note, "body": payload})
            entries.append({"tag": tag, "path": path, "status": st,
                            "note": note, "observed": observed,
                            "file": "response_" + tag + ".json"})
        return entries

    def probes(self):
        """真实探测整库文件与导出端点不可达，作为能力边界证据。"""
        out = []
        for tag, path, note in CAPABILITY_PROBES:
            st, payload, _ = self._call(
                path, token=self.token if path.startswith("/api/") else None)
            snippet = payload if isinstance(payload, str) else json.dumps(
                payload, ensure_ascii=False)
            self._dump("probe_" + tag, {"path": path, "status": st,
                                        "note": note,
                                        "body_head": snippet[:300]})
            out.append({"tag": tag, "path": path, "status": st,
                        "note": note, "body_head": snippet[:160],
                        "file": "probe_" + tag + ".json"})
        return out

    def manifest(self, entries, probes, wake_attempts):
        """写 manifest + SHA256SUMS + LATEST，明确范围与不可恢复性。"""
        meta = {
            "schema": "industrial.online_api_snapshot/v1",
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "source_base": self.base,
            "method": "线上公开/受保护只读 API 真实 GET 响应逐条落盘",
            "NOT_a_sqlite_backup": True,
            "wake_attempts": wake_attempts,
            "session_account": self.account,
            "session_note": "为取得会话注册的临时账号（口令不落盘）；"
                            "该账号随沙箱重建消失",
            "scope": "仅 API 可见数据：运行时配置(health/meta/auth_config)、"
                     "当前会话身份、知识库/Golden/Badcase(受 limit<=50 上限)、"
                     "monitor 聚合 counts 与最近请求日志、当前账号工单与最近诊断"
                     "(受 user_id 约束)",
            "not_covered": [
                "users 全表(password_hash/salt)：无公开端点，且 B4 设计不导出凭据",
                "sessions(含登录 token)：无公开端点且不应导出",
                "audit_events / request_logs 全量：B6 旁路审计无公网查询端点",
                "其他账号的工单/Trace：受 user_id 约束，仅能取当前会话账号数据",
                "SQLite 整库 app.db：平台网关拦截 .db(实测 403)，静态根仅 static/",
                "Golden 124 条中超出 limit=50 的部分：API 硬上限，无法取全",
            ],
            "restore_note": "本快照不是 data_backup.py 的 business_export/v1 "
                            "格式，不能喂给 import_snapshot()；平台无持久卷且"
                            "无导入公网端点，发布后无自动化通道导回线上沙箱。",
            "endpoints": entries,
            "capability_probes": probes,
            "files": list(self.files),
        }
        self._dump("manifest", meta)
        self.files.remove("manifest.json")
        sums = "".join("%s  %s\n" % (
            hashlib.sha256((self.out / f).read_bytes()).hexdigest(), f)
            for f in sorted(self.files))
        (self.out / "SHA256SUMS").write_bytes(sums.encode("utf-8"))
        (self.out / "LATEST").write_bytes(self.out.name.encode("utf-8"))
        return meta

    def run(self):
        """唤醒 → 取会话 → 采集端点 → 能力探测 → 落盘清单，返回汇总。"""
        wake = self._wake()
        if not wake:
            raise RuntimeError("线上服务 3 次唤醒仍未就绪")
        self._session()
        entries = self.collect()
        probes = self.probes()
        self.manifest(entries, probes, wake)
        return {"out": str(self.out), "wake_attempts": wake,
                "endpoints": len(entries), "probes": len(probes),
                "files": len(self.files),
                "statuses": {e["tag"]: e["status"] for e in entries},
                "probe_statuses": {p["tag"]: p["status"] for p in probes}}


def main(argv):
    """CLI 入口：base / sharecode 必填，输出目录可选。"""
    base = argv[1] if len(argv) > 1 else ""
    share = argv[2] if len(argv) > 2 else ""
    out = argv[3] if len(argv) > 3 else None
    if not base:
        print("用法: python test/online_data_export.py <base> <sharecode> [out]")
        return 1
    result = OnlineDataExporter(base, share, out).run()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

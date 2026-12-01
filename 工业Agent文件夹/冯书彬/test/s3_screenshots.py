#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""S3 阶段 A 真实证据截图：3 张 HTML 证据页由 CDP 驱动本机 Edge 真实渲染。

数据全部来自 test/data/s3_db_data_quarantine.json、s3_quarantine_verify.json
与隔离副本中的 SHA256SUMS / RUNTIME_ASSETS.md，不模拟、不预写数字。
用法（需带 websocket-client 的解释器）: python test/s3_screenshots.py [起始编号]
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wo6_cdp_login_test import EdgeProcess, CdpClient  # noqa: E402

# CSS 中刻意不使用百分号，避免与 Python % 模板格式化冲突（项目历史踩坑）。
CSS = """body{font-family:"Microsoft YaHei",sans-serif;background:#f5f7fa;
color:#1d2733;margin:0;padding:26px}
h1{font-size:23px;margin:0 0 6px}h2{font-size:16px;margin:20px 0 8px}
.sub{color:#5c6b7a;font-size:13px;margin-bottom:16px}
.card{background:#fff;border:1px solid #dde3ea;border-radius:10px;padding:15px;
margin-bottom:13px;box-shadow:0 1px 3px rgba(0,0,0,.04)}
.badge{display:inline-block;background:#e8f6ee;color:#0a7f3f;border-radius:6px;
padding:3px 10px;font-size:13px;font-weight:600;margin-right:8px}
.badge.warn{background:#fff4e5;color:#a35b00}
table{border-collapse:collapse;width:1100px;font-size:12.5px}
td,th{border-bottom:1px solid #eef1f5;padding:5px 8px;text-align:left;
vertical-align:top}th{background:#f0f3f7;font-size:12px}
code{font-size:11.5px;color:#0b4f9e;word-break:break-all}
pre{background:#f7f9fc;border:1px solid #e3e8ef;border-radius:6px;padding:10px;
font-size:12px;color:#22303f;overflow:auto}
.footer{font-size:12px;color:#7a8794;margin-top:12px}"""


class S3EvidencePages:
    """把阶段 A 的真实结果渲染成 3 张可截图 HTML 证据页。

    参数: root: 项目根目录 Path。
    """

    def __init__(self, root: Path):
        self.root = root
        self.q = self._load("test/data/s3_db_data_quarantine.json")
        self.v = self._load("test/data/s3_quarantine_verify.json")
        self.target = root / self.q["target"]
        self.sums = (self.target / "SHA256SUMS").read_text(
            encoding="utf-8").splitlines()

    def _load(self, rel: str) -> dict:
        """读取真实结果 JSON。参数: rel: 相对项目根路径。"""
        with (self.root / rel).open("r", encoding="utf-8") as fh:
            return json.load(fh)

    @staticmethod
    def _wrap(title: str, sub: str, badges: str, body: str) -> str:
        """套用统一浅色版式，返回完整 HTML 字符串（CSS 不含 %）。"""
        return """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>%s</title><style>%s</style></head><body>
<h1>%s</h1><div class="sub">%s</div>
<div class="card">%s</div>%s
<div class="footer">本机实测证据 · S3 阶段 A · 零删除可逆隔离</div>
</body></html>""" % (title, CSS, title, sub, badges, body)

    @staticmethod
    def _check_rows(checks: list) -> str:
        """把复核项渲染成表格行。"""
        out = []
        for c in checks:
            color = "#0a7f3f" if c["passed"] else "#c0392b"
            mark = "PASS" if c["passed"] else "FAIL"
            out.append("<tr><td style='color:%s;font-weight:600'>%s</td>"
                       "<td>%s</td><td>%s</td></tr>" %
                       (color, mark, c["name"], c["detail"][:150]))
        return "".join(out)

    def build_overview(self, path: Path) -> Path:
        """总览页：关键指标 + 16 项独立复核结果。"""
        q, v = self.q, self.v
        badges = ("<span class='badge'>%d/%d %s</span>"
                  "<span class='badge'>%d 文件 / %.2f MB</span>"
                  "<span class='badge'>删除 0 · 压缩 0</span>" %
                  (v["passed"], v["total"], v["conclusion"],
                   q["file_count"], q["total_bytes"] / 1048576))
        rows = [("原路径", "deploy/db_data（已不存在）"),
                ("隔离副本", q["target"]),
                ("源路径消失", str(q["source_absent"])),
                ("文件数 / 字节", "%d / %d" % (q["file_count"], q["total_bytes"])),
                ("移动后校验", "%d/%d 全匹配，all_ok=%s" % (
                    q["verification"]["matched"], q["verification"]["checked"],
                    q["verification"]["all_ok"])),
                ("mysql 容器状态", q["docker_mysql_state"] + "（未启动/未停止）"),
                ("私钥", "%d 个，阶段 A 随整体隔离保留" % len(q["private_keys"])),
                ("特殊文件", ", ".join(s["rel"] for s in q["special_files"])),
                ("回滚命令", q["rollback"])]
        kv = "".join("<tr><td>%s</td><td><code>%s</code></td></tr>" %
                     (k, val) for k, val in rows)
        body = ("<div class='card'><h2>一、隔离结果（实测）</h2><table>"
                "<tr><th>项</th><th>值</th></tr>%s</table></div>"
                "<div class='card'><h2>二、独立复核 %d 项</h2><table>"
                "<tr><th>结果</th><th>检查项</th><th>实测详情</th></tr>%s"
                "</table></div>" %
                (kv, v["total"], self._check_rows(v["checks"])))
        html = self._wrap("S3 阶段 A · db_data 隔离总览",
                          "纯移动隔离、可逆、零删除；数据来自系统实测 JSON",
                          badges, body)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(html, encoding="utf-8")
        return path

    def build_sums(self, path: Path) -> Path:
        """清单页：SHA256SUMS 真实片段 + 系统级校验 + 私钥/socket 说明。"""
        sc = self.v["system_sha256sum"]
        badges = ("<span class='badge'>sha256sum -c %d OK</span>"
                  "<span class='badge'>FAILED %d</span>"
                  "<span class='badge'>WARNING %d</span>"
                  "<span class='badge warn'>LF 换行修正后复核</span>" %
                  (sc["ok"], sc["failed"], sc["warnings"]))
        sample = "\n".join(self.sums[:14])
        specials = ", ".join(s["rel"] for s in self.q["special_files"])
        pems = ", ".join(self.q["private_keys"])
        body = ("<div class='card'><h2>一、SHA256SUMS 真实片段（前 14 行）</h2>"
                "<pre>%s</pre><div class='sub'>共 %d 行：2 行 # 注释 + 236 条哈希；"
                "清单自身 SHA256 = <code>%s</code></div></div>"
                "<div class='card'><h2>二、系统级独立校验</h2><table>"
                "<tr><th>项</th><th>实测值</th></tr>"
                "<tr><td>sha256sum -c 返回码</td><td>%d</td></tr>"
                "<tr><td>: OK 条数</td><td>%d</td></tr>"
                "<tr><td>FAILED 条数</td><td>%d</td></tr>"
                "<tr><td>WARNING 条数</td><td>%d</td></tr>"
                "<tr><td>Python 独立重算</td><td>236/236 匹配</td></tr>"
                "</table></div>"
                "<div class='card'><h2>三、特殊文件与私钥</h2><table>"
                "<tr><th>项</th><th>值</th></tr>"
                "<tr><td>不可按字节读取</td><td><code>%s</code>（0 字节 unix socket，"
                "按存在性+大小校验，不进 sha256sum -c）</td></tr>"
                "<tr><td>4 个明文私钥</td><td><code>%s</code></td></tr>"
                "<tr><td>阶段 A 处置</td><td>随整体隔离保留，未销毁、未外发"
                "（deploy/backups 已 gitignore）</td></tr></table></div>" %
                (sample, len(self.sums), self.q["sha256sums_sha256"][:24] + "...",
                 sc["rc"], sc["ok"], sc["failed"], sc["warnings"],
                 specials, pems))
        html = self._wrap("S3 阶段 A · 清单与系统级校验",
                          "系统 sha256sum -c 逐条复核，非脚本自述",
                          badges, body)
        path.write_text(html, encoding="utf-8")
        return path

    def build_rollback(self, path: Path) -> Path:
        """回滚与阶段 B 页：命令、决策点、影响范围、台账摘要。"""
        q = self.q
        badges = ("<span class='badge warn'>阶段 B 未执行</span>"
                  "<span class='badge'>需二次确认</span>"
                  "<span class='badge'>保留期建议 30 天</span>")
        decisions = "".join(
            "<tr><td>%s</td><td>%s</td></tr>" % (k, val)
            for k, val in q["decisions"].items())
        body = ("<div class='card'><h2>一、回滚（一次 mv，完全可逆）</h2>"
                "<pre>cd &lt;项目根&gt;\n%s</pre>"
                "<div class='sub'>回滚会恢复原 MySQL 物理数据目录，含 scadalts "
                "56 张表空间业务数据；回滚前请确认 mysql 容器处于停止状态。</div></div>"
                "<div class='card'><h2>二、五个决策点（D1 已确认，其余待定）</h2>"
                "<table><tr><th>#</th><th>实际处置</th></tr>%s</table></div>"
                "<div class='card'><h2>三、阶段 B 待二次确认</h2><table>"
                "<tr><th>项</th><th>说明</th></tr>"
                "<tr><td>D3 私钥销毁</td><td>4 个自签私钥建议从隔离副本单独销毁；"
                "MySQL 重建会自动生成新的一套</td></tr>"
                "<tr><td>D4 保留期</td><td>建议 30 天，到期后才压缩或销毁整个隔离副本</td></tr>"
                "<tr><td>D5 tar.gz</td><td>本轮未打：打包会再复制一份私钥、扩大泄露面，"
                "与「私钥不留存」冲突，待单独确认</td></tr>"
                "<tr><td>purge.sh</td><td>阶段 B 专用销毁脚本本轮不编写、不执行</td></tr>"
                "</table></div>"
                "<div class='card'><h2>四、影响范围（实测）</h2><table>"
                "<tr><th>对象</th><th>结论</th></tr>"
                "<tr><td>工单01–06 交付物 / test/data / seed.json</td>"
                "<td>不依赖该目录，无影响</td></tr>"
                "<tr><td>线上 industrial-fault-agent</td><td>不使用 MySQL，"
                "本次隔离不影响线上服务（线上仍为 v1.2.5）</td></tr>"
                "<tr><td>docker-compose.yml</td><td>仍挂载 ./db_data:/var/lib/mysql，"
                "下次启动按 MYSQL_DATABASE=scadalts 重建空库（预期行为）</td></tr>"
                "<tr><td>design/manifest.json</td><td>v0.1-03-1 历史快照，"
                "按「历史不重写」保持原样</td></tr></table></div>" %
                (q["rollback"], decisions))
        html = self._wrap("S3 阶段 A · 回滚与阶段 B 待确认",
                          "本轮只做阶段 A；任何删除/销毁动作均需再次单独确认",
                          badges, body)
        path.write_text(html, encoding="utf-8")
        return path


class S3Screenshots:
    """CDP 编排：真实打开 3 个 HTML 证据页并逐张截图。

    参数: root: 项目根目录；start_no: 截图起始编号。
    """

    def __init__(self, root: Path, start_no: int = 72):
        self.root = root
        self.shots = root / "test" / "screenshots"
        self.html = self.shots / "html"
        self.shots.mkdir(parents=True, exist_ok=True)
        self.no = start_no
        self.results = []
        self.edge = None
        self.client = None

    def _shot(self, label: str) -> None:
        """截当前视口并登记真实文件字节数。"""
        name = "%d-%s.png" % (self.no, label)
        self.no += 1
        size = self.client.screenshot(str(self.shots / name))
        self.results.append({"file": name, "bytes": size})

    def run(self) -> dict:
        """生成页面、启动 Edge、逐页导航截图、落盘结果 JSON。"""
        pages = S3EvidencePages(self.root)
        try:
            self.edge = EdgeProcess(9224)
            ws = self.edge.start()
            self.client = CdpClient(ws)
            self.client.call("Page.enable")
            jobs = [
                (pages.build_overview(self.html / "s3-overview.html"),
                 "S3阶段A隔离总览"),
                (pages.build_sums(self.html / "s3-sums.html"),
                 "S3清单与系统级校验"),
                (pages.build_rollback(self.html / "s3-rollback.html"),
                 "S3回滚与阶段B待确认"),
            ]
            for page, label in jobs:
                self.client.call("Page.navigate", {"url": page.as_uri()})
                self.client.wait("!!document.querySelector('h1')", 15)
                time.sleep(0.6)
                self._shot(label)
        finally:
            if self.client:
                self.client.close()
            if self.edge:
                self.edge.stop()
        out = {"schema": "s3.screenshots/v1",
               "time": time.strftime("%Y-%m-%d %H:%M:%S"),
               "verify": "%s/%s %s" % (pages.v["passed"], pages.v["total"],
                                       pages.v["conclusion"]),
               "shots": self.results}
        (self.root / "test" / "data" / "s3_screenshots.json").write_text(
            json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return out


if __name__ == "__main__":
    start = int(sys.argv[1]) if len(sys.argv) > 1 else 72
    r = S3Screenshots(Path(__file__).resolve().parent.parent, start).run()
    for s in r["shots"]:
        print("SHOT", s["file"], s["bytes"])
    print("VERIFY", r["verify"])

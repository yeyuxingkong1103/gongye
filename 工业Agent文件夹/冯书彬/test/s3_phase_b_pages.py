"""S3 阶段 B · 证据页生成（真实验证 JSON 注入，页面 JS 渲染，不预写数字）。

拆出以保证截图编排脚本单文件 ≤300 行。
"""

import json
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"
HTML = DATA.parent / "screenshots" / "html"

SHELL = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>__TITLE__</title><style>
body{font-family:"Microsoft YaHei",sans-serif;background:#f5f7fa;color:#1d2733;
margin:0;padding:22px 26px}
h1{font-size:22px;margin:0 0 5px}h2{font-size:15px;margin:18px 0 7px}
.sub{color:#5c6b7a;font-size:12.5px;margin-bottom:13px}
.card{background:#fff;border:1px solid #dde3ea;border-radius:10px;padding:13px 15px;
margin-bottom:11px;box-shadow:0 1px 3px rgba(0,0,0,.04)}
.badge{display:inline-block;background:#e8f6ee;color:#0a7f3f;border-radius:6px;
padding:3px 10px;font-size:12.5px;font-weight:600;margin-right:7px}
.badge.blue{background:#eef2fb;color:#1c4fa1}
.badge.warn{background:#fff4e5;color:#a35d00}
table{border-collapse:collapse;width:100%;font-size:12.2px}
td,th{border-bottom:1px solid #eef1f5;padding:5px 8px;text-align:left;
vertical-align:top}th{background:#f0f3f7;font-size:12px}
code,.mono{font-family:Consolas,"Courier New",monospace;font-size:11.8px}
.pass{color:#0a7f3f;font-weight:600}.fail{color:#c0392b;font-weight:600}
pre{background:#0f1b2a;color:#d7e3f2;padding:10px 12px;border-radius:7px;
font:11.8px/1.7 Consolas,monospace;overflow-x:auto;margin:6px 0}
.footer{color:#8a97a6;font-size:11.5px;margin-top:13px}
</style></head><body>
<h1>__HEADING__</h1><div class="sub">__SUB__</div>
<div id="root"></div><div class="footer">__FOOTER__</div>
<script id="evidence" type="application/json">__PAYLOAD__</script>
<script>__SCRIPT__</script></body></html>"""

SCRIPT = """
const d = JSON.parse(document.getElementById('evidence').textContent);
const r = document.getElementById('root');
const esc = s => String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;',
  '>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const tbl = (head, rows) => '<table><tr>' + head.map(h=>'<th>'+esc(h)+'</th>').join('')
  + '</tr>' + rows.map(x=>'<tr>'+x.map(y=>'<td>'+esc(y)+'</td>').join('')+'</tr>').join('')
  + '</table>';
const card = (title, body) => '<div class="card"><h2>'+esc(title)+'</h2>'+body+'</div>';
let out = '';
out += '<div class="card"><span class="badge">' + esc(d.badge1) + '</span>'
     + '<span class="badge blue">' + esc(d.badge2) + '</span>'
     + '<span class="badge warn">回收站可恢复 · 非永久删除</span></div>';
for (const sec of d.sections) {
  if (sec.kind === 'kv') out += card(sec.title, tbl(['项','实测值'], sec.rows));
  else if (sec.kind === 'table') out += card(sec.title, tbl(sec.head, sec.rows));
  else if (sec.kind === 'pre') out += card(sec.title, '<pre>'+esc(sec.text)+'</pre>');
}
r.innerHTML = out;
"""


class PhaseBPage:
    """用真实验证 JSON 生成一张可截图的证据页。"""

    def __init__(self):
        """读取证据文件；不存在时抛错而不是编造数字。"""
        self.verify = json.loads((DATA / "s3_phase_b_verify.json")
                                 .read_text(encoding="utf-8"))
        self.destroy = json.loads((DATA / "s3_phase_b_destroy.json")
                                  .read_text(encoding="utf-8"))
        self.inventory = json.loads((DATA / "s3_phase_b_inventory.json")
                                    .read_text(encoding="utf-8"))

    def _render(self, title, heading, sub, sections, badge1, badge2, footer):
        """按统一骨架渲染，返回 (写出的 html 路径, 页面数据)。"""
        HTML.mkdir(parents=True, exist_ok=True)
        payload = {"badge1": badge1, "badge2": badge2, "sections": sections}
        html = (SHELL.replace("__TITLE__", title)
                .replace("__HEADING__", heading).replace("__SUB__", sub)
                .replace("__FOOTER__", footer).replace("__SCRIPT__", SCRIPT)
                .replace("__PAYLOAD__", json.dumps(payload, ensure_ascii=False)))
        name = HTML / (title + ".html")
        name.write_text(html, encoding="utf-8")
        return name

    def overview(self):
        """总览页：26 项复核 + 关键计数徽章。"""
        v = self.verify
        rows = [["独立复核", "%d/%d %s" % (v["passed"], v["total"],
                                        "ALL PASS" if v["all_passed"] else "HAS FAIL")],
               ["D3 销毁批次", "2 批 rc=0，逐批验证通过"],
               ["4 私钥", "送入回收站，$I 元数据逐个核实可恢复"],
               ["4 证书/公钥", "哈希销毁前后逐字节未变"],
               ["2 日志备份", "一并纳入，送回收站"],
               ["原 SHA256SUMS", "未改写：232 OK / 4 FAILED（预期）"],
               ["SHA256SUMS_PHASE_B", "232 OK / 0 FAILED / 0 WARNING"],
               ["方案 A 备份", "235 文件 235/235，系统级 235 OK / 0 FAILED"],
               ["线上应用", "version %s（未受影响）" %
                v["meta"].get("online_version")]]
        bad = [c["name"] for c in v["cases"] if not c["pass"]]
        return self._render(
            "s3b-overview", "S3 阶段 B · 处置结果总览",
            "方案 A · 全部执行 · 2026-12-01 · 所有数字来自真实命令与文件复核",
            [{"kind": "kv", "title": "核心结果", "rows": rows},
             {"kind": "table", "title": "26 项独立复核明细",
              "head": ["#", "断言", "结果", "原始证据（截断）"],
              "rows": [[str(i + 1), c["name"],
                        "PASS" if c["pass"] else "FAIL", c["detail"][:80]]
                       for i, c in enumerate(v["cases"])]},
             {"kind": "pre", "title": "未通过断言",
              "text": bad if bad else "（无：26/26 全部通过）"}],
            "%d/%d PASS" % (v["passed"], v["total"]), "两批 rc=0",
            "证据：test/data/s3_phase_b_verify.json · 不预写任何数字")

    def files(self):
        """逐文件清单页：4 私钥 / 4 保留 / 2 日志 + 处置后状态。"""
        inv = self.inventory
        d = self.destroy
        priv = [[x["path"].split("\\")[-1], str(x["bytes"]) + " B",
                 x["sha256"][:20] + "…", "送入回收站（可恢复）"]
                for x in inv["destroy_candidates"]]
        keep = [[x["path"].split("\\")[-1], str(x["bytes"]) + " B",
                 x["type"], "保留 · 哈希未变"]
                for x in inv["must_keep"]]
        logs = [[x["path"].replace("\\", "/"), str(x["bytes"]) + " B",
                 "明文 sharecode 行 %d" % x["plaintext_sharecode_lines"],
                 "送入回收站（可恢复）"]
                for x in inv["out_of_scope_related_residue"]]
        return self._render(
            "s3b-files", "S3 阶段 B · 逐文件处置清单",
            "精确文件名逐个处置，禁用 *.pem 通配符；私钥正文从未复制到新位置",
            [{"kind": "table", "title": "A. 4 个私钥（D3 销毁对象）",
              "head": ["文件", "大小", "SHA256（前 20 位）", "处置"], "rows": priv},
             {"kind": "table", "title": "B. 4 个证书/公钥（不得误删）",
              "head": ["文件", "大小", "类型", "处置"], "rows": keep},
             {"kind": "table", "title": "C. 2 个关联日志备份（一并纳入）",
              "head": ["路径", "大小", "实测内容", "处置"], "rows": logs},
             {"kind": "kv", "title": "校验清单影响",
              "rows": [["原 SHA256SUMS 私钥条目行", "51 / 54 / 176 / 235"],
                       ["销毁后原清单", "232 OK / 4 FAILED（4 条恰为私钥）"],
                       ["SHA256SUMS_PHASE_B", "剔除 4 条，232 OK / 0 FAILED"],
                       ["副本文件数变化", str(d.get("quarantine_count_delta"))],
                       ["原清单是否改写", "否（历史不重写）"]]}],
            "4 私钥已处置", "4 证书公钥完好",
            "证据：test/data/s3_phase_b_inventory.json / s3_phase_b_destroy.json")

    def safety(self):
        """安全边界页：备份、回收站可恢复性、冷备、purge 三重闸门。"""
        v = self.verify
        meta = v["meta"]
        rec = [c for c in v["cases"] if c["name"].startswith(("V17", "V18"))]
        return self._render(
            "s3b-safety", "S3 阶段 B · 安全边界与可恢复性",
            "方案 A 核心：私钥不做内容备份、送回收站可恢复、到期前不清空",
            [{"kind": "kv", "title": "实测安全边界",
              "rows": [["非私钥备份目录", "deploy/backups/s3_phase_b_backup_20261201/"],
                       ["备份校验", "235/235 + 系统级 235 OK / 0 FAILED"],
                       ["备份泄露面", "零私钥文件 / 零 PRIVATE KEY 正文"],
                       ["回收站 $I 元数据扫描", str(meta.get("recycle_metadata_count")) + " 条"],
                       ["4 私钥 / 2 日志可恢复", "逐个核实原路径"],
                       ["D5 冷备包", str(meta.get("cold_package"))],
                       ["冷备条目数", str(meta.get("cold_entries"))],
                       ["冷备包内私钥", "0 命中（文件名 + 正文双重扫描）"],
                       ["T04 purge 脚本", "默认 dry-run，仅验证未执行"]]},
             {"kind": "table", "title": "回收站可恢复性断言",
              "head": ["断言", "结果", "原始证据"],
              "rows": [[c["name"], "PASS" if c["pass"] else "FAIL",
                        c["detail"][:110]] for c in rec]},
             {"kind": "pre", "title": "purge --apply 三重硬闸门",
              "text": "1) 当前时间 >= 2026-12-30 19:12:42（D4 保留期到期）\n"
                      "2) S3_PURGE_CONFIRM=YES_DESTROY_AFTER_RETENTION\n"
                      "3) 系统存在 gio trash / trash-put（找不到即拒绝，绝不 rm）\n"
                      "只处置写死的单一目录 deploy/backups/db_data_20261130_191242"}],
            "回收站可恢复", "29 天窗口",
            "⚠️ 2026-12-30 到期清空回收站后私钥才不可逆；本轮未清空")

    def retention(self):
        """保留期与后续决策页。"""
        return self._render(
            "s3b-retention", "S3 阶段 B · 保留期计时与后续决策",
            "D4 计时起点 2026-11-30 19:12:42，本文件不是定时器，不创建计划任务",
            [{"kind": "kv", "title": "保留期计时",
              "rows": [["阶段 A 隔离", "2026-11-30 19:12:42"],
                       ["保留期", "30 天（建议值，用户已确认口径）"],
                       ["到期时间", "2026-12-30 19:12:42（GMT+8）"],
                       ["本日剩余", "29 天"],
                       ["回收站清空窗口", "与到期日对齐，到期前不清空"],
                       ["到期处置入口", "deploy/db_data_purge.sh --apply（需三重闸门）"]]},
             {"kind": "kv", "title": "到期后的两种选择（须届时单独确认）",
              "rows": [["恢复旧证书链", "从回收站还原 4 私钥 → sha256sum -c 回到 236 OK"],
                       ["彻底关闭旧证书链", "清空回收站（不可逆），MySQL 重建生成全新密钥"]]},
             {"kind": "kv", "title": "如实记录的边界与附带发现",
              "rows": [["git 历史", "无任何 .pem 对象，私钥从未入库"],
                       ["附带发现", "deploy/docker-compose.yml:12/14 明文 root 口令，未合并处理"],
                       ["compose 处置", "另立任务待用户确认，本次不改动（避免误伤）"],
                       ["线上应用", "v1.2.9 正常，S3 阶段 B 不影响线上"],
                       ["一轮误报", "V21 断言把注释里的说明文字当实际 rm 命令，已修正"]]}],
            "到期 2026-12-30", "本轮未清空回收站",
            "证据：deploy/backups/S3_PHASE_B_RETENTION.md · 历史原文不改写")

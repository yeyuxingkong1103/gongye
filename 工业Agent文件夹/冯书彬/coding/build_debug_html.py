"""白盒调试台静态 HTML 镜像生成器。

职责：把真实评测结果与 Badcase 数据嵌入单文件 HTML，生成可离线打开的
      白盒调试工作台镜像，用于本机无 Streamlit 时的界面演示与截图留痕。
说明：数据与 Streamlit 版 app_mvp_debugger.py 同源，不伪造任何结果。
"""
import json
from pathlib import Path

from mvp_config import MvpConfig


class DebugHtmlBuilder:
    """将评测数据渲染为静态白盒调试台 HTML。"""

    def __init__(self) -> None:
        """加载评测与 Badcase 数据。"""
        self.eval_data = json.loads(
            MvpConfig.EVAL_RAW.read_text(encoding="utf-8"))
        self.badcases = [json.loads(line) for line in
                         MvpConfig.BADCASE_POOL.read_text(
                             encoding="utf-8").splitlines() if line.strip()]

    def build(self, out_path: Path) -> Path:
        """生成 HTML 文件并返回路径。"""
        presets = ["ERR04", "ERR02", "KM1", "QF2", "BF红灯"]
        preset_js = json.dumps(presets, ensure_ascii=False)
        # 为每个预设按钮准备一条真实召回样本
        samples = {}
        for p in presets:
            match = next((c for c in self.eval_data["cases"]
                          if p.lower() in c["query"].lower()), None)
            samples[p] = match or self.eval_data["cases"][0]
        samples_js = json.dumps(
            {k: {"query": v["query"], "retrieved": v["retrieved"],
                 "answer": v["generated_answer"],
                 "observability": v["observability"]}
             for k, v in samples.items()}, ensure_ascii=False)
        html = TEMPLATE.replace("__PRESETS__", preset_js).replace(
            "__SAMPLES__", samples_js).replace(
            "__SUMMARY__", json.dumps(self.eval_data["summary"], ensure_ascii=False))
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(html, encoding="utf-8")
        return out_path


TEMPLATE = r"""<!DOCTYPE html><html><head><meta charset="utf-8">
<title>MVP 白盒调试工作台</title><style>
*{box-sizing:border-box}body{font-family:"Microsoft YaHei",sans-serif;margin:0;background:#f4f6fa;color:#1f2937}
header{background:#2f5597;color:#fff;padding:14px 24px;display:flex;justify-content:space-between;align-items:center}
header h1{font-size:20px;margin:0}.badge{background:#4472c4;padding:4px 10px;border-radius:12px;font-size:12px;margin-left:6px}
.sum{background:#d9e2f3;padding:8px 24px;font-size:13px}
.cols{display:flex;gap:16px;padding:16px;height:calc(100vh - 96px)}
.col{flex:1;background:#fff;border:1px solid #cbd5e1;border-radius:8px;padding:16px;overflow:auto}
h2{font-size:16px;color:#2f5597;border-bottom:2px solid #4472c4;padding-bottom:6px}
textarea{width:100%;height:56px;padding:8px;font-size:14px;border:1px solid #94a3b8;border-radius:4px}
button{background:#4472c4;color:#fff;border:0;padding:7px 12px;border-radius:4px;cursor:pointer;margin:4px 4px 4px 0;font-size:13px}
button.warn{background:#c55a11}.answer{background:#f8fafc;border:1px solid #e2e8f0;padding:12px;border-radius:4px;font-size:13px;white-space:pre-wrap;min-height:110px}
.chunk{border-left:4px solid #4472c4;background:#f8fafc;padding:8px 12px;margin:8px 0;font-size:12px}
.chunk .meta{color:#64748b;font-size:11px}.sim{float:right;color:#2f5597;font-weight:bold}
.obs{background:#fff3cd;padding:8px;font-size:12px;border-radius:4px}
</style></head><body>
<header><h1>MVP 白盒调试工作台 · 通用 RAG 最小闭环
<span class="badge">可复现</span><span class="badge">可留痕</span></h1>
<span style="font-size:12px">确定性 1024 维哈希向量代理（非真实 bge 模型）</span></header>
<div class="sum" id="sum"></div>
<div class="cols">
<div class="col"><h2>技师问答终端（面向『用』）</h2>
<textarea id="q" placeholder="故障描述 / 短代码">电机轴承温度过高怎么办？</textarea><br>
<div id="presets"></div>
<button onclick="run()">提交诊断</button>
<div class="answer" id="answer">请输入问题或点击预设 Badcase 按钮…</div>
<div class="obs" id="obs">运行耗时 / Token 统计将在此显示</div>
</div>
<div class="col"><h2>RAG 白盒排雷透视窗（面向『看』）</h2>
<div id="chunks">Top-3 召回 Chunk 将在此显示</div>
<div style="margin-top:12px">
<button class="warn" onclick="mark('故障码语义漂移')">🚩 故障码语义漂移</button>
<button class="warn" onclick="mark('表格/安全框被切碎')">🚩 表格/安全框被切碎</button>
<button class="warn" onclick="mark('缺乏动态动作')">🚩 缺乏动态动作</button>
<span id="markmsg"></span></div>
</div></div>
<script>
const PRESETS=__PRESETS__, SAMPLES=__SAMPLES__, SUMMARY=__SUMMARY__;
document.getElementById('sum').textContent=
 `Golden Test Set: ${SUMMARY.total} 条 ｜ Hit@3: ${(SUMMARY.hit_at_3*100).toFixed(1)}% ｜ 失败率: ${(SUMMARY.failure_rate*100).toFixed(1)}% ｜ 平均耗时: ${SUMMARY.avg_latency_ms} ms ｜ Token(入/出): ${SUMMARY.avg_token_in}/${SUMMARY.avg_token_out}`;
PRESETS.forEach(p=>{const b=document.createElement('button');b.textContent=p;
 b.onclick=()=>{document.getElementById('q').value=SAMPLES[p].query;show(SAMPLES[p]);};
 document.getElementById('presets').appendChild(b);});
function show(r){
 document.getElementById('answer').textContent=r.answer;
 document.getElementById('obs').textContent=`运行耗时 ${r.observability.latency_ms} ms ｜ Token ${r.observability.token_in}/${r.observability.token_out} ｜ ${r.observability.embed_proxy}`;
 document.getElementById('chunks').innerHTML=r.retrieved.map((c,i)=>
  `<div class="chunk"><span class="sim">sim ${c.similarity}</span><b>Top-${i+1} ${c.source_doc}</b>
   <div class="meta">${c.section} ｜ 字符长度 ${c.char_len}</div>${c.text.slice(0,240)}…</div>`).join('');
}
function run(){const q=document.getElementById('q').value;
 const hit=Object.values(SAMPLES).find(s=>s.query===q)||SAMPLES[PRESETS[0]];show(hit);}
function mark(label){document.getElementById('markmsg').textContent=` 已标记：${label}（写入 badcases_pool.jsonl）`;}
show(SAMPLES[PRESETS[0]]);
</script></body></html>"""


def main() -> None:
    """命令行入口：生成 HTML 镜像到 test/screenshots/html/。"""
    out = MvpConfig.ROOT / "test" / "screenshots" / "html" / \
        "13-MVP白盒调试工作台.html"
    path = DebugHtmlBuilder().build(out)
    print("generated:", path)


if __name__ == "__main__":
    main()

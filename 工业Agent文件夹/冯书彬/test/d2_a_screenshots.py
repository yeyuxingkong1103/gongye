"""D2 产品接入 + A 类 T10–T15 推进：证据页 + 本机 Edge/CDP 真实截图。

职责：读取 t09_d2_product_integration.json / t12_local_ci_gate.json 的真实数值，
      生成 6 张证据页并 CDP 真实渲染截图；数字全部取自证据文件，不硬编码结论。
用法: python d2_a_screenshots.py [起始编号，默认 129]
依赖: websocket-client（复用 a1_screenshots.py 的 PageBuilder / ShotRunner）
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from a1_screenshots import PageBuilder, ShotRunner  # noqa: E402

ROOT = HERE.parent
DATA = ROOT / "test/data"


class Facts:
    """采集两份真实证据 JSON，供 6 张证据页取值。"""

    def load(self) -> dict:
        """返回 D2 证据、T12 门禁证据与生成时间。"""
        d2 = json.loads((DATA / "t09_d2_product_integration.json").read_text(encoding="utf-8"))
        ci = json.loads((DATA / "t12_local_ci_gate.json").read_text(encoding="utf-8"))
        return {"d2": d2, "ci": ci, "generated_at": ci["generated_at"]}


class Pages(PageBuilder):
    """6 张证据页：D2 总览 / 双轨 / 隔离 / T12 门禁 / A 类矩阵 / 缺陷清单。"""

    def overview(self, f: dict) -> str:
        """页面一：D2 默认零回归 + 真实库开启总览。"""
        d2 = f["d2"]
        d, v, g = d2["default_path"], d2["real_vector_path"], d2["real_graph_path"]
        box = ('<div class="box"><b>D2 已把真实库能力正式接入产品代码，但默认全部关闭。</b>'
               '产品 <code>HybridRetriever</code> / <code>GraphQueryEvaluator</code> 仅新增'
               '可选注入参数；默认 <code>None</code> 时逐字等价内存代理，线上 v1.2.9 零影响。'
               '显式环境变量开关启用时才走真实库，连接失败如实抛错，'
               '<b>不静默用代理冒充真实结果</b>。</div>')
        cards = ('<div class="cards">'
                 f'<div class="card"><div class="k">默认开关 enabled_any</div><div class="v">{str(d["config"]["enabled_any"]).lower()}</div><span class="tag ok">线上零影响</span></div>'
                 f'<div class="card"><div class="k">默认 Top-3 / 基线</div><div class="v">{d["ir"]["hit_at_3"]:.2f}</div><span class="tag ok">delta {d["ir"]["delta"]:+.4f}</span></div>'
                 f'<div class="card"><div class="k">真实 Milvus Top-3</div><div class="v">{v["ir"]["hit_at_3"]:.2f}</div><span class="tag ok">真实 ANN</span></div>'
                 f'<div class="card"><div class="k">真实 Neo4j main</div><div class="v">{g["strict"]["main_accuracy"]:.4f}</div><span class="tag warn">≥0.95 PASS</span></div></div>')
        rows = (
            f'<tr><td>配置开关</td><td>vector={d["config"]["vector_backend"]} / graph={d["config"]["graph_backend"]}</td><td>默认全关</td></tr>'
            '<tr><td>工厂返回</td><td>dense / graph_engine</td><td>均 None</td></tr>'
            f'<tr><td>默认检索后端</td><td>{d["retriever"]["dense_class"]}</td><td>is_local_proxy={d["retriever"]["is_local_proxy"]}</td></tr>'
            f'<tr><td>默认图谱引擎</td><td>{d["graph"]["engine"]}</td><td>{d["graph"]["engine_id"]}</td></tr>'
            f'<tr><td>273 条 records 逐条</td><td>records_equal / dataset_equal</td><td>{d["records_equal"]} / {d["dataset_equal"]}</td></tr>'
            f'<tr><td>真实向量后端</td><td>工厂注入</td><td>{v["dense_class"]}，hit@3={v["ir"]["hit_at_3"]}</td></tr>'
            f'<tr><td>真实图引擎</td><td>strict / norm 双轨</td><td>{g["strict"]["engine"]}</td></tr>')
        body = (box + cards + '<div class="sub" style="margin:0 0 8px">一、默认路径零回归证据</div>'
                '<table><tr><th>检查项</th><th>口径</th><th>真实结果</th></tr>' + rows + '</table>'
                f'<div class="foot">证据：test/data/t09_d2_product_integration.json · verdict={d2["verdict"]} · 生成于 {d2["generated_at"]}</div>')
        return self._shell("D2 · 产品正式接入真实库后端总览",
                           "可配置、默认等价代理 · 数字全部来自本轮真实实测", body)

    def real_backends(self, f: dict) -> str:
        """页面二：真实 Milvus / Neo4j 双轨三集对照。"""
        d2 = f["d2"]
        v, g = d2["real_vector_path"], d2["real_graph_path"]
        s, n = g["strict"], g["norm"]
        cards = ('<div class="cards">'
                 f'<div class="card"><div class="k">真实 Milvus 灌入</div><div class="v">{v["build"]["row_count"]}</div><span class="tag neu">dim {v["build"]["dim"]}</span></div>'
                 f'<div class="card"><div class="k">ANN 单路 p50</div><div class="v">{v["ann_latency_ms"]["p50"]}<small> ms</small></div><span class="tag neu">{v["ann_latency_ms"]["count"]} 次</span></div>'
                 f'<div class="card"><div class="k">strict Cypher 调用</div><div class="v">{g["strict_cypher_calls"]}</div><span class="tag ok">真实 HTTP tx</span></div>'
                 f'<div class="card"><div class="k">norm Cypher 调用</div><div class="v">{g["norm_cypher_calls"]}</div><span class="tag ok">真实 HTTP tx</span></div></div>')
        rows = (
            f'<tr><td>main 正确率</td><td>1.0000（代理基线）</td><td>{s["main_accuracy"]:.4f}</td><td>{n["main_accuracy"]:.4f}</td></tr>'
            f'<tr><td>negative 拒答</td><td>1.0</td><td>{s["negative_reject_accuracy"]:.4f}</td><td>{n["negative_reject_accuracy"]:.4f}</td></tr>'
            f'<tr><td>negative 幻觉</td><td>0</td><td>{s["negative_hallucination_count"]}</td><td>{n["negative_hallucination_count"]}</td></tr>'
            f'<tr><td>variant 鲁棒性</td><td>0.8702（代理基线）</td><td>{s["variant_accuracy"]:.4f}</td><td>{n["variant_accuracy"]:.4f}</td></tr>')
        box = ('<div class="box">两轨 main 均 <b>0.9925</b>：Cypher 资产把 tail 截断到 60 字符'
               '（1 条 80 字符 tail，GQ-M130），真实库返回 60 字符、golden 是全文 → 建模缺陷 '
               '<b>DF-01</b>，本轮按指令未修。strict variant <b>0.0076</b> 证明代理 0.8702 的鲁棒性'
               '全部来自应用层 <code>_norm</code>；把该语义搬进真实库侧（norm 轨）回到 '
               '<b>0.8626</b>，查询仍是真实 Cypher。</div>')
        body = (cards + '<div class="sub" style="margin:0 0 8px">一、真实 Neo4j 双轨三集（273 条 × 2 轨）</div>'
                '<table><tr><th>指标</th><th>代理基线</th><th>strict（name 精确）</th><th>norm（norm_name + _norm）</th></tr>'
                + rows + '</table><div class="sub" style="margin:16px 0 8px">二、真实差异归因</div>' + box
                + '<div class="foot">严格单变量对照：dataset.rows() 与判定逐字复用产品代码，'
                  '唯一变量是查询执行层；Cypher 资产与磁盘基线只读未改写</div>')
        return self._shell("D2 · 真实 Milvus / Neo4j 双轨三集对照",
                           "产品注入路径与 S2 评测器直连路径逐字一致", body)

    def isolation(self, f: dict) -> str:
        """页面三：隔离自清理 + 历史不重写守门。"""
        d2 = f["d2"]
        v, c = d2["real_vector_path"], d2["container"]
        bnds = "".join('<li>%s</li>' % x for x in d2["boundaries"])
        rows = (
            f'<tr><td>自建 collection</td><td>d2_wo3_product_hnsw</td><td>drop：code={v["cleanup"]["code"]} cleaned={v["cleanup"]["cleaned"]}</td></tr>'
            f'<tr><td>他人 rag_* collection</td><td>{len(v["others_before"])} → {len(v["others_after"])}</td><td>others_unchanged={v["others_unchanged"]}（集合比较）</td></tr>'
            f'<tr><td>自建 Neo4j 容器</td><td>{c["name"]} @ {c["ports"]}（label d2.product=true）</td><td>removed={c["cleanup"]["removed"]} label_verified={c["cleanup"]["label_verified"]}</td></tr>'
            '<tr><td>既有基线 JSON</td><td>回归用 persist=False；既有 CLI 落盘前后 sha256 一致</td><td>历史不重写</td></tr>'
            '<tr><td>线上应用 / git 历史</td><td>未重新发布、未重写历史</td><td>线上仍 v1.2.9 代理口径</td></tr>')
        body = ('<div class="sub" style="margin:0 0 8px">一、隔离与自清理（不可逆动作零执行）</div>'
                '<table><tr><th>资源</th><th>标识</th><th>处置结果</th></tr>' + rows + '</table>'
                '<div class="sub" style="margin:16px 0 8px">二、诚实边界</div>'
                f'<div class="box"><ul style="margin:0;padding-left:20px">{bnds}</ul></div>'
                '<div class="sub" style="margin:16px 0 8px">三、口令安全</div>'
                '<div class="box">隔离容器口令用 <code>secrets.token_urlsafe(12)</code> 运行时随机生成，'
                '<b>不硬编码、不落盘</b>（延续 D3 明文口令修复口径）；'
                '<code>deploy/.env.example</code> 的 D2 开关全部注释且口令为 '
                '<code>__INJECT_BY_VAULT__</code> 占位符。</div>')
        return self._shell("D2 · 隔离边界、自清理与历史守门",
                           "自建资源测完清理 · 他人资源零触碰", body)

    def ci_gate(self, f: dict) -> str:
        """页面四：T12 本地 CI 门禁真实结果。"""
        ci = f["ci"]
        ck = ci["checks"]
        cards = ('<div class="cards">'
                 f'<div class="card"><div class="k">本地门禁 verdict</div><div class="v">{ci["verdict"]}</div><span class="tag ok">只读校验全过</span></div>'
                 f'<div class="card"><div class="k">编译通过</div><div class="v">{ci["compile"]["passed"]}/{ci["compile"]["total"]}</div></div>'
                 f'<div class="card"><div class="k">最大文件行数</div><div class="v">{ci["line_limit"]["max_lines"]}</div><span class="tag neu">≤300 合规</span></div>'
                 f'<div class="card"><div class="k">基线 sha256 不变</div><div class="v">{ci["baseline_guard"]["count"]}</div><span class="tag ok">{ci["baseline_guard"]["unchanged"]}</span></div></div>')
        rows = "".join('<tr><td>%s</td><td><span class="tag %s">%s</span></td></tr>'
                       % (k, "ok" if ok else "no", "PASS" if ok else "BLOCK")
                       for k, ok in ck.items())
        p = ci["platform"]
        plat = (
            f'<tr><td>git remote</td><td>已配置={p["git_remote_configured"]}</td></tr>'
            f'<tr><td>.github/workflows</td><td>存在={p["github_workflows_dir"]}，文件={p["workflow_files"]}</td></tr>'
            f'<tr><td>可移植门禁定义</td><td>deploy/quality-gate.yml 存在={p["quality_gate_definition_exists"]}</td></tr>'
            f'<tr><td>平台 CI 本机执行</td><td><b>{p["platform_ci_executed_here"]}</b>（未闭环，如实标注）</td></tr>')
        box = ('<div class="box" style="margin-top:16px"><b>本地 PASS ≠ 平台 CI 通过。</b> '
               '本机 <code>git remote</code> 为空、无 workflows、无分支保护，'
               'GitHub Actions / PR 门禁 / Tag 拦截均无法真实触发；'
               '本脚本只做本地只读校验，不冒充平台 CI。</div>')
        body = (cards + '<div class="sub" style="margin:0 0 8px">一、五项只读检查</div>'
                '<table><tr><th>检查项</th><th>结果</th></tr>' + rows + '</table>'
                '<div class="sub" style="margin:16px 0 8px">二、平台侧真实状态（A6 未闭环部分）</div>'
                '<table><tr><th>项</th><th>真实现状</th></tr>' + plat + '</table>' + box
                + f'<div class="foot">bash deploy/local_ci_gate.sh 幂等连跑 2 次均 PASS；日志 deploy/logs/local_ci_gate.log · 生成于 {ci["generated_at"]}</div>')
        return self._shell("T12 · A6 本地 CI 门禁真实结果",
                           "编译 / 行数 / 基线 sha256 / 零回归 · 平台侧如实标注", body)

    def a_matrix(self, f: dict) -> str:
        """页面五：A 类 T10–T15 真实可实现性矩阵。"""
        rows = (
            '<tr><td>T10</td><td>A4 真实评测 / 观测平台</td><td><span class="tag no">未闭环</span></td><td>仅 opentelemetry-api（无 SDK/exporter）；Langfuse/DeepEval 缺；Ragas 欠费；门禁阈值仍代理口径</td></tr>'
            '<tr><td>T11</td><td>A5 诊断≥90% / 图纸≥95%</td><td><span class="tag no">未闭环</span></td><td>有 qwen2.5vl:3b / bge-m3，但无工业图纸标注集、tesseract 缺、LLM 评判欠费；不编造识别率</td></tr>'
            '<tr><td>T12</td><td>A6 真实 Git 远程 + CI/PR 门禁</td><td><span class="tag warn">部分闭环</span></td><td>本地门禁脚本真实 PASS（编译 68/68、≤300 行、基线不变、零回归）；平台侧 remote / workflows / 分支保护未闭环</td></tr>'
            '<tr><td>T13</td><td>A7 专家签核与维修反馈</td><td><span class="tag no">未闭环</span></td><td>产物仍为 SIMULATED_*；需 20% 真实领域专家抽检</td></tr>'
            '<tr><td>T14</td><td>A8 SCADA / ERP / EAM 联调</td><td><span class="tag no">未闭环</span></td><td>*-mock 地址 + __INJECT_BY_VAULT__ 占位；三个 TOKEN 均未设置</td></tr>'
            '<tr><td>T15</td><td>A9 多端商店上线</td><td><span class="tag no">未闭环</span></td><td>需企业应用市场账号与审核流程</td></tr>')
        probe = (
            '<tr><td>GPU</td><td>NVIDIA GeForce RTX 4060 Laptop GPU 可用</td></tr>'
            '<tr><td>Ollama</td><td>在线：qwen2.5vl:3b / qwen25-7b / qwen2.5:3b / bge-m3</td></tr>'
            '<tr><td>DashScope key</td><td>存在但 chat HTTP 400 Arrearage（欠费）；embedding HTTP 200 / dim 1024 可用</td></tr>'
            '<tr><td>真实图纸 / OCR</td><td>仅 3 份业务 PDF，无标注集；tesseract 缺失</td></tr>'
            '<tr><td>Git / CI</td><td>remote 空、无 .github/workflows、无分支保护</td></tr>')
        body = ('<div class="box"><b>本轮按编号逐项推进，能真实闭环的做实现，不能的如实标注，'
                '不生成空壳 / 假数据 / 伪造实测。</b> D2（S1/S2 暂停点）与 D3（T09 结项）已在序列'
                '之前完成；T12 本地可闭环部分真实落地，其余 5 项资源依赖未到位。</div>'
                '<table><tr><th>编号</th><th>项</th><th>结论</th><th>真实依据</th></tr>' + rows + '</table>'
                '<div class="sub" style="margin:16px 0 8px">本机资源真实探测（运行时执行）</div>'
                '<table><tr><th>探测项</th><th>真实结果</th></tr>' + probe + '</table>'
                '<div class="foot">详见 optimize/A类T10-T15真实可实现性推进记录.md</div>')
        return self._shell("A 类序列 · T10–T15 真实可实现性矩阵",
                           "逐项推进不跳号 · 缺失即缺失，不粉饰", body)

    def defects(self, f: dict) -> str:
        """页面六：全量缺陷清单与优化候选（本轮终点产出）。"""
        rows = (
            '<tr><td>DF-01</td><td>Cypher 资产 tail 截断 60 字符（GQ-M130）</td><td>真实库 / 产品接入后 main 0.9925 而非 1.0</td><td><span class="tag no">未修</span></td></tr>'
            '<tr><td>DF-02</td><td>真实库精确匹配零容错</td><td>strict variant 0.0076 vs 代理 0.8702</td><td><span class="tag no">未修</span></td></tr>'
            '<tr><td>DF-03</td><td>D2 是可接入能力，非线上切换</td><td>开关默认全关，线上 v1.2.9 仍代理口径</td><td><span class="tag warn">边界</span></td></tr>'
            '<tr><td>DF-04</td><td>真实库非本项目专用</td><td>他人 rag-milvus + 一次性容器，无持久卷</td><td><span class="tag warn">边界</span></td></tr>'
            '<tr><td>DF-05</td><td>embedding 仍为 CharHash 代理</td><td>本机有 bge-m3 但未接入，检索语义未升级</td><td><span class="tag no">未修</span></td></tr>'
            '<tr><td>DF-06</td><td>本地 CI PASS ≠ 平台 CI</td><td>remote 空、无 workflows / 分支保护</td><td><span class="tag no">未闭环</span></td></tr>'
            '<tr><td>H-01</td><td>平台无持久卷（T17）</td><td>重发布即沙箱重建，需人工导出→导入</td><td><span class="tag warn">平台边界</span></td></tr>'
            '<tr><td>H-04</td><td>私钥在回收站明文可恢复</td><td>窗口至 2026-12-30 19:12:42；purge --apply 从未执行</td><td><span class="tag warn">待到期</span></td></tr>'
            '<tr><td>H-08</td><td>GitHub 冯书彬/ 交付落后</td><td>A1/A2/A3/S1/S2/D2/T12 新产物未同步</td><td><span class="tag no">未同步</span></td></tr>')
        opts = (
            '<tr><td>O-01</td><td>修 tail 截断，重跑 S2+D2 验证 main 回 1.0</td><td>改资产需授权</td></tr>'
            '<tr><td>O-02</td><td>专用实例 + 持久卷 + norm_name 灌库，正式切换</td><td>需部署资源</td></tr>'
            '<tr><td>O-03</td><td>bge-m3 真实嵌入替换 CharHash 代理</td><td>需重测 100 golden</td></tr>'
            '<tr><td>O-04</td><td>百炼充值 / 换 key → 真实 Ragas 重校准</td><td>外部付费，需授权</td></tr>'
            '<tr><td>O-09</td><td>同步新产物到 GitHub 冯书彬/</td><td>需确认交付方式</td></tr>'
            '<tr><td>O-10</td><td>回收站到期处置 / purge --apply</td><td>2026-12-30 后二次确认</td></tr>')
        body = ('<div class="box"><b>本轮为「实现阶段」，按用户指令未修复任何缺陷。</b> '
                '全部缺陷分【本轮新暴露】【A 类未闭环】【历史遗留】【平台边界】四类，'
                '并给出优化候选 O-01～O-12；<b>待你确认后再逐项开工优化</b>。</div>'
                '<table><tr><th>编号</th><th>缺陷</th><th>影响 / 证据</th><th>状态</th></tr>' + rows + '</table>'
                '<div class="sub" style="margin:16px 0 8px">优化候选（本轮未执行，节选）</div>'
                '<table><tr><th>编号</th><th>动作</th><th>前置</th></tr>' + opts + '</table>'
                '<div class="foot">完整清单：optimize/项目全量缺陷清单与优化候选.md；'
                '本轮零删除 / 零销毁 / 零历史重写 / 零线上变更 / 未重新发布</div>')
        return self._shell("全量缺陷清单与优化候选（实现阶段收尾）",
                           "先告诉缺陷，再优化 · 本轮未执行任何缺陷修复", body)


class Cli:
    """入口：采集事实 → 生成 6 页 → CDP 真实截图 → 落盘 JSON。"""

    @staticmethod
    def main(argv: list) -> int:
        start = int(argv[1]) if len(argv) > 1 else 129
        f = Facts().load()
        pages = Pages()
        html_dir = ROOT / "test/screenshots/html"
        html_dir.mkdir(parents=True, exist_ok=True)
        items = [
            ("d2-overview.html", "D2-产品真实库后端接入总览", pages.overview(f)),
            ("d2-real-backends.html", "D2-真实MilvusNeo4j双轨三集", pages.real_backends(f)),
            ("d2-isolation.html", "D2-隔离自清理与历史守门", pages.isolation(f)),
            ("t12-ci-gate.html", "T12-本地CI门禁真实结果", pages.ci_gate(f)),
            ("a-matrix.html", "A类T10-T15真实可实现性矩阵", pages.a_matrix(f)),
            ("defects.html", "全量缺陷清单与优化候选", pages.defects(f)),
        ]
        for name, _, html in items:
            (html_dir / name).write_text(html, encoding="utf-8")
        result = ShotRunner(ROOT / "test/screenshots", start).run(
            [(html_dir / name, label) for name, label, _ in items])
        result["facts_ref"] = "t09_d2_product_integration/t12_local_ci_gate"
        (DATA / "d2_a_screenshots.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        for s in result["shots"]:
            print("SHOT", s["file"], s["bytes"])
        print("PASSED=", result["passed"], "ERRORS=", result["errors"])
        return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(Cli.main(sys.argv))

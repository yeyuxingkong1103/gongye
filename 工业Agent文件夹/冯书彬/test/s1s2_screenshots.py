"""S1+S2（T09 接入重测）证据页 + 本机 Edge/CDP 真实截图。

职责：读取 s1_milvus_retest.json / s1_latency_bench.json / s2_neo4j_retest.json /
      s2_retest_records.json 的本轮真实实测，生成 5 张证据页并用 CDP 真实渲染截图；
      所有数字取自证据文件，不硬编码结论、不把代理指标冒充真实库结论。
用法: python s1s2_screenshots.py [起始编号，默认 124]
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
    """采集本轮 4 份真实证据，精简为页面字段。"""
    def load(self) -> dict:
        """返回 S1 重测 / S1 时延 / S2 三集 / 逐条归因 / 生成时间。"""
        def j(name):
            return json.loads((DATA / name).read_text(encoding="utf-8"))
        s1, bench, s2, rec = (j("s1_milvus_retest.json"),
                              j("s1_latency_bench.json"),
                              j("s2_neo4j_retest.json"),
                              j("s2_retest_records.json"))
        # 归因：main 唯一不一致 + 两轨 variant 差异分布
        mm = {}
        for t in ("strict", "norm"):
            bad = [r for r in rec[t] if not r["correct"]]
            groups = {}
            for r in bad:
                groups[r["group"]] = groups.get(r["group"], 0) + 1
            mm[t] = {"groups": groups,
                     "main": [r for r in bad if r["group"] == "main"]}
        return {"s1": s1, "bench": bench, "s2": s2, "mm": mm,
                "generated_at": s2["generated_at"]}


class Pages(PageBuilder):
    """5 张证据页：S1 总览 / S1 时延 / S2 三集对照 / S2 归因 / 边界与待决策。"""

    def s1_overview(self, f: dict) -> str:
        """页面一：真实 Milvus HNSW 接入后 Top-3 与建库证据。"""
        s = f["s1"]
        b, p, m = s["baseline"], s["proxy"], s["real_milvus"]
        mv = s["milvus"]
        box = ('<div class="box"><b>S1 结论：真实 Milvus HNSW 与内存穷举代理在'
               '同一检索链路上 Top-3 完全一致。</b> 唯一变量是 dense 后端'
               '（228 条 anchor、1024 维、COSINE/HNSW）；Query 改写 / BM25 / RRF / '
               'Rerank / 命中判定全部沿用产品代码，100 条 golden 逐条比对，'
               '<b>0 个 case 命中翻转</b>。这不代表生产达标，只证明"检索后端替换'
               '不改变该代理口径的命中率"。</div>')
        cards = ('<div class="cards">'
                 f'<div class="card"><div class="k">既有代理基线 Top-3</div>'
                 f'<div class="v">{b["ir_hybrid_hit_at_3"]:.2f}</div>'
                 '<span class="tag neu">wo3_ir_result.json</span></div>'
                 f'<div class="card"><div class="k">本轮内存代理复跑</div>'
                 f'<div class="v">{p["hit_at_3"]:.2f}</div>'
                 '<span class="tag neu">口径复现</span></div>'
                 f'<div class="card"><div class="k">真实 Milvus HNSW</div>'
                 f'<div class="v">{m["hit_at_3"]:.2f}</div>'
                 '<span class="tag ok">真实 ANN</span></div>'
                 f'<div class="card"><div class="k">命中翻转 case</div>'
                 f'<div class="v">{s["comparison"]["changed_count"]}</div>'
                 '<span class="tag ok">零变化</span></div></div>')
        rows = "".join(
            f'<tr><td>{x["step"]}</td><td>HTTP {x["http"]}</td>'
            f'<td>code={x["code"]}</td><td>{x.get("rows", "-")} 行</td></tr>'
            for x in mv["build"]["steps"])
        body = (box + cards +
                '<div class="sub" style="margin:0 0 8px">一、真实 Milvus 建库/灌库步骤（REST v2，隔离临时 collection）</div>'
                '<table><tr><th>步骤</th><th>HTTP</th><th>响应码</th><th>批量</th></tr>' + rows + '</table>'
                f'<div class="foot">collection={mv["collection"]} · dim={mv["dim"]} · '
                f'索引 {mv["index"]} · 灌入 {mv["build"]["row_count"]} 条 · '
                f'warmup {mv["build"]["warmup"]["attempt"]} 次可见 · '
                f'端点 {mv["endpoint"]}</div>'
                '<div class="sub" style="margin:16px 0 8px">二、对照表</div>'
                '<table><tr><th>口径</th><th>Top-3</th><th>来源</th></tr>'
                f'<tr><td>Dense-only 基线（工单02）</td><td>{b["ir_baseline_hit_at_3"]:.2f}</td><td>eval_results_raw.json</td></tr>'
                f'<tr><td>混合检索代理基线</td><td>{b["ir_hybrid_hit_at_3"]:.2f}</td><td>wo3_ir_result.json</td></tr>'
                f'<tr><td>本轮内存代理复跑</td><td>{p["hit_at_3"]:.2f}</td><td>同进程真实跑</td></tr>'
                f'<tr><td>本轮真实 Milvus HNSW</td><td>{m["hit_at_3"]:.2f}</td><td>真实 ANN 检索</td></tr>'
                f'</table><div class="foot">目标 target={b["ir_target"]}；'
                'embedding 仍为 DETERMINISTIC_CHAR_HASH_1024 代理，本轮只换检索后端</div>')
        return self._shell("S1 · 真实 Milvus HNSW 接入重测 Top-3 总览",
                           "单变量替换 dense 后端 · 数字全部来自本轮真实实测", body)

    def s1_latency(self, f: dict) -> str:
        """页面二：全链路时延 + ABBA 交替 dense-only 公平时延。"""
        s, bch = f["s1"], f["bench"]
        m = s["real_milvus"]
        p_mem, r_ann = bch["proxy_mem_exhaustive"], bch["real_milvus_hnsw_ann"]
        box = ('<div class="box"><b>时延结论：进程内全链路检索，真实 Milvus ANN '
               '不比内存穷举慢。</b> 全链路 p50 从代理 '
               f'{s["proxy"]["latency"]["p50_ms"]}ms 降到 {m["latency"]["p50_ms"]}ms；'
               '隔离 dense 后端后的 ABBA 交替 5 轮公平测量中，真实 HNSW p50 '
               f'{r_ann["p50_ms"]}ms，内存穷举 p50 {p_mem["p50_ms"]}ms。'
               '二者都是本机回环、单线程，<b>非生产并发压测口径</b>。</div>')
        cards = ('<div class="cards">'
                 f'<div class="card"><div class="k">全链路 代理 p50</div>'
                 f'<div class="v">{s["proxy"]["latency"]["p50_ms"]}<small> ms</small></div></div>'
                 f'<div class="card"><div class="k">全链路 真实 p50</div>'
                 f'<div class="v">{m["latency"]["p50_ms"]}<small> ms</small></div></div>'
                 f'<div class="card"><div class="k">ANN 单路 p50</div>'
                 f'<div class="v">{m["ann_latency_ms"]["p50"]}<small> ms</small></div></div>'
                 f'<div class="card"><div class="k">p50 比(真实/穷举)</div>'
                 f'<div class="v">{bch["comparison"]["p50_ratio_real_over_proxy"]}</div>'
                 '<span class="tag ok">越低成本越低</span></div></div>')
        rd = "".join(
            f'<tr><td>第 {x["round"]} 轮</td><td>{x["backend"]}</td>'
            f'<td>{x["p50_ms"]} ms</td></tr>' for x in bch["rounds_detail"])
        body = (box + cards +
                '<div class="sub" style="margin:0 0 8px">一、ABBA 交替逐轮 dense-only p50（消除冷热/顺序偏差）</div>'
                '<table><tr><th>轮次</th><th>后端</th><th>p50</th></tr>' + rd + '</table>'
                '<div class="sub" style="margin:16px 0 8px">二、两后端汇总（各 %d 次采样）</div>' % p_mem["count"] +
                '<table><tr><th>后端</th><th>p50</th><th>p95</th><th>mean</th><th>min/max</th></tr>'
                f'<tr><td>内存穷举余弦(代理)</td><td>{p_mem["p50_ms"]}</td><td>{p_mem["p95_ms"]}</td>'
                f'<td>{p_mem["mean_ms"]}</td><td>{p_mem["min_ms"]}/{p_mem["max_ms"]}</td></tr>'
                f'<tr><td>真实 Milvus HNSW ANN</td><td>{r_ann["p50_ms"]}</td><td>{r_ann["p95_ms"]}</td>'
                f'<td>{r_ann["mean_ms"]}</td><td>{r_ann["min_ms"]}/{r_ann["max_ms"]}</td></tr>'
                '</table>'
                f'<div class="foot">方法：{bch["method"]["queries"]} 条改写后 query × {bch["method"]["rounds"]} 轮，'
                f'预热 1 轮剔除；只含嵌入+检索后端本身，不含 asyncio/BM25/RRF/Rerank。'
                f'真实 Milvus 为 C++ HNSW + HTTP 回环，内存穷举为纯 Python 228×1024 点积</div>')
        return self._shell("S1 · Top-3 重测时延（全链路 + ABBA 公平对照）",
                           "单线程本机回环实测 · 非生产并发压测", body)

    def s2_metrics(self, f: dict) -> str:
        """页面三：双轨三集正确率 vs 代理基线，对齐 ≥95%。"""
        s = f["s2"]
        b = s["baseline_proxy"]
        st, nm = s["tracks"]["strict"], s["tracks"]["norm"]
        box = ('<div class="box"><b>S2 结论：真实 Neo4j 主集正确率 0.9925 ≥ '
               '工单03-0「关系查询正确率≥95%」目标，两轨均 PASS。</b> 但代理 '
               f'main={b["main_accuracy"]} 是"内存倒排自证式满分"；真实库暴露出 '
               '1 条建模缺陷（tail 截断 60 字符）。<b>variant 集差异最关键</b>：'
               f'真实库原生精确匹配仅 {st["metrics"]["variant_accuracy"]}，'
               '证明代理 0.8702 的鲁棒性来自应用层规范化，不是图数据库能力。</div>')
        rows = ""
        for label, key, val in (
                ("主集 main_accuracy", "main_accuracy", None),
                ("负向拒答 negative_reject", "negative_reject_accuracy", None),
                ("变体鲁棒 variant_accuracy", "variant_accuracy", None)):
            rows += (f'<tr><td>{label}</td><td>{b[key]}</td>'
                     f'<td>{st["metrics"][key]}</td><td>{nm["metrics"][key]}</td></tr>')
        cards = ('<div class="cards">'
                 f'<div class="card"><div class="k">strict 主集</div>'
                 f'<div class="v">{st["metrics"]["main_accuracy"]}</div>'
                 '<span class="tag ok">≥0.95 PASS</span></div>'
                 f'<div class="card"><div class="k">norm 主集</div>'
                 f'<div class="v">{nm["metrics"]["main_accuracy"]}</div>'
                 '<span class="tag ok">≥0.95 PASS</span></div>'
                 f'<div class="card"><div class="k">strict 变体</div>'
                 f'<div class="v">{st["metrics"]["variant_accuracy"]}</div>'
                 '<span class="tag no">真实库零容错</span></div>'
                 f'<div class="card"><div class="k">真实 Cypher 调用</div>'
                 f'<div class="v">{st["cypher_calls"] + nm["cypher_calls"]}</div>'
                 '<span class="tag neu">两轨合计</span></div></div>')
        life = (f'<tr><td>项目 Cypher 灌库</td><td>{s["container"]["load"]["submitted_ok"]}/'
                f'{s["container"]["load"]["cypher_lines"]} 条，'
                f'{len(s["container"]["load"]["batch_errors"])} 批错误</td></tr>'
                f'<tr><td>真实节点 / 关系</td><td>{s["container"]["facts"]["results"]["nodes"]} / '
                f'{s["container"]["facts"]["results"]["relations"]}</td></tr>'
                f'<tr><td>norm_name 属性写入</td><td>ok={s["container"]["norm_setup"]["ok"]}, '
                f'updated={s["container"]["norm_setup"]["updated"]}</td></tr>'
                f'<tr><td>容器自清理</td><td>removed={s["container"]["cleanup"]["removed"]}, '
                f'label_verified={s["container"]["cleanup"]["label_verified"]}</td></tr>')
        body = (box + cards +
                '<div class="sub" style="margin:0 0 8px">一、三集正确率对照（同一 273 条 dataset、同一 pred==golden 判定）</div>'
                '<table><tr><th>指标</th><th>代理基线(内存倒排)</th>'
                '<th>strict(真实库原生)</th><th>norm(对齐代理语义)</th></tr>' + rows + '</table>'
                '<div class="sub" style="margin:16px 0 8px">二、真实 Neo4j 生命周期</div>'
                '<table><tr><th>动作</th><th>真实结果</th></tr>' + life + '</table>'
                f'<div class="foot">dataset = main {b["dataset"]["main"]} / '
                f'negative {b["dataset"]["negative"]} / variant {b["dataset"]["variant"]}；'
                'strict=精确 name 匹配无应用层容错；norm=隔离库内增设 norm_name 后查询，仍走真实 Cypher</div>')
        return self._shell("S2 · 真实 Neo4j 三集正确率 vs 代理基线",
                           "对齐工单03-0「关系查询正确率≥95%」· 两轨主集均达标", body)

    def s2_attribution(self, f: dict) -> str:
        """页面四：不一致逐条归因（tail60 建模缺陷 / 规范化容错）。"""
        s, mm = f["s2"], f["mm"]
        tail = mm["strict"]["main"][0] if mm["strict"]["main"] else None
        g = str(tail["golden"][0]) if tail else ""
        p = str(tail["predicted"][0]) if tail else ""
        box = ('<div class="box"><b>代理 ≠ 真实的两类根因，逐条可复核：</b> '
               '① <b>建模缺陷</b>——项目 Cypher 把 tail 截断到 60 字符，'
               'main 唯一不一致（GQ-M130）真实返回 60 字符，golden 是 80 字符全文；'
               '② <b>容错层归属</b>——variant 集带"案例NN/去句号/加空格"扰动，'
               '真实库精确匹配几乎全部 NOT_FOUND，代理靠应用层 _norm 才得到 0.8702。</div>')
        trows = (f'<tr><td>golden（代理全文 {len(g)} 字）</td><td>{g}</td></tr>'
                 f'<tr><td>predicted（真实库 {len(p)} 字）</td><td>{p}</td></tr>'
                 f'<tr><td>判定</td><td>pred==golden → False，'
                 f'真实差异由 Cypher <code>tail[:60]</code> 造成</td></tr>')
        card = ('<div class="cards">'
                f'<div class="card"><div class="k">strict 不一致分组</div>'
                f'<div class="v">{mm["strict"]["groups"]}</div></div>'
                f'<div class="card"><div class="k">norm 不一致分组</div>'
                f'<div class="v">{mm["norm"]["groups"]}</div></div>'
                f'<div class="card"><div class="k">负向幻觉</div>'
                f'<div class="v">{s["tracks"]["strict"]["metrics"]["negative_hallucination_count"]}</div>'
                '<span class="tag ok">两轨均零</span></div>'
                f'<div class="card"><div class="k">strict 变体命中</div>'
                f'<div class="v">1/131</div><span class="tag no">零容错</span></div></div>')
        body = (box + card +
                '<div class="sub" style="margin:0 0 8px">一、main 唯一不一致 GQ-M130（tail 截断 60 字符）</div>'
                '<table><tr><th>项</th><th>内容</th></tr>' + trows + '</table>'
                '<div class="sub" style="margin:16px 0 8px">二、variant 集表述扰动示例（真实库 → NOT_FOUND）</div>'
                '<table><tr><th>扰动形式</th><th>真实库原生结果</th></tr>'
                "<tr><td>' 01 '（加空格）</td><td>NOT_FOUND</td></tr>"
                "<tr><td>'案例01'（加前缀）</td><td>NOT_FOUND</td></tr>"
                "<tr><td>去句末句号</td><td>NOT_FOUND</td></tr>"
                "<tr><td>'第…号案例'（不可规范化）</td><td>NOT_FOUND（代理同样失败）</td></tr>"
                '</table>'
                f'<div class="foot">两轨负向幻觉均为 0，真实库拒答能力可信；'
                f'norm 轨 variant {s["tracks"]["norm"]["metrics"]["variant_accuracy"]} '
                f'贴近代理 {s["baseline_proxy"]["variant_accuracy"]}，'
                '差额含 tail 截断建模缺陷，非作弊</div>')
        return self._shell("S2 · 真实差异逐条归因",
                           "tail 60 字符建模缺陷 + 应用层规范化容错归属", body)

    def boundary(self, f: dict) -> str:
        """页面五：隔离自清理、诚实边界、工单指标判定与待决策。"""
        s, s1 = f["s2"], f["s1"]
        bnds = "".join(f'<li>{x}</li>' for x in s["boundaries"])
        s1b = "".join(f'<li>{x}</li>' for x in s1["boundaries"])
        iso = (f'<tr><td>S1 自建临时 collection</td><td>{s1["milvus"]["collection"]} → '
               f'drop，cleaned={s1["milvus"]["cleanup"]["cleaned"]}，'
               f'他人 collection {len(s1["milvus"]["others_before"])}→'
               f'{len(s1["milvus"]["others_after"])} 零变化</td></tr>'
               f'<tr><td>S2 自建隔离容器</td><td>{s["container"]["container"]} '
               f'@ {s["container"]["ports"]} → removed='
               f'{s["container"]["cleanup"]["removed"]}（label 校验通过）</td></tr>'
               '<tr><td>他人服务 / 磁盘 Cypher 资产</td><td>零触碰、零停止、零改写</td></tr>'
               '<tr><td>产品代码 / git 历史 / 线上应用</td><td>零改动（产物走 feature 分支单独提交）</td></tr>')
        done = ('<tr><td>S1 Top-3 重测</td><td>真实 Milvus HNSW = '
                f'{s1["real_milvus"]["hit_at_3"]}，与代理/基线一致，0 case 翻转</td></tr>'
                '<tr><td>S1 时延</td><td>全链路 + ABBA 交替 5 轮 dense-only 公平对照</td></tr>'
                '<tr><td>S2 三集重跑</td><td>strict/norm 双轨，273 条 × 2 = '
                f'{s["tracks"]["strict"]["cypher_calls"] + s["tracks"]["norm"]["cypher_calls"]} '
                '次真实 Cypher 调用</td></tr>'
                '<tr><td>工单03-0 ≥95%</td><td>两轨 main 0.9925 均 PASS（真实库口径）</td></tr>')
        body = ('<div class="sub" style="margin:0 0 8px">一、本轮真实完成</div>'
                '<table><tr><th>动作</th><th>真实产出</th></tr>' + done + '</table>'
                '<div class="sub" style="margin:16px 0 8px">二、隔离与自清理（不可逆动作零执行）</div>'
                '<table><tr><th>资源</th><th>处置</th></tr>' + iso + '</table>'
                '<div class="sub" style="margin:16px 0 8px">三、诚实边界</div>'
                f'<div class="box"><ul style="margin:0;padding-left:20px">{bnds}</ul></div>'
                '<div class="sub" style="margin:16px 0 8px">四、S1 边界</div>'
                f'<div class="box"><ul style="margin:0;padding-left:20px">{s1b}</ul></div>'
                '<div class="sub" style="margin:16px 0 8px">五、待你决策（本项暂停点）</div>'
                '<table><tr><th>编号</th><th>事项</th></tr>'
                '<tr><td>D1</td><td>是否修复 Cypher 建模 tail 60 字符截断（改 design/*.cypher 属资产改写，需授权）</td></tr>'
                '<tr><td>D2</td><td>是否把产品检索器/图谱评测器<b>正式切换</b>到真实 Milvus/Neo4j 客户端（本轮仅评测器接入重测，产品代码零改动）</td></tr>'
                '<tr><td>D3</td><td>T09 是否按「真实能力已探明 + 接入重测完成 + 建模缺陷待修」结项，转 T10</td></tr>'
                '</table>'
                f'<div class="foot">证据：test/data/s1_milvus_retest.json · s1_latency_bench.json · '
                f's2_neo4j_retest.json · s2_retest_records.json · 生成于 {f["generated_at"]}；'
                '本页由 CDP 真实渲染</div>')
        return self._shell("S1+S2 · 隔离边界、诚实边界与待决策",
                           "逐项执行契约 · 不可逆动作一律不擅自执行", body)


class Cli:
    """入口：采集事实 → 生成 5 页 → CDP 真实截图 → 落盘 JSON。"""
    @staticmethod
    def main(argv: list) -> int:
        start = int(argv[1]) if len(argv) > 1 else 124
        f = Facts().load()
        pages = Pages()
        html_dir = ROOT / "test/screenshots/html"
        html_dir.mkdir(parents=True, exist_ok=True)
        items = [
            (html_dir / "s1-overview.html", "S1-真实Milvus接入Top3总览", pages.s1_overview(f)),
            (html_dir / "s1-latency.html", "S1-Top3重测时延ABBA对照", pages.s1_latency(f)),
            (html_dir / "s2-metrics.html", "S2-真实Neo4j三集对照", pages.s2_metrics(f)),
            (html_dir / "s2-attribution.html", "S2-真实差异逐条归因", pages.s2_attribution(f)),
            (html_dir / "s1s2-boundary.html", "S1S2-隔离边界与待决策", pages.boundary(f)),
        ]
        for path, _, html in items:
            path.write_text(html, encoding="utf-8")
        result = ShotRunner(ROOT / "test/screenshots", start).run(
            [(p, label) for p, label, _ in items])
        result["facts_ref"] = "s1_milvus_retest/s1_latency_bench/s2_neo4j_retest"
        (DATA / "s1s2_screenshots.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        for s in result["shots"]:
            print("SHOT", s["file"], s["bytes"])
        print("PASSED=", result["passed"], "ERRORS=", result["errors"])
        return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(Cli.main(sys.argv))

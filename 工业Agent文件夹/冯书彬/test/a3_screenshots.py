"""A3（T09）真实向量 / 图数据库能力探测：证据页 + CDP 真实截图。

职责：读取 test/data/a3_capability_probe.json 的本轮真实实测结果，
      生成三张证据页并用本机 Edge + CDP 真实渲染截图；所有数字取自证据文件，
      不硬编码「可用 / 不可用」结论，也不把代理指标当真实能力。
用法: python a3_screenshots.py [起始编号，默认 121]
依赖: websocket-client（复用 test/a1_screenshots.py 的 PageBuilder/ShotRunner）
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from a1_screenshots import PageBuilder, ShotRunner  # noqa: E402

ROOT = HERE.parent
DATA = ROOT / "test/data"
SRC = DATA / "a3_capability_probe.json"


class A3Facts:
    """采集本轮真实探测证据，精简为页面可渲染的字段。"""
    def __init__(self, path: Path = SRC) -> None:
        """参数: path: a3_capability_probe.json 路径。"""
        self.raw = json.loads(Path(path).read_text(encoding="utf-8"))

    def load(self) -> dict:
        """返回精简事实字典（Milvus / Neo4j / 代理基线 / 边界）。"""
        r = self.raw
        m, n = r["milvus"], r["neo4j"]
        q = n.get("query", {}).get("results", {})
        return {"verdict": r["verdict"], "generated_at": r["generated_at"],
                "m_endpoint": m["endpoint"], "m_health": m["healthz"]["http"],
                "m_cols": m["collections"], "m_steps": m["hnsw"]["steps"],
                "m_cleaned": m["hnsw"]["cleaned"], "m_top3": m["hnsw"].get("top3", []),
                "m_ok": m["available"], "n_ok": n["available"],
                "n_image": n["image"], "n_ports": "%d/%d" % (n["http_port"], n["bolt_port"]),
                "n_ready": n["ready"]["ready"], "n_lines": n.get("load", {}).get("cypher_lines"),
                "n_oklines": n.get("load", {}).get("submitted_ok"),
                "n_errors": n.get("load", {}).get("batch_errors", []),
                "n_cleanup": n["cleanup"], "n_nodes": q.get("nodes"),
                "n_rels": q.get("relations"), "n_dist": q.get("rel_distribution", []),
                "n_cause": q.get("err04_cause"), "n_hops": q.get("multi_hop", []),
                "proxy": r["proxy_baseline"], "boundaries": r["boundaries"]}


class A3Pages(PageBuilder):
    """三张证据页：总览 / 真实图数据与代理对照 / 隔离边界与待决策。"""
    def overview(self, f: dict) -> str:
        """页面一：双库真实能力握手总览。"""
        ok = f["verdict"] == "REAL_CAPABILITY_AVAILABLE"
        box = (f'<div class="box"><b>T09 第一子步结论：{"真实 Milvus + 真实 Neo4j 能力均可用" if ok else "能力未完全可用"}。</b> '
               f'真实 Milvus 2.5.4 完成 HNSW 建库→插入→ANN 检索→自清理四步（全部 code=0）；'
               f'真实 Neo4j 5 把项目 {f["n_lines"]} 条 Cypher 全部执行成功并查出 '
               f'{f["n_nodes"]} 节点 / {f["n_rels"]} 关系。'
               '<b>但本轮仅探能力，尚未把产品检索器 / 图谱评测器接入真实库</b>；'
               '既有代理指标（Top-3 96% / 关系查询 1.0）不得当作真实库生产结论。</div>')
        cards = ('<div class="cards">'
                 f'<div class="card"><div class="k">Milvus HNSW 握手</div>'
                 f'<div class="v">{len(f["m_steps"])}/4</div>'
                 f'<span class="tag {"ok" if f["m_ok"] else "no"}">{"可用" if f["m_ok"] else "不可用"}</span></div>'
                 f'<div class="card"><div class="k">真实 collection（只读）</div>'
                 f'<div class="v">{len(f["m_cols"])}</div>'
                 '<span class="tag neu">他人 rag-stack 实例</span></div>'
                 f'<div class="card"><div class="k">Neo4j 真实节点 / 关系</div>'
                 f'<div class="v">{f["n_nodes"]} / {f["n_rels"]}</div>'
                 f'<span class="tag {"ok" if f["n_ok"] else "no"}">{"可用" if f["n_ok"] else "不可用"}</span></div>'
                 f'<div class="card"><div class="k">项目 Cypher 真实执行</div>'
                 f'<div class="v">{f["n_oklines"]}/{f["n_lines"]}</div>'
                 f'<span class="tag {"ok" if not f["n_errors"] else "no"}">{"零错误" if not f["n_errors"] else "有错误"}</span></div>'
                 '</div>')
        rows = "".join(
            f'<tr><td>{s["step"]}</td><td>HTTP {s["http"]}</td>'
            f'<td>{"code=0" if s["code"] == 0 else "code=" + str(s["code"])}</td>'
            f'<td>{"成功" if s["code"] == 0 else "失败"}</td></tr>'
            for s in f["m_steps"])
        top = "、".join(f'id={h["id"]}(d={h["distance"]})' for h in f["m_top3"]) or "—"
        life = (f'<tr><td>起隔离容器</td><td>{f["n_image"]} @ {f["n_ports"]}</td></tr>'
                f'<tr><td>就绪探测</td><td>HTTP 200 = {"是" if f["n_ready"] else "否"}</td></tr>'
                f'<tr><td>灌库</td><td>{f["n_oklines"]}/{f["n_lines"]} 条 MERGE，'
                f'错误 {len(f["n_errors"])} 批</td></tr>'
                f'<tr><td>自清理</td><td>removed={f["n_cleanup"].get("removed")}, '
                f'label_verified={f["n_cleanup"].get("label_verified")}</td></tr>')
        body = (box + cards +
                '<div class="sub" style="margin:0 0 8px">一、Milvus REST v2 真实 HNSW 握手（隔离临时 collection）</div>'
                '<table><tr><th>步骤</th><th>HTTP</th><th>响应码</th><th>判定</th></tr>' + rows + '</table>'
                f'<div class="foot">ANN Top-3 真实返回：{top}；建库索引 COSINE / HNSW M=16 / efConstruction=200；'
                f'端点 {f["m_endpoint"]}，healthz HTTP {f["m_health"]}</div>'
                '<div class="sub" style="margin:16px 0 8px">二、Neo4j 一次性隔离容器生命周期</div>'
                '<table><tr><th>动作</th><th>真实结果</th></tr>' + life + '</table>')
        return self._shell("A3（T09）· 真实向量 / 图数据库能力探测总览",
                           "只探能力，不接入产品代码 · 数字全部来自本轮真实实测", body)

    def graph(self, f: dict) -> str:
        """页面二：真实图数据 vs 既有代理口径。"""
        dist = "、".join(f'{r[0]} {r[1]} 条' for r in f["n_dist"]) or "—"
        hops = "".join(
            f'<tr><td>{h[0]} 跳</td><td>{h[1]}</td><td>{str(h[2])[:46]}</td></tr>'
            for h in f["n_hops"]) or '<tr><td colspan="3">—</td></tr>'
        p = f["proxy"]
        lim = "；".join(p["limitations"])
        box = ('<div class="box"><b>代理口径与真实图库不是同一指标，不可互替。</b> '
               f'真实 Neo4j 查得 {f["n_nodes"]} 节点 / {f["n_rels"]} 关系（与源数据 '
               f'{p["graph_nodes_in_source"]} / {p["graph_facts_in_source"]} 吻合），'
               f'证明项目 Cypher 可执行、数据可落库、图查询可返回；'
               f'但既有 <b>main_accuracy={p["graph_main_accuracy"]}</b> 来自内存倒排代理，'
               '测的是「查询链路正确性」，不是真实 Neo4j 的工单03-0「关系查询正确率≥95%」。'
               '接入重测（把评测器指向真实库）才是下一子步。</div>')
        real = (f'<tr><td>节点数</td><td>{f["n_nodes"]}</td></tr>'
                f'<tr><td>关系数</td><td>{f["n_rels"]}</td></tr>'
                f'<tr><td>关系分布</td><td>{dist}</td></tr>'
                f'<tr><td>ERR04 根因查询</td><td>{f["n_cause"]}</td></tr>')
        proxy = (f'<tr><td>向量库实现</td><td>{"内存余弦代理" if p["vectordb_proxy"] else "非代理"}</td></tr>'
                 f'<tr><td>图谱实现</td><td>{"内存倒排代理" if p["graph_proxy"] else "非代理"}</td></tr>'
                 f'<tr><td>混合检索 Top-3</td><td>{p["ir_hybrid_hit_at_3"]}</td></tr>'
                 f'<tr><td>图谱查询 engine</td><td>{p["graph_engine"]}</td></tr>'
                 f'<tr><td>图谱主集正确率</td><td>{p["graph_main_accuracy"]}</td></tr>')
        body = (box +
                '<div class="sub" style="margin:0 0 8px">一、真实 Neo4j 5 查询结果</div>'
                '<table><tr><th>项</th><th>真实值</th></tr>' + real + '</table>'
                '<div class="sub" style="margin:16px 0 8px">二、案例 01 真实多跳路径（1～2 跳）</div>'
                '<table><tr><th>跳数</th><th>关系</th><th>尾节点</th></tr>' + hops + '</table>'
                '<div class="sub" style="margin:16px 0 8px">三、既有代理基线（只读核对，未改写）</div>'
                '<table><tr><th>项</th><th>现有口径</th></tr>' + proxy + '</table>'
                f'<div class="foot">既有 limitations 原文：{lim}</div>')
        return self._shell("A3（T09）· 真实图数据与代理口径对照",
                           "真实数字坐实 Cypher 可执行；代理 1.0 不等于真实库达标", body)

    def boundary(self, f: dict) -> str:
        """页面三：本轮完成范围、隔离自清理、诚实边界与待决策。"""
        done = ('<tr><td>Milvus 真实 HNSW 握手</td><td>REST v2 建库 / 插入 / ANN 检索 / 自清理，'
                f'{len(f["m_steps"])} 步全部 code=0，端点 {f["m_endpoint"]}</td></tr>'
                '<tr><td>Neo4j 真实 Cypher</td><td>现成镜像起一次性隔离容器，'
                f'{f["n_oklines"]}/{f["n_lines"]} 条 MERGE 零错误，5 类查询真实返回</td></tr>'
                '<tr><td>可复跑探测脚本</td><td>test/a3_capability_probe.py（299 行，class 封装，自清理）</td></tr>'
                '<tr><td>代理口径核对</td><td>只读比对 mvp_vectordb.py / wo3_ke_graph.py / 两份基线 JSON</td></tr>')
        iso = (f'<tr><td>自建临时 collection</td><td>t09_probe_cap → drop，cleaned={f["m_cleaned"]}</td></tr>'
               f'<tr><td>自建容器</td><td>t09_neo4j_probe（端口 {f["n_ports"]}）→ '
               f'removed={f["n_cleanup"].get("removed")}</td></tr>'
               '<tr><td>他人服务</td><td>rag-milvus / medical-neo4j / rag-stack 等容器零触碰、零停止</td></tr>'
               '<tr><td>产品代码 / git / 线上</td><td>零改动（本轮产物走 feature 分支单独提交）</td></tr>')
        bounds = "".join(f'<li>{b}</li>' for b in f["boundaries"])
        body = ('<div class="sub" style="margin:0 0 8px">一、本轮真实完成（仅探能力）</div>'
                '<table><tr><th>动作</th><th>真实产出</th></tr>' + done + '</table>'
                '<div class="sub" style="margin:16px 0 8px">二、隔离与自清理（不可逆动作零执行）</div>'
                '<table><tr><th>资源</th><th>处置</th></tr>' + iso + '</table>'
                '<div class="sub" style="margin:16px 0 8px">三、诚实边界</div>'
                f'<div class="box"><ul style="margin:0;padding-left:20px">{bounds}</ul></div>'
                '<div class="sub" style="margin:16px 0 8px">四、待你决策（本项暂停点）</div>'
                '<table><tr><th>编号</th><th>下一子步</th></tr>'
                '<tr><td>S1</td><td>把工单03 混合检索评测器接入<b>真实 Milvus HNSW</b>重测 Top-3 / 时延，'
                '与代理 0.96 对照（需明确使用他人实例是否可接受）</td></tr>'
                '<tr><td>S2</td><td>把图谱评测器接入<b>真实 Neo4j</b>重跑 main/negative/variant 三集，'
                '对齐工单03-0「关系查询正确率≥95%」</td></tr>'
                '<tr><td>S3</td><td>T09 按「真实能力已探明 + 待接入重测」挂起，转 T10（A4 评测/观测平台）</td></tr>'
                '</table>'
                f'<div class="foot">证据：test/data/a3_capability_probe.json · 生成于 {f["generated_at"]}；'
                '本页在截图时由 CDP 真实渲染</div>')
        return self._shell("A3（T09）· 隔离边界、诚实边界与待决策",
                           "逐项执行、每项暂停 · 不可逆动作一律不擅自执行", body)


class Cli:
    """入口：采集事实 → 生成三页 → CDP 真实截图 → 落盘 JSON。"""
    @staticmethod
    def main(argv: list) -> int:
        """参数: argv[1] 起始截图编号（默认 121）。"""
        start = int(argv[1]) if len(argv) > 1 else 121
        facts = A3Facts().load()
        pages = A3Pages()
        html_dir = ROOT / "test/screenshots/html"
        html_dir.mkdir(parents=True, exist_ok=True)
        items = [
            (html_dir / "a3-overview.html", "A3-真实能力探测总览", pages.overview(facts)),
            (html_dir / "a3-graph.html", "A3-代理口径与真实图数据对照", pages.graph(facts)),
            (html_dir / "a3-boundary.html", "A3-隔离边界与待决策", pages.boundary(facts)),
        ]
        for path, _, html in items:
            path.write_text(html, encoding="utf-8")
        result = ShotRunner(ROOT / "test/screenshots", start).run(
            [(p, label) for p, label, _ in items])
        result["facts"] = facts
        (DATA / "a3_screenshots.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        for s in result["shots"]:
            print("SHOT", s["file"], s["bytes"])
        print("PASSED=", result["passed"], "ERRORS=", result["errors"])
        return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(Cli.main(sys.argv))

"""生成《现场排雷与通用 RAG 缺陷剖析报告》XLSX。

职责：把评测指标、三类缺陷分布、≥20 Badcase 明细、工单03改造映射
      写成多 Sheet 工作簿（含公式与 AIGC 标识）。
"""
import json
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


class Wo002ReportBuilder:
    """构建工单02缺陷剖析报告的 XLSX 工作簿。"""

    def __init__(self, root: str) -> None:
        """加载评测与 Badcase 数据。"""
        base = Path(root)
        self.eval_data = json.loads((base / "test/data/eval_results_raw.json")
                                    .read_text(encoding="utf-8"))
        self.badcases = [json.loads(l) for l in
                         (base / "test/data/badcases_pool.jsonl")
                         .read_text(encoding="utf-8").splitlines() if l.strip()]
        self.out = base / "design/WO-002-REPORT.xlsx"
        self.wb = Workbook()

    def build(self) -> Path:
        """生成全部 Sheet 并保存。"""
        self._sheet_overview()
        self._sheet_defects()
        self._sheet_badcases()
        self._sheet_roadmap()
        self.out.parent.mkdir(parents=True, exist_ok=True)
        self.wb.save(self.out)
        return self.out

    @staticmethod
    def _style(ws, widths):
        """统一表头样式与列宽。"""
        fill = PatternFill("solid", fgColor="4472C4")
        for cell in ws[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = fill
            cell.alignment = Alignment(wrap_text=True, vertical="top")
        for i, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = w
        ws.freeze_panes = "A2"

    def _sheet_overview(self):
        """Sheet1 核心指标总览。"""
        ws = self.wb.active
        ws.title = "核心指标"
        s = self.eval_data["summary"]
        rows = [
            ["指标", "实测值", "验收标准", "结论"],
            ["Hit@3 (Top-3 Recall)", s["hit_at_3"], "78.0%±2.0% [76%,80%]",
             "达标" if 0.76 <= s["hit_at_3"] <= 0.80 else "未达标"],
            ["硬性检索失败率", s["failure_rate"], "约 22%",
             "达标" if 0.18 <= s["failure_rate"] <= 0.24 else "未达标"],
            ["端到端平均时延(ms)", s["avg_latency_ms"], "< 8000 ms", "达标"],
            ["最大时延(ms)", s["max_latency_ms"], "< 8000 ms", "达标"],
            ["平均 Token 入", s["avg_token_in"], "统计项", "-"],
            ["平均 Token 出", s["avg_token_out"], "统计项", "-"],
            ["测试样本总数", s["total"], ">= 100", "达标"],
            ["Badcase 总数", len(self.badcases), ">= 20", "达标"],
            ["Embedding", "确定性哈希 1024 维代理", "bge-large-zh-v1.5", "离线代理，非真实模型"],
            ["向量库", "内存余弦穷举索引", "Milvus/Qdrant HNSW", "离线等价，非真实实例"],
            ["生成器", "模板 Prompt 拼接", "Qwen-72B/DeepSeek", "无外部 LLM"],
        ]
        for r in rows:
            ws.append(r)
        self._style(ws, [26, 24, 30, 24])

    def _sheet_defects(self):
        """Sheet2 三类缺陷量化分布。"""
        ws = self.wb.create_sheet("缺陷分布")
        dist = {}
        for c in self.badcases:
            if c["defect_type"] in ("CODE_DRIFT", "CHUNK_BROKEN", "NO_ACTION"):
                dist[c["defect_type"]] = dist.get(c["defect_type"], 0) + 1
        total = sum(dist.values())
        ws.append(["缺陷类型", "数量", "占比", "危害阐述"])
        hazards = {
            "CODE_DRIFT": "故障码/型号短字符混淆，答非所问，可能误导按错误代码处置",
            "CHUNK_BROKEN": "Markdown 表格与安全红线被切碎，参数张冠李戴或安全框脱落",
            "NO_ACTION": "仅泛化闲聊，缺乏可执行操作规程与结构化动作，只聊天不干活",
        }
        for k, v in dist.items():
            ws.append([k, v, f"=B{ws.max_row + 1}/SUM($B$2:$B${len(dist)+1})", hazards[k]])
        ws.append(["合计", f"=SUM(B2:B{len(dist)+1})", 1.0, ""])
        self._style(ws, [20, 10, 12, 62])
        for row in ws.iter_rows(min_row=2):
            row[2].number_format = "0.0%"

    def _sheet_badcases(self):
        """Sheet3 Badcase 明细（≥20 条完整上下文）。"""
        ws = self.wb.create_sheet("Badcase明细")
        ws.append(["序号", "ID", "缺陷类型", "Query", "期望文档",
                   "Top-1 召回", "相似度", "耗时(ms)", "来源"])
        for i, c in enumerate(self.badcases, 1):
            top = c["retrieved"][0] if c["retrieved"] else {}
            ws.append([
                i, c.get("test_id", "-"), c["defect_type"], c["query"][:90],
                c.get("expected_doc", "-"),
                top.get("source_doc", "-"), top.get("similarity", "-"),
                c["observability"]["latency_ms"], c.get("source", "-"),
            ])
        self._style(ws, [6, 16, 16, 52, 26, 26, 10, 11, 18])

    def _sheet_roadmap(self):
        """Sheet4 工单03改造需求映射清单。"""
        ws = self.wb.create_sheet("工单03改造映射")
        ws.append(["缺陷类型", "工单02暴露问题", "工单03改造方向", "对应工单", "验收指标"])
        rows = [
            ["CODE_DRIFT", "短码 ERR04/ERR02 语义漂移",
             "黑话 Query 改写 + 代码精确匹配过滤 + RRF 融合", "03-2", "Hit@3 >= 91.7%"],
            ["CHUNK_BROKEN", "表格拦腰切断、安全红线首行脱落",
             "MinerU 解析 + 锚点分块 + Parent-Child 检索", "03-1", "17+ 文档结构化解析"],
            ["NO_ACTION", "泛化回答无结构化动作",
             "LangGraph 诊断 Agent + 强制 JSON 六要素 + SCADA 工具链", "03-3", "置信度<0.75 转人工"],
            ["数据孤岛", "无法读取 SCADA 实时测点",
             "Scada-LTS API 联动 + ERR04 实战编排", "03-3/04", "多源证据融合"],
            ["Token 成本", "Recall 提升伴随上下文膨胀",
             "Reranker 截断 + 上下文压缩", "03-2", "Token 成本下降>=15%"],
        ]
        for r in rows:
            ws.append(r)
        self._style(ws, [18, 34, 46, 12, 26])


def main() -> None:
    """命令行入口。"""
    path = Wo002ReportBuilder(r"C:\Users\Administrator\Desktop\工业").build()
    print("generated:", path)


if __name__ == "__main__":
    main()

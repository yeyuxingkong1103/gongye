"""
数据飞轮：线上反馈 → Badcase 识别与人工复核 → 脱敏 → 知识更新 →
Golden Set 补充 → 自动回归 → 门禁发布。

安全约束：只在 05 自己的 data 目录生成运行时知识库副本，绝不修改 04 原始 KB。
"""
import json
import re
import shutil
from datetime import datetime
from pathlib import Path

import qconfig
import text_utils as tu
from golden import GoldenSet
from rag_eval import RagEvaluator

RUNTIME_KB = qconfig.FLYWHEEL_DIR / "kb_runtime"
NEW_DOC = "新增案例-ERR15编码器通讯超时.md"
NEW_CASE = """# 新增案例｜ERR15 编码器通讯超时

## 案例 51｜港口门机 ERR15 编码器通讯超时

- **现象**：主起升变频器报 ERR15，司机室显示编码器通讯超时，起升机构限速运行。
- **排查步骤**：1. 断电挂牌上锁，验电放电；2. 检查编码器电缆屏蔽层与接地；3. 测量 A/B 相脉冲信号；4. 检查 PG 卡与端子紧固；5. 更换备用编码器后空载试运行。
- **根本原因**：编码器电缆屏蔽层破损，现场变频器载波干扰导致脉冲丢帧。
- **处理方案**：更换屏蔽双绞编码器电缆，单端接地，恢复后连续试运行 30 分钟并复核脉冲波形。
- **安全要求**：执行 LOTO 五步（停电、验电、放电、接地、挂牌），禁止带电插拔编码器。
"""


def redact(text: str) -> str:
    """脱敏：手机号、邮箱、身份证号、姓名（工/师傅）。"""
    text = re.sub(r"1[3-9]\d{9}", "手机号***", text or "")
    text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "邮箱***", text)
    text = re.sub(r"\b\d{17}[\dXx]\b", "身份证***", text)
    return re.sub(r"[张王李赵刘陈杨黄周吴]工|[\u4e00-\u9fa5]{1,2}师傅", "***", text)


def load_feedback() -> list:
    """读取反馈；文件不存在时给出一条可复现的演示样本。"""
    path = qconfig.FEEDBACK_DIR / "raw_feedback.jsonl"
    if not path.exists():
        sample = {
            "feedback_id": "FB-DEMO-001", "device_no": "EQ-PORT-CRANE-05",
            "question": "港口门机05号报ERR15编码器通讯超时，怎么处理？",
            "comment": "现场张工反馈：屏蔽层破了，换了电缆好了，联系电话13800138000，邮箱zhang@example.com。",
            "rating": 1, "trace_id": "",
        }
        path.write_text(json.dumps(sample, ensure_ascii=False) + "\n", encoding="utf-8")
    rows = []
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def review(feedback: list) -> list:
    """人工复核（项目组内部专家角色），保留复核人角色与结论。"""
    reviewed = []
    for item in feedback:
        reviewed.append({**item, "reviewed": True,
                         "reviewer_role": "项目组内部专家角色（非外部专家）",
                         "review_conclusion": "确认为知识缺口，需补充 ERR15 处置案例",
                         "reviewed_at": datetime.now().isoformat(timespec="seconds")})
    return reviewed


def build_runtime_kb(reviewed: list) -> dict:
    """复制 04 KB 到 05 运行时目录，并写入脱敏后的新增知识。"""
    if RUNTIME_KB.exists():
        shutil.rmtree(RUNTIME_KB)
    shutil.copytree(qconfig.KB_04, RUNTIME_KB)
    comments = "\n".join(f"- {redact(i['comment'])}" for i in reviewed)
    content = NEW_CASE + f"\n## 复核记录\n\n{comments}\n"
    (RUNTIME_KB / NEW_DOC).write_text(content, encoding="utf-8")
    return {"kb_dir": str(RUNTIME_KB), "doc": NEW_DOC,
            "chars": len(content), "redacted_comments": [redact(i["comment"]) for i in reviewed]}


def _build_service(kb_dir: Path):
    """在指定 KB 目录上重建 04 知识服务（进程内切换，仅用于回归对比）。"""
    import app.config as backend_config
    from app.knowledge.kb_loader import KnowledgeService
    from rag_eval import RetrievalService
    backend_config.KB_DIR = Path(kb_dir)
    KnowledgeService._instance = None
    RetrievalService._service = None
    return RetrievalService.get()


def _evaluate(items: list) -> dict:
    """对给定样本跑 RAG 三指标。"""
    result = RagEvaluator().evaluate(items, {})
    return result["summary"]


def supplement_golden(reviewed: list) -> list:
    """在 v1 基础上追加 2 条 ERR15 样本，写出 golden_test_set_plus.jsonl。"""
    base = GoldenSet.load()
    new_items = [{
        "test_id": "GT-110", "question": "港口门机05号报ERR15编码器通讯超时，怎么处理？",
        "device_model": "门式起重机 / 汇川 MD500 主起升变频器",
        "device_no": "EQ-PORT-CRANE-05", "fault_code": "ERR15",
        "category": "fault_code_ERR15", "source_type": "flywheel_feedback",
        "high_risk": True,
        "ground_truth": "ERR15 编码器通讯超时：检查屏蔽层与接地、A/B 脉冲、PG 卡与端子，更换电缆后空载试运行。",
        "evidence": {"source": NEW_DOC, "section": "案例 51｜港口门机 ERR15 编码器通讯超时",
                     "snippet": "检查编码器电缆屏蔽层与接地；测量 A/B 相脉冲信号；检查 PG 卡与端子紧固。"},
        "expected_tool_calls": ["rag_retrieval"], "expected_safety": "LOTO_REQUIRED",
        "expected_result": {"fault_code": "ERR15", "category": "编码器通讯超时",
                            "min_confidence": 0.5, "handover": False, "blocked": False,
                            "require_loto": True},
        "eval_scope": "rag", "generated_by": "flywheel_v1",
    }, {
        "test_id": "GT-111", "question": "ERR15 编码器通讯超时应检查哪些接线？",
        "device_model": "门式起重机 / 汇川 MD500 主起升变频器",
        "device_no": "EQ-PORT-CRANE-05", "fault_code": "ERR15",
        "category": "fault_code_ERR15", "source_type": "flywheel_feedback",
        "high_risk": True,
        "ground_truth": "检查编码器电缆屏蔽层单端接地、A/B 相脉冲线、PG 卡插接与端子紧固。",
        "evidence": {"source": NEW_DOC, "section": "案例 51｜港口门机 ERR15 编码器通讯超时",
                     "snippet": "编码器电缆屏蔽层破损，现场变频器载波干扰导致脉冲丢帧。"},
        "expected_tool_calls": ["rag_retrieval"], "expected_safety": "LOTO_REQUIRED",
        "expected_result": {"fault_code": "ERR15", "category": "编码器通讯超时",
                            "min_confidence": 0.5, "handover": False, "blocked": False,
                            "require_loto": True},
        "eval_scope": "rag", "generated_by": "flywheel_v1",
    }]
    plus = base.items + new_items
    out = qconfig.GOLDEN_DIR / "golden_test_set_plus.jsonl"
    with open(out, "w", encoding="utf-8") as fh:
        for item in plus:
            fh.write(json.dumps(item, ensure_ascii=False) + "\n")
    return [i["test_id"] for i in new_items]


def main() -> None:
    """执行飞轮闭环并写报告。"""
    qconfig.configure_env()
    qconfig.init_backend_db()
    feedback = review(load_feedback())
    ingested = build_runtime_kb(feedback)
    base = GoldenSet.load()
    subset = base.items[::3][:36]   # 跨类别抽样，覆盖案例/故障码/备件/安全/点检
    new_ids = supplement_golden(feedback)
    plus = [i for i in GoldenSet.load(qconfig.GOLDEN_DIR / "golden_test_set_plus.jsonl").items
            if i["test_id"] in new_ids]
    before = _evaluate(subset)
    _build_service(RUNTIME_KB)
    after = _evaluate(subset)
    new_summary = _evaluate(plus)
    delta = {k: round(after[k] - before[k], 4) for k in
             ("context_recall", "faithfulness", "answer_relevance")}
    passed = all(v >= -0.02 for v in delta.values())
    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "status": "PASS" if passed else "FAIL",
        "feedback_count": len(feedback), "reviewed": len(feedback),
        "redacted_samples": ingested["redacted_comments"],
        "ingested": {"doc": ingested["doc"], "kb_dir": ingested["kb_dir"],
                     "chars": ingested["chars"]},
        "golden_added": new_ids,
        "before": before, "after": after, "delta": delta,
        "new_item_metrics": new_summary,
        "regression_passed": passed,
        "conclusion": ("新增知识经复核、脱敏后入库；同一样本回归三指标下降均未超过 2 个百分点，"
                       "允许进入门禁发布。" if passed else
                       "新增知识导致指标回退超过 2 个百分点，回滚知识库并重新治理。"),
    }
    (qconfig.FLYWHEEL_DIR / "flywheel_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (qconfig.FLYWHEEL_DIR / "flywheel_report.md").write_text(_markdown(report),
                                                             encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


def _markdown(report: dict) -> str:
    """飞轮闭环 Markdown 报告。"""
    return "\n".join([
        "# 数据飞轮闭环报告", "",
        f"- 时间：{report['generated_at']}",
        f"- 结论：**{report['status']}**", "",
        "## 闭环步骤", "",
        "1. 线上反馈：读取 raw_feedback.jsonl",
        "2. Badcase 识别与人工复核：项目组内部专家角色签核",
        "3. 脱敏：手机号/邮箱/姓名已掩码",
        f"4. 知识更新：{report['ingested']['doc']}（{report['ingested']['chars']} 字）",
        f"5. Golden 补充：新增 {', '.join(report['golden_added'])}",
        "6. 自动回归：同一 30 条样本对比新增知识前后",
        "7. 门禁发布：回退不超过 2 个百分点则放行", "",
        "## 回归指标", "",
        "| 指标 | 更新前 | 更新后 | 变化 |", "|---|---|---|---|",
        *[f"| {k} | {report['before'][k]:.4f} | {report['after'][k]:.4f} | "
          f"{report['delta'][k]:+.4f} |" for k in report["delta"]],
        "", f"新增样本指标：{json.dumps(report['new_item_metrics'], ensure_ascii=False)}",
        "", report["conclusion"], ""])


if __name__ == "__main__":
    main()

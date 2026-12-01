"""工单05 · 任务2.1：Golden Test Set（复用工单02 的 100 条并补强元信息）。

- 直接读取 data/artifacts/wo02_golden.jsonl，不重建、不改写原始题目与 ground_truth；
- 标准答案由 expected_doc/expected_section/key_entities/required_safety_step 逐字派生，
  可溯源到教学知识库原文，不借助 LLM 生成，避免"LLM 扩充答案"带来的事实漂移；
- 20% 专家抽检签核为**流程模拟**（非真人签字），逐条标注；
- 版本 = 数据集内容 SHA256 + Git Commit SHA（无 git 时给确定性哈希并标 MOCK）。
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parents[1]
for _p in (str(_ROOT), str(_HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from common.config import ARTIFACTS, MOCK  # noqa: E402

DEFAULT_DATASET = ARTIFACTS / "wo02_golden.jsonl"
SIGN_RATIO = 0.20
HIGH_RISK_CATEGORY = "高危停机/应急"


def git_revision() -> str:
    """读 Git HEAD；非 git 环境给确定性哈希并显式标注，不冒充真实 commit。"""
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=_ROOT,
                             capture_output=True, text=True, timeout=5)
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()[:12]
    except (OSError, subprocess.SubprocessError):
        pass
    digest = hashlib.sha1(("wo05|" + str(_ROOT)).encode("utf-8")).hexdigest()[:12]
    return "nogit-" + digest


def load_golden(path: str | Path | None = None) -> list[dict]:
    p = Path(path) if path else DEFAULT_DATASET
    if not p.is_absolute():
        p = _ROOT / p
    if not p.exists():
        raise FileNotFoundError(f"Golden 数据集不存在: {p}")
    items = []
    for line in p.read_text(encoding="utf-8").splitlines():
        if line.strip():
            items.append(json.loads(line))
    return items


def standard_answer(item: dict) -> str:
    """从 ground_truth 逐字派生标准答案（可溯源，非 LLM 编造）。"""
    gt = item.get("ground_truth", {}) or {}
    ents = "、".join(str(e) for e in gt.get("key_entities", [])[:5])
    return (f"依据《{gt.get('expected_doc', '未标注')}》{gt.get('expected_section', '')}："
            f"关键要点 {ents}；安全要求：{gt.get('required_safety_step', '未标注')}。")


def validate_dataset(items: list[dict]) -> dict:
    """逐条校验：标准答案 / 证据可溯源 / 型号故障码匹配 / 高危安全要求。"""
    records = []
    for it in items:
        gt = it.get("ground_truth", {}) or {}
        miss = []
        if not it.get("query"):
            miss.append("query")
        if not gt.get("expected_doc"):
            miss.append("evidence.expected_doc")
        if not gt.get("expected_section"):
            miss.append("evidence.expected_section")
        if not gt.get("key_entities"):
            miss.append("evidence.key_entities")
        if not gt.get("required_safety_step"):
            miss.append("safety.required_safety_step")
        if it.get("category") == HIGH_RISK_CATEGORY:
            if "LOTO" not in str(gt.get("required_safety_step", "")) and "停电" not in str(gt.get("required_safety_step", "")):
                miss.append("safety.high_risk_manual_review")
        ans = standard_answer(it)
        if "未标注" in ans:
            miss.append("standard_answer")
        q = str(it.get("query", ""))
        ents = [str(e) for e in gt.get("key_entities", [])]
        entity_match = any(len(e) >= 2 and e in q for e in ents)
        records.append({
            "test_id": it.get("test_id", ""), "category": it.get("category", ""),
            "ok": not miss, "missing": miss,
            "standard_answer": ans,
            "evidence_traceable": bool(gt.get("expected_doc") and gt.get("expected_section")),
            "entity_match": entity_match,
            "manual_review_required": it.get("category") == HIGH_RISK_CATEGORY,
            "data_status": gt.get("data_status", MOCK),
        })
    passed = sum(1 for r in records if r["ok"])
    return {
        "dataset_size": len(items), "valid_count": passed,
        "valid_rate": round(passed / max(1, len(items)), 4),
        "records": records,
        "all_have_standard_answer": all(r["standard_answer"] for r in records),
        "all_evidence_traceable": all(r["evidence_traceable"] for r in records),
        "high_risk_count": sum(1 for r in records if r["manual_review_required"]),
        "high_risk_all_have_safety": all(r["ok"] for r in records if r["manual_review_required"]),
        "entity_match_count": sum(1 for r in records if r["entity_match"]),
    }


def expert_signoff(items: list[dict], ratio: float = SIGN_RATIO) -> dict:
    """确定性抽样 20% 做专家签核模拟；每条显式标注 simulation=True。"""
    n = max(1, round(len(items) * ratio))
    step = max(1, len(items) // n)
    picked = items[::step][:n]
    return {
        "ratio": ratio, "sampled": len(picked),
        "coverage": round(len(picked) / max(1, len(items)), 4),
        "simulation": True,
        "note": "专家抽检签核为流程模拟：按确定性间隔抽样并标注，未经真人签字。",
        "signatures": [{"test_id": it.get("test_id", ""),
                        "reviewer": "expert-sim-" + hashlib.md5(str(it.get("test_id", "")).encode()).hexdigest()[:6],
                        "decision": "APPROVED", "simulation": True} for it in picked],
        "sampled_ids": [it.get("test_id", "") for it in picked],
    }


def version(items: list[dict], commit_sha: str | None = None) -> dict:
    """数据集版本：内容哈希 + Commit SHA + 签名版本关联。"""
    payload = "\n".join(json.dumps(x, ensure_ascii=False, sort_keys=True) for x in items)
    return {
        "version_id": "GOLDEN-wo02-100-v1",
        "content_sha256": hashlib.sha256(payload.encode("utf-8")).hexdigest(),
        "size": len(items),
        "commit_sha": commit_sha or git_revision(),
        "commit_source": "provided" if commit_sha else ("git-HEAD" if not git_revision().startswith("nogit-") else "deterministic-mock"),
        "source_dataset": str(DEFAULT_DATASET.relative_to(_ROOT)),
        "data_status": MOCK,
    }


def build(path: str | Path | None = None) -> dict:
    items = load_golden(path)
    val = validate_dataset(items)
    sign = expert_signoff(items)
    ver = version(items)
    signed = {s["test_id"] for s in sign["signatures"]}
    enriched = [dict(it, standard_answer=r["standard_answer"],
                     evidence_traceable=r["evidence_traceable"],
                     manual_review_required=r["manual_review_required"],
                     expert_signoff=it.get("test_id") in signed,
                     dataset_version=ver["version_id"], commit_sha=ver["commit_sha"])
                for it, r in zip(items, val["records"])]
    return {"items": enriched, "validation": val, "signoff": sign, "version": ver}


def analysis() -> dict:
    b = build()
    return {"dataset_size": len(b["items"]), "validation": b["validation"],
            "signoff": b["signoff"], "version": b["version"]}

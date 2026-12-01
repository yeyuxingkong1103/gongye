"""Build evidence-backed v2 data without generating Agent answers."""
import argparse
import hashlib
import json
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT.parent / "工单02"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sections(text):
    matches = list(re.finditer(r"^(#{1,6})\s+(.+)$", text, re.M))
    result = []
    for i, match in enumerate(matches):
        end = next((m.start() for m in matches[i + 1:] if len(m[1]) <= len(match[1])), len(text))
        result.append((match[2].strip(), text[match.start():end].strip()))
    return result


def build(source=SOURCE, output=ROOT / "测试/data"):
    source, output = Path(source), Path(output)
    originals = [json.loads(line) for line in (source / "测试/data/golden_qa_v1.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    if len(originals) != 105 or len({x["test_id"] for x in originals}) != 105:
        raise ValueError("Expected 105 unique original IDs")
    output.mkdir(parents=True, exist_ok=True)
    rows = []
    for old in originals:
        gt = old["ground_truth"]
        docs = list(dict.fromkeys([gt["expected_doc"]] + gt.get("required_docs", [])))
        evidence = []
        for doc in docs:
            path = source / "研发/data/knowledge_base" / doc
            text = path.read_text(encoding="utf-8")
            candidates = sections(text)
            expected = gt.get("expected_section", "") if doc == gt["expected_doc"] else ""
            number = re.search(r"案例\s*(\d+)", expected)
            if number:
                selected = [(name, body) for name, body in candidates if re.match(r"案例\s*" + number[1] + r"(?:\D|$)", name)]
            else:
                tokens = gt.get("key_entities", []) + re.findall(r"[A-Za-z0-9][A-Za-z0-9./-]+|[\u4e00-\u9fff]{2}", old["query"])
                ranked = sorted(candidates, key=lambda item: sum(t in item[1] for t in tokens) / (1 + len(item[1]) / 5000), reverse=True)
                selected = ranked[:3]
            if not selected:
                raise ValueError(f"Missing section: {old['test_id']} {doc}")
            for name, body in selected:
                evidence.append({"path": str(path.relative_to(ROOT.parent)).replace("\\", "/"), "section": name, "sha256": sha(path), "excerpt": body, "excerpt_sha256": hashlib.sha256(body.encode()).hexdigest()})
        meta = dict(old["query_metadata"])
        meta["device_model"] = None
        row = {"test_id": old["test_id"], "category": old["category"], "category_group": old["category_group"], "query": old["query"], "query_metadata": meta, "reference": "\n\n".join(e["excerpt"] for e in evidence), "evidence": evidence, "source_sha256": sha(source / "测试/data/golden_qa_v1.jsonl")}
        rows.append(row)
    dataset = output / "golden_v2.jsonl"
    dataset.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
    selected = []
    for group in dict.fromkeys(row["category_group"] for row in rows):
        group_rows = [r for r in rows if r["category_group"] == group]
        selected.extend(group_rows[::max(1, len(group_rows) // math.ceil(len(group_rows) * .2))][:math.ceil(len(group_rows) * .2)])
    review = {"dataset_sha256": sha(dataset), "required_fraction": .2, "status": "UNSIGNED", "reviews": [{"test_id": r["test_id"], "approved": False, "expert_id": None, "expert_name": None, "qualification": None, "signed_at": None, "signature": None, "reference_sha256": hashlib.sha256(r["reference"].encode()).hexdigest()} for r in selected]}
    (output / "expert_review.json").write_text(json.dumps(review, ensure_ascii=False, indent=2), encoding="utf-8")
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--output", type=Path, default=ROOT / "测试/data")
    args = parser.parse_args()
    build(args.source, args.output)

# -*- coding: utf-8 -*-
"""坏例归因：table_cut / span_split / doc_miss / chunk_cut / retrieval_miss。"""


def classify(recs, gt, hit):
    if hit:
        return None
    if not recs:
        return "retrieval_miss"
    doc = gt.get("expected_doc")
    same_doc = [r for r in recs if r["meta"].get("doc_name") == doc]
    text = "".join(r["text"] for r in recs)
    ents = [e for e in gt.get("key_entities", []) if e and e in text]
    if not same_doc:
        return "doc_miss"
    if len(ents) < 2:
        return "span_split"
    if "|" in text and any(e not in text for e in gt.get("key_entities", [])[:1]):
        return "table_cut"
    return "chunk_cut"


def summarize(items):
    from collections import Counter
    c = Counter(x["reason"] for x in items)
    return {"total": len(items), "by_reason": dict(c),
            "top": c.most_common(1)[0][0] if c else None}

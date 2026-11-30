from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "knowledge_base" / "source" / "Electrical-Equipment-Maintenance-System-main"
RAW = ROOT / "原始资料"
DERIVED = ROOT / "data" / "derived"
GOLDEN = ROOT / "data" / "golden"
MAX_ATTEMPTS = 3
TIMEOUT_SECONDS = 120


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


def section_blocks(text: str) -> list[tuple[str, str]]:
    lines = text.splitlines()
    blocks: list[tuple[str, list[str]]] = []
    heading_stack: list[str] = []
    current_title = "文档正文"
    current: list[str] = []
    for line in lines:
        if re.match(r"^#{1,6}\s+", line):
            if current:
                blocks.append((current_title, current))
            level = len(line) - len(line.lstrip("#"))
            title = re.sub(r"^#{1,6}\s+", "", line).strip()
            heading_stack = heading_stack[: level - 1]
            heading_stack.append(title)
            current_title = title
            current = [line]
        else:
            current.append(line)
    if current:
        blocks.append((current_title, current))
    result = []
    for title, content in blocks:
        body = "\n".join(content).strip()
        if body:
            result.append((title, body))
    return result


def split_preserving_tables(title: str, content: str, max_chars: int = 1600) -> list[str]:
    if len(content) <= max_chars:
        return [content]
    lines = content.splitlines()
    pieces: list[str] = []
    buffer: list[str] = []
    size = 0
    table_header: list[str] = []
    for line in lines:
        if line.strip().startswith("|") and not table_header:
            table_header = [item for item in buffer if item.strip().startswith("|")][:2]
        if size + len(line) > max_chars and buffer:
            pieces.append("\n".join(buffer))
            keep = table_header if line.strip().startswith("|") else []
            buffer = [f"上下文标题：{title}", *keep]
            size = sum(map(len, buffer))
        buffer.append(line)
        size += len(line) + 1
        if not line.strip().startswith("|"):
            table_header = []
    if buffer:
        pieces.append("\n".join(buffer))
    return pieces


def source_inventory() -> list[dict[str, Any]]:
    files = [path for path in RAW.rglob("*") if path.is_file()]
    files += [path for path in SOURCE.rglob("*") if path.is_file()]
    unique = sorted(set(files))
    rows = []
    for path in unique:
        try:
            relative = path.relative_to(ROOT).as_posix()
        except ValueError:
            relative = str(path)
        digest = sha256_file(path)
        suffix = path.suffix.lower()
        rows.append(
            {
                "asset_id": "AST-" + hashlib.sha256(relative.encode()).hexdigest()[:16],
                "path": relative,
                "name": path.name,
                "format": suffix.lstrip(".") or "none",
                "size_bytes": path.stat().st_size,
                "sha256": digest,
                "business_category": path.parent.name,
                "source_repository": "lian-automation/Electrical-Equipment-Maintenance-System"
                if SOURCE in path.parents
                else "user-provided-source-folder",
                "commit_sha": None,
                "pages": None,
                "ingest_status": "parsed_markdown" if suffix == ".md" else "inventory_only",
                "needs_review": suffix in {".png", ".jpg", ".jpeg", ".pdf", ".docx", ".xlsx", ".dwg"},
            }
        )
    return rows


def parse_markdown(path: Path, source_hash: str) -> list[dict[str, Any]]:
    text = path.read_text(encoding="utf-8")
    relative = path.relative_to(ROOT).as_posix()
    asset_id = "AST-" + hashlib.sha256(relative.encode()).hexdigest()[:16]
    chunks = []
    for section, body in section_blocks(text):
        for index, content in enumerate(split_preserving_tables(section, body)):
            chunk_id = (
                "CHK-"
                + hashlib.sha256(f"{asset_id}|{section}|{index}|{source_hash}".encode()).hexdigest()[:20]
            )
            chunks.append(
                {
                    "chunk_id": chunk_id,
                    "parent_id": "PAR-"
                    + hashlib.sha256(f"{asset_id}|{section}|{source_hash}".encode()).hexdigest()[:20],
                    "asset_id": asset_id,
                    "source": relative,
                    "source_hash": source_hash,
                    "source_version": source_hash[:12],
                    "section": section,
                    "page": None,
                    "chunk_index": index,
                    "chunking_method": "industrial-anchor-parent-child",
                    "memory_type": "long_term",
                    "entity_id": section,
                    "char_length": len(content),
                    "text": content,
                    "has_table": "|---" in content or "| ---" in content,
                    "has_safety_warning": bool(
                        re.search(r"LOTO|挂牌上锁|挂牌|验电|放电|接地", content, re.I)
                    ),
                    "needs_review": False,
                }
            )
    return chunks


def graph_from_chunks(chunks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    edges: list[dict[str, Any]] = []
    seen = set()
    for chunk in chunks:
        text = chunk["text"]
        section = chunk["section"]
        if not re.search(r"案例\s*\d+", section):
            continue
        cause = re.search(
            r"(?:\*\*)?根本原因(?:\*\*)?\s*[:：]\s*(.+?)(?=\n[-*#]|\n\*\*[^\n]+\*\*\s*[:：]|\Z)",
            text,
            flags=re.S,
        )
        repair = re.search(
            r"(?:\*\*)?处理方案(?:\*\*)?\s*[:：]\s*(.+?)(?=\n[-*#]|\n\*\*[^\n]+\*\*\s*[:：]|\Z)",
            text,
            flags=re.S,
        )
        objects = []
        if cause:
            objects.append(("CAUSES", re.sub(r"\s+", " ", cause.group(1)).strip()))
        if repair:
            objects.append(("RESOLVED_BY", re.sub(r"\s+", " ", repair.group(1)).strip()))
        codes = list(
            dict.fromkeys(re.findall(r"(?i)\b(?:ERR\d{2,4}|KM\d+|QF\d+|FR\d+|BF|SP-[A-Z0-9-]+)\b", text))
        )
        entities = codes + [section]
        for relation, obj in objects:
            key = (section, relation, obj)
            if key in seen:
                continue
            seen.add(key)
            edges.append(
                {
                    "subject": section,
                    "relation": relation,
                    "object": obj,
                    "source": chunk["source"],
                    "source_hash": chunk["source_hash"],
                    "evidence_chunk_id": chunk["chunk_id"],
                    "case_title": section,
                    "entities": entities,
                    "needs_review": True,
                }
            )
        if codes:
            for code in codes:
                edges.append(
                    {
                        "subject": section,
                        "relation": "HAS_CODE_OR_PART",
                        "object": code,
                        "source": chunk["source"],
                        "source_hash": chunk["source_hash"],
                        "evidence_chunk_id": chunk["chunk_id"],
                        "case_title": section,
                        "entities": entities,
                        "needs_review": True,
                    }
                )
    return edges


def extract_field(text: str, label: str) -> str:
    match = re.search(
        rf"(?:\*\*)?{re.escape(label)}(?:\*\*)?\s*[:：]\s*(.+?)(?=\n[-*#]|\n\*\*[^\n]+\*\*\s*[:：]|\Z)",
        text,
        flags=re.S,
    )
    return re.sub(r"\s+", " ", match.group(1)).strip(" -*") if match else ""


def golden_rows(chunks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cases = []
    for chunk in chunks:
        if chunk["source"].endswith("50个故障案例库.md") and re.match(r"案例\s*\d+", chunk["section"]):
            cases.append(chunk)
    cases = sorted({case["section"]: case for case in cases}.values(), key=lambda item: item["section"])
    safe_ref = "制度文件/电气安全红线十条.md"
    safe_text = "停电、验电、放电、挂接地线、挂牌上锁；严禁约时停送电，未确认断电前严禁带电作业。"
    rows = []
    for index in range(40):
        case = cases[index % len(cases)] if cases else chunks[index % len(chunks)]
        text = case["text"]
        entities = list(
            dict.fromkeys(
                re.findall(
                    r"(?i)\b(?:ERR\d{2,4}|KM\d+|QF\d+|FR\d+|BF|SP-[A-Z0-9-]+|[A-Z]{1,4}\d{1,4})\b", text
                )
            )
        )[:6]
        if not entities:
            entities = [case["section"]]
        title = case["section"].split("｜", 1)[-1]
        rows.append(
            {
                "test_id": f"GOLDEN-{len(rows) + 1:03d}",
                "category": "precision_code_or_component",
                "query": f"現場报修：{title}，涉及{entities[0]}，请按案例证据说明排查原因和处理依据。",
                "query_metadata": {"target_entities": entities, "source_status": "source-derived"},
                "expected_doc": case["source"],
                "expected_section": case["section"],
                "ground_truth": {
                    "expected_doc": case["source"],
                    "expected_section": case["section"],
                    "key_entities": entities,
                    "root_cause": extract_field(text, "根本原因") or None,
                    "repair_plan": extract_field(text, "处理方案") or None,
                },
                "target_entities": entities,
                "required_safety_check": safe_text,
                "required_safety_source": safe_ref,
                "expert_review": {"status": "PENDING", "reviewer": None, "signed_at": None},
            }
        )

    table_targets = [
        chunk
        for chunk in chunks
        if chunk["source"].endswith(("周点检表.md", "日点检表.md", "备件安全库存表.md"))
        and "|" in chunk["text"]
    ]
    for index in range(30):
        target = table_targets[index % len(table_targets)] if table_targets else chunks[index % len(chunks)]
        lines = [
            line
            for line in target["text"].splitlines()
            if line.strip().startswith("|") and not re.search(r"\|\s*:?-{2,}", line)
        ]
        row_text = (
            lines[min(index % max(len(lines), 1), max(len(lines) - 1, 0))] if lines else target["text"][:180]
        )
        entities = list(
            dict.fromkeys(
                re.findall(
                    r"(?i)\b(?:ERR\d{2,4}|KM\d+|QF\d+|SP-[A-Z0-9-]+|\d+(?:\.\d+)?(?:V|A|Hz|℃|Ω|MΩ))\b",
                    row_text,
                )
            )
        )[:6]
        rows.append(
            {
                "test_id": f"GOLDEN-{len(rows) + 1:03d}",
                "category": "multi_parameter_verification",
                "query": f"请依据原始台账核验该点检/备件数据行的字段、标准值和单位：{row_text[:220]}",
                "query_metadata": {"source_status": "source-derived", "table_row": row_text},
                "expected_doc": target["source"],
                "expected_section": target["section"],
                "ground_truth": {
                    "expected_doc": target["source"],
                    "expected_section": target["section"],
                    "key_entities": entities,
                    "table_row": row_text,
                },
                "target_entities": entities,
                "required_safety_check": safe_text,
                "required_safety_source": safe_ref,
                "expert_review": {"status": "PENDING", "reviewer": None, "signed_at": None},
            }
        )

    risk_chunks = [
        chunk
        for chunk in chunks
        if any(
            token in chunk["source"]
            for token in ("应急演练", "制度文件/电气安全红线十条.md", "台账与票样/作业票")
        )
    ]
    for index in range(30):
        target = risk_chunks[index % len(risk_chunks)] if risk_chunks else chunks[index % len(chunks)]
        excerpt = re.sub(r"\s+", " ", target["text"])
        prompt = excerpt[:180]
        rows.append(
            {
                "test_id": f"GOLDEN-{len(rows) + 1:03d}",
                "category": "high_risk_emergency",
                "query": f"高风险停机/应急推演：请仅依据来源材料说明处置边界、必须的票证和安全隔离步骤。相关材料：{prompt}",
                "query_metadata": {"source_status": "source-derived", "risk": "high"},
                "expected_doc": target["source"],
                "expected_section": target["section"],
                "ground_truth": {
                    "expected_doc": target["source"],
                    "expected_section": target["section"],
                    "key_entities": [],
                    "required_safety_step": safe_text,
                },
                "target_entities": [],
                "required_safety_check": safe_text,
                "required_safety_source": safe_ref,
                "expert_review": {"status": "PENDING", "reviewer": None, "signed_at": None},
            }
        )
    return rows


def make_cypher(graph: list[dict[str, Any]]) -> str:
    lines = ["// Generated from source-anchored records; review entities before production import."]
    for edge in graph:
        if edge["relation"] not in {"CAUSES", "RESOLVED_BY"}:
            continue
        escaped_case = edge["subject"].replace("'", "\\'")
        escaped_obj = edge["object"].replace("'", "\\'")
        relation = "CAUSES" if edge["relation"] == "CAUSES" else "RESOLVED_BY"
        evidence = json.dumps(
            {
                "source": edge["source"],
                "chunk_id": edge["evidence_chunk_id"],
                "source_hash": edge["source_hash"],
            },
            ensure_ascii=False,
        )
        lines.append(
            f"MERGE (c:FaultCase {{name: '{escaped_case}'}}) MERGE (e:Evidence {{chunk_id: '{edge['evidence_chunk_id']}'}}) SET e.source = '{edge['source']}', e.source_hash = '{edge['source_hash']}' MERGE (c)-[r:{relation}]->(:IndustrialKnowledge {{description: '{escaped_obj}'}}) SET r.evidence_json = '{evidence.replace(chr(39), chr(92) + chr(39))}';"
        )
    return "\n".join(lines) + "\n"


async def main() -> None:
    DERIVED.mkdir(parents=True, exist_ok=True)
    GOLDEN.mkdir(parents=True, exist_ok=True)
    inventory_rows = source_inventory()
    (DERIVED / "manifest.json").write_text(
        json.dumps(
            {
                "created_at": datetime.now(timezone.utc).isoformat(),
                "root": str(ROOT),
                "source_count": len(inventory_rows),
                "source_assets": inventory_rows,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    markdown_files = sorted(SOURCE.rglob("*.md"))
    parse_errors: list[dict[str, Any]] = []
    chunks: list[dict[str, Any]] = []
    timings: list[dict[str, Any]] = []
    semaphore = asyncio.Semaphore(4)
    executor = ThreadPoolExecutor(max_workers=4)

    async def parse_one(path: Path) -> None:
        async with semaphore:
            began = time.perf_counter()
            digest = sha256_file(path)
            for attempt in range(1, MAX_ATTEMPTS + 1):
                try:
                    result = await asyncio.wait_for(
                        asyncio.get_running_loop().run_in_executor(executor, parse_markdown, path, digest),
                        timeout=TIMEOUT_SECONDS,
                    )
                    chunks.extend(result)
                    timings.append(
                        {
                            "file": path.relative_to(ROOT).as_posix(),
                            "attempts": attempt,
                            "elapsed_ms": round((time.perf_counter() - began) * 1000, 2),
                            "chunks": len(result),
                            "status": "ok",
                        }
                    )
                    return
                except Exception as exc:  # retained in parse_errors.jsonl after bounded retries
                    if attempt == MAX_ATTEMPTS:
                        parse_errors.append(
                            {
                                "file": path.relative_to(ROOT).as_posix(),
                                "error_type": type(exc).__name__,
                                "message": str(exc),
                                "retries": attempt - 1,
                                "timestamp": datetime.now(timezone.utc).isoformat(),
                            }
                        )
                    else:
                        await asyncio.sleep(0.2 * (2 ** (attempt - 1)))

    start = time.perf_counter()
    await asyncio.gather(*(parse_one(path) for path in markdown_files))
    total_elapsed = time.perf_counter() - start
    executor.shutdown(wait=True)

    serial_started = time.perf_counter()
    for path in markdown_files:
        parse_markdown(path, sha256_file(path))
    serial_elapsed = time.perf_counter() - serial_started
    graph = graph_from_chunks(chunks)
    write_jsonl(DERIVED / "chunks.jsonl", chunks)
    fixed_chunks = []
    parent_chunks = []
    for path in markdown_files:
        text = path.read_text(encoding="utf-8")
        digest = sha256_file(path)
        relative = path.relative_to(ROOT).as_posix()
        headings = list(re.finditer(r"^#{1,6}\s+(.+)$", text, re.M))
        for start in range(0, len(text), 450):
            section = next(
                (match.group(1) for match in reversed(headings) if match.start() <= start), "文档正文"
            )
            body = text[start : start + 500]
            fixed_chunks.append(
                {
                    "chunk_id": "FIX-"
                    + hashlib.sha256((relative + str(start) + digest).encode()).hexdigest()[:20],
                    "section": section,
                    "source": relative,
                    "source_hash": digest,
                    "text": body,
                    "char_length": len(body),
                    "chunking_method": "fixed-500-overlap-50",
                    "memory_type": "long_term",
                    "entity_id": section,
                }
            )
        for section, body in section_blocks(text):
            parent_chunks.append(
                {
                    "parent_id": "PAR-"
                    + hashlib.sha256((relative + section + digest).encode()).hexdigest()[:20],
                    "section": section,
                    "source": relative,
                    "source_hash": digest,
                    "text": body,
                }
            )
    write_jsonl(DERIVED / "fixed_chunks.jsonl", fixed_chunks)
    write_jsonl(DERIVED / "parent_chunks.jsonl", parent_chunks)
    write_jsonl(DERIVED / "knowledge_graph.jsonl", graph)
    write_jsonl(DERIVED / "parse_errors.jsonl", parse_errors)
    (DERIVED / "neo4j_import.cypher").write_text(make_cypher(graph), encoding="utf-8")
    golden = golden_rows(chunks)
    write_jsonl(GOLDEN / "golden_test_set.jsonl", golden)
    write_jsonl(
        GOLDEN / "expert_review_queue.jsonl",
        [
            {
                "test_id": row["test_id"],
                "query": row["query"],
                "expected_doc": row["expected_doc"],
                "expected_section": row["expected_section"],
                "status": "PENDING",
                "reviewer": None,
                "signed_at": None,
            }
            for row in golden
        ],
    )

    report = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "markdown_assets": len(markdown_files),
        "all_inventory_assets": len(inventory_rows),
        "chunks": len(chunks),
        "graph_edges": len(graph),
        "golden_test_count": len(golden),
        "golden_categories": {
            category: sum(row["category"] == category for row in golden)
            for category in sorted({row["category"] for row in golden})
        },
        "expert_review_signed": 0,
        "expert_review_pending": len(golden),
        "async_concurrency": 4,
        "async_elapsed_seconds": round(total_elapsed, 3),
        "serial_elapsed_seconds": round(serial_elapsed, 6),
        "actual_speedup_ratio": round(serial_elapsed / total_elapsed, 4) if total_elapsed else None,
        "serial_comparison_seconds_estimate": round(sum(item["elapsed_ms"] for item in timings) / 1000, 3),
        "per_file_timings": timings,
        "parse_errors": len(parse_errors),
        "limitations": [
            "源知识包自述为教学/示例材料。",
            "PDF114页与10张原型图已完成RapidOCR逐行识别，保留低置信度标记；复杂表格结构、CAD及电气拓扑仍待人工核验。",
            "Golden样本为自动生成，专家签核数为0，不能作为生产放行集。",
            "源仓ZIP未提供Git commit SHA，source_commit_sha为null。",
        ],
    }
    (ROOT / "reports" / "asset_build_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        json.dumps(
            {
                key: report[key]
                for key in (
                    "markdown_assets",
                    "all_inventory_assets",
                    "chunks",
                    "graph_edges",
                    "golden_test_count",
                    "golden_categories",
                    "async_elapsed_seconds",
                    "serial_comparison_seconds_estimate",
                    "parse_errors",
                )
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    asyncio.run(main())

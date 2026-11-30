# -*- coding: utf-8 -*-
"""工业维护文档异步解析与资产盘点引擎

升级点（对比的"直接读 md 文本"）：
1. 异步并发解析（asyncio + ThreadPoolExecutor），可配置并发度，记录串行/并行耗时与加速比；
2. 异常治理：单文件超时 120s → 重试 ≤3 次（指数退避 1/2/4s）→ 仍失败写入
   parse_errors.jsonl（文件名/错误类型/重试次数/时间），绝不静默跳过；
3. 结构保留：表格（表头+行）、安全警告框（LOTO/严禁类）、标题层级全部抽出，
   不允许只提取纯文本（对冲CHUNK_BROKEN 缺陷）；
4. 资产台账：唯一资产 ID（DOC-<sha8>）+ 来源哈希 sha256 + 分类 + 行数，
   写入 asset_manifest.jsonl（生产环境对应 MySQL 台账表，见设计文档映射说明）。
"""
import asyncio
import hashlib
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor

# 复用的全局口径（代理清理/离线开关/路径），保证一个项目内配置不漂移
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mvp_config import KB_ROOT, PROJECT_ROOT

# ---------------- 输出目录（分层存储：本地目录 = 生产环境 MySQL/MongoDB/Redis 的映射） ----------------
DATA_DIR = os.path.join(PROJECT_ROOT, "研发", "data") # 中间产物根目录
PARSED_DIR = os.path.join(DATA_DIR, "parsed") # 解析 JSON（生产 → MongoDB）
MANIFEST_PATH = os.path.join(DATA_DIR, "asset_manifest.jsonl") # 资产台账（生产 → MySQL）
ERRORS_PATH = os.path.join(DATA_DIR, "parse_errors.jsonl") # 解析异常留痕
REPORT_PATH = os.path.join(DATA_DIR, "parse_report.json") # 耗时/加速比报告

PARSE_TIMEOUT = 120 # 单文件解析超时（秒），工单指定
MAX_RETRY = 3 # 失败重试上限，工单指定
BACKOFF_BASE = 1.0 # 指数退避基数：1s → 2s → 4s
CONCURRENCY = 4 # 异步并发度

# 安全警告关键词（LOTO 安全框必须整块保留，不得与维修步骤分离）
SAFETY_PAT = re.compile(r"⚠|危险|严禁|警告|必须先|停电|挂牌|验电|放电|接地|LOTO|红线")
# 工业实体抽取模式：故障码 / 元器件编号 / 备件编码 / 设备编号
ENTITY_PAT = re.compile(r"(ERR\s?\d{2,4}|E-\d{3}|QF\d+|KM\d+|FR\d+|U\d+|SB\d+|SP-[A-Z]+-?[A-Z]*-?\d*|EQ-[A-Z-]+\d*)")


def _sha256(path):
    """计算文件来源哈希（资产溯源的唯一依据）"""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(65536), b""):
            h.update(blk)
    return h.hexdigest()


def _parse_one(md_path):
    """单文档 CPU 型解析（线程池中执行）：抽结构而非纯文本"""
    with open(md_path, encoding="utf-8") as f:
        lines = f.read().splitlines()
    doc = {"n_lines": len(lines), "headings": [], "tables": [], "safety_boxes": [], "entities": set()}
    i, table_seq = 0, 0
    while i < len(lines): # 逐行扫描，按结构归桶
        ln = lines[i]
        if re.match(r"^#{1,4}\s", ln): # 1) 标题层级
            doc["headings"].append({"level": len(ln) - len(ln.lstrip("#")), "text": ln.lstrip("# ").strip(), "line": i + 1})
        elif ln.strip().startswith("|") and i + 1 < len(lines) and set(lines[i + 1].replace("|", "").replace(" ", "")) <= set("-:"):
            table_seq += 1 # 2) Markdown 表格：表头+分隔行+数据行整块捕获
            header = [c.strip() for c in ln.strip().strip("|").split("|")]
            rows, j = [], i + 2
            while j < len(lines) and lines[j].strip().startswith("|"):
                rows.append([c.strip() for c in lines[j].strip().strip("|").split("|")])
                j += 1
            doc["tables"].append({"table_id": f"T{table_seq:02d}", "header": header, "rows": rows, "start_line": i + 1, "n_rows": len(rows)})
            i = j - 1 # 跳过已消费的表体
        elif SAFETY_PAT.search(ln): # 3) 安全警告框：收集连续安全行
            box, j = [], i
            while j < len(lines) and SAFETY_PAT.search(lines[j]):
                box.append(lines[j].strip())
                j += 1
            doc["safety_boxes"].append({"start_line": i + 1, "text": "\n".join(box)})
            i = j - 1
        for m in ENTITY_PAT.findall(ln): # 4) 全文工业实体扫描（故障码/编号/备件码）
            doc["entities"].add(m.replace(" ", ""))
        i += 1
    doc["entities"] = sorted(doc["entities"])
    return doc


async def _parse_with_retry(md_path, rel, sem):
    """协程包装：信号量限并发 → 超时控制 → 指数退避重试 → 异常留痕"""
    async with sem: # 控制并发度
        loop = asyncio.get_running_loop()
        last_err, retries = None, 0
        for attempt in range(1, MAX_RETRY + 1): # 最多 3 次尝试
            retries = attempt
            try:
                t0 = time.time()
                # CPU 解析丢进线程池，asyncio.wait_for 实现超时熔断
                doc = await asyncio.wait_for(loop.run_in_executor(None, _parse_one, md_path), timeout=PARSE_TIMEOUT)
                return doc, time.time() - t0, retries, None
            except Exception as e: # 超时/解析异常统一走重试
                last_err = f"{type(e).__name__}: {e}"
                await asyncio.sleep(BACKOFF_BASE * (2 ** (attempt - 1))) # 1/2/4s 指数退避
        # 三次全败：写入 parse_errors.jsonl，不静默跳过
        with open(ERRORS_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps({"file": rel, "error": last_err, "retries": retries,
                                "time": time.strftime("%Y-%m-%d %H:%M:%S")}, ensure_ascii=False) + "\n")
        return None, 0.0, retries, last_err


def _collect_docs():
    """盘点 KB 全部 md 文档 → [(绝对路径, 相对路径, 分类)]，分类取一级目录名"""
    out = []
    for root, _dirs, files in os.walk(KB_ROOT):
        for fn in files:
            if fn.endswith(".md"):
                p = os.path.join(root, fn)
                rel = os.path.relpath(p, KB_ROOT).replace("\\", "/")
                out.append((p, rel, rel.split("/")[0]))
    return sorted(out, key=lambda x: x[1])


def _run_serial(docs):
    """串行基线：用于对比加速比（工单验收锚点）"""
    t0 = time.time()
    n_ok = 0
    for p, rel, cat in docs:
        try:
            _parse_one(p)
            n_ok += 1
        except Exception:
            pass
    return time.time() - t0, n_ok


async def _run_parallel(docs):
    """异步并发解析主流程：台账 + 结构化产物落盘"""
    sem = asyncio.Semaphore(CONCURRENCY)
    t0 = time.time()
    manifest, times, n_ok, n_err = [], [], 0, 0
    tasks = [_parse_with_retry(p, rel, sem) for p, rel, cat in docs]
    results = await asyncio.gather(*tasks) # 并发调度全部文档
    for (p, rel, cat), (doc, cost, retries, err) in zip(docs, results):
        sha = _sha256(p)
        doc_id = "DOC-" + sha[:8]
        times.append({"file": rel, "ms": int(cost * 1000)})
        if doc is None:
            n_err += 1
            continue
        n_ok += 1
        size = os.path.getsize(p)
        doc_out = {"doc_id": doc_id, "source_path": rel, "category": cat, **doc}
        with open(os.path.join(PARSED_DIR, doc_id + ".json"), "w", encoding="utf-8") as f:
            json.dump(doc_out, f, ensure_ascii=False, indent=1)
        manifest.append({"asset_id": doc_id, "file_name": os.path.basename(rel), "rel_path": rel,
                         "format": "markdown", "size_bytes": size, "sha256": sha, "category": cat,
                         "n_lines": doc["n_lines"], "n_tables": len(doc["tables"]),
                         "n_safety_boxes": len(doc["safety_boxes"]), "parse_ms": int(cost * 1000),
                         "retries": retries})
    wall = time.time() - t0
    with open(MANIFEST_PATH, "w", encoding="utf-8") as f: # 台账（生产映射 MySQL 资产表）
        for m in manifest:
            f.write(json.dumps(m, ensure_ascii=False) + "\n")
    return wall, times, n_ok, n_err, len(manifest)


def main():
    os.makedirs(PARSED_DIR, exist_ok=True)
    if os.path.exists(ERRORS_PATH):
        os.remove(ERRORS_PATH) # 每轮重跑覆盖旧异常记录
    docs = _collect_docs()
    print(f"[盘点] 知识库文档 {len(docs)} 份，开始解析（并发度={CONCURRENCY}）")
    serial_s, _ = _run_serial(docs) # ① 串行基线计时
    wall, times, n_ok, n_err, n_asset = asyncio.run(_run_parallel(docs)) # ② 并行解析
    avg_ms = int(sum(t["ms"] for t in times) / max(len(times), 1))
    report = {"n_docs": len(docs), "n_ok": n_ok, "n_error": n_err, "concurrency": CONCURRENCY,
              "serial_seconds": round(serial_s, 2), "parallel_seconds": round(wall, 2),
              "speedup": round(serial_s / wall, 2) if wall else 0,
              "avg_per_file_ms": avg_ms,
              "slowest": sorted(times, key=lambda x: -x["ms"])[:5]}
    with open(REPORT_PATH, "w", encoding="utf-8") as f: # 解析报告（含加速比，验收锚点）
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"[完成] 资产台账 {n_asset} 条 → {MANIFEST_PATH}")


if __name__ == "__main__":
    main()

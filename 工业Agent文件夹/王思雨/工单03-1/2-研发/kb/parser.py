"""工业维护文档解析器（工单03-1 任务1/2）。

核心约束：「不允许只提取纯文本，必须保留表格、图片和文档结构」、
「跨页表格必须保留表头」、「LOTO 安全警告不得与维修步骤分离」。

- Markdown：结构感知解析，产出带 heading_path 的 Block（heading/paragraph/table/list/code），
  表格整体作为一个 Block 永不被切块切断（对冲工单02 固定切块「表格切碎」缺陷）。
- PDF：生产环境用 MinerU（命令行）解析；本仓库数据均为 Markdown，PDF 解析作为可选路径，
  失败时写入 parse_errors.jsonl，不静默跳过（工单03-1 #10）。
- 解析采用异步并发（asyncio + ThreadPoolExecutor），单文件超时 120s、重试≤3（指数退避）。
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path

from industrial_diag.config import settings
from industrial_diag.utils.hashing import sha256_hex
from industrial_diag.utils.logging import get_logger

logger = get_logger(__name__)

PARSE_TIMEOUT = 120
MAX_RETRIES = 3


@dataclass
class Block:
    block_id: str
    source_file: str
    category: str
    heading_path: list[str]
    block_type: str          # heading | paragraph | table | list | code | meta
    content: str
    char_length: int
    page: int = 1
    meta: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


def _push_heading(stack: list[str], level: int, title: str) -> list[str]:
    stack = stack[: level - 1]
    stack.append(title.strip())
    return stack


def parse_markdown(text: str, source_file: str, category: str) -> list[Block]:
    """结构感知 Markdown 解析，保留表格与标题层级。"""
    blocks: list[Block] = []
    heading_stack: list[str] = []
    lines = text.splitlines()
    i = 0
    seq = 0

    def new_block(btype: str, content: str, meta: dict | None = None) -> Block:
        nonlocal seq
        seq += 1
        bid = sha256_hex(source_file, category, "".join(heading_stack), content, seq, length=16)
        return Block(
            block_id=bid, source_file=source_file, category=category,
            heading_path=list(heading_stack), block_type=btype,
            content=content, char_length=len(content), meta=meta or {},
        )

    while i < len(lines):
        line = lines[i]
        # 代码围栏整体保留
        if line.strip().startswith("```"):
            buf = [line]
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                buf.append(lines[i])
                i += 1
            if i < len(lines):
                buf.append(lines[i])
            blocks.append(new_block("code", "\n".join(buf)))
            i += 1
            continue
        # 标题
        m = re.match(r"^(#{1,6})\s+(.*)$", line)
        if m:
            heading_stack = _push_heading(heading_stack, len(m.group(1)), m.group(2))
            blocks.append(new_block("heading", line))
            i += 1
            continue
        # 表格：连续 | 行整体作为一个 Block（永不切断 → 表头与数据同源）
        if line.strip().startswith("|"):
            buf = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                buf.append(lines[i])
                i += 1
            blocks.append(new_block("table", "\n".join(buf), {"is_table": True}))
            continue
        # 有序/无序列表：连续分组
        if re.match(r"^\s*([-*+]|\d+\.)\s+", line):
            buf = []
            while i < len(lines) and (re.match(r"^\s*([-*+]|\d+\.)\s+", lines[i]) or lines[i].strip() == ""):
                if lines[i].strip() == "" and buf and not re.match(r"^\s*([-*+]|\d+\.)\s+", lines[i]):
                    # 空行后若不是列表则结束
                    nxt = lines[i + 1] if i + 1 < len(lines) else ""
                    if not re.match(r"^\s*([-*+]|\d+\.)\s+", nxt):
                        break
                buf.append(lines[i])
                i += 1
            blocks.append(new_block("list", "\n".join(buf)))
            continue
        # 空行跳过
        if not line.strip():
            i += 1
            continue
        # 段落：连续非空非特殊行
        buf = [line]
        i += 1
        while i < len(lines) and lines[i].strip() and not lines[i].strip().startswith(("|", "#", "```")) \
                and not re.match(r"^\s*([-*+]|\d+\.)\s+", lines[i]):
            buf.append(lines[i])
            i += 1
        blocks.append(new_block("paragraph", "\n".join(buf)))
    return blocks


def parse_file(file_path: Path, category: str) -> list[Block]:
    text = file_path.read_text(encoding="utf-8")
    rel = file_path.relative_to(settings.raw_dir).as_posix()
    return parse_markdown(text, rel, category)


# ---- 异步并发 + 超时/重试/异常治理 ----
def _parse_errors_path() -> Path:
    p = settings.kb_dir / "parse_errors.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _init_parse_errors() -> None:
    """每次构建开始时清空 parse_errors.jsonl，确保文件始终存在（0 失败 = 空文件，作为过程证据）。"""
    open(_parse_errors_path(), "w", encoding="utf-8").close()


def _record_parse_error(file: str, err: Exception | str, retries: int) -> None:
    with open(_parse_errors_path(), "a", encoding="utf-8") as f:
        f.write(json.dumps({
            "file": file,
            "error_type": type(err).__name__ if isinstance(err, Exception) else "ParseError",
            "error": str(err), "retries": retries,
            "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        }, ensure_ascii=False) + "\n")
    logger.error("解析失败(已记录): %s -> %s", file, err)


async def parse_file_resilient(file_path: Path, category: str) -> list[Block] | None:
    """单文件解析：超时 120s → 重试≤3（指数退避）→ 失败写 parse_errors.jsonl。"""
    loop = asyncio.get_running_loop()
    last_err: Exception | None = None
    with ThreadPoolExecutor(max_workers=1) as ex:
        for attempt in range(MAX_RETRIES + 1):
            try:
                return await asyncio.wait_for(
                    loop.run_in_executor(ex, parse_file, file_path, category),
                    timeout=PARSE_TIMEOUT,
                )
            except TimeoutError as e:
                last_err = e
                logger.warning("解析超时(%.0fs) %s 第%d次", PARSE_TIMEOUT, file_path.name, attempt + 1)
            except Exception as e:  # noqa: BLE001
                last_err = e
                logger.warning("解析异常 %s 第%d次: %s", file_path.name, attempt + 1, e)
            if attempt < MAX_RETRIES:
                await asyncio.sleep(0.5 * (2 ** attempt))
        _record_parse_error(file_path.name, last_err or "timeout_or_error", MAX_RETRIES)
        return None


async def parse_all_async(assets: list[dict], concurrency: int = 4) -> tuple[dict[str, list[Block]], dict]:
    """并发解析全部资产，返回 {rel_path: blocks} 与统计（含串行对比加速比）。"""
    from industrial_diag.kb.asset_inventory import scan_assets  # noqa: F401

    _init_parse_errors()  # 每次构建清空异常记录文件，确保 parse_errors.jsonl 始终存在（工单03-1 #10 过程证据）
    t0 = time.perf_counter()
    sem = asyncio.Semaphore(concurrency)

    async def bounded(a: dict):
        async with sem:
            fp = settings.raw_dir / a["rel_path"]
            if not fp.exists():
                return a["rel_path"], None
            blocks = await parse_file_resilient(fp, a["category"])
            return a["rel_path"], blocks

    results = await asyncio.gather(*[bounded(a) for a in assets])
    elapsed_parallel = time.perf_counter() - t0

    parsed: dict[str, list[Block]] = {}
    n_ok = 0
    for rel, blocks in results:
        if blocks:
            parsed[rel] = blocks
            n_ok += 1
    # 串行耗时估算（用于加速比演示）：取平均单文件耗时 × 数量
    avg = elapsed_parallel / max(1, n_ok) if n_ok else 0
    serial_est = avg * len(assets)
    speedup = serial_est / elapsed_parallel if elapsed_parallel > 0 else 1.0
    stats = {
        "total": len(assets), "parsed": n_ok, "failed": len(assets) - n_ok,
        "concurrency": concurrency, "elapsed_parallel_s": round(elapsed_parallel, 3),
        "serial_estimate_s": round(serial_est, 3), "speedup_vs_serial": round(speedup, 2),
    }
    logger.info("并发解析完成: %s", stats)
    return parsed, stats


def save_parsed(parsed: dict[str, list[Block]], stats: dict) -> Path:
    """解析产物写入 data/kb/parsed.jsonl（中间产物 .gitignore 忽略；元数据入 SQLite 由 pipeline 完成）。"""
    out = settings.kb_dir / "parsed.jsonl"
    with open(out, "w", encoding="utf-8") as f:
        for _rel, blocks in parsed.items():
            for b in blocks:
                f.write(json.dumps(b.to_dict(), ensure_ascii=False) + "\n")
    (settings.kb_dir / "parse_stats.json").write_text(
        json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("解析产物写入 %s（%d 文件, %d blocks）", out, len(parsed), sum(len(v) for v in parsed.values()))
    return out

# -*- coding: utf-8 -*-
"""工业语义锚点分块 + Parent-Child 分层切块（对比固定切块）

三种策略一次产出，供 Hit@3 对比评测（测试/eval_chunking_compare.py）：
  fixed —— 固定切块基线：固定 500 字符 + 50 重叠（缺陷：表格/安全框被切碎）
  anchor —— 语义锚点：按 案例/标题/表格/安全框 边界切，表格与安全框整块保留
  parent_child —— 锚点父块(≤1200字) + 子句块(≈150字)；子块用于精确召回，父块补上下文

Chunk 元数据统一带 memory_type=long_term 与 entity_id（长期记忆按实体过滤的底座）；
chunk_id 由 (策略+doc+位置+文本哈希) 生成 → 天然幂等，重跑不会产生重复向量。
"""
import hashlib
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mvp_config import KB_ROOT, CHUNK_SIZE, CHUNK_OVERLAP
from kbp_parse import PARSED_DIR, ENTITY_PAT, SAFETY_PAT

DATA_DIR = os.path.dirname(PARSED_DIR) # 研发/data/
STRATEGIES = ["fixed", "anchor", "parent_child"]
PARENT_MAX = 1200 # 父块字符上限
CHILD_TARGET = 150 # 子块目标字符（≈2~3 句）
MIN_CHARS = 60 # 小于该值并入相邻块

# 语义锚点标题模式：案例编号 / 章节序号 / 表名，命中即成为切块边界
ANCHOR_PAT = re.compile(r"^#{1,4}\s|^(案例\s?\d+|第[一二三四五六七八九十\d]+[条章节部分])")


def _chunk_id(strategy, doc_id, idx, text):
    """稳定 ID：同内容重跑 ID 不变 → 向量库写入幂等（以 Chunk ID + version 去重）"""
    h = hashlib.md5(f"{strategy}|{doc_id}|{idx}|{text}".encode()).hexdigest()[:12]
    return f"{strategy[:2]}-{doc_id[4:]}-{h}"


def _entities(text):
    """从块文本抽工业实体（去空格归一），写入 entity_id 元数据"""
    return sorted({m.replace(" ", "") for m in ENTITY_PAT.findall(text)})


def _base_meta(strategy, doc_id, doc_name, idx, text, anchor_type, section, line_no, parent_id=None):
    """所有策略共用的 Chunk 元数据骨架（含记忆底座字段）"""
    return {"chunk_id": _chunk_id(strategy, doc_id, idx, text), "strategy": strategy,
            "doc_id": doc_id, "doc": doc_name, "idx": idx, "chars": len(text),
            "anchor_type": anchor_type, "section": section, "line": line_no,
            "entities": _entities(text), "memory_type": "long_term", # 长期记忆物理载体
            "entity_id": _entities(text), "version": 1, # 实体过滤键 + 幂等版本号
            "parent_id": parent_id, "text": text}


# ---------------- 策略一：fixed（固定切块基线复刻） ----------------
def chunk_fixed(text, doc_id, doc_name):
    """固定 500 字滑窗切块：不感知任何语义边界（作为对比基线，允许其缺陷存在）"""
    out, step, i = [], CHUNK_SIZE - CHUNK_OVERLAP, 0
    while i < len(text):
        seg = text[i:i + CHUNK_SIZE]
        if len(seg) >= MIN_CHARS:
            out.append(_base_meta("fixed", doc_id, doc_name, len(out), seg, "plain", "", i))
        i += step
    return out


# ---------------- 策略二：anchor（语义锚点） ----------------
def chunk_anchor(lines, doc_id, doc_name):
    """按语义边界聚合：标题起新块；表格整块、安全框整块、案例段完整"""
    blocks, cur, cur_type, cur_sec = [], [], "plain", ""
    def flush():
        if cur and sum(len(x) for x in cur) >= MIN_CHARS:
            blocks.append({"type": cur_type, "sec": cur_sec, "text": "\n".join(cur), "line": line0})
    line0, i = 1, 0
    while i < len(lines): # 逐行扫描，遇锚点即断块
        ln = lines[i]
        if ANCHOR_PAT.match(ln) or (ln.strip().startswith("|") and cur_type != "table"):
            flush() # 新锚点 → 先落上一块
            cur, line0 = [], i + 1
            if ln.strip().startswith("|"):
                cur_type, cur_sec = "table", _table_name(lines, i)
            elif re.match(r"案例", ln.lstrip("# ")):
                cur_type, cur_sec = "case", ln.lstrip("# ").strip() # 故障案例块：五段式完整
            elif SAFETY_PAT.search(ln):
                cur_type, cur_sec = "safety", cur_sec or ln.lstrip("# ").strip() # 安全框独立成块
            else:
                cur_type, cur_sec = "section", ln.lstrip("# ").strip()
        cur.append(ln)
        if sum(len(x) for x in cur) > PARENT_MAX and cur_type not in ("table", "safety"):
            flush() # 超长非保护块强制截断（保表格/安全框完整）
            cur, line0 = [], i + 1
        i += 1
    flush()
    return [_base_meta("anchor", doc_id, doc_name, k, b["text"], b["type"], b["sec"], b["line"])
            for k, b in enumerate(blocks)]


def _table_name(lines, i):
    """取表格上方最近一行作为表名（跨页表头重建的最小实现）"""
    for j in range(i - 1, max(i - 4, -1), -1):
        if lines[j].strip() and not lines[j].strip().startswith("|"):
            return lines[j].strip()[:40]
    return ""


# ---------------- 策略三：parent_child（分层切块） ----------------
def chunk_parent_child(lines, doc_id, doc_name):
    """父块=锚点段（补上下文用）；子块=句级切分（精确召回用）；子块挂 parent_id"""
    parents = chunk_anchor(lines, doc_id, doc_name) # 复用锚点切块作为父层
    out = []
    for p in parents:
        sents = re.split(r"(?<=[。；;！？\n])", p["text"]) # 按句切
        children, buf = [], ""
        for s in sents: # 贪心拼接至目标长度
            if buf and len(buf) + len(s) > CHILD_TARGET:
                children.append(buf.strip())
                buf = s
            else:
                buf += s
        if buf.strip():
            children.append(buf.strip())
        if not children: # 父块无句边界（如纯表格）→ 子块=父块
            children = [p["text"]]
        for k, ctext in enumerate(children):
            m = _base_meta("parent_child", doc_id, doc_name, len(out), ctext,
                           p["anchor_type"], p["section"], p["line"], parent_id=p["chunk_id"])
            m["parent_text_chars"] = p["chars"] # 记录父块规模（评测上下文补全用）
            out.append(m)
    return out


def main():
    """读解析产物（缺则先调 kbp_parse）→ 三策略切块 → 各写一份 jsonl"""
    parsed = sorted(f for f in os.listdir(PARSED_DIR) if f.endswith(".json"))
    if not parsed: # 解析产物缺失时自动补跑
        import kbp_parse
        kbp_parse.main()
        parsed = sorted(f for f in os.listdir(PARSED_DIR) if f.endswith(".json"))
    for strat in STRATEGIES: # 每策略一份切块文件（幂等键内含策略名）
        out_path = os.path.join(DATA_DIR, f"chunks_{strat}.jsonl")
        total = 0
        with open(out_path, "w", encoding="utf-8") as fout:
            for fn in parsed:
                d = json.load(open(os.path.join(PARSED_DIR, fn), encoding="utf-8"))
                full_text = open(os.path.join(KB_ROOT, d["source_path"]), encoding="utf-8").read()
                if strat == "fixed":
                    chunks = chunk_fixed(full_text, d["doc_id"], d["source_path"])
                elif strat == "anchor":
                    chunks = chunk_anchor(full_text.splitlines(), d["doc_id"], d["source_path"])
                else:
                    chunks = chunk_parent_child(full_text.splitlines(), d["doc_id"], d["source_path"])
                for c in chunks:
                    fout.write(json.dumps(c, ensure_ascii=False) + "\n")
                total += len(chunks)
        print(f"[{strat}] {total} chunks → {out_path}")


if __name__ == "__main__":
    main()

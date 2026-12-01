"""
从工单04 的大 Trace 文件抽样最近若干条完整链路，写入 05 的只读样本文件。

目的：质量平台首次启动即可展示真实历史 Trace；不修改 04 任何文件。
抽样规则：读取文件末尾 N 行，按 trace_id 分组，只保留带 kind=trace 汇总行的完整链路。
"""
import json
from collections import defaultdict, deque

import qconfig

SOURCE = qconfig.BACKEND_04 / "data" / "traces"


def main(max_lines: int = 6000, keep_traces: int = 60) -> None:
    """执行抽样并打印结果。"""
    files = sorted(SOURCE.glob("trace-*.jsonl"))
    if not files:
        print("未找到 04 Trace 文件，跳过抽样")
        return
    source = files[-1]
    groups = defaultdict(list)
    with open(source, "r", encoding="utf-8", errors="ignore") as fh:
        for line in deque(fh, maxlen=max_lines):
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            groups[record.get("trace_id", "")].append(record)
    complete = [(tid, recs) for tid, recs in groups.items()
                if any(r.get("kind") == "trace" for r in recs)]
    selected = complete[-keep_traces:]
    qconfig.TRACE_SAMPLE.parent.mkdir(parents=True, exist_ok=True)
    with open(qconfig.TRACE_SAMPLE, "w", encoding="utf-8") as fh:
        for _tid, records in selected:
            for record in records:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(json.dumps({"source": str(source), "scanned_lines": max_lines,
                      "complete_traces": len(complete), "written_traces": len(selected),
                      "target": str(qconfig.TRACE_SAMPLE)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

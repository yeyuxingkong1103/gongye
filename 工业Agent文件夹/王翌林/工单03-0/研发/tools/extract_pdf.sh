#!/usr/bin/env bash
# 将工单 PDF 抽取为纯文本，供需求分析使用
set -euo pipefail
BASE="/home/dabaie/code/实训二/人工智能NLP-工业设备故障智能诊断与工单管理Agent"
OUT="/tmp/wo03pdf"
PY="/home/dabaie/.venvs/w02/bin/python"
mkdir -p "$OUT"
cd "$BASE"
for f in 工单03-*.pdf; do
  key=$(echo "$f" | grep -o '工单03-[0-9]')
  "$PY" - "$f" "$OUT/$key.txt" <<'EOF'
import sys, pymupdf
src, dst = sys.argv[1], sys.argv[2]
doc = pymupdf.open(src)
text = "\n\n".join(page.get_text() for page in doc)
with open(dst, "w", encoding="utf-8") as fh:
    fh.write(text)
print(dst, len(text))
EOF
done
ls -la "$OUT"

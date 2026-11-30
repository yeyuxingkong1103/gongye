#!/usr/bin/env bash
# 工单01 启动脚本：执行资产盘点 + 契约/安全自检（本工单为规格类，无长驻服务）
set -euo pipefail
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_NAME="${FARMIND_ENV:-farmind}"
source "$(conda info --base)/etc/profile.d/conda.sh"
conda activate "${ENV_NAME}"
cd "${PROJECT_ROOT}"
echo "[start] 1/3 数据资产盘点"
python 工单1_产业认知与架构规格/研发/src/data_inventory.py
echo "[start] 2/3 六要素契约自检"
python -c "import sys; sys.path.insert(0,'.'); from 工单1_产业认知与架构规格.研发.src.schema_contracts import load_example; p=load_example(); print('缺失要素:', p.missing_elements() or '无'); print('需人工审核:', p.needs_human_review())"
echo "[start] 3/3 LOTO 安全自检"
python 工单1_产业认知与架构规格/研发/src/safety_rules.py
echo "[start] 完成（无长驻进程，可直接 exit）"

#!/usr/bin/env bash
# 安装脚本：创建 Python 环境并下载 bge-large-zh-v1.5 模型。
# 支持两种方式：
#   1) venv（默认，推荐）：bash 部署/install_env.sh
#   2) conda（可选）：CONDA=1 bash 部署/install_env.sh
# GPU 说明：如使用 NVIDIA GPU，请先安装 CUDA 版 PyTorch：
#   pip install torch --index-url https://download.pytorch.org/whl/cu121
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PYPI_MIRROR="${PYPI_MIRROR:-https://mirrors.huaweicloud.com/repository/pypi/simple/}"
MODEL_DIR="${MVP_MODEL_DIR:-$HOME/models/bge-large-zh-v1.5}"
VENV_DIR="${MVP_VENV:-$HOME/.venvs/w02}"

echo "==> 工单02 MVP 环境安装"
echo "    项目目录: $ROOT"
echo "    模型目录: $MODEL_DIR"

if [[ "${CONDA:-0}" == "1" ]]; then
  echo "==> [conda] 创建环境 mvp-rag (python=3.10)"
  conda create -y -n mvp-rag python=3.10
  # shellcheck disable=SC1091
  source "$(conda info --base)/etc/profile.d/conda.sh"
  conda activate mvp-rag
else
  echo "==> [venv] 创建/复用 $VENV_DIR"
  [[ -d "$VENV_DIR" ]] || python3 -m venv --system-site-packages "$VENV_DIR"
  # shellcheck disable=SC1091
  source "$VENV_DIR/bin/activate"
fi

echo "==> 安装 Python 依赖"
python -m pip install --upgrade pip -q
python -m pip install -q -i "$PYPI_MIRROR" -r 部署/requirements.txt

echo "==> 下载嵌入模型（ModelScope 镜像，约 1.3GB）"
python - "$MODEL_DIR" <<'PY'
import os, sys, requests
repo, rev = "BAAI/bge-large-zh-v1.5", "master"
out = sys.argv[1]
api = f"https://modelscope.cn/api/v1/models/{repo}/repo/files?Revision={rev}&Recursive=true"
files = requests.get(api, timeout=30).json()["Data"]["Files"]
os.makedirs(out, exist_ok=True)
for f in files:
    if f.get("Type") != "blob":
        continue
    name = f["Path"]
    if name.lower().startswith(("readme", ".gitattributes", "figure", "images")):
        continue
    dst = os.path.join(out, name)
    os.makedirs(os.path.dirname(dst) or out, exist_ok=True)
    if os.path.exists(dst) and os.path.getsize(dst) == f.get("Size", 0):
        continue
    url = f"https://modelscope.cn/models/{repo}/resolve/{rev}/{name}"
    print("  下载", name, flush=True)
    with requests.get(url, stream=True, timeout=180) as r:
        r.raise_for_status()
        with open(dst + ".part", "wb") as fh:
            for chunk in r.iter_content(1 << 20):
                fh.write(chunk)
        os.replace(dst + ".part", dst)
print("模型就绪:", out)
PY

cat <<EOF

==> 安装完成。请设置环境变量后使用：
    export MVP_EMBED_MODEL="$MODEL_DIR"
    export MVP_EMBED_BACKEND=bge
    # 可选：接入基座模型（DeepSeek / Qwen，OpenAI 兼容）
    export MVP_LLM_BASE_URL="https://api.deepseek.com/v1"
    export MVP_LLM_API_KEY="<your-key>"
    export MVP_LLM_MODEL="deepseek-chat"

    bash 部署/start_app.sh     # 启动 Streamlit 白盒工作台 (8501)
    bash 部署/start_api.sh     # 启动 FastAPI 接口 (8010)
EOF

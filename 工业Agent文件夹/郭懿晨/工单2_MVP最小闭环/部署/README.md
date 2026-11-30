# 工单02 部署说明

## 环境
- 本机开发环境：`D:\an\envs\rag`（Python 3.10，已含所需依赖）。
- Linux 生产环境：用 `install.sh` 创建 conda 环境 `farmind`。

## 脚本

| 脚本 | 作用 |
|---|---|
| `install.sh` | 创建 conda 环境（python 3.10）+ 安装依赖；`FARMIND_CUDA=1` 安装 CUDA 版 PyTorch |
| `start.sh` | 后台启动 FastAPI(:8002) 与 Streamlit(:8501)，做健康检查 |
| `stop.sh` | 读取 `.run/*.pid` 优雅停止，超时强杀 |
| `requirements.txt` | 依赖锁定 |

## 使用

```bash
# 安装（可选 CUDA）
FARMIND_CUDA=1 bash install.sh

# 启动
bash start.sh

# 访问
#  白盒台:   http://<host>:8501
#  问答API:  http://<host>:8002/docs

# 停止
bash stop.sh
```

## 环境变量（生产态切换真实模型）
```bash
export FARMIND_MOCK=0
export FARMIND_EMBED_BACKEND=bge
export FARMIND_LLM_BASE_URL=http://127.0.0.1:8000/v1
export FARMIND_LLM_API_KEY=EMPTY
export FARMIND_LLM_MODEL=Qwen2.5-72B-Instruct
```

## 注意
- 本工单未使用 Docker；容器化编排在工单08 统一完成（需你确认是否启用 Docker）。
- 端口占用可在 `start.sh` 中修改。

# 工单02 MVP 镜像：Python 3.12 + Streamlit + faiss
FROM python:3.12-slim

# 中文环境与构建依赖（faiss 需要 libgomp）
ENV PYTHONUNBUFFERED=1 \
    LANG=C.UTF-8 \
    TZ=Asia/Shanghai

RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# 先装依赖，利用 Docker 层缓存
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple

# 拷贝源码、脚本与数据
COPY src ./src
COPY scripts ./scripts
COPY tests ./tests
COPY app_mvp_debugger.py .
COPY data/knowledge_base ./data/knowledge_base
COPY data/golden_qa_v1.jsonl ./data/golden_qa_v1.jsonl

# 索引在容器启动时构建，避免镜像过大
ENV MVP_EMBED_BACKEND=lsa \
    MVP_LLM_MODE=offline \
    STREAMLIT_SERVER_PORT=18501 \
    STREAMLIT_SERVER_HEADLESS=true

EXPOSE 18501

# 启动前确保索引存在，再拉起工作台
CMD ["bash", "-lc", "python scripts/build_index.py && python -m streamlit run app_mvp_debugger.py --server.port 18501 --server.address 0.0.0.0"]

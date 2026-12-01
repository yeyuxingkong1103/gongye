# 工单04 vLLM 推理服务镜像中心/边缘共用；GPU 设备由 Compose deploy.resources 注入。
FROM nvidia/cuda:12.4.1-runtime-ubuntu22.04

LABEL org.opencontainers.image.title="industrial-agent-vllm" \
      org.opencontainers.image.version="v1.0.0-gf2bfbd4"

ENV DEBIAN_FRONTEND=noninteractive PYTHONUNBUFFERED=1 \
    VLLM_WORKER_MULTIPROC_METHOD=spawn

RUN apt-get update -qq && \
    apt-get install -y -qq python3 python3-pip python3-venv curl && \
    rm -rf /var/lib/apt/lists/*

RUN python3 -m venv /opt/venv && \
    /opt/venv/bin/pip install --no-cache-dir \
    --trusted-host pypi.tuna.tsinghua.edu.cn \
    -i https://pypi.tuna.tsinghua.edu.cn/simple \
    'vllm==0.6.6.post1' 'openai==1.55.3'

ENV PATH="/opt/venv/bin:${PATH}"
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD curl -fsS http://localhost:8000/health || exit 1

CMD ["python", "-m", "vllm.entrypoints.openai.api_server", "--model", "Qwen2.5-7B-Instruct"]

FROM python:3.11.11-slim-bookworm
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app/研发/src
COPY 部署/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt && useradd --uid 10001 --create-home wo04
COPY 研发/src ./研发/src
COPY 研发/web ./研发/web
RUN mkdir -p var && chown -R wo04:wo04 var
USER 10001:10001
EXPOSE 8084
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8084/health', timeout=3)"
CMD ["uvicorn", "wo04.api:app", "--host", "0.0.0.0", "--port", "8084"]

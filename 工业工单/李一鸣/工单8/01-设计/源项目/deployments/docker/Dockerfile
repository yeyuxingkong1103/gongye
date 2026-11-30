FROM python:3.13.12-slim
ARG GIT_COMMIT=unknown
LABEL org.opencontainers.image.revision=$GIT_COMMIT
WORKDIR /opt/industrial-agent
COPY app ./app
COPY configs ./configs
COPY contracts ./contracts
COPY scripts/build_assets.py ./scripts/build_assets.py
RUN useradd -m agent && mkdir -p data/derived data/runtime && chown -R agent:agent /opt/industrial-agent
USER agent
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8765/api/health',timeout=3)"
CMD ["python","app/server.py","8765"]

# -*- coding: utf-8 -*-
"""服务启动入口：python run.py --port 8032

生产可用 gunicorn/uvicorn 多 worker；本地演示单进程即可。
"""
import argparse

import uvicorn


def main() -> None:
    """解析端口与主机后启动 FastAPI。"""
    parser = argparse.ArgumentParser(description="启动混合检索演示服务")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8032)
    parser.add_argument("--reload", action="store_true")
    args = parser.parse_args()
    uvicorn.run("retrieval_engine.api.app:app", host=args.host, port=args.port, reload=args.reload)


if __name__ == "__main__":
    main()

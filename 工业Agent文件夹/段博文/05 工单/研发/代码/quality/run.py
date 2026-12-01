"""
质量平台启动脚本：python run.py（默认 127.0.0.1:8038）。

启动前设置隔离环境变量，确保 04 的诊断数据库与 Trace 写入 05 目录。
"""
import argparse
import os

import qconfig

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="启动工单05 质量平台")
    parser.add_argument("--host", default=os.getenv("QUALITY_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("QUALITY_PORT", "8038")))
    args = parser.parse_args()
    qconfig.configure_env()
    qconfig.init_backend_db()
    import uvicorn
    from api import app
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")

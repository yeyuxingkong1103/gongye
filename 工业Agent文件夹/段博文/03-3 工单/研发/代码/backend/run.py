"""
工单03-3 服务启动脚本。

用法：
    python run.py
可通过环境变量 APP_PORT / LLM_MODE / SCADA_MODE 覆盖配置。
"""
import uvicorn

from app import config

if __name__ == "__main__":
    uvicorn.run("app.main:app", host=config.HOST, port=config.PORT, reload=False)

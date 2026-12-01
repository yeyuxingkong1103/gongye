"""本地启动入口：python run.py 即可运行（PyCharm 右键亦可）。"""
import uvicorn

from app import config

if __name__ == "__main__":
    uvicorn.run("app.main:app", host=config.HOST, port=config.PORT, reload=False, workers=1)

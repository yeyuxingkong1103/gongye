"""工单03-1 本地路径常量：所有产物只写 wo03-1/data，不触碰 delivery 公共目录。"""
from pathlib import Path

WO = Path(__file__).resolve().parent.parent
DATA = WO / "data"
ARTIFACTS = DATA / "artifacts"
DB_PATH = DATA / "wo03-1_assets.sqlite3"

DATA.mkdir(parents=True, exist_ok=True)
ARTIFACTS.mkdir(parents=True, exist_ok=True)

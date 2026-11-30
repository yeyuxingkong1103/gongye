"""Opt-in synchronization into MySQL, MongoDB and Redis. No credentials are stored."""

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import core

parser = argparse.ArgumentParser()
parser.add_argument("--execute", action="store_true")
args = parser.parse_args()
manifest = json.loads((core.DERIVED / "manifest.json").read_text(encoding="utf-8"))
if not args.execute:
    print(
        json.dumps(
            {
                "mode": "dry-run",
                "assets": manifest["source_count"],
                "chunks": len(core.get_chunks()),
                "required_env": ["MYSQL_HOST", "MYSQL_USER", "MYSQL_PASSWORD", "MONGODB_URI", "REDIS_URL"],
                "note": "没有写入任何外部存储",
            },
            ensure_ascii=False,
        )
    )
    raise SystemExit(0)
import mysql.connector
import redis
from pymongo import MongoClient, ReplaceOne

connection = mysql.connector.connect(
    host=os.environ["MYSQL_HOST"],
    user=os.environ["MYSQL_USER"],
    password=os.environ["MYSQL_PASSWORD"],
    database=os.environ.get("MYSQL_DATABASE", "industrial_agent"),
)
cursor = connection.cursor()
cursor.execute(
    "CREATE TABLE IF NOT EXISTS assets(asset_id VARCHAR(64) PRIMARY KEY,path TEXT,source_hash CHAR(64),size_bytes BIGINT,format VARCHAR(20),category VARCHAR(128),metadata JSON)"
)
for item in manifest["source_assets"]:
    cursor.execute(
        "INSERT INTO assets VALUES(%s,%s,%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE source_hash=VALUES(source_hash),metadata=VALUES(metadata)",
        (
            item["asset_id"],
            item["path"],
            item["sha256"],
            item["size_bytes"],
            item["format"],
            item["business_category"],
            json.dumps(item, ensure_ascii=False),
        ),
    )
connection.commit()
db = MongoClient(os.environ["MONGODB_URI"]).get_database("industrial_agent")
db.chunks.create_index("chunk_id", unique=True)
db.chunks.create_index("entity_id")
db.chunks.create_index("source")
db.graph_edges.create_index([("subject", 1), ("relation", 1), ("object", 1)], unique=True)
db.chunks.bulk_write(
    [ReplaceOne({"chunk_id": row["chunk_id"]}, row, upsert=True) for row in core.get_chunks()]
)
for edge in core.get_graph():
    db.graph_edges.replace_one({k: edge[k] for k in ("subject", "relation", "object")}, edge, upsert=True)
cache = redis.Redis.from_url(os.environ["REDIS_URL"])
cache.setex("assets:" + str(manifest["source_count"]), 300, json.dumps(manifest, ensure_ascii=False))
print("Synchronization complete. Verify production access controls before deployment.")

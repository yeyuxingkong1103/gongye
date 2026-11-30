"""Local demo authentication. Never use these accounts as production IAM."""

import hashlib
import hmac
import json
import secrets
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AUTH_PATH = ROOT / "data" / "runtime" / "users.json"
TOKENS = {}


def bootstrap():
    if AUTH_PATH.exists():
        return
    AUTH_PATH.parent.mkdir(parents=True, exist_ok=True)
    users = []
    credentials = ["仅供回环地址本地演示；禁止用于生产环境。"]
    for username, role in [
        ("technician", "technician"),
        ("supervisor", "maintenance_supervisor"),
        ("expert", "expert_reviewer"),
    ]:
        password = secrets.token_urlsafe(12)
        salt = secrets.token_hex(16)
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 120000).hex()
        users.append(
            {
                "username": username,
                "role": role,
                "site_id": "East_China",
                "salt": salt,
                "password_hash": digest,
            }
        )
        credentials.append(username + "  " + password)
    AUTH_PATH.write_text(json.dumps(users, indent=2), encoding="utf-8")
    (AUTH_PATH.parent / "demo_credentials.txt").write_text("\n".join(credentials), encoding="utf-8")


def login(username, password):
    bootstrap()
    for user in json.loads(AUTH_PATH.read_text(encoding="utf-8")):
        if user["username"] != username:
            continue
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(user["salt"]), 120000).hex()
        if hmac.compare_digest(digest, user["password_hash"]):
            token = secrets.token_urlsafe(32)
            profile = {key: user[key] for key in ("username", "role", "site_id")}
            TOKENS[token] = (time.time() + 3600, profile)
            return {"token": token, "expires_in": 3600, "profile": profile}
    raise PermissionError("用户名或密码错误")


def authenticate(header):
    token = (header or "").removeprefix("Bearer ").strip()
    entry = TOKENS.get(token)
    if not entry or entry[0] < time.time():
        raise PermissionError("此操作需要登录；本地演示账号见 data/runtime/demo_credentials.txt")
    return entry[1]

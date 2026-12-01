"""B1 存量残留验证：模拟线上沙箱复用旧 SQLite（含演示账号与已签发会话）。

真实往运行中的服务数据库插入 3 个历史演示账号与 1 条未过期 session，
再真实发起 HTTP 请求，验证 login / identify 两处「存量退役」逻辑生效：
  - 账号确实仍在库中且密码正确，旧用户名登录仍 401；
  - 旧账号已签发的 token 访问 /api/auth/me 与 /api/debug/session 均 401；
  - 新注册的普通账号不受影响，仍可登录。
测试结束按标记清理插入的残留数据，不污染本地库；结果落盘 JSON。

用法: python test/b1b2_legacy_db_test.py [base_url]
"""
import hashlib
import json
import secrets
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

from b1b2_verify import CaseRunner, HttpClient, DATA_DIR

DEFAULT_BASE = "http://127.0.0.1:8899"
DB_PATH = Path(__file__).resolve().parents[1] / "coding" / "webapp" / "data" / "app.db"
# 测试自造口令，仅用于证明「即使密码正确也拒绝」；不是历史公开口令。
RESIDUAL_PASSWORD = "Residual@123"
MARKER = "__B1B2_RESIDUAL__"


class LegacyResidualSeeder:
    """真实插入/清理旧演示账号与会话，验证沙箱复用旧库的场景。"""

    LEGACY_NAMES = ("admin", "engineer", "inspector")

    def __init__(self, db_path=DB_PATH):
        """参数: db_path: 运行中服务使用的 SQLite 文件。"""
        self.db_path = Path(db_path)

    @staticmethod
    def _hash(password, salt):
        """PBKDF2-SHA256 派生，与 AuthService 同参数（12 万次）。"""
        return hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt.encode("utf-8"), 120000
        ).hex()

    def seed(self):
        """插入 3 个残留账号与 1 条有效会话，返回 (账号数, session_token)。"""
        now = datetime.utcnow().isoformat(timespec="seconds") + "Z"
        expires = (datetime.utcnow() + timedelta(hours=12)) \
            .isoformat(timespec="seconds") + "Z"
        token = "legacy_" + secrets.token_urlsafe(24)
        with sqlite3.connect(str(self.db_path)) as conn:
            for name in self.LEGACY_NAMES:
                salt = secrets.token_hex(16)
                conn.execute(
                    "INSERT OR IGNORE INTO users "
                    "(username,password_hash,salt,role,display_name,created_at) "
                    "VALUES (?,?,?,?,?,?)",
                    (name, self._hash(RESIDUAL_PASSWORD, salt), salt,
                     "admin" if name == "admin" else "inspector", MARKER, now))
            row = conn.execute(
                "SELECT id FROM users WHERE username='admin'").fetchone()
            conn.execute(
                "INSERT OR REPLACE INTO sessions "
                "(token,user_id,created_at,expires_at) VALUES (?,?,?,?)",
                (token, row[0], now, expires))
            count = conn.execute(
                "SELECT COUNT(*) FROM users WHERE display_name=?",
                (MARKER,)).fetchone()[0]
        return count, token

    def cleanup(self, token):
        """按标记删除本次插入的账号与会话（幂等，不误伤其他数据）。"""
        with sqlite3.connect(str(self.db_path)) as conn:
            conn.execute(
                "DELETE FROM sessions WHERE user_id IN "
                "(SELECT id FROM users WHERE display_name=?)", (MARKER,))
            conn.execute("DELETE FROM sessions WHERE token=?", (token,))
            conn.execute("DELETE FROM users WHERE display_name=?", (MARKER,))
        return True


class LegacyDbVerifier(CaseRunner):
    """对存量残留发起真实 HTTP 断言，并确认新账号链路未受影响。"""

    def __init__(self, base):
        """每次生成唯一普通账号，口令不写入证据。"""
        super().__init__(HttpClient(base), "b1b2_legacy_db_result.json")
        self.user = "legacyok_" + secrets.token_hex(4)
        self.password = "LegacyOk@" + secrets.token_hex(4)

    def run(self, residual_count, residual_token):
        """执行 8 个用例，返回汇总 dict。"""
        c = self.case
        for i, name in enumerate(("admin", "engineer", "inspector"), start=1):
            c("%02d 残留账号 %s（密码正确）登录被拒" % (i, name), "POST",
              "/api/auth/login",
              body={"username": name, "password": RESIDUAL_PASSWORD}, expect=401)
        c("04 残留会话访问 me 失效", "GET", "/api/auth/me",
          token=residual_token, expect=401)
        c("05 残留会话访问调试端点失效", "GET", "/api/debug/session",
          token=residual_token, expect=401)
        c("06 新账号注册不受影响", "POST", "/api/auth/register",
          body={"username": self.user, "password": self.password,
                "role": "admin"}, expect=201)
        st, payload = c("07 新账号登录成功", "POST", "/api/auth/login",
                        body={"username": self.user, "password": self.password},
                        check=lambda s, p: (s == 200 and bool(self.data(p, "token")),
                                            "签发 token"))
        token = self.data(payload, "token") or ""
        c("08 新账号身份为 inspector", "GET", "/api/auth/me", token=token,
          check=lambda s, p: (s == 200 and
                              (self.data(p, "user") or {}).get("role") == "inspector",
                              "role=inspector"))
        return self.save({"mode": "legacy SQLite residual simulation",
                          "residual_accounts_in_db": residual_count,
                          "residual_token_prefix": residual_token[:12]})


class Cli:
    """命令行封装：插入残留 → 真实验证 → 清理 → 落盘 → 返回退出码。"""

    @staticmethod
    def main(argv):
        """参数: argv: [脚本, 可选 base_url]；返回进程退出码。"""
        base = argv[1] if len(argv) > 1 else DEFAULT_BASE
        seeder = LegacyResidualSeeder()
        count, token = seeder.seed()
        try:
            result = LegacyDbVerifier(base).run(count, token)
        finally:
            seeder.cleanup(token)
        for row in result["cases"]:
            print(("PASS " if row["passed"] else "FAIL ") + row["case"] +
                  " | " + row["detail"])
        print("RESIDUAL_ACCOUNTS_IN_DB=%s (cleaned)" % count)
        print("SUMMARY %s/%s passed -> %s -> %s" %
              (result["passed"], result["total"],
               "ALL PASS" if result["all_passed"] else "HAS FAILURE",
               DATA_DIR / "b1b2_legacy_db_result.json"))
        return 0 if result["all_passed"] else 1


if __name__ == "__main__":
    sys.exit(Cli.main(sys.argv))

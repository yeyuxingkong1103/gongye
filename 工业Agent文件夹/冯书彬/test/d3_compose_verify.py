"""D3 · compose 明文口令修复的真实验证（只读复核 + docker compose config 插值）。

验证四类事实，全部来自真实命令输出，不预写结论：
1. 编排文件不再有明文 root 口令，且用 ${VAR:?} 强制注入；
2. 注入测试假值后 docker compose config 解析成功，值来自变量而非字面量；
3. 未注入时 compose 报错退出（fail-fast），不回退任何明文默认口令；
4. .env.example 仍为占位符，备份/恢复脚本与 wo4 编排仍走变量注入。

用法: python test/d3_compose_verify.py
依赖: 本机 docker compose（config 为纯客户端解析，不需要运行中的 daemon）。
"""
import json
import os
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEPLOY = ROOT / "deploy"
COMPOSE = DEPLOY / "docker-compose.yml"
ENV_EXAMPLE = DEPLOY / ".env.example"
DATA = ROOT / "test" / "data"
OUT = DATA / "d3_compose_verify.json"
# 仅用于插值的测试假值，不是任何真实凭据，也不写入仓库。
TEST_ROOT_PW = "D3_TEST_ONLY_ROOT"
TEST_APP_PW = "D3_TEST_ONLY_APP"


class ComposeVerifier:
    """执行 D3 验证并汇总逐条断言。

    属性:
        cases: 断言列表，元素为 {name, passed, detail}。
        meta: 环境与命令元数据。
    """

    def __init__(self):
        """读取待验证文件，初始化结果容器。"""
        self.cases = []
        self.meta = {"compose": str(COMPOSE.relative_to(ROOT))}
        self.compose_text = COMPOSE.read_text(encoding="utf-8")
        self.env_text = ENV_EXAMPLE.read_text(encoding="utf-8")

    def case(self, name, ok, detail=""):
        """登记一条断言。

        参数:
            name: 用例名称。
            ok: 布尔判定结果。
            detail: 真实观测值（命令输出或文件路径）。
        返回: 无。
        """
        self.cases.append({"name": name, "passed": bool(ok),
                           "detail": str(detail)[:400]})

    @staticmethod
    def docker_version():
        """获取真实 docker / compose 版本字符串。返回: 版本文本。"""
        try:
            p = subprocess.run(["docker", "compose", "version"],
                               capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=60)
            return (p.stdout or p.stderr).strip().splitlines()[0]
        except Exception as exc:  # 环境缺失时如实记录，不算通过
            return "ERR " + repr(exc)[:120]

    def run_config(self, env_file):
        """真实执行 docker compose config。

        参数: env_file: --env-file 路径（注入值或空文件）。
        返回: (returncode, stdout, stderr)。
        """
        cmd = ["docker", "compose", "-f", str(COMPOSE),
               "--env-file", str(env_file), "config"]
        env = dict(os.environ)
        # 排除宿主环境干扰，确保只由 env_file 决定是否注入。
        env.pop("MYSQL_ROOT_PASSWORD", None)
        env.pop("MYSQL_PASSWORD", None)
        p = subprocess.run(cmd, capture_output=True, text=True,
                           encoding="utf-8", errors="replace",
                           env=env, timeout=120)
        return p.returncode, p.stdout, p.stderr

    def static_checks(self):
        """静态复核：编排文件与模板内不得再出现明文口令。"""
        self.case("D01 无 MYSQL_ROOT_PASSWORD=root 字面量",
                  "MYSQL_ROOT_PASSWORD=root" not in self.compose_text)
        self.case("D02 无 MYSQL_PASSWORD=root 字面量",
                  "MYSQL_PASSWORD=root" not in self.compose_text)
        self.case("D03 root 口令使用 :? 强制注入",
                  "${MYSQL_ROOT_PASSWORD:?" in self.compose_text)
        self.case("D04 应用口令使用 :? 强制注入",
                  "${MYSQL_PASSWORD:?" in self.compose_text)
        self.case("D05 用户名保留默认值避免行为漂移",
                  "${MYSQL_USER:-root}" in self.compose_text)
        self.case("D06 数据库名保持 scadalts 不变",
                  "MYSQL_DATABASE=scadalts" in self.compose_text)
        self.case("D07 .env.example 仍为占位符且无明文 root",
                  "__INJECT_BY_VAULT__" in self.env_text
                  and "MYSQL_ROOT_PASSWORD=root" not in self.env_text,
                  "占位符行数=%d" % self.env_text.count("__INJECT_BY_VAULT__"))
        wo4 = (DEPLOY / "docker-compose.wo4.yml").read_text(encoding="utf-8")
        self.case("D08 wo4 编排走 env_file 且无明文口令",
                  "env_file: .env" in wo4
                  and "MYSQL_ROOT_PASSWORD=root" not in wo4)
        for name in ("wo4_backup.sh", "wo4_restore.sh"):
            text = (DEPLOY / name).read_text(encoding="utf-8")
            self.case("D09 %s 仍使用变量引用" % name,
                      "${MYSQL_ROOT_PASSWORD:-}" in text)

    def dynamic_checks(self):
        """真实执行 docker compose config：注入成功、未注入报错。"""
        with tempfile.TemporaryDirectory(prefix="d3-compose-") as tmp:
            injected = Path(tmp) / "injected.env"
            injected.write_text(
                "MYSQL_ROOT_PASSWORD=%s\nMYSQL_PASSWORD=%s\n"
                % (TEST_ROOT_PW, TEST_APP_PW), encoding="utf-8")
            empty = Path(tmp) / "empty.env"
            empty.write_text("", encoding="utf-8")

            rc, out, err = self.run_config(injected)
            merged = out + err
            self.meta["injected_rc"] = rc
            self.case("D10 注入测试值后 compose config 解析成功",
                      rc == 0, "rc=%d" % rc)
            self.case("D11 解析结果中 root 口令来自测试变量",
                      TEST_ROOT_PW in merged, "命中测试假值")
            self.case("D12 解析结果中应用口令来自测试变量",
                      TEST_APP_PW in merged, "命中测试假值")
            self.case("D13 解析结果不含明文 root 口令",
                      "MYSQL_ROOT_PASSWORD=root" not in merged)
            # 摘录不含测试值之外的敏感信息，仅保留关键行作证据。
            excerpt = [ln.strip() for ln in out.splitlines()
                       if "MYSQL_" in ln and ln.strip().startswith("-")]
            self.meta["injected_excerpt"] = excerpt[:6]

            rc2, out2, err2 = self.run_config(empty)
            merged2 = out2 + err2
            self.meta["failfast_rc"] = rc2
            self.case("D14 未注入口令时 compose 报错退出(fail-fast)",
                      rc2 != 0, "rc=%d" % rc2)
            self.case("D15 报错信息指向 MYSQL_ROOT_PASSWORD",
                      "MYSQL_ROOT_PASSWORD" in merged2,
                      merged2.strip()[:200])
            self.meta["failfast_message"] = merged2.strip()[:300]

    def run(self):
        """执行全部验证并落盘证据 JSON。

        返回: 结果字典（含 schema / cases / passed / total / all_passed）。
        """
        self.meta["docker"] = self.docker_version()
        self.static_checks()
        self.dynamic_checks()
        passed = sum(1 for c in self.cases if c["passed"])
        result = {
            "schema": "d3.compose_verify/v1",
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "meta": self.meta,
            "cases": self.cases,
            "passed": passed,
            "total": len(self.cases),
            "all_passed": passed == len(self.cases),
            "note": "TEST_ONLY 值为插值测试假值，不是真实凭据",
        }
        DATA.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        return result


if __name__ == "__main__":
    r = ComposeVerifier().run()
    for c in r["cases"]:
        print("%-4s %-52s %s" % ("PASS" if c["passed"] else "FAIL",
                                 c["name"], c["detail"]))
    print("TOTAL %d/%d  all_passed=%s" % (r["passed"], r["total"],
                                          r["all_passed"]))
    print("EVIDENCE " + str(OUT))

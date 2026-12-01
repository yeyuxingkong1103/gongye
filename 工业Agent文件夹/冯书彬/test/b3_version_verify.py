"""B3 专项验证：核对 wo5_gate_result.json 的 versions 全部来自真实来源。

真实读取 git 命令、源码文件、结果文件与契约 JSON 后逐项断言；
不模拟、不预置期望值。结果落盘 test/data/b3_version_verify.json。
用法：python test/b3_version_verify.py
"""
import hashlib
import json
import subprocess
from datetime import datetime
from pathlib import Path


class GitReader:
    """只读 git 命令封装，返回真实输出字符串。"""

    def __init__(self, root: Path):
        """参数: root: 项目根目录 Path。"""
        self.root = root

    def get(self, *args) -> str:
        """执行 git 子命令并返回 stdout（去除首尾空白）。"""
        return subprocess.run(["git"] + list(args), cwd=str(self.root),
                              capture_output=True, text=True,
                              timeout=10).stdout.strip()


class B3Verifier:
    """逐项校验 B3 版本关联真实值，并输出 JSON 证据。"""

    def __init__(self, root: Path = None):
        """参数: root: 项目根目录，缺省为本文件上一级。"""
        self.root = Path(root) if root else Path(__file__).resolve().parent.parent
        self.git = GitReader(self.root)
        self.results = []

    def case(self, name: str, actual, expected, detail: str = "") -> None:
        """记录一条断言：name/实际值/期望值/是否通过/说明。"""
        self.results.append({
            "name": name, "actual": str(actual), "expected": str(expected),
            "passed": actual == expected, "detail": detail})

    def sha(self, rel: str, size: int = 12) -> str:
        """计算项目内文件 SHA256 前 size 位（真实内容指纹）。"""
        data = (self.root / rel).read_bytes()
        return hashlib.sha256(data).hexdigest()[:size]

    def load(self, rel: str):
        """读取项目内 JSON 文件。"""
        with (self.root / rel).open("r", encoding="utf-8") as fh:
            return json.load(fh)

    def run(self):
        """执行全部校验并落盘，返回 (结果 dict, 通过数, 总数)。"""
        gate = self.load("test/data/wo5_gate_result.json")
        ci = self.load("test/data/wo5_ci_status.json")
        v = gate["versions"]
        head = self.git.get("rev-parse", "HEAD")

        # 1) Git 提交与 Tag 必须等于真实 git 输出
        self.case("01 git_commit_sha = HEAD 前 12 位",
                  v.get("git_commit_sha"), head[:12], "git rev-parse HEAD")
        self.case("02 git_commit_full = 完整 HEAD",
                  v.get("git_commit_full"), head, "git rev-parse HEAD")
        self.case("03 git_tag = git describe",
                  v.get("git_tag"), self.git.get("describe", "--tags", "--always"),
                  "git describe --tags --always")
        self.case("04 git_branch = main",
                  v.get("git_branch"), self.git.get("rev-parse", "--abbrev-ref", "HEAD"))

        # 2) Prompt / 知识库 / 检索配置 / 契约版本必须来自真实文件
        self.case("05 prompt 指纹 = mvp_pipeline.py",
                  v.get("prompt_version", "").split("@")[-1],
                  self.sha("coding/mvp_pipeline.py"), "PROMPT_TEMPLATE 所在文件")
        parts = [self.sha("test/data/wo3_knowledge.json"),
                 self.sha("test/data/wo5_golden_test_set.jsonl")]
        kb = hashlib.sha256("".join(parts).encode()).hexdigest()[:12]
        self.case("06 kb 组合指纹 = 知识库+Golden Set",
                  v.get("kb_version", "").split("@")[-1].split("(")[0], kb,
                  "两个真实结果文件内容指纹")
        self.case("07 dataset 版本 = dataset_meta",
                  v.get("kb_version", "").split("dataset=")[-1].rstrip(")"),
                  self.load("test/data/wo5_dataset_meta.json")["dataset_version"])
        rag = self.load("test/data/wo5_rag_eval.json")
        self.case("08 retrieval_config = 当次 RAG 评测输出",
                  v.get("retrieval_config"), rag.get("retrieval_config"),
                  "wo5_eval_rag.RagEvaluator.run() 真实输出")
        self.case("09 retrieval 指纹 = wo5_rerank.py 前 8 位",
                  v.get("retrieval_config", "").split("@")[-1].split("(")[0],
                  self.sha("coding/wo5_rerank.py", 8), "重排实现文件")
        self.case("10 contract_version = 契约 JSON",
                  v.get("contract_version"),
                  self.load("design/contracts/tools/mcp_tools_v1.json")["version"])

        # 3) 诚实声明与静态值清除
        self.case("11 模型字段带 NO_REAL_LLM",
                  v.get("model_version", "").startswith("NO_REAL_LLM"), True,
                  "不冒充真实 GPU/Qwen 版本")
        stale = ["534abf30a8b1", "Qwen-72B", "wo3-prompt-matrix-v1",
                 "wo3-ke-chunks-228", "wo5-golden-v2.0"]
        left = [s for s in stale if s in json.dumps(v, ensure_ascii=False)]
        self.case("12 旧静态版本值已清除", left, [], "旧字符串不得残留")
        self.case("13 CI commit 关联同一真实提交",
                  ci.get("commit"), v.get("git_commit_sha"), "wo5_ci_status.json")

        # 4) 门禁结论与历史归档不重写
        self.case("14 门禁结论 PASS", gate["verdict"]["verdict"], "PASS")
        archives = sorted((self.root / "test/data/archive").glob(
            "wo5_gate_result_20261127_*.json"))
        old = [json.loads(p.read_text(encoding="utf-8"))["versions"]["git_commit_sha"]
               for p in archives]
        self.case("15 历史归档仍为原始 534abf3（未重写）",
                  all(x == "534abf30a8b1" for x in old) and len(old) == 2, True,
                  "归档数=%d, 值=%s" % (len(old), old))

        passed = sum(1 for r in self.results if r["passed"])
        out = {"schema": "b3.version_verify/v1",
               "time": datetime.now().isoformat(timespec="seconds"),
               "gate_time": gate.get("time"), "head": head,
               "versions": v, "checks": self.results,
               "passed": passed, "total": len(self.results),
               "conclusion": "PASS" if passed == len(self.results) else "FAIL"}
        dest = self.root / "test/data/b3_version_verify.json"
        dest.write_text(json.dumps(out, ensure_ascii=False, indent=2),
                        encoding="utf-8")
        return out, passed, len(self.results)


if __name__ == "__main__":
    result, ok, total = B3Verifier().run()
    for r in result["checks"]:
        print("[%s] %s: %s" % ("PASS" if r["passed"] else "FAIL",
                               r["name"], r["detail"] or r["actual"]))
    print("B3_VERIFY %d/%d -> %s" % (ok, total, result["conclusion"]))
    raise SystemExit(0 if result["conclusion"] == "PASS" else 1)

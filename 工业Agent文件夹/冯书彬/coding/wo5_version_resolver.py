"""工单05 / B3：质量门禁版本关联器（运行时采集真实值，不沿用静态快照）。

背景：旧 eval_gate.py 的 versions() 把 commit / 模型 / Prompt / 知识库版本
写成硬编码字符串（如 "Qwen-72B-FP8..."、"wo3-prompt-matrix-v1"），
而本机并无真实 GPU/LLM/向量库，属"模拟值冒充真实版本"。本模块把每个字段
改为从可复核的真实来源采集，并记录来源、采集时间与告警。

采集口径（全部真实、失败即标 UNKNOWN 并记 warning，绝不编造）：
    git_commit_sha : git rev-parse HEAD（12 位短 SHA，保持下游兼容）
    git_*          : 完整 SHA / tag / branch / 工作区是否干净
    model_version  : design/manifest.json 的 proxies.llm + 生成器代理标识
    prompt_version : coding/mvp_pipeline.py 的 PROMPT_TEMPLATE 所在文件指纹
    kb_version     : 知识库与 Golden Set 文件内容指纹 + dataset_meta 版本号
    retrieval_config: 当次 RAG 评测结果里的真实配置，缺失标 UNSPECIFIED
    contract_version: design/contracts/tools/mcp_tools_v1.json 的 version 字段

诚实声明：本项目无真实 LLM / Ragas / DeepEval / 模型权重，
    model_version 一律带 NO_REAL_LLM 前缀，不冒充任何真实模型版本。
"""
import hashlib
import json
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Dict, Optional

from wo5_config import Wo5Config


class VersionResolver:
    """版本关联器：把门禁报告的 versions 字段绑定到真实运行时来源。"""

    def __init__(self, root: Optional[Path] = None,
                 rag_out: Optional[Dict] = None) -> None:
        """初始化。

        参数:
            root: 项目根目录 Path，缺省 Wo5Config.ROOT。
            rag_out: 当次 RAG 评测结果 dict，用于读取真实检索配置。
        """
        self.root = Path(root) if root else Wo5Config.ROOT
        self.rag_out = rag_out or {}
        self.warnings = []
        self.sources = {}

    # ---------- 基础工具 ----------
    def _git(self, args) -> str:
        """执行只读 git 命令；失败返回 UNKNOWN 并记录告警。"""
        try:
            proc = subprocess.run(["git"] + list(args), cwd=str(self.root),
                                  capture_output=True, text=True, timeout=10)
            if proc.returncode != 0:
                raise RuntimeError(proc.stderr.strip()[:120])
            return proc.stdout.strip()
        except Exception as exc:
            self.warnings.append("git %s 采集失败: %s" % (" ".join(args), exc))
            return "UNKNOWN"

    def _sha256(self, rel_path: str) -> str:
        """计算文件 SHA256 前 12 位；文件缺失返回 UNKNOWN 并告警。"""
        path = self.root / rel_path
        if not path.is_file():
            self.warnings.append("来源文件不存在: %s" % rel_path)
            return "UNKNOWN"
        digest = hashlib.sha256(path.read_bytes()).hexdigest()[:12]
        self.sources[rel_path] = "sha256:%s" % digest
        return digest

    def _read_json(self, rel_path: str) -> Dict:
        """读取 JSON；缺失或损坏返回空 dict 并告警，不阻断整体采集。"""
        path = self.root / rel_path
        try:
            with path.open("r", encoding="utf-8") as fh:
                return json.load(fh)
        except Exception as exc:
            self.warnings.append("读取 %s 失败: %s" % (rel_path, exc))
            return {}

    # ---------- 各字段真实采集 ----------
    def git_info(self) -> Dict:
        """采集 Git 提交、Tag、分支与工作区洁净度（全部来自 git 命令）。"""
        full = self._git(["rev-parse", "HEAD"])
        short = full[:12] if full != "UNKNOWN" else "UNKNOWN"
        status = self._git(["status", "--porcelain"])
        dirty = status not in ("", "UNKNOWN")
        return {
            "git_commit_sha": short,
            "git_commit_full": full,
            "git_tag": self._git(["describe", "--tags", "--always"]),
            "git_branch": self._git(["rev-parse", "--abbrev-ref", "HEAD"]),
            "git_dirty": dirty,
            "git_changed_files": len(status.splitlines()) if dirty else 0,
        }

    def model_info(self) -> Dict:
        """模型版本：从 manifest 的代理声明读取，明确标注无真实 LLM。"""
        manifest = self._read_json("design/manifest.json")
        proxy = (manifest.get("proxies") or {}).get("llm", "UNKNOWN")
        generator = Wo5Config.PROXIES.get("generator", "UNKNOWN")
        self.sources["design/manifest.json"] = "proxies.llm"
        return {
            "model_version": "NO_REAL_LLM|%s" % proxy,
            "generator_proxy": generator,
            "model_note": "本机无 GPU/vLLM/Qwen 权重，模型字段为代理声明而非真实模型版本",
        }

    def prompt_info(self) -> Dict:
        """Prompt 版本：真实模板文件的 SHA256 指纹（内容变更即版本变更）。"""
        rel = "coding/mvp_pipeline.py"
        digest = self._sha256(rel)
        return {
            "prompt_version": "TEMPLATE_PROMPT_CONCAT@%s" % digest,
            "prompt_source": rel,
            "prompt_note": "模板化拼接代理，无外部 LLM 与 Prompt 管理平台",
        }

    def kb_info(self) -> Dict:
        """知识库版本：知识文件 + Golden Set 内容指纹 + 数据集元数据版本。"""
        meta = self._read_json("test/data/wo5_dataset_meta.json")
        parts = [self._sha256("test/data/wo3_knowledge.json"),
                 self._sha256("test/data/wo5_golden_test_set.jsonl")]
        combined = "UNKNOWN" if "UNKNOWN" in parts else \
            hashlib.sha256("".join(parts).encode()).hexdigest()[:12]
        version = meta.get("dataset_version", "UNKNOWN")
        self.sources["test/data/wo5_dataset_meta.json"] = "dataset_version=%s" % version
        return {
            "kb_version": "KB+GOLDEN@%s(dataset=%s)" % (combined, version),
            "dataset_size": meta.get("total"),
            "kb_note": "内容指纹取自真实结果文件；无 DVC / 向量库版本服务",
        }

    def retrieval_info(self) -> Dict:
        """检索配置：取当次评测结果真实字段，缺失不硬编码。"""
        config = self.rag_out.get("retrieval_config")
        if not config:
            config = "UNSPECIFIED"
            self.warnings.append("当次 RAG 结果未提供 retrieval_config，标 UNSPECIFIED")
        return {"retrieval_config": config,
                "retrieval_source": "wo5_eval_rag.RagEvaluator.run() 输出"}

    def contract_info(self) -> Dict:
        """工具契约版本：读取真实契约 JSON 的 version 字段。"""
        rel = "design/contracts/tools/mcp_tools_v1.json"
        data = self._read_json(rel)
        version = data.get("version", "UNKNOWN")
        self.sources[rel] = "version=%s" % version
        return {"contract_version": version,
                "contract_source": rel,
                "contract_note": "v1.1 迁移版本见 migrations/，不冒充真实 MCP Server"}

    # ---------- 组装 ----------
    def resolve(self) -> Dict:
        """采集并组装门禁 versions 字段。

        返回:
            dict，包含旧版 5 个键（git_commit_sha / model_version /
            prompt_version / kb_version / retrieval_config，保持下游兼容）
            以及新增的溯源、告警与采集时间字段。
        """
        out = {}
        out.update(self.git_info())
        out.update(self.model_info())
        out.update(self.prompt_info())
        out.update(self.kb_info())
        out.update(self.retrieval_info())
        out.update(self.contract_info())
        out["collected_at"] = datetime.now().isoformat(timespec="seconds")
        out["collector"] = "wo5_version_resolver.VersionResolver@v1"
        out["sources"] = dict(self.sources)
        out["warnings"] = list(self.warnings)
        out["proxy_note"] = ("所有版本字段均为运行时真实采集；本项目无真实 "
                             "LLM/Ragas/DeepEval/向量库，值含 *_PROXY / NO_REAL_LLM 标识")
        return out


class VersionCli:
    """独立核验入口：打印当前真实版本关联结果，便于人工复核。"""

    @staticmethod
    def main() -> None:
        """运行：python wo5_version_resolver.py [--rag <rag_eval.json>]。"""
        import argparse
        ap = argparse.ArgumentParser(description="B3 版本关联真实值核验")
        ap.add_argument("--rag", default="", help="RAG 评测结果 JSON 路径")
        args = ap.parse_args()
        rag = {}
        if args.rag:
            try:
                with open(args.rag, "r", encoding="utf-8") as fh:
                    rag = json.load(fh)
            except OSError:
                pass
        print(json.dumps(VersionResolver(rag_out=rag).resolve(),
                         ensure_ascii=False, indent=2))


if __name__ == "__main__":
    VersionCli.main()

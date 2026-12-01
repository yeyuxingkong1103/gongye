"""知识库静态资产盘点生成器。

职责：读取教学知识库 zip，过滤核心 Markdown 文档，计算 SHA-256，
并按八大目录business role生成可追溯资产台账（test/asset_inventory.json）。
设计约束：单文件 <300 行；全部逻辑封装在类中；关键逻辑带注释。
"""
from __future__ import annotations

import datetime
import hashlib
import json
import zipfile
from pathlib import Path
from typing import Any, Dict, List


class AssetInventoryBuilder:
    """静态知识资产台账构建器。

    Args:
        zip_path: 知识库 zip 的绝对路径。
        output_path: 台账 JSON 输出路径。
        prefix: zip 内部根目录前缀。
    """

    # 八大目录在工程链路中的角色与处理策略（供向量库/图谱/Agent 使用）
    DIRECTORY_PROFILE: Dict[str, Dict[str, str]] = {
        "制度文件": {
            "role": "安全规则强制注入",
            "processing": "提取严禁/必须条款；作为 System Prompt 安全宪法；LOTO 首步强校验",
        },
        "故障库": {
            "role": "RAG 少样本与黄金测试集",
            "processing": "五段式案例抽取五元组入 Neo4j；提炼黑话映射；保留案例号索引",
        },
        "点检标准": {
            "role": "SCADA 阈值比对基准",
            "processing": "Markdown 表格整表入库禁止切碎；抽取正常/预警/报警区间",
        },
        "备件管理": {
            "role": "ERP 备件预占与选型",
            "processing": "物料编码结构化；建立故障代码↔备件映射；转 Mock ERP JSON",
        },
        "台账与票样": {
            "role": "工单契约与 ROI 基线",
            "processing": "解析两票法定字段；抽取设备拓扑与 MTTR/MTBF 基线",
        },
        "应急演练": {
            "role": "高危长尾故障推理链",
            "processing": "抽取级联故障因果链；提取应急响应级别判定逻辑",
        },
        "保养计划": {
            "role": "预计工时基准",
            "processing": "抽取周期维保项目与工时定额，供 Agent 预估工时",
        },
        "培训材料": {
            "role": "新员工分步引导增强",
            "processing": "抽取仪表使用与安全概念，增强维修步骤可解释性",
        },
    }

    def __init__(self, zip_path: str, output_path: str, prefix: str = "Electrical-Equipment-Maintenance-System-main/") -> None:
        self.zip_path = Path(zip_path)
        self.output_path = Path(output_path)
        self.prefix = prefix

    def _is_core_file(self, name: str) -> bool:
        """判断是否为八大业务目录下的核心 Markdown 文件。

        排除 README、resume 项目总结及非 Markdown 辅助资产。
        """
        if not name.startswith(self.prefix) or not name.endswith(".md"):
            return False
        rel = name[len(self.prefix):]
        if "/" not in rel or rel.lower() == "readme.md" or rel.lower().startswith("resume/"):
            return False
        return rel.split("/", 1)[0] in self.DIRECTORY_PROFILE

    def build(self) -> Dict[str, Any]:
        """构建完整台账字典。

        Returns:
            包含 schema、来源、汇总统计与 17 条资产明细的字典。
        """
        assets: List[Dict[str, Any]] = []
        # 按 zip 内路径稳定排序，保证多次构建结果一致（可复现）
        with zipfile.ZipFile(self.zip_path) as zf:
            names = sorted(n for n in zf.namelist() if self._is_core_file(n))
            for idx, name in enumerate(names, start=1):
                rel = name[len(self.prefix):]
                directory, filename = rel.split("/", 1)
                raw = zf.read(name)
                profile = self.DIRECTORY_PROFILE[directory]
                assets.append({
                    "asset_id": f"AST-{idx:03d}",
                    "path": rel,
                    "directory": directory,
                    "filename": filename,
                    "format": "md",
                    "bytes": len(raw),
                    "sha256": hashlib.sha256(raw).hexdigest(),
                    "source_zip": self.zip_path.name,
                    "business_role": profile["role"],
                    "engineering_handling": profile["processing"],
                    "data_status": "TEACHING_SAMPLE",
                })
        by_dir: Dict[str, int] = {}
        for item in assets:
            by_dir[item["directory"]] = by_dir.get(item["directory"], 0) + 1
        return {
            "schema": "industrial.asset_inventory/v1",
            "generated_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
            "source_zip": str(self.zip_path),
            "summary": {
                "core_document_count": len(assets),
                "directory_count": len(by_dir),
                "total_bytes": sum(a["bytes"] for a in assets),
                "by_directory": dict(sorted(by_dir.items())),
                "note": "教学示例数据；设备型号/数量/日期/人名均为虚构，正式使用须按本厂规程校核",
            },
            "assets": assets,
        }

    def save(self, payload: Dict[str, Any]) -> str:
        """将台账写入输出路径，父目录不存在时自动创建。"""
        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        self.output_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return str(self.output_path)


def main() -> None:
    """脚本入口：构建并打印台账摘要。"""
    zip_path = (
        r"D:\QQfile\人工智能NLP-工业设备故障智能诊断与工单管理Agent"
        r"\人工智能NLP-工业设备故障智能诊断与工单管理Agent\附件\知识库文件"
        r"\Electrical-Equipment-Maintenance-System-main .zip"
    )
    out = r"C:\Users\Administrator\Desktop\工业\test\asset_inventory.json"
    builder = AssetInventoryBuilder(zip_path, out)
    payload = builder.build()
    builder.save(payload)
    print(json.dumps(payload["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

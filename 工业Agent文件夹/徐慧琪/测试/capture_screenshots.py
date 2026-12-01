"""使用真实 Edge 无头浏览器批量截图，并生成带 SHA256 的证据清单。"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import struct
import subprocess
import tempfile
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ScreenshotRunner:
    """每个用例启动全新浏览器配置，确保页面路由和请求是真实发生的。"""

    def __init__(self, base_url: str, output_dir: Path) -> None:
        self.base_url = base_url.rstrip("/")
        # Edge 要求截图路径为绝对路径，中文相对路径会被其子进程错误解析。
        self.output_dir = output_dir.resolve()
        self.edge = self.find_edge()
        self.output_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def find_edge() -> Path:
        """支持 Windows 常见 Edge 路径和 PATH 中的 Linux/macOS 浏览器命令。"""
        candidates = [
            Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
            Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
        ]
        for candidate in candidates:
            if candidate.exists():
                return candidate
        for command in ("msedge", "microsoft-edge", "chromium", "google-chrome"):
            executable = shutil.which(command)
            if executable:
                return Path(executable)
        raise FileNotFoundError("未找到 Edge/Chromium；请安装浏览器或将其加入 PATH")

    def check_service(self) -> dict:
        """截图前先读取真实健康接口，避免对错误页面批量截图。"""
        with urllib.request.urlopen(f"{self.base_url}/api/health", timeout=5) as response:
            health = json.loads(response.read().decode("utf-8"))
        if health.get("status") != "UP" or health.get("knowledge", {}).get("cases", 0) < 50:
            raise RuntimeError("服务健康状态或真实案例数不符合截图条件")
        return health

    @staticmethod
    def cases() -> list[tuple[str, str, int]]:
        """15 个业务页面 + 5 个真实 API 场景，共 20 张不同截图。"""
        routes = [
            ("01_运行总览", "overview"), ("02_智能诊断", "diagnosis"),
            ("03_诊断记录", "diagnosis-records"), ("04_智能检索", "retrieval"),
            ("05_工单管理", "workorder"), ("06_工单列表", "workorder-list"),
            ("07_知识库构建", "kb"), ("08_文档解析", "kb-doc"),
            ("09_多模态识别", "kb-multimodal"), ("10_知识抽取", "kb-extract"),
            ("11_语义分块", "kb-chunk"), ("12_知识图谱", "kb-graph"),
            ("13_设备监控", "monitoring"), ("14_部署运维", "ops"),
            ("15_系统设置", "settings"),
        ]
        items = [(name, f"/index.html?view={view}", 1800) for name, view in routes]
        items.extend([
            ("16_联调成功诊断", "/verification.html?scenario=success&autorun=1", 5000),
            ("17_联调混合检索", "/verification.html?scenario=retrieval&autorun=1", 5000),
            ("18_联调安全拦截", "/verification.html?scenario=security&autorun=1", 5000),
            ("19_联调异常降级", "/verification.html?scenario=degraded&autorun=1", 5000),
            ("20_联调真实建单", "/verification.html?scenario=success&autorun=1&action=workorder", 6000),
        ])
        return items

    def capture(self, name: str, path: str, budget: int) -> dict:
        """Edge 实际加载 URL、执行 JavaScript 并保存 PNG，随后校验尺寸与哈希。"""
        target = self.output_dir / f"{name}.png"
        # 先删除同名旧图，防止 Edge 写入失败时把历史截图误判为本次成功。
        target.unlink(missing_ok=True)
        url = f"{self.base_url}{path}"
        with tempfile.TemporaryDirectory(prefix="edge-profile-", dir=ROOT / "测试") as profile:
            viewport_height = 1500 if name.startswith("20_") else 1100
            command = [
                str(self.edge), "--headless=new", "--disable-gpu", "--disable-extensions",
                "--no-first-run", "--no-default-browser-check", "--hide-scrollbars",
                "--force-device-scale-factor=1", f"--window-size=1440,{viewport_height}",
                f"--user-data-dir={profile}", f"--virtual-time-budget={budget}",
                "--run-all-compositor-stages-before-draw", f"--screenshot={target}", url,
            ]
            process = subprocess.run(command, capture_output=True, text=True, timeout=60, encoding="utf-8", errors="replace")
        if not target.exists() or target.stat().st_size < 10_000:
            raise RuntimeError(f"截图失败：{name}；Edge={process.stdout}\n{process.stderr}")
        content = target.read_bytes()
        if content[:8] != b"\x89PNG\r\n\x1a\n":
            raise RuntimeError(f"截图不是有效 PNG：{name}")
        width, height = struct.unpack(">II", content[16:24])
        if width < 1000 or height < 700:
            raise RuntimeError(f"截图尺寸异常：{name} {width}x{height}")
        return {
            "name": name, "file": target.name, "url": url, "status": "REAL_BROWSER",
            "browser": str(self.edge), "width": width, "height": height,
            "bytes": len(content), "sha256": hashlib.sha256(content).hexdigest(),
            "captured_at": datetime.now(timezone.utc).isoformat(),
        }

    def run(self) -> list[dict]:
        """顺序执行全部用例并原子写清单；任何一张失败都会使命令非零退出。"""
        health = self.check_service()
        manifest = []
        for name, path, budget in self.cases():
            evidence = self.capture(name, path, budget)
            evidence["knowledge_version"] = health["knowledge"]["version"]
            manifest.append(evidence)
            print(f"[REAL_BROWSER] {evidence['file']} {evidence['width']}x{evidence['height']} {evidence['bytes']} bytes", flush=True)
        output = {
            "status": "REAL_BROWSER",
            "service": health,
            "screenshot_count": len(manifest),
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "items": manifest,
        }
        (self.output_dir.parent / "screenshot_manifest.json").write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
        with (self.output_dir.parent / "evidence.jsonl").open("a", encoding="utf-8") as stream:
            for item in manifest:
                stream.write(json.dumps({"type": "screenshot", **item}, ensure_ascii=False) + "\n")
        return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="工业诊断平台真实浏览器截图")
    parser.add_argument("--base-url", default="http://127.0.0.1:8765")
    parser.add_argument("--output", type=Path, default=ROOT / "测试" / "截图")
    args = parser.parse_args()
    results = ScreenshotRunner(args.base_url, args.output).run()
    print(f"完成：{len(results)} 张真实浏览器截图")

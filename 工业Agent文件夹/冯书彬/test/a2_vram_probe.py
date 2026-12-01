"""工单04 任务1（A2）：真实显存占用探针。

职责：先让推理进程卸载全部模型，再逐个加载目标模型做一次预热请求，
      读取 nvidia-smi 设备占用与引擎自报的 size_vram，得到「单模型驻留」显存。
诚实声明：不同引擎/量化格式的显存不可直接比较；本探针只报实测值，
          并记录引擎自报字段与设备读数两个来源，二者差异原样保留。
"""
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "coding"))
from wo4_config import Wo4Config  # noqa: E402

OLLAMA = "http://127.0.0.1:11434"


class OllamaAdmin:
    """Ollama 管理接口封装：卸载、加载、查询驻留。"""

    def __init__(self, base: str = OLLAMA) -> None:
        """base 为 Ollama 服务地址。"""
        self.base = base.rstrip("/")

    def _post(self, path: str, payload: Dict, timeout: int = 300) -> Dict:
        """发送 JSON POST，返回解析后的响应；异常原样抛出由调用方记录。"""
        req = urllib.request.Request(
            self.base + path, data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))

    def loaded(self) -> List[Dict]:
        """返回当前驻留模型列表（含 size_vram 字节数）。"""
        with urllib.request.urlopen(self.base + "/api/ps", timeout=15) as r:
            return json.loads(r.read().decode("utf-8")).get("models", [])

    def unload_all(self) -> List[str]:
        """对每个驻留模型发 keep_alive=0 请求，使其释放显存。"""
        names = [m.get("name") for m in self.loaded()]
        for name in names:
            try:
                self._post("/api/generate", {"model": name, "keep_alive": 0})
            except Exception:
                pass
        return names

    def warmup(self, model: str, prompt: str = "ping", keep_alive: str = "5m") -> Dict:
        """加载模型并做一次极短生成，随后保持驻留以便读取显存。"""
        return self._post("/api/generate", {"model": model, "prompt": prompt,
                                            "stream": False, "options": {"num_predict": 1},
                                            "keep_alive": keep_alive})


class DeviceReader:
    """设备侧显存读数（nvidia-smi）。"""

    @staticmethod
    def used_mib() -> Optional[int]:
        """当前设备已用显存（MiB）；不可用时返回 None。"""
        try:
            out = subprocess.run(
                ["nvidia-smi", "--query-gpu=memory.used,memory.total",
                 "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=5, check=True)
            used, total = out.stdout.strip().splitlines()[0].split(",")
            return int(used.strip())
        except Exception:
            return None

    @staticmethod
    def total_mib() -> Optional[int]:
        """设备总显存（MiB）。"""
        try:
            out = subprocess.run(
                ["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=5, check=True)
            return int(out.stdout.strip().splitlines()[0].strip())
        except Exception:
            return None


class VramProbe:
    """逐模型测量「单模型驻留」显存，输出结构化证据。"""

    def __init__(self, models: List[str]) -> None:
        """models 为待测模型名列表（引擎内的模型标识）。"""
        self.admin = OllamaAdmin()
        self.models = models

    def run(self) -> Dict:
        """按「卸载全部 → 基线 → 逐个加载测量」顺序执行并汇总。"""
        unloaded = self.admin.unload_all()
        time.sleep(8)  # 等待驱动回收显存
        baseline = DeviceReader.used_mib()
        results = []
        for model in self.models:
            try:
                self.admin.warmup(model)
                time.sleep(2)
                ps = self.admin.loaded()
                entry = next((m for m in ps if m.get("name") == model), {})
                results.append({
                    "model": model,
                    "device_used_mib": DeviceReader.used_mib(),
                    "engine_size_vram_mib": round(entry.get("size_vram", 0) / 1048576)
                    if entry else None,
                    "engine_size_bytes": entry.get("size", None),
                    "ok": True,
                })
            except Exception as e:
                results.append({"model": model, "ok": False, "error": repr(e)[:300]})
            finally:
                self.admin.unload_all()
                time.sleep(6)
        return {"engine": "ollama", "unloaded_before": unloaded,
                "device_baseline_mib": baseline,
                "device_total_mib": DeviceReader.total_mib(),
                "models": results,
                "note": "device_used_mib 含驱动/桌面占用；engine_size_vram_mib 为引擎自报权重驻留"}


if __name__ == "__main__":
    """入口：默认测本机已装的两个 Qwen 模型。"""
    targets = sys.argv[1:] or ["qwen2.5:3b", "qwen25-7b:latest"]
    out = VramProbe(targets).run()
    path = Wo4Config.DATA / "a2_vram_probe.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    for m in out["models"]:
        print(f"{m['model']:20s} device={m.get('device_used_mib')}MiB "
              f"engine_vram={m.get('engine_size_vram_mib')}MiB ok={m.get('ok')}")
    print("OUT=", path)

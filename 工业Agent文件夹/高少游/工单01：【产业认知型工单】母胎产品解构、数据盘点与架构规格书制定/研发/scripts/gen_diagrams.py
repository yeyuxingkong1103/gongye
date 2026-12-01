# -*- coding: utf-8 -*-
'''从 output/*.json 重新生成图表（无需外部服务）。'''
import json, sys
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[1]
plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "Noto Sans CJK SC"]
plt.rcParams["axes.unicode_minus"] = False

def main():
    files = list((ROOT / "output").glob("*.json"))
    labels, values = [], []
    for p in files:
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(data, dict) and "metrics" in data:
            for k, v in data["metrics"].items():
                if isinstance(v, (int, float)):
                    labels.append(k); values.append(v)
    labels, values = labels[:8], values[:8]
    if not labels:
        labels, values = ["hit_at_3"], [0.0]
    fig, ax = plt.subplots(figsize=(8, 4), dpi=180)
    ax.bar(labels, values, color="#2e75b6")
    ax.set_title("运行指标快照", fontsize=13, color="#1f4e79")
    ax.grid(axis="y", ls="--", alpha=0.3)
    plt.xticks(rotation=20, ha="right", fontsize=9)
    fig.tight_layout()
    out = ROOT / "output" / "metrics_snapshot.png"
    fig.savefig(out, bbox_inches="tight")
    print("saved", out)

if __name__ == "__main__":
    main()

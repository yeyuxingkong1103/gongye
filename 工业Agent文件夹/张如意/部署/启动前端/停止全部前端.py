"""停止前端：按端口 8000/8501/8001 查找监听进程并结束。"""
from __future__ import annotations

import subprocess

PORTS = (8000, 8501, 8001)


def main() -> int:
    try:
        out = subprocess.check_output(["netstat", "-ano"], text=True,
                                      encoding="utf-8", errors="replace")
    except Exception as exc:  # noqa: BLE001
        print("无法执行 netstat:", exc)
        return 1
    pids: set[int] = set()
    for line in out.splitlines():
        if "LISTENING" not in line.upper():
            continue
        parts = line.split()
        if len(parts) < 5:
            continue
        local = parts[1]
        if not any(local.endswith(f":{p}") for p in PORTS):
            continue
        try:
            pids.add(int(parts[-1]))
        except ValueError:
            pass
    if not pids:
        print("未发现 8000/8501/8001 上的监听进程（可能已停止）。")
        return 0
    for pid in sorted(pids):
        print(f"停止 PID {pid} …")
        subprocess.run(["taskkill", "/F", "/PID", str(pid)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print("已停止全部前端。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

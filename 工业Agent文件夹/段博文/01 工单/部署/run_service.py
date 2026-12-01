"""统一服务启动器：把 stdout/stderr 直接绑定到日志文件后启动 uvicorn。

Windows 上用 Start-Process -RedirectStandardOutput 会拆分 stdout/stderr，
而 uvicorn 默认把日志写到 stderr，导致日志文件为空；
本启动器在进程内用 os.dup2 把两个标准流合并到同一日志文件，PID 即 python 本身，
便于 stop 脚本精确回收。

用法：python run_service.py <服务名> <模块路径> <端口> <日志文件>
"""
from __future__ import annotations

import os
import sys


def main() -> int:
    """绑定日志流并启动 uvicorn。"""
    if len(sys.argv) < 5:
        print("用法：python run_service.py <name> <module> <port> <logfile>")
        return 2

    name, module, port, log_path = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4]
    # 以代码目录为工作目录，保证 scada_connector / erp_eam_mock 可被导入
    sys.path.insert(0, os.getcwd())
    os.makedirs(os.path.dirname(os.path.abspath(log_path)), exist_ok=True)

    # 行缓冲追加写；1=stdout 2=stderr 全部指向同一文件
    log_fp = open(log_path, "a", encoding="utf-8", buffering=1)
    os.dup2(log_fp.fileno(), 1)
    os.dup2(log_fp.fileno(), 2)
    sys.stdout = sys.stderr = log_fp

    print(f"===== [{name}] start {module} on 127.0.0.1:{port} =====", flush=True)
    import uvicorn

    uvicorn.run(f"{module}:app", host="127.0.0.1", port=port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

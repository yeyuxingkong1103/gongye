"""稳健下载 bge-reranker-large 的 model.safetensors（单流 + 断点续传 + 多源回退）。"""
import os
import sys
import time
import urllib.request

URLS = [
    "https://hf-mirror.com/BAAI/bge-reranker-large/resolve/main/model.safetensors",
    "https://huggingface.co/BAAI/bge-reranker-large/resolve/main/model.safetensors",
]
DST = r"D:\Projects\wang\工业设备故障智能诊断与管理Agent\data\models\bge-reranker-large\model.safetensors"
EXPECTED_MB = 1100  # 粗略下限，用于判断完成


def remote_size(url: str) -> int | None:
    try:
        req = urllib.request.Request(url, method="HEAD")
        with urllib.request.urlopen(req, timeout=30) as r:
            return int(r.headers.get("Content-Length", 0)) or None
    except Exception as e:
        print(f"HEAD failed {url}: {e}", flush=True)
        return None


def download(url: str, dst: str, max_retries: int = 8) -> bool:
    for attempt in range(1, max_retries + 1):
        existing = os.path.getsize(dst) if os.path.exists(dst) else 0
        headers = {}
        if existing > 0:
            headers["Range"] = f"bytes={existing}-"
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=60) as r, open(dst, "ab") as f:
                total = existing
                last_print = time.time()
                while True:
                    chunk = r.read(1024 * 256)
                    if not chunk:
                        break
                    f.write(chunk)
                    total += len(chunk)
                    if time.time() - last_print > 5:
                        print(f"  attempt {attempt}: {total/1024/1024:.1f} MB", flush=True)
                        last_print = time.time()
            print(f"  attempt {attempt} finished, file now {os.path.getsize(dst)/1024/1024:.1f} MB", flush=True)
            if os.path.getsize(dst) >= EXPECTED_MB * 1024 * 1024:
                return True
        except Exception as e:
            print(f"  attempt {attempt} error: {e}", flush=True)
            time.sleep(3)
    return False


def main():
    os.makedirs(os.path.dirname(DST), exist_ok=True)
    for url in URLS:
        size = remote_size(url)
        print(f"Trying {url} (remote size: {size})", flush=True)
        if download(url, DST):
            final = os.path.getsize(DST)
            print(f"DONE model.safetensors = {final/1024/1024:.1f} MB from {url}", flush=True)
            sys.exit(0)
        else:
            print("  source failed, trying next...", flush=True)
    print("FAILED all sources", flush=True)
    sys.exit(1)


if __name__ == "__main__":
    main()

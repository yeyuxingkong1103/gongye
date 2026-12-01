# -*- coding: utf-8 -*-
"""异步解析管线：并发、单文档超时、指数退避重试、断点续传。"""
import json, time, hashlib
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FTimeout
from pathlib import Path
from src.parser import parse_document

MANIFEST = "manifest.json"


def _hash(path):
    return hashlib.sha1(Path(path).read_bytes()).hexdigest()[:16]


def run_batch(paths, out_dir, workers=4, timeout_s=30, retries=2):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = out_dir / MANIFEST
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    errors_path = out_dir / "parse_errors.jsonl"
    done, failed = [], []

    def task(p):
        p = Path(p)
        h = _hash(p)
        if manifest.get(str(p), {}).get("hash") == h and manifest[str(p)].get("status") == "done":
            return {"path": str(p), "status": "skipped"}
        last = None
        for attempt in range(retries + 1):
            try:
                with ThreadPoolExecutor(max_workers=1) as ex:
                    fut = ex.submit(parse_document, p)
                    doc = fut.result(timeout=timeout_s)
                if doc.get("error") and not doc.get("text"):
                    raise RuntimeError(doc["error"])
                return {"path": str(p), "status": "done", "hash": h, "doc": doc, "attempt": attempt + 1}
            except (FTimeout, Exception) as e:
                last = str(e) or "timeout"
                time.sleep(min(2 ** attempt * 0.1, 1.0))
        raise RuntimeError(last)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(task, p): p for p in paths}
        for fut, p in futures.items():
            try:
                r = fut.result()
            except Exception as e:
                failed.append({"path": str(p), "error": str(e)})
                continue
            if r["status"] != "skipped":
                manifest[str(p)] = {"hash": r.get("hash"), "status": "done", "attempt": r.get("attempt")}
            done.append(r)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    with open(errors_path, "w", encoding="utf-8") as f:
        for e in failed:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
    return {"total": len(paths), "done": len([d for d in done if d["status"] == "done"]),
            "skipped": len([d for d in done if d["status"] == "skipped"]),
            "failed": len(failed), "errors": failed}

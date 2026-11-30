import argparse
import json
import time
from pathlib import Path

import cv2
from rapidocr_onnxruntime import RapidOCR

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "source_recognition"


def main():
    jobs = json.loads((OUT / "ocr_jobs.json").read_text(encoding="utf-8"))
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", type=int, default=0)
    parser.add_argument("--end", type=int, default=len(jobs))
    args = parser.parse_args()
    engine = RapidOCR(
        det_use_cuda=False,
        cls_use_cuda=False,
        rec_use_cuda=False,
        intra_op_num_threads=2,
        inter_op_num_threads=2,
    )
    for i, job in enumerate(jobs):
        if i < args.start or i >= args.end:
            continue
        dest = Path(job["out"])
        if dest.exists():
            continue
        started = time.perf_counter()
        img = cv2.imdecode(
            __import__("numpy").fromfile(job["image"], dtype=__import__("numpy").uint8), cv2.IMREAD_COLOR
        )
        if img.shape[1] > 2000:
            img = cv2.resize(img, None, fx=2000 / img.shape[1], fy=2000 / img.shape[1])
        try:
            result, elapsed = engine(img)
            lines = [
                {"box": box, "text": text, "confidence": float(score), "needs_review": float(score) < 0.9}
                for box, text, score in (result or [])
            ]
            record = {
                **job,
                "lines": lines,
                "elapsed_seconds": round(time.perf_counter() - started, 3),
                "ocr_engine": "rapidocr-onnxruntime 1.4.4",
                "source_status": "OCR_NOT_EXPERT_REVIEWED",
            }
        except Exception as exc:
            record = {**job, "lines": [], "error": str(exc), "status": "ERROR"}
        dest.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        print("%d/%d %.1fs %s" % (i + 1, len(jobs), time.perf_counter() - started, dest.name), flush=True)
    combined = []
    if any(not Path(job["out"]).exists() for job in jobs):
        return
    for job in jobs:
        record = json.loads(Path(job["out"]).read_text(encoding="utf-8"))
        combined.append(
            "## "
            + str(job.get("source_pdf", job.get("source_image")))
            + " PAGE "
            + str(job.get("page", ""))
            + "\n"
            + "\n".join(x["text"] for x in record.get("lines", []))
        )
    (OUT / "all_ocr_text.md").write_text("\n\n".join(combined), encoding="utf-8")


if __name__ == "__main__":
    main()

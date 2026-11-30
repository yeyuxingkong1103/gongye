from __future__ import annotations

import hashlib
import json
import unicodedata
from pathlib import Path

import pymupdf as fitz
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "原始资料"
OUT = ROOT / "docs" / "source_recognition"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    summary, ocr_jobs = [], []
    for index, path in enumerate(sorted(RAW.glob("*.pdf")), 1):
        doc = fitz.open(path)
        folder = OUT / f"pdf_{index:02d}"
        folder.mkdir(exist_ok=True)
        pages = []
        for page in doc:
            plain = unicodedata.normalize("NFKC", page.get_text()).replace(chr(1), "")
            images = page.get_images(full=True)
            layout = page.get_text("dict", flags=fitz.TEXT_PRESERVE_IMAGES)
            for block_index, block in enumerate(layout.get("blocks", [])):
                if isinstance(block.get("image"), bytes):
                    raw = block.pop("image")
                    image_file = folder / (
                        "p%03d-image-%02d.%s" % (page.number + 1, block_index, block.get("ext", "png"))
                    )
                    image_file.write_bytes(raw)
                    block["image_file"] = str(image_file.relative_to(ROOT))
            tables = []  # table text and positions remain in layout; raster tables go through OCR
            record = {
                "page": page.number + 1,
                "text": plain,
                "width": page.rect.width,
                "height": page.rect.height,
                "tables": tables,
                "image_count": len(images),
                "layout": layout,
            }
            (folder / ("p%03d.json" % (page.number + 1))).write_text(
                json.dumps(record, ensure_ascii=False, indent=2, default=lambda value: "<binary>"),
                encoding="utf-8",
            )
            png = folder / ("p%03d.png" % (page.number + 1))
            page.get_pixmap(matrix=fitz.Matrix(1.6, 1.6)).save(png)
            if images or len(plain.strip()) < 120:
                ocr_jobs.append(
                    {
                        "source_pdf": path.name,
                        "page": page.number + 1,
                        "image": str(png),
                        "out": str(folder / ("p%03d-ocr.json" % (page.number + 1))),
                    }
                )
            pages.append(
                {
                    "page": page.number + 1,
                    "chars": len(plain),
                    "image_count": len(images),
                    "tables": len(tables),
                }
            )
        summary.append(
            {"name": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "pages": pages}
        )
        print(str(path.name) + ": " + str(len(doc)) + " pages", flush=True)
    thumbs = []
    for index, path in enumerate(sorted((RAW / "附件" / "原型界面").glob("*.png"))):
        im = Image.open(path).convert("RGB")
        ocr_jobs.append(
            {
                "source_image": path.name,
                "image": str(path),
                "out": str(OUT / ("prototype-%02d.json" % (index + 1))),
            }
        )
        im.thumbnail((440, 280))
        tile = Image.new("RGB", (470, 320), "white")
        tile.paste(im, ((470 - im.width) // 2, 0))
        font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 14)
        ImageDraw.Draw(tile).text((8, 286), ("%02d " % (index + 1)) + path.stem, fill="#172b2a", font=font)
        thumbs.append(tile)
    sheet = Image.new("RGB", (940, 320 * ((len(thumbs) + 1) // 2)), "#e8efec")
    for i, thumb in enumerate(thumbs):
        sheet.paste(thumb, ((i % 2) * 470, (i // 2) * 320))
    sheet.save(OUT / "prototype-contact-sheet.jpg")
    (OUT / "pdf_inventory.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (OUT / "ocr_jobs.json").write_text(json.dumps(ocr_jobs, ensure_ascii=False, indent=2), encoding="utf-8")
    print("OCR jobs: " + str(len(ocr_jobs)))


if __name__ == "__main__":
    main()

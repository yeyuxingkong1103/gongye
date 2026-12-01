# -*- coding: utf-8 -*-
'''用 OpenCV 将截图合成为演示视频（每张 2.2s，淡入淡出）。'''
import shutil, tempfile
from pathlib import Path
import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SHOTS = ROOT / "output" / "shots"
OUT = ROOT / "output" / "demo.mp4"
FPS = 25
HOLD = 2.2

def imread_zh(path):
    data = np.fromfile(str(path), dtype=np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_COLOR)

def main():
    files = sorted(SHOTS.glob("*.png"))
    if not files:
        print("no shots")
        return
    frames = [imread_zh(f) for f in files]
    frames = [f for f in frames if f is not None]
    if not frames:
        print("no readable shots")
        return
    h, w = frames[0].shape[:2]
    tmp = Path(tempfile.gettempdir()) / "ifd_demo.mp4"
    vw = cv2.VideoWriter(str(tmp), cv2.VideoWriter_fourcc(*"mp4v"), FPS, (w, h))
    for img in frames:
        if img.shape[:2] != (h, w):
            img = cv2.resize(img, (w, h))
        for _ in range(int(FPS * HOLD)):
            vw.write(img)
    vw.release()
    shutil.move(str(tmp), str(OUT))
    print("saved", OUT, len(frames), "pages")

if __name__ == "__main__":
    main()

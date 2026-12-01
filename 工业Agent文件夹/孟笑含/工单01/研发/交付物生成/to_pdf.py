# -*- coding: utf-8 -*-
"""把 .docx / .xlsx 转成 .pdf（Windows + MS Word COM 自动化）。

用途：工单验收要求交付物 1、4 必须同时提供 .pdf；
本机未装 LibreOffice，故用已安装的 MS Office Word 做无头转换。

健壮性处理：
  1) 转换前检查目标 pdf 是否被占用（被占用直接报错，避免 Word 无响应后挂死）；
  2) 每次转换使用独立 Word 实例（DispatchEx），结束即 Quit + COM 释放；
  3) 失败时输出原因，不阻塞批量调用。

用法：python to_pdf.py <file1> [file2] ...
"""
import os
import sys


def _remove_if_exists(path):
    try:
        if os.path.exists(path):
            os.remove(path)
    except OSError:
        raise RuntimeError("目标文件被占用，无法覆盖：%s（请关闭已打开的 PDF/Word）" % path)


def convert(path):
    import win32com.client as win32  # noqa
    path = os.path.abspath(path)
    out = os.path.splitext(path)[0] + ".pdf"
    if not os.path.exists(path):
        raise RuntimeError("源文件不存在：%s" % path)
    _remove_if_exists(out)

    word = win32.DispatchEx("Word.Application")
    try:
        word.Visible = False
        word.DisplayAlerts = 0
        doc = word.Documents.Open(path, ReadOnly=True, Visible=False)
        try:
            doc.SaveAs(out, FileFormat=17)  # 17 = wdFormatPDF
        finally:
            doc.Close(SaveChanges=0)
    finally:
        word.Quit()
        del word
    return out


if __name__ == "__main__":
    failed = 0
    for p in sys.argv[1:]:
        try:
            o = convert(p)
            print("OK", o)
        except Exception as e:  # noqa: BLE001
            failed += 1
            print("FAIL", p, e)
    sys.exit(1 if failed else 0)

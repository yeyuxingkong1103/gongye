# -*- coding: utf-8 -*-
"""把 .docx / .xlsx 转成 .pdf（Windows + MS Word COM 自动化）。

用途：工单验收要求交付物 1、4 必须同时提供 .pdf；
本机未装 LibreOffice，故用已安装的 MS Office Word 做无头转换（PageSetup 设为横向/纵向 + 打印区域）。

用法：python to_pdf.py <file1> [file2] ...
"""
import os
import sys


def convert(path):
    import win32com.client as win32  # noqa
    path = os.path.abspath(path)
    out = os.path.splitext(path)[0] + ".pdf"
    word = win32.DispatchEx("Word.Application")
    word.Visible = False
    word.DisplayAlerts = 0
    try:
        doc = word.Documents.Open(path, ReadOnly=False, Visible=False)
        doc.SaveAs(out, FileFormat=17)  # 17 = wdFormatPDF
        doc.Close(SaveChanges=0)
    finally:
        word.Quit()
    return out


if __name__ == "__main__":
    for p in sys.argv[1:]:
        try:
            o = convert(p)
            print("OK", o)
        except Exception as e:  # noqa: BLE001
            print("FAIL", p, e)

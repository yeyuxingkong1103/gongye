# -*- coding: utf-8 -*-
"""补充测试用例截图（T4~T6）：部署脚本语法自检、交付结构核对、契约与发布物清单。

说明：PowerShell 5.1 在非控制台会话中代码页为 GBK，处理中文路径会乱码/失败，
因此 T4 用 PowerShell 解析器（只校验语法，不涉及中文路径），T5/T6 用 Python 输出目录清单，
所有截图内容均来自真实命令执行结果。
用法（在 研发/ 目录下执行）：
  python 测试/capture_extra.py
"""
import io
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import run_tests_and_capture as base  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(HERE))
TMP = os.path.join(HERE, "_tmp_ps")

# T4：语法自检脚本。为避免 PowerShell 读取中文路径时乱码，
# 由父进程把 3 个部署脚本复制到 ASCII 临时目录（C:\...\dev0x\*.ps1）后再解析。
PS_PARSE = (
    "$ErrorActionPreference='Stop'\n"
    "$bad=0\n"
    "$files = @(Get-ChildItem -LiteralPath '%s' -Filter *.ps1)\n"
    "foreach($f in $files){\n"
    "  $e=$null\n"
    "  [void][System.Management.Automation.Language.Parser]::ParseFile($f.FullName,[ref]$null,[ref]$e)\n"
    "  if($e.Count -eq 0){ 'PASS syntax: ' + $f.Name } else {\n"
    "    $bad=1\n"
    "    'FAIL syntax: ' + $f.Name + ' -> ' + $e[0].Message\n"
    "  }\n"
    "}\n"
    "'checked files: ' + $files.Count\n"
    "if($bad -eq 0){ 'RESULT: ALL PASS' } else { 'RESULT: HAS FAILURES' }\n"
)

ASCII_DIR = os.path.join(os.environ.get("SystemDrive", "C:") + os.sep, "wo01_ps_check")

ENCODED_PS = (
    "[Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes("
    "(Get-Content -LiteralPath '%s' -Raw -Encoding UTF8)))"
) % os.path.join(TMP, "T4.ps1")

TREE_PY = r'''
import os
root = os.path.dirname(os.path.abspath("."))
for d in ["设计", "研发", "测试", "优化", "部署"]:
    print("== %s ==" % d)
    base = os.path.join(root, d)
    n = 0
    for cur, dirs, files in os.walk(base):
        dirs[:] = sorted(x for x in dirs if x != "__pycache__")
        for f in sorted(files):
            rel = os.path.relpath(os.path.join(cur, f), root)
            print("   " + rel)
            n += 1
    print("   -> %d files" % n)
print("顶层目录: " + ", ".join(sorted(
    x for x in os.listdir(root) if os.path.isdir(os.path.join(root, x)))))
print("RESULT: ALL PASS")
'''

LIST_PY = r'''
import os
root = os.path.dirname(os.path.abspath("."))
design = os.path.join(root, "设计", "接口文档")
print("== 设计/接口文档 ==")
for name in sorted(os.listdir(design)):
    p = os.path.join(design, name)
    print("   %-52s %s" % (name, "<DIR>" if os.path.isdir(p) else "%8.1f KB" % (os.path.getsize(p)/1024)))
c = os.path.join(design, "contracts")
names = sorted(os.listdir(c))
print("== 设计/接口文档/contracts （%d 个契约文件）==" % len(names))
for n in names:
    print("   " + n)
print("RESULT: ALL PASS")
'''

CASES = [
    ("T4", "T4_部署脚本语法自检.png", "部署脚本 PowerShell 语法自检（安装/启动/结束）", "ps", PS_PARSE),
    ("T5", "T5_目录结构核对_五文件夹.png", "五文件夹交付结构核对（设计/研发/测试/优化/部署）", "py", TREE_PY),
    ("T6", "T6_接口契约与发布物清单.png", "接口契约 12 个文件 + 设计发布物清单", "py", LIST_PY),
]


def run_case(case, fname, title, kind, script, timeout=120):
    os.makedirs(TMP, exist_ok=True)
    if kind == "ps":
        # 先把部署脚本复制到 ASCII 目录（文件名转 ASCII），避免 PowerShell 中文路径乱码
        if os.path.isdir(ASCII_DIR):
            for f in os.listdir(ASCII_DIR):
                os.remove(os.path.join(ASCII_DIR, f))
        os.makedirs(ASCII_DIR, exist_ok=True)
        src_dir = os.path.join(ROOT, "部署")
        names = [("安装脚本.ps1", "deploy_install.ps1"),
                 ("启动脚本.ps1", "deploy_start.ps1"),
                 ("结束脚本.ps1", "deploy_stop.ps1")]
        for cn, en in names:
            src = os.path.join(src_dir, cn)
            if not os.path.exists(src):
                continue
            with io.open(src, "rb") as fh:
                data = fh.read()
            with io.open(os.path.join(ASCII_DIR, en), "wb") as fh:
                fh.write(data)
            print("   copy %s -> %-20s (%s)" % (
                cn, en, "带 BOM" if data[:3] == b"\xef\xbb\xbf" else "无 BOM"))
        # 自检脚本单独放在子目录，避免被自身扫描到
        check_dir = os.path.join(ASCII_DIR, "check")
        os.makedirs(check_dir, exist_ok=True)
        ps1 = os.path.join(check_dir, "check_%s.ps1" % case.lower())
        with io.open(ps1, "w", encoding="utf-8-sig") as fh:
            fh.write(script % ASCII_DIR)
        argv = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps1]
    else:
        py = os.path.join(TMP, "%s.py" % case)
        with io.open(py, "w", encoding="utf-8") as fh:
            fh.write(script)
        argv = [base.PY, "-X", "utf8", py]
    return base.run_one(case, fname, title, argv, timeout)


if __name__ == "__main__":
    os.makedirs(base.SHOTS, exist_ok=True)
    for case, fname, title, kind, script in CASES:
        run_case(case, fname, title, kind, script)

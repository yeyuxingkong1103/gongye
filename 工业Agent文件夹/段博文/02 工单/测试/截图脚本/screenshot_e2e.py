# -*- coding: utf-8 -*-
"""
端到端截图脚本：用真实浏览器复现 5 个预置 Badcase 并留证
========================================================
前提：Streamlit 工作台已启动在 http://127.0.0.1:18501

产出（写入 测试/测试图片/）：
    01_白盒工作台首页.png
    02_ERR04问答与Top3召回.png
    03_ERR02短码漂移.png
    04_KM1接触器召回.png
    05_BF红灯总线故障.png
    06_Badcase打标成功.png
    07_超纲问题未命中与通用建议.png
    08_评测汇总输出.png（渲染 研发/代码/data/eval_results/eval_summary.json）
    09_并发压测输出.png（渲染 优化/并发压测输出.txt）
    10_验收与单测输出.png（渲染 测试 下的验收/单测结果文件）
"""
import html
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent.parent      # 02 工单
OUT_DIR = ROOT / "测试" / "测试图片"
URL = "http://127.0.0.1:18501"


def term_html(title: str, subtitle: str, text: str) -> str:
    """把真实命令输出渲染成深色终端页面，便于截图留证。"""
    return f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<style>
 body{{margin:0;background:#0d1117;color:#c9d1d9;font-family:Consolas,"Microsoft YaHei",monospace}}
 header{{padding:18px 28px;background:#161b22;border-bottom:2px solid #1f6feb}}
 h1{{margin:0;font-size:19px;color:#e6edf3}} .sub{{color:#8b949e;font-size:12px;margin-top:6px}}
 pre{{margin:0;padding:18px 28px;font-size:13px;line-height:1.6;white-space:pre-wrap}}
</style></head><body><header><h1>{html.escape(title)}</h1>
<div class="sub">{html.escape(subtitle)}</div></header><pre>{html.escape(text)}</pre></body></html>"""


def click_preset(page, tag: str):
    """点击某个预置 Badcase 按钮，并等待右侧白盒卡片渲染完成。"""
    page.get_by_role("button", name=tag, exact=True).click()
    # 等待结果区出现"端到端耗时"指标（说明本次问答已完成）
    page.wait_for_selector("text=端到端耗时", timeout=60000)
    page.wait_for_timeout(1800)   # 等待卡片动画与指标刷新


def shot_term(page, title: str, subtitle: str, text: str, name: str):
    """渲染终端文本并截图。"""
    page.set_content(term_html(title, subtitle, text), wait_until="load")
    page.wait_for_timeout(300)
    page.screenshot(path=str(OUT_DIR / name), full_page=True)
    print("[OK]", name)


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    summary = (ROOT / "研发" / "代码" / "data" / "eval_results" / "eval_summary.json").read_text(encoding="utf-8")
    load_text = (ROOT / "优化" / "并发压测输出.txt").read_text(encoding="utf-8")
    accept_text = (ROOT / "测试" / "验收脚本" / "acceptance_output.txt").read_text(encoding="utf-8")
    unit_text = (ROOT / "测试" / "单元测试结果.txt").read_text(encoding="utf-8")

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1680, "height": 1200})
        page.goto(URL, wait_until="networkidle")
        # 首屏需要等索引构建完成（页面出现"尚未提问"即表示管线就绪）
        page.wait_for_selector("text=尚未提问", timeout=180000)
        page.wait_for_timeout(1200)
        page.screenshot(path=str(OUT_DIR / "01_白盒工作台首页.png"), full_page=True)
        print("[OK] 01 首页")

        shots = [("ERR04", "02_ERR04问答与Top3召回.png"),
                 ("ERR02", "03_ERR02短码漂移.png"),
                 ("KM1", "04_KM1接触器召回.png"),
                 ("BF红灯", "05_BF红灯总线故障.png")]
        for tag, name in shots:
            click_preset(page, tag)
            page.screenshot(path=str(OUT_DIR / name), full_page=True)
            print("[OK]", name)

        # 打标：滚动到打标区，点击"语义漂移"按钮，页面出现 toast 与计数
        page.mouse.wheel(0, 700)
        page.wait_for_timeout(800)
        page.get_by_role("button", name="🚩 故障码语义漂移").click()
        page.wait_for_timeout(1800)
        page.screenshot(path=str(OUT_DIR / "06_Badcase打标成功.png"), full_page=True)
        print("[OK] 06 打标")

        # 07 超纲问题：知识库无对应内容，验证"未命中"表现
        page.get_by_label("输入问题").fill("今天车间食堂几点开饭？")
        page.get_by_role("button", name="发送").click()
        page.wait_for_selector("text=端到端耗时", timeout=60000)
        page.wait_for_timeout(1800)
        page.screenshot(path=str(OUT_DIR / "07_超纲问题未命中与通用建议.png"), full_page=True)
        print("[OK] 07 超纲问题")

        # 08-10 渲染真实评测/压测/验收输出
        shot_term(page, "100 条黄金测试集 · 基线评测汇总",
                  "python scripts/eval_mvp_pipeline.py · 命中判定=文档+章节+核心实体",
                  summary, "08_评测汇总输出.png")
        shot_term(page, "异步并发压测输出", "python scripts/load_test.py · 4/8/16/32 并发逐级加压",
                  load_text, "09_并发压测输出.png")
        shot_term(page, "验收脚本 + 单元测试输出", "acceptance_check.py（11 项）与 pytest（11 个用例）",
                  accept_text + "\n\n" + unit_text, "10_验收与单测输出.png")

        browser.close()
    time.sleep(0.5)
    print("[DONE] 截图已输出到", OUT_DIR)


if __name__ == "__main__":
    sys.exit(main())


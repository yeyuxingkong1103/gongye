"""Headless browser smoke test using the installed Chrome channel."""
import json
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'reports' / 'screenshots'
URL = 'http://127.0.0.1:8765'


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    checks = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel='chrome', headless=True)
        for name, width, height in [('desktop', 1440, 1000), ('mobile', 390, 844)]:
            page = browser.new_page(viewport={'width': width, 'height': height}, device_scale_factor=1)
            page.goto(URL, wait_until='networkidle')
            page.screenshot(path=str(OUT / f'{name}.png'), full_page=True)
            page.get_by_label('故障描述').fill('ERR04变频器报警')
            page.get_by_role('button', name='开始诊断').click()
            page.wait_for_timeout(500)
            checks.append({'viewport': name, 'title': page.title(), 'body_text': page.locator('body').inner_text()[:400], 'scroll_width': page.evaluate('document.documentElement.scrollWidth'), 'viewport_width': width, 'diagnosis_rendered': page.locator('#answerArea h3').count() > 0})
            page.close()
        browser.close()
    result = {'status': 'PASS' if all(item['scroll_width'] <= item['viewport_width'] and item['diagnosis_rendered'] for item in checks) else 'FAIL', 'checks': checks, 'screenshots': [str(path) for path in sorted(OUT.glob('*.png'))]}
    (ROOT / 'reports' / 'browser_acceptance.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()

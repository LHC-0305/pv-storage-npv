"""Capture a screenshot of the running Streamlit app (optional dev utility).

Requires: pip install playwright && playwright install chromium
Usage:
    streamlit run app.py --server.port 8501
    python scripts/capture_screenshot.py --url http://localhost:8501 --out docs/screenshot.png
"""
from __future__ import annotations

import argparse
import time

from playwright.sync_api import sync_playwright


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://localhost:8501")
    parser.add_argument("--out", default="docs/screenshot.png")
    parser.add_argument("--width", type=int, default=1600)
    parser.add_argument("--height", type=int, default=1080)
    args = parser.parse_args()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(
            viewport={"width": args.width, "height": args.height}, device_scale_factor=1
        )
        page.goto(args.url, wait_until="networkidle", timeout=90000)
        page.wait_for_selector("text=推荐方案", timeout=90000)
        page.wait_for_selector(".js-plotly-plot", timeout=90000)
        page.wait_for_selector('[data-testid="stDataFrame"]', timeout=90000)
        time.sleep(4)
        page.screenshot(path=args.out, full_page=False)
        charts = page.locator(".js-plotly-plot").count()
        tables = page.locator('[data-testid="stDataFrame"]').count()
        print(f"Saved {args.out} (charts={charts}, tables={tables})")
        browser.close()


if __name__ == "__main__":
    main()

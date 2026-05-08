import asyncio
import base64
import os
import sys
from datetime import datetime

try:
    from playwright.async_api import async_playwright
except ImportError:
    print("ERROR: playwright not installed. Run: pip install playwright && playwright install chromium")
    sys.exit(1)

URL = "https://fred.stlouisfed.org/series/T10Y2Y"
OUTPUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "output")


async def scrape_fred():
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d")
    captured_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    chart_b64 = None
    meta_html = ""

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage"],
        )
        context = await browser.new_context(
            viewport={"width": 1920, "height": 1080},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
        )
        page = await context.new_page()

        print(f"  Navigating to {URL} ...")
        await page.goto(URL, wait_until="domcontentloaded", timeout=60000)

        # Dismiss cookie/consent banners if present
        for selector in [
            "#onetrust-accept-btn-handler",
            "button:text('Accept All')",
            "button:text('Accept')",
            "button:text('I Accept')",
        ]:
            try:
                btn = page.locator(selector).first
                await btn.wait_for(state="visible", timeout=3000)
                print("  Consent dialog found — dismissing.")
                await btn.click()
                await page.wait_for_timeout(1500)
                break
            except Exception:
                pass

        # Wait for the fullscreen chart container
        chart_locator = page.locator("#fullscreen-container")
        try:
            await chart_locator.wait_for(state="visible", timeout=45000)
        except Exception:
            print("  WARNING: #fullscreen-container not visible; attempting screenshot anyway.")

        print("  Waiting for chart to render ...")
        await page.wait_for_timeout(5000)

        print("  Capturing #fullscreen-container ...")
        try:
            screenshot_bytes = await chart_locator.screenshot(type="png")
            chart_b64 = base64.b64encode(screenshot_bytes).decode("utf-8")
        except Exception as e:
            print(f"  ERROR capturing chart: {e}")

        # Extract series metadata row inner HTML
        print("  Extracting #series-meta-row ...")
        try:
            meta_locator = page.locator("#series-meta-row")
            await meta_locator.wait_for(state="visible", timeout=15000)
            meta_html = await meta_locator.inner_html()
        except Exception as e:
            print(f"  WARNING: could not extract #series-meta-row: {e}")

        await browser.close()

    chart_section = ""
    if chart_b64:
        chart_section = f"""
  <section>
    <h2>T10Y2Y — 10-Year Treasury Constant Maturity Minus 2-Year Treasury Constant Maturity</h2>
    <div class="chart-wrapper">
      <img src="data:image/png;base64,{chart_b64}" alt="T10Y2Y Chart" />
    </div>
  </section>
"""

    meta_section = ""
    if meta_html:
        meta_section = f"""
  <section>
    <h2>Series Attributes</h2>
    <div class="meta-wrapper">
      {meta_html}
    </div>
  </section>
"""

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>FRED T10Y2Y &mdash; {captured_at}</title>
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      background: #0d1117;
      color: #c9d1d9;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif;
      display: flex;
      flex-direction: column;
      align-items: center;
      padding: 32px 16px;
      gap: 40px;
    }}
    header {{ text-align: center; }}
    h1 {{
      font-size: 1.6rem;
      font-weight: 600;
      color: #58a6ff;
      margin-bottom: 6px;
    }}
    .meta {{ font-size: 0.85rem; color: #8b949e; }}
    section {{
      width: 100%;
      max-width: 1920px;
    }}
    h2 {{
      font-size: 1.1rem;
      font-weight: 600;
      color: #79c0ff;
      margin-bottom: 10px;
      padding-left: 4px;
    }}
    .chart-wrapper {{
      background: #161b22;
      border: 1px solid #30363d;
      border-radius: 8px;
      padding: 12px;
    }}
    .chart-wrapper img {{
      display: block;
      max-width: 100%;
      height: auto;
      border-radius: 4px;
    }}
    .meta-wrapper {{
      background: #161b22;
      border: 1px solid #30363d;
      border-radius: 8px;
      padding: 16px;
      font-size: 0.9rem;
      line-height: 1.6;
      color: #c9d1d9;
      overflow-x: auto;
    }}
    .meta-wrapper a {{ color: #58a6ff; text-decoration: none; }}
    .meta-wrapper a:hover {{ text-decoration: underline; }}
    footer {{ font-size: 0.75rem; color: #6e7681; padding-bottom: 16px; }}
  </style>
</head>
<body>
  <header>
    <h1>FRED — T10Y2Y Yield Spread</h1>
    <p class="meta">Captured from fred.stlouisfed.org &bull; {captured_at}</p>
  </header>
{chart_section}
{meta_section}
  <footer>Source: fred.stlouisfed.org &mdash; generated by scrape_FredT10Y2Y.py</footer>
</body>
</html>
"""

    html_path = os.path.join(OUTPUT_DIR, f"fred_t10y2y_{timestamp}.html")
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(html)

    print(f"\nSaved: {html_path}")
    return html_path


if __name__ == "__main__":
    asyncio.run(scrape_fred())
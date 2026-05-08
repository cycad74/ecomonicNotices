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

OUTPUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "output")

CHARTS = [
    ("$SOX — PHLX Semiconductor Index",       "https://stockcharts.com/sc3/ui/?s=%24SOX"),
    ("SOXX — iShares Semiconductor ETF",       "https://stockcharts.com/sc3/ui/?s=SOXX"),
    ("$VIX — CBOE Volatility Index",           "https://stockcharts.com/sc3/ui/?s=%24VIX"),
    ("EEM — iShares MSCI Emerging Markets",    "https://stockcharts.com/sc3/ui/?s=EEM"),
    ("$USD — US Dollar Index",                 "https://stockcharts.com/sc3/ui/?s=%24USD"),
    ("$UST2Y — 2-Year Treasury Yield",         "https://stockcharts.com/sc3/ui/?s=%24UST2Y"),
    ("$UST10Y — 10-Year Treasury Yield",       "https://stockcharts.com/sc3/ui/?s=%24UST10Y"),
    ("$UST20Y — 20-Year Treasury Yield",       "https://stockcharts.com/sc3/ui/?s=%24UST20Y"),
    ("$WTIC — WTI Crude Oil",                  "https://stockcharts.com/sc3/ui/?s=%24WTIC"),
    ("$BRENT — Brent Crude Oil",               "https://stockcharts.com/sc3/ui/?s=%24BRENT"),
    ("$GOLD — Gold",                           "https://stockcharts.com/sc3/ui/?s=%24GOLD"),
    ("$$CPI — Consumer Price Index",           "https://stockcharts.com/sc3/ui/?s=%24%24CPI"),
    ("$$NAPMPMI — ISM Manufacturing PMI",      "https://stockcharts.com/sc3/ui/?s=%24%24NAPMPMI"),
    ("$$NAPMNPMI — ISM Non-Manufacturing PMI", "https://stockcharts.com/sc3/ui/?s=%24%24NAPMNPMI"),
]


async def capture_chart(page, label, url):
    print(f"  Navigating to {url} ...")
    await page.goto(url, wait_until="domcontentloaded", timeout=60000)

    try:
        consent_btn = page.locator("a.cmpboxbtnyes")
        await consent_btn.wait_for(state="visible", timeout=8000)
        print("  Privacy dialog found — clicking 'Accept All'.")
        await consent_btn.click()
        await page.wait_for_timeout(2000)
    except Exception:
        pass

    chart_locator = page.locator("#chart-image-and-inspector-container-outer")
    try:
        await chart_locator.wait_for(state="visible", timeout=45000)
    except Exception:
        print(f"  WARNING: Chart container not visible for {label}; attempting screenshot anyway.")

    print(f"  Waiting for chart to render ...")
    await page.wait_for_timeout(6000)

    print(f"  Capturing {label} ...")
    screenshot_bytes = await chart_locator.screenshot(type="png")
    return base64.b64encode(screenshot_bytes).decode("utf-8")


async def scrape_all():
    os.makedirs(OUTPUT_DIR, exist_ok=True)    
    timestamp = datetime.now().strftime("%Y%m%d")
    captured_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    chart_sections = []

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

        for i, (label, url) in enumerate(CHARTS, 1):
            print(f"\n[{i}/{len(CHARTS)}] {label}")
            try:
                b64 = await capture_chart(page, label, url)
                chart_sections.append((label, b64))
            except Exception as e:
                print(f"  ERROR capturing {label}: {e}")

        await browser.close()

    sections_html = ""
    for label, b64 in chart_sections:
        sections_html += f"""
  <section>
    <h2>{label}</h2>
    <div class="chart-wrapper">
      <img src="data:image/png;base64,{b64}" alt="{label}" />
    </div>
  </section>
"""

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Market Charts &mdash; {captured_at}</title>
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
    header {{
      text-align: center;
    }}
    h1 {{
      font-size: 1.6rem;
      font-weight: 600;
      color: #58a6ff;
      margin-bottom: 6px;
    }}
    .meta {{
      font-size: 0.85rem;
      color: #8b949e;
    }}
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
    footer {{
      font-size: 0.75rem;
      color: #6e7681;
      padding-bottom: 16px;
    }}
  </style>
</head>
<body>
  <header>
    <h1>Market Charts</h1>
    <p class="meta">Captured from StockCharts &bull; {captured_at}</p>
  </header>
{sections_html}
  <footer>Source: stockcharts.com &mdash; generated by scrape_sox.py</footer>
</body>
</html>
"""

    html_path = os.path.join(OUTPUT_DIR, f"market_charts_{timestamp}.html")
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(html)

    print(f"\nSaved: {html_path}")
    return html_path


if __name__ == "__main__":
    asyncio.run(scrape_all())

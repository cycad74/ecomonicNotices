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
URL = "https://www.investing.com/commodities/real-time-futures"


async def scrape_commodities_table():
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d")
    captured_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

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

        print(f"Navigating to {URL} ...")
        await page.goto(URL, wait_until="domcontentloaded", timeout=60000)

        # Handle OneTrust consent dialog
        try:
            consent_btn = page.locator("#onetrust-accept-btn-handler")
            await consent_btn.wait_for(state="visible", timeout=10000)
            print("Privacy dialog found — clicking 'I Accept'.")
            await consent_btn.click()
            await page.wait_for_timeout(2000)
        except Exception:
            pass

        # Click the Performance tab
        print("Clicking Performance tab ...")
        try:
            perf_tab = page.get_by_role("tab", name="Performance")
            await perf_tab.wait_for(state="visible", timeout=15000)
            await perf_tab.click()
            await page.wait_for_timeout(3000)
        except Exception as e:
            print(f"WARNING: Could not click Performance tab: {e}")

        # Wait for the dynamic table to appear
        table_locator = page.locator('div[data-test="dynamic-table"]')
        try:
            await table_locator.wait_for(state="visible", timeout=30000)
        except Exception:
            print("WARNING: dynamic-table not visible; attempting screenshot anyway.")

        print("Waiting for table to fully render ...")
        await page.wait_for_timeout(3000)

        print("Expanding table to show all rows ...")
        await page.evaluate("""
            const table = document.querySelector('[data-test="dynamic-table"]');
            // Un-stick page-level fixed/sticky elements (nav bars etc.) but leave
            // sticky columns inside the table alone so they stay in the layout
            for (const el of document.querySelectorAll('*')) {
                if (table && table.contains(el)) continue;
                const pos = getComputedStyle(el).position;
                if (pos === 'fixed' || pos === 'sticky') {
                    el.style.setProperty('position', 'relative', 'important');
                }
            }
            // Expand the table and reset both scroll axes on every descendant
            if (table) {
                for (const node of [table, ...table.querySelectorAll('*')]) {
                    node.style.maxHeight = 'none';
                    node.style.height    = 'auto';
                    node.style.overflow  = 'visible';
                    node.scrollTop       = 0;
                    node.scrollLeft      = 0;
                }
            }
            window.scrollTo(0, 0);
        """)
        await page.wait_for_timeout(1500)

        print("Capturing full table screenshot ...")
        screenshot_bytes = await table_locator.screenshot(type="png")
        b64 = base64.b64encode(screenshot_bytes).decode("utf-8")

        await browser.close()

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Commodities Real-Time Futures &mdash; {captured_at}</title>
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
    .table-wrapper {{
      width: 100%;
      max-width: 1920px;
      background: #161b22;
      border: 1px solid #30363d;
      border-radius: 8px;
      padding: 12px;
    }}
    .table-wrapper img {{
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
    <h1>Commodities &mdash; Real-Time Futures</h1>
    <p class="meta">Captured from Investing.com &bull; {captured_at}</p>
  </header>
  <div class="table-wrapper">
    <img src="data:image/png;base64,{b64}" alt="Commodities Real-Time Futures Table" />
  </div>
  <footer>Source: investing.com/commodities/real-time-futures &mdash; generated by scrape_commodities.py</footer>
</body>
</html>
"""

    html_path = os.path.join(OUTPUT_DIR, f"commodities_{timestamp}.html")
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(html)

    png_path = os.path.join(OUTPUT_DIR, f"commodities_{timestamp}.png")
    with open(png_path, "wb") as f:
        f.write(screenshot_bytes)

    print(f"\nSaved HTML: {html_path}")
    print(f"Saved PNG:  {png_path}")
    return html_path


if __name__ == "__main__":
    asyncio.run(scrape_commodities_table())
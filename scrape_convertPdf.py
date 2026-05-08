import asyncio
import os
import sys
from pathlib import Path

try:
    from playwright.async_api import async_playwright
except ImportError:
    print("ERROR: playwright not installed. Run: pip install playwright && playwright install chromium")
    sys.exit(1)

OUTPUT_DIR = Path(os.path.dirname(os.path.abspath(__file__))) / "output"


async def convert_html_to_pdf(page, html_path: Path) -> Path:
    pdf_path = html_path.with_suffix(".pdf")
    await page.goto(html_path.as_uri())
    await page.wait_for_load_state("networkidle")

    # Measure actual content size so the PDF page matches exactly (no blank pages).
    dimensions = await page.evaluate("""() => ({
        width:  document.documentElement.scrollWidth,
        height: document.documentElement.scrollHeight,
    })""")

    await page.pdf(
        path=str(pdf_path),
        print_background=True,
        width=f"{dimensions['width']}px",
        height=f"{dimensions['height']}px",
        margin={"top": "0", "right": "0", "bottom": "0", "left": "0"},
    )
    return pdf_path


async def main():
    html_files = sorted(OUTPUT_DIR.glob("*.html"))
    if not html_files:
        print(f"No HTML files found in {OUTPUT_DIR}")
        return

    print(f"Converting {len(html_files)} HTML file(s) to PDF...")

    async with async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page()

        for html_file in html_files:
            print(f"  {html_file.name} -> ", end="", flush=True)
            try:
                pdf_path = await convert_html_to_pdf(page, html_file)
                print(pdf_path.name)
            except Exception as e:
                print(f"ERROR: {e}")

        await browser.close()

    print("Done.")


if __name__ == "__main__":
    asyncio.run(main())
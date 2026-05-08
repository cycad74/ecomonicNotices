import asyncio
import base64
import os
import re
import sys
from datetime import datetime
from pathlib import Path

try:
    import fitz  # pymupdf
except ImportError:
    print("ERROR: pymupdf not installed. Run: python -m pip install pymupdf")
    sys.exit(1)

try:
    import anthropic
except ImportError:
    print("ERROR: anthropic not installed. Run: python -m pip install anthropic")
    sys.exit(1)

try:
    from playwright.async_api import async_playwright
except ImportError:
    print("ERROR: playwright not installed. Run: python -m pip install playwright && playwright install chromium")
    sys.exit(1)

INPUT_DIR = Path(__file__).parent / "input_reports"
OUTPUT_DIR = Path(__file__).parent / "output"
_ENV_FILE = Path(__file__).parent / ".env"

def _load_env_file() -> None:
    """Load KEY=VALUE pairs from .env into os.environ (no external deps)."""
    if not _ENV_FILE.exists():
        return
    for line in _ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


_load_env_file()

# Characters safely within Claude's context (roughly 37K tokens)
MAX_TEXT_LENGTH = 150_000
# Minimum image dimensions and byte size to include (filters out icons/logos)
MIN_IMG_WIDTH = 150
MIN_IMG_HEIGHT = 100
MIN_IMG_BYTES = 15_000
MAX_IMAGES_IN_SUMMARY = 20


def extract_pdf_content(pdf_path: Path):
    """Return (full_text, list_of_significant_images)."""
    doc = fitz.open(str(pdf_path))
    page_texts = []
    images = []
    seen_xrefs: set[int] = set()

    for page_num in range(len(doc)):
        page = doc[page_num]
        text = page.get_text("text").strip()
        if text:
            page_texts.append(f"--- 페이지 {page_num + 1} ---\n{text}")

        for img_info in page.get_images(full=True):
            xref = img_info[0]
            if xref in seen_xrefs:
                continue
            seen_xrefs.add(xref)
            try:
                base_img = doc.extract_image(xref)
                if base_img is None:
                    continue
                w, h = base_img["width"], base_img["height"]
                size = len(base_img["image"])
                if w >= MIN_IMG_WIDTH and h >= MIN_IMG_HEIGHT and size >= MIN_IMG_BYTES:
                    images.append({
                        "page": page_num + 1,
                        "data": base64.b64encode(base_img["image"]).decode(),
                        "ext": base_img.get("ext", "png"),
                        "width": w,
                        "height": h,
                    })
            except Exception:
                pass

    doc.close()
    return "\n\n".join(page_texts), images


def _chunk_text(text: str) -> list[str]:
    """Split long text at paragraph boundaries so each chunk fits in context."""
    if len(text) <= MAX_TEXT_LENGTH:
        return [text]

    chunks: list[str] = []
    current: list[str] = []
    current_len = 0

    for para in text.split("\n\n"):
        if current_len + len(para) > MAX_TEXT_LENGTH and current:
            chunks.append("\n\n".join(current))
            current = [para]
            current_len = len(para)
        else:
            current.append(para)
            current_len += len(para) + 2

    if current:
        chunks.append("\n\n".join(current))
    return chunks


def summarize_in_korean(full_text: str, doc_title: str) -> str:
    """Call Claude API to produce a structured Korean summary."""
    client = anthropic.Anthropic()

    system_prompt = (
        "당신은 전문 문서 분석가입니다. 영어 보고서를 한국어로 상세하게 요약합니다. "
        "핵심 주제, 주요 데이터 포인트, 결론, 시사점을 명확히 포함하고 "
        "마크다운 형식(# 제목, ## 섹션, - 불렛)으로 구조화하여 작성하세요."
    )

    chunks = _chunk_text(full_text)

    if len(chunks) == 1:
        resp = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=8000,
            system=system_prompt,
            messages=[{
                "role": "user",
                "content": (
                    f"다음 보고서를 한국어로 상세하게 요약해주세요.\n"
                    f"보고서 제목: {doc_title}\n\n{full_text}"
                ),
            }],
        )
        return resp.content[0].text

    # Multi-chunk: summarize each part then synthesize
    partial_summaries: list[str] = []
    for i, chunk in enumerate(chunks, 1):
        print(f"    청크 {i}/{len(chunks)} 처리 중...")
        resp = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=4000,
            system=system_prompt,
            messages=[{
                "role": "user",
                "content": (
                    f"보고서 '{doc_title}'의 일부분({i}/{len(chunks)})을 한국어로 요약해주세요:\n\n{chunk}"
                ),
            }],
        )
        partial_summaries.append(f"## 파트 {i} 요약\n\n{resp.content[0].text}")

    combined = "\n\n".join(partial_summaries)
    resp = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=8000,
        system=system_prompt,
        messages=[{
            "role": "user",
            "content": (
                f"아래는 보고서 '{doc_title}'의 각 파트별 요약입니다. "
                "이를 하나의 완성된 종합 요약으로 통합해주세요:\n\n" + combined
            ),
        }],
    )
    return resp.content[0].text


# ── Simple Markdown → HTML converter ─────────────────────────────────────────

def _md_to_html(md: str) -> str:
    html = md
    html = re.sub(r"^### (.+)$", r"<h3>\1</h3>", html, flags=re.MULTILINE)
    html = re.sub(r"^## (.+)$",  r"<h2>\1</h2>", html, flags=re.MULTILINE)
    html = re.sub(r"^# (.+)$",   r"<h1>\1</h1>", html, flags=re.MULTILINE)
    html = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", html)
    html = re.sub(r"\*(.+?)\*",     r"<em>\1</em>", html)

    lines = html.split("\n")
    result: list[str] = []
    in_list = False
    for line in lines:
        if re.match(r"^[-*] ", line):
            if not in_list:
                result.append("<ul>")
                in_list = True
            result.append(f"<li>{line[2:]}</li>")
        else:
            if in_list:
                result.append("</ul>")
                in_list = False
            result.append(line)
    if in_list:
        result.append("</ul>")

    html = "\n".join(result)
    # Wrap isolated text blocks in <p>
    html = re.sub(r"\n{2,}", "</p>\n<p>", html)
    html = f"<p>{html}</p>"
    # Clean up empty paragraphs
    html = re.sub(r"<p>\s*</p>", "", html)
    return html


# ── HTML template ─────────────────────────────────────────────────────────────

def build_html(pdf_filename: str, summary_md: str, images: list) -> str:
    today = datetime.now().strftime("%Y년 %m월 %d일")
    summary_html = _md_to_html(summary_md)

    img_blocks: list[str] = []
    for img in images[:MAX_IMAGES_IN_SUMMARY]:
        data_uri = f"data:image/{img['ext']};base64,{img['data']}"
        img_blocks.append(f"""
        <div class="img-card">
          <p class="img-caption">페이지 {img['page']} &nbsp;·&nbsp; {img['width']} × {img['height']}px</p>
          <img src="{data_uri}" alt="페이지 {img['page']} 차트/이미지">
        </div>""")

    images_section = ""
    if img_blocks:
        images_section = f"""
  <section>
    <h2 class="section-title">주요 차트 및 그래프</h2>
    {"".join(img_blocks)}
  </section>"""

    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="UTF-8">
<title>{pdf_filename} — 한국어 요약</title>
<style>
  @import url('https://fonts.googleapis.com/css2?family=Noto+Sans+KR:wght@300;400;500;700&display=swap');

  * {{ box-sizing: border-box; margin: 0; padding: 0; }}

  body {{
    font-family: 'Noto Sans KR', 'Malgun Gothic', 'Apple SD Gothic Neo', sans-serif;
    background: #0f1117;
    color: #dde3ee;
    padding: 48px 64px;
    line-height: 1.85;
    font-size: 13.5px;
  }}

  /* ── header ── */
  .doc-header {{
    border-bottom: 2px solid #3b82f6;
    padding-bottom: 18px;
    margin-bottom: 32px;
  }}
  .doc-header h1 {{
    font-size: 20px;
    font-weight: 700;
    color: #93c5fd;
    margin-bottom: 6px;
  }}
  .doc-header .meta {{
    color: #6b7280;
    font-size: 11.5px;
    letter-spacing: 0.02em;
  }}

  /* ── section titles ── */
  .section-title {{
    font-size: 16px;
    font-weight: 600;
    color: #60a5fa;
    margin: 32px 0 16px;
    padding-bottom: 8px;
    border-bottom: 1px solid #1e293b;
  }}

  /* ── summary card ── */
  .summary-card {{
    background: #141920;
    border-left: 4px solid #3b82f6;
    border-radius: 6px;
    padding: 28px 32px;
    margin-bottom: 32px;
  }}

  /* ── typography inside summary ── */
  .summary-card h1 {{ font-size: 17px; color: #93c5fd; margin: 20px 0 8px; }}
  .summary-card h2 {{ font-size: 15px; color: #7dd3fc; margin: 16px 0 8px; }}
  .summary-card h3 {{ font-size: 13.5px; color: #a5b4fc; margin: 12px 0 6px; }}
  .summary-card p  {{ margin-bottom: 10px; }}
  .summary-card ul, .summary-card ol {{ padding-left: 22px; margin-bottom: 10px; }}
  .summary-card li {{ margin-bottom: 4px; }}
  .summary-card strong {{ color: #fbbf24; }}
  .summary-card em {{ color: #86efac; font-style: normal; }}

  /* ── images ── */
  .img-card {{
    background: #141920;
    border: 1px solid #1e293b;
    border-radius: 6px;
    padding: 14px 16px;
    margin-bottom: 20px;
  }}
  .img-caption {{
    font-size: 11px;
    color: #6b7280;
    margin-bottom: 10px;
    letter-spacing: 0.03em;
  }}
  .img-card img {{
    max-width: 100%;
    height: auto;
    display: block;
    border-radius: 4px;
  }}

  /* ── footer ── */
  .doc-footer {{
    margin-top: 48px;
    padding-top: 14px;
    border-top: 1px solid #1e293b;
    text-align: center;
    color: #4b5563;
    font-size: 11px;
  }}
</style>
</head>
<body>

  <header class="doc-header">
    <h1>{pdf_filename}</h1>
    <div class="meta">한국어 요약 보고서 &nbsp;·&nbsp; 생성일: {today} &nbsp;·&nbsp; Claude AI 자동 요약</div>
  </header>

  <section>
    <h2 class="section-title">문서 요약 (한국어)</h2>
    <div class="summary-card">
      {summary_html}
    </div>
  </section>

  {images_section}

  <footer class="doc-footer">
    본 문서는 Claude AI를 활용하여 자동 생성된 한국어 요약본입니다. 원본 문서를 함께 참조하시기 바랍니다.
  </footer>

</body>
</html>"""


# ── Playwright PDF export ─────────────────────────────────────────────────────

async def _html_to_pdf(page, html_content: str, output_path: Path) -> None:
    tmp = output_path.with_suffix(".tmp.html")
    tmp.write_text(html_content, encoding="utf-8")
    try:
        await page.goto(tmp.as_uri())
        await page.wait_for_load_state("networkidle")
        await asyncio.sleep(2)  # allow web fonts to load

        dims = await page.evaluate("""() => ({
            width:  document.documentElement.scrollWidth,
            height: document.documentElement.scrollHeight,
        })""")

        await page.pdf(
            path=str(output_path),
            print_background=True,
            width=f"{max(dims['width'], 900)}px",
            height=f"{dims['height']}px",
            margin={"top": "0", "right": "0", "bottom": "0", "left": "0"},
        )
    finally:
        tmp.unlink(missing_ok=True)


# ── Main pipeline ─────────────────────────────────────────────────────────────

async def process_pdf(pdf_path: Path, browser_page) -> Path:
    print(f"\n[{pdf_path.name}]")

    print("  1/3  텍스트 및 이미지 추출 중...")
    full_text, images = extract_pdf_content(pdf_path)
    print(f"       텍스트 {len(full_text):,}자 · 이미지 {len(images)}개")

    print("  2/3  Claude AI 한국어 요약 생성 중...")
    summary_md = summarize_in_korean(full_text, pdf_path.stem)
    print(f"       요약 {len(summary_md):,}자 생성 완료")

    print("  3/3  PDF 출력 중...")
    html_content = build_html(pdf_path.name, summary_md, images)
    output_path = OUTPUT_DIR / f"{pdf_path.stem}_korean_summary.pdf"
    await _html_to_pdf(browser_page, html_content, output_path)
    print(f"       저장: {output_path.name}")
    return output_path


async def main() -> None:
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        print(f"ERROR: ANTHROPIC_API_KEY가 설정되지 않았습니다.")
        print(f"       프로젝트 폴더에 .env 파일을 만들고 아래 내용을 추가하세요:")
        print(f"       {_ENV_FILE}")
        print()
        print(f"       ANTHROPIC_API_KEY=sk-ant-...")
        sys.exit(1)

    OUTPUT_DIR.mkdir(exist_ok=True)

    pdf_files = sorted(INPUT_DIR.glob("*.pdf"))
    if not pdf_files:
        print(f"input_reports/ 폴더에 PDF 파일이 없습니다.")
        return

    print(f"처리할 PDF 파일 {len(pdf_files)}개:")
    for f in pdf_files:
        print(f"  - {f.name}")

    async with async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page(viewport={"width": 1200, "height": 900})

        for pdf_path in pdf_files:
            try:
                await process_pdf(pdf_path, page)
            except Exception as exc:
                import traceback
                print(f"  오류: {exc}")
                traceback.print_exc()

        await browser.close()

    print("\n완료.")


if __name__ == "__main__":
    asyncio.run(main())
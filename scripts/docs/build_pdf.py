"""Markdown -> A4 PDF with a table of contents (real page numbers), page numbers in the footer,
Mermaid diagrams as PNG images, 11pt body text and monospace code.

    make docs   (or: backend/.venv/bin/python scripts/docs/build_pdf.py IN.md OUT.pdf
                 [--title "Footer title"] [--cover FILE.html])
--title: the text at the bottom left of every page; --cover: HTML shown on the cover under
the subtitle (default: the 3-day plan).
"""

import argparse
import base64
import json
import re
import subprocess
import tempfile
from html import escape as html_escape
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
NODE = HERE / "node_modules"
CONTENT_WIDTH_PX = 680  # A4 (794 px at 96 dpi) minus 2 x 15 mm margins

CSS = """
@page { size: A4; margin: 16mm 15mm 18mm 15mm; }
html { font-family: "Noto Sans", "DejaVu Sans", sans-serif; font-size: 11pt; line-height: 1.45; color: #1f2328; }
body { margin: 0; width: 100%; }
h1, h2, h3, h4 { font-family: "Noto Sans", sans-serif; line-height: 1.25; break-after: avoid; }
h1 { font-size: 24pt; margin: 0 0 6mm; }
h2 { font-size: 17pt; margin: 0 0 4mm; padding-bottom: 2mm; border-bottom: 2px solid #0969da; color: #0b3d91; }
h2.chapter { break-before: page; }
h3 { font-size: 13pt; margin: 7mm 0 2mm; color: #0b3d91; }
p, li { orphans: 3; widows: 3; }
code, pre, kbd { font-family: "DejaVu Sans Mono", "Noto Sans Mono", monospace; }
:not(pre) > code { font-size: 9.5pt; background: #eff1f3; padding: 0 3px; border-radius: 3px; }
pre { font-size: 8.6pt; line-height: 1.35; background: #f6f8fa; border: 1px solid #d0d7de; border-radius: 4px;
      padding: 2.5mm 3mm; white-space: pre-wrap; word-break: break-word; margin: 1mm 0 4mm; }
pre.short { break-inside: avoid; }
pre code { background: none; padding: 0; font-size: inherit; }
p.src { font-size: 8.5pt; color: #57606a; margin: 4mm 0 0; break-after: avoid; }
p.src code { font-size: 8.5pt; background: none; padding: 0; color: #0b3d91; }
blockquote { margin: 3mm 0; padding: 2mm 4mm; background: #fff8c5; border-left: 4px solid #d4a72c; break-inside: avoid; }
blockquote p { margin: 1mm 0; }
table { border-collapse: collapse; width: 100%; margin: 2mm 0 5mm; font-size: 9.6pt; }
th, td { border: 1px solid #d0d7de; padding: 1.4mm 2mm; text-align: left; vertical-align: top; }
th { background: #eaeef2; }
tr { break-inside: avoid; }
td code, th code { font-size: 8.6pt; }
img.diagram { display: block; max-width: 100%; max-height: 205mm; margin: 3mm auto 5mm; break-inside: avoid; }
.cover { height: 255mm; display: flex; flex-direction: column; justify-content: center; break-after: page; }
.cover h1 { font-size: 34pt; color: #0b3d91; border: none; }
.cover .sub { font-size: 15pt; color: #57606a; margin-bottom: 14mm; }
.cover .days { font-size: 12pt; line-height: 1.9; margin-bottom: 10mm; }
.cover .howto { font-size: 10pt; color: #333; border-top: 1px solid #d0d7de; padding-top: 4mm; }
.cover .howto li { margin: 1mm 0; }
.keep { break-inside: avoid; }
.toc { break-after: page; }
.toc h2 { break-before: auto; }
.toc ol { list-style: none; padding: 0; margin: 0; }
.toc li { display: flex; align-items: baseline; margin: 0.6mm 0; font-size: 10.5pt; }
.toc li.l3 { padding-left: 7mm; font-size: 9.8pt; color: #333; }
.toc li .t { flex: 0 1 auto; }
.toc li .dots { flex: 1 1 auto; border-bottom: 1px dotted #999; margin: 0 2mm; transform: translateY(-1mm); }
.toc li .p { flex: 0 0 auto; min-width: 8mm; text-align: right; }
.toc a { color: inherit; text-decoration: none; }
a { color: #0969da; text-decoration: none; }
"""

PAGE = """<!doctype html><html><head><meta charset="utf-8">
<link rel="stylesheet" href="file://{node}/@highlightjs/cdn-assets/styles/github.min.css">
<style>{css}</style></head><body><div id="doc"></div>
<script src="file://{node}/marked/lib/marked.umd.js"></script>
<script src="file://{node}/@highlightjs/cdn-assets/highlight.min.js"></script>
<script src="file://{node}/mermaid/dist/mermaid.min.js"></script>
</body></html>"""

DEFAULT_TITLE = "Understand Job Agent in 3 Days"
DEFAULT_COVER = """<b>Day 1</b>: Python for JS developers, settings, data, FastAPI<br>
    <b>Day 2</b>: scraper, filters, AI client, AI pipeline (with Big-O)<br>
    <b>Day 3</b>: sending, scheduler, replies, routes, frontend, tests<br>
    <b>Then</b>: interview questions, glossary, answers"""

RENDER_JS = r"""
async ([md, coverHtml]) => {
  const doc = document.getElementById("doc");
  doc.innerHTML = marked.parse(md, { gfm: true });

  // Cover: the H1, the subtitle, the plan, and everything before the first H2 ("how to use").
  const h1 = doc.querySelector("h1");
  const sub = h1.nextElementSibling;
  const cover = document.createElement("section");
  cover.className = "cover";
  cover.innerHTML = `<h1>${h1.innerHTML}</h1><div class="sub">${sub.innerHTML}</div>
    <div class="days">${coverHtml}</div><div class="howto"></div>`;
  const howto = cover.querySelector(".howto");
  let next = sub.nextElementSibling;
  while (next && next.tagName !== "H2") { const n = next.nextElementSibling; howto.appendChild(next); next = n; }
  h1.remove(); sub.remove();
  doc.prepend(cover);

  // Keep a heading, or a lead-in line ("In 3 lines:", "Walk-through: ...", a file caption),
  // on the same page as what follows it.
  doc.querySelectorAll("h3, p").forEach((el) => {
    const t = el.textContent.trim();
    if (el.tagName === "H3" || t.endsWith(":") || t.startsWith("Walk-through") || el.classList.contains("src")) {
      const nxt = el.nextElementSibling;
      if (!nxt || nxt.tagName === "H2" || nxt.tagName === "H3") return;
      const keep = document.createElement("div");
      keep.className = "keep";
      el.before(keep); keep.append(el, nxt);
    }
  });

  // Anchors + chapter breaks.
  const slug = (t) => t.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/(^-|-$)/g, "");
  const heads = [...doc.querySelectorAll("h2, h3")];
  heads.forEach((h, i) => {
    h.id = `s${i}-${slug(h.textContent)}`;
    if (h.tagName === "H2") h.classList.add("chapter");
  });

  // Table of contents (page numbers are filled in after the first print).
  const toc = document.createElement("section");
  toc.className = "toc";
  toc.innerHTML = "<h2>Contents</h2><ol>" + heads.map((h) =>
    `<li class="${h.tagName === "H2" ? "l2" : "l3"}"><a class="t" href="#${h.id}">${h.textContent}</a>` +
    `<span class="dots"></span><span class="p" data-for="${h.id}">00</span></li>`).join("") + "</ol>";
  cover.after(toc);

  // Code: highlight, and keep short blocks on one page.
  doc.querySelectorAll("pre code").forEach((el) => {
    const lang = (el.className.match(/language-(\w+)/) || [])[1];
    if (lang === "mermaid") return;
    if (lang && hljs.getLanguage(lang)) hljs.highlightElement(el);
    if (el.textContent.split("\n").length <= 30) el.parentElement.classList.add("short");
  });

  // Mermaid: render to SVG (the Python side turns each one into a PNG image).
  const blocks = [...doc.querySelectorAll("pre code.language-mermaid")];
  blocks.forEach((el, i) => {
    const div = document.createElement("div");
    div.className = "mermaid";
    div.id = `diagram-${i}`;
    div.textContent = el.textContent;
    el.parentElement.replaceWith(div);
  });
  mermaid.initialize({ startOnLoad: false, theme: "default", flowchart: { htmlLabels: true, useMaxWidth: true },
                       er: { useMaxWidth: true }, fontFamily: "Noto Sans, DejaVu Sans, sans-serif" });
  await mermaid.run({ querySelector: ".mermaid" });
  return { headings: heads.map((h) => ({ id: h.id, text: h.textContent, level: h.tagName })), diagrams: blocks.length };
}
"""

FOOTER = (
    '<div style="width:100%;font-size:8pt;color:#57606a;font-family:Noto Sans,sans-serif;'
    'padding:0 15mm;display:flex;justify-content:space-between;">'
    "<span>{title}</span>"
    '<span><span class="pageNumber"></span> / <span class="totalPages"></span></span></div>'
)


def norm(text: str) -> str:
    text = re.sub(r"\s+([,.:;)])", r"\1", text)  # inline code adds a space before commas
    return re.sub(r"\s+", " ", text).strip().lower()


def heading_pages(pdf: Path, headings: list[dict], toc_pages: int) -> dict[str, int]:
    """Find each heading's page in the printed PDF (searching forward, after the TOC)."""
    pages = subprocess.run(
        ["pdftotext", "-layout", str(pdf), "-"], capture_output=True, text=True, check=True
    ).stdout.split("\f")
    flat = [norm(p) for p in pages]
    found, page = {}, toc_pages
    for h in headings:
        needle = norm(h["text"])[:45]
        for i in range(page, len(flat)):
            if needle in flat[i]:
                found[h["id"]] = i + 1
                page = i
                break
        else:
            raise SystemExit(f"heading not found in PDF: {h['text']!r}")
    return found


def print_pdf(page, out: Path, title: str = DEFAULT_TITLE) -> None:
    page.pdf(
        path=str(out),
        format="A4",
        print_background=True,
        display_header_footer=True,
        header_template="<div></div>",
        footer_template=FOOTER.format(title=html_escape(title)),
        margin={"top": "16mm", "bottom": "18mm", "left": "15mm", "right": "15mm"},
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Markdown -> A4 PDF")
    parser.add_argument("md", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--title", default=DEFAULT_TITLE, help="footer title")
    parser.add_argument("--cover", type=Path, help="HTML file shown on the cover")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    md_path, out, title = args.md, args.out, args.title
    cover_html = args.cover.read_text() if args.cover else DEFAULT_COVER
    html = Path(tempfile.mkdtemp()) / "page.html"
    html.write_text(PAGE.format(node=NODE, css=CSS))
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": CONTENT_WIDTH_PX, "height": 1100}, device_scale_factor=2.5)
        page.goto(f"file://{html}")
        info = page.evaluate(RENDER_JS, [md_path.read_text(), cover_html])
        # Each diagram becomes a PNG <img> (a picture in the PDF, same look everywhere).
        for i in range(info["diagrams"]):
            el = page.locator(f"#diagram-{i}")
            png = base64.b64encode(el.screenshot(type="png", omit_background=False)).decode()
            box = el.bounding_box()
            page.evaluate(
                """([id, src, w]) => { const img = document.createElement('img');
                img.className = 'diagram'; img.src = src; img.style.width = w + 'px';
                document.getElementById(id).replaceWith(img); }""",
                [f"diagram-{i}", f"data:image/png;base64,{png}", min(box["width"], CONTENT_WIDTH_PX)],
            )
        page.evaluate("document.fonts.ready")
        draft = out.with_suffix(".draft.pdf")
        print_pdf(page, draft, title)
        # The cover is page 1; the TOC starts on page 2. Find where the first chapter starts.
        first = info["headings"][0]["text"]
        texts = subprocess.run(
            ["pdftotext", "-layout", str(draft), "-"], capture_output=True, text=True, check=True
        ).stdout.split("\f")
        toc_end = next(
            i
            for i in range(2, len(texts))
            if norm(first)[:30] in norm(texts[i]) and "contents" not in norm(texts[i])
        )
        pages = heading_pages(draft, info["headings"], toc_end)
        page.evaluate(
            "(pages) => { for (const [id, n] of Object.entries(pages)) "
            "document.querySelector(`[data-for='${id}']`).textContent = n; }",
            pages,
        )
        print_pdf(page, out, title)
        # The numbers must still be right after filling them in (same layout = same pages).
        check = heading_pages(out, info["headings"], toc_end)
        if check != pages:
            raise SystemExit("TOC page numbers moved after filling them in")
        draft.unlink()
        browser.close()
    print(
        json.dumps(
            {
                "pdf": str(out),
                "headings": len(pages),
                "diagrams": info["diagrams"],
                "toc_last_page": toc_end,
                "pages": len(texts) - 1,
            }
        )
    )


if __name__ == "__main__":
    main()

"""Render the framework manual using only the standard library and headless Chrome.

The small renderer handles the Markdown constructs used in this manual: headings, paragraphs,
tables, lists, fenced code, inline code and emphasis. It does not evaluate source HTML.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import html
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "docs/framework-controls-manual.md"
HTML = SOURCE.with_suffix(".html")
PDF = SOURCE.with_suffix(".pdf")
APP_PDF = ROOT / "apps/mrm/mrm_app/static/framework-controls-manual.pdf"


def inline(text: str) -> str:
    tokens: list[str] = []

    def code(match):
        tokens.append("<code>" + html.escape(match[1]) + "</code>")
        return f"\x00{len(tokens) - 1}\x00"

    text = re.sub(r"`([^`]+)`", code, text)
    text = html.escape(text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    return re.sub(r"\x00(\d+)\x00", lambda m: tokens[int(m[1])], text)


def render_markdown(source: str) -> str:
    output: list[str] = []
    paragraph: list[str] = []
    code: list[str] | None = None
    in_list = False
    table_rows: list[list[str]] = []

    def flush_paragraph():
        if paragraph:
            output.append("<p>" + inline(" ".join(paragraph)) + "</p>")
            paragraph.clear()

    def flush_list():
        nonlocal in_list
        if in_list:
            output.append("</ul>")
            in_list = False

    def flush_table():
        if not table_rows:
            return
        header, *body = table_rows
        output.append(
            "<table><thead><tr>"
            + "".join("<th>" + inline(c) + "</th>" for c in header)
            + "</tr></thead><tbody>"
        )
        for row in body:
            output.append("<tr>" + "".join("<td>" + inline(c) + "</td>" for c in row) + "</tr>")
        output.append("</tbody></table>")
        table_rows.clear()

    for line in source.splitlines() + [""]:
        if line.startswith("```"):
            flush_paragraph()
            flush_list()
            flush_table()
            if code is None:
                code = []
            else:
                output.append("<pre><code>" + html.escape("\n".join(code)) + "</code></pre>")
                code = None
            continue
        if code is not None:
            code.append(line)
            continue
        if line.startswith("|"):
            flush_paragraph()
            flush_list()
            row = [c.strip() for c in line.strip().strip("|").split("|")]
            if not all(re.fullmatch(r":?-+:?", c) for c in row):
                table_rows.append(row)
            continue
        flush_table()
        if not line.strip():
            flush_paragraph()
            flush_list()
        elif line.startswith("#"):
            flush_paragraph()
            flush_list()
            match = re.fullmatch(r"(#{1,6}) (.+)", line)
            if not match:
                raise ValueError(f"Unsupported heading: {line}")
            level = len(match[1])
            output.append(f"<h{level}>" + inline(match[2]) + f"</h{level}>")
        elif line.startswith("- "):
            flush_paragraph()
            if not in_list:
                output.append("<ul>")
                in_list = True
            output.append("<li>" + inline(line[2:]) + "</li>")
        else:
            flush_list()
            paragraph.append(line.strip())
    if code is not None:
        raise ValueError("Unclosed fenced code block")
    return "\n".join(output)


STYLE = """
@page {
  size: Letter; margin: 0.65in 0.65in 0.7in;
  @bottom-left { content: 'MRM Accelerator · Framework Controls Manual'; font: 8pt Arial; color: #637381; }
  @bottom-right { content: counter(page); font: 8pt Arial; color: #637381; }
}
* { box-sizing: border-box; }
body { margin: 0; color: #172b3a; background: #fff; font: 10.2pt/1.45 Arial, sans-serif; }
main { max-width: 8in; margin: auto; }
h1 { color: #142d3b; font-size: 28pt; line-height: 1.08; margin: 0 0 18pt; }
h2 { color: #142d3b; font-size: 16pt; margin: 23pt 0 9pt; break-after: avoid; }
h2:first-of-type { color: #a63e2d; font-size: 12pt; text-transform: uppercase; letter-spacing: .05em; }
p { margin: 0 0 9pt; orphans: 3; widows: 3; }
strong { color: #142d3b; }
table { width: 100%; border-collapse: collapse; margin: 12pt 0 15pt; font-size: 9pt; table-layout: fixed; }
thead { display: table-header-group; }
tr { break-inside: avoid; }
th,td { vertical-align: top; text-align: left; border: 1px solid #d8e0e4; padding: 6pt; overflow-wrap: anywhere; }
th { background: #edf3f5; font-weight: bold; }
th:first-child,td:first-child { width: 27%; }
ul { padding-left: 17pt; margin: 0 0 12pt; }
li { margin-bottom: 5pt; break-inside: avoid; }
code { font: 8.5pt/1.4 'Courier New', monospace; overflow-wrap: anywhere; }
p code,td code { color: #294f60; }
pre { margin: 11pt 0 14pt; padding: 10pt; background: #f2f5f6; border-left: 3pt solid #bf4c35;
  white-space: pre-wrap; overflow-wrap: anywhere; break-inside: auto; }
pre code { font-size: 8pt; }
@media screen { body { padding: 30px; background: #e9eef0; } main { background: white; padding: 45px; } }
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--html-only", action="store_true")
    args = parser.parse_args()
    source = SOURCE.read_text()
    digest = base64.b64encode(hashlib.sha256(source.encode()).digest()).decode("ascii")
    document = (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        "<title>Framework documents to governed controls — Operator manual</title>"
        f'<meta name="source-sha256-base64" content="{digest}">'
        f"<style>{STYLE}</style></head><body><main>{render_markdown(source)}</main></body></html>\n"
    )
    HTML.write_text(document)
    print(f"Wrote {HTML.relative_to(ROOT)}")
    if args.html_only:
        return
    candidates = [
        os.environ.get("CHROME"),
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        shutil.which("google-chrome"),
        shutil.which("chromium"),
        shutil.which("chromium-browser"),
    ]
    chrome = next((c for c in candidates if c and Path(c).is_file()), None)
    if chrome is None:
        parser.error("Chrome not found; set CHROME to a compatible browser executable")
    with tempfile.TemporaryDirectory(prefix="mrm-manual-chrome-") as browser_profile:
        subprocess.run(
            [
                chrome,
                "--headless=new",
                "--disable-gpu",
                "--no-pdf-header-footer",
                "--disable-background-networking",
                f"--user-data-dir={browser_profile}",
                f"--print-to-pdf={PDF}",
                HTML.as_uri(),
            ],
            check=True,
            timeout=90,
            capture_output=True,
        )
    if not PDF.read_bytes().startswith(b"%PDF-"):
        raise RuntimeError("Chrome did not produce a PDF")
    shutil.copyfile(PDF, APP_PDF)
    print(f"Wrote {PDF.relative_to(ROOT)} and {APP_PDF.relative_to(ROOT)}")


if __name__ == "__main__":
    main()

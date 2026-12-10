#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
guide_pdf.py — המרת מדריך עבודה (Markdown) ל-PDF בעברית (RTL).

שרשרת: MD → HTML (מMES המרת markdown מינימלית, ללא תלויות) → PDF דרך Chrome headless.

שימוש:
  guide_pdf.py <guide.md> [out.pdf]
  אם out.pdf לא צוין — ליד הקובץ המקורי בשם דומה עם סיומת .pdf
"""

import html as html_lib
import os
import re
import subprocess
import sys
import tempfile

CHROME = os.environ.get(
    "CHROME_PATH",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
)

CSS = """
body { font-family: -apple-system, 'Arial Hebrew', sans-serif; direction: rtl;
       max-width: 720px; margin: 30px auto; padding: 0 24px; color: #1a1a2e;
       line-height: 1.65; font-size: 14px; }
h1 { font-size: 22px; border-bottom: 2px solid #4a6cf7; padding-bottom: 8px; }
h2 { font-size: 18px; color: #2c3e8f; margin-top: 26px; }
h3 { font-size: 15px; color: #444; margin-top: 20px; }
li { margin-bottom: 5px; }
code { background: #f0f2f8; padding: 2px 5px; border-radius: 4px; font-size: 13px; }
blockquote { border-right: 3px solid #4a6cf7; margin: 10px 0; padding: 4px 14px;
             background: #f7f9ff; color: #333; }
table { border-collapse: collapse; width: 100%; margin: 12px 0; }
th, td { border: 1px solid #ccc; padding: 6px 10px; text-align: right; }
th { background: #eef1fb; }
hr { border: none; border-top: 1px solid #ddd; margin: 22px 0; }
"""


def inline(md_line):
    s = html_lib.escape(md_line)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)", r"<em>\1</em>", s)
    s = re.sub(r"`(.+?)`", r"<code>\1</code>", s)
    return s


def md_to_html(md_text):
    out, i, lines = [], 0, md_text.splitlines()
    while i < len(lines):
        line = lines[i]
        # כותרת
        m = re.match(r"^(#{1,6})\s+(.*)", line)
        if m:
            lvl = len(m.group(1))
            out.append(f"<h{lvl}>{inline(m.group(2))}</h{lvl}>")
            i += 1
            continue
        # אופק
        if re.match(r"^\s*---+\s*$", line):
            out.append("<hr>")
            i += 1
            continue
        # רשימות
        if re.match(r"^\s*[-*]\s+", line) or re.match(r"^\s*\d+[.)]\s+", line):
            ordered = bool(re.match(r"^\s*\d+[.)]\s+", line))
            tag = "ol" if ordered else "ul"
            out.append(f"<{tag}>")
            while i < len(lines) and (re.match(r"^\s*[-*]\s+", lines[i]) or re.match(r"^\s*\d+[.)]\s+", lines[i])):
                item = re.sub(r"^\s*([-*]|\d+[.)])\s+", "", lines[i])
                out.append(f"<li>{inline(item)}</li>")
                i += 1
            out.append(f"</{tag}>")
            continue
        # ציטוט
        if line.startswith(">"):
            out.append("<blockquote>")
            while i < len(lines) and lines[i].startswith(">"):
                out.append(f"<p>{inline(lines[i].lstrip('> '))}</p>")
                i += 1
            out.append("</blockquote>")
            continue
        # שורה ריקה
        if not line.strip():
            i += 1
            continue
        # פסקה
        para = [line]
        i += 1
        while i < len(lines) and lines[i].strip() and not re.match(
            r"^(#{1,6}\s|[-*]\s|\d+[.)]\s|>|---+\s*$)", lines[i]
        ):
            para.append(lines[i])
            i += 1
        out.append(f"<p>{inline(' '.join(para))}</p>")
    return "\n".join(out)


def main():
    if len(sys.argv) < 2:
        print("Usage: guide_pdf.py <guide.md> [out.pdf]", file=sys.stderr)
        sys.exit(1)
    md_path = os.path.expanduser(sys.argv[1])
    pdf_path = sys.argv[2] if len(sys.argv) > 2 else os.path.splitext(md_path)[0] + ".pdf"

    with open(md_path, encoding="utf-8") as f:
        md_text = f.read()

    body = md_to_html(md_text)
    html_doc = (
        "<!DOCTYPE html><html lang='he' dir='rtl'><head><meta charset='utf-8'>"
        f"<style>{CSS}</style></head><body>{body}</body></html>"
    )

    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False, encoding="utf-8") as tmp:
        tmp.write(html_doc)
        tmp_path = tmp.name

    try:
        result = subprocess.run(
            [CHROME, "--headless=new", "--disable-gpu", "--no-sandbox",
             f"--print-to-pdf={pdf_path}", "--no-pdf-header-footer",
             f"file://{tmp_path}"],
            capture_output=True, text=True, timeout=90,
        )
        if result.returncode != 0 or not os.path.exists(pdf_path):
            print(f"PDF failed: {result.stderr[:300]}", file=sys.stderr)
            sys.exit(1)
        size = os.path.getsize(pdf_path)
        print(f"OK: {pdf_path} ({size // 1024} KB)")
    finally:
        os.unlink(tmp_path)


if __name__ == "__main__":
    main()

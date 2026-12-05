#!/usr/bin/env python3
"""Page tools for signed deed packages (pymupdf; installs nothing). Prints JSON.

    python3 pdf_tools.py fetch <url|tool-result.json> <out.pdf> [--size N]
    python3 pdf_tools.py sheet <in.pdf> <out.png> [--per-row 5] [--dpi 40]
    python3 pdf_tools.py pages <in.pdf> <out_dir> [--dpi 110] [--pages 6,7]
    python3 pdf_tools.py split <in.pdf> <out.pdf> <pages, e.g. 6-7 or 6,7,10>

fetch: downloads a signed attachment URL, or decodes a saved tool result whose
JSON holds body.content_base64 (or content_base64). Checks it is a PDF that
opens and, when --size is given, that the byte count matches.
Page numbers are 1-based, as a person counts them.
"""
import argparse
import base64
import json
import pathlib
import sys

import pymupdf as fitz


def out(obj, code=0):
    print(json.dumps(obj, indent=2))
    sys.exit(code)


def page_list(spec, n):
    pages = []
    for part in spec.replace(" ", "").split(","):
        if "-" in part:
            a, b = part.split("-")
            pages += range(int(a), int(b) + 1)
        elif part:
            pages.append(int(part))
    bad = [p for p in pages if p < 1 or p > n]
    if bad:
        out({"error": f"pages {bad} outside 1-{n}"}, 2)
    return pages


def fetch(src, dest, size):
    dest = pathlib.Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if src.startswith(("http://", "https://")):
        import requests
        r = requests.get(src, timeout=120)
        if r.status_code != 200:
            out({"error": f"download returned HTTP {r.status_code}"}, 1)
        data = r.content
    else:
        doc = json.loads(pathlib.Path(src).read_text())
        body = doc.get("body", doc) if isinstance(doc, dict) else {}
        b64 = body.get("content_base64") if isinstance(body, dict) else None
        if not b64:
            out({"error": "no content_base64 in that file"}, 1)
        data = base64.b64decode(b64)
        size = size or body.get("size")
    if size and int(size) != len(data):
        out({"error": f"size mismatch: got {len(data)} bytes, expected {size}"}, 1)
    if not data.startswith(b"%PDF"):
        out({"error": "not a PDF (wrong header)", "bytes": len(data)}, 1)
    dest.write_bytes(data)
    try:
        n = fitz.open(dest).page_count
    except Exception as e:
        out({"error": f"PDF does not open: {e}"}, 1)
    out({"path": str(dest.resolve()), "bytes": len(data), "pages": n})


def sheet(src, dest, per_row, dpi):
    doc = fitz.open(src)
    n = doc.page_count
    w = max(pg.rect.width for pg in doc) * dpi / 72
    h = max(pg.rect.height for pg in doc) * dpi / 72
    label = 14
    cols = min(per_row, n)
    rows = (n + per_row - 1) // per_row
    board = fitz.open()
    page = board.new_page(width=w * cols, height=(h + label) * rows)
    for i, src_page in enumerate(doc):
        x, y = w * (i % per_row), (h + label) * (i // per_row)
        page.insert_text((x + 3, y + 11), f"p{i + 1}", fontsize=10, color=(1, 0, 0))
        pix = src_page.get_pixmap(dpi=dpi)
        page.insert_image(fitz.Rect(x, y + label, x + w, y + label + h), pixmap=pix, keep_proportion=True)
        page.draw_rect(fitz.Rect(x, y + label, x + w, y + label + h), color=(0.7, 0.7, 0.7), width=0.5)
    page.get_pixmap(dpi=72).save(dest)
    out({"path": str(pathlib.Path(dest).resolve()), "pages": n})


def pages(src, dest_dir, dpi, spec):
    doc = fitz.open(src)
    d = pathlib.Path(dest_dir)
    d.mkdir(parents=True, exist_ok=True)
    want = page_list(spec, doc.page_count) if spec else range(1, doc.page_count + 1)
    paths = []
    for n in want:
        p = d / f"p{n:03d}.png"
        doc[n - 1].get_pixmap(dpi=dpi).save(p)
        paths.append(str(p.resolve()))
    text = {n: len(doc[n - 1].get_text().strip()) for n in want}
    out({"images": paths, "text_chars_per_page": text})


def split(src, dest, spec):
    doc = fitz.open(src)
    want = page_list(spec, doc.page_count)
    new = fitz.open()
    for n in want:
        new.insert_pdf(doc, from_page=n - 1, to_page=n - 1)
    pathlib.Path(dest).parent.mkdir(parents=True, exist_ok=True)
    new.save(dest, garbage=3, deflate=True)
    out({"path": str(pathlib.Path(dest).resolve()), "pages": want})


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    a = sp.add_parser("fetch"); a.add_argument("src"); a.add_argument("dest"); a.add_argument("--size", type=int)
    a = sp.add_parser("sheet"); a.add_argument("src"); a.add_argument("dest")
    a.add_argument("--per-row", type=int, default=5); a.add_argument("--dpi", type=int, default=40)
    a = sp.add_parser("pages"); a.add_argument("src"); a.add_argument("dest_dir")
    a.add_argument("--dpi", type=int, default=110); a.add_argument("--pages")
    a = sp.add_parser("split"); a.add_argument("src"); a.add_argument("dest"); a.add_argument("spec")
    args = ap.parse_args()
    if args.cmd == "fetch":
        fetch(args.src, args.dest, args.size)
    if args.cmd == "sheet":
        sheet(args.src, args.dest, args.per_row, args.dpi)
    if args.cmd == "pages":
        pages(args.src, args.dest_dir, args.dpi, args.pages)
    if args.cmd == "split":
        split(args.src, args.dest, args.spec)


if __name__ == "__main__":
    main()

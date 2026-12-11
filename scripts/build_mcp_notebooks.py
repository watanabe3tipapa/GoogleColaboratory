#!/usr/bin/env python3
"""Regenerate mcp guide notebooks from their canonical HTML sources.

The HTML guides in mcp/ are the canonical text. This script converts each
guide body to Markdown with pandoc, splits it into notebook cells at
headings, converts python/bash fenced blocks to code cells, strips the
presentational <span> wrappers, and prepends a Colab badge cell.

Requires: pandoc on PATH.
Usage:    python3 scripts/build_mcp_notebooks.py
"""
import html as html_lib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = "watanabe3tipapa/GoogleColaboratory"

PAIRS = [
    ("mcp/colab-mcp-cms-guide.html", "mcp/colab_mcp_cms_guide.ipynb"),
    ("mcp/colab_mcp_marimo_pwa_architecture.html", "mcp/colab_mcp_marimo_pwa_architecture.ipynb"),
    ("mcp/pwa-colab-connection-guide.html", "mcp/pwa_colab_connection_guide.ipynb"),
]

CODE_LANGS = {"python", "py", "bash", "sh", "shell"}
HEADING_RE = re.compile(r"^#{1,3} ")


def extract_body(html_text):
    m = re.search(r"<body[^>]*>(.*?)</body>", html_text, re.S | re.I)
    if not m:
        raise ValueError("no <body> found")
    body = m.group(1)
    # Drop the fixed "back to archives" link injected into the HTML guides.
    body = re.sub(
        r'<a href="\.\./index\.html"[^>]*>.*?</a>',
        "",
        body,
        flags=re.S | re.I,
    )
    return body


def prepare_html(body):
    """Strip structural markup and lift <pre> blocks out for pandoc.

    Returns (body_for_pandoc, code_blocks) where code_blocks is a list of
    (lang, text) replaced in the body by @@CODEBLOCKn@@ tokens.
    """
    code_blocks = []

    def pre_repl(m):
        attrs, inner = m.group(1), m.group(2)
        code_m = re.match(r"\s*<code([^>]*)>(.*)\s*</code>\s*$", inner, re.S | re.I)
        if code_m:
            attrs += code_m.group(1)
            inner = code_m.group(2)
        lang_m = re.search(r"language-([\w+-]+)", attrs)
        lang = lang_m.group(1).lower() if lang_m else "python"
        text = html_lib.unescape(re.sub(r"<[^>]+>", "", inner)).strip("\n")
        token = f"@@CODEBLOCK{len(code_blocks)}@@"
        code_blocks.append((lang, text.rstrip()))
        return f"\n\n{token}\n\n"

    body = re.sub(r"<pre([^>]*)>(.*?)</pre>", pre_repl, body, flags=re.S | re.I)
    # Drop purely decorative elements (hero badge, section numbers, card icons).
    body = re.sub(r'<div class="hero-badge[^"]*">.*?</div>', "", body, flags=re.S | re.I)
    body = re.sub(r'<span class="section-num[^"]*">.*?</span>', "", body, flags=re.S | re.I)
    body = re.sub(r'<div class="section-number[^"]*">.*?</div>', "", body, flags=re.S | re.I)
    body = re.sub(r'<div class="card-icon[^"]*">.*?</div>', "", body, flags=re.S | re.I)
    # Structural wrappers carry no text of their own; replace with newlines
    # so pandoc sees clean headings / paragraphs.
    body = re.sub(r"</?(div|section|header|main|footer|article|span)[^>]*>", "\n", body, flags=re.I)
    return body, code_blocks


def html_to_markdown(body, code_blocks):
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False, encoding="utf-8") as f:
        f.write(body)
        tmp = f.name
    try:
        out = subprocess.run(
            ["pandoc", "-f", "html", "-t", "gfm", tmp],
            capture_output=True, text=True, check=True,
        ).stdout
    finally:
        Path(tmp).unlink(missing_ok=True)
    for i, (lang, text) in enumerate(code_blocks):
        out = out.replace(f"@@CODEBLOCK{i}@@", f"\n\n```{lang}\n{text}\n```\n\n")
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out.strip()


def split_blocks(markdown_text):
    """Split markdown into (kind, text) blocks at headings / code fences.

    kind is 'markdown' or 'code'. Fenced blocks with a code language become
    code blocks; other fences stay markdown.
    """
    blocks = []
    cur = []
    cur_kind = "markdown"
    in_fence = False
    fence_lang = ""

    def flush():
        nonlocal cur, cur_kind
        text = "\n".join(cur).strip("\n")
        if text.strip():
            blocks.append((cur_kind, text))
        cur = []
        cur_kind = "markdown"

    for line in markdown_text.splitlines():
        fence_m = re.match(r"^```(\S*)\s*$", line)
        if fence_m and not in_fence:
            # close current markdown chunk, then collect the fenced block
            flush()
            in_fence = True
            fence_lang = fence_m.group(1).lower()
            cur_kind = "code" if fence_lang in CODE_LANGS else "markdown"
            cur = []
            continue
        if fence_m and in_fence:
            in_fence = False
            flush()
            continue
        if not in_fence and HEADING_RE.match(line) and cur:
            flush()
        cur.append(line)
    flush()
    return blocks


def to_source(text):
    lines = text.splitlines(keepends=True)
    # json notebook source: list of lines, all but last ending with \n
    out = []
    for i, ln in enumerate(lines):
        out.append(ln if (ln.endswith("\n") or i == len(lines) - 1) else ln + "\n")
    return out


def build_notebook(html_rel, ipynb_rel):
    html_text = (ROOT / html_rel).read_text(encoding="utf-8")
    prepared, code_blocks = prepare_html(extract_body(html_text))
    md = html_to_markdown(prepared, code_blocks)
    blocks = split_blocks(md)

    badge_url = f"https://colab.research.google.com/github/{REPO}/blob/main/{ipynb_rel}"
    badge = (
        f'<a href="{badge_url}" target="_parent">'
        '<img src="https://colab.research.google.com/assets/colab-badge.svg" '
        'alt="Open In Colab"/></a>'
    )
    note = (
        f"このノートブックは HTML 正本のガイド（`{html_rel}`）から "
        "`scripts/build_mcp_notebooks.py` で再生成しています。"
        "内容の正本は HTML です。編集は HTML 側に行ってください。"
    )
    cells = [
        {"cell_type": "markdown", "metadata": {}, "source": [badge]},
        {"cell_type": "markdown", "metadata": {}, "source": to_source(note)},
    ]
    for kind, text in blocks:
        if kind == "code":
            cells.append(
                {"cell_type": "code", "execution_count": None, "metadata": {},
                 "outputs": [], "source": to_source(text)}
            )
        else:
            cells.append(
                {"cell_type": "markdown", "metadata": {}, "source": to_source(text)}
            )
    nb = {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {
            "colab": {"provenance": []},
            "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            "language_info": {"name": "python", "version": "3.11.0"},
        },
        "cells": cells,
    }
    out_path = ROOT / ipynb_rel
    out_path.write_text(json.dumps(nb, ensure_ascii=False, indent=1), encoding="utf-8")
    out_path.chmod(0o644)
    return len(cells)


def main():
    if shutil.which("pandoc") is None:
        print("error: pandoc is required on PATH", file=sys.stderr)
        return 1
    for html_rel, ipynb_rel in PAIRS:
        n = build_notebook(html_rel, ipynb_rel)
        print(f"generated: {ipynb_rel} ({n} cells) from {html_rel}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

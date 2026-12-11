#!/usr/bin/env python3
"""Generate LP counts/cards, README table and navbar from _data/contents.json.

Usage:
  python3 scripts/build_site.py            # regenerate marked regions in place
  python3 scripts/build_site.py --check    # validate data and that output is up to date
  python3 scripts/build_site.py --check --check-links _site

Generated regions are delimited by <!-- GENERATED:NAME:START --> comments
in index.qmd / README.md and _quarto.yml. Edit _data/contents.json instead
of the generated regions.
"""
import argparse
import html
import json
import os
import re
import sys
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_PATH = ROOT / "_data" / "contents.json"
REPO = "watanabe3tipapa/GoogleColaboratory"

# Known typo patterns guarded in CI (pattern -> suggestion). Kept intentionally
# small and verified against the current docs to avoid false positives.
TYPO_PATTERNS = {
    "アーテクチャ": "アーキテクチャ",
    "Collaboratory": "Colaboratory",
    "ノートブツク": "ノートブック",
    "デプロイイ": "デプロイ",
    "、、": "、",
    "。。": "。",
}


def load_data():
    with open(DATA_PATH, encoding="utf-8") as f:
        return json.load(f)


def qpath(p):
    return urllib.parse.quote(p, safe="/")


def notebook_path(entry):
    return entry.get("notebook_path") or entry["path"]


def entry_ipynb_count(entry):
    # A guide entry stands for an HTML guide plus its notebook edition.
    return 2 if entry["kind"] == "guide" else 1


def by_category(data):
    out = {c["key"]: [] for c in data["categories"]}
    for e in data["entries"]:
        out.setdefault(e["category"], []).append(e)
    return out


def totals(data):
    # Every entry has exactly one notebook file (guides have a notebook edition).
    notebooks = len(data["entries"])
    guides = sum(1 for e in data["entries"] if e["kind"] == "guide")
    return notebooks, guides, len(data["categories"])


def cat_count(entries):
    return sum(entry_ipynb_count(e) for e in entries)


def render_card(entry):
    cat = entry["category"]
    kind = entry["kind"]
    nb = notebook_path(entry)
    colab = f"https://colab.research.google.com/github/{REPO}/blob/main/{qpath(nb)}"
    github = f"https://github.com/{REPO}/blob/main/{qpath(entry['path'])}"
    links = [("colab", colab)]
    if kind == "guide":
        links.append(("read", entry["path"]))
    elif entry.get("rendered"):
        links.append(("read", entry["path"][:-len(".ipynb")] + ".html"))
    links.append(("github", github))
    links_html = "\n".join(
        f'        <a class="platform-link" href="{href}" target="_blank" rel="noopener">{label} \u2197</a>'
        for label, href in links
    )
    tag_class = f" {entry['tag_class']}" if entry.get("tag_class") else ""
    tag_html = (
        f' <span class="tag{tag_class}">{html.escape(entry["tag"])}</span>'
        if entry.get("tag") else ""
    )
    status_suffix = f" \u00b7 {html.escape(entry['status'])}" if entry.get("status") else ""
    base = os.path.basename(entry["path"])
    return f"""    <article class="card">
      <div class="card-header">
        <h3 class="card-title">{entry['title']}{tag_html}</h3>
      </div>
      <p class="card-body">{html.escape(entry['description'])}</p>
      <div class="card-metrics">
        <div><span class="label">Format</span><strong>{html.escape(entry['format'])}</strong></div>
        <div><span class="label">{html.escape(entry['metric_label'])}</span><strong>{html.escape(entry['metric_value'])}</strong></div>
      </div>
      <div class="platforms">
{links_html}
      </div>
      <div class="card-footer"><span class="prompt">$</span> {cat}/<wbr>{html.escape(base)}{status_suffix}</div>
    </article>"""


def hero_meta_html(data):
    notebooks, guides, cats = totals(data)
    return f"""    <span class="meta-pill"><span class="dot"></span>\u516c\u958b\u4e2d: <strong>{notebooks}</strong> \u30ce\u30fc\u30c8\u30d6\u30c3\u30af</span>
    <span class="meta-pill"><strong>{guides}</strong> \u30ac\u30a4\u30c9</span>
    <span class="meta-pill"><strong>{cats}</strong> \u30ab\u30c6\u30b4\u30ea</span>
    <span class="meta-pill">Quarto + GitHub Pages</span>"""


def metrics_html(data):
    notebooks, guides, cats = totals(data)
    return f"""      <div class="metric"><span>\u53ce\u9332</span><strong>{notebooks}</strong></div>
      <div class="metric"><span>\u30ac\u30a4\u30c9</span><strong>{guides}</strong></div>
      <div class="metric"><span>\u30ab\u30c6\u30b4\u30ea</span><strong>{cats}</strong></div>"""


def category_rows_html(data):
    grouped = by_category(data)
    lines = []
    for c in data["categories"]:
        n = cat_count(grouped.get(c["key"], []))
        lines.append(
            f'      <li class="change-row"><span class="change-badge">{html.escape(c["key"])}</span>'
            f'<strong>{html.escape(c["label"])}</strong>'
            f'<span class="change-version"><span class="version-chip">{n} \u4ef6</span></span></li>'
        )
    return "\n".join(lines)


def navbar_items(data):
    lines = [
        '      - text: "トップ"',
        '        href: index.qmd',
    ]
    for c in data["categories"]:
        lines.append(f'      - text: "{c["label"]}"')
        lines.append(f'        href: "index.qmd#{c["key"]}"')
    return "\n".join(lines)


def readme_rows(data):
    grouped = by_category(data)
    rows = []
    for c in data["categories"]:
        alt = {"&": "&amp;"}
        for e in grouped.get(c["key"], []):
            rows.append(readme_primary_row(c, e))
            if e["kind"] == "guide":
                rows.append(readme_notebook_row(c, e, primary=False))
    return rows


def esc_cell(s):
    return s.replace("|", "\\|")


def readme_primary_row(cat, e):
    content = os.path.basename(e["path"])
    if e["kind"] == "guide":
        link = f"[読む]({qpath(e['path'])})"
    else:
        colab = (
            "https://colab.research.google.com/github/"
            f"{REPO}/blob/main/{qpath(notebook_path(e))}"
        )
        link = f"[開く]({colab})"
    desc = esc_cell(e.get("readme_description") or e["description"])
    return (
        f"| {cat['key']} | [{esc_cell(content)}]({qpath(e['path'])}) | {desc} "
        f"| {esc_cell(e.get('status', ''))} | {link} |"
    )


def readme_notebook_row(cat, e, primary=True):
    nb = notebook_path(e)
    content = os.path.basename(nb)
    colab = f"https://colab.research.google.com/github/{REPO}/blob/main/{qpath(nb)}"
    descs = {
        "mcp/colab_mcp_cms_guide.ipynb": "CMS ガイドのノートブック版",
        "mcp/colab_mcp_marimo_pwa_architecture.ipynb": "marimo × PWA 調査のノートブック版",
        "mcp/pwa_colab_connection_guide.ipynb": "PWA 接続ガイドのノートブック版",
    }
    desc = descs.get(nb, "ノートブック版")
    return (
        f"| {cat['key']} | [{esc_cell(content)}]({qpath(nb)}) | {desc} "
        f"| {esc_cell(e.get('status', ''))} | [開く]({colab}) |"
    )


def readme_table_html(data):
    head = "| カテゴリー | コンテンツ | 内容 | 状態 | リンク |\n|---|---|---|---|---|"
    return head + "\n" + "\n".join(readme_rows(data))


def replace_region(text, name, inner, style="html"):
    if style == "yaml":
        start = r"# GENERATED:" + re.escape(name) + r":START\n"
        end = r"\n\s*# /GENERATED:" + re.escape(name)
    else:
        start = r"<!-- GENERATED:" + re.escape(name) + r":START -->\n"
        end = r"\n\s*<!-- /GENERATED:" + re.escape(name) + r" -->"
    pattern = re.compile(r"(" + start + r").*?(" + end + r")", re.S)
    if not pattern.search(text):
        raise ValueError(f"marker not found: GENERATED:{name}")
    return pattern.sub(lambda m: m.group(1) + inner + m.group(2), text, count=1)


def generate_index(text, data):
    text = replace_region(text, "HERO", hero_meta_html(data))
    text = replace_region(text, "METRICS", metrics_html(data))
    text = replace_region(text, "CATEGORIES", category_rows_html(data))
    grouped = by_category(data)
    for c in data["categories"]:
        cards = "\n".join(render_card(e) for e in grouped.get(c["key"], []))
        text = replace_region(text, f"CARDS:{c['key']}", cards)
    return text


def generate_readme(text, data):
    return replace_region(text, "TABLE", readme_table_html(data))


def generate_quarto(text, data):
    return replace_region(text, "NAVBAR", navbar_items(data), style="yaml")


def generate_all():
    data = load_data()
    out = {}
    for rel, fn in (
        ("index.qmd", generate_index),
        ("README.md", generate_readme),
        ("_quarto.yml", generate_quarto),
    ):
        p = ROOT / rel
        out[p] = fn(p.read_text(encoding="utf-8"), data)
    return data, out


def physical_notebooks():
    found = set()
    for p in ROOT.rglob("*.ipynb"):
        rel = p.relative_to(ROOT).as_posix()
        if rel.startswith(("_site/", ".quarto/")):
            continue
        found.add(rel)
    return found


def check_badge(rel):
    p = ROOT / rel
    try:
        nb = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return f"{rel}: invalid notebook JSON ({exc})"
    cells = nb.get("cells", [])
    first = "".join(cells[0].get("source", [])) if cells else ""
    m = re.search(r'href="([^"]+)"', first)
    if not m:
        return f"{rel}: first cell has no Colab badge link"
    url = urllib.parse.unquote(m.group(1))
    expected = f"https://colab.research.google.com/github/{REPO}/blob/main/{rel}"
    if url != expected:
        return f"{rel}: badge link mismatch: {url} != {expected}"
    return None


def validate(data):
    errors = []
    cat_keys = [c["key"] for c in data["categories"]]
    if len(cat_keys) != len(set(cat_keys)):
        errors.append("duplicate category keys in contents.json")
    covered = set()
    for e in data["entries"]:
        if e["category"] not in cat_keys:
            errors.append(f"{e.get('path')}: unknown category {e['category']}")
        if e["kind"] not in ("notebook", "guide"):
            errors.append(f"{e.get('path')}: unknown kind {e['kind']}")
        files = [e["path"]]
        if notebook_path(e) != e["path"]:
            files.append(notebook_path(e))
        for f in files:
            if not (ROOT / f).exists():
                errors.append(f"missing file: {f}")
            if f in covered:
                errors.append(f"duplicate coverage: {f}")
            covered.add(f)
    covered_ipynb = {notebook_path(e) for e in data["entries"]}
    actual = physical_notebooks()
    if covered_ipynb != actual:
        errors.append(
            "notebook coverage mismatch: "
            f"in data but not on disk={sorted(covered_ipynb - actual)}, "
            f"on disk but not in data={sorted(actual - covered_ipynb)}"
        )
    for rel in sorted(covered_ipynb & actual):
        err = check_badge(rel)
        if err:
            errors.append(err)
    # _quarto.yml exclusions must equal guide notebook paths
    qtext = (ROOT / "_quarto.yml").read_text(encoding="utf-8")
    excluded = set(re.findall(r'-\s*"!([^"]+)"', qtext))
    guide_nbs = {notebook_path(e) for e in data["entries"] if e["kind"] == "guide"}
    if excluded != guide_nbs:
        errors.append(f"_quarto.yml exclusions {sorted(excluded)} != guide notebooks {sorted(guide_nbs)}")
    # index.qmd section order must match category order
    itext = (ROOT / "index.qmd").read_text(encoding="utf-8")
    sections = re.findall(r'<section class="section" id="([^"]+)">', itext)
    if sections != cat_keys:
        errors.append(f"index.qmd sections {sections} != categories {cat_keys}")
    # Typo guard over the main documents
    for rel in ("README.md", "index.qmd", "_data/contents.json"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        for pat, fix in TYPO_PATTERNS.items():
            if pat in text:
                errors.append(f"{rel}: possible typo {pat!r} (did you mean {fix!r}?)")
    return errors


def check_links(site_dir):
    errors = []
    site = Path(site_dir)
    if not site.is_absolute():
        site = ROOT / site
    for p in sorted(site.rglob("*.html")):
        text = p.read_text(encoding="utf-8", errors="ignore")
        for href in re.findall(r'href="([^"]+)"', text):
            if href.startswith(("http", "#", "mailto:", "javascript:")):
                continue
            target = urllib.parse.unquote(href.split("#")[0].split("?")[0])
            if target and not (p.parent / target).resolve().exists():
                # resolve() normalises; also require plain join existence
                if not os.path.exists(os.path.normpath(p.parent / target)):
                    errors.append(f"{p.relative_to(ROOT)}: broken local link {href}")
    return errors


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="validate and compare generated output")
    ap.add_argument("--check-links", metavar="DIR", help="also check local links under DIR")
    args = ap.parse_args(argv)

    data, generated = generate_all()
    errors = validate(data)

    if args.check:
        for p, new_text in generated.items():
            if p.read_text(encoding="utf-8") != new_text:
                errors.append(f"{p.relative_to(ROOT)}: generated regions are stale; run scripts/build_site.py")
        if args.check_links:
            errors.extend(check_links(args.check_links))
        if errors:
            print("CHECK FAILED:", file=sys.stderr)
            for e in errors:
                print(f"  - {e}", file=sys.stderr)
            return 1
        notebooks, guides, cats = totals(data)
        print(f"OK: {notebooks} notebooks, {guides} guides, {cats} categories; generated output up to date")
        return 0

    if errors:
        print("VALIDATION FAILED:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1
    for p, new_text in generated.items():
        p.write_text(new_text, encoding="utf-8")
        print(f"generated: {p.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

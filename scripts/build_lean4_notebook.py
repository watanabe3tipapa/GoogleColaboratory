#!/usr/bin/env python3
"""Build verification/lean4_practice.ipynb from the lean4-tutorial sources.

Canonical sources (fetched at build time):
  https://raw.githubusercontent.com/watanabe3tipapa/lean4-tutorial/main/10-exercises.qmd
  https://raw.githubusercontent.com/watanabe3tipapa/lean4-tutorial/main/11-examples.qmd

Conversion rules:
  - Quarto callout markers are dropped; their inner Markdown is kept.
  - Heading anchors ({#sec-...}) are stripped.
  - Exercise answer fences and example fences become Python cells that run
    the Lean snippet via the run_lean() helper defined in the notebook.
  - Example fences inside one section are accumulated into a single run so
    later snippets can use definitions from earlier ones.
  - Two answers need prerequisites from the problem statement / chapter 5;
    those are prepended (see PREAMBLES) and noted in the notebook.

Requires: network access (to fetch the qmd sources) and a Lean toolchain
on PATH (elan) to execute cells and embed outputs. Fails if any snippet
does not compile.
"""
import contextlib
import io
import json
import re
import shutil
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "verification" / "lean4_practice.ipynb"
REPO = "watanabe3tipapa/GoogleColaboratory"
SRC_BASE = "https://raw.githubusercontent.com/watanabe3tipapa/lean4-tutorial/main"

PREAMBLES = {
    "5-2": (
        "inductive Tree (α : Type) where\n"
        "  | leaf\n"
        "  | node (left : Tree α) (value : α) (right : Tree α)\n"
    ),
    "10-1": (
        "def sum : List Nat → Nat\n"
        "  | [] => 0\n"
        "  | x :: xs => x + sum xs\n"
    ),
}
PREAMBLE_NOTES = {
    "5-2": "（解答例の前提として、第5章の `Tree` 定義を含めています。）",
    "10-1": "（解答例の前提として、問題文の `sum` 定義を含めています。）",
}

BADGE = (
    '<a href="https://colab.research.google.com/github/'
    + REPO
    + '/blob/main/verification/lean4_practice.ipynb" target="_parent">'
    '<img src="https://colab.research.google.com/assets/colab-badge.svg" '
    'alt="Open In Colab"/></a>'
)

INTRO = """# Lean 4 演習と具体例（Colab版）

このノートブックは、[Lean 4 Tutorial](https://watanabe3tipapa.github.io/lean4-tutorial/) の「実践」パート（演習問題・具体例集）を Google Colab で実行できる形にしたものです。

- パート扉: https://watanabe3tipapa.github.io/lean4-tutorial/part-practice.html
- 演習問題: https://watanabe3tipapa.github.io/lean4-tutorial/10-exercises.html
- 具体例集: https://watanabe3tipapa.github.io/lean4-tutorial/11-examples.html
- リポジトリ: https://github.com/watanabe3tipapa/lean4-tutorial

**進め方**: まず問題文を読んで自分で考え、考え終わったら解答例のセルを実行して結果を確認してください。コードはすべて Lean 本体のみで動作します（Mathlib 不要）。

このノートブックは `scripts/build_lean4_notebook.py` で、lean4-tutorial リポジトリの `10-exercises.qmd` / `11-examples.qmd` から生成しています。"""

SETUP_MD = """## セットアップ

Lean が無ければ elan で導入します（初回は数分かかります）。GPU は不要です。"""

SETUP_CODE = """import os
import shutil
import subprocess

if shutil.which("lean") is None:
    elan_home = os.path.join(os.path.expanduser("~"), ".elan")
    lean_path = os.path.join(elan_home, "bin", "lean")
    if not os.path.exists(lean_path):
        print("Lean をインストールしています（数分かかります）...")
        subprocess.run(
            "curl https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh "
            "-sSf | sh -s -- -y --default-toolchain leanprover/lean4:stable",
            shell=True, check=True,
        )
    os.environ["PATH"] = os.path.join(elan_home, "bin") + os.pathsep + os.environ.get("PATH", "")

proc = subprocess.run(["lean", "--version"], capture_output=True, text=True)
print(proc.stdout.strip())"""

HELPER_MD = """## 実行ヘルパー

各 Lean コードは Python セルから `run_lean` で実行します。コードを一時ファイルに書いて Lean で検証し、`#eval` などの出力を表示します。"""

HELPER_CODE = """import itertools
import shutil
import subprocess

LEAN_BIN = shutil.which("lean")
_counter = itertools.count(1)


def run_lean(code):
    n = next(_counter)
    path = f"/tmp/lean_snippet_{n}.lean"
    with open(path, "w", encoding="utf-8") as f:
        f.write(code)
    proc = subprocess.run([LEAN_BIN, path], capture_output=True, text=True, timeout=180)
    if proc.stdout:
        print(proc.stdout, end="" if proc.stdout.endswith("\\n") else "\\n")
    if proc.returncode != 0:
        print(f"--- snippet {n}: FAILED (exit {proc.returncode}) ---")
        if proc.stderr:
            print(proc.stderr)
    return proc"""

PART1_MD = """# 演習問題（第10章）

章ごとの演習問題で、型・関数・依存型・証明・タクティクを総復習します。各問題は「問題文 → 考えてみる → 解答例を実行」の順です。"""

PART2_MD = """# 具体例集（第11章）

リスト処理・Option・評価器・証明など、Lean 4 の小さな実例をまとめます。各節のコードは、その節の中で定義を積み重ねて実行します。"""

CLOSING_MD = """## まとめとリンク

- 演習問題と具体例集は、lean4-tutorial の「実践」パート（第10章・第11章）に基づきます
- 本格的な形式化には Mathlib の導入が次のステップです（このノートブックの範囲外）

**リンク**

- パート扉: https://watanabe3tipapa.github.io/lean4-tutorial/part-practice.html
- リポジトリ: https://github.com/watanabe3tipapa/lean4-tutorial
- 形式化の具体例（別ファイル）: https://github.com/watanabe3tipapa/lean4-tutorial/blob/main/examples/gachi_formalization.lean

**ライセンス・出典**: lean4-tutorial は MIT ライセンスです。このノートブックは同リポジトリの `10-exercises.qmd` / `11-examples.qmd` から生成しています。"""


def fetch(url):
    with urllib.request.urlopen(url, timeout=60) as r:
        return r.read().decode("utf-8")


def clean_heading(text):
    text = re.sub(r"\s*\{#[^}]*\}\s*$", "", text).strip()
    return text


def parse_qmd(text):
    """Return items: ('heading', level, text) | ('text', str) | ('fence', lang, code)."""
    lines = text.splitlines()
    # strip frontmatter
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                lines = lines[i + 1:]
                break
    items = []
    buf = []

    def flush_text():
        if buf:
            t = "\n".join(buf).strip("\n")
            # The source page folds answers; the notebook lays them out sequentially.
            t = t.replace(
                "解答は折りたたんであります。まずは自分で考えてから開いてください。",
                "解答は問題ごとに配置しています。まずは自分で考えてから解答例のセルを実行してください。",
            )
            # Relative .qmd links in the source become absolute site links here.
            t = re.sub(
                r"\((\d+-[\w-]+)\.qmd\)",
                r"(https://watanabe3tipapa.github.io/lean4-tutorial/\1.html)",
                t,
            )
            if t.strip():
                items.append(("text", t))
            buf.clear()

    i = 0
    while i < len(lines):
        line = lines[i]
        if re.match(r"^:{3,}\s*(\{.*\})?\s*$", line):
            i += 1
            continue
        hm = re.match(r"^(#{1,4})\s+(.*)$", line)
        if hm:
            flush_text()
            items.append(("heading", len(hm.group(1)), clean_heading(hm.group(2))))
            i += 1
            continue
        fm = re.match(r"^```(\S*)\s*$", line)
        if fm:
            flush_text()
            lang = fm.group(1)
            code = []
            i += 1
            while i < len(lines) and not lines[i].startswith("```"):
                code.append(lines[i])
                i += 1
            i += 1
            items.append(("fence", lang, "\n".join(code).strip("\n")))
            continue
        buf.append(line)
        i += 1
    flush_text()
    return items


def problem_id(heading_text):
    m = re.search(r"(\d+-\d+)", heading_text)
    return m.group(1) if m else None


def wrap_lean_cell(code):
    return "lean_code = r'''\n" + code.rstrip() + "\n'''\nresult = run_lean(lean_code)"


def build_exercise_cells(items):
    """Return list of ('md'|'lean', text)."""
    cells = []
    md_buf = []          # current markdown cell lines
    in_answer = False
    answer_code = []     # lean fences of current answer
    answer_after = []    # markdown after the fence in current answer
    current_problem = None

    def flush_md():
        nonlocal md_buf
        t = "\n".join(md_buf).strip("\n")
        if t.strip():
            cells.append(("md", t))
        md_buf = []

    def flush_answer():
        nonlocal answer_code, answer_after, in_answer
        if in_answer and answer_code:
            code = "\n\n".join(answer_code)
            pid = current_problem
            if pid in PREAMBLES:
                code = PREAMBLES[pid].rstrip() + "\n\n" + code
            cells.append(("lean", code))
            if answer_after:
                cells.append(("md", "\n".join(answer_after).strip("\n")))
        answer_code = []
        answer_after = []
        in_answer = False

    for item in items:
        if item[0] == "heading":
            level, text = item[1], item[2]
            flush_answer()
            flush_md()
            if level == 3 and text.startswith("解答例"):
                current_problem = problem_id(text)
                md = f"### {text}"
                if current_problem in PREAMBLE_NOTES:
                    md += f"\n\n{PREAMBLE_NOTES[current_problem]}"
                cells.append(("md", md))
                in_answer = True
            elif level == 3 and text.startswith("問題"):
                current_problem = problem_id(text)
                md_buf = [f"### {text}"]
            else:
                md_buf = ["#" * level + " " + text]
        elif item[0] == "fence":
            lang, code = item[1], item[2]
            if in_answer and lang == "lean":
                answer_code.append(code)
            elif in_answer:
                answer_after.append(f"```{lang}\n{code}\n```")
            else:
                md_buf.append(f"```{lang}\n{code}\n```")
        else:
            if in_answer:
                answer_after.append(item[1])
            else:
                md_buf.append(item[1])
    flush_answer()
    flush_md()
    return cells


def build_example_cells(items):
    """Group by level-2 headings; one accumulated lean cell per group."""
    cells = []
    group_heading = None
    group_texts = []
    group_code = []

    def flush():
        nonlocal group_heading, group_texts, group_code
        if group_heading is None:
            return
        md = group_heading
        body = "\n\n".join(t for t in group_texts if t.strip())
        if body:
            md += "\n\n" + body
        cells.append(("md", md))
        if group_code:
            cells.append(("lean", "\n\n".join(group_code)))
        group_heading = None
        group_texts = []
        group_code = []

    for item in items:
        if item[0] == "heading" and item[1] == 2:
            flush()
            group_heading = f"## {item[2]}"
        elif item[0] == "heading":
            # deeper headings inside a section stay as text
            if group_heading is None:
                group_heading = f"## {item[2]}"
            else:
                group_texts.append("#" * item[1] + " " + item[2])
        elif item[0] == "fence":
            if item[1] == "lean":
                group_code.append(item[2])
            else:
                group_texts.append(f"```{item[1]}\n{item[2]}\n```")
        else:
            if group_heading is None:
                group_heading = ""
            group_texts.append(item[1])
    flush()
    return cells


def to_source(text):
    lines = text.splitlines(keepends=True)
    if not lines:
        return []
    return [ln if ln.endswith("\n") else ln + "\n" for ln in lines[:-1]] + [lines[-1]]


def main():
    if shutil.which("lean") is None:
        print("error: lean not found on PATH (install elan first)", file=sys.stderr)
        return 1
    ex_items = parse_qmd(fetch(f"{SRC_BASE}/10-exercises.qmd"))
    ex_cells = build_exercise_cells(ex_items)
    ex2_items = parse_qmd(fetch(f"{SRC_BASE}/11-examples.qmd"))
    ex2_cells = build_example_cells(ex2_items)

    spec = [
        ("md", BADGE),
        ("md", INTRO),
        ("md", SETUP_MD),
        ("code", SETUP_CODE),
        ("md", HELPER_MD),
        ("code", HELPER_CODE),
        ("md", PART1_MD),
    ] + ex_cells + [
        ("md", PART2_MD),
    ] + ex2_cells + [
        ("md", CLOSING_MD),
    ]

    ns = {}
    failures = []
    final = []
    exec_count = 0
    last_heading = ""
    # spec entries from builders use kind 'lean'; handwritten use 'code'
    for kind, text in spec:
        if kind == "md":
            final.append({"cell_type": "markdown", "metadata": {}, "source": to_source(text)})
            for line in text.splitlines():
                if line.startswith("#"):
                    last_heading = line.strip()
        else:
            src = wrap_lean_cell(text) if kind == "lean" else text
            cell = {"cell_type": "code", "execution_count": None, "metadata": {},
                    "outputs": [], "source": to_source(src)}
            exec_count += 1
            cell["execution_count"] = exec_count
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                exec(compile(src, "<cell>", "exec"), ns)
            out = buf.getvalue()
            if out:
                cell["outputs"] = [{"output_type": "stream", "name": "stdout",
                                    "text": out.splitlines(keepends=True)}]
            if kind == "lean":
                result = ns.get("result")
                if result is None or getattr(result, "returncode", 1) != 0:
                    failures.append(f"{last_heading}: lean exit={getattr(result, 'returncode', '?')}")
            final.append(cell)
            print(f"executed code cell {exec_count} ({kind})")
    if failures:
        print("LEAN FAILURES:", file=sys.stderr)
        for f in failures:
            print(" -", f, file=sys.stderr)
        return 1
    nb = {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {
            "colab": {"provenance": [], "gpuType": "T4"},
            "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            "language_info": {"name": "python", "version": "3.11.0"},
        },
        "cells": final,
    }
    OUT.write_text(json.dumps(nb, ensure_ascii=False, indent=1), encoding="utf-8")
    OUT.chmod(0o644)
    print("written", OUT, "cells", len(final))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

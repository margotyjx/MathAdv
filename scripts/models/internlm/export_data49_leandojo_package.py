#!/usr/bin/env python3
"""
Materialize ``data_4_9/prover_problems.jsonl`` into a Lean 4 Lake package LeanDojo can open.

Writes under ``--output`` (default ``leandojo_data49_package`` next to this script's benchmark root):

  - ``lean-toolchain``, ``lakefile.lean`` (mathlib dependency, pinned tag)
  - ``BenchmarkData49/<category>.lean`` — one namespace per category; each theorem keeps ``:= by`` + ``sorry`` so ``lake build`` succeeds
  - ``data49_leandojo.jsonl`` — rows with ``url``, ``commit``, ``file_path``, ``full_name``, ``split``, ``statement``

**You must** then::

  cd <output>
  lake update && lake build
  git init && git add -A && git commit -m "data_4_9 for LeanDojo"
  # push to GitHub (or internal remote), then re-run this exporter with the same
  # filters plus ``--repo-url`` and ``--repo-commit``, or edit ``data49_leandojo.jsonl`` by hand.

**Full package (whole dataset):** run with **no** ``--category`` and **no** ``--limit`` (and do not pass ``--smoke``). Every row in ``prover_problems.jsonl`` is exported. Categories live in separate files: ``BenchmarkData49/<category>.lean``.

**InternLM / LeanDojo workflow (recommended):** export and ``lake build`` **once** for the full dataset, push **one** git repo, then use ``scripts/slice_data49_leandojo_jsonl.py`` to write a smaller JSONL (e.g. first 5 calculus rows) that points at the **same** ``url``/``commit`` — no second export and no second build.

**Smoke via re-export (optional):** ``--smoke`` or ``--category calculus_4_9 --limit 5`` with a different ``--output`` still works if you want a tiny tree; for LeanDojo, slicing the JSONL is usually simpler.

``full_name`` is ``<problem_ns>.<theorem_name>`` (e.g. ``p0_main.Gallian_1``) where ``problem_ns`` is
derived from each row's ``id``. This matches how LeanDojo's traced AST qualifies names (in-file
``namespace`` segments only), **not** the full Lake module prefix ``BenchmarkData49.<category>``.
Using the long module-prefixed form breaks ``Dojo`` / ``get_traced_theorem``.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
BENCH_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(SCRIPT_DIR)))

DEFAULT_HEADER = """import Mathlib
import Aesop

set_option maxHeartbeats 0

universe u v w

open BigOperators Real Nat Topology Rat
open Filter
open MeasureTheory

/-- Dataset placeholder: some rows reference this name without a full definition in the source JSONL. -/
noncomputable def integralOverSquareBoundary : ℂ := 0

"""

LEAN_TOOLCHAIN = "leanprover/lean4:v4.9.0\n"


def make_lakefile() -> str:
    """Lake layout compatible with LeanDojo ExtractData / Dojo.

    Sources live at ``BenchmarkData49/<cat>.lean`` (module ``BenchmarkData49.<cat>``).

    Using ``srcDir := "BenchmarkData49"`` with short roots ``abstract_algebra_4_9`` made Lake
    emit **flat** ``.lake/build/lib/<cat>.olean``. LeanDojo only traces a file when
    ``.lake/build/lib/<same/path/as/source>.olean`` exists, so it **never** produced
    ``BenchmarkData49/<cat>.ast.json`` and Dojo failed with missing ``*.ast.json``.

    ``srcDir := "."`` + root ``BenchmarkData49`` + glob ``BenchmarkData49.+`` builds every
    submodule under ``BenchmarkData49/`` into ``lib/BenchmarkData49/<cat>.olean`` (no barrel
    ``BenchmarkData49.lean`` required).
    """
    return """import Lake
open Lake DSL

package «lean4-benchmark-leandojo-data49» where
  leanOptions := #[⟨`autoImplicit, false⟩]

require mathlib from git
  "https://github.com/leanprover-community/mathlib4.git" @ "v4.9.0"

@[default_target]
lean_lib «BenchmarkData49» where
  srcDir := "."
  roots := #[`BenchmarkData49]
  globs := #[`BenchmarkData49.+]
"""


def normalize_lean_dojo_repo_url(url: str) -> str:
    """Strip a trailing ``.git`` from HTTPS clone URLs.

    LeanDojo's ``url_to_repo`` does ``get_repo("/".join(url.split("/")[-2:]))``; with
    ``.../lean4_9_data.git`` that becomes ``owner/lean4_9_data.git``, which is not a
    valid GitHub repo name and yields **404** from the API. ``curl`` to
    ``/repos/owner/repo`` does not use the ``.git`` suffix.
    """
    u = url.rstrip().rstrip("/")
    if u.endswith(".git"):
        u = u[:-4]
    return u


def lean4_theorem_fixes(text: str) -> str:
    """Small normalizations so Mathlib 4.9 + ``autoImplicit=false`` can parse exported snippets."""
    # In some positions Lean does not parse the ``ℝ≥0∞`` notation; ``ENNReal`` is equivalent.
    text = text.replace("ℝ≥0∞", "ENNReal")
    return text


def prepare_theorem_block(text: str) -> str:
    """Keep source theorem text; ``lake build`` requires at least one tactic after ``:= by``."""
    return lean4_theorem_fixes(text).rstrip() + "\n"


def parse_theorem_name(lean_block: str) -> Optional[str]:
    m = re.search(r"^\s*(theorem|lemma|example)\s+([^\s.:]+)", lean_block, re.MULTILINE)
    return m.group(2) if m else None


def category_namespace(category: str) -> str:
    """Category string is already a valid Lean ident in this dataset."""
    if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", category):
        raise ValueError(f"invalid category for namespace: {category!r}")
    return category


def problem_namespace_suffix(r: Dict[str, Any], idx: int) -> str:
    """Stable Lean namespace segment per row so concatenated problems do not redeclare the same names."""
    raw = r.get("id")
    if raw is None:
        return f"p{idx}"
    s = "".join((c if (c.isalnum() or c == "_") else "_") for c in str(raw))
    s = re.sub(r"_+", "_", s).strip("_")
    if not s:
        return f"p{idx}"
    if s[0].isdigit():
        s = "p" + s
    return s


def load_problems(
    data_dir: str, categories: Optional[List[str]], limit: Optional[int]
) -> List[Dict[str, Any]]:
    path = os.path.join(data_dir, "prover_problems.jsonl")
    rows = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            if categories and r.get("category") not in categories:
                continue
            rows.append(r)
            if limit is not None and len(rows) >= limit:
                break
    return rows


def group_by_category(rows: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    g: Dict[str, List[Dict[str, Any]]] = {}
    for r in rows:
        c = r.get("category") or "unknown"
        g.setdefault(c, []).append(r)
    return g


def write_jsonl(
    path: Path,
    entries: List[Tuple[str, str, str]],
    row_by_fq: Dict[str, Dict[str, Any]],
    url: str,
    commit: str,
    split: str,
) -> None:
    url = normalize_lean_dojo_repo_url(url)
    with open(path, "w", encoding="utf-8") as wf:
        for category, file_path, fq in entries:
            base = row_by_fq.get(fq, {})
            stmt = (base.get("problem") or base.get("statement") or "").replace("\n", " ")[:500]
            rec = {
                "url": url,
                "commit": commit,
                "file_path": file_path,
                "full_name": fq,
                "split": split,
                "statement": stmt,
            }
            wf.write(json.dumps(rec, ensure_ascii=False) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", default=os.path.join(BENCH_ROOT, "data_4_9"), help="Directory with prover_problems.jsonl")
    ap.add_argument("--output", default=os.path.join(BENCH_ROOT, "leandojo_data49_package"), help="Package root to write")
    ap.add_argument(
        "--smoke",
        action="store_true",
        help="Test-sized export: calculus_4_9 only, first 5 problems (sets --category/--limit unless you already pass them).",
    )
    ap.add_argument("--category", action="append", default=None, help="Repeat to filter (default: all categories)")
    ap.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Max problems after filter (counted among matching rows only; default: no cap = full dataset)",
    )
    ap.add_argument("--split", default="test", help="split field in JSONL (default test for minif2f-test driver)")
    ap.add_argument("--repo-url", default="", help="Remote URL after git push (embeds in JSONL)")
    ap.add_argument("--repo-commit", default="", help="Full commit SHA after push (embeds in JSONL)")
    args = ap.parse_args()
    if args.smoke:
        if args.category is None:
            args.category = ["calculus_4_9"]
        if args.limit is None:
            args.limit = 5
    out = Path(args.output).resolve()
    out.mkdir(parents=True, exist_ok=True)

    rows = load_problems(args.data_dir, args.category, args.limit)
    if not rows:
        print("no rows selected", file=sys.stderr)
        return 1
    grouped = group_by_category(rows)
    (out / "lean-toolchain").write_text(LEAN_TOOLCHAIN, encoding="utf-8")
    (out / "lakefile.lean").write_text(make_lakefile(), encoding="utf-8")

    # Map full_name -> row (last wins if duplicate fq - should not happen)
    row_by_fq: Dict[str, Dict[str, Any]] = {}
    entries: List[Tuple[str, str, str]] = []
    bench = out / "BenchmarkData49"
    bench.mkdir(parents=True, exist_ok=True)
    for category, items in sorted(grouped.items()):
        ns = category_namespace(category)
        # Module is BenchmarkData49.<ns> (see lakefile roots); do not wrap in extra
        # namespace BenchmarkData49 / namespace <ns> or names become duplicated.
        lines = [
            DEFAULT_HEADER.rstrip(),
            "",
        ]
        for idx, r in enumerate(items):
            raw = (r.get("lean4_theorem") or "").strip()
            if not raw:
                continue
            name = parse_theorem_name(raw)
            if not name:
                print(f"skip row {r.get('id')}: cannot parse theorem name", file=sys.stderr)
                continue
            ps = problem_namespace_suffix(r, idx)
            body = prepare_theorem_block(raw)
            lines.append(f"namespace {ps}")
            lines.append(body.rstrip())
            lines.append(f"end {ps}")
            lines.append("")
            # Must match LeanDojo TracedFile._post_process_lean4 (namespace stack only).
            fq = f"{ps}.{name}"
            rel = f"BenchmarkData49/{category}.lean"
            entries.append((category, rel, fq))
            row_by_fq[fq] = r
        lines.append("")
        (bench / f"{category}.lean").write_text("\n".join(lines), encoding="utf-8")

    # Stale barrel file breaks Lake if it was generated by an older exporter.
    stale_barrel = bench / "BenchmarkData49.lean"
    if stale_barrel.exists():
        stale_barrel.unlink()

    jsonl_path = out / "data49_leandojo.jsonl"
    if args.repo_url and args.repo_commit:
        write_jsonl(jsonl_path, entries, row_by_fq, args.repo_url, args.repo_commit, args.split)
    else:
        write_jsonl(
            jsonl_path,
            entries,
            row_by_fq,
            "https://example.com/REPLACE_WITH_YOUR_REPO.git",
            "REPLACE_WITH_FULL_COMMIT_SHA",
            args.split,
        )

    readme = out / "README_LEANDOJO.txt"
    if args.smoke:
        export_note = "smoke (--smoke → calculus_4_9, limit 5 unless overridden)"
    elif args.category is None and args.limit is None:
        export_note = "full dataset (all categories, every row in prover_problems.jsonl)"
    else:
        cats = ",".join(args.category) if args.category else "all"
        lim = args.limit if args.limit is not None else "none"
        export_note = f"filtered (category={cats}, limit={lim})"
    readme.write_text(
        f"""LeanDojo package generated from data_4_9 ({len(entries)} theorems).

Export: {export_note}

1) Build:
   cd {out}
   export MATHLIB_NO_CACHE_ON_UPDATE=1   # optional: if binary cache download fails
   lake update
   lake build

2) Git + remote (LeanDojo clones by URL):
   git init
   git add -A
   git commit -m "data_4_9 LeanDojo export"
   gh repo create ...   # or add origin
   git remote add origin <URL>
   git push -u origin main

3) Re-run this exporter with real --repo-url and --repo-commit after push (same filters), or edit:
   {jsonl_path}

4) Environment:
   export GITHUB_ACCESS_TOKEN=...   # for LeanDojo GitHub API (private repos need repo scope)

5) Private GitHub repos:
   LeanDojo reads lean-toolchain via https://raw.githubusercontent.com/... without sending your token.
   Private repos return 404 there, so Dojo init fails even when the API works. Fix: make this dataset
   repo public, or host a public mirror used only for the benchmark.

JSONL path: {jsonl_path}
""",
        encoding="utf-8",
    )

    print(f"Wrote package under {out}")
    print(f"JSONL: {jsonl_path} (replace placeholder url/commit unless you passed --repo-url/--repo-commit)")
    print(readme.read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

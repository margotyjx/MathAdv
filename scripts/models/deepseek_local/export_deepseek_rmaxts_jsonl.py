#!/usr/bin/env python3
"""
Export benchmark problems to DeepSeek-Prover-V1.5 RMaxTS JSONL schema.

Each line matches ``datasets/minif2f.jsonl`` in the upstream repo:
``name``, ``split``, ``informal_prefix``, ``formal_statement`` (ends with ``:= by\\n``),
``header`` (Lean preamble), optional ``goal`` omitted (upstream sometimes has it).

Run upstream search from the DeepSeek-Prover-V1.5 clone, e.g.::

    export DEEPSEEK_RMAXTS_DATA_JSONL=/path/to/exported.jsonl
    cd /path/to/DeepSeek-Prover-V1.5
    python -m prover.launch --config=/path/to/lean4_benchmark/configs/deepseek_rmaxts/smoke_rmaxts.py --log_dir=logs/smoke
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
BENCHMARK_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(SCRIPT_DIR)))
PARENT_SCRIPTS = os.path.join(BENCHMARK_ROOT, "scripts")
if PARENT_SCRIPTS not in sys.path:
    sys.path.insert(0, PARENT_SCRIPTS)

from verify_lean4 import DEFAULT_HEADER  # noqa: E402
from run_provers import (  # noqa: E402
    filter_problems_by_category,
    load_minif2f_tasks,
    load_prover_problems,
)


def _formal_statement_from_lean4_theorem(lean4_theorem: str) -> str:
    """
    Normalize for RMaxTS root check: ``header + formal_statement + \"  sorry\"`` must parse.

    Handles:
    - ``sorry`` / ``admit`` placeholders and ``end Namespace`` after the theorem
    - ``:=`` + placeholder on the next line (rewrite to ``:= by``)
    - Multi-declaration blobs: keep only through the **last** ``:= by`` (target theorem proof slot)
    """
    s = (lean4_theorem or "").strip()
    lines = s.splitlines()
    for i, line in enumerate(lines):
        tok = line.strip()
        if tok not in {"sorry", "admit"}:
            continue
        j = i - 1
        while j >= 0 and not lines[j].strip():
            j -= 1
        if j >= 0 and re.search(r":=\s*$", lines[j]):
            lines[j] = re.sub(r":=\s*$", ":= by", lines[j])
        lines[i] = re.sub(r"^\s*(?:sorry|admit)\s*$", "  sorry", line)
    s_norm = "\n".join(lines).strip()

    matches = list(re.finditer(r":=\s*by\b", s_norm))
    if matches:
        body = s_norm[: matches[-1].end()].rstrip()
    else:
        body = s_norm.rstrip()
    if not body.endswith("\n"):
        body = body + "\n"
    return body


def _informal_from_problem(problem: str | None, fallback_name: str) -> str:
    t = (problem or "").strip()
    if not t:
        return f"/-- miniF2F / benchmark: {fallback_name} -/\n"
    one_line = " ".join(t.split())
    return f"/-- {one_line} -/\n"


def _normalize_mc_answer_label(answer: str | None) -> str:
    text = (answer or "").strip().lower()
    if not text:
        return ""
    m = re.search(r"\(([a-z])\)", text)
    if m:
        return m.group(1)
    m = re.search(r"\b([a-z])\b", text)
    if m:
        return m.group(1)
    return ""


def _extract_mc_option_map(question: str | None) -> tuple[str, dict[str, str]]:
    text = (question or "").strip()
    if not text:
        return "", {}
    lines = text.splitlines()
    first_line = lines[0].strip()
    option_map: dict[str, str] = {}
    for line in lines:
        stripped = line.strip()
        m = re.match(r"^\(([a-z])\)\s*(.+?)\s*$", stripped, flags=re.IGNORECASE)
        if not m:
            continue
        option_map[m.group(1).lower()] = " ".join(m.group(2).split())
    return first_line, option_map


def _build_mc_hint(question: str | None, answer: str | None) -> str:
    label = _normalize_mc_answer_label(answer)
    first_line, option_map = _extract_mc_option_map(question)
    if not label or not first_line:
        return ""
    option_text = option_map.get(label)
    if not option_text:
        return ""
    safe_question = first_line.replace('"', "'")
    return f'Hint: the answer to "{safe_question}" is ({label}) {option_text}.'


def _informal_with_hint(problem: str | None, fallback_name: str, question: str | None, answer: str | None) -> str:
    base = _informal_from_problem(problem, fallback_name)
    hint = _build_mc_hint(question, answer)
    if not hint:
        return base
    return base + hint + "\n"


def _load_full_problems_by_id(data_dir: str) -> dict[str, dict]:
    path = os.path.join(data_dir, "full_problems.jsonl")
    if not os.path.isfile(path):
        return {}
    out: dict[str, dict] = {}
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            s = line.strip()
            if not s:
                continue
            row = json.loads(s)
            rid = row.get("id")
            if rid is None:
                continue
            out[str(rid)] = row
    return out


def _row_from_prover_task(
    task: dict,
    default_split: str,
    full_problem_by_id: dict[str, dict] | None = None,
    use_mc_hint: bool = False,
) -> dict:
    tid = str(task.get("id", "unknown"))
    name = tid.replace("/", "_").replace(" ", "_")
    split = task.get("minif2f_split") or task.get("split") or default_split
    lean = task["lean4_theorem"]
    question = task.get("question")
    answer = task.get("answer")
    if (not question or not answer) and full_problem_by_id:
        sid = task.get("source_id")
        base = full_problem_by_id.get(str(sid)) if sid is not None else None
        if base:
            question = question or base.get("question")
            answer = answer or base.get("answer")
    informal_prefix = _informal_from_problem(task.get("problem"), name)
    if use_mc_hint:
        informal_prefix = _informal_with_hint(task.get("problem"), name, question, answer)
    return {
        "name": name,
        "split": split,
        "informal_prefix": informal_prefix,
        "formal_statement": _formal_statement_from_lean4_theorem(lean),
        "header": DEFAULT_HEADER,
    }


def _row_from_minif2f_task(task: dict) -> dict:
    name = task.get("minif2f_full_name") or str(task.get("id", "unknown"))
    split = task.get("minif2f_split") or "valid"
    lean = task["lean4_theorem"]
    stmt = _formal_statement_from_lean4_theorem(lean)
    return {
        "name": name,
        "split": split,
        "informal_prefix": f"/-- miniF2F: {name} -/\n",
        "formal_statement": stmt,
        "header": DEFAULT_HEADER,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Export JSONL for DeepSeek-Prover-V1.5 RMaxTS data_path")
    parser.add_argument(
        "--source",
        choices=("prover", "minif2f"),
        required=True,
        help="prover: data_dir/prover_problems.jsonl; minif2f: InternLM-style JSONL",
    )
    parser.add_argument(
        "--output",
        required=True,
        help="Output JSONL path",
    )
    parser.add_argument(
        "--data-dir",
        default=os.path.join(BENCHMARK_ROOT, "data_4_9"),
        help="(prover) directory with prover_problems.jsonl",
    )
    parser.add_argument(
        "--minif2f-jsonl",
        default=None,
        help="(minif2f) path to minif2f-lean4.*.jsonl",
    )
    parser.add_argument("--split", choices=("valid", "test", "all"), default="all", help="(minif2f) split filter")
    parser.add_argument(
        "--default-split",
        default="valid",
        help="(prover) split field when missing from task",
    )
    parser.add_argument("--limit", type=int, default=None, help="Max rows (smoke tests)")
    parser.add_argument(
        "--category",
        action="append",
        default=None,
        help="(prover) Keep tasks whose category is listed (repeat or comma-separated); same as run_provers.py",
    )
    parser.add_argument(
        "--use-mc-hint",
        action="store_true",
        help="(prover) Append MC-derived hint sentence to informal_prefix when question/answer are available.",
    )
    args = parser.parse_args()

    rows: list[dict] = []
    if args.source == "prover":
        problems = load_prover_problems(args.data_dir)
        problems = filter_problems_by_category(problems, args.category)
        full_problem_by_id = _load_full_problems_by_id(args.data_dir)
        for task in problems:
            rows.append(
                _row_from_prover_task(
                    task,
                    args.default_split,
                    full_problem_by_id,
                    use_mc_hint=args.use_mc_hint,
                )
            )
    else:
        jsonl = args.minif2f_jsonl
        if not jsonl or not os.path.isfile(jsonl):
            print("Error: --minif2f-jsonl must point to an existing file.", file=sys.stderr)
            sys.exit(1)
        tasks = load_minif2f_tasks(jsonl, split=args.split)
        for task in tasks:
            rows.append(_row_from_minif2f_task(task))

    if args.limit is not None:
        rows = rows[: args.limit]

    out_abs = os.path.abspath(args.output)
    out_dir = os.path.dirname(out_abs)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as out:
        for row in rows:
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"Wrote {len(rows)} rows to {args.output}", file=sys.stderr)


if __name__ == "__main__":
    main()

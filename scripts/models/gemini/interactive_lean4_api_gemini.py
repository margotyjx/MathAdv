#!/usr/bin/env python3
import argparse
import json
import os
import sys
from pathlib import Path
from typing import Dict, List, Tuple

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
BENCH_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(SCRIPT_DIR)))
PARENT_SCRIPTS = os.path.join(BENCH_ROOT, "scripts")
if PARENT_SCRIPTS not in sys.path:
    sys.path.insert(0, PARENT_SCRIPTS)

from run_llms import (  # noqa: E402
    DEFAULT_HEADER,
    call_google,
    extract_lean4_proof_body,
    filter_problems_by_category,
    load_full_problems,
    replace_sorry_after_by,
)
from verify_lean4 import verify_lean4_file  # noqa: E402


SYSTEM_PROMPT = (
    "You are a Lean 4 expert. Replace the final `sorry` in the given theorem.\n"
    "Output ONLY the proof/tactics that should appear after `:= by`.\n"
    "Do NOT output `import ...`, `theorem ...`, `:= by`, code fences, or markdown.\n"
    "Do NOT include `sorry` in your output."
)


def _safe_id(value) -> str:
    return str(value).replace(os.sep, "_").replace("/", "_")


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text or "", encoding="utf-8")


def _prompt_for_turn(problem: str, theorem: str, prev_errors: List[str]) -> str:
    base = (
        f"Problem (natural language):\n{problem}\n\n"
        f"Lean 4 theorem to complete (replace `sorry` with your proof):\n"
        f"```lean4\n{DEFAULT_HEADER.strip()}\n\n{theorem.strip()}\n```"
    )
    if not prev_errors:
        return base
    err_blob = "\n".join(f"- {e}" for e in prev_errors if e)
    return (
        f"{base}\n\n"
        "Your previous attempt did not verify. Fix the proof using these Lean errors:\n"
        f"{err_blob}\n"
    )


def _run_one_task(
    *,
    row_id,
    file_task_id: str,
    problem_nl: str,
    lean4_theorem: str,
    model_name: str,
    max_turns: int,
    max_tokens: int,
    out_root: Path,
    lake_path: str,
    lean_workspace: str,
) -> Dict:
    task_root = out_root / "lean4_interactive" / file_task_id
    all_turns: List[Dict] = []
    prev_errors: List[str] = []
    final_verification = None
    final_complete = False

    for turn in range(1, max_turns + 1):
        prompt = _prompt_for_turn(problem_nl, lean4_theorem, prev_errors)
        raw = ""
        generation_error = None
        try:
            raw = call_google(prompt, SYSTEM_PROMPT, model=model_name, max_tokens=max_tokens)
        except Exception as e:
            generation_error = str(e)

        proof_body = extract_lean4_proof_body(raw) if raw else ""
        theorem_filled = replace_sorry_after_by(lean4_theorem, proof_body)
        extracted = DEFAULT_HEADER.strip() + "\n\n" + theorem_filled

        prompt_path = task_root / "prompts" / f"turn_{turn}.txt"
        raw_path = task_root / "raw_outputs" / f"turn_{turn}.txt"
        extracted_path = task_root / "extracted" / f"turn_{turn}.lean"
        _write(prompt_path, f"### system\n{SYSTEM_PROMPT}\n\n### user\n{prompt}\n")
        _write(raw_path, raw)
        _write(extracted_path, extracted)

        verification = verify_lean4_file(
            extracted,
            lake_path=lake_path,
            lean_workspace=lean_workspace,
            header="",
        )
        final_verification = verification
        errs = verification.get("errors", []) or []
        prev_errors = [str(e) for e in errs]
        complete = bool(verification.get("complete"))
        final_complete = complete

        turn_rec = {
            "turn": turn,
            "complete": complete,
            "pass": bool(verification.get("pass")),
            "verify_time": verification.get("verify_time"),
            "errors": errs,
            "model_input_path": str(prompt_path),
            "model_output_path": str(raw_path),
            "extracted_path": str(extracted_path),
        }
        if generation_error:
            turn_rec["generation_error"] = generation_error
        all_turns.append(turn_rec)

        _write(task_root / "verification" / f"turn_{turn}.json", json.dumps(turn_rec, ensure_ascii=False, indent=2))
        if complete:
            break

    return {
        "id": row_id,
        "num_attempts": len(all_turns),
        "final_status": "complete" if final_complete else "failed",
        "pass": bool(final_verification.get("pass")) if final_verification else False,
        "complete": final_complete,
        "verify_time": final_verification.get("verify_time") if final_verification else None,
        "errors": (final_verification.get("errors", []) if final_verification else []),
        "turns": all_turns,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Gemini API interactive Lean4 runner")
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--results-dir", required=True)
    parser.add_argument("--model", default="gemini-1.5-flash")
    parser.add_argument("--max-turns", type=int, default=3)
    parser.add_argument("--lean4-max-tokens", type=int, default=8192)
    parser.add_argument("--lake-path", required=True)
    parser.add_argument("--lean-workspace", required=True)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--category", action="append", default=None)
    args = parser.parse_args()

    if not os.environ.get("GOOGLE_API_KEY") and not os.environ.get("GEMINI_API_KEY"):
        raise RuntimeError("GOOGLE_API_KEY or GEMINI_API_KEY is required")
    if args.max_turns < 1:
        raise RuntimeError("--max-turns must be >= 1")

    problems = load_full_problems(args.data_dir)
    problems = filter_problems_by_category(problems, args.category)
    if args.limit and args.limit > 0:
        problems = problems[: args.limit]

    out_root = Path(args.results_dir) / "llm" / f"gemini_{args.model.replace('/', '_')}"
    if args.category:
        flat = "_".join([part.strip() for item in args.category for part in str(item).split(",") if part.strip()])
        if flat:
            out_root = out_root / flat
    out_root.mkdir(parents=True, exist_ok=True)

    results_path = out_root / "lean4_interactive_results.jsonl"
    if results_path.exists():
        results_path.unlink()

    total = 0
    complete = 0

    def _iter_tasks() -> List[Tuple[str, str, str, object]]:
        tasks: List[Tuple[str, str, str, object]] = []
        for i, row in enumerate(problems):
            rid = row.get("id", i)
            rid_safe = _safe_id(rid)
            theorem = row.get("lean4_theorem")
            if theorem:
                tasks.append((rid_safe, row.get("problem", ""), theorem, rid))
            transformed = row.get("lean4_transformed_theorem")
            if isinstance(transformed, str) and transformed.strip():
                tr_prob = row.get("transformed_problem") or row.get("lean4_transformed_question") or row.get("problem", "")
                tasks.append((f"{rid_safe}_transformed", tr_prob, transformed, f"{rid}_transformed"))
        return tasks

    for task_id, problem_nl, theorem, result_id in _iter_tasks():
        total += 1
        rec = _run_one_task(
            row_id=result_id,
            file_task_id=task_id,
            problem_nl=problem_nl,
            lean4_theorem=theorem,
            model_name=args.model,
            max_turns=args.max_turns,
            max_tokens=args.lean4_max_tokens,
            out_root=out_root,
            lake_path=args.lake_path,
            lean_workspace=args.lean_workspace,
        )
        if rec.get("complete"):
            complete += 1
        with results_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    summary = {
        "model": args.model,
        "max_turns": args.max_turns,
        "tasks": total,
        "complete": complete,
        "complete_rate": (complete / total) if total else 0.0,
    }
    (out_root / "lean4_interactive_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"Interactive Lean4: {complete}/{total} complete")
    print(f"Wrote {results_path}")


if __name__ == "__main__":
    main()

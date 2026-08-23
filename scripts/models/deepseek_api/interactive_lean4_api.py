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
    call_deepseek_completion_parts,
    extract_lean4_proof_body,
    filter_problems_by_category,
    format_lean4_deepseek_raw_file,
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


def _iter_with_progress(items, *, total: int, desc: str):
    """Best-effort tqdm iterator; falls back to plain iteration."""
    try:
        from tqdm import tqdm

        return tqdm(items, total=total, desc=desc, unit="task", file=sys.stderr)
    except Exception:
        return items


def _safe_id(value) -> str:
    return str(value).replace(os.sep, "_").replace("/", "_")


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text or "", encoding="utf-8")


def _load_existing_results(results_path: Path) -> Dict[str, Dict]:
    """
    Load existing JSONL records keyed by task id for resume.

    If duplicate ids exist, keep the last occurrence (most recent write).
    Ignore malformed trailing lines so interrupted runs can still resume.
    """
    existing: Dict[str, Dict] = {}
    if not results_path.exists():
        return existing
    with results_path.open("r", encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            rid = rec.get("id")
            if rid is None:
                continue
            existing[_safe_id(rid)] = rec
    return existing


def _parse_index(name: str, prefix: str) -> int:
    if not name.startswith(prefix):
        return -1
    try:
        return int(name[len(prefix) :])
    except ValueError:
        return -1


def _load_existing_results_from_artifacts(out_root: Path) -> Dict[str, Dict]:
    """
    Recover resumable task records from on-disk attempt artifacts.

    This is used when the JSONL index is missing (e.g., interrupted old runner
    deleted it) but per-task directories still exist.
    """
    recovered: Dict[str, Dict] = {}
    task_root = out_root / "lean4_interactive"
    if not task_root.exists():
        return recovered

    for task_dir in task_root.iterdir():
        if not task_dir.is_dir():
            continue
        attempt_dirs = [p for p in task_dir.iterdir() if p.is_dir() and p.name.startswith("attempt_")]
        attempt_dirs.sort(key=lambda p: _parse_index(p.name, "attempt_"))
        if not attempt_dirs:
            continue
        latest_attempt = attempt_dirs[-1]
        ver_dir = latest_attempt / "verification"
        turn_files = [p for p in ver_dir.iterdir() if p.is_file() and p.name.startswith("turn_") and p.suffix == ".json"] if ver_dir.exists() else []
        turn_files.sort(key=lambda p: _parse_index(p.stem, "turn_"))
        if not turn_files:
            recovered[task_dir.name] = {
                "id": task_dir.name,
                "complete": False,
                "pass": False,
            }
            continue
        try:
            rec = json.loads(turn_files[-1].read_text(encoding="utf-8"))
        except Exception:
            rec = {}
        recovered[task_dir.name] = {
            "id": task_dir.name,
            "complete": bool(rec.get("complete")),
            "pass": bool(rec.get("pass")),
            "verify_time": rec.get("verify_time"),
            "errors": rec.get("errors", []),
        }

    return recovered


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
    pass_k: int,
    max_tokens: int,
    out_root: Path,
    lake_path: str,
    lean_workspace: str,
) -> Dict:
    task_root = out_root / "lean4_interactive" / file_task_id
    attempts: List[Dict] = []
    attempts_used = 0
    final_verification = None
    final_complete = False
    final_turns: List[Dict] = []

    for attempt in range(1, pass_k + 1):
        attempts_used = attempt
        attempt_root = task_root / f"attempt_{attempt}"
        all_turns: List[Dict] = []
        prev_errors: List[str] = []
        attempt_verification = None
        attempt_complete = False

        for turn in range(1, max_turns + 1):
            prompt = _prompt_for_turn(problem_nl, lean4_theorem, prev_errors)
            raw = ""
            generation_error = None
            raw_file_body = ""
            try:
                merged, content, reasoning = call_deepseek_completion_parts(
                    prompt, SYSTEM_PROMPT, model=model_name, max_tokens=max_tokens
                )
                raw = merged
                raw_file_body = format_lean4_deepseek_raw_file(merged, content, reasoning)
            except Exception as e:
                generation_error = str(e)

            proof_body = extract_lean4_proof_body(raw) if raw else ""
            theorem_filled = replace_sorry_after_by(lean4_theorem, proof_body)
            extracted = DEFAULT_HEADER.strip() + "\n\n" + theorem_filled

            prompt_path = attempt_root / "prompts" / f"turn_{turn}.txt"
            raw_path = attempt_root / "raw_outputs" / f"turn_{turn}.txt"
            extracted_path = attempt_root / "extracted" / f"turn_{turn}.lean"
            _write(prompt_path, f"### system\n{SYSTEM_PROMPT}\n\n### user\n{prompt}\n")
            _write(raw_path, raw_file_body if raw_file_body else (generation_error or raw))
            _write(extracted_path, extracted)

            verification = verify_lean4_file(
                extracted,
                lake_path=lake_path,
                lean_workspace=lean_workspace,
                header="",
            )
            attempt_verification = verification
            errs = verification.get("errors", []) or []
            prev_errors = [str(e) for e in errs]
            complete = bool(verification.get("complete"))
            attempt_complete = complete

            turn_rec = {
                "attempt": attempt,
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

            _write(
                attempt_root / "verification" / f"turn_{turn}.json",
                json.dumps(turn_rec, ensure_ascii=False, indent=2),
            )
            if complete:
                break

        attempt_rec = {
            "attempt": attempt,
            "num_turns": len(all_turns),
            "final_status": "complete" if attempt_complete else "failed",
            "pass": bool(attempt_verification.get("pass")) if attempt_verification else False,
            "complete": attempt_complete,
            "verify_time": attempt_verification.get("verify_time") if attempt_verification else None,
            "errors": (attempt_verification.get("errors", []) if attempt_verification else []),
            "turns": all_turns,
        }
        attempts.append(attempt_rec)
        final_verification = attempt_verification
        final_complete = attempt_complete
        final_turns = all_turns
        if attempt_complete:
            break

    return {
        "id": row_id,
        "pass_k": pass_k,
        "attempts_used": attempts_used,
        "num_attempts": attempts_used,
        "num_turns": len(final_turns),
        "final_status": "complete" if final_complete else "failed",
        "pass": bool(final_verification.get("pass")) if final_verification else False,
        "complete": final_complete,
        "verify_time": final_verification.get("verify_time") if final_verification else None,
        "errors": (final_verification.get("errors", []) if final_verification else []),
        "turns": final_turns,
        "attempts": attempts,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="DeepSeek API interactive Lean4 runner")
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--results-dir", required=True)
    parser.add_argument("--model", default="deepseek-chat")
    parser.add_argument("--max-turns", type=int, default=3)
    parser.add_argument("--pass-k", type=int, default=1)
    parser.add_argument("--lean4-max-tokens", type=int, default=8192)
    parser.add_argument("--lake-path", required=True)
    parser.add_argument("--lean-workspace", required=True)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--category", action="append", default=None)
    args = parser.parse_args()

    if not os.environ.get("DEEPSEEK_API_KEY"):
        raise RuntimeError("DEEPSEEK_API_KEY is required")
    if args.max_turns < 1:
        raise RuntimeError("--max-turns must be >= 1")
    if args.pass_k < 1:
        raise RuntimeError("--pass-k must be >= 1")

    problems = load_full_problems(args.data_dir)
    problems = filter_problems_by_category(problems, args.category)
    if args.limit and args.limit > 0:
        problems = problems[: args.limit]

    out_root = Path(args.results_dir) / "llm" / f"deepseek_{args.model.replace('/', '_')}"
    if args.category:
        flat = "_".join([part.strip() for item in args.category for part in str(item).split(",") if part.strip()])
        if flat:
            out_root = out_root / flat
    out_root.mkdir(parents=True, exist_ok=True)

    results_path = out_root / "lean4_interactive_results.jsonl"
    existing_results = _load_existing_results(results_path)
    if not existing_results and not results_path.exists():
        existing_results = _load_existing_results_from_artifacts(out_root)
        if existing_results:
            print(
                f"[resume] recovered {len(existing_results)} task records from artifact folders",
                file=sys.stderr,
                flush=True,
            )
    completed_existing = sum(1 for rec in existing_results.values() if rec.get("complete"))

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

    tasks = _iter_tasks()
    pending_tasks = [t for t in tasks if t[0] not in existing_results]
    if existing_results:
        print(
            f"[resume] found {len(existing_results)} existing task records in {results_path}; "
            f"processing {len(pending_tasks)} pending tasks",
            file=sys.stderr,
            flush=True,
        )

    complete = completed_existing
    for task_id, problem_nl, theorem, result_id in _iter_with_progress(
        pending_tasks,
        total=len(pending_tasks),
        desc="Lean4Interactive",
    ):
        rec = _run_one_task(
            row_id=result_id,
            file_task_id=task_id,
            problem_nl=problem_nl,
            lean4_theorem=theorem,
            model_name=args.model,
            max_turns=args.max_turns,
            pass_k=args.pass_k,
            max_tokens=args.lean4_max_tokens,
            out_root=out_root,
            lake_path=args.lake_path,
            lean_workspace=args.lean_workspace,
        )
        if rec.get("complete"):
            complete += 1
        with results_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    total = len(tasks)
    summary = {
        "model": args.model,
        "max_turns": args.max_turns,
        "pass_k": args.pass_k,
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

#!/usr/bin/env python3
"""
Prepare benchmark JSONL files from extracted_problems.jsonl.

Outputs:
- prover_problems.jsonl: legacy format used by prover runners (one row per theorem task).
- full_problems.jsonl: full extracted rows with id/category.
- combined_prover_problems.jsonl: one row per source problem with paired
  original/transformed theorem fields for combined evaluation outputs.

Additionally, each record includes `category`, derived from `source_file`.
"""

import argparse
import glob
import json
import os
import sys

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
_REPO_ROOT = os.path.abspath(os.path.join(_SCRIPT_DIR, "..", ".."))
_DEFAULT_INPUT_DIR = os.path.join(_REPO_ROOT, "Lean4Data_4_9")
_DEFAULT_DATA_DIR = os.path.join(os.path.dirname(_SCRIPT_DIR), "data_4_9")


def extract_category(obj: dict):
    """
    Derive a category label from `source_file` (e.g. `calculus.lean` -> `calculus`).
    Returns None when `source_file` is missing or empty.
    """
    source_file = obj.get("source_file")
    if not source_file:
        return None
    base = os.path.basename(str(source_file))
    root, _ext = os.path.splitext(base)
    return root if root else None


def resolve_input_jsonl_files(input_path: str) -> list:
    """
    If input_path is a directory, return sorted paths matching extracted_problems*.jsonl.
    If it is a file, return [input_path].
    """
    abs_in = os.path.abspath(input_path)
    if os.path.isdir(abs_in):
        pattern = os.path.join(abs_in, "extracted_problems*.jsonl")
        files = sorted(glob.glob(pattern))
        if not files:
            print(
                f"error: no extracted_problems*.jsonl files under {abs_in}",
                file=sys.stderr,
            )
            sys.exit(1)
        return files
    if os.path.isfile(abs_in):
        return [abs_in]
    print(f"error: input path is not a file or directory: {abs_in}", file=sys.stderr)
    sys.exit(1)


def main():
    parser = argparse.ArgumentParser(description="Prepare benchmark data from extracted_problems.jsonl")
    parser.add_argument(
        "--input",
        default=_DEFAULT_INPUT_DIR,
        help="Path to extracted_problems.jsonl, or a directory of extracted_problems*.jsonl (merged in sorted order)",
    )
    parser.add_argument(
        "--data-dir",
        default=_DEFAULT_DATA_DIR,
        help="Directory to write prover_problems.jsonl and full_problems.jsonl",
    )
    args = parser.parse_args()

    input_files = resolve_input_jsonl_files(args.input)
    data_dir = os.path.abspath(args.data_dir)
    os.makedirs(data_dir, exist_ok=True)

    prover_path = os.path.join(data_dir, "prover_problems.jsonl")
    full_path = os.path.join(data_dir, "full_problems.jsonl")
    combined_path = os.path.join(data_dir, "combined_prover_problems.jsonl")

    prover_count = 0
    full_count = 0
    combined_count = 0
    idx = 0

    with open(prover_path, "w", encoding="utf-8") as fprover, \
         open(full_path, "w", encoding="utf-8") as ffull, \
         open(combined_path, "w", encoding="utf-8") as fcombined:
        for input_path in input_files:
            with open(input_path, "r", encoding="utf-8") as fin:
                for line in fin:
                    line = line.strip()
                    if not line:
                        continue
                    obj = json.loads(line)
                    category = extract_category(obj)
                    transformed_text = obj.get("transformed_problem")
                    if transformed_text is None:
                        transformed_text = obj.get("transformed_question")
                    transformed_theorem = obj.get("lean4_transformed_theorem")

                    # Full problems: entire row + id
                    full_row = {"id": idx, "category": category, **obj}
                    ffull.write(json.dumps(full_row, ensure_ascii=False) + "\n")
                    full_count += 1

                    # Combined evaluation problems: one row per source problem.
                    combined_row = {
                        "id": idx,
                        "source_id": idx,
                        "category": category,
                        "original_problem": obj.get("problem"),
                        "original_theorem": obj.get("lean4_theorem"),
                        "transformed_problem": transformed_text,
                        "transformed_theorem": transformed_theorem,
                    }
                    fcombined.write(json.dumps(combined_row, ensure_ascii=False) + "\n")
                    combined_count += 1

                    # Prover problems: main theorem
                    problem = obj.get("problem")
                    lean4_theorem = obj.get("lean4_theorem")
                    if lean4_theorem:
                        prover_main = {
                            "id": f"{idx}_main",
                            "source_id": idx,
                            "task_type": "main",
                            "category": category,
                            "problem": problem,
                            "lean4_theorem": lean4_theorem,
                            "transformed_problem": transformed_text,
                            "lean4_transformed_theorem": transformed_theorem,
                        }
                        fprover.write(json.dumps(prover_main, ensure_ascii=False) + "\n")
                        prover_count += 1

                        # Prover problems: transformed theorem when present
                        if transformed_text and transformed_theorem:
                            prover_transformed = {
                                "id": f"{idx}_transformed",
                                "source_id": idx,
                                "task_type": "transformed",
                                "category": category,
                                "problem": transformed_text,
                                "lean4_theorem": transformed_theorem,
                                "transformed_problem": None,
                                "lean4_transformed_theorem": None,
                            }
                            fprover.write(json.dumps(prover_transformed, ensure_ascii=False) + "\n")
                            prover_count += 1

                    idx += 1

    print(f"Sources ({len(input_files)}): " + ", ".join(os.path.basename(f) for f in input_files))
    print(f"Wrote {prover_count} prover tasks to {prover_path}")
    print(f"Wrote {full_count} full problems to {full_path}")
    print(f"Wrote {combined_count} combined prover problems to {combined_path}")


if __name__ == "__main__":
    main()

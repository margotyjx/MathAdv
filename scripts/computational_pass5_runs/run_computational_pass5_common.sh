#!/usr/bin/env bash
# Common runner for computational-only pass@K (default 5) on Data49 via scripts/run_llms.py.
# This runner never executes MC tasks.
#
# Required:
#   MODEL_NAME
#
# Optional:
#   BENCH_ROOT, FAMILY, RESULTS_PARENT, RUN_TS/RESUME_TS, SOURCE_JSONL, CATEGORY, LIMIT
#   PASS_K (default 5), COMPUTATIONAL_MAX_TOKENS (default 2048)
#
# Outputs:
#   single run output:
#     .../llm/huggingface_<model>/[<category>/]{computational_results.jsonl,computational_transformed_results.jsonl}
#   aggregate:
#     .../pass_at_k_results.jsonl
#     .../pass_at_k_summary.json

set -euo pipefail

export ELAN_HOME="${ELAN_HOME:-/export/jyuan98/elan}"
export PATH="${ELAN_HOME}/bin:${PATH}"
export HF_HOME="${HF_HOME:-/export/jyuan98/.cache}"
export HUGGINGFACE_HUB_CACHE="${HUGGINGFACE_HUB_CACHE:-/export/jyuan98/.cache/huggingface/hub}"
export TRANSFORMERS_CACHE="${TRANSFORMERS_CACHE:-/export/jyuan98/.cache/transformers}"
export XDG_CONFIG_HOME="${XDG_CONFIG_HOME:-/export/jyuan98/.config}"
export CACHE_DIR="${CACHE_DIR:-/export/jyuan98/.cache/lean_dojo}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BENCH_ROOT="${BENCH_ROOT:-$(cd "${SCRIPT_DIR}/../.." && pwd)}"
SCRIPTS_DIR="${BENCH_ROOT}/scripts"

MODEL_NAME="${MODEL_NAME:-}"
if [[ -z "$MODEL_NAME" ]]; then
  echo "error: MODEL_NAME is required" >&2
  exit 1
fi

FAMILY="${FAMILY:-custom}"
SOURCE_JSONL="${SOURCE_JSONL:-${BENCH_ROOT}/data_4_9/full_problems.jsonl}"
CATEGORY="${CATEGORY:-}"
LIMIT="${LIMIT:-0}"
PASS_K="${PASS_K:-5}"
COMPUTATIONAL_MAX_TOKENS="${COMPUTATIONAL_MAX_TOKENS:-2048}"
RUN_TS="${RESUME_TS:-${RUN_TS:-$(date +%Y-%m-%d_%H-%M-%S)}}"
RESULTS_PARENT="${RESULTS_PARENT:-${BENCH_ROOT}/results/computational_pass5/${FAMILY}/${RUN_TS}}"
MODEL_SLUG="${MODEL_NAME//\//_}"
MODEL_ROOT="${RESULTS_PARENT}/${MODEL_SLUG}"

if [[ -n "${RESUME_TS:-}" && ! -d "$RESULTS_PARENT" ]]; then
  echo "error: RESUME_TS directory not found: $RESULTS_PARENT" >&2
  exit 1
fi

if [[ ! -f "$SOURCE_JSONL" ]]; then
  echo "error: source jsonl not found: $SOURCE_JSONL" >&2
  exit 1
fi

if ! [[ "$PASS_K" =~ ^[1-9][0-9]*$ ]]; then
  echo "error: PASS_K must be a positive integer (got: $PASS_K)" >&2
  exit 1
fi

mkdir -p "$MODEL_ROOT"

MODEL_SUBDIR="huggingface_${MODEL_NAME//\//_}"

COMMON_ARGS=()
if [[ -n "$CATEGORY" ]]; then
  COMMON_ARGS+=(--category "$CATEGORY")
fi
if [[ "$LIMIT" != "0" ]]; then
  COMMON_ARGS+=(--limit "$LIMIT")
fi

echo "=== Computational pass@K runner ==="
echo "family=$FAMILY"
echo "model=$MODEL_NAME"
echo "pass_k=$PASS_K"
echo "source_jsonl=$SOURCE_JSONL"
echo "model_root=$MODEL_ROOT"
if [[ -n "$CATEGORY" ]]; then
  echo "category=$CATEGORY"
fi
if [[ "$LIMIT" != "0" ]]; then
  echo "limit=$LIMIT"
fi

python3 "${SCRIPTS_DIR}/run_llms.py" \
  --provider huggingface \
  --model "$MODEL_NAME" \
  --task computational_suite \
  --data-dir "$(dirname "$SOURCE_JSONL")" \
  --results-dir "$MODEL_ROOT" \
  --computational-max-tokens "$COMPUTATIONAL_MAX_TOKENS" \
  --computational-pass-k "$PASS_K" \
  "${COMMON_ARGS[@]}"

PASS_RESULTS="${MODEL_ROOT}/pass_at_k_results.jsonl"
PASS_SUMMARY="${MODEL_ROOT}/pass_at_k_summary.json"
python3 - "$MODEL_ROOT" "$MODEL_NAME" "$PASS_K" "${CATEGORY:-}" "$PASS_RESULTS" "$PASS_SUMMARY" <<'PY'
import json
import os
import sys
from pathlib import Path

model_root, model_name, k_raw, category, out_jsonl, out_summary = sys.argv[1:7]
k = int(k_raw)
cat = category.strip()
model_subdir = "huggingface_" + model_name.replace("/", "_")
base = Path(model_root) / "llm" / model_subdir
if cat:
    base = base / cat

comp_path = base / "computational_results.jsonl"
trans_path = base / "computational_transformed_results.jsonl"

def load_rows(path: Path):
    rows = []
    if not path.is_file():
        return rows
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            rows.append(json.loads(line))
    return rows

comp_rows = load_rows(comp_path)
trans_rows = load_rows(trans_path)
comp_map = {r.get("id"): r for r in comp_rows if r.get("id") is not None}
trans_map = {r.get("id"): r for r in trans_rows if r.get("id") is not None}
all_ids = sorted(set(comp_map.keys()) | set(trans_map.keys()), key=lambda x: str(x))

rows = []
comp_pass_count = 0
trans_pass_count = 0
joint_pass_count = 0
for rid in all_ids:
    c = comp_map.get(rid, {})
    t = trans_map.get(rid, {})
    comp_pass = bool(c.get("correct", False))
    trans_pass = bool(t.get("correct", False))
    joint_pass = comp_pass and trans_pass
    if comp_pass:
        comp_pass_count += 1
    if trans_pass:
        trans_pass_count += 1
    if joint_pass:
        joint_pass_count += 1
    rows.append(
        {
            "id": rid,
            "model": model_name,
            "deepseek_k": k,
            "computational_pass_at_k": comp_pass,
            "computational_transformed_pass_at_k": trans_pass,
            "joint_pass_at_k": joint_pass,
            "computational_attempts_used": c.get("attempts_used"),
            "computational_transformed_attempts_used": t.get("attempts_used"),
        }
    )

os.makedirs(os.path.dirname(out_jsonl), exist_ok=True)
with open(out_jsonl, "w", encoding="utf-8") as f:
    for row in rows:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")

n = len(rows)
summary = {
    "model": model_name,
    "deepseek_k": k,
    "problems": n,
    "computational_pass_at_k_true": comp_pass_count,
    "computational_transformed_pass_at_k_true": trans_pass_count,
    "joint_pass_at_k_true": joint_pass_count,
    "computational_pass_at_k_rate": (comp_pass_count / n) if n else 0.0,
    "computational_transformed_pass_at_k_rate": (trans_pass_count / n) if n else 0.0,
    "joint_pass_at_k_rate": (joint_pass_count / n) if n else 0.0,
    "results_base": str(base),
}
with open(out_summary, "w", encoding="utf-8") as f:
    json.dump(summary, f, ensure_ascii=False, indent=2)

print(
    f"[pass@{k}] {model_name}: computational={comp_pass_count}/{n}, "
    f"computational_transformed={trans_pass_count}/{n}, joint={joint_pass_count}/{n}"
)
PY

echo "Done."
echo "Outputs under: ${MODEL_ROOT}/llm/${MODEL_SUBDIR}/"
echo "Aggregate pass@K: $PASS_RESULTS"
echo "Aggregate summary: $PASS_SUMMARY"

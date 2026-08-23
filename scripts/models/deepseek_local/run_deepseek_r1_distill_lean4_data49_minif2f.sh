#!/usr/bin/env bash
# Lean4 evaluation (run_llms.py) for DeepSeek-R1-Distill checkpoints on Data49 + miniF2F.
#
# Uses run_llms.py --lean4-pass-k so each problem is attempted up to K times with
# early stop on first verified completion.
# Results:
#   $RESULTS_PARENT/<timestamp>/<model_slug>/{data49,minif2f}/llm/...
#   $RESULTS_PARENT/<timestamp>/<model_slug>/{data49,minif2f}/pass_at_k_results.jsonl
#   $RESULTS_PARENT/<timestamp>/<model_slug>/{data49,minif2f}/pass_at_k_summary.json
#
# Usage:
#   export LAKE_PATH LEAN_WORKSPACE MINIF2F_JSONL as needed
#   ./scripts/models/deepseek_local/run_deepseek_r1_distill_lean4_data49_minif2f.sh
#   (CUDA_VISIBLE_DEVICES defaults to 5 in this script; override as needed)
#
# Full Data49 (all categories, every problem): leave LEAN4_DATA49_CATEGORY unset and keep default
# LIMIT (empty = no cap). For a quick smoke test: export LIMIT=5
#
# For DeepSeek-R1-Distill-Qwen-14B on multi-GPU, try:
#   export LEAN4_BENCHMARK_HF_DEVICE_MAP=auto
#
# Optional overrides:
#   export CUDA_VISIBLE_DEVICES=0
#     GPU indices visible to this run (default in script: 5). Use e.g. 0,1 with LEAN4_BENCHMARK_HF_DEVICE_MAP=auto.
#   export DEEPSEEK_R1_DISTILL_MODELS='deepseek-ai/DeepSeek-R1-Distill-Llama-8B'
#     Comma-separated HF ids (replaces the default three-model list).
#   export LEAN4_DATA49_CATEGORY=probabilities_4_9
#     Optional: one category (or comma-list). Unset = all categories in full_problems.jsonl.
#   export SKIP_MINIF2F=1
#     Run data49 only (MINIF2F_JSONL is not required).
#   export LIMIT=5
#     Optional cap per dataset (data49 and miniF2F). Default is empty = all problems in scope.
#
set -euo pipefail

CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-5}"
export CUDA_VISIBLE_DEVICES

export ELAN_HOME="${ELAN_HOME:-/export/jyuan98/elan}"
export LAKE_PATH="${LAKE_PATH:-/export/jyuan98/elan/bin/lake}"
export LEAN_WORKSPACE="${LEAN_WORKSPACE:-/export/jyuan98/DeepSeek-Prover-V1.5/mathlib4}"
export PATH="${ELAN_HOME}/bin:${PATH}"
export HF_HOME="${HF_HOME:-/export/jyuan98/.cache}"
export HUGGINGFACE_HUB_CACHE="${HUGGINGFACE_HUB_CACHE:-/export/jyuan98/.cache/huggingface/hub}"
export TRANSFORMERS_CACHE="${TRANSFORMERS_CACHE:-/export/jyuan98/.cache/transformers}"
export XDG_CONFIG_HOME="${XDG_CONFIG_HOME:-/export/jyuan98/.config}"

BENCH_ROOT="${BENCH_ROOT:-/export/jyuan98/benchmarkdata_lean4/lean4_benchmark}"
SCRIPTS_DIR="${BENCH_ROOT}/scripts"

LAKE_PATH="${LAKE_PATH:-/export/jyuan98/elan/bin/lake}"
LEAN_WORKSPACE="${LEAN_WORKSPACE:-/export/jyuan98/DeepSeek-Prover-V1.5/mathlib4}"
MINIF2F_JSONL="${MINIF2F_JSONL:-/export/jyuan98/InternLM-Math/minif2f/data/minif2f-lean4.7.0.jsonl}"
MINIF2F_SPLIT="${MINIF2F_SPLIT:-test}"
LIMIT="${LIMIT:-}"
LEAN4_MAX_TOKENS="${LEAN4_MAX_TOKENS:-8192}"
PASS_K="${PASS_K:-32}"
SKIP_MINIF2F="${SKIP_MINIF2F:-0}"
LEAN4_DATA49_CATEGORY="${LEAN4_DATA49_CATEGORY:-}"

RESULTS_PARENT="${RESULTS_PARENT:-${BENCH_ROOT}/results/deepseek_r1_distill_lean4}"
RUN_TS="${RESUME_TS:-${RUN_TS:-$(date +%Y-%m-%d_%H-%M-%S)}}"

MODELS=(
  "deepseek-ai/DeepSeek-R1-Distill-Qwen-7B"
  "deepseek-ai/DeepSeek-R1-Distill-Llama-8B"
  "deepseek-ai/DeepSeek-R1-Distill-Qwen-14B"
)
if [[ -n "${DEEPSEEK_R1_DISTILL_MODELS:-}" ]]; then
  IFS=',' read -r -a MODELS <<< "$DEEPSEEK_R1_DISTILL_MODELS"
fi

DATA49_TASK_LABEL="data49"
if [[ -n "$LEAN4_DATA49_CATEGORY" ]]; then
  DATA49_TASK_LABEL="data49_${LEAN4_DATA49_CATEGORY}"
fi

if [[ "$SKIP_MINIF2F" != "1" && ! -f "$MINIF2F_JSONL" ]]; then
  echo "error: MINIF2F_JSONL not found: $MINIF2F_JSONL" >&2
  echo "  Set MINIF2F_JSONL to your minif2f-lean4.*.jsonl path." >&2
  echo "  Or set SKIP_MINIF2F=1 to run data49 only." >&2
  exit 1
fi

if [[ ! -d "$LEAN_WORKSPACE" ]]; then
  echo "error: LEAN_WORKSPACE not found: $LEAN_WORKSPACE" >&2
  exit 1
fi
if [[ -n "${RESUME_TS:-}" && ! -d "${RESULTS_PARENT}/${RUN_TS}" ]]; then
  echo "error: RESUME_TS directory not found: ${RESULTS_PARENT}/${RUN_TS}" >&2
  exit 1
fi

if [[ -n "$LEAN4_DATA49_CATEGORY" ]]; then
  echo "data49: category filter=$LEAN4_DATA49_CATEGORY" >&2
else
  echo "data49: all categories (no --category)" >&2
fi
if [[ -n "$LIMIT" ]]; then
  echo "LIMIT=$LIMIT problems per dataset (data49 + miniF2F)" >&2
else
  echo "LIMIT=(none) all problems per dataset" >&2
fi

_run_one() {
  local model="$1"
  local results_dir="$2"
  shift 2
  echo "=== model=$model ==="
  echo "results_dir=$results_dir"
  python3 "${SCRIPTS_DIR}/run_llms.py" \
    --provider huggingface \
    --model "$model" \
    --task lean4 \
    --lake-path "$LAKE_PATH" \
    --lean-workspace "$LEAN_WORKSPACE" \
    --lean4-max-tokens "$LEAN4_MAX_TOKENS" \
    --lean4-pass-k "$PASS_K" \
    --results-dir "$results_dir" \
    "$@"
}

_aggregate_pass_at_k() {
  local dataset_root="$1"
  local out_jsonl="$2"
  local out_summary="$3"
  local k="$4"
  local label="$5"
  local model="$6"

  python3 - "$dataset_root" "$out_jsonl" "$out_summary" "$k" "$label" "$model" <<'PY'
import json
import os
import sys
from pathlib import Path

dataset_root, out_jsonl, out_summary, k_raw, label, model = sys.argv[1:7]
k = int(k_raw)

llm_parent = Path(dataset_root) / "llm" / ("huggingface_" + model.replace("/", "_"))
if not llm_parent.is_dir():
    rows = []
else:
    hits = sorted(
        llm_parent.rglob("lean4_results.jsonl"),
        key=lambda p: len(p.parts),
    )
    rows = []
    if hits:
        with open(str(hits[0]), "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))

pass_any = 0
out_rows = []
for row in rows:
    rid = row.get("id")
    pass_at_k = bool(row.get("complete"))
    if pass_at_k:
        pass_any += 1
    out_rows.append(
        {
            "id": rid,
            "task_type": label,
            "model": model,
            "deepseek_k": k,
            "deepseek_pass_at_k": pass_at_k,
            "complete": pass_at_k,
            "pass": pass_at_k,
            "attempt_count_found": int(row.get("attempts_used", 1)),
            "attempts": row.get("attempts", []),
        }
    )

os.makedirs(os.path.dirname(out_jsonl), exist_ok=True)
with open(out_jsonl, "w", encoding="utf-8") as f:
    for row in out_rows:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")

summary = {
    "task_type": label,
    "model": model,
    "deepseek_k": k,
    "problems": len(out_rows),
    "pass_at_k_true": pass_any,
    "pass_at_k_rate": (pass_any / len(out_rows)) if out_rows else 0.0,
    "results_base": str(llm_parent),
}
with open(out_summary, "w", encoding="utf-8") as f:
    json.dump(summary, f, ensure_ascii=False, indent=2)

print(
    f"[pass@{k}] {label} {model}: {pass_any}/{len(out_rows)} "
    f"({(100.0 * summary['pass_at_k_rate']):.1f}%)"
)
PY
}

for MODEL in "${MODELS[@]}"; do
  SLUG="${MODEL//\//_}"
  BASE="${RESULTS_PARENT}/${RUN_TS}/${SLUG}"

  echo ""
  echo "######## Data49: $MODEL ########"
  if [[ -n "$LEAN4_DATA49_CATEGORY" ]]; then
    echo "(LEAN4_DATA49_CATEGORY=$LEAN4_DATA49_CATEGORY)"
  fi
  DATA49_DIR_ROOT="${BASE}/data49"
  if [[ -n "$LEAN4_DATA49_CATEGORY" ]]; then
    DATA49_RESULTS="${DATA49_DIR_ROOT}/llm/huggingface_${SLUG}/${LEAN4_DATA49_CATEGORY}/lean4_results.jsonl"
  else
    DATA49_RESULTS="${DATA49_DIR_ROOT}/llm/huggingface_${SLUG}/lean4_results.jsonl"
  fi
  if [[ -s "$DATA49_RESULTS" ]]; then
    echo "SKIP existing: $DATA49_RESULTS"
  else
    echo "RUN missing: data49 ${MODEL}"
    d49_args=(--data-dir "${BENCH_ROOT}/data_4_9")
    if [[ -n "$LEAN4_DATA49_CATEGORY" ]]; then
      d49_args+=(--category "$LEAN4_DATA49_CATEGORY")
    fi
    if [[ -n "$LIMIT" ]]; then
      d49_args+=(--limit "$LIMIT")
    fi
    _run_one "$MODEL" "$DATA49_DIR_ROOT" "${d49_args[@]}"
  fi
  if [[ -s "${BASE}/data49/pass_at_k_results.jsonl" ]]; then
    echo "SKIP existing: ${BASE}/data49/pass_at_k_results.jsonl"
  else
    echo "RUN missing: aggregate data49 ${MODEL}"
    _aggregate_pass_at_k \
      "$DATA49_DIR_ROOT" \
      "${BASE}/data49/pass_at_k_results.jsonl" \
      "${BASE}/data49/pass_at_k_summary.json" \
      "$PASS_K" \
      "$DATA49_TASK_LABEL" \
      "$MODEL"
  fi
  python3 "${SCRIPTS_DIR}/summarize_results.py" "${BASE}/data49/pass_at_k_results.jsonl" || true

  if [[ "$SKIP_MINIF2F" == "1" ]]; then
    continue
  fi

  echo ""
  echo "######## miniF2F: $MODEL ########"
  MINIF2F_DIR_ROOT="${BASE}/minif2f"
  MINIF2F_RESULTS="${MINIF2F_DIR_ROOT}/llm/huggingface_${SLUG}/lean4_results.jsonl"
  if [[ -s "$MINIF2F_RESULTS" ]]; then
    echo "SKIP existing: $MINIF2F_RESULTS"
  else
    echo "RUN missing: minif2f ${MODEL}"
    if [[ -n "$LIMIT" ]]; then
      _run_one "$MODEL" "$MINIF2F_DIR_ROOT" --minif2f-jsonl "$MINIF2F_JSONL" --minif2f-split "$MINIF2F_SPLIT" --limit "$LIMIT"
    else
      _run_one "$MODEL" "$MINIF2F_DIR_ROOT" --minif2f-jsonl "$MINIF2F_JSONL" --minif2f-split "$MINIF2F_SPLIT"
    fi
  fi
  if [[ -s "${BASE}/minif2f/pass_at_k_results.jsonl" ]]; then
    echo "SKIP existing: ${BASE}/minif2f/pass_at_k_results.jsonl"
  else
    echo "RUN missing: aggregate minif2f ${MODEL}"
    _aggregate_pass_at_k \
      "$MINIF2F_DIR_ROOT" \
      "${BASE}/minif2f/pass_at_k_results.jsonl" \
      "${BASE}/minif2f/pass_at_k_summary.json" \
      "$PASS_K" \
      "minif2f_${MINIF2F_SPLIT}" \
      "$MODEL"
  fi
  python3 "${SCRIPTS_DIR}/summarize_results.py" "${BASE}/minif2f/pass_at_k_results.jsonl" || true
done

echo ""
echo "Done. RUN_TS=${RUN_TS} parent=${RESULTS_PARENT} pass@${PASS_K}"
if [[ "$SKIP_MINIF2F" == "1" ]]; then
  echo "Outputs under: ${RESULTS_PARENT}/${RUN_TS}/<model_slug>/data49/llm/..."
else
  echo "Outputs under: ${RESULTS_PARENT}/${RUN_TS}/<model_slug>/{data49,minif2f}/llm/..."
fi
echo "Aggregates: pass_at_k_results.jsonl and pass_at_k_summary.json per dataset."

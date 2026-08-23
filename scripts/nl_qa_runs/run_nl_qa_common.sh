#!/usr/bin/env bash
# Common runner for Data49 NL-QA tasks (MC + computational) via scripts/run_llms.py.
# Computational is treated as one user-facing task contract and includes:
#   - computational_results.jsonl
#   - computational_transformed_results.jsonl
#
# Required:
#   MODEL_NAME
#
# Optional:
#   BENCH_ROOT, FAMILY, RESULTS_PARENT, RUN_TS/RESUME_TS, SOURCE_JSONL, CATEGORY, LIMIT
#   TASK_SET: mc | computational | all   (default: all)
#   MC_MAX_TOKENS, COMPUTATIONAL_MAX_TOKENS
#
# Example:
#   MODEL_NAME=internlm/internlm2-math-plus-7b \
#   FAMILY=internlm2_math_plus \
#   CATEGORY=probabilities_4_9 LIMIT=5 \
#   ./scripts/nl_qa_runs/run_nl_qa_common.sh

set -euo pipefail

export ELAN_HOME="${ELAN_HOME:-/export/jyuan98/elan}"
export PATH="${ELAN_HOME}/bin:${PATH}"
export HF_HOME="${HF_HOME:-/export/jyuan98/.cache}"
export HUGGINGFACE_HUB_CACHE="${HUGGINGFACE_HUB_CACHE:-/export/jyuan98/.cache/huggingface/hub}"
export TRANSFORMERS_CACHE="${TRANSFORMERS_CACHE:-/export/jyuan98/.cache/transformers}"
export XDG_CONFIG_HOME="${XDG_CONFIG_HOME:-/export/jyuan98/.config}"
export CACHE_DIR="${CACHE_DIR:-/export/jyuan98/.cache/lean_dojo}"
export HF_TOKEN="${HF_TOKEN:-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}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BENCH_ROOT="${BENCH_ROOT:-$(cd "${SCRIPT_DIR}/../.." && pwd)}"
SCRIPTS_DIR="${BENCH_ROOT}/scripts"

MODEL_NAME="${MODEL_NAME:-}"
if [[ -z "$MODEL_NAME" ]]; then
  echo "error: MODEL_NAME is required" >&2
  exit 1
fi

FAMILY="${FAMILY:-custom}"
TASK_SET="${TASK_SET:-all}"
SOURCE_JSONL="${SOURCE_JSONL:-${BENCH_ROOT}/data_4_9/full_problems.jsonl}"
CATEGORY="${CATEGORY:-}"
LIMIT="${LIMIT:-0}"
MC_MAX_TOKENS="${MC_MAX_TOKENS:-2048}"
COMPUTATIONAL_MAX_TOKENS="${COMPUTATIONAL_MAX_TOKENS:-2048}"
RUN_TS="${RESUME_TS:-${RUN_TS:-$(date +%Y-%m-%d_%H-%M-%S)}}"
RESULTS_PARENT="${RESULTS_PARENT:-${BENCH_ROOT}/results/nl_qa/${FAMILY}/${RUN_TS}}"
MODEL_SLUG="${MODEL_NAME//\//_}"
MODEL_ROOT="${RESULTS_PARENT}/${MODEL_SLUG}"
RESULTS_DIR="${LLM_RESULTS_DIR:-${MODEL_ROOT}}"

if [[ -n "${RESUME_TS:-}" && ! -d "$RESULTS_PARENT" ]]; then
  echo "error: RESUME_TS directory not found: $RESULTS_PARENT" >&2
  exit 1
fi

if [[ ! -f "$SOURCE_JSONL" ]]; then
  echo "error: source jsonl not found: $SOURCE_JSONL" >&2
  exit 1
fi

mkdir -p "$RESULTS_DIR"

_sanitize_model_subdir() {
  local model="$1"
  echo "huggingface_${model//\//_}"
}

_build_result_base() {
  local model_subdir="$1"
  if [[ -n "$CATEGORY" ]]; then
    echo "${RESULTS_DIR}/llm/${model_subdir}/${CATEGORY}"
  else
    echo "${RESULTS_DIR}/llm/${model_subdir}"
  fi
}

_run_llms_task() {
  local task="$1"
  shift
  python3 "${SCRIPTS_DIR}/run_llms.py" \
    --provider huggingface \
    --model "$MODEL_NAME" \
    --task "$task" \
    --data-dir "$(dirname "$SOURCE_JSONL")" \
    --results-dir "$RESULTS_DIR" \
    "${COMMON_ARGS[@]}" \
    "$@"
}

MODEL_SUBDIR="$(_sanitize_model_subdir "$MODEL_NAME")"
RESULT_BASE="$(_build_result_base "$MODEL_SUBDIR")"

COMMON_ARGS=()
if [[ -n "$CATEGORY" ]]; then
  COMMON_ARGS+=(--category "$CATEGORY")
fi
if [[ "$LIMIT" != "0" ]]; then
  COMMON_ARGS+=(--limit "$LIMIT")
fi

echo "=== NL QA runner ==="
echo "family=$FAMILY"
echo "model=$MODEL_NAME"
echo "task_set=$TASK_SET"
echo "source_jsonl=$SOURCE_JSONL"
echo "results_dir=$RESULTS_DIR"
if [[ -n "$CATEGORY" ]]; then
  echo "category=$CATEGORY"
fi
if [[ "$LIMIT" != "0" ]]; then
  echo "limit=$LIMIT"
fi

if [[ "$TASK_SET" == "mc" || "$TASK_SET" == "all" ]]; then
  if [[ -s "${RESULT_BASE}/mc_original_results.jsonl" ]]; then
    echo "SKIP existing MC: ${RESULT_BASE}/mc_original_results.jsonl"
  else
    echo "RUN missing: MC task"
    _run_llms_task "mc" --mc-max-tokens "$MC_MAX_TOKENS"
  fi
fi

# if [[ "$TASK_SET" == "computational" || "$TASK_SET" == "all" ]]; then
#   # Single computational run contract: includes transformed computational tasks.
#   if [[ -s "${RESULT_BASE}/computational_results.jsonl" && -s "${RESULT_BASE}/computational_transformed_results.jsonl" ]]; then
#     echo "SKIP existing computational bundle:"
#     echo "  ${RESULT_BASE}/computational_results.jsonl"
#     echo "  ${RESULT_BASE}/computational_transformed_results.jsonl"
#   else
#     if [[ ! -s "${RESULT_BASE}/computational_results.jsonl" ]]; then
#       echo "RUN missing: computational"
#       _run_llms_task "computational" --computational-max-tokens "$COMPUTATIONAL_MAX_TOKENS"
#     fi
#     if [[ ! -s "${RESULT_BASE}/computational_transformed_results.jsonl" ]]; then
#       echo "RUN missing: computational (transformed coverage)"
#       _run_llms_task "computational_transformed" --computational-max-tokens "$COMPUTATIONAL_MAX_TOKENS"
#     fi
#   fi
# fi

echo "Done."
echo "MC outputs:"
echo "  ${RESULT_BASE}/mc_original_results.jsonl"
echo "  ${RESULT_BASE}/mc_transformed_results.jsonl"
echo "  ${RESULT_BASE}/mc_computational_results.jsonl"
# echo "Computational outputs (single run contract):"
# echo "  ${RESULT_BASE}/computational_results.jsonl"
# echo "  ${RESULT_BASE}/computational_transformed_results.jsonl"

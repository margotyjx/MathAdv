#!/usr/bin/env bash
# Common runner for Data49 NL mathematical equivalence judging (original problem vs transformed / distractors).
#
# Required:
#   MODEL_NAME
#
# Optional:
#   PROVIDER — run_llms provider name (default: huggingface). Use openai, gemini, deepseek, claude, etc. for API models.
#   BENCH_ROOT, FAMILY, RESULTS_PARENT, RUN_TS/RESUME_TS, SOURCE_JSONL, CATEGORY, LIMIT
#   EQUIV_MAX_TOKENS (default 64)
#   JUDGE_LIMIT — if set, cap how many task lines (pairs) run_equivalence_llms processes (default: all lines in tasks file)
#   FORCE_REBUILD_TASKS — non-empty to rebuild equivalence_tasks.jsonl even if present
#   SKIP_BUILD — non-empty to skip build (expects existing ${RESULTS_PARENT}/equivalence_tasks.jsonl)
#
# Example:
#   MODEL_NAME=internlm/internlm2-math-plus-7b \
#   FAMILY=internlm2_math_plus \
#   CATEGORY=probabilities_4_9 LIMIT=5 \
#   ./scripts/nl_equivalence_runs/run_nl_equivalence_common.sh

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
PROVIDER="${PROVIDER:-huggingface}"
SOURCE_JSONL="${SOURCE_JSONL:-${BENCH_ROOT}/data_4_9/full_problems.jsonl}"
CATEGORY="${CATEGORY:-}"
LIMIT="${LIMIT:-0}"
EQUIV_MAX_TOKENS="${EQUIV_MAX_TOKENS:-64}"
EQUIV_SEED="${EQUIV_SEED:-0}"
JUDGE_LIMIT="${JUDGE_LIMIT:-}"
RUN_TS="${RESUME_TS:-${RUN_TS:-$(date +%Y-%m-%d_%H-%M-%S)}}"
RESULTS_PARENT="${RESULTS_PARENT:-${BENCH_ROOT}/results/nl_equivalence/${FAMILY}/${RUN_TS}}"
MODEL_SLUG="${MODEL_NAME//\//_}"
MODEL_ROOT="${RESULTS_PARENT}/${MODEL_SLUG}"
RESULTS_DIR="${LLM_RESULTS_DIR:-${MODEL_ROOT}}"
TASKS_JSONL="${TASKS_JSONL:-${RESULTS_PARENT}/equivalence_tasks.jsonl}"

if [[ -n "${RESUME_TS:-}" && ! -d "$RESULTS_PARENT" ]]; then
  echo "error: RESUME_TS directory not found: $RESULTS_PARENT" >&2
  exit 1
fi

if [[ ! -f "$SOURCE_JSONL" ]]; then
  echo "error: source jsonl not found: $SOURCE_JSONL" >&2
  exit 1
fi

mkdir -p "$RESULTS_DIR"

# Match run_equivalence_llms / run_llms: llm/<provider>_<model>/ with / and spaces -> _
_sanitize_folder() {
  local s="$1"
  s="${s//\//_}"
  s="${s// /_}"
  echo "$s"
}

_llm_result_subdir() {
  echo "$(_sanitize_folder "$PROVIDER")_$(_sanitize_folder "$MODEL_NAME")"
}

_build_result_base() {
  local model_subdir="$1"
  if [[ -n "$CATEGORY" ]]; then
    echo "${RESULTS_DIR}/llm/${model_subdir}/${CATEGORY}"
  else
    echo "${RESULTS_DIR}/llm/${model_subdir}"
  fi
}

MODEL_SUBDIR="$(_llm_result_subdir)"
RESULT_BASE="$(_build_result_base "$MODEL_SUBDIR")"

BUILD_ARGS=()
if [[ -n "$CATEGORY" ]]; then
  BUILD_ARGS+=(--category "$CATEGORY")
fi
if [[ "$LIMIT" != "0" ]]; then
  BUILD_ARGS+=(--limit "$LIMIT")
fi

RUN_ARGS=(
  --tasks "$TASKS_JSONL"
  --results-dir "$RESULTS_DIR"
  --provider "$PROVIDER"
  --model "$MODEL_NAME"
  --max-tokens "$EQUIV_MAX_TOKENS"
)
if [[ -n "$CATEGORY" ]]; then
  RUN_ARGS+=(--category "$CATEGORY")
fi
if [[ -n "$JUDGE_LIMIT" ]]; then
  RUN_ARGS+=(--limit "$JUDGE_LIMIT")
fi

echo "=== NL equivalence runner ==="
echo "family=$FAMILY"
echo "provider=$PROVIDER"
echo "model=$MODEL_NAME"
echo "source_jsonl=$SOURCE_JSONL"
echo "tasks_jsonl=$TASKS_JSONL"
echo "results_dir=$RESULTS_DIR"
echo "result_base=$RESULT_BASE"
if [[ -n "$CATEGORY" ]]; then
  echo "category=$CATEGORY"
fi
if [[ "$LIMIT" != "0" ]]; then
  echo "build_anchor_limit=$LIMIT"
fi
if [[ -n "$JUDGE_LIMIT" ]]; then
  echo "judge_pair_limit=$JUDGE_LIMIT"
fi

if [[ -z "${SKIP_BUILD:-}" ]]; then
  if [[ ! -s "$TASKS_JSONL" || -n "${FORCE_REBUILD_TASKS:-}" ]]; then
    mkdir -p "$(dirname "$TASKS_JSONL")"
    echo "Building tasks -> $TASKS_JSONL"
    python3 "${SCRIPT_DIR}/build_equivalence_tasks.py" \
      --data-dir "$(dirname "$SOURCE_JSONL")" \
      --out "$TASKS_JSONL" \
      --seed "$EQUIV_SEED" \
      "${BUILD_ARGS[@]}"
  else
    echo "SKIP build (existing tasks): $TASKS_JSONL"
  fi
else
  if [[ ! -s "$TASKS_JSONL" ]]; then
    echo "error: SKIP_BUILD set but tasks missing: $TASKS_JSONL" >&2
    exit 1
  fi
  echo "SKIP build (SKIP_BUILD set): $TASKS_JSONL"
fi

if [[ -s "${RESULT_BASE}/equivalence_results.jsonl" && -z "${FORCE_RERUN_JUDGE:-}" ]]; then
  echo "SKIP existing equivalence_results: ${RESULT_BASE}/equivalence_results.jsonl"
else
  echo "RUN equivalence judge -> ${RESULT_BASE}/equivalence_results.jsonl"
  python3 "${SCRIPT_DIR}/run_equivalence_llms.py" "${RUN_ARGS[@]}"
fi

echo "Done."
echo "Outputs:"
echo "  $TASKS_JSONL"
echo "  ${RESULT_BASE}/equivalence_results.jsonl"

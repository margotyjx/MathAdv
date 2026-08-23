#!/usr/bin/env bash
# Gemini API QA run on Data49 (mc / computational / all).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/common.sh"
require_gemini_api

# -----------------------------------------------------------------------------
# Quick settings: edit defaults here, or override with env when invoking.
# -----------------------------------------------------------------------------
MODEL_NAME="${MODEL_NAME:-gemini-1.5-flash}"

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  cat <<'EOF'
Usage:
  GOOGLE_API_KEY=... run_gemini_qa_data49.sh
  (GEMINI_API_KEY is also accepted)

Optional env:
  MODEL_NAME                 (default: gemini-1.5-flash; set to any Gemini model id)
  TASK_SET                   (default: all; one of mc|computational|all)
  DATA_DIR                   (default: <bench>/data_4_9)
  CATEGORY                   (default: empty)
  LIMIT                      (default: 0, meaning all)
  MC_MAX_TOKENS              (default: 1024)
  COMPUTATIONAL_MAX_TOKENS   (default: 2048)
  RESULTS_PARENT             (default: <bench>/results/nl_qa/gemini_api/<timestamp>)
  RUN_TS / RESUME_TS         (default: current timestamp)
EOF
  exit 0
fi

TASK_SET="${TASK_SET:-all}" # mc | computational | all
DATA_DIR="${DATA_DIR:-${BENCH_ROOT}/data_4_9}"
CATEGORY="${CATEGORY:-}"
LIMIT="${LIMIT:-0}"
MC_MAX_TOKENS="${MC_MAX_TOKENS:-1024}"
COMPUTATIONAL_MAX_TOKENS="${COMPUTATIONAL_MAX_TOKENS:-2048}"
RUN_TS="${RESUME_TS:-${RUN_TS:-$(date +%Y-%m-%d_%H-%M-%S)}}"
RESULTS_PARENT="${RESULTS_PARENT:-${BENCH_ROOT}/results/nl_qa/gemini_api/${RUN_TS}}"
MODEL_SLUG="${MODEL_NAME//\//_}"
RESULTS_DIR="${RESULTS_PARENT}/${MODEL_SLUG}"

print_common_run_header
echo "model=${MODEL_NAME}"
echo "task_set=${TASK_SET}"
echo "data_dir=${DATA_DIR}"
echo "results_dir=${RESULTS_DIR}"

if [[ ! -f "${DATA_DIR}/full_problems.jsonl" ]]; then
  echo "error: missing ${DATA_DIR}/full_problems.jsonl" >&2
  exit 1
fi
if [[ -n "${RESUME_TS:-}" && ! -d "${RESULTS_PARENT}" ]]; then
  echo "error: RESUME_TS directory not found: ${RESULTS_PARENT}" >&2
  exit 1
fi

COMMON_ARGS=(
  --provider gemini
  --model "${MODEL_NAME}"
  --data-dir "${DATA_DIR}"
  --results-dir "${RESULTS_DIR}"
)
if [[ -n "${CATEGORY}" ]]; then
  COMMON_ARGS+=(--category "${CATEGORY}")
fi
if [[ "${LIMIT}" != "0" ]]; then
  COMMON_ARGS+=(--limit "${LIMIT}")
fi

run_task() {
  local task="$1"
  shift
  python3 "${SCRIPTS_DIR}/run_llms.py" \
    "${COMMON_ARGS[@]}" \
    --task "${task}" \
    "$@"
}

if [[ "${TASK_SET}" == "mc" || "${TASK_SET}" == "all" ]]; then
  run_task "mc" --mc-max-tokens "${MC_MAX_TOKENS}"
fi

# if [[ "${TASK_SET}" == "computational" || "${TASK_SET}" == "all" ]]; then
#   run_task "computational" --computational-max-tokens "${COMPUTATIONAL_MAX_TOKENS}"
#   run_task "computational_transformed" --computational-max-tokens "${COMPUTATIONAL_MAX_TOKENS}"
# fi

echo "Done. outputs=${RESULTS_DIR}"

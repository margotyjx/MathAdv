#!/usr/bin/env bash
# Gemini API Lean4 interactive pass@1 with up to 3 turns.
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
  GOOGLE_API_KEY=... run_gemini_lean4_interactive_data49.sh
  (GEMINI_API_KEY is also accepted)

Optional env:
  MODEL_NAME           (default: gemini-1.5-flash; set to any Gemini model id)
  DATA_DIR             (default: <bench>/data_4_9)
  LIMIT                (default: 0, meaning all)
  CATEGORY             (default: empty)
  MAX_TURNS            (default: 3)
  LEAN4_MAX_TOKENS     (default: 8192)
  LAKE_PATH            (default: /export/jyuan98/elan/bin/lake)
  LEAN_WORKSPACE       (default: /export/jyuan98/DeepSeek-Prover-V1.5/mathlib4)
  RESULTS_PARENT       (default: <bench>/results/gemini_api_lean4_interactive)
  RUN_TS / RESUME_TS   (default: current timestamp)
EOF
  exit 0
fi

DATA_DIR="${DATA_DIR:-${BENCH_ROOT}/data_4_9}"
LIMIT="${LIMIT:-0}"
CATEGORY="${CATEGORY:-}"
MAX_TURNS="${MAX_TURNS:-3}"
LEAN4_MAX_TOKENS="${LEAN4_MAX_TOKENS:-8192}"
LAKE_PATH="${LAKE_PATH:-/export/jyuan98/elan/bin/lake}"
LEAN_WORKSPACE="${LEAN_WORKSPACE:-/export/jyuan98/DeepSeek-Prover-V1.5/mathlib4}"

RESULTS_PARENT="${RESULTS_PARENT:-${BENCH_ROOT}/results/gemini_api_lean4_interactive}"
RUN_TS="${RESUME_TS:-${RUN_TS:-$(date +%Y-%m-%d_%H-%M-%S)}}"
MODEL_SLUG="${MODEL_NAME//\//_}"
RESULTS_DIR="${RESULTS_PARENT}/${RUN_TS}/${MODEL_SLUG}/data49"

print_common_run_header
echo "model=${MODEL_NAME}"
echo "data_dir=${DATA_DIR}"
echo "max_turns=${MAX_TURNS}"
echo "results_dir=${RESULTS_DIR}"

if [[ ! -f "${DATA_DIR}/full_problems.jsonl" ]]; then
  echo "error: missing ${DATA_DIR}/full_problems.jsonl" >&2
  exit 1
fi
if [[ ! -d "${LEAN_WORKSPACE}" ]]; then
  echo "error: LEAN_WORKSPACE not found: ${LEAN_WORKSPACE}" >&2
  exit 1
fi
if [[ -n "${RESUME_TS:-}" && ! -d "${RESULTS_PARENT}/${RUN_TS}" ]]; then
  echo "error: RESUME_TS directory not found: ${RESULTS_PARENT}/${RUN_TS}" >&2
  exit 1
fi

ARGS=(
  --data-dir "${DATA_DIR}"
  --results-dir "${RESULTS_DIR}"
  --model "${MODEL_NAME}"
  --max-turns "${MAX_TURNS}"
  --lean4-max-tokens "${LEAN4_MAX_TOKENS}"
  --lake-path "${LAKE_PATH}"
  --lean-workspace "${LEAN_WORKSPACE}"
)
if [[ "${LIMIT}" != "0" ]]; then
  ARGS+=(--limit "${LIMIT}")
fi
if [[ -n "${CATEGORY}" ]]; then
  ARGS+=(--category "${CATEGORY}")
fi

python3 "${SCRIPT_DIR}/interactive_lean4_api_gemini.py" "${ARGS[@]}"
echo "Done. outputs=${RESULTS_DIR}"

#!/usr/bin/env bash
# DeepSeek API Lean4 interactive pass@K with up to MAX_TURNS per attempt.
set -euo pipefail

export ELAN_HOME="${ELAN_HOME:-/export/jyuan98/elan}"
export LAKE_PATH="${LAKE_PATH:-/export/jyuan98/elan/bin/lake}"
export LEAN_WORKSPACE="${LEAN_WORKSPACE:-/export/jyuan98/DeepSeek-Prover-V1.5/mathlib4}"
export PATH="${ELAN_HOME}/bin:${PATH}"
export HF_HOME="${HF_HOME:-/export/jyuan98/.cache}"
export HUGGINGFACE_HUB_CACHE="${HUGGINGFACE_HUB_CACHE:-/export/jyuan98/.cache/huggingface/hub}"
export TRANSFORMERS_CACHE="${TRANSFORMERS_CACHE:-/export/jyuan98/.cache/transformers}"
export XDG_CONFIG_HOME="${XDG_CONFIG_HOME:-/export/jyuan98/.config}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/common.sh"
require_deepseek_api

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  cat <<'EOF'
Usage:
  DEEPSEEK_API_KEY=... run_deepseek_lean4_interactive_data49.sh

Optional env:
  MODEL_NAME           (default: deepseek-chat)
  DATA_DIR             (default: <bench>/data_4_9)
  LIMIT                (default: 0, meaning all)
  CATEGORY             (default: empty)
  MAX_TURNS            (default: 3)
  PASS_K               (default: 16)
  LEAN4_MAX_TOKENS     (default: 8192)
  LAKE_PATH            (default: /export/jyuan98/elan/bin/lake)
  LEAN_WORKSPACE       (default: /export/jyuan98/DeepSeek-Prover-V1.5/mathlib4)
  RESULTS_PARENT       (default: <bench>/results/deepseek_api_lean4_interactive)
  RUN_TS / RESUME_TS   (default: current timestamp)
  DEEPSEEK_BASE_URL    (optional, default from run_llms.py)
EOF
  exit 0
fi

MODEL_NAME="${MODEL_NAME:-deepseek-chat}"
DATA_DIR="${DATA_DIR:-${BENCH_ROOT}/data_4_9}"
LIMIT="${LIMIT:-0}"
CATEGORY="${CATEGORY:-}"
MAX_TURNS="${MAX_TURNS:-3}"
PASS_K="${PASS_K:-16}"
LEAN4_MAX_TOKENS="${LEAN4_MAX_TOKENS:-8192}"
LAKE_PATH="${LAKE_PATH:-/export/jyuan98/elan/bin/lake}"
LEAN_WORKSPACE="${LEAN_WORKSPACE:-/export/jyuan98/DeepSeek-Prover-V1.5/mathlib4}"

RESULTS_PARENT="${RESULTS_PARENT:-${BENCH_ROOT}/results/deepseek_api_lean4_interactive}"
RUN_TS="${RESUME_TS:-${RUN_TS:-$(date +%Y-%m-%d_%H-%M-%S)}}"
MODEL_SLUG="${MODEL_NAME//\//_}"
RESULTS_DIR="${RESULTS_PARENT}/${RUN_TS}/${MODEL_SLUG}/data49"

print_common_run_header
echo "model=${MODEL_NAME}"
echo "data_dir=${DATA_DIR}"
echo "max_turns=${MAX_TURNS}"
echo "pass_k=${PASS_K}"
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
  --pass-k "${PASS_K}"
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

python3 "${SCRIPT_DIR}/interactive_lean4_api.py" "${ARGS[@]}"
echo "Done. outputs=${RESULTS_DIR}"

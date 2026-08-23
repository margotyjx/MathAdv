#!/usr/bin/env bash
# Smoke test: run Lean4 pass@K and interactive on one problem.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/common.sh"
require_gemini_api

# -----------------------------------------------------------------------------
# Quick settings: edit defaults here, or override with env when invoking.
# -----------------------------------------------------------------------------
PASS_K="${PASS_K:-16}"
MODEL_NAME="${MODEL_NAME:-gemini-1.5-flash}"

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  cat <<'EOF'
Usage:
  ./scripts/models/gemini/run_gemini_lean4_smoke_one_problem.sh

What it runs:
  1) pass@K script with LIMIT=1
  2) interactive script with LIMIT=1 and MAX_TURNS=3

Optional env:
  MODEL_NAME           (default: gemini-1.5-flash)
  CATEGORY             (default: empty)
  PASS_K               (default: 16)
  MAX_TURNS            (default: 3)
  LEAN4_MAX_TOKENS     (default: 8192)
  DATA_DIR             (default: <bench>/data_4_9)
  LAKE_PATH            (default: /export/jyuan98/elan/bin/lake)
  LEAN_WORKSPACE       (default: /export/jyuan98/DeepSeek-Prover-V1.5/mathlib4)
EOF
  exit 0
fi

CATEGORY="${CATEGORY:-}"
MAX_TURNS="${MAX_TURNS:-3}"
LEAN4_MAX_TOKENS="${LEAN4_MAX_TOKENS:-8192}"
DATA_DIR="${DATA_DIR:-${BENCH_ROOT}/data_4_9}"
LAKE_PATH="${LAKE_PATH:-/export/jyuan98/elan/bin/lake}"
LEAN_WORKSPACE="${LEAN_WORKSPACE:-/export/jyuan98/DeepSeek-Prover-V1.5/mathlib4}"
SMOKE_TS="lean4_smoke_$(date +%Y-%m-%d_%H-%M-%S)"

print_common_run_header
echo "=== Lean4 one-problem smoke (Gemini) ==="
echo "model=${MODEL_NAME}"
echo "smoke_ts=${SMOKE_TS}"
if [[ -n "${CATEGORY}" ]]; then
  echo "category=${CATEGORY}"
fi

echo ""
echo "[1/2] pass@${PASS_K} (LIMIT=1)"
MODEL_NAME="${MODEL_NAME}" \
CATEGORY="${CATEGORY}" \
PASS_K="${PASS_K}" \
LIMIT=1 \
LEAN4_MAX_TOKENS="${LEAN4_MAX_TOKENS}" \
DATA_DIR="${DATA_DIR}" \
LAKE_PATH="${LAKE_PATH}" \
LEAN_WORKSPACE="${LEAN_WORKSPACE}" \
RUN_TS="${SMOKE_TS}" \
RESULTS_PARENT="${BENCH_ROOT}/results/gemini_api_lean4_passk" \
"${SCRIPT_DIR}/run_gemini_lean4_passk_data49.sh"

echo ""
echo "[2/2] interactive MAX_TURNS=${MAX_TURNS} (LIMIT=1)"
MODEL_NAME="${MODEL_NAME}" \
CATEGORY="${CATEGORY}" \
MAX_TURNS="${MAX_TURNS}" \
LIMIT=1 \
LEAN4_MAX_TOKENS="${LEAN4_MAX_TOKENS}" \
DATA_DIR="${DATA_DIR}" \
LAKE_PATH="${LAKE_PATH}" \
LEAN_WORKSPACE="${LEAN_WORKSPACE}" \
RUN_TS="${SMOKE_TS}" \
RESULTS_PARENT="${BENCH_ROOT}/results/gemini_api_lean4_interactive" \
"${SCRIPT_DIR}/run_gemini_lean4_interactive_data49.sh"

echo ""
echo "Smoke run complete."
echo "pass@k outputs:"
echo "  ${BENCH_ROOT}/results/gemini_api_lean4_passk/${SMOKE_TS}/"
echo "interactive outputs:"
echo "  ${BENCH_ROOT}/results/gemini_api_lean4_interactive/${SMOKE_TS}/"

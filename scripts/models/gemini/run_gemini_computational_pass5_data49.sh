#!/usr/bin/env bash
# Gemini API computational pass@K on Data49 (default K=5).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  cat <<'EOF'
Usage:
  GOOGLE_API_KEY=... ./scripts/models/gemini/run_gemini_computational_pass5_data49.sh
  (GEMINI_API_KEY is also accepted)

Optional env:
  MODEL_NAME                 (default: gemini-1.5-flash)
  PASS_K                     (default: 5)
  DATA_DIR                   (default: <bench>/data_4_9)
  CATEGORY                   (default: empty)
  LIMIT                      (default: 0, meaning all)
  COMPUTATIONAL_MAX_TOKENS   (default: 2048)
  RESULTS_PARENT             (default: <bench>/results/computational_pass5/gemini_api/<timestamp>)
  RUN_TS / RESUME_TS         (default: current timestamp)
EOF
  exit 0
fi

MODEL_NAME="${MODEL_NAME:-gemini-1.5-flash}"
PASS_K="${PASS_K:-5}"

MODEL_NAME="${MODEL_NAME}" \
PASS_K="${PASS_K}" \
"${SCRIPT_DIR}/run_gemini_computational_pass5_common.sh"

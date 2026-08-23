#!/usr/bin/env bash
# DeepSeek API computational pass@K on Data49 (default K=5).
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

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  cat <<'EOF'
Usage:
  DEEPSEEK_API_KEY=... ./scripts/models/deepseek_api/run_deepseek_computational_pass5_data49.sh

Optional env:
  MODEL_NAME                 (default: deepseek-chat)
  PASS_K                     (default: 5)
  DATA_DIR                   (default: <bench>/data_4_9)
  CATEGORY                   (default: empty)
  LIMIT                      (default: 0, meaning all)
  COMPUTATIONAL_MAX_TOKENS   (default: 2048)
  RESULTS_PARENT             (default: <bench>/results/computational_pass5/deepseek_api/<timestamp>)
  RUN_TS / RESUME_TS         (default: current timestamp)
  DEEPSEEK_BASE_URL          (optional API endpoint override)
EOF
  exit 0
fi

MODEL_NAME="${MODEL_NAME:-deepseek-chat}"
PASS_K="${PASS_K:-5}"

MODEL_NAME="${MODEL_NAME}" \
PASS_K="${PASS_K}" \
"${SCRIPT_DIR}/run_deepseek_computational_pass5_common.sh"

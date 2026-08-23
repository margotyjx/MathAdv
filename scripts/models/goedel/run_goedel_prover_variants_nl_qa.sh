#!/usr/bin/env bash
# Run MC + computational NL-QA for Goedel-Prover variants (SFT and DPO).

set -euo pipefail

export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-0}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export TASK_SET="${TASK_SET:-all}"

MODELS=(
  "Goedel-LM/Goedel-Prover-SFT"
  "Goedel-LM/Goedel-Prover-DPO"
)

if [[ -n "${GOEDEL_PROVER_MODELS:-}" ]]; then
  IFS=',' read -r -a MODELS <<< "$GOEDEL_PROVER_MODELS"
fi

for model in "${MODELS[@]}"; do
  export MODEL_NAME="$model"
  export FAMILY="${FAMILY:-goedel_prover}"
  echo ""
  echo "=== model=${MODEL_NAME} ==="
  "${SCRIPT_DIR}/../../nl_qa_runs/run_nl_qa_common.sh"
done

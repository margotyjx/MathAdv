#!/usr/bin/env bash
# Run computational-only pass@5 for Goedel-Prover variants (SFT and DPO).

set -euo pipefail

export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-7}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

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
  "${SCRIPT_DIR}/../../computational_pass5_runs/run_computational_pass5_common.sh"
done

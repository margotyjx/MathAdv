#!/usr/bin/env bash
# Run NL equivalence judging for Goedel-Prover variants (SFT and DPO; mirrors nl_qa_runs).

set -euo pipefail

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
  "${SCRIPT_DIR}/../../nl_equivalence_runs/run_nl_equivalence_common.sh"
done

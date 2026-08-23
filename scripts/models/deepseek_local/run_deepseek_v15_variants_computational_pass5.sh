#!/usr/bin/env bash
# Run computational-only pass@5 for DeepSeek-Prover-V1.5 Base/SFT/RL.

set -euo pipefail

export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-4}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VARIANTS="${VARIANTS:-base sft rl}"

model_for_variant() {
  local variant="$1"
  case "$variant" in
    base) echo "deepseek-ai/DeepSeek-Prover-V1.5-Base" ;;
    sft) echo "deepseek-ai/DeepSeek-Prover-V1.5-SFT" ;;
    rl) echo "deepseek-ai/DeepSeek-Prover-V1.5-RL" ;;
    *)
      echo "error: unknown variant '$variant' (expected base|sft|rl)" >&2
      exit 1
      ;;
  esac
}

for variant in $VARIANTS; do
  export MODEL_NAME="$(model_for_variant "$variant")"
  export FAMILY="deepseek_v15_${variant}"
  echo ""
  echo "=== variant=${variant} model=${MODEL_NAME} ==="
  "${SCRIPT_DIR}/../../computational_pass5_runs/run_computational_pass5_common.sh"
done

#!/usr/bin/env bash
# Run NL equivalence judging for DeepSeek-Prover-V1.5 Base/SFT/RL (mirrors nl_qa_runs).

set -euo pipefail

export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-7}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export FAMILY="${FAMILY:-deepseek_v15_variants}"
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
  "${SCRIPT_DIR}/../../nl_equivalence_runs/run_nl_equivalence_common.sh"
done

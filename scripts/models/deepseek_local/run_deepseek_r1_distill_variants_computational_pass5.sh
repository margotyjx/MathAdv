#!/usr/bin/env bash
# Run computational-only pass@5 for DeepSeek-R1-Distill variants.

set -euo pipefail

export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-4}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

MODELS=(
  "deepseek-ai/DeepSeek-R1-Distill-Qwen-7B"
  "deepseek-ai/DeepSeek-R1-Distill-Llama-8B"
  "deepseek-ai/DeepSeek-R1-Distill-Qwen-14B"
)

if [[ -n "${DEEPSEEK_R1_DISTILL_MODELS:-}" ]]; then
  IFS=',' read -r -a MODELS <<< "$DEEPSEEK_R1_DISTILL_MODELS"
fi

for model in "${MODELS[@]}"; do
  export MODEL_NAME="$model"
  export FAMILY="deepseek_r1_distill"
  echo ""
  echo "=== model=${MODEL_NAME} ==="
  "${SCRIPT_DIR}/../../computational_pass5_runs/run_computational_pass5_common.sh"
done

#!/usr/bin/env bash
# Run NL equivalence judging for DeepSeek-R1-Distill checkpoints (mirrors nl_qa_runs).

set -euo pipefail

export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-7}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

MODELS=(
  # "deepseek-ai/DeepSeek-R1-Distill-Qwen-7B"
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
  "${SCRIPT_DIR}/../../nl_equivalence_runs/run_nl_equivalence_common.sh"
done

#!/usr/bin/env bash
# Run MC + computational NL-QA for DeepSeek-R1-Distill checkpoints.

set -euo pipefail

export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-7}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export TASK_SET="${TASK_SET:-all}"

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
  "${SCRIPT_DIR}/../../nl_qa_runs/run_nl_qa_common.sh"
done

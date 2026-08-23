#!/usr/bin/env bash
# Run MC + computational NL-QA for InternLM2-Math-Plus-7B.

set -euo pipefail

export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-0}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export MODEL_NAME="${MODEL_NAME:-internlm/internlm2-math-plus-7b}"
export FAMILY="${FAMILY:-internlm2_math_plus}"
export TASK_SET="${TASK_SET:-all}"

"${SCRIPT_DIR}/../../nl_qa_runs/run_nl_qa_common.sh"

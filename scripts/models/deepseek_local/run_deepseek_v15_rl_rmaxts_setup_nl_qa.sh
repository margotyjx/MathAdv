#!/usr/bin/env bash
# Run MC + computational NL-QA for DeepSeek-Prover-V1.5-RL under "RMaxTS setup" naming.
# This script uses direct run_llms.py generation tasks (no upstream RMaxTS search loop).

set -euo pipefail

export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-0}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export MODEL_NAME="${MODEL_NAME:-deepseek-ai/DeepSeek-Prover-V1.5-RL}"
export FAMILY="${FAMILY:-deepseek_v15_rl_rmaxts_setup}"
export TASK_SET="${TASK_SET:-all}"

"${SCRIPT_DIR}/../../nl_qa_runs/run_nl_qa_common.sh"

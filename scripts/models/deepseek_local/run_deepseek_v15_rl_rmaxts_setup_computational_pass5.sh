#!/usr/bin/env bash
# Run computational-only pass@5 for DeepSeek-Prover-V1.5-RL under RMaxTS setup naming.

set -euo pipefail

export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-4}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export MODEL_NAME="${MODEL_NAME:-deepseek-ai/DeepSeek-Prover-V1.5-RL}"
export FAMILY="${FAMILY:-deepseek_v15_rl_rmaxts_setup}"

"${SCRIPT_DIR}/../../computational_pass5_runs/run_computational_pass5_common.sh"

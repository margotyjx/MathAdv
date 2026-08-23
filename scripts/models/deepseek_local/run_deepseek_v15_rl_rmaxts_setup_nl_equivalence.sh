#!/usr/bin/env bash
# Run NL equivalence judging for DeepSeek-Prover-V1.5-RL under "RMaxTS setup" naming (mirrors nl_qa_runs).

set -euo pipefail

export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-7}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export MODEL_NAME="${MODEL_NAME:-deepseek-ai/DeepSeek-Prover-V1.5-RL}"
export FAMILY="${FAMILY:-deepseek_v15_rl_rmaxts_setup}"

"${SCRIPT_DIR}/../../nl_equivalence_runs/run_nl_equivalence_common.sh"

#!/usr/bin/env bash
# Run computational-only pass@5 for InternLM2-Math-Plus-7B.

set -euo pipefail

export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-0}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export MODEL_NAME="${MODEL_NAME:-internlm/internlm2-math-plus-7b}"
export FAMILY="${FAMILY:-internlm2_math_plus}"

"${SCRIPT_DIR}/../../computational_pass5_runs/run_computational_pass5_common.sh"

#!/usr/bin/env bash
# Run NL equivalence judging for InternLM2-Math-Plus-7B (same defaults as nl_qa internlm wrapper).

set -euo pipefail

export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-7}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export MODEL_NAME="${MODEL_NAME:-internlm/internlm2-math-plus-7b}"
export FAMILY="${FAMILY:-internlm2_math_plus}"

"${SCRIPT_DIR}/../../nl_equivalence_runs/run_nl_equivalence_common.sh"

#!/usr/bin/env bash
# NL equivalence judging via DeepSeek API (mirrors deepseek_runs/run_deepseek_qa_data49.sh paths: results/nl_equivalence/deepseek_api/...).

set -euo pipefail

export ELAN_HOME="${ELAN_HOME:-/export/jyuan98/elan}"
export LAKE_PATH="${LAKE_PATH:-/export/jyuan98/elan/bin/lake}"
export LEAN_WORKSPACE="${LEAN_WORKSPACE:-/export/jyuan98/DeepSeek-Prover-V1.5/mathlib4}"
export PATH="${ELAN_HOME}/bin:${PATH}"
export HF_HOME="${HF_HOME:-/export/jyuan98/.cache}"
export HUGGINGFACE_HUB_CACHE="${HUGGINGFACE_HUB_CACHE:-/export/jyuan98/.cache/huggingface/hub}"
export TRANSFORMERS_CACHE="${TRANSFORMERS_CACHE:-/export/jyuan98/.cache/transformers}"
export XDG_CONFIG_HOME="${XDG_CONFIG_HOME:-/export/jyuan98/.config}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/common.sh"
require_deepseek_api

export PROVIDER="${PROVIDER:-deepseek}"
export MODEL_NAME="${MODEL_NAME:-deepseek-chat}"
export FAMILY="${FAMILY:-deepseek_api}"

"${SCRIPT_DIR}/../../nl_equivalence_runs/run_nl_equivalence_common.sh"

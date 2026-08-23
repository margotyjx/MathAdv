#!/usr/bin/env bash
# NL equivalence judging via OpenAI (GPT) API (mirrors gpt_runs/run_gpt_qa_data49.sh paths: results/nl_equivalence/openai_api/...).

set -euo pipefail

export OPENAI_BASE_URL=https://us.api.openai.com/v1

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=common.sh
source "${SCRIPT_DIR}/common.sh"
require_openai_api

export PROVIDER="${PROVIDER:-openai}"
export MODEL_NAME="${MODEL_NAME:-gpt-4o}"
export FAMILY="${FAMILY:-openai_api}"

"${SCRIPT_DIR}/../../nl_equivalence_runs/run_nl_equivalence_common.sh"

#!/usr/bin/env bash
# NL equivalence judging via Gemini API (mirrors gemini_runs/run_gemini_qa_data49.sh paths: results/nl_equivalence/gemini_api/...).

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=common.sh
source "${SCRIPT_DIR}/common.sh"
require_gemini_api

export PROVIDER="${PROVIDER:-gemini}"
export MODEL_NAME="${MODEL_NAME:-gemini-1.5-flash}"
export FAMILY="${FAMILY:-gemini_api}"

"${SCRIPT_DIR}/../../nl_equivalence_runs/run_nl_equivalence_common.sh"

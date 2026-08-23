#!/usr/bin/env bash
# Wrapper to run DeepSeek API Lean4 pass@K on Data49 with MC hints enabled.
#
# This keeps the original script behavior unchanged unless explicitly using this wrapper.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BASE_SCRIPT="${SCRIPT_DIR}/run_deepseek_lean4_pass32_data49.sh"
RUN_LLMS="$(cd "${SCRIPT_DIR}/../.." && pwd)/run_llms.py"

if [[ ! -x "$BASE_SCRIPT" ]]; then
  echo "error: base script not found or not executable: $BASE_SCRIPT" >&2
  exit 1
fi
if [[ ! -f "$RUN_LLMS" ]]; then
  echo "error: run_llms.py not found: $RUN_LLMS" >&2
  exit 1
fi

python3() {
  if [[ "${1:-}" == "$RUN_LLMS" ]]; then
    shift
    command python3 "$RUN_LLMS" --lean4-use-mc-hint "$@"
    return
  fi
  command python3 "$@"
}

export -f python3
export RUN_LLMS

"$BASE_SCRIPT" "$@"

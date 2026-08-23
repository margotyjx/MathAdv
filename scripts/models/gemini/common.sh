#!/usr/bin/env bash
set -euo pipefail

GEMINI_RUNS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BENCH_ROOT="${BENCH_ROOT:-$(cd "${GEMINI_RUNS_DIR}/../../.." && pwd)}"
SCRIPTS_DIR="${BENCH_ROOT}/scripts"

load_bench_env_if_present() {
  local env_file="${BENCH_ROOT}/.env"
  if [[ -f "${env_file}" ]]; then
    set -a
    # shellcheck disable=SC1090
    source "${env_file}"
    set +a
  fi
}

require_gemini_api() {
  load_bench_env_if_present
  if [[ -z "${GOOGLE_API_KEY:-}" && -z "${GEMINI_API_KEY:-}" ]]; then
    echo "error: GOOGLE_API_KEY or GEMINI_API_KEY is required for Gemini API runs" >&2
    echo "hint: set one in environment or ${BENCH_ROOT}/.env" >&2
    exit 1
  fi
}

print_common_run_header() {
  echo "BENCH_ROOT=${BENCH_ROOT}"
  echo "SCRIPTS_DIR=${SCRIPTS_DIR}"
}

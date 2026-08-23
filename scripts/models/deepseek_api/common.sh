#!/usr/bin/env bash
set -euo pipefail

DEEPSEEK_RUNS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BENCH_ROOT="${BENCH_ROOT:-$(cd "${DEEPSEEK_RUNS_DIR}/../../.." && pwd)}"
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

require_deepseek_api() {
  load_bench_env_if_present
  if [[ -z "${DEEPSEEK_API_KEY:-}" ]]; then
    echo "error: DEEPSEEK_API_KEY is required for DeepSeek API runs" >&2
    echo "hint: set it in environment or ${BENCH_ROOT}/.env" >&2
    exit 1
  fi
}

print_common_run_header() {
  echo "BENCH_ROOT=${BENCH_ROOT}"
  echo "SCRIPTS_DIR=${SCRIPTS_DIR}"
  if [[ -n "${DEEPSEEK_BASE_URL:-}" ]]; then
    echo "DEEPSEEK_BASE_URL=${DEEPSEEK_BASE_URL}"
  else
    echo "DEEPSEEK_BASE_URL=(default https://api.deepseek.com/v1)"
  fi
}

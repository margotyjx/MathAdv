#!/usr/bin/env bash
set -euo pipefail

GPT_RUNS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BENCH_ROOT="${BENCH_ROOT:-$(cd "${GPT_RUNS_DIR}/../../.." && pwd)}"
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

require_openai_api() {
  load_bench_env_if_present
  if [[ -z "${OPENAI_API_KEY:-}" ]]; then
    echo "error: OPENAI_API_KEY is required for OpenAI (GPT) API runs" >&2
    echo "hint: set it in environment or ${BENCH_ROOT}/.env" >&2
    exit 1
  fi
}

print_common_run_header() {
  echo "BENCH_ROOT=${BENCH_ROOT}"
  echo "SCRIPTS_DIR=${SCRIPTS_DIR}"
  if [[ -n "${OPENAI_BASE_URL:-}" ]]; then
    echo "OPENAI_BASE_URL=${OPENAI_BASE_URL}"
  else
    echo "OPENAI_BASE_URL=(default from OpenAI SDK; set to https://us.api.openai.com/v1 if you see incorrect_hostname)"
  fi
}

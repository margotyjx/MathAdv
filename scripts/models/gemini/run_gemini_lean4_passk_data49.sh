#!/usr/bin/env bash
# Gemini API Lean4 pass@K on Data49 (default K=16; change PASS_K below or export PASS_K=...).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/common.sh"
require_gemini_api

# -----------------------------------------------------------------------------
# Quick settings: edit defaults here, or override with env when invoking:
#   PASS_K=32 MODEL_NAME=gemini-2.0-flash ./run_gemini_lean4_passk_data49.sh
# -----------------------------------------------------------------------------
PASS_K="${PASS_K:-16}"
MODEL_NAME="${MODEL_NAME:-gemini-1.5-flash}"

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  cat <<'EOF'
Usage:
  GOOGLE_API_KEY=... run_gemini_lean4_passk_data49.sh
  (GEMINI_API_KEY is also accepted)

Optional env:
  MODEL_NAME           (default: gemini-1.5-flash; set to any Gemini model id)
  DATA_DIR             (default: <bench>/data_4_9)
  PASS_K               (default: 16)
  LIMIT                (default: 0, meaning all)
  CATEGORY             (default: empty)
  LEAN4_MAX_TOKENS     (default: 8192)
  LAKE_PATH            (default: /export/jyuan98/elan/bin/lake)
  LEAN_WORKSPACE       (default: /export/jyuan98/DeepSeek-Prover-V1.5/mathlib4)
  RESULTS_PARENT       (default: <bench>/results/gemini_api_lean4_passk)
  RUN_TS / RESUME_TS   (default: current timestamp)
EOF
  exit 0
fi

DATA_DIR="${DATA_DIR:-${BENCH_ROOT}/data_4_9}"
LIMIT="${LIMIT:-0}"
CATEGORY="${CATEGORY:-}"
LEAN4_MAX_TOKENS="${LEAN4_MAX_TOKENS:-8192}"
LAKE_PATH="${LAKE_PATH:-/export/jyuan98/elan/bin/lake}"
LEAN_WORKSPACE="${LEAN_WORKSPACE:-/export/jyuan98/DeepSeek-Prover-V1.5/mathlib4}"

RESULTS_PARENT="${RESULTS_PARENT:-${BENCH_ROOT}/results/gemini_api_lean4_passk}"
RUN_TS="${RESUME_TS:-${RUN_TS:-$(date +%Y-%m-%d_%H-%M-%S)}}"
MODEL_SLUG="${MODEL_NAME//\//_}"
BASE="${RESULTS_PARENT}/${RUN_TS}/${MODEL_SLUG}/data49"

print_common_run_header
echo "model=${MODEL_NAME}"
echo "data_dir=${DATA_DIR}"
echo "pass_k=${PASS_K}"
echo "results_parent=${RESULTS_PARENT}"
echo "run_ts=${RUN_TS}"

if [[ ! -f "${DATA_DIR}/full_problems.jsonl" ]]; then
  echo "error: missing ${DATA_DIR}/full_problems.jsonl" >&2
  exit 1
fi
if [[ ! -d "${LEAN_WORKSPACE}" ]]; then
  echo "error: LEAN_WORKSPACE not found: ${LEAN_WORKSPACE}" >&2
  exit 1
fi
if [[ -n "${RESUME_TS:-}" && ! -d "${RESULTS_PARENT}/${RUN_TS}" ]]; then
  echo "error: RESUME_TS directory not found: ${RESULTS_PARENT}/${RUN_TS}" >&2
  exit 1
fi

MODEL_DIR="${BASE}/llm/gemini_${MODEL_SLUG}"
TARGET="${MODEL_DIR}/lean4_results.jsonl"
if [[ -n "${CATEGORY}" ]]; then
  TARGET="${MODEL_DIR}/${CATEGORY}/lean4_results.jsonl"
fi
if [[ -s "${TARGET}" ]]; then
  echo "SKIP existing: ${TARGET}"
else
  ARGS=(
    --provider gemini
    --model "${MODEL_NAME}"
    --task lean4
    --data-dir "${DATA_DIR}"
    --results-dir "${BASE}"
    --lake-path "${LAKE_PATH}"
    --lean-workspace "${LEAN_WORKSPACE}"
    --lean4-max-tokens "${LEAN4_MAX_TOKENS}"
    --lean4-pass-k "${PASS_K}"
  )
  if [[ -n "${CATEGORY}" ]]; then
    ARGS+=(--category "${CATEGORY}")
  fi
  if [[ "${LIMIT}" != "0" ]]; then
    ARGS+=(--limit "${LIMIT}")
  fi
  python3 "${SCRIPTS_DIR}/run_llms.py" "${ARGS[@]}"
fi

python3 - "${BASE}" "${MODEL_NAME}" "${PASS_K}" "${CATEGORY}" <<'PY'
import json
import os
import sys

base, model, pass_k_raw, category = sys.argv[1:5]
pass_k = int(pass_k_raw)
model_slug = model.replace("/", "_")
root = os.path.join(base, "llm", f"gemini_{model_slug}")
if category:
    root = os.path.join(root, category)
p = os.path.join(root, "lean4_results.jsonl")
rows = []
if os.path.isfile(p):
    with open(p, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))

out_rows = []
pass_count = 0
for row in rows:
    rid = str(row.get("id"))
    passed = bool(row.get("complete", False))
    if passed:
        pass_count += 1
    out_rows.append(
        {
            "id": rid,
            "gemini_k": pass_k,
            "gemini_pass_at_k": passed,
            "complete": passed,
            "pass": passed,
            "attempt_count_found": int(row.get("attempts_used", 1)),
            "attempts": row.get("attempts", []),
        }
    )

out_jsonl = os.path.join(base, "pass_at_k_results.jsonl")
out_summary = os.path.join(base, "pass_at_k_summary.json")
with open(out_jsonl, "w", encoding="utf-8") as f:
    for row in out_rows:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
summary = {
    "model": model,
    "gemini_k": pass_k,
    "category": category or None,
    "problems": len(out_rows),
    "pass_at_k_true": pass_count,
    "pass_at_k_rate": (pass_count / len(out_rows)) if out_rows else 0.0,
    "results_file": p,
}
with open(out_summary, "w", encoding="utf-8") as f:
    json.dump(summary, f, ensure_ascii=False, indent=2)
print(f"[pass@{pass_k}] {model}: {pass_count}/{len(out_rows)}")
print(f"wrote: {out_jsonl}")
print(f"wrote: {out_summary}")
PY

echo "Done. outputs=${BASE}"

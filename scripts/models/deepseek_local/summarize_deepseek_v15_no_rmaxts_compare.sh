#!/usr/bin/env bash
# Summarize benchmark harness outputs under results/deepseek_v15_no_rmaxts_compare/:
# each .../results.jsonl is passed to scripts/summarize_results.py (pass = Lean proof accepted).
#
# Optional:
#   COMPARE_ROOT — root directory (default: <lean4_benchmark>/results/deepseek_v15_no_rmaxts_compare)
#   SUMMARIZE_JSON=1 — pass --json to summarize_results.py (machine-readable lines)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BENCH_ROOT="${BENCH_ROOT:-$(cd "$SCRIPT_DIR/../../.." && pwd)}"
COMPARE_ROOT="${COMPARE_ROOT:-$BENCH_ROOT/results/deepseek_v15_no_rmaxts_compare}"

if [[ ! -d "$COMPARE_ROOT" ]]; then
  echo "error: directory not found: $COMPARE_ROOT" >&2
  exit 1
fi

EXTRA=()
if [[ "${SUMMARIZE_JSON:-}" == "1" ]]; then
  EXTRA+=(--json)
fi

found=0
while IFS= read -r -d '' f; do
  found=1
  echo ""
  echo "=== $f ==="
  python3 "$BENCH_ROOT/scripts/summarize_results.py" "${EXTRA[@]}" "$f"
done < <(find "$COMPARE_ROOT" -name results.jsonl -print0 | LC_ALL=C sort -z)

if [[ "$found" -eq 0 ]]; then
  echo "error: no results.jsonl under $COMPARE_ROOT" >&2
  exit 1
fi

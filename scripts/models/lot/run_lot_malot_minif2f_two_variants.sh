#!/usr/bin/env bash
# MA-LoT on miniF2F (LeanDojo JSONL): LoT-Solver + LoT-Solver-Godel, then summarize.
#
# Sample budgets (paper-style presets in run_provers.py):
#   DeepSeek backbone:  16 + 8×2  (--lot-sample-preset paper_deepseek_malot; aligned with Gödel)
#   Gödel backbone:     16 + 8×2   (--lot-sample-preset paper_godel_malot)
#
# Usage:
#   conda activate lot_env
#   ./run_lot_malot_minif2f_two_variants.sh                    # limit 20, split test
#   ./run_lot_malot_minif2f_two_variants.sh 50                 # limit 50
#   MINIF2F_SPLIT=valid ./run_lot_malot_minif2f_two_variants.sh 10
#   MINIF2F_JSONL=/path/to/minif2f-lean4.7.0.jsonl ./run_lot_malot_minif2f_two_variants.sh
#   RUN_TS=2026-04-06_12-00-00 ./run_lot_malot_minif2f_two_variants.sh   # fixed stamp (optional)
#
# Requires: lot_env, GPU, LeanOfThought-Official, Lean verifier paths below.
#
set -euo pipefail

export ELAN_HOME=/export/jyuan98/elan
export PATH=/export/jyuan98/elan/bin:$PATH
export HF_HOME=/export/jyuan98/.cache
export HUGGINGFACE_HUB_CACHE=/export/jyuan98/.cache/huggingface/hub
export TRANSFORMERS_CACHE=/export/jyuan98/.cache/transformers
export XDG_CONFIG_HOME=/export/jyuan98/.config
export CACHE_DIR=/export/jyuan98/.cache/lean_dojo
# Set your token via env before running, e.g.:
#   export HUGGING_FACE_HUB_TOKEN=hf_xxx
export HUGGING_FACE_HUB_TOKEN="${HUGGING_FACE_HUB_TOKEN:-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}"
export HF_TOKEN="${HF_TOKEN:-$HUGGING_FACE_HUB_TOKEN}"
if [[ -z "${HUGGING_FACE_HUB_TOKEN}" ]]; then
  echo "error: HUGGING_FACE_HUB_TOKEN is not set." >&2
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BENCH_ROOT="${BENCH_ROOT:-$(cd "${SCRIPT_DIR}/../../.." && pwd)}"
RUN_PROVERS="${BENCH_ROOT}/scripts/run_provers.py"
SUMMARIZE="${BENCH_ROOT}/scripts/summarize_results.py"

MINIF2F_JSONL="${MINIF2F_JSONL:-/export/jyuan98/InternLM-Math/minif2f/data/minif2f-lean4.7.0.jsonl}"
MINIF2F_SPLIT="${MINIF2F_SPLIT:-test}"

LAKE_PATH="${LAKE_PATH:-/export/jyuan98/elan/bin/lake}"
LEAN_WORKSPACE="${LEAN_WORKSPACE:-/export/jyuan98/DeepSeek-Prover-V1.5/mathlib4}"
LOT_REPO="${LEAN_OF_THOUGHT_REPO:-/export/jyuan98/LeanOfThought-Official}"

CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-0}"
LIMIT="${1:-5}"

# One timestamp per script invocation; both variants write under .../lot_minif2f/<RUN_TS>/...
RUN_TS="${RESUME_TS:-${RUN_TS:-$(date +%Y-%m-%d_%H-%M-%S)}}"
RESULTS_BASE="${RESULTS_DIR:-${BENCH_ROOT}/results}"
if [[ -n "${RESUME_TS:-}" && ! -d "${RESULTS_BASE}/lot_minif2f/${RUN_TS}" ]]; then
  echo "error: RESUME_TS directory not found: ${RESULTS_BASE}/lot_minif2f/${RUN_TS}" >&2
  exit 1
fi

# run_provers nests: <results-dir>/lean_of_thought_<HF>_ma_search_minif2f_<split>/
RESULTS_DEEPSEEK="${RESULTS_BASE}/lot_minif2f/${RUN_TS}/deepseek_v15/paper_deepseek_malot"
RESULTS_GODEL="${RESULTS_BASE}/lot_minif2f/${RUN_TS}/godel/paper_godel_malot"

OUT_DEEPSEEK="${RESULTS_DEEPSEEK}/lean_of_thought_RickyDeSkywalker__LoT-Solver_ma_search_minif2f_${MINIF2F_SPLIT}"
OUT_GODEL="${RESULTS_GODEL}/lean_of_thought_RickyDeSkywalker__LoT-Solver-Godel_ma_search_minif2f_${MINIF2F_SPLIT}"

# If you ever see: split: unrecognized option '--limit'
# a line break likely split the flag --minif2f-split into "--minif2f-" and a new line starting with
# "split ...", so the shell ran the coreutils `split` command. Keep --minif2f-split on one line or use arrays below.

export PYTHONPATH="${LOT_REPO}:${PYTHONPATH:-}"

export LAKE_PATH LEAN_WORKSPACE
export CUDA_VISIBLE_DEVICES

if [[ ! -f "$MINIF2F_JSONL" ]]; then
  echo "error: MINIF2F_JSONL not found: $MINIF2F_JSONL" >&2
  exit 1
fi

echo "minif2f_jsonl=$MINIF2F_JSONL  split=$MINIF2F_SPLIT  limit=$LIMIT  cuda=$CUDA_VISIBLE_DEVICES" >&2
echo "run_ts=$RUN_TS  results_base=$RESULTS_BASE/lot_minif2f/$RUN_TS" >&2
echo "budgets: DeepSeek 16+8×2  Gödel 16+8×2  (paper presets)" >&2

LOT_MINIF2F_BASE=(
  --model lean_of_thought
  --lot-search
  --lot-longcot
  --cuda-visible-devices "$CUDA_VISIBLE_DEVICES"
  --minif2f-jsonl "$MINIF2F_JSONL"
  --minif2f-split "$MINIF2F_SPLIT"
  --limit "$LIMIT"
  --lake-path "$LAKE_PATH"
  --lean-workspace "$LEAN_WORKSPACE"
  --lean-of-thought-repo "$LOT_REPO"
  --lot-batch-size 1
  --lot-gpu-memory-utilization "${LOT_GPU_MEM_UTIL:-0.5}"
  --lot-max-tokens "${LOT_MAX_TOKENS:-8192}"
)

if [[ -s "${OUT_DEEPSEEK}/results.jsonl" ]]; then
  echo "SKIP existing: ${OUT_DEEPSEEK}/results.jsonl"
else
  echo "RUN missing: minif2f LoT-Solver"
  python3 "$RUN_PROVERS" "${LOT_MINIF2F_BASE[@]}" \
    --model-id "RickyDeSkywalker/LoT-Solver" \
    --results-dir "$RESULTS_DEEPSEEK" \
    --lot-sample-preset paper_deepseek_malot
fi

if [[ -s "${OUT_GODEL}/results.jsonl" ]]; then
  echo "SKIP existing: ${OUT_GODEL}/results.jsonl"
else
  echo "RUN missing: minif2f LoT-Solver-Godel"
  python3 "$RUN_PROVERS" "${LOT_MINIF2F_BASE[@]}" \
    --model-id "RickyDeSkywalker/LoT-Solver-Godel" \
    --results-dir "$RESULTS_GODEL" \
    --lot-sample-preset paper_godel_malot
fi

python3 "$SUMMARIZE" "${OUT_DEEPSEEK}/results.jsonl"
python3 "$SUMMARIZE" "${OUT_GODEL}/results.jsonl"

echo "Done. results.jsonl:" >&2
echo "  ${OUT_DEEPSEEK}/results.jsonl" >&2
echo "  ${OUT_GODEL}/results.jsonl" >&2

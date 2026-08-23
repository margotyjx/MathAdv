#!/usr/bin/env bash
# MA-LoT on data49 (`prover_problems.jsonl`): LoT-Solver + LoT-Solver-Godel, then summarize.
#
# Sample budgets (paper-style presets in run_provers.py):
#   DeepSeek backbone:  16 + 8×2  (--lot-sample-preset paper_deepseek_malot; aligned with Gödel)
#   Gödel backbone:     16 + 8×2   (--lot-sample-preset paper_godel_malot)
#
# Usage:
#   conda activate lot_env
#   CUDA_VISIBLE_DEVICES=0 ./run_lot_malot_data49_two_variants.sh   # use GPU 0 (default in script is 1)
#   ./run_lot_malot_data49_two_variants.sh              # limit 20, calculus_4_9
#   ./run_lot_malot_data49_two_variants.sh 50           # limit 50
#   CATEGORY=abstract_algebra_4_9 ./run_lot_malot_data49_two_variants.sh 10
#   LOT_VARIANT=deepseek CATEGORY=probabilities_4_9 ./run_lot_malot_data49_two_variants.sh 5
#   LOT_VARIANT=godel CATEGORY=probabilities_4_9 ./run_lot_malot_data49_two_variants.sh 5
#   RUN_TS=2026-04-06_12-00-00 ./run_lot_malot_data49_two_variants.sh   # fixed stamp (optional)
#
# Full data49 (all 285 rows in prover_problems.jsonl): pass limit 285 and comma-separated categories
# (must include every category stem once). Example:
#   CATEGORY="abstract_algebra_4_9,calculus_4_9,combinatorial_4_9,complex_analysis_4_9,functional_analysis_4_9,fourier_analysis_4_9,geometry_4_9,linear_algebra_4_9,logic_4_9,number_theory_4_9,probabilities_4_9,topology_4_9" \
#     ./run_lot_malot_data49_two_variants.sh 285
#
# LOT_VARIANT: both (default) | deepseek | godel — run one backbone only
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

DATA_DIR="${DATA_DIR:-${BENCH_ROOT}/data_4_9}"
LAKE_PATH="${LAKE_PATH:-/export/jyuan98/elan/bin/lake}"
LEAN_WORKSPACE="${LEAN_WORKSPACE:-/export/jyuan98/DeepSeek-Prover-V1.5/mathlib4}"
LOT_REPO="${LEAN_OF_THOUGHT_REPO:-/export/jyuan98/LeanOfThought-Official}"

CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-5}"
LIMIT="${1:-5}"
CATEGORY="${CATEGORY:-calculus_4_9}"
LOT_VARIANT="${LOT_VARIANT:-both}"
case "$LOT_VARIANT" in
  both|deepseek|godel) ;;
  *)
    echo "error: LOT_VARIANT must be both, deepseek, or godel (got: $LOT_VARIANT)" >&2
    exit 1
    ;;
esac

# Same subdirectory name as run_provers.py / benchmark_paths.category_folder_segment (e.g. multi-category → a__b__c).
export CATEGORY
CATEGORY_SEGMENT="$(
  PYTHONPATH="${SCRIPT_DIR}${PYTHONPATH:+:${PYTHONPATH}}" python3 -c "
import os, sys
sys.path.insert(0, '${SCRIPT_DIR}')
from benchmark_paths import category_folder_segment
c = os.environ.get('CATEGORY', '')
seg = category_folder_segment([c] if c else None)
print(seg if seg else '')
"
)"

# One timestamp per script invocation; both variants write under .../lot_data49/<RUN_TS>/...
RUN_TS="${RESUME_TS:-${RUN_TS:-$(date +%Y-%m-%d_%H-%M-%S)}}"
RESULTS_BASE="${RESULTS_DIR:-${BENCH_ROOT}/results}"
if [[ -n "${RESUME_TS:-}" && ! -d "${RESULTS_BASE}/lot_data49/${RUN_TS}" ]]; then
  echo "error: RESUME_TS directory not found: ${RESULTS_BASE}/lot_data49/${RUN_TS}" >&2
  exit 1
fi

# run_provers nests: <results-dir>/lean_of_thought_<HF_model>_ma_search/<category>/
RESULTS_DEEPSEEK="${RESULTS_BASE}/lot_data49/${RUN_TS}/deepseek_v15/paper_deepseek_malot"
RESULTS_GODEL="${RESULTS_BASE}/lot_data49/${RUN_TS}/godel/paper_godel_malot"

_LOT_DS="lean_of_thought_RickyDeSkywalker__LoT-Solver_ma_search"
_LOT_GO="lean_of_thought_RickyDeSkywalker__LoT-Solver-Godel_ma_search"
if [[ -n "${CATEGORY_SEGMENT}" ]]; then
  OUT_DEEPSEEK="${RESULTS_DEEPSEEK}/${_LOT_DS}/${CATEGORY_SEGMENT}"
  OUT_GODEL="${RESULTS_GODEL}/${_LOT_GO}/${CATEGORY_SEGMENT}"
else
  OUT_DEEPSEEK="${RESULTS_DEEPSEEK}/${_LOT_DS}"
  OUT_GODEL="${RESULTS_GODEL}/${_LOT_GO}"
fi

# miniF2F scripts: if --minif2f-split breaks across lines you can get: split: unrecognized option '--limit'
# (shell runs coreutils `split`). data49 uses --category/--limit only; arrays still shorten duplicated flags.

export PYTHONPATH="${LOT_REPO}:${PYTHONPATH:-}"

export LAKE_PATH LEAN_WORKSPACE
export CUDA_VISIBLE_DEVICES

echo "data_dir=$DATA_DIR  category=$CATEGORY  limit=$LIMIT  cuda=$CUDA_VISIBLE_DEVICES" >&2
echo "run_ts=$RUN_TS  results_base=$RESULTS_BASE/lot_data49/$RUN_TS" >&2
echo "budgets: DeepSeek 16+8×2  Gödel 16+8×2  (paper presets)" >&2
echo "lot_variant=$LOT_VARIANT" >&2

LOT_DATA49_BASE=(
  --model lean_of_thought
  --lot-search
  --lot-longcot
  --cuda-visible-devices "$CUDA_VISIBLE_DEVICES"
  --data-dir "$DATA_DIR"
  --category "$CATEGORY"
  --limit "$LIMIT"
  --lake-path "$LAKE_PATH"
  --lean-workspace "$LEAN_WORKSPACE"
  --lean-of-thought-repo "$LOT_REPO"
  --lot-batch-size 1
  --lot-gpu-memory-utilization "${LOT_GPU_MEM_UTIL:-0.5}"
  --lot-max-tokens "${LOT_MAX_TOKENS:-8192}"
)

# Presets override proof/correction counts and correction batch size; prover --lot-batch-size stays 1.
if [[ "$LOT_VARIANT" == "godel" ]]; then
  echo "SKIP (LOT_VARIANT=godel): data49 LoT-Solver"
elif [[ -s "${OUT_DEEPSEEK}/results.jsonl" ]]; then
  echo "SKIP existing: ${OUT_DEEPSEEK}/results.jsonl"
else
  echo "RUN missing: data49 LoT-Solver"
  python3 "$RUN_PROVERS" "${LOT_DATA49_BASE[@]}" \
    --model-id "RickyDeSkywalker/LoT-Solver" \
    --results-dir "$RESULTS_DEEPSEEK" \
    --lot-sample-preset paper_deepseek_malot
fi

if [[ "$LOT_VARIANT" == "deepseek" ]]; then
  echo "SKIP (LOT_VARIANT=deepseek): data49 LoT-Solver-Godel"
elif [[ -s "${OUT_GODEL}/results.jsonl" ]]; then
  echo "SKIP existing: ${OUT_GODEL}/results.jsonl"
else
  echo "RUN missing: data49 LoT-Solver-Godel"
  python3 "$RUN_PROVERS" "${LOT_DATA49_BASE[@]}" \
    --model-id "RickyDeSkywalker/LoT-Solver-Godel" \
    --results-dir "$RESULTS_GODEL" \
    --lot-sample-preset paper_godel_malot
fi

if [[ "$LOT_VARIANT" != "godel" ]] && [[ -f "${OUT_DEEPSEEK}/results.jsonl" ]]; then
  python3 "$SUMMARIZE" "${OUT_DEEPSEEK}/results.jsonl"
fi
if [[ "$LOT_VARIANT" != "deepseek" ]] && [[ -f "${OUT_GODEL}/results.jsonl" ]]; then
  python3 "$SUMMARIZE" "${OUT_GODEL}/results.jsonl"
fi

echo "Done. results.jsonl:" >&2
if [[ "$LOT_VARIANT" != "godel" ]]; then
  echo "  ${OUT_DEEPSEEK}/results.jsonl" >&2
fi
if [[ "$LOT_VARIANT" != "deepseek" ]]; then
  echo "  ${OUT_GODEL}/results.jsonl" >&2
fi

#!/usr/bin/env bash
# Exercise DeepSeek-Prover-V1.5 runner modes (baseline, cot+paper post-process, batching)
# on data_4_9 (default). Use SMOKE_CATEGORY=calculus or calculus_4_9 for the calculus slice.
# Each mode writes under a distinct --results-dir (default SMOKE_RESULTS_ROOT=results/smoke_deepseek_eval_modes):
#   .../mode_non_cot_batch1/deepseek_prover_v1_5/<category>/results.jsonl
#   .../mode_cot_paper_batch1/...
#   .../mode_non_cot_batch2/...
# After each mode, summarize_results.py prints pass/complete counts (pass = Lean proof accepted).
# Override: SMOKE_RESULTS_ROOT, SMOKE_CATEGORY, SMOKE_LIMIT, SMOKE_DATA_DIR, SMOKE_RMAXTS_LIMIT, SMOKE_RMAXTS_JSONL,
#   DEEPSEEK_RMAXTS_CONFIG (default: rmaxts_paper_reference.py), DEEPSEEK_RMAXTS_SPLIT (default: valid),
#   DEEPSEEK_RMAXTS_DATA_REPEAT (default for step 4: 1; set 16 for full paper repeat), CUDA_VISIBLE_DEVICES (default: 0).
# Requires: deepseek_v15_env, GPU, LAKE_PATH, LEAN_WORKSPACE.
# Step 4 (RMaxTS): runs when DEEPSEEK_PROVER_V15_ROOT is set. Exports first SMOKE_RMAXTS_LIMIT rows (default =
#   SMOKE_LIMIT, usually 5) for CATEGORY from data_4_9 to rmaxts_step4_export.jsonl, then summarize.
#   Do NOT rely on DEEPSEEK_RMAXTS_DATA_JSONL from your shell to pick the JSONL (often a stale 1-row /tmp file,
#   which makes prover.summarize show 0/1 while the banner says 5). This script overwrites that env before launch.
#   To use a fixed export file: SMOKE_RMAXTS_JSONL=/abs/path.jsonl (must exist; export step is skipped).
# Logs: DEEPSEEK_RMAXTS_LOG_DIR or $SMOKE_RESULTS_ROOT/rmaxts_upstream_logs. Path list: rmaxts_smoke_data_jsonl.path
set -euo pipefail

export LAKE_PATH=/export/jyuan98/elan/bin/lake
export LEAN_WORKSPACE=/export/jyuan98/DeepSeek-Prover-V1.5/mathlib4
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export BENCH_ROOT="${BENCH_ROOT:-$(cd "$SCRIPT_DIR/../../.." && pwd)}"
export DEEPSEEK_PROVER_V15_ROOT=/export/jyuan98/DeepSeek-Prover-V1.5

export ELAN_HOME=/export/jyuan98/elan
export PATH=/export/jyuan98/elan/bin:$PATH
export HF_HOME=/export/jyuan98/.cache
export HUGGINGFACE_HUB_CACHE=/export/jyuan98/.cache/huggingface/hub
export TRANSFORMERS_CACHE=/export/jyuan98/.cache/transformers
export XDG_CONFIG_HOME=/export/jyuan98/.config
export CACHE_DIR=/export/jyuan98/.cache/lean_dojo
export LD_LIBRARY_PATH="$CONDA_PREFIX/lib/python3.10/site-packages/nvidia/nccl/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export VLLM_NCCL_SO_PATH="$CONDA_PREFIX/lib/python3.10/site-packages/nvidia/nccl/lib/libnccl.so.2"


cd "$BENCH_ROOT"

# In prover_problems.jsonl, calculus problems are tagged calculus_4_9; allow SMOKE_CATEGORY=calculus as shorthand.
CATEGORY="${SMOKE_CATEGORY:-calculus_4_9}"
if [[ "$CATEGORY" == "calculus" ]]; then
  CATEGORY="calculus_4_9"
fi
LIMIT="${SMOKE_LIMIT:-5}"
DATA_DIR="${SMOKE_DATA_DIR:-$BENCH_ROOT/data_4_9}"
SMOKE_RESULTS_ROOT="${SMOKE_RESULTS_ROOT:-$BENCH_ROOT/results/smoke_deepseek_eval_modes}"

summarize_deepseek_results() {
  local mode_dir="$1"
  local label="$2"
  local results_jsonl="$mode_dir/deepseek_prover_v1_5/$CATEGORY/results.jsonl"
  echo ""
  echo "=== Correctness summary ($label, first $LIMIT problems, category $CATEGORY) ==="
  echo "    $results_jsonl"
  if [[ -f "$results_jsonl" ]]; then
    python3 "$BENCH_ROOT/scripts/summarize_results.py" "$results_jsonl"
  else
    echo "Missing results file (run may have failed before writing)."
  fi
}

if ! python3 -c "import torch" 2>/dev/null; then
  echo "skip: torch not available (activate deepseek_v15_env)"
  exit 0
fi

if [ -n "${DEEPSEEK_PROVER_V15_ROOT:-}" ]; then
  # Step 4: one GPU by default; set CUDA_VISIBLE_DEVICES=0,1,... for more vLLM workers (see upstream launch.py).
  export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-4}"
  export DEEPSEEK_RMAXTS_SPLIT="${DEEPSEEK_RMAXTS_SPLIT:-valid}"
  export DEEPSEEK_RMAXTS_DATA_REPEAT="${DEEPSEEK_RMAXTS_DATA_REPEAT:-1}"
  RMAXTS_LIMIT="${SMOKE_RMAXTS_LIMIT:-$LIMIT}"
  echo ""
  echo "=== 4) upstream RMaxTS ($CATEGORY, limit $RMAXTS_LIMIT rows; may be slow) ==="
  # Ignore inherited DEEPSEEK_RMAXTS_DATA_JSONL when choosing the file (avoids stale 1-line /tmp exports).
  if [[ -n "${SMOKE_RMAXTS_JSONL:-}" ]]; then
    RMAXTS_JSONL="$SMOKE_RMAXTS_JSONL"
    if [[ ! -f "$RMAXTS_JSONL" ]]; then
      echo "error: SMOKE_RMAXTS_JSONL is set but file missing: $RMAXTS_JSONL" >&2
      exit 1
    fi
  else
    RMAXTS_JSONL="$SMOKE_RESULTS_ROOT/rmaxts_step4_export.jsonl"
    python3 "$BENCH_ROOT/scripts/models/deepseek_local/export_deepseek_rmaxts_jsonl.py" --source prover --data-dir "$DATA_DIR" \
      --output "$RMAXTS_JSONL" --category "$CATEGORY" --limit "$RMAXTS_LIMIT"
  fi
  RMAXTS_ROWS="$(wc -l < "$RMAXTS_JSONL" | tr -d ' ')"
  echo "    Rows in JSONL (this is what prover.summarize will use): $RMAXTS_ROWS"
  if [[ "$RMAXTS_ROWS" -ne "$RMAXTS_LIMIT" ]] && [[ -z "${SMOKE_RMAXTS_JSONL:-}" ]]; then
    echo "warning: expected $RMAXTS_LIMIT rows after export but got $RMAXTS_ROWS (fewer matching problems in data?)." >&2
  fi
  export DEEPSEEK_RMAXTS_DATA_JSONL="$RMAXTS_JSONL"
  echo "$RMAXTS_JSONL" > "$SMOKE_RESULTS_ROOT/rmaxts_smoke_data_jsonl.path"
  export DEEPSEEK_RMAXTS_LOG_DIR="${DEEPSEEK_RMAXTS_LOG_DIR:-$SMOKE_RESULTS_ROOT/rmaxts_upstream_logs}"
  export DEEPSEEK_RMAXTS_CONFIG="${DEEPSEEK_RMAXTS_CONFIG:-$BENCH_ROOT/configs/deepseek_rmaxts/rmaxts_paper_reference.py}"
  echo "    RMaxTS config: $DEEPSEEK_RMAXTS_CONFIG"
  echo "    DEEPSEEK_RMAXTS_SPLIT=$DEEPSEEK_RMAXTS_SPLIT  DEEPSEEK_RMAXTS_DATA_REPEAT=$DEEPSEEK_RMAXTS_DATA_REPEAT (use 16 for full paper repeat)"
  echo "    CUDA_VISIBLE_DEVICES=$CUDA_VISIBLE_DEVICES"
  echo "    JSONL: $RMAXTS_JSONL"
  echo "    log_dir: $DEEPSEEK_RMAXTS_LOG_DIR"
  if ! "$BENCH_ROOT/scripts/models/deepseek_local/run_deepseek_upstream_rmaxts.sh"; then
    echo "RMaxTS launch failed (GPU / mathlib / deps). Still running prover.summarize on log_dir." >&2
  fi

  echo ""
  echo "=== Step 4 summary: RMaxTS success rate ($RMAXTS_ROWS rows in JSONL, category $CATEGORY) ==="
  if ! (cd "$DEEPSEEK_PROVER_V15_ROOT" && \
    DEEPSEEK_RMAXTS_DATA_JSONL="$RMAXTS_JSONL" \
    DEEPSEEK_RMAXTS_SPLIT="$DEEPSEEK_RMAXTS_SPLIT" \
    DEEPSEEK_RMAXTS_DATA_REPEAT="$DEEPSEEK_RMAXTS_DATA_REPEAT" \
    python -m prover.summarize \
    --config="$DEEPSEEK_RMAXTS_CONFIG" \
    --log_dir="$DEEPSEEK_RMAXTS_LOG_DIR"); then
    echo "prover.summarize failed (need same DEEPSEEK_RMAXTS_DATA_JSONL and a finished log_dir)." >&2
  fi
else
  echo ""
  echo "=== 4) skip RMaxTS (set DEEPSEEK_PROVER_V15_ROOT to run upstream launch) ==="
fi

echo ""
echo "smoke_deepseek_eval_modes: done"

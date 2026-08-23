#!/usr/bin/env bash
# Run InternLM2.5-Step-Prover (LeanDojo + vLLM best-first) via
# ``InternLM-Math/minif2f/proofsearch_internLM2.5-StepProver.py``.
#
# Prerequisites: conda env with vLLM, transformers, lean-dojo; elan/Lean; optional GITHUB_ACCESS_TOKEN for LeanDojo.
# Traced repo + JSONL must match (same as data49 / miniF2F flows elsewhere in this benchmark).
#
# Edit defaults in the block below, **or** override on the command line (exported vars win):
#   RUN_MODE=data49 DATA49_LEANDOJO_JSONL=.../data49_leandojo.jsonl \\
#     CACHE_DIR=/export/jyuan98/.cache/lean_dojo \\
#     ./scripts/models/internlm/run_internlm2_5_step_prover.sh
#
# Resume (directory with results__<model>__<shard>.json or path to that JSON):
#   RESUME_FROM=.../internlm2_5_step_prover_data49_shard0/09-04-2026-14-51 \\
#     RUN_MODE=data49 CUDA_VISIBLE_DEVICES=2 ./scripts/models/internlm/run_internlm2_5_step_prover.sh
#
set -euo pipefail

# =============================================================================
# USER CONFIG — defaults (override with environment: VAR=value ./this_script.sh)
# =============================================================================

export ELAN_HOME=/export/jyuan98/elan
export PATH=/export/jyuan98/elan/bin:$PATH
export HF_HOME=/export/jyuan98/.cache
export HUGGINGFACE_HUB_CACHE=/export/jyuan98/.cache/huggingface/hub
export TRANSFORMERS_CACHE=/export/jyuan98/.cache/transformers
export XDG_CONFIG_HOME=/export/jyuan98/.config
export CACHE_DIR=/export/jyuan98/.cache/lean_dojo
export LD_LIBRARY_PATH="/export/jyuan98/miniconda3/envs/internlm_env/lib/python3.10/site-packages/nvidia/nccl/lib:${LD_LIBRARY_PATH:-}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BENCH_ROOT="${BENCH_ROOT:-$(cd "${SCRIPT_DIR}/../../.." && pwd)}"

# Clone / checkout of InternLM-Math ``minif2f`` (contains proofsearch_internLM2.5-StepProver.py)
INTERNLM_MATH_ROOT="${INTERNLM_MATH_ROOT:-/export/jyuan98/InternLM-Math/minif2f}"

# Hugging Face model id (must match 2.5 Step-Prover prompt format)
MODEL_NAME="${MODEL_NAME:-internlm/internlm2_5-step-prover}"

# What to evaluate:
#   data49 — LeanDojo JSONL from export_data49_leandojo_package.py (fields: url, commit, file_path, full_name, split, …)
#   minif2f — standard miniF2F-style JSONL (see path below)
RUN_MODE="${RUN_MODE:-data49}"

# For RUN_MODE=data49: absolute path to the JSONL
DATA49_LEANDOJO_JSONL="${DATA49_LEANDOJO_JSONL:-$BENCH_ROOT/leandojo_data49_package/data49_leandojo.jsonl}"
# Require the data49 input to include all expected categories (set 0 to disable).
DATA49_REQUIRE_ALL_CATEGORIES="${DATA49_REQUIRE_ALL_CATEGORIES:-1}"

# For RUN_MODE=minif2f: absolute path to JSONL and dataset split label for proofsearch
MINIF2F_JSONL="${MINIF2F_JSONL:-$INTERNLM_MATH_ROOT/data/minif2f-lean4.7.0.jsonl}"
DATASET_NAME="${DATASET_NAME:-minif2f-test}"

# Search budget (paper miniF2F often uses S=32, K=600, T=0.7 for BF; default K here is 100)
MAX_ITERS="${MAX_ITERS:-100}"
NUM_SAMPLES="${NUM_SAMPLES:-32}"
TIMEOUT="${TIMEOUT:-1200}"
# Space-separated, e.g. 0.7   or   0.7 0.9
TEMPERATURES="${TEMPERATURES:-0.7}"

SHARD="${SHARD:-0}"
NUM_SHARDS="${NUM_SHARDS:-1}"
TP_DEGREE="${TP_DEGREE:-1}"

# GPU index(es) for this process (vLLM)
CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-4}"

# LeanDojo traced-repo cache (must be one consistent root; avoids /export vs /afs path mismatch)
export CACHE_DIR="${CACHE_DIR:-/export/jyuan98/.cache/lean_dojo}"

# Where to write results. Leave empty to use:
#   BENCH_ROOT/results/<MODEL_NAME with slashes as underscores>/internlm2_5_step_prover_<RUN_MODE>_shard<N>
OUTPUT_DIR="${OUTPUT_DIR:-}"

# Set to a previous run directory (or to results__....json) to pass --resume-from; leave unset for a fresh run.
RESUME_FROM="${RESUME_FROM:-}"

# Pass --early-stop to stop each problem after the first success (same as other wrappers). Set to 0 to disable.
USE_EARLY_STOP="${USE_EARLY_STOP:-1}"

# =============================================================================
# end USER CONFIG — usually no edits below
# =============================================================================

if ! docker version >/dev/null 2>&1; then
  export CONTAINER=native
fi

export CUDA_VISIBLE_DEVICES

cd "$INTERNLM_MATH_ROOT"

PROOFSEARCH_SCRIPT=proofsearch_internLM2.5-StepProver.py
if [[ ! -f "$PROOFSEARCH_SCRIPT" ]]; then
  echo "error: expected $INTERNLM_MATH_ROOT/$PROOFSEARCH_SCRIPT" >&2
  exit 1
fi

case "$RUN_MODE" in
  data49)
    DATASET_PATH="$DATA49_LEANDOJO_JSONL"
    if [[ ! -f "$DATASET_PATH" ]]; then
      echo "error: DATA49_LEANDOJO_JSONL not found: $DATASET_PATH" >&2
      exit 1
    fi
    if [[ "$DATA49_REQUIRE_ALL_CATEGORIES" == "1" ]]; then
      python3 - "$DATASET_PATH" <<'PY'
import json
import pathlib
import re
import sys

dataset_path = pathlib.Path(sys.argv[1])
expected_categories = {
    "abstract_algebra_4_9",
    "calculus_4_9",
    "combinatorial_4_9",
    "complex_analysis_4_9",
    "fourier_analysis_4_9",
    "functional_analysis_4_9",
    "geometry_4_9",
    "linear_algebra_4_9",
    "logic_4_9",
    "number_theory_4_9",
    "probabilities_4_9",
    "topology_4_9",
}
pattern = re.compile(r"(?:^|/)([a-z_]+_4_9)\.lean$")
seen_categories = set()
num_rows = 0

with dataset_path.open("r", encoding="utf-8") as f:
    for line in f:
        line = line.strip()
        if not line:
            continue
        num_rows += 1
        record = json.loads(line)
        file_path = str(record.get("file_path", ""))
        match = pattern.search(file_path)
        if match:
            seen_categories.add(match.group(1))

missing = sorted(expected_categories - seen_categories)
if missing:
    print(
        "error: DATA49_LEANDOJO_JSONL does not contain all data49 categories.\n"
        f"missing_categories={','.join(missing)}\n"
        f"dataset_path={dataset_path}\n"
        "Set DATA49_REQUIRE_ALL_CATEGORIES=0 to bypass this guard.",
        file=sys.stderr,
    )
    sys.exit(1)

print(
    f"[data49 guard] verified {num_rows} rows across "
    f"{len(seen_categories)}/{len(expected_categories)} categories."
)
PY
    fi
    ;;
  minif2f)
    DATASET_PATH="$MINIF2F_JSONL"
    if [[ ! -f "$DATASET_PATH" ]]; then
      echo "error: MINIF2F_JSONL not found: $DATASET_PATH" >&2
      exit 1
    fi
    ;;
  *)
    echo "error: RUN_MODE must be data49 or minif2f (got $RUN_MODE)" >&2
    exit 1
    ;;
esac

if [[ -z "${OUTPUT_DIR:-}" ]]; then
  MODEL_SUBDIR="${MODEL_NAME//\//_}"
  OUTPUT_DIR="$BENCH_ROOT/results/$MODEL_SUBDIR/internlm2_5_step_prover_${RUN_MODE}_shard${SHARD}"
fi

if [[ -n "${RESUME_FROM}" ]]; then
  if [[ ! -e "$RESUME_FROM" ]]; then
    echo "error: RESUME_FROM not found: $RESUME_FROM" >&2
    exit 1
  fi
fi

echo "=== InternLM2.5-Step-Prover ==="
echo "model=$MODEL_NAME"
echo "CACHE_DIR=$CACHE_DIR"
echo "run_mode=$RUN_MODE  dataset_path=$DATASET_PATH  dataset_name=$DATASET_NAME"
echo "shard=$SHARD/$NUM_SHARDS  max_iters=$MAX_ITERS  num_samples=$NUM_SAMPLES  timeout=$TIMEOUT  temperatures=$TEMPERATURES"
echo "output_dir=$OUTPUT_DIR"
if [[ -n "${RESUME_FROM}" ]]; then
  echo "resume_from=$RESUME_FROM"
fi

VERSIONS_SCRIPT="$BENCH_ROOT/scripts/models/internlm/print_internlm_proofsearch_versions.py"
if [[ -f "$VERSIONS_SCRIPT" ]]; then
  python3 "$VERSIONS_SCRIPT" || true
fi

EARLY_ARGS=()
if [[ "$USE_EARLY_STOP" == "1" ]]; then
  EARLY_ARGS+=(--early-stop)
fi

RESUME_ARGS=()
if [[ -n "${RESUME_FROM}" ]]; then
  RESUME_ARGS+=(--resume-from "$RESUME_FROM")
fi

# shellcheck disable=SC2086
python3 "$PROOFSEARCH_SCRIPT" \
  --model-name "$MODEL_NAME" \
  --dataset-name "$DATASET_NAME" \
  --dataset-path "$DATASET_PATH" \
  --shard "$SHARD" \
  --num-shards "$NUM_SHARDS" \
  --max-iters "$MAX_ITERS" \
  --num-samples "$NUM_SAMPLES" \
  --timeout "$TIMEOUT" \
  --temperatures $TEMPERATURES \
  --tp-degree "$TP_DEGREE" \
  "${EARLY_ARGS[@]}" \
  "${RESUME_ARGS[@]}" \
  --output-dir "$OUTPUT_DIR"

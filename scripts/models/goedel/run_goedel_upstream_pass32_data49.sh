#!/usr/bin/env bash
# Run Goedel-Prover upstream eval pipeline on local data49 (no LeanDojo) with pass@32.
#
# Usage:
#   ./run_goedel_upstream_pass32_data49.sh
#   ./run_goedel_upstream_pass32_data49.sh --all
#   ./run_goedel_upstream_pass32_data49.sh --all-pooled
#   RUN_ALL_DATA49=1 ./run_goedel_upstream_pass32_data49.sh
#
#   --all          One upstream job per (category × model). Each JSONL only has that category's
#                  problems (e.g. abstract_algebra_4_9 has 26 rows — not the full 285).
#   --all-pooled   One job per model: single JSONL with every data49 problem (~285 rows), both variants.
#
# Optional env vars:
#   GOEDEL_ROOT        default: /export/jyuan98/Goedel-Prover
#   BENCH_ROOT         default: parent of this script
#   DATA49_DIR         default: $BENCH_ROOT/data_4_9
#   DATA49_CATEGORY    default: calculus_4_9 (ignored when --all / RUN_ALL_DATA49=1)
#   DATA49_LIMIT       default: 0 (0 means full set; --all also defaults to full)
#   MODEL_PATH         default: Goedel-LM/Goedel-Prover-SFT (ignored when --all)
#   SPLIT              default: none (do not filter by split)
#   N                  default: 32
#   GPU                default: 1
#   CUDA_VISIBLE_DEVICES default: 5
#   CPU                default: 128
#   RESULTS_ROOT       default: /export/jyuan98/benchmarkdata_lean4/lean4_benchmark/results/goedel_upstream_pass32
#   RUN_TS             default: current timestamp (YYYY-mm-dd_HH-MM-SS); shared across --all sweep
#   RESUME_TS          if set, same as RUN_TS (reuse existing results directory; see below)
#   GOEDEL_FORCE_STEP1  set to 1 to ignore full_records.json and re-run all of step1 (--no-resume)
#   LAKE_PATH          default: /export/jyuan98/elan/bin/lake
#   LEAN_WORKSPACE     default: /export/jyuan98/DeepSeek-Prover-V1.5/mathlib4
#
# Resume behavior (eval/step1_inference.py):
#   - Checkpoints full_records.json after each batch (GOEDEL_STEP1_BATCH_SIZE, default 8).
#   - Re-runs with --resume reuse completed problems; omit GOEDEL_FORCE_STEP1=1 to continue.
#   - If to_inference_codes.json exists, step1 is skipped; if code_compilation.json exists, step2 is skipped.
#
# vLLM (Goedel eval/step1_inference.py): pass@32 needs large CPU KV swap; exported for tuning:
#   GOEDEL_STEP1_BATCH_SIZE      default 8 — problems per vLLM batch; smaller = more frequent full_records.json checkpoints
#   VLLM_SWAP_SPACE_GB           default 32  (GiB CPU memory per GPU for KV swap; raise if preemption errors)
#   VLLM_GPU_MEMORY_UTILIZATION  default 0.92
#   VLLM_MAX_NUM_SEQS            unset = vLLM default; set lower (e.g. 64) to reduce concurrent KV pressure
#   VLLM_ENFORCE_EAGER           set to 1 to disable CUDA graphs and free ~1–3 GiB GPU
#   VLLM_MAX_MODEL_LEN           default 4096
#
# Example (single category):
#   CUDA_VISIBLE_DEVICES=5 DATA49_CATEGORY=number_theory_4_9 ./run_goedel_upstream_pass32_data49.sh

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
GOEDEL_ROOT="${GOEDEL_ROOT:-/export/jyuan98/Goedel-Prover}"
EXPORT_JSONL="${BENCH_ROOT}/scripts/models/deepseek_local/export_deepseek_rmaxts_jsonl.py"

RUN_ALL="${RUN_ALL_DATA49:-0}"
RUN_ALL_POOLED="${RUN_ALL_DATA49_POOLED:-0}"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --all)
      RUN_ALL=1
      shift
      ;;
    --all-pooled)
      RUN_ALL_POOLED=1
      shift
      ;;
    -h | --help)
      sed -n '1,40p' "$0" | tail -n +2
      exit 0
      ;;
    *)
      echo "error: unknown argument: $1 (try --all, --all-pooled, or --help)" >&2
      exit 1
      ;;
  esac
done

if [[ "$RUN_ALL" == "1" && "$RUN_ALL_POOLED" == "1" ]]; then
  echo "error: use only one of --all or --all-pooled" >&2
  exit 1
fi

DATA49_DIR="${DATA49_DIR:-${BENCH_ROOT}/data_4_9}"
DATA49_CATEGORY="${DATA49_CATEGORY:-calculus_4_9}"
DATA49_LIMIT="${DATA49_LIMIT:-0}"

MODEL_PATH="${MODEL_PATH:-Goedel-LM/Goedel-Prover-SFT}"
SPLIT="${SPLIT:-none}"
N="${N:-32}"
GPU="${GPU:-1}"
export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-4}"
CPU="${CPU:-128}"
RESULTS_ROOT="${RESULTS_ROOT:-/export/jyuan98/benchmarkdata_lean4/lean4_benchmark/results/goedel_upstream_pass32}"
RUN_TS="${RESUME_TS:-${RUN_TS:-$(date +%Y-%m-%d_%H-%M-%S)}}"

export HF_HOME="${HF_HOME:-/export/jyuan98/.cache}"
export HUGGINGFACE_HUB_CACHE="${HUGGINGFACE_HUB_CACHE:-/export/jyuan98/.cache/huggingface/hub}"
export TRANSFORMERS_CACHE="${TRANSFORMERS_CACHE:-/export/jyuan98/.cache/transformers}"
export LEAN_WORKSPACE="${LEAN_WORKSPACE:-/export/jyuan98/DeepSeek-Prover-V1.5/mathlib4}"
export LAKE_PATH="${LAKE_PATH:-/export/jyuan98/elan/bin/lake}"

export VLLM_SWAP_SPACE_GB="${VLLM_SWAP_SPACE_GB:-32}"
export VLLM_GPU_MEMORY_UTILIZATION="${VLLM_GPU_MEMORY_UTILIZATION:-0.92}"

GOEDEL_MODEL_VARIANTS=(
  "Goedel-LM/Goedel-Prover-SFT"
  "Goedel-LM/Goedel-Prover-DPO"
)
if [[ -n "${GOEDEL_PROVER_MODELS:-}" ]]; then
  IFS=',' read -r -a GOEDEL_MODEL_VARIANTS <<< "$GOEDEL_PROVER_MODELS"
fi

DATA49_ALL_CATEGORIES=(
  abstract_algebra_4_9
  calculus_4_9
  combinatorial_4_9
  complex_analysis_4_9
  fourier_analysis_4_9
  functional_analysis_4_9
  geometry_4_9
  linear_algebra_4_9
  logic_4_9
  number_theory_4_9
  probabilities_4_9
  topology_4_9
)

if [[ ! -d "$GOEDEL_ROOT" ]]; then
  echo "error: GOEDEL_ROOT not found: $GOEDEL_ROOT" >&2
  exit 1
fi
if [[ ! -f "$GOEDEL_ROOT/eval/step1_inference.py" ]]; then
  echo "error: missing upstream eval/step1_inference.py under $GOEDEL_ROOT" >&2
  exit 1
fi
if [[ ! -f "$EXPORT_JSONL" ]]; then
  echo "error: export script not found: $EXPORT_JSONL" >&2
  exit 1
fi
if [[ ! -f "${DATA49_DIR}/prover_problems.jsonl" ]]; then
  echo "error: missing ${DATA49_DIR}/prover_problems.jsonl" >&2
  exit 1
fi
if [[ ! -d "$LEAN_WORKSPACE" ]]; then
  echo "error: LEAN_WORKSPACE not found: $LEAN_WORKSPACE" >&2
  exit 1
fi

run_one_goedel_data49() {
  local MODEL_SLUG="${MODEL_PATH//\//_}"
  local RUN_DIR="${RESULTS_ROOT}/data49/${DATA49_CATEGORY}/${RUN_TS}/${MODEL_SLUG}_pass${N}"
  local EXPORT_DIR="${RUN_DIR}/exported_input"
  local OUTPUT_DIR="${RUN_DIR}/upstream_eval"

  if [[ -n "${RESUME_TS:-}" && ! -d "${RESULTS_ROOT}/data49/${DATA49_CATEGORY}/${RUN_TS}" ]]; then
    echo "error: RESUME_TS directory not found: ${RESULTS_ROOT}/data49/${DATA49_CATEGORY}/${RUN_TS}" >&2
    exit 1
  fi
  mkdir -p "$EXPORT_DIR" "$OUTPUT_DIR"

  local DATASET_JSONL="${EXPORT_DIR}/data49_goedel_schema.jsonl"
  local EXPORT_ARGS=(
    --source prover
    --data-dir "$DATA49_DIR"
    --output "$DATASET_JSONL"
  )
  # Omit --category to include every row in data49 (used for --all-pooled / full-benchmark JSONL).
  if [[ "${GOEDEL_EXPORT_CATEGORY:-1}" == "1" ]]; then
    EXPORT_ARGS+=(--category "$DATA49_CATEGORY")
  fi
  if [[ "$DATA49_LIMIT" != "0" ]]; then
    EXPORT_ARGS+=(--limit "$DATA49_LIMIT")
  fi
  python3 "$EXPORT_JSONL" "${EXPORT_ARGS[@]}"
  echo "Exported rows: $(wc -l <"$DATASET_JSONL") -> $DATASET_JSONL"

  if [[ -s "$OUTPUT_DIR/compilation_summarize.json" ]]; then
    echo "SKIP existing: $OUTPUT_DIR/compilation_summarize.json"
    echo "Done."
    echo "Exported input JSONL: $DATASET_JSONL"
    echo "Summary JSON: $OUTPUT_DIR/compilation_summarize.json"
    return 0
  fi
  echo "RUN missing: Goedel data49 upstream eval"

  echo "=== Goedel upstream | data49:${DATA49_CATEGORY} | pass@${N} ==="
  echo "GOEDEL_ROOT=$GOEDEL_ROOT"
  echo "DATASET_JSONL=$DATASET_JSONL"
  echo "OUTPUT_DIR=$OUTPUT_DIR"
  echo "SPLIT=$SPLIT MODEL_PATH=$MODEL_PATH GPU=$GPU CPU=$CPU CUDA_VISIBLE_DEVICES=$CUDA_VISIBLE_DEVICES"
  echo "LEAN_WORKSPACE=$LEAN_WORKSPACE"

  local RUN_STEP1=1
  local RUN_STEP2=1
  local RUN_STEP3=1
  local STEP1_EXTRA=()

  if [[ -s "$OUTPUT_DIR/code_compilation.json" ]]; then
    RUN_STEP1=0
    RUN_STEP2=0
    echo "SKIP step1-2: $OUTPUT_DIR/code_compilation.json exists (running step3 only)"
  elif [[ -s "$OUTPUT_DIR/to_inference_codes.json" ]]; then
    RUN_STEP1=0
    echo "SKIP step1: $OUTPUT_DIR/to_inference_codes.json exists (running step2-3)"
  else
    if [[ "${GOEDEL_FORCE_STEP1:-0}" == "1" ]]; then
      STEP1_EXTRA+=(--no-resume)
      echo "step1: GOEDEL_FORCE_STEP1=1 — full regeneration (--no-resume)"
    elif [[ -f "$OUTPUT_DIR/full_records.json" ]]; then
      STEP1_EXTRA+=(--resume)
      echo "step1: checkpoint full_records.json found — continuing with --resume"
    fi
  fi

  (
    cd "$GOEDEL_ROOT"
    if [[ "$RUN_STEP1" == "1" ]]; then
      python -m eval.step1_inference \
        --input_path "$DATASET_JSONL" \
        --model_path "$MODEL_PATH" \
        --output_dir "$OUTPUT_DIR" \
        --split "$SPLIT" \
        --n "$N" \
        --gpu "$GPU" \
        "${STEP1_EXTRA[@]}"
    fi
    if [[ "$RUN_STEP2" == "1" ]]; then
      python -m eval.step2_compile \
        --input_path "$OUTPUT_DIR/to_inference_codes.json" \
        --output_path "$OUTPUT_DIR/code_compilation.json" \
        --cpu "$CPU"
    fi
    if [[ "$RUN_STEP3" == "1" ]]; then
      python -m eval.step3_summarize_compile \
        --input_path "$OUTPUT_DIR/code_compilation.json" \
        --output_path "$OUTPUT_DIR/compilation_summarize.json" \
        --field complete
    fi
  )

  echo "Done."
  echo "Exported input JSONL: $DATASET_JSONL"
  echo "Summary JSON: $OUTPUT_DIR/compilation_summarize.json"
}

if [[ "$RUN_ALL_POOLED" == "1" ]]; then
  DATA49_LIMIT="${DATA49_LIMIT:-0}"
  DATA49_CATEGORY="_all_data49"
  export GOEDEL_EXPORT_CATEGORY="${GOEDEL_EXPORT_CATEGORY:-0}"
  echo "=== Goedel upstream pass@${N} | pooled data49 (all categories in one JSONL per model) ==="
  echo "variants: ${GOEDEL_MODEL_VARIANTS[*]}"
  echo "RUN_TS=$RUN_TS"
  for MODEL_PATH in "${GOEDEL_MODEL_VARIANTS[@]}"; do
    echo ""
    echo ">>> MODEL_PATH=$MODEL_PATH (full data49, no per-category split)"
    run_one_goedel_data49
  done
  exit 0
fi

if [[ "$RUN_ALL" == "1" ]]; then
  DATA49_LIMIT="${DATA49_LIMIT:-0}"
  export GOEDEL_EXPORT_CATEGORY="${GOEDEL_EXPORT_CATEGORY:-1}"
  echo "=== Goedel upstream pass@${N} | each data49 category separately | variants: ${GOEDEL_MODEL_VARIANTS[*]} ==="
  echo "RUN_TS=$RUN_TS (shared for this sweep)"
  echo "(Each job only includes that category's problems; e.g. first category abstract_algebra_4_9 has 26 rows.)"
  for MODEL_PATH in "${GOEDEL_MODEL_VARIANTS[@]}"; do
    for DATA49_CATEGORY in "${DATA49_ALL_CATEGORIES[@]}"; do
      echo ""
      echo ">>> MODEL_PATH=$MODEL_PATH DATA49_CATEGORY=$DATA49_CATEGORY"
      run_one_goedel_data49
    done
  done
  exit 0
fi

export GOEDEL_EXPORT_CATEGORY="${GOEDEL_EXPORT_CATEGORY:-1}"
run_one_goedel_data49

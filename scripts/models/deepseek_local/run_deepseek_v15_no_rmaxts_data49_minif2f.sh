#!/usr/bin/env bash
# Compare DeepSeek-Prover-V1.5 Base/SFT/RL using upstream direct launch (Sampling, non-CoT, pass@128) on:
#   1) local data_4_9 (default category: calculus_4_9)
#   2) miniF2F — currently disabled in this script (see commented block at end of loop; uncomment to restore)
#
# Optional env vars:
#   BENCH_ROOT                  benchmark root (default: script parent)
#   DATA49_DIR                  default: $BENCH_ROOT/data_4_9
#   DATA49_CATEGORY             default: calculus_4_9
#   DATA49_LIMIT                default: 20
#   MINIF2F_JSONL               default: /export/jyuan98/InternLM-Math/minif2f/data/minif2f-lean4.7.0.jsonl
#   MINIF2F_SPLIT               default: test
#   MINIF2F_LIMIT               default: 20
#   RESULTS_ROOT                default: $BENCH_ROOT/results/deepseek_v15_no_rmaxts_compare
#   RUN_TS                      optional; default: wall-clock at script start (YYYY-mm-dd_HH-MM-SS).
#                               After each dataset run, results.jsonl is copied to the variant root as:
#                                 data49_<variant>/results__<DATA49_CATEGORY>__<RUN_TS>.jsonl
#                                 minif2f_<split>_<variant>/results__<MINIF2F_SPLIT>__<RUN_TS>.jsonl
#   DEEPSEEK_PROVER_V15_ROOT    default: /export/jyuan98/DeepSeek-Prover-V1.5
#   VARIANTS                    default: "base sft rl"
#   CUDA_VISIBLE_DEVICES        default: 0
#   LAKE_PATH                   default: /export/jyuan98/elan/bin/lake
#   LEAN_WORKSPACE              default: /export/jyuan98/DeepSeek-Prover-V1.5/mathlib4
#
# Example:
#   DATA49_LIMIT=5 MINIF2F_LIMIT=5 ./run_deepseek_v15_no_rmaxts_data49_minif2f.sh
#   DATA49_LIMIT=0 MINIF2F_LIMIT=0 ./run_deepseek_v15_no_rmaxts_data49_minif2f.sh  # full sets

set -euo pipefail

export ELAN_HOME=/export/jyuan98/elan
export PATH=/export/jyuan98/elan/bin:$PATH
export HF_HOME=/export/jyuan98/.cache
export HUGGINGFACE_HUB_CACHE=/export/jyuan98/.cache/huggingface/hub
export TRANSFORMERS_CACHE=/export/jyuan98/.cache/transformers
export XDG_CONFIG_HOME=/export/jyuan98/.config
export CACHE_DIR=/export/jyuan98/.cache/lean_dojo

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BENCH_ROOT="${BENCH_ROOT:-$(cd "${SCRIPT_DIR}/../../.." && pwd)}"
EXPORT_JSONL="${BENCH_ROOT}/scripts/models/deepseek_local/export_deepseek_rmaxts_jsonl.py"
SUMMARIZE="${BENCH_ROOT}/scripts/summarize_results.py"
CONVERT_LOGS="${BENCH_ROOT}/scripts/convert_deepseek_launch_logs_to_results_jsonl.py"

DATA49_DIR="${DATA49_DIR:-${BENCH_ROOT}/data_4_9}"
DATA49_CATEGORY="${DATA49_CATEGORY:-calculus_4_9}"
DATA49_LIMIT="${DATA49_LIMIT:-20}"

MINIF2F_JSONL="${MINIF2F_JSONL:-/export/jyuan98/InternLM-Math/minif2f/data/minif2f-lean4.7.0.jsonl}"
MINIF2F_SPLIT="${MINIF2F_SPLIT:-test}"
MINIF2F_LIMIT="${MINIF2F_LIMIT:-20}"

RESULTS_ROOT="${RESULTS_ROOT:-${BENCH_ROOT}/results/deepseek_v15_no_rmaxts_compare}"
DEEPSEEK_PROVER_V15_ROOT="${DEEPSEEK_PROVER_V15_ROOT:-/export/jyuan98/DeepSeek-Prover-V1.5}"
VARIANTS="${VARIANTS:-base sft rl}"
export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-6}"
export LAKE_PATH="${LAKE_PATH:-/export/jyuan98/elan/bin/lake}"
export LEAN_WORKSPACE="${LEAN_WORKSPACE:-/export/jyuan98/DeepSeek-Prover-V1.5/mathlib4}"
export DEEPSEEK_SAMPLING_SAMPLE_NUM="${DEEPSEEK_SAMPLING_SAMPLE_NUM:-128}"
export DEEPSEEK_SAMPLING_BATCH_SIZE="${DEEPSEEK_SAMPLING_BATCH_SIZE:-32}"
export DEEPSEEK_SAMPLING_SPLIT="${DEEPSEEK_SAMPLING_SPLIT:-all}"
export DEEPSEEK_SAMPLING_DATA_REPEAT="${DEEPSEEK_SAMPLING_DATA_REPEAT:-1}"

if [[ ! -f "$EXPORT_JSONL" ]]; then
  echo "error: export_deepseek_rmaxts_jsonl.py not found at $EXPORT_JSONL" >&2
  exit 1
fi
if [[ ! -f "$SUMMARIZE" ]]; then
  echo "error: summarize_results.py not found at $SUMMARIZE" >&2
  exit 1
fi
if [[ ! -f "$CONVERT_LOGS" ]]; then
  echo "error: convert_deepseek_launch_logs_to_results_jsonl.py not found at $CONVERT_LOGS" >&2
  exit 1
fi
if [[ ! -f "${DATA49_DIR}/prover_problems.jsonl" ]]; then
  echo "error: missing ${DATA49_DIR}/prover_problems.jsonl" >&2
  exit 1
fi
if [[ ! -f "$MINIF2F_JSONL" ]]; then
  echo "error: miniF2F JSONL not found: $MINIF2F_JSONL" >&2
  exit 1
fi
if [[ ! -d "$DEEPSEEK_PROVER_V15_ROOT" ]]; then
  echo "error: DeepSeek-Prover-V1.5 root not found: $DEEPSEEK_PROVER_V15_ROOT" >&2
  exit 1
fi

mkdir -p "$RESULTS_ROOT"
RUN_TS="${RESUME_TS:-${RUN_TS:-$(date +%Y-%m-%d_%H-%M-%S)}}"
if [[ -n "${RESUME_TS:-}" && ! -d "$RESULTS_ROOT" ]]; then
  echo "error: RESULTS_ROOT not found for RESUME_TS: $RESULTS_ROOT" >&2
  exit 1
fi

config_for_variant() {
  local variant="$1"
  case "$variant" in
    base) echo "$BENCH_ROOT/configs/deepseek_rmaxts/sampling_v15_base_noncot_pass128.py" ;;
    sft) echo "$BENCH_ROOT/configs/deepseek_rmaxts/sampling_v15_sft_noncot_pass128.py" ;;
    rl) echo "$BENCH_ROOT/configs/deepseek_rmaxts/sampling_v15_rl_noncot_pass128.py" ;;
    *)
      echo "error: unknown variant '$variant' (expected base|sft|rl)" >&2
      exit 1
      ;;
  esac
}

hf_model_for_variant() {
  local variant="$1"
  case "$variant" in
    base) echo "deepseek-ai/DeepSeek-Prover-V1.5-Base" ;;
    sft) echo "deepseek-ai/DeepSeek-Prover-V1.5-SFT" ;;
    rl) echo "deepseek-ai/DeepSeek-Prover-V1.5-RL" ;;
    *)
      echo "error: unknown variant '$variant' (expected base|sft|rl)" >&2
      exit 1
      ;;
  esac
}

run_upstream_sampling() {
  local variant="$1"
  local label="$2"
  local dataset_jsonl="$3"
  local results_dir="$4"
  local log_dir="$5"
  local config_path
  config_path="$(config_for_variant "$variant")"
  local model_id
  model_id="$(hf_model_for_variant "$variant")"

  echo ""
  echo "=== DeepSeek-V1.5 ${variant} | ${label} (upstream launch) ==="
  export DEEPSEEK_SAMPLING_DATA_JSONL="$dataset_jsonl"
  export DEEPSEEK_SAMPLING_SPLIT="all"

  mkdir -p "$results_dir" "$log_dir"
  (
    cd "$DEEPSEEK_PROVER_V15_ROOT"
    python -m prover.launch --config="$config_path" --log_dir="$log_dir"
    python -m prover.summarize --config="$config_path" --log_dir="$log_dir"
  )

  python3 "$CONVERT_LOGS" \
    --dataset-jsonl "$dataset_jsonl" \
    --log-dir "$log_dir" \
    --results-dir "$results_dir" \
    --k "$DEEPSEEK_SAMPLING_SAMPLE_NUM" \
    --model-id "$model_id" \
    --prompt-style non_cot

  python3 "$SUMMARIZE" "$results_dir/results.jsonl"
}

for variant in $VARIANTS; do
  # data49 run
  DATA49_OUT_ROOT="${RESULTS_ROOT}/data49_${variant}"
  DATA49_RESULTS_DIR="${DATA49_OUT_ROOT}/deepseek_prover_v1_5/${DATA49_CATEGORY}"
  DATA49_JSONL="${DATA49_OUT_ROOT}/upstream_data49_export.jsonl"
  DATA49_LOG_DIR="${DATA49_OUT_ROOT}/upstream_logs"
  DATA49_TS_COPY="${DATA49_OUT_ROOT}/results__${DATA49_CATEGORY}__${RUN_TS}.jsonl"
  if [[ -s "$DATA49_TS_COPY" ]]; then
    echo "SKIP existing: $DATA49_TS_COPY"
  else
    echo "RUN missing: data49 variant=${variant}"
  DATA49_EXPORT_ARGS=(
    --source prover
    --data-dir "$DATA49_DIR"
    --output "$DATA49_JSONL"
    --category "$DATA49_CATEGORY"
  )
  if [[ "$DATA49_LIMIT" != "0" ]]; then
    DATA49_EXPORT_ARGS+=(--limit "$DATA49_LIMIT")
  fi
  python3 "$EXPORT_JSONL" "${DATA49_EXPORT_ARGS[@]}"
  run_upstream_sampling "$variant" "data49" "$DATA49_JSONL" "$DATA49_RESULTS_DIR" "$DATA49_LOG_DIR"
  cp -f "$DATA49_RESULTS_DIR/results.jsonl" "$DATA49_TS_COPY"
  fi

  # miniF2F run — disabled (data49 only). Uncomment the block below to run miniF2F again.
  # MINIF2F_OUT_ROOT="${RESULTS_ROOT}/minif2f_${MINIF2F_SPLIT}_${variant}"
  # MINIF2F_RESULTS_DIR="${MINIF2F_OUT_ROOT}/deepseek_prover_v1_5"
  # MINIF2F_JSONL_EXPORT="${MINIF2F_OUT_ROOT}/upstream_minif2f_export.jsonl"
  # MINIF2F_LOG_DIR="${MINIF2F_OUT_ROOT}/upstream_logs"
  # MINIF2F_TS_COPY="${MINIF2F_OUT_ROOT}/results__${MINIF2F_SPLIT}__${RUN_TS}.jsonl"
  # if [[ -s "$MINIF2F_TS_COPY" ]]; then
  #   echo "SKIP existing: $MINIF2F_TS_COPY"
  #   continue
  # fi
  # echo "RUN missing: minif2f variant=${variant}"
  # MINIF2F_EXPORT_ARGS=(
  #   --source minif2f
  #   --minif2f-jsonl "$MINIF2F_JSONL"
  #   --split "$MINIF2F_SPLIT"
  #   --output "$MINIF2F_JSONL_EXPORT"
  # )
  # if [[ "$MINIF2F_LIMIT" != "0" ]]; then
  #   MINIF2F_EXPORT_ARGS+=(--limit "$MINIF2F_LIMIT")
  # fi
  # python3 "$EXPORT_JSONL" "${MINIF2F_EXPORT_ARGS[@]}"
  # run_upstream_sampling "$variant" "minif2f_${MINIF2F_SPLIT}" "$MINIF2F_JSONL_EXPORT" "$MINIF2F_RESULTS_DIR" "$MINIF2F_LOG_DIR"
  # cp -f "$MINIF2F_RESULTS_DIR/results.jsonl" "$MINIF2F_TS_COPY"
done

echo ""
echo "Done (direct upstream launch). Results root: $RESULTS_ROOT"
echo "Timestamped JSONL copies (RUN_TS=$RUN_TS): results__<category>__${RUN_TS}.jsonl under each data49_* dir. (miniF2F disabled in script)"

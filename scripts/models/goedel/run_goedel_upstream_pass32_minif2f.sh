#!/usr/bin/env bash
# Run Goedel-Prover upstream eval pipeline on miniF2F with pass@32.
#
# Optional env vars:
#   GOEDEL_ROOT        default: /export/jyuan98/Goedel-Prover
#   INPUT_PATH         default: $GOEDEL_ROOT/datasets/minif2f.jsonl
#   MINIF2F_LIMIT      default: 0 (0 means full set)
#   MODEL_PATH         default: Goedel-LM/Goedel-Prover-SFT
#   SPLIT              default: test
#   N                  default: 32
#   GPU                default: 1
#   CUDA_VISIBLE_DEVICES default: 5
#   CPU                default: 128
#   RESULTS_ROOT       default: /export/jyuan98/benchmarkdata_lean4/lean4_benchmark/results/goedel_upstream_pass32
#   RUN_TS             default: current timestamp (YYYY-mm-dd_HH-MM-SS)
#   RESUME_TS          if set, reuse that minif2f/<ts>/ directory (same as RUN_TS)
#   GOEDEL_FORCE_STEP1  set to 1 to ignore full_records.json and re-run all of step1
#   LAKE_PATH          default: /export/jyuan98/elan/bin/lake
#   LEAN_WORKSPACE     default: /export/jyuan98/DeepSeek-Prover-V1.5/mathlib4
#
# Step1 checkpoints: see eval/step1_inference.py (GOEDEL_STEP1_BATCH_SIZE, --resume).
#
# Example:
#   CUDA_VISIBLE_DEVICES=5 ./run_goedel_upstream_pass32_minif2f.sh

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

GOEDEL_ROOT="${GOEDEL_ROOT:-/export/jyuan98/Goedel-Prover}"
INPUT_PATH="${INPUT_PATH:-$GOEDEL_ROOT/datasets/minif2f.jsonl}"
MINIF2F_LIMIT="${MINIF2F_LIMIT:-0}"
MODEL_PATH="${MODEL_PATH:-Goedel-LM/Goedel-Prover-SFT}"
SPLIT="${SPLIT:-test}"
N="${N:-32}"
GPU="${GPU:-1}"
export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-5}"
CPU="${CPU:-128}"
RESULTS_ROOT="${RESULTS_ROOT:-/export/jyuan98/benchmarkdata_lean4/lean4_benchmark/results/goedel_upstream_pass32}"
RUN_TS="${RESUME_TS:-${RUN_TS:-$(date +%Y-%m-%d_%H-%M-%S)}}"

export HF_HOME="${HF_HOME:-/export/jyuan98/.cache}"
export HUGGINGFACE_HUB_CACHE="${HUGGINGFACE_HUB_CACHE:-/export/jyuan98/.cache/huggingface/hub}"
export TRANSFORMERS_CACHE="${TRANSFORMERS_CACHE:-/export/jyuan98/.cache/transformers}"
export LEAN_WORKSPACE="${LEAN_WORKSPACE:-/export/jyuan98/DeepSeek-Prover-V1.5/mathlib4}"
export LAKE_PATH="${LAKE_PATH:-/export/jyuan98/elan/bin/lake}"

if [[ ! -d "$GOEDEL_ROOT" ]]; then
  echo "error: GOEDEL_ROOT not found: $GOEDEL_ROOT" >&2
  exit 1
fi
if [[ ! -f "$GOEDEL_ROOT/eval/step1_inference.py" ]]; then
  echo "error: missing upstream eval/step1_inference.py under $GOEDEL_ROOT" >&2
  exit 1
fi
if [[ ! -f "$INPUT_PATH" ]]; then
  echo "error: miniF2F JSONL not found: $INPUT_PATH" >&2
  exit 1
fi
if [[ ! -d "$LEAN_WORKSPACE" ]]; then
  echo "error: LEAN_WORKSPACE not found: $LEAN_WORKSPACE" >&2
  exit 1
fi

OUTPUT_DIR="${RESULTS_ROOT}/minif2f/${RUN_TS}/goedel_prover_sft_pass${N}"
if [[ -n "${RESUME_TS:-}" && ! -d "${RESULTS_ROOT}/minif2f/${RUN_TS}" ]]; then
  echo "error: RESUME_TS directory not found: ${RESULTS_ROOT}/minif2f/${RUN_TS}" >&2
  exit 1
fi
mkdir -p "$OUTPUT_DIR"

EFFECTIVE_INPUT_PATH="$INPUT_PATH"
if [[ "$MINIF2F_LIMIT" != "0" ]]; then
  LIMITED_INPUT_PATH="${OUTPUT_DIR}/minif2f_limited.jsonl"
  python3 - "$INPUT_PATH" "$LIMITED_INPUT_PATH" "$SPLIT" "$MINIF2F_LIMIT" <<'PY'
import json
import sys

src, dst, split, limit = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
kept = 0
with open(src, "r", encoding="utf-8") as fin, open(dst, "w", encoding="utf-8") as fout:
    for line in fin:
        if not line.strip():
            continue
        row = json.loads(line)
        if split != "none" and str(row.get("split")) != split:
            continue
        fout.write(json.dumps(row, ensure_ascii=False) + "\n")
        kept += 1
        if kept >= limit:
            break
print(f"Wrote {kept} rows to {dst}")
PY
  EFFECTIVE_INPUT_PATH="$LIMITED_INPUT_PATH"
fi

if [[ -s "$OUTPUT_DIR/compilation_summarize.json" ]]; then
  echo "SKIP existing: $OUTPUT_DIR/compilation_summarize.json"
  echo "Done."
  echo "Summary JSON: $OUTPUT_DIR/compilation_summarize.json"
  exit 0
fi
echo "RUN missing: Goedel minif2f upstream eval"

echo "=== Goedel upstream | miniF2F | pass@${N} ==="
echo "GOEDEL_ROOT=$GOEDEL_ROOT"
echo "INPUT_PATH=$INPUT_PATH"
echo "EFFECTIVE_INPUT_PATH=$EFFECTIVE_INPUT_PATH"
echo "OUTPUT_DIR=$OUTPUT_DIR"
echo "SPLIT=$SPLIT MODEL_PATH=$MODEL_PATH GPU=$GPU CPU=$CPU CUDA_VISIBLE_DEVICES=$CUDA_VISIBLE_DEVICES"
echo "LEAN_WORKSPACE=$LEAN_WORKSPACE"
echo "MINIF2F_LIMIT=$MINIF2F_LIMIT"

RUN_STEP1=1
RUN_STEP2=1
RUN_STEP3=1
STEP1_EXTRA=()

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
      --input_path "$EFFECTIVE_INPUT_PATH" \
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
echo "Summary JSON: $OUTPUT_DIR/compilation_summarize.json"

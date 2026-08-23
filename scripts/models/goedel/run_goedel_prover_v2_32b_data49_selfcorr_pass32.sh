#!/usr/bin/env bash
# Goedel-Prover-V2-32B on local data_4_9: pass@32 (round 0) + self-correction (rounds 1–2).
#
# Uses upstream Goedel-Prover-V2 src/inference.py, compile.py, summarize.py (same as scripts/pipeline.sh).
# Lean verification honors LAKE_PATH and LEAN_WORKSPACE (patched repl_scheduler.py).
#
# Prerequisites:
#   conda env goedelv2 (see Goedel-Prover-V2/goedelv2.yml)
#   export HF_TOKEN or HUGGING_FACE_HUB_TOKEN for the model
#
# Usage:
#   export HF_TOKEN=...
#   export CUDA_VISIBLE_DEVICES=0,1,2,3
#   export GPUS=4
#   ./run_goedel_prover_v2_32b_data49_selfcorr_pass32.sh
#
# Optional env:
#   GOEDEL_V2_ROOT     default /export/jyuan98/Goedel-Prover-V2
#   BENCH_ROOT         default: parent of this script
#   DATA49_DIR         default: $BENCH_ROOT/data_4_9
#   CONDA_ENV          default: goedelv2
#   ENV_FILE           default: $BENCH_ROOT/.env (auto-loaded if present)
#   RESULTS_PARENT     default: $BENCH_ROOT/results/goedel_prover_v2_32b_data49
#   RUN_TS             default: YYYY-mm-dd_HH-MM-SS
#   RESUME_TS          reuse existing RUN_TS and resume from that timestamp
#   RESUME_MODE        default 0, auto-forced to 1 when RESUME_TS is set
#   LIMIT              if set, cap exported JSONL rows (smoke test)
#   SKIP_IF_DONE       default 0; set to 1 to skip a dataset if summary_round_${MAX_CORRECTION_ROUNDS}/meta_summarize.json exists
#   DATASET_MODE       default full_problems
#                      choices: full_problems | prover_problems | combined_prover_problems | all
#   MODEL_PATH         default Goedel-LM/Goedel-Prover-V2-32B
#   NUM_SAMPLES_INITIAL default 32 (pass@32)
#   NUM_SAMPLES_CORRECTION default 2
#   MAX_CORRECTION_ROUNDS default 2  (runs rounds 0..2 = initial + 2 correction rounds)
#   INFERENCE_CHUNKS   default 128 (smaller chunks => more frequent checkpoint files)
#   GPUS               default 4 (vLLM tensor_parallel_size)
#   CPUS               default 32
#   MAX_MODEL_LEN      default 40960
#   TEMPERATURE        default 1.0
#   CUDA_VISIBLE_DEVICES default: 0,1,2,3
#   GPUS               default: number of ids in CUDA_VISIBLE_DEVICES
#
# Same Lean paths as run_deepseek_r1_distill_lean4_data49_minif2f.sh (lines 39–42):
#   ELAN_HOME, LAKE_PATH, LEAN_WORKSPACE, PATH

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BENCH_ROOT="${BENCH_ROOT:-$(cd "${SCRIPT_DIR}/../../.." && pwd)}"
GOEDEL_V2_ROOT="${GOEDEL_V2_ROOT:-/export/jyuan98/Goedel-Prover-V2}"
DATA49_DIR="${DATA49_DIR:-${BENCH_ROOT}/data_4_9}"
CONDA_ENV="${CONDA_ENV:-goedelv2}"
ENV_FILE="${ENV_FILE:-${BENCH_ROOT}/.env}"
EXPORTER="${SCRIPT_DIR}/export_goedel_prover_v2_jsonl.py"

export ELAN_HOME="${ELAN_HOME:-/export/jyuan98/elan}"
export LAKE_PATH="${LAKE_PATH:-/export/jyuan98/elan/bin/lake}"
export LEAN_WORKSPACE="${LEAN_WORKSPACE:-/export/jyuan98/DeepSeek-Prover-V1.5/mathlib4}"
export PATH="${ELAN_HOME}/bin:${PATH}"
export HF_HOME="${HF_HOME:-/export/jyuan98/.cache}"
export HUGGINGFACE_HUB_CACHE="${HUGGINGFACE_HUB_CACHE:-/export/jyuan98/.cache/huggingface/hub}"
export TRANSFORMERS_CACHE="${TRANSFORMERS_CACHE:-/export/jyuan98/.cache/transformers}"
# PyTorch/torch.compile + Triton default to ~/.cache on AFS; keep compile caches on /export.
export XDG_CACHE_HOME="${XDG_CACHE_HOME:-/export/jyuan98/.cache}"
export TORCHINDUCTOR_CACHE_DIR="${TORCHINDUCTOR_CACHE_DIR:-/export/jyuan98/.cache/torch/inductor}"
export TRITON_CACHE_DIR="${TRITON_CACHE_DIR:-/export/jyuan98/.cache/triton}"
export XDG_CONFIG_HOME="${XDG_CONFIG_HOME:-/export/jyuan98/.config}"

RESULTS_PARENT="${RESULTS_PARENT:-${BENCH_ROOT}/results/goedel_prover_v2_32b_data49}"
RUN_TS="${RESUME_TS:-${RUN_TS:-$(date +%Y-%m-%d_%H-%M-%S)}}"

MODEL_PATH="${MODEL_PATH:-Goedel-LM/Goedel-Prover-V2-32B}"
INFERENCE_HANDLER="${INFERENCE_HANDLER:-dpskcot}"
NUM_SAMPLES_INITIAL="${NUM_SAMPLES_INITIAL:-32}"
NUM_SAMPLES_CORRECTION="${NUM_SAMPLES_CORRECTION:-2}"
MAX_CORRECTION_ROUNDS="${MAX_CORRECTION_ROUNDS:-2}"
INFERENCE_CHUNKS="${INFERENCE_CHUNKS:-128}"
CPUS="${CPUS:-32}"
MAX_MODEL_LEN="${MAX_MODEL_LEN:-40960}"
TEMPERATURE="${TEMPERATURE:-1.0}"
SKIP_IF_DONE="${SKIP_IF_DONE:-0}"
DATASET_MODE="${DATASET_MODE:-full_problems}"
LIMIT="${LIMIT:-}"
RESUME_MODE="${RESUME_MODE:-0}"

if [[ -n "${RESUME_TS:-}" ]]; then
  RESUME_MODE=1
fi

CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-4,5,6,7}"
export CUDA_VISIBLE_DEVICES

if [[ -n "${GPUS:-}" ]]; then
  GPUS="${GPUS}"
else
  IFS=',' read -r -a _cuda_ids <<< "${CUDA_VISIBLE_DEVICES}"
  GPUS="${#_cuda_ids[@]}"
fi

if [[ -f "$ENV_FILE" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "$ENV_FILE"
  set +a
fi

if [[ -z "${HF_TOKEN:-}" && -n "${HUGGINGFACE_HUB_TOKEN:-}" ]]; then
  export HF_TOKEN="${HUGGINGFACE_HUB_TOKEN}"
fi
if [[ -z "${HF_TOKEN:-}" && -n "${HUGGING_FACE_HUB_TOKEN:-}" ]]; then
  export HF_TOKEN="${HUGGING_FACE_HUB_TOKEN}"
fi
if [[ -z "${HF_TOKEN:-}" ]]; then
  echo "error: set HF_TOKEN or HUGGING_FACE_HUB_TOKEN to download/run the model." >&2
  exit 1
fi

if [[ ! -d "$GOEDEL_V2_ROOT" ]]; then
  echo "error: GOEDEL_V2_ROOT not found: $GOEDEL_V2_ROOT" >&2
  exit 1
fi
if [[ ! -f "$GOEDEL_V2_ROOT/src/inference.py" ]]; then
  echo "error: missing $GOEDEL_V2_ROOT/src/inference.py" >&2
  exit 1
fi
if [[ ! -f "$EXPORTER" ]]; then
  echo "error: exporter not found: $EXPORTER" >&2
  exit 1
fi
if [[ ! -d "$LEAN_WORKSPACE" ]]; then
  echo "error: LEAN_WORKSPACE not found: $LEAN_WORKSPACE" >&2
  exit 1
fi
if [[ -n "${RESUME_TS:-}" && ! -d "${RESULTS_PARENT}/${RUN_TS}" ]]; then
  echo "error: RESUME_TS set but directory missing: ${RESULTS_PARENT}/${RUN_TS}" >&2
  exit 1
fi

# --- conda ---
if ! command -v conda >/dev/null 2>&1; then
  echo "error: conda not found; load conda before running this script." >&2
  exit 1
fi
eval "$(conda shell.bash hook 2>/dev/null)" || {
  # shellcheck disable=SC1090
  source "$(conda info --base)/etc/profile.d/conda.sh"
}
conda activate "$CONDA_ENV"

_run_goedel_pipeline() {
  local DATA_PATH="$1"
  local BASE_OUTPUT_DIR="$2"

  mkdir -p "$BASE_OUTPUT_DIR"
  echo "Outputs: $BASE_OUTPUT_DIR"

  local round
  for round in $(seq 0 "$MAX_CORRECTION_ROUNDS"); do
    local SUFFIX=""
    if [[ "$round" -gt 0 ]]; then
      SUFFIX="_corr${round}"
    fi
    local INFERENCE_OUTPUT_FILE="${BASE_OUTPUT_DIR}/to_inference_codes${SUFFIX}.json"
    local COMPILE_OUTPUT_FILE="${BASE_OUTPUT_DIR}/code_compilation_repl${SUFFIX}.json"
    local FULL_RECORDS_FILE="${BASE_OUTPUT_DIR}/full_records${SUFFIX}.json"
    local SUMMARY_OUTPUT_DIR="${BASE_OUTPUT_DIR}/summary_round_${round}"
    local ROUND_DONE="${SUMMARY_OUTPUT_DIR}/meta_summarize.json"

    if [[ "$RESUME_MODE" == "1" && -s "$ROUND_DONE" ]]; then
      echo "--- [resume] Skip round ${round}; found ${ROUND_DONE}"
      continue
    fi

    echo ""
    echo "===================================================="
    echo "===============   Starting Round ${round}   ==============="
    echo "===================================================="

    local INPUT_ARG="" PREV_RUN_ARG="" NUM_SAMPLES
    if [[ "$round" -eq 0 ]]; then
      INPUT_ARG=(--input_path "$DATA_PATH")
      PREV_RUN_ARG=()
      NUM_SAMPLES=$NUM_SAMPLES_INITIAL
    else
      INPUT_ARG=()
      PREV_RUN_ARG=(--previous_run_output_dir "$BASE_OUTPUT_DIR")
      NUM_SAMPLES=$NUM_SAMPLES_CORRECTION
    fi

    if [[ "$RESUME_MODE" == "1" && -s "$INFERENCE_OUTPUT_FILE" ]]; then
      echo "--- [resume] Skip inference round ${round}; found ${INFERENCE_OUTPUT_FILE}"
    else
      echo "--- [1/3] Inference round ${round} ---"
      (
        cd "$GOEDEL_V2_ROOT"
        python src/inference.py \
          --model_path "$MODEL_PATH" \
          --output_dir "$BASE_OUTPUT_DIR" \
          --n "$NUM_SAMPLES" \
          --gpu "$GPUS" \
          --trunck "$INFERENCE_CHUNKS" \
          --inference_handler "$INFERENCE_HANDLER" \
          --correction_round "$round" \
          --max_model_len "$MAX_MODEL_LEN" \
          --temp "$TEMPERATURE" \
          "${INPUT_ARG[@]}" \
          "${PREV_RUN_ARG[@]}"
      )
    fi

    if [[ ! -f "$INFERENCE_OUTPUT_FILE" ]]; then
      echo "error: missing $INFERENCE_OUTPUT_FILE" >&2
      exit 1
    fi

    if [[ "$RESUME_MODE" == "1" && -s "$COMPILE_OUTPUT_FILE" ]]; then
      echo "--- [resume] Skip compilation round ${round}; found ${COMPILE_OUTPUT_FILE}"
    else
      echo "--- [2/3] Compilation round ${round} ---"
      (
        cd "$GOEDEL_V2_ROOT"
        python src/compile.py \
          --input_path "$INFERENCE_OUTPUT_FILE" \
          --output_path "$COMPILE_OUTPUT_FILE" \
          --cpu "$CPUS"
      )
    fi

    echo "--- [3/3] Summarize round ${round} ---"
    mkdir -p "$SUMMARY_OUTPUT_DIR"
    if [[ "$RESUME_MODE" == "1" && -s "$ROUND_DONE" ]]; then
      echo "--- [resume] Skip summarize round ${round}; found ${ROUND_DONE}"
    else
      (
        cd "$GOEDEL_V2_ROOT"
        python src/summarize.py \
          --input_path "$COMPILE_OUTPUT_FILE" \
          --full_record_path "$FULL_RECORDS_FILE" \
          --output_dir "$SUMMARY_OUTPUT_DIR"
      )
    fi
    echo "Summary: $SUMMARY_OUTPUT_DIR"
  done

  echo ""
  echo "Pipeline done: $BASE_OUTPUT_DIR"
}

_write_union_summary() {
  local RUN_DIR="$1"
  local INPUT_JSONL="$2"
  local OUT_PATH="${RUN_DIR}/pass_at_k_union_summary.json"
  python3 - "$RUN_DIR" "$INPUT_JSONL" "$MAX_CORRECTION_ROUNDS" "$OUT_PATH" <<'PY'
import json
import os
import sys

run_dir, input_jsonl, max_round_raw, out_path = sys.argv[1:5]
max_round = int(max_round_raw)

def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)

def is_correct(row):
    cr = row.get("compilation_result") or {}
    if not cr.get("complete"):
        return False
    code = row.get("code") or ""
    return ("apply?" not in code) and ("exact?" not in code)

solved = set()
found_any = False
for r in range(0, max_round + 1):
    suf = "" if r == 0 else f"_corr{r}"
    comp_path = os.path.join(run_dir, f"code_compilation_repl{suf}.json")
    rec_path = os.path.join(run_dir, f"full_records{suf}.json")
    if not os.path.isfile(comp_path):
        continue
    found_any = True
    comp_rows = load_json(comp_path)
    rec_rows = load_json(rec_path) if os.path.isfile(rec_path) else []
    id_to_origin = {}
    for rr in rec_rows:
        pid = rr.get("problem_id")
        oid = rr.get("origin_problem_id")
        if pid is not None and oid is not None:
            id_to_origin[str(pid)] = str(oid)
    for row in comp_rows:
        if not isinstance(row, dict):
            continue
        name = row.get("name")
        if name is None or not is_correct(row):
            continue
        oid = id_to_origin.get(str(name))
        if oid:
            solved.add(oid)

origins_total = set()
if os.path.isfile(input_jsonl):
    with open(input_jsonl, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            oid = obj.get("origin_problem_id")
            if oid is not None:
                origins_total.add(str(oid))
if not origins_total:
    fr0 = os.path.join(run_dir, "full_records.json")
    if os.path.isfile(fr0):
        for rr in load_json(fr0):
            oid = rr.get("origin_problem_id")
            if oid is not None:
                origins_total.add(str(oid))

solved_n = len(solved)
total_n = len(origins_total)
pass_rate = (solved_n / total_n) if total_n else None

report = {
    "run_dir": run_dir,
    "origins_solved_union": solved_n,
    "origins_total": total_n if total_n else None,
    "pass_rate_union": pass_rate,
    "max_correction_rounds": max_round,
    "found_compilation_outputs": found_any,
}

with open(out_path, "w", encoding="utf-8") as f:
    json.dump(report, f, ensure_ascii=False, indent=2)

if total_n:
    print(f"[union-summary] {solved_n}/{total_n} ({100.0 * pass_rate:.2f}%) -> {out_path}", file=sys.stderr)
else:
    print(f"[union-summary] solved={solved_n} total=unknown -> {out_path}", file=sys.stderr)
PY
}

# Each entry: filename:output_label:exporter_format
ALL_DATASETS=(
  "full_problems.jsonl:full_problems:full_problems"
  "prover_problems.jsonl:prover_problems:prover_problems"
  "combined_prover_problems.jsonl:combined_prover_problems:combined_prover"
)

case "$DATASET_MODE" in
  full_problems)
    DATASETS=("${ALL_DATASETS[0]}")
    ;;
  prover_problems)
    DATASETS=("${ALL_DATASETS[1]}")
    ;;
  combined_prover_problems)
    DATASETS=("${ALL_DATASETS[2]}")
    ;;
  all)
    DATASETS=("${ALL_DATASETS[@]}")
    ;;
  *)
    echo "error: invalid DATASET_MODE=$DATASET_MODE" >&2
    echo "       use one of: full_problems | prover_problems | combined_prover_problems | all" >&2
    exit 1
    ;;
esac

echo "GOEDEL_V2_ROOT=$GOEDEL_V2_ROOT"
echo "LAKE_PATH=$LAKE_PATH"
echo "LEAN_WORKSPACE=$LEAN_WORKSPACE"
echo "RESULTS_PARENT=$RESULTS_PARENT RUN_TS=$RUN_TS"
echo "RESUME_MODE=$RESUME_MODE"
echo "DATASET_MODE=$DATASET_MODE"
echo "MODEL_PATH=$MODEL_PATH GPUS=$GPUS CUDA_VISIBLE_DEVICES=$CUDA_VISIBLE_DEVICES"
echo "INFERENCE_CHUNKS=$INFERENCE_CHUNKS"
echo "pass@=${NUM_SAMPLES_INITIAL} MAX_CORRECTION_ROUNDS=$MAX_CORRECTION_ROUNDS"

for entry in "${DATASETS[@]}"; do
  FILE="${entry%%:*}"
  rest="${entry#*:}"
  STEM="${rest%%:*}"
  FMT="${rest##*:}"
  SRC="${DATA49_DIR}/${FILE}"
  if [[ ! -f "$SRC" ]]; then
    echo "warning: skip missing $SRC" >&2
    continue
  fi

  OUT_ROOT="${RESULTS_PARENT}/${RUN_TS}/goedel_v2_32b_${STEM}"
  EXPORTED="${OUT_ROOT}/goedel_v2_input_${STEM}.jsonl"
  mkdir -p "$OUT_ROOT"

  DONE_MARK="${OUT_ROOT}/summary_round_${MAX_CORRECTION_ROUNDS}/meta_summarize.json"
  if [[ -f "$DONE_MARK" && ( "$SKIP_IF_DONE" == "1" || "$RESUME_MODE" == "1" ) ]]; then
    echo "SKIP pipeline: ${DONE_MARK} exists"
    _write_union_summary "$OUT_ROOT" "$EXPORTED"
    continue
  fi

  echo ""
  echo "########### Dataset: $FILE ($STEM) ###########"
  EXP_ARGS=(--input "$SRC" --output "$EXPORTED" --format "$FMT")
  if [[ -n "$LIMIT" ]]; then
    EXP_ARGS+=(--limit "$LIMIT")
  fi
  python3 "$EXPORTER" "${EXP_ARGS[@]}"

  if [[ ! -s "$EXPORTED" ]]; then
    echo "error: exporter produced empty $EXPORTED" >&2
    exit 1
  fi

  _run_goedel_pipeline "$EXPORTED" "$OUT_ROOT"

  echo "--- Union pass@k (all correction rounds) ---"
  _write_union_summary "$OUT_ROOT" "$EXPORTED"
done

echo ""
echo "All dataset runs finished. Root: ${RESULTS_PARENT}/${RUN_TS}"

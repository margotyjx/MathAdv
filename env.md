# Environment Setup (Multi-Env Strategy)

Use separate conda envs to avoid dependency conflicts across prover stacks.

## Recommended env split

- `lean4_common`: data prep, shared Lean4 verifier, GPT/Gemini/Claude API evaluation
- `deepseek_v15_env`: DeepSeek-Prover-V1.5
- `deepseek_v2_env`: DeepSeek-Prover-V2
- `internlm_env`: InternLM-Math
- `llemma_env`: Llemma (or reuse `internlm_env`; same transformers + torch stack)
- `lot_env`: LeanOfThought-Official

## 0) Shared shell variables

Set these in your shell before running benchmarks:

```bash
export LAKE_PATH=/export/jyuan98/elan/bin/lake
export LEAN_WORKSPACE=/export/jyuan98/DeepSeek-Prover-V1.5/mathlib4
export BENCH_ROOT=/export/jyuan98/benchmarkdata_lean4/lean4_benchmark
```

**Benchmark data directories:** `prepare_data.py` defaults read all `extracted_problems*.jsonl` under `benchmarkdata_lean4/Lean4Data_4_9` and write `$BENCH_ROOT/data_4_9/`. Prover and LLM runners default to that same `data_4_9/` folder. For the original monolithic extract (`Lean4Data/extracted_problems.jsonl`), run `prepare_data.py` with `--input` / `--data-dir` pointing at `$BENCH_ROOT/data` (or another directory) and pass matching `--data-dir` to the runners.

## 1) Common env (verifier + LLM APIs)

```bash
conda create -n lean4_common python=3.10 -y
conda activate lean4_common
pip install --upgrade pip
pip install openai anthropic google-generativeai
pip install "typing-extensions>=4.14,<5" "protobuf>=5.26.1,<6" "cffi>=2.0.0"
```

Sanity check:

```bash
python -c "import openai, anthropic, google.generativeai; print('llm api ok')"
```

Use this env for:

```bash
python $BENCH_ROOT/scripts/prepare_data.py
python $BENCH_ROOT/scripts/verify_lean4.py --help
python $BENCH_ROOT/scripts/run_llms.py --help
```

## 2) DeepSeek-Prover-V1.5 env

```bash
conda create -n deepseek_v15_env python=3.10 -y
conda activate deepseek_v15_env
pip install --upgrade pip
pip install torch==2.2.1 torchvision==0.17.1 torchaudio==2.2.1 --index-url https://download.pytorch.org/whl/cu121
pip install vllm==0.4.1 xformers==0.0.25 transformers accelerate sentencepiece
```

Run:

```bash
python $BENCH_ROOT/scripts/run_provers.py --model deepseek_prover_v1_5 --limit 5
```

**miniF2F (optional):** With `InternLM-Math` checked out (e.g. next to `benchmarkdata_lean4`), or `export MINIF2F_LEAN4_JSONL=/path/to/InternLM-Math/minif2f/data/minif2f-lean4.7.0.jsonl`:

```bash
export LAKE_PATH=/export/jyuan98/elan/bin/lake
export LEAN_WORKSPACE=/export/jyuan98/DeepSeek-Prover-V1.5/mathlib4
python $BENCH_ROOT/scripts/models/deepseek_local/run_minif2f_deepseek_v15.py --limit 2
python $BENCH_ROOT/scripts/summarize_results.py $BENCH_ROOT/results/deepseek_prover_v1_5/minif2f/results.jsonl
```

Full benchmark: omit `--limit` (488 problems). Use `--split valid` or `--split test` for one split. Results: `results/deepseek_prover_v1_5/minif2f/`.

### DeepSeek-Prover-V1.5 evaluation modes (single-pass vs paper vs RMaxTS)

| Mode | What it is | Example |
|------|------------|---------|
| **Benchmark default** | `non_cot` prompt (same as upstream `quick_start.py`), optional vLLM micro-batching | `python $BENCH_ROOT/scripts/run_provers.py --model deepseek_prover_v1_5 --limit 5` |
| **Paper-style single-pass** | `cot` prompt + truncate at first `` ``` `` after generation (upstream `post_process_output`) | Add `--deepseek-prompt-style cot --deepseek-paper-post-process` |
| **Throughput** | Larger `--vllm-batch-size` (more prompts per `generate()`; needs more VRAM) | e.g. `--vllm-batch-size 8` |
| **RMaxTS (upstream)** | Full tree search in the official repo; outputs pickles under `log_dir`, not `results.jsonl` | Export JSONL, then run wrapper from the DeepSeek clone (below) |

Changing `non_cot` vs `cot` or enabling paper post-process changes generations; rerun benchmarks for comparable numbers.

**Export JSONL for upstream RMaxTS** (schema matches `DeepSeek-Prover-V1.5/datasets/minif2f.jsonl`):

```bash
# From benchmark tasks (data_4_9/prover_problems.jsonl)
python $BENCH_ROOT/scripts/models/deepseek_local/export_deepseek_rmaxts_jsonl.py --source prover --output /tmp/rmaxts_prover.jsonl --limit 5

# From InternLM miniF2F JSONL
python $BENCH_ROOT/scripts/models/deepseek_local/export_deepseek_rmaxts_jsonl.py --source minif2f \
  --minif2f-jsonl "$MINIF2F_LEAN4_JSONL" --split valid --output /tmp/rmaxts_minif2f.jsonl --limit 5
```

**Run upstream RMaxTS** (after `lake build` in `DeepSeek-Prover-V1.5/mathlib4`):

```bash
export DEEPSEEK_PROVER_V15_ROOT=/export/jyuan98/DeepSeek-Prover-V1.5
export DEEPSEEK_RMAXTS_DATA_JSONL=/tmp/rmaxts_prover.jsonl
# Optional: paper-scale template (heavy): export DEEPSEEK_RMAXTS_CONFIG=$BENCH_ROOT/configs/deepseek_rmaxts/rmaxts_paper_reference.py
$BENCH_ROOT/scripts/models/deepseek_local/run_deepseek_upstream_rmaxts.sh
```

Configs live under `$BENCH_ROOT/configs/deepseek_rmaxts/` (`smoke_rmaxts.py` for small budgets, `rmaxts_paper_reference.py` mirrors upstream `configs/RMaxTS.py`). Summarize with `python -m prover.summarize --config=... --log_dir=...` from `DEEPSEEK_PROVER_V15_ROOT`.

**Smoke all local vLLM modes** (needs GPU + `deepseek_v15_env`):

```bash
bash $BENCH_ROOT/scripts/models/deepseek_local/smoke_deepseek_eval_modes.sh
```

## 3) DeepSeek-Prover-V2 env

```bash
conda create -n deepseek_v2_env python=3.10 -y
conda activate deepseek_v2_env
pip install --upgrade pip
pip install torch==2.2.1 torchvision==0.17.1 torchaudio==2.2.1 --index-url https://download.pytorch.org/whl/cu121
pip install "numpy<2" "transformers>=4.41,<4.48" accelerate sentencepiece
```

Run (prompt + decoding match `deepseek_prover_v1_5`: short “complete the code” instruction, open Lean4 fence without closing it, decode **new tokens only**; optional `--cuda-visible-devices` if a GPU is full):

```bash
python $BENCH_ROOT/scripts/run_provers.py --model deepseek_prover_v2 --model-id deepseek-ai/DeepSeek-Prover-V2-7B --limit 5 --cuda-visible-devices 0
```

Optional generation knobs (defaults match v1.5 vLLM: `temperature=1.0`, `top_p=0.95`, `max_new_tokens=2048`):

```bash
python $BENCH_ROOT/scripts/run_provers.py --model deepseek_prover_v2 --model-id deepseek-ai/DeepSeek-Prover-V2-7B --limit 5 --temperature 1.0 --top-p 0.95 --max-new-tokens 2048
```

Sanity check:

```bash
python -c "import torch, transformers; print('torch', torch.__version__, 'transformers', transformers.__version__)"
```

## 4) InternLM env

```bash
conda create -n internlm_env python=3.10 -y
conda activate internlm_env
pip install --upgrade pip
pip install torch==2.2.1 torchvision==0.17.1 torchaudio==2.2.1 --index-url https://download.pytorch.org/whl/cu121
# numpy<2: PyTorch 2.2.x wheels expect NumPy 1.x; deps may upgrade to NumPy 2 otherwise.
# einops: required by internlm2 dynamic modeling code (trust_remote_code).
pip install "numpy<2" einops transformers accelerate sentencepiece datasets
```

Optional (if required by your InternLM workflow):

```bash
pip install -r /export/jyuan98/InternLM-Math/minif2f/requirements.txt
# minif2f may pull NumPy 2.x — re-pin for torch 2.2.1 compatibility:
pip install "numpy<2"
```

Run (prompt + extraction match `deepseek_prover_v1_5`: open Lean4 fence, strip `sorry`, decode new tokens only; results include `prompts/` and `raw_outputs/`):

```bash
python $BENCH_ROOT/scripts/run_provers.py --model internlm_math --model-id internlm/internlm2-math-plus-7b --limit 5 --cuda-visible-devices 0
```

Optional: `--temperature`, `--top-p`, `--max-new-tokens` (defaults match v1.5-style sampling).

Sanity check:

```bash
python -c "import numpy, torch, einops; print('numpy', numpy.__version__, 'torch', torch.__version__)"
```

### InternLM2-Math-Plus-7B — LeanDojo + vLLM (tactic search, same as InternLM-Math `eval_internLM2-plus_7b.sh`)

This is **not** `run_provers.py --model internlm_math` (that path is whole-proof + `lake exe repl`). For **miniF2F parity** with the released InternLM-Math script, use **vLLM + lean-dojo** and `proofsearch_internLM2-plus.py`.

```bash
pip install vllm lean-dojo
# Strongly recommended (LeanDojo hits GitHub’s API; unauthenticated rate limits cause 403 on /repositories/.../branches):
export GITHUB_ACCESS_TOKEN=ghp_...
```

Checkouts: set `INTERNLM_MATH_ROOT` to `.../InternLM-Math/minif2f` (contains `proofsearch_internLM2-plus.py`).

- **Schema check (miniF2F JSONL):**  
  `python $BENCH_ROOT/scripts/models/internlm/check_minif2f_leandojo_schema.py $INTERNLM_MATH_ROOT/data/minif2f-lean4.7.0.jsonl`
- **Run (single shard, matches eval hyperparameters):**  
  `MODE=minif2f MINIF2F_JSONL=$INTERNLM_MATH_ROOT/data/minif2f-lean4.7.0.jsonl $BENCH_ROOT/scripts/models/internlm/run_internlm_plus_proofsearch.sh`  
  Override `CUDA_VISIBLE_DEVICES`, `SHARD`, `NUM_SHARDS`, `MAX_ITERS`, `NUM_SAMPLES`, `TIMEOUT` as needed.
- **Merge shard JSON:**  
  `python $BENCH_ROOT/scripts/models/internlm/merge_internlm_plus_shard_json.py /path/to/output_dir --glob 'results__*.json'`
- **Version snapshot:**  
  `python $BENCH_ROOT/scripts/models/internlm/print_internlm_proofsearch_versions.py`

**data_4_9 → LeanDojo (same driver as miniF2F):** materialize theorems, push a git repo, then JSONL:

```bash
python $BENCH_ROOT/scripts/models/internlm/export_data49_leandojo_package.py --category calculus_4_9 --limit 5 \
  --output $BENCH_ROOT/leandojo_data49_package
cd $BENCH_ROOT/leandojo_data49_package && lake update && lake build
# git init, commit, push … then either re-run export with --repo-url / --repo-commit or edit data49_leandojo.jsonl
MODE=data49 DATA49_LEANDOJO_JSONL=$BENCH_ROOT/leandojo_data49_package/data49_leandojo.jsonl \
  $BENCH_ROOT/scripts/models/internlm/run_internlm_plus_proofsearch.sh
```

## 5) Llemma ([math-lm](https://github.com/EleutherAI/math-lm))

[Llemma](https://huggingface.co/EleutherAI/llemma_7b) runs locally with **Hugging Face Transformers** (see upstream [EleutherAI/math-lm](https://github.com/EleutherAI/math-lm)). This benchmark uses:

- **`scripts/run_llms.py`** with `--provider llemma` for **NL** tasks (MC + computational, including original / transformed stems where data exists).
- **`scripts/run_provers.py --model llemma`** for **Lean 4** (same pipeline as `internlm_math`).

### Hardware and system requirements

- **GPU:** NVIDIA GPU with a recent driver; **CUDA 12.x** PyTorch wheels are used below (`cu121`). CPU-only inference is possible but impractical for full runs.
- **VRAM (rough guide, fp16 on one GPU):** plan on **~16 GB** for **Llemma 7B** and **~40+ GB** for **Llemma 34B** (or use a smaller batch / shorter sequences; 34B may need a large consumer card or multi-GPU / different hosting).
- **Disk:** several GB for the HF cache (model weights); set `HF_HOME` if you want the cache on fast scratch storage.

### Python environment

You can reuse **`conda activate internlm_env`** (§4) or create a dedicated env (same stack as InternLM-Math, without `einops` unless you need it elsewhere):

```bash
conda create -n llemma_env python=3.10 -y
conda activate llemma_env
pip install --upgrade pip
pip install torch==2.2.1 torchvision==0.17.1 torchaudio==2.2.1 --index-url https://download.pytorch.org/whl/cu121
pip install "numpy<2" "transformers>=4.41,<5" accelerate sentencepiece safetensors
# transformers 4.5x pins huggingface-hub to <1.0; avoid pip pulling hub 1.x (resolver conflict).
pip install "huggingface-hub>=0.34.0,<1.0"
```

**PyTorch & safetensors:** Recent `transformers` may refuse to load legacy ``.bin`` checkpoints via ``torch.load`` on **torch &lt; 2.6** (CVE-2025-32434). The benchmark requests **`use_safetensors=True`** so Hub models that ship **`.safetensors`** shards load without that path. If load still fails, either upgrade (**`pip install 'torch>=2.6'`** with a matching CUDA wheel) or ensure **`safetensors`** is installed and the model repo includes safetensors files.

**NL tasks that include `computational` / `computational_transformed`** need the vendored `limo_style_grader` dependencies (boxed-answer extraction and symbolic checks):

```bash
pip install regex sympy latex2sympy2 antlr4-python3-runtime word2number
```

Optional: `pip install python-dotenv` so `lean4_benchmark/.env` is loaded by `run_llms.py`.

### Environment variables

| Variable | Purpose |
|----------|---------|
| `BENCH_ROOT` | Path to `lean4_benchmark` (used in commands below). |
| `HF_TOKEN` | Optional; set if Hugging Face requires a token to download the model. |
| `HF_HOME` | Optional; override Hugging Face cache directory. |
| `CUDA_VISIBLE_DEVICES` | Optional; restrict to one GPU (e.g. `0`). |
| `LAKE_PATH` | Required for **Lean 4** verification (`run_provers.py` / `verify_lean4.py`). |
| `LEAN_WORKSPACE` | Required for **Lean 4** verification (mathlib4 project root with `lake exe repl`). |
| `LEAN4_BENCHMARK_HF_DEVICE_MAP` | Optional. Set to `auto` to use Hugging Face `device_map="auto"` (multi-GPU / accelerate). **Default** (unset) uses a **single-GPU** map `{"": 0}`, which avoids long stalls at “Loading checkpoint shards: 0%” on slow **NFS/AFS** cache paths. |
| `LEAN4_BENCHMARK_HF_USE_SAFETENSORS` | Optional. Set to `0` / `false` to disable `use_safetensors=True` when loading models (then you typically need **`torch>=2.6`** to load `.bin` shards). Default is to prefer safetensors (avoids `torch.load` restrictions on older PyTorch). |

### Troubleshooting: “Loading checkpoint shards” stays at 0%

- **Network / home on NFS:** The bar can sit at **0%** for a long time while the **first shard** downloads or streams. Prefer **`HF_HOME`** on **local SSD** (e.g. node `/tmp`, `/scratch`, or `export HF_HOME=/path/to/local/hf_cache`), not a slow network filesystem.
- **Pre-download weights:** After `pip install huggingface_hub`, run e.g. `huggingface-cli download EleutherAI/llemma_7b` so files are cached before `run_llms.py` / `run_provers.py`.
- **`device_map`:** The repo defaults to **single GPU** `{"": 0}` (see `scripts/hf_model_utils.py`). Only use `export LEAN4_BENCHMARK_HF_DEVICE_MAP=auto` if you need accelerate’s **auto** placement (e.g. multi-GPU) and understand it may be slower to start on some systems.
- **Confirm activity:** Watch **`nvidia-smi`**, **`du -sh $HF_HOME`**, or network usage to see download vs a true hang.

### Sanity checks

```bash
python -c "import torch; print('cuda', torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'n/a')"
python -c "import transformers; print('transformers', transformers.__version__)"
```

### Commands (natural language)

Set `BENCH_ROOT` (see §0). Default HF model is **`EleutherAI/llemma_7b`**; override with **`--model EleutherAI/llemma_34b`**.

**Full NL suite** (MC + `mc_original` / `mc_transformed` / `mc_computational` variants, plus computational + computational_transformed — no `run_llms` Lean task):

```bash
export BENCH_ROOT=/export/jyuan98/benchmarkdata_lean4/lean4_benchmark
conda activate llemma_env   # or internlm_env

python $BENCH_ROOT/scripts/run_llms.py --provider llemma --task nl_suite --limit 50
```

**Individual NL tasks:**

```bash
# MC only (includes mc_results.jsonl + mc_original / mc_transformed / mc_computational JSONLs)
python $BENCH_ROOT/scripts/run_llms.py --provider llemma --task mc --limit 5

# Computational (original stems) and transformed computational — run separately or use nl_suite above
python $BENCH_ROOT/scripts/run_llms.py --provider llemma --task computational --limit 5
python $BENCH_ROOT/scripts/run_llms.py --provider llemma --task computational_transformed --limit 5
```

Results directory: **`$BENCH_ROOT/results/llm/llemma_EleutherAI_llemma_7b/`** (provider + sanitized `--model`, with `/` → `_` in the HF id).

### Commands (Lean 4 prover track)

Same verifier as other HF causal provers; outputs under **`$BENCH_ROOT/results/llemma_<sanitized_hf_id>/`**. The HF org/name slash becomes `__` in the folder name (e.g. `llemma_EleutherAI__llemma_7b`).

```bash
export BENCH_ROOT=/export/jyuan98/benchmarkdata_lean4/lean4_benchmark
export LAKE_PATH=/export/jyuan98/elan/bin/lake
export LEAN_WORKSPACE=/export/jyuan98/DeepSeek-Prover-V1.5/mathlib4
conda activate llemma_env

python $BENCH_ROOT/scripts/run_provers.py \
  --model llemma \
  --model-id EleutherAI/llemma_7b \
  --limit 5 \
  --cuda-visible-devices 0 \
  --lake-path "$LAKE_PATH" \
  --lean-workspace "$LEAN_WORKSPACE"
```

Optional generation knobs (defaults align with other `run_provers` HF models): `--temperature`, `--top-p`, `--max-new-tokens`. Full benchmark: drop `--limit`.

**Summarize Lean results:**

```bash
python $BENCH_ROOT/scripts/summarize_results.py \
  $BENCH_ROOT/results/llemma_EleutherAI__llemma_7b/results.jsonl
```

## 6) LeanOfThought env

```bash
conda create -n lot_env python=3.10 -y
conda activate lot_env
pip install --upgrade pip
pip install torch==2.2.1 torchvision==0.17.1 torchaudio==2.2.1 --index-url https://download.pytorch.org/whl/cu121
pip install vllm==0.4.1 xformers==0.0.25 transformers accelerate sentencepiece
pip install -r /export/jyuan98/LeanOfThought-Official/requirements.txt
pip install "typing-extensions>=4.14,<5" "protobuf>=5.26.1,<6" "cffi>=2.0.0"
```

Run (results go under `results/lean_of_thought_<HF_model_id>/`, e.g. `results/lean_of_thought_RickyDeSkywalker__LoT-Solver/`). Sampling defaults match `LoT_Prover.run_prover_single_theorem` (`temperature`/`top_p`/`repetition_penalty`/`proof_num`); `--lot-max-tokens` defaults higher than upstream `2048` and quick-start `4096` for LongCoT + `<Output>`. Two-phase LongCoT is on by default.

**LoT-Solver (default HF id if you omit `--model-id`):**

```bash
export PYTHONPATH=/export/jyuan98/LeanOfThought-Official:$PYTHONPATH
python $BENCH_ROOT/scripts/run_provers.py \
  --model lean_of_thought \
  --lean-of-thought-repo /export/jyuan98/LeanOfThought-Official \
  --model-id RickyDeSkywalker/LoT-Solver \
  --lot-max-tokens 16384 \
  --limit 5
```

**LoT-Solver-Godel:**

```bash
export PYTHONPATH=/export/jyuan98/LeanOfThought-Official:$PYTHONPATH
python $BENCH_ROOT/scripts/run_provers.py \
  --model lean_of_thought \
  --lean-of-thought-repo /export/jyuan98/LeanOfThought-Official \
  --model-id RickyDeSkywalker/LoT-Solver-Godel \
  --limit 50
```

**Lean-of-Thought tuning (optional):** `--lot-temperature`, `--lot-top-p` (defaults `0.8`, `LoT_Prover`), `--lot-proof-num` (default `4`, best-of-N with `batch_size=1`; first complete proof wins), `--lot-repetition-penalty` (default `1.0`), `--lot-system-prompt-file` (full replacement system prompt text file), `--no-lot-skip-empty-verify` (always run `lake exe repl` even when extraction left an empty body after `by`; default skips that REPL call). Default `--lot-max-tokens` is `16384` (prompt+output); raise further if `<Output>` is still cut off.

**Summarize results:**

```bash
python $BENCH_ROOT/scripts/summarize_results.py $BENCH_ROOT/results/lean_of_thought_RickyDeSkywalker__LoT-Solver/results.jsonl
python $BENCH_ROOT/scripts/summarize_results.py $BENCH_ROOT/results/lean_of_thought_RickyDeSkywalker__LoT-Solver/results.jsonl --json
```

## 7) Typical run order

1. `conda activate <env>`
2. Ensure `LAKE_PATH` and `LEAN_WORKSPACE` are set.
3. Run one model/task at a time.

## Notes on conflicts

- For `deepseek_prover_v1_5`, `deepseek_prover_v2`, `internlm_math`, and `llemma`, generated text is **truncated at a second top-level `theorem` / `lemma` / `example`** so only one problem’s proof is kept. Use `--no-truncate-extra-decls` to keep the full model output (e.g. for debugging).
- `vllm==0.4.1` and `xformers==0.0.25` require `torch==2.2.1`.
- For `torch==2.2.1`, keep `numpy<2` and `transformers<5` to avoid runtime incompatibilities.
- LLM API stacks may pull conflicting `protobuf` and `typing-extensions`; keep those in `lean4_common`.
- If one env drifts, recreate it instead of patching many package versions.

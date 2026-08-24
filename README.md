# MathAdv

Dataset and evaluation scripts for **"MathAdv: A Diagnostic Benchmark for Advanced Formal Mathematical Reasoning"**.

MathAdv is a benchmark for evaluating advanced mathematical reasoning in both natural language and Lean 4. The repository contains the released JSONL data, Lean verification utilities, task runners for API and local models, model-specific launch scripts, and result summarization tools.

## Repository Layout

```text
.
├── data_4_9/
│   ├── full_problems.jsonl
│   ├── prover_problems.jsonl
│   └── combined_prover_problems.jsonl
├── scripts/
│   ├── run_llms.py
│   ├── run_provers.py
│   ├── verify_lean4.py
│   ├── prepare_data.py
│   ├── summarize_results.py
│   ├── nl_qa_runs/
│   ├── nl_equivalence_runs/
│   ├── computational_pass5_runs/
│   └── models/
│       ├── openai/
│       ├── gemini/
│       ├── deepseek_api/
│       ├── deepseek_local/
│       ├── goedel/
│       ├── internlm/
│       └── lot/
├── configs/
├── env.md
└── requirements.txt
```

The main public artifacts are:

- `data_4_9/`: benchmark data in JSONL format.
- `scripts/run_llms.py`: natural-language and API-model evaluation runner.
- `scripts/run_provers.py`: local formal-prover evaluation runner.
- `scripts/verify_lean4.py`: Lean 4 verifier based on `lake exe repl`.
- `scripts/summarize_results.py`: summary utility for prover-style `results.jsonl` files.
- `scripts/models/`: model-family wrappers and reproducibility commands.

## Setup

Create a Python environment and install the dependencies needed for the tasks you want to run.

```bash
python -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install openai google-generativeai anthropic python-dotenv
pip install regex sympy latex2sympy2 antlr4-python3-runtime word2number
```

For formal Lean 4 verification, install Lean/Lake and provide a Mathlib workspace with `lake exe repl` available. The scripts use these environment variables when set:

```bash
export BENCH_ROOT=/path/to/MathAdv
export LAKE_PATH=/path/to/lake
export LEAN_WORKSPACE=/path/to/mathlib4
```

See `env.md` for separate environment recommendations for local prover stacks such as DeepSeek-Prover, InternLM, Llemma, LeanOfThought, and LeanDojo.

## Running Evaluations

Run commands from the repository root unless otherwise noted.

### Natural-Language Tasks

`scripts/run_llms.py` evaluates multiple-choice, computational, transformed computational, and Lean 4 completion tasks for API or local Hugging Face models.

Multiple-choice:

```bash
python scripts/run_llms.py \
  --provider openai \
  --model gpt-4o \
  --task mc \
  --limit 5
```

Computational pass@5:

```bash
python scripts/run_llms.py \
  --provider openai \
  --model gpt-4o \
  --task computational \
  --computational-pass-k 5 \
  --limit 5
```

Natural-language suite without Lean verification:

```bash
python scripts/run_llms.py \
  --provider openai \
  --model gpt-4o \
  --task nl_suite
```

Supported providers include `openai`, `deepseek`, `gemini`, `claude`, `llemma`, and `huggingface`. API keys can be exported in the shell or placed in a local `.env` file, for example `OPENAI_API_KEY`, `GOOGLE_API_KEY` or `GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, and `DEEPSEEK_API_KEY`.

### Lean 4 Completion With API Models

For API models, `run_llms.py --task lean4` asks the model to replace the final `sorry` and verifies the completed theorem.

```bash
python scripts/run_llms.py \
  --provider openai \
  --model gpt-4o \
  --task lean4 \
  --lean4-pass-k 32 \
  --lean4-resume \
  --lake-path "$LAKE_PATH" \
  --lean-workspace "$LEAN_WORKSPACE" \
  --limit 5
```

### Local Prover Models

`scripts/run_provers.py` reads `data_4_9/prover_problems.jsonl`, runs a local prover model, extracts Lean code, verifies it, and writes prover-style results.

Example smoke run:

```bash
python scripts/run_provers.py \
  --model deepseek_prover_v1_5 \
  --lake-path "$LAKE_PATH" \
  --lean-workspace "$LEAN_WORKSPACE" \
  --limit 5
```

Supported local prover choices are:

- `deepseek_prover_v1_5`
- `deepseek_prover_v2`
- `internlm_math`
- `internlm2_step_prover`
- `llemma`
- `lean_of_thought`

Model-specific wrappers and paper-style launch commands are available in:

- `scripts/models/openai/GPT_RUN_COMMANDS.md`
- `scripts/models/deepseek_api/DEEPSEEK_RUN_COMMANDS.md`
- `scripts/models/gemini/GEMINI_RUN_COMMANDS.md`
- `scripts/models/deepseek_local/`
- `scripts/models/goedel/`
- `scripts/models/internlm/`
- `scripts/models/lot/`

### Category Filtering

Both main runners support category filtering:

```bash
python scripts/run_llms.py --provider openai --task mc --category abstract_algebra_4_9
python scripts/run_provers.py --model deepseek_prover_v1_5 --category abstract_algebra_4_9
```

Multiple categories can be passed by repeating `--category` or using comma-separated values.

## Results

By default, outputs are written under `results/`.

For `run_llms.py`, results are organized as:

```text
results/llm/<provider>_<model>/
├── mc_results.jsonl
├── computational_results.jsonl
├── computational_transformed_results.jsonl
├── lean4_results.jsonl
└── raw_outputs/
```

For `run_provers.py`, results are organized as:

```text
results/<model_name>/
├── results.jsonl
├── prompts/
├── raw_outputs/
└── extracted_for_verification/
```

Summarize prover-style results with:

```bash
python scripts/summarize_results.py results/<model_name>/results.jsonl
python scripts/summarize_results.py results/<model_name>/results.jsonl --json
```

`complete` means the Lean verifier found no errors and no remaining `sorry`. `pass` means the Lean code produced no errors; for theorem proving scores, use `complete` unless reproducing an analysis that explicitly uses a different criterion.

## Citation

If you use this benchmark, please cite the paper:

> MathAdv: A Diagnostic Benchmark for Advanced Formal Mathematical Reasoning

The BibTeX entry will be updated here when the final paper metadata is available.

The `experiments/llm-junk-theorems/` directory contains the junk-theorem study. `run_experiment.py` queries each configured model about whether the Lean snippets compile and what they mean, while `summarize.py` converts the raw responses into the included tables, CSV data, and transcripts.

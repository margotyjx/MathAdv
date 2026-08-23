# OpenAI (GPT): test vs full-run commands

From the benchmark root (`lean4_benchmark/`), all paths below are relative to that directory. Put API keys in `.env` or export them:

- **OpenAI (GPT):** `OPENAI_API_KEY`

For DeepSeek and Gemini equivalents, see `scripts/models/deepseek_api/DEEPSEEK_RUN_COMMANDS.md`.

---

## (a) Testing (smoke / small limits)

| Scheme | OpenAI (GPT) |
|--------|----------------|
| **Lean4 pass@K + interactive smoke** | `./scripts/models/openai/run_gpt_lean4_smoke_one_problem.sh` |
| **Lean4 pass@K** (1 problem) | `LIMIT=1 ./scripts/models/openai/run_gpt_lean4_pass32_data49.sh` |
| **Lean4 interactive** (1 problem) | `LIMIT=1 ./scripts/models/openai/run_gpt_lean4_interactive_data49.sh` |
| **MC (NL QA)** | `TASK_SET=mc LIMIT=1 ./scripts/models/openai/run_gpt_qa_data49.sh` |
| **Computational pass@K** | `LIMIT=1 ./scripts/models/openai/run_gpt_computational_pass5_data49.sh` |
| **NL equivalence** | `LIMIT=1 ./scripts/models/openai/run_gpt_api_nl_equivalence.sh` |

`LIMIT=0` (default) means all problems; any positive `LIMIT` caps the run.

---

## (b) Full run on all Data49 data

Use the same scripts without `LIMIT` (or `LIMIT=0`). Default data is `data_4_9` (`full_problems.jsonl`).

| Scheme | OpenAI (GPT) |
|--------|----------------|
| **Lean4 pass@K** | `./scripts/models/openai/run_gpt_lean4_pass32_data49.sh` |
| **Lean4 interactive** | `./scripts/models/openai/run_gpt_lean4_interactive_data49.sh` |
| **MC** | `TASK_SET=mc ./scripts/models/openai/run_gpt_qa_data49.sh` |
| **Computational pass@K** | `./scripts/models/openai/run_gpt_computational_pass5_data49.sh` |
| **NL equivalence** | `./scripts/models/openai/run_gpt_api_nl_equivalence.sh` |

Optional: `TASK_SET=all` on the QA script runs MC (and any enabled tasks in that script).

---

## OpenAI: `MODEL_NAME` and `PASS_K`

Set both as **environment variables** on the same command line (no positional args):

| Script | Model | K |
|--------|--------|---|
| Lean4 pass@K | `MODEL_NAME` (default `gpt-4o`) | `PASS_K` (default `32`) |
| Computational pass@K | `MODEL_NAME` (default `gpt-4o`) | `PASS_K` (default `5`) |

Examples:

```bash
MODEL_NAME=gpt-4o-mini PASS_K=32 ./scripts/models/openai/run_gpt_lean4_pass32_data49.sh
MODEL_NAME=gpt-4o PASS_K=5 ./scripts/models/openai/run_gpt_computational_pass5_data49.sh
```

**Lean4 interactive** and **MC** use `MODEL_NAME` (interactive also supports `PASS_K` for multi-attempt interactive runs, default `16`). **NL equivalence** uses `MODEL_NAME` (and optional `PROVIDER`, `FAMILY`, `LIMIT`, etc.; see `scripts/nl_equivalence_runs/run_nl_equivalence_common.sh`).

---

## Notes

- Lean4 pass@K runs use `--lean4-resume` in `run_llms.py` so interrupted runs can continue in the same results directory.
- Results for `run_llms.py` tasks are written under `.../llm/openai_<model>/` when using `--provider openai`.

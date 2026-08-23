# DeepSeek and Gemini: test vs full-run commands

From the benchmark root (`lean4_benchmark/`), all paths below are relative to that directory. Put API keys in `.env` or export them:

- **DeepSeek:** `DEEPSEEK_API_KEY`
- **Gemini:** `GOOGLE_API_KEY` or `GEMINI_API_KEY`

---

## (a) Testing (smoke / small limits)

| Scheme | DeepSeek | Gemini |
|--------|----------|--------|
| **Lean4 pass@K + interactive smoke** | `./scripts/models/deepseek_api/run_deepseek_lean4_smoke_one_problem.sh` | `./scripts/models/gemini/run_gemini_lean4_smoke_one_problem.sh` |
| **Lean4 pass@K** (1 problem) | `LIMIT=1 ./scripts/models/deepseek_api/run_deepseek_lean4_pass32_data49.sh` | `LIMIT=1 ./scripts/models/gemini/run_gemini_lean4_passk_data49.sh` |
| **Lean4 interactive** (1 problem) | `LIMIT=1 ./scripts/models/deepseek_api/run_deepseek_lean4_interactive_data49.sh` | `LIMIT=1 ./scripts/models/gemini/run_gemini_lean4_interactive_data49.sh` |
| **MC (NL QA)** | `TASK_SET=mc LIMIT=1 ./scripts/models/deepseek_api/run_deepseek_qa_data49.sh` | `TASK_SET=mc LIMIT=1 ./scripts/models/gemini/run_gemini_qa_data49.sh` |
| **Computational pass@K** | `LIMIT=1 ./scripts/models/deepseek_api/run_deepseek_computational_pass5_data49.sh` | `LIMIT=1 ./scripts/models/gemini/run_gemini_computational_pass5_data49.sh` |
| **NL equivalence** | `LIMIT=1 ./scripts/models/deepseek_api/run_deepseek_api_nl_equivalence.sh` | `LIMIT=1 ./scripts/models/gemini/run_gemini_nl_equivalence.sh` |

`LIMIT=0` (default) means all problems; any positive `LIMIT` caps the run.

---

## (b) Full run on all Data49 data

Use the same scripts without `LIMIT` (or `LIMIT=0`). Default data is `data_4_9` (`full_problems.jsonl`).

| Scheme | DeepSeek | Gemini |
|--------|----------|--------|
| **Lean4 pass@K** | `./scripts/models/deepseek_api/run_deepseek_lean4_pass32_data49.sh` | `./scripts/models/gemini/run_gemini_lean4_passk_data49.sh` |
| **Lean4 interactive** | `./scripts/models/deepseek_api/run_deepseek_lean4_interactive_data49.sh` | `./scripts/models/gemini/run_gemini_lean4_interactive_data49.sh` |
| **MC** | `TASK_SET=mc ./scripts/models/deepseek_api/run_deepseek_qa_data49.sh` | `TASK_SET=mc ./scripts/models/gemini/run_gemini_qa_data49.sh` |
| **Computational pass@K** | `./scripts/models/deepseek_api/run_deepseek_computational_pass5_data49.sh` | `./scripts/models/gemini/run_gemini_computational_pass5_data49.sh` |
| **NL equivalence** | `./scripts/models/deepseek_api/run_deepseek_api_nl_equivalence.sh` | `./scripts/models/gemini/run_gemini_nl_equivalence.sh` |

Optional: `TASK_SET=all` on the QA scripts runs MC (and any enabled tasks in that script).

---

## Gemini: `MODEL_NAME` and `PASS_K`

Set both as **environment variables** on the same command line (no positional args):

| Script | Model | K |
|--------|--------|---|
| Lean4 pass@K | `MODEL_NAME` (default `gemini-1.5-flash`) | `PASS_K` (default `16`) |
| Computational pass@K | `MODEL_NAME` (default `gemini-1.5-flash`) | `PASS_K` (default `5`) |

Examples:

```bash
MODEL_NAME=gemini-2.0-flash PASS_K=32 ./scripts/models/gemini/run_gemini_lean4_passk_data49.sh
MODEL_NAME=gemini-2.0-flash PASS_K=5 ./scripts/models/gemini/run_gemini_computational_pass5_data49.sh
```

**Lean4 interactive** and **MC** only need `MODEL_NAME` (no `PASS_K`). **NL equivalence** uses `MODEL_NAME` (and optional `PROVIDER`, `FAMILY`, `LIMIT`, etc.; see `scripts/nl_equivalence_runs/run_nl_equivalence_common.sh`).

---

## DeepSeek: `MODEL_NAME` and `PASS_K` (for parity)

- **Lean4 pass@K:** `MODEL_NAME` (default `deepseek-chat`), `PASS_K` (default `32`) — `run_deepseek_lean4_pass32_data49.sh`
- **Computational pass@K:** `MODEL_NAME`, `PASS_K` (default `5`) — `run_deepseek_computational_pass5_data49.sh`

Example: `MODEL_NAME=deepseek-chat PASS_K=32 ./scripts/models/deepseek_api/run_deepseek_lean4_pass32_data49.sh`

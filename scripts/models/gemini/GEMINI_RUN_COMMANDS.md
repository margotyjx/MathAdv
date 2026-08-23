# DeepSeek and Gemini: test vs full-run commands

This file: `lean4_benchmark/scripts/models/gemini/GEMINI_RUN_COMMANDS.md` (full path on this machine: `/export/jyuan98/benchmarkdata_lean4/lean4_benchmark/scripts/models/gemini/GEMINI_RUN_COMMANDS.md`).

From the benchmark root (`lean4_benchmark/`), all paths below are relative to that directory. Put API keys in `.env` or export them:

- **Gemini:** `GOOGLE_API_KEY` or `GEMINI_API_KEY`

---

## Setup: repo, Lean workspace, paths

1. **Clone** this benchmark tree (or copy `lean4_benchmark`) so you have `data_4_9/`, `scripts/`, etc.

2. **Clone** the Lean verification workspace used by the scripts (e.g. `DeepSeek-Prover-V1.5`, including the `mathlib4` Lake project inside it). Use the same commit your team pins for reproducible Mathlib/Aesop compatibility.

3. **Build** in the Lake project root (the directory that will be `LEAN_WORKSPACE`):

   ```bash
   cd /path/to/your/DeepSeek-Prover-V1.5/mathlib4   # example
   lake build
   ```

   Confirm `lake exe repl` works from that directory.

4. **Set paths** (override the defaults baked into the shell scripts, which point at `/export/jyuan98/...`). Export before running any Gemini Lean4 script:

   ```bash
   export LAKE_PATH=/path/to/elan/bin/lake    # or ~/.elan/bin/lake
   export LEAN_WORKSPACE=/path/to/your/mathlib4
   ```

   Optional: `export BENCH_ROOT=/path/to/lean4_benchmark` if the scripts are not run from the usual layout.

---

## (a) Testing (smoke / small limits)

| Scheme | Gemini |
|--------|--------|
| **Lean4 pass@K + interactive smoke** | `./scripts/models/gemini/run_gemini_lean4_smoke_one_problem.sh` |
| **Lean4 pass@K** (1 problem) | `LIMIT=1 ./scripts/models/gemini/run_gemini_lean4_passk_data49.sh` |
| **Lean4 interactive** (1 problem) | `LIMIT=1 ./scripts/models/gemini/run_gemini_lean4_interactive_data49.sh` |
| **MC (NL QA)** | `TASK_SET=mc LIMIT=1 ./scripts/models/gemini/run_gemini_qa_data49.sh` |
| **Computational pass@K** | `LIMIT=1 ./scripts/models/gemini/run_gemini_computational_pass5_data49.sh` |
| **NL equivalence** | `LIMIT=1 ./scripts/models/gemini/run_gemini_nl_equivalence.sh` |

`LIMIT=0` (default) means all problems; any positive `LIMIT` caps the run.

---

## (b) Full run on all Data49 data

Use the same scripts without `LIMIT` (or `LIMIT=0`). Default data is `data_4_9` (`full_problems.jsonl`).

| Scheme | Gemini |
|--------|--------|
| **Lean4 pass@K** | `./scripts/models/gemini/run_gemini_lean4_passk_data49.sh` |
| **Lean4 interactive** | `./scripts/models/gemini/run_gemini_lean4_interactive_data49.sh` |
| **MC** | `TASK_SET=mc ./scripts/models/gemini/run_gemini_qa_data49.sh` |
| **Computational pass@K** | `./scripts/models/gemini/run_gemini_computational_pass5_data49.sh` |
| **NL equivalence** | `./scripts/models/gemini/run_gemini_nl_equivalence.sh` |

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
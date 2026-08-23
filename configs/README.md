# Configuration

- **Lean4 verification:** Set `LAKE_PATH` and `LEAN_WORKSPACE` (see main README), or pass `--lake-path` and `--lean-workspace` to scripts.
- **API keys (LLM runner):** Use environment variables only; do not commit keys.
  - OpenAI (GPT): `OPENAI_API_KEY`
  - Google (Gemini): `GOOGLE_API_KEY` or `GEMINI_API_KEY`
  - Anthropic (Claude): `ANTHROPIC_API_KEY`
- **Model overrides:** Use `--model-id` in `run_provers.py` and `--model` in `run_llms.py` to override default model names.

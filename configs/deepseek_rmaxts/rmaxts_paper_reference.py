"""
Reference-scale settings aligned with upstream ``configs/RMaxTS.py``.

Sampler and serving mostly match the paper / released config (``batch_size=512``,
``n_search_procs=256``, ``lean_max_concurrent_requests=64``, etc.). ``sample_num`` defaults to **128**
(pass@128); override with ``DEEPSEEK_RMAXTS_SAMPLE_NUM`` (paper used up to 6400).

**Benchmark JSONL** (e.g. from ``export_deepseek_rmaxts_jsonl.py``) uses ``split: "valid"``. Set
``DEEPSEEK_RMAXTS_SPLIT`` accordingly (default **valid**). Use ``all`` to disable split filtering.

**Repeats:** upstream uses ``data_repeat=16``. Override with ``DEEPSEEK_RMAXTS_DATA_REPEAT`` (default
**16** when unset). Smoke scripts often set ``1`` for short test runs.

Run from **DeepSeek-Prover-V1.5** root::

    export DEEPSEEK_RMAXTS_DATA_JSONL=/abs/path/to/exported.jsonl
    export DEEPSEEK_RMAXTS_SPLIT=valid
    python -m prover.launch \\
        --config=/abs/path/to/lean4_benchmark/configs/deepseek_rmaxts/rmaxts_paper_reference.py \\
        --log_dir=logs/RMaxTS_results

Summarize::

    python -m prover.summarize \\
        --config=/abs/path/to/lean4_benchmark/configs/deepseek_rmaxts/rmaxts_paper_reference.py \\
        --log_dir=logs/RMaxTS_results
"""

import os

from prover.utils import AttrDict
from prover.algorithms import RMaxTS


def _parse_data_split():
    raw = os.environ.get("DEEPSEEK_RMAXTS_SPLIT", "valid").strip().lower()
    if raw in ("", "all"):
        return None
    if "," in raw:
        parts = [p.strip() for p in raw.split(",") if p.strip()]
        return parts if len(parts) > 1 else (parts[0] if parts else None)
    return raw


data_path = os.environ.get("DEEPSEEK_RMAXTS_DATA_JSONL", "datasets/minif2f.jsonl")
data_split = _parse_data_split()
data_repeat = int(os.environ.get("DEEPSEEK_RMAXTS_DATA_REPEAT", "16"))

lean_max_concurrent_requests = 64
# -1 disables RLIMIT_AS in Lean workers; 10 GB is often too small for Mathlib+REPL (root sorry fails).
lean_memory_limit = int(os.environ.get("DEEPSEEK_RMAXTS_LEAN_MEMORY_GB", "-1"))
lean_timeout = 300

batch_size = 512
# Prefer explicit local path in offline mode; fallback keeps upstream default behavior.
model_path = os.environ.get("DEEPSEEK_RMAXTS_MODEL_PATH", "deepseek-ai/DeepSeek-Prover-V1.5-RL")
model_args = AttrDict(
    mode="cot",
    temperature=1,
    max_tokens=2048,
    top_p=0.95,
)

n_search_procs = 256
# pass@K uses K = sample_num (default 128). Override without editing file:
#   export DEEPSEEK_RMAXTS_SAMPLE_NUM=32
# Optional: DEEPSEEK_RMAXTS_CONCURRENT_NUM (defaults to min(sample_num, 32))
_sample_num = int(os.environ.get("DEEPSEEK_RMAXTS_SAMPLE_NUM", "128"))
_concurrent_num = int(
    os.environ.get("DEEPSEEK_RMAXTS_CONCURRENT_NUM", str(min(_sample_num, 32)))
)
sampler = dict(
    algorithm=RMaxTS,
    gamma=0.99,
    sample_num=_sample_num,
    concurrent_num=_concurrent_num,
    tactic_state_comment=True,
    ckpt_interval=10,
    log_interval=4,
)

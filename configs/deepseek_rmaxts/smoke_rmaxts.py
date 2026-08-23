"""
**Lightweight** RMaxTS for single-GPU sanity checks (small ``sample_num``, low parallelism).

For **paper-faithful** RMaxTS (released ``sample_num``, ``batch_size``, ``n_search_procs``, etc.), use
``rmaxts_paper_reference.py`` with ``DEEPSEEK_RMAXTS_SPLIT`` / ``DEEPSEEK_RMAXTS_DATA_REPEAT`` as needed.
Optional middle-ground multi-GPU file: ``rmaxts_4gpu.py``.

Paper: [DeepSeek-Prover-V1.5](https://arxiv.org/abs/2408.08152); upstream ``configs/RMaxTS.py``.

Run from **DeepSeek-Prover-V1.5** root::

    export DEEPSEEK_RMAXTS_DATA_JSONL=/abs/path/to/exported.jsonl
    python -m prover.launch \\
        --config=/path/to/lean4_benchmark/configs/deepseek_rmaxts/smoke_rmaxts.py \\
        --log_dir=logs/smoke_rmaxts
"""

import os

from prover.utils import AttrDict
from prover.algorithms import RMaxTS

data_path = os.environ.get("DEEPSEEK_RMAXTS_DATA_JSONL", "datasets/minif2f.jsonl")
data_split = ["valid"]
data_repeat = 1

lean_max_concurrent_requests = 4
lean_memory_limit = 10
lean_timeout = 300

batch_size = 8
model_path = "deepseek-ai/DeepSeek-Prover-V1.5-RL"
model_args = AttrDict(
    mode="cot",
    temperature=1,
    max_tokens=2048,
    top_p=0.95,
)

n_search_procs = 2
sampler = dict(
    algorithm=RMaxTS,
    gamma=0.99,
    sample_num=32,
    concurrent_num=4,
    tactic_state_comment=True,
    ckpt_interval=16,
    log_interval=4,
)

"""
**Legacy / middle-ground** config (smaller ``n_search_procs``, ``batch_size``, Lean concurrency than
the released paper settings). For **paper-faithful** sampler and cluster-scale parameters, use
``rmaxts_paper_reference.py`` instead.

RMaxTS for **up to 4 GPUs**: ``sample_num=32`` on the algorithm side, parallelism scaled for a small node.

Use with **four visible devices** (e.g. ``export CUDA_VISIBLE_DEVICES=0,1,2,3``). Upstream
``prover.launch`` spawns one vLLM ``GeneratorProcess`` per visible GPU; ``n_search_procs`` should
match or stay close to GPU count so multiple problems can search in parallel.

Aligned with [DeepSeek-Prover-V1.5](https://arxiv.org/abs/2408.08152) / ``configs/RMaxTS.py``:
``sample_num=32``, ``gamma=0.99``, ``concurrent_num=32``, ``ckpt_interval=128``, ``log_interval=32``.

Scaled down from the paper cluster (``batch_size=512``, ``n_search_procs=256``, ``lean_max_concurrent_requests=64``)
so four consumer/datacenter GPUs can keep models resident without OOM.

For **one GPU**, prefer ``smoke_rmaxts.py`` or set ``CUDA_VISIBLE_DEVICES=0`` and lower
``n_search_procs`` / ``batch_size`` in a local copy.

Run from **DeepSeek-Prover-V1.5** root::

    export CUDA_VISIBLE_DEVICES=0,1,2,3
    export DEEPSEEK_RMAXTS_DATA_JSONL=/abs/path/to/exported.jsonl
    python -m prover.launch \\
        --config=/path/to/lean4_benchmark/configs/deepseek_rmaxts/rmaxts_4gpu.py \\
        --log_dir=logs/rmaxts_4gpu
"""

import os

from prover.utils import AttrDict
from prover.algorithms import RMaxTS

data_path = os.environ.get("DEEPSEEK_RMAXTS_DATA_JSONL", "datasets/minif2f.jsonl")
data_split = ["valid"]
data_repeat = 1

# ~8 Lean checks per GPU (paper 64 on a much wider setup)
lean_max_concurrent_requests = 32
lean_memory_limit = 10
lean_timeout = 300

# Micro-batching for vLLM: paper 512 / ~4 ≈ 128; raises throughput vs smoke 8
batch_size = 128
model_path = "deepseek-ai/DeepSeek-Prover-V1.5-RL"
model_args = AttrDict(
    mode="cot",
    temperature=1,
    max_tokens=2048,
    top_p=0.95,
)

# One search process per GPU is a strong default; cap is still min(n_search_procs, num_problems)
n_search_procs = 4
sampler = dict(
    algorithm=RMaxTS,
    gamma=0.99,
    sample_num=32,
    concurrent_num=32,
    tactic_state_comment=True,
    ckpt_interval=128,
    log_interval=32,
)

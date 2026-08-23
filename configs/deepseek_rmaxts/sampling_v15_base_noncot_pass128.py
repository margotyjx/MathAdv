import os

from prover.utils import AttrDict
from prover.algorithms import Sampling

# dataset
data_path = os.environ.get("DEEPSEEK_SAMPLING_DATA_JSONL", "datasets/minif2f.jsonl")
_split = os.environ.get("DEEPSEEK_SAMPLING_SPLIT", "").strip().lower()
if _split in ("", "all"):
    data_split = None
elif "," in _split:
    data_split = [p.strip() for p in _split.split(",") if p.strip()]
else:
    data_split = _split
data_repeat = int(os.environ.get("DEEPSEEK_SAMPLING_DATA_REPEAT", "1"))

# verifier
lean_max_concurrent_requests = int(os.environ.get("DEEPSEEK_SAMPLING_LEAN_MAX_CONCURRENT", "64"))
lean_memory_limit = int(os.environ.get("DEEPSEEK_SAMPLING_LEAN_MEMORY_GB", "10"))
lean_timeout = int(os.environ.get("DEEPSEEK_SAMPLING_LEAN_TIMEOUT", "300"))

# model
batch_size = int(os.environ.get("DEEPSEEK_SAMPLING_BATCH_SIZE", "32"))
model_path = "deepseek-ai/DeepSeek-Prover-V1.5-Base"
model_args = AttrDict(
    mode="non_cot",
    temperature=1,
    max_tokens=2048,
    top_p=0.95,
)

# algorithm
n_search_procs = int(os.environ.get("DEEPSEEK_SAMPLING_N_SEARCH_PROCS", "64"))
sampler = dict(
    algorithm=Sampling,
    sample_num=int(os.environ.get("DEEPSEEK_SAMPLING_SAMPLE_NUM", "128")),
    log_interval=32,
)

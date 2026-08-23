"""
Hugging Face local model loading helpers.

`device_map="auto"` can appear stuck at "Loading checkpoint shards: 0%" on slow network
storage (NFS/AFS) or when accelerate spends a long time inferring placement. For the
common case (single visible GPU), use an explicit map to the first GPU instead.
Override with env: LEAN4_BENCHMARK_HF_DEVICE_MAP=auto

Transformers + PyTorch < 2.6 may refuse to load pickled ``.bin`` shards (CVE-2025-32434).
We default to ``use_safetensors=True`` so weights load via safetensors when the repo provides
them (no ``torch.load`` on pickles). Install ``pip install safetensors`` if missing.
Set ``LEAN4_BENCHMARK_HF_USE_SAFETENSORS=0`` only if you must fall back to ``.bin`` and use
``torch>=2.6`` instead.
"""

from __future__ import annotations

import os
import re
from typing import Any, Dict

# If flash-attn is installed but its extension was built for another PyTorch/CUDA ABI,
# ``import flash_attn`` fails at runtime; transformers still assumes FA2 is available
# and crashes when loading LLaMA. We probe once and patch HF's helpers to fall back.
_FLASH_ATTN_COMPAT_PREPARED = False


def prepare_transformers_flash_attn_compat() -> None:
    """
    Ensure Hugging Face does not import a broken ``flash_attn`` wheel.

    When ``flash_attn`` is on ``PYTHONPATH`` but its CUDA ``.so`` mismatches the
    current ``torch`` build (undefined symbol errors such as ``c10::cuda::SetDevice``),
    transformers would still treat FA2 as available until LLaMA modeling imports it.

    Env:
        LEAN4_BENCHMARK_SKIP_FLASH_ATTN: ``1``/``true``/``yes`` forces SDPA/eager attention
        (skip FA2). ``0``/``false``/``no`` disables this workaround. If unset, import
        ``flash_attn`` once; on any failure, apply the same patches as ``force``.
    """
    global _FLASH_ATTN_COMPAT_PREPARED
    if _FLASH_ATTN_COMPAT_PREPARED:
        return

    env = os.environ.get("LEAN4_BENCHMARK_SKIP_FLASH_ATTN", "").strip().lower()
    if env in ("0", "false", "no"):
        _FLASH_ATTN_COMPAT_PREPARED = True
        return

    force_skip = env in ("1", "true", "yes")
    skip = force_skip
    if not skip:
        try:
            import importlib

            importlib.import_module("flash_attn")
        except BaseException:
            skip = True

    if not skip:
        _FLASH_ATTN_COMPAT_PREPARED = True
        return

    import transformers.utils as tu
    import transformers.utils.import_utils as iu

    def _flash_attn_2_unavailable() -> bool:
        return False

    def _flash_attn_version_unavailable(_library_version: str = "") -> bool:
        return False

    iu.is_flash_attn_2_available = _flash_attn_2_unavailable  # type: ignore[assignment]
    iu.is_flash_attn_greater_or_equal_2_10 = _flash_attn_2_unavailable  # type: ignore[assignment]
    iu.is_flash_attn_greater_or_equal = _flash_attn_version_unavailable  # type: ignore[assignment]
    tu.is_flash_attn_2_available = _flash_attn_2_unavailable  # type: ignore[assignment]
    tu.is_flash_attn_greater_or_equal_2_10 = _flash_attn_2_unavailable  # type: ignore[assignment]
    tu.is_flash_attn_greater_or_equal = _flash_attn_version_unavailable  # type: ignore[assignment]

    _FLASH_ATTN_COMPAT_PREPARED = True


def _transformers_supports_dtype_kw() -> bool:
    """Transformers 4.50+ prefers ``dtype=`` over ``torch_dtype=`` (latter is deprecated)."""
    try:
        import transformers
    except ImportError:
        return False
    m = re.match(r"^(\d+)\.(\d+)", transformers.__version__)
    if not m:
        return False
    major, minor = int(m.group(1)), int(m.group(2))
    return major > 4 or (major == 4 and minor >= 50)


def hf_causal_lm_from_pretrained_kwargs(preferred_dtype: str = "float16") -> Dict[str, Any]:
    """
    Keyword arguments for ``AutoModelForCausalLM.from_pretrained`` for local inference.

    Args:
        preferred_dtype: ``\"float16\"`` (default) or ``\"bfloat16\"`` when CUDA is available.

    Env:
        LEAN4_BENCHMARK_HF_DEVICE_MAP: if set to ``auto``, use Hugging Face ``device_map=\"auto\"``
        (multi-GPU / accelerate). Otherwise use a single-GPU map ``{\"\": 0}`` on CUDA.
        LEAN4_BENCHMARK_HF_USE_SAFETENSORS: if ``0``/``false``, do not set ``use_safetensors=True``
        (then you need ``torch>=2.6`` to load ``.bin`` shards with recent transformers).
        LEAN4_BENCHMARK_SKIP_FLASH_ATTN: see ``prepare_transformers_flash_attn_compat``.
    """
    prepare_transformers_flash_attn_compat()
    import torch

    use_auto = os.environ.get("LEAN4_BENCHMARK_HF_DEVICE_MAP", "").strip().lower() == "auto"
    use_st = os.environ.get("LEAN4_BENCHMARK_HF_USE_SAFETENSORS", "").strip().lower() not in ("0", "false", "no")

    if torch.cuda.is_available():
        if preferred_dtype == "bfloat16":
            dt = torch.bfloat16
        else:
            dt = torch.float16
        if use_auto:
            base = {"device_map": "auto"}
        else:
            # Single GPU: avoid accelerate auto placement (often slow or stuck on NFS cache).
            base = {"device_map": {"": 0}}
    else:
        dt = torch.float32
        base = {"device_map": "cpu"}

    if _transformers_supports_dtype_kw():
        base["dtype"] = dt
    else:
        base["torch_dtype"] = dt

    # Avoid torch.load on pickle weights when torch<2.6 (transformers + CVE-2025-32434 guard).
    if use_st:
        base["use_safetensors"] = True

    return base

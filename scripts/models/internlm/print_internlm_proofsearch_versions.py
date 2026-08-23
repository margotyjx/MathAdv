#!/usr/bin/env python3
"""Print versions for reproducing InternLM Plus proofsearch runs (paste into lab notes)."""
from __future__ import annotations

import os
import subprocess
import sys


def _try(mod: str) -> str:
    try:
        m = __import__(mod)
        return getattr(m, "__version__", "?")
    except Exception as e:
        return f"(import failed: {e})"


def main() -> int:
    print("INTERNLM_PLUS_PROOFSEARCH_VERSION_SNAPSHOT")
    print("python", sys.version.replace("\n", " "))
    for name in ("torch", "transformers", "vllm", "lean_dojo"):
        print(name, _try(name))
    print("CUDA_VISIBLE_DEVICES", os.environ.get("CUDA_VISIBLE_DEVICES", ""))
    try:
        out = subprocess.run(["nvidia-smi", "-L"], capture_output=True, text=True, timeout=5)
        print("nvidia-smi -L:\n", out.stdout.strip())
    except Exception as e:
        print("nvidia-smi", e)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

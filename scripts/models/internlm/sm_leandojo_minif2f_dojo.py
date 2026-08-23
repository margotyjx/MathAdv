#!/usr/bin/env python3
"""Alias for ``smoke_leandojo_minif2f_dojo.py`` (common typo: sm_ vs smoke_)."""
from __future__ import annotations

import os
import runpy

_real = os.path.join(os.path.dirname(os.path.abspath(__file__)), "smoke_leandojo_minif2f_dojo.py")
runpy.run_path(_real, run_name="__main__")

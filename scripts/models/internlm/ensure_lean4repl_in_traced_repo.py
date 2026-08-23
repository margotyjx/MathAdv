#!/usr/bin/env python3
"""Ensure ``Lean4Repl.lean`` exists in a LeanDojo **traced** repo (cache checkout).

``Dojo`` requires ``<traced_repo>/Lean4Repl.lean`` and a ``lean_lib Lean4Repl`` target in
``lakefile.lean`` / ``lakefile.toml``. Older or partial traces omit this; re-tracing the whole
repo also fixes it, but this script is faster.

Usage (``internlm_env`` active)::

  python3 scripts/ensure_lean4repl_in_traced_repo.py /path/to/cached/lean4_9_data

Typical cache layout::

  $CACHE_DIR/margotyjx-lean4_9_data-<commit>/lean4_9_data
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path


def _repl_source() -> Path:
    import lean_dojo

    p = Path(lean_dojo.__file__).resolve().parent / "interaction" / "Lean4Repl.lean"
    if not p.is_file():
        raise FileNotFoundError(f"Lean4Repl.lean not next to lean_dojo: {p}")
    return p


def _append_lean_lib_lean4repl(lakefile: Path) -> None:
    text = lakefile.read_text(encoding="utf-8")
    if "Lean4Repl" in text:
        return
    block = "\n\nlean_lib Lean4Repl {\n\n}\n"
    with lakefile.open("a", encoding="utf-8") as oup:
        oup.write(block)


def _append_lean_lib_toml(lakefile: Path) -> None:
    text = lakefile.read_text(encoding="utf-8")
    if "Lean4Repl" in text:
        return
    with lakefile.open("a", encoding="utf-8") as oup:
        oup.write('\n[[lean_lib]]\nname = "Lean4Repl"\n')


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "traced_repo",
        type=Path,
        help="Root of the traced project (directory containing lakefile.lean or lakefile.toml)",
    )
    args = ap.parse_args()
    root: Path = args.traced_repo.resolve()
    if not root.is_dir():
        print(f"error: not a directory: {root}", file=sys.stderr)
        return 1

    lean = _repl_source()
    dest = root / "Lean4Repl.lean"
    shutil.copyfile(lean, dest)
    print(f"copied {lean} -> {dest}")

    lake_lean = root / "lakefile.lean"
    lake_toml = root / "lakefile.toml"
    if lake_lean.is_file():
        _append_lean_lib_lean4repl(lake_lean)
        print(f"appended lean_lib Lean4Repl to {lake_lean} (if missing)")
    elif lake_toml.is_file():
        _append_lean_lib_toml(lake_toml)
        print(f"appended [[lean_lib]] Lean4Repl to {lake_toml} (if missing)")
    else:
        print(f"error: no lakefile.lean or lakefile.toml under {root}", file=sys.stderr)
        return 1

    print("running: lake build Lean4Repl")
    r = subprocess.run(
        ["lake", "build", "Lean4Repl"],
        cwd=str(root),
        check=False,
    )
    if r.returncode != 0:
        print(
            "warning: lake build Lean4Repl failed; Dojo may still fail until this succeeds.",
            file=sys.stderr,
        )
        return r.returncode
    print("OK: Lean4Repl is ready for Dojo.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

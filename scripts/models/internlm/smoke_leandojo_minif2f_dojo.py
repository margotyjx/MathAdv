#!/usr/bin/env python3
"""Open LeanDojo Dojo for the first N MiniF2F **test** examples (default N=5); print traceback on failure.

Usage (from any cwd, with internlm_env active):
  DEBUG=1 python /path/to/smoke_leandojo_minif2f_dojo.py

  MINIF2F_SMOKE_N=10 DEBUG=1 python ...   # first 10 test rows

Each example uses a fresh ``Dojo`` (new temp dir + Lake build). Expect ~several minutes per
example on a cold tree; five examples can be ~40+ minutes total unless builds are incremental.

Quick check (no lean_dojo import, no GitHub):
  python /path/to/smoke_leandojo_minif2f_dojo.py --preflight-only

After each run, preflight + a short dojo outcome line are written to:
  ``<lean4_benchmark>/results/last_smoke_leandojo_evidence.txt``
  (so tooling can read evidence without pasting terminal output).
  Override with ``SMOKE_LEANDOJO_EVIDENCE_PATH=/abs/path.txt`` if Cursor sees a different tree.
  Each successful write also prints ``SMOKE_EVIDENCE_WROTE_AT_UTC=...`` to **stdout** (easy to spot).

Optional env:
  CONTAINER — LeanDojo runtime: ``docker`` (recommended upstream) or ``native`` (default if unset).
    Stock LeanDojo's native path used to omit ``.lake`` when mirroring the repo into
    ``workspace/<repo>/``, which caused missing Mathlib oleans and ``DojoInitError('EOF')``;
    this environment patches ``NativeContainer`` to copy dot-directories via ``iterdir()``.
    If problems persist, try ``export CONTAINER=docker`` (Docker must be running).
  MINIF2F_JSONL  — when set and the file exists, use miniF2F Lean4 JSONL (explicit miniF2F run).
  DATA49_LEANDOJO_JSONL — if set, always use this path (e.g. sliced data49 JSONL).
    If neither is set but ``<lean4_benchmark>/leandojo_data49_package/data49_leandojo.jsonl``
    exists, that data49 file is used by default (otherwise default miniF2F under INTERNLM_MATH_ROOT).
    If ``MINIF2F_JSONL`` points at a **missing** file, the script falls back to data49 when present.
  MINIF2F_SMOKE_N — number of **test**-split examples to run (default: 5)
  SMOKE_DOJO_TIMEOUT_SEC — per-interaction timeout passed to ``Dojo`` (default: 600).
    Older LeanDojo uses ``timeout=``; some forks use ``hard_timeout=`` — this script picks the right one.
  INTERNLM_MATH_ROOT — parent of minif2f/; used to resolve default JSONL
  GITHUB_ACCESS_TOKEN — set this before running: LeanDojo talks to the GitHub API on import
    (e.g. resolving lean4), and anonymous requests often hit rate limits (403 / long backoff).
    Also needed for some private-repo flows; raw.githubusercontent.com still has no PAT support.
  CACHE_DIR — LeanDojo cache (default ``~/.cache/lean_dojo``). On AFS/NFS homedirs, creating
    ``~/.cache`` may fail with ``PermissionError``; set e.g.
    ``export CACHE_DIR=/export/jyuan98/.cache/lean_dojo`` and ``mkdir -p`` that path.
    This script auto-falls back to ``<lean4_benchmark>/.cache/lean_dojo`` if ``~/.cache`` is not writable.
  LEANDOJO_PRE_DOJO_LAKE_BUILD — optional shell command before patching ``Test.lean`` (default in
    patched LeanDojo: ``lake build Lean4Repl && lake build Mathlib.Tactic && lake build``).
    Patched Dojo builds **before** injecting the REPL so batch compile never runs ``#lean_dojo_repl``.
    If Lake reports an out-of-date manifest, try prefixing with updates, e.g.:
    ``lake update mathlib && lake update aesop && lake build Lean4Repl && (lake build Mathlib.Tactic || true) && lake build``
"""
from __future__ import annotations

import inspect
import json
import os
import socket
import sys
import traceback
from datetime import datetime, timezone

# LeanDojo turns on DEBUG logging when DEBUG or VERBOSE is set (see lean_dojo.constants).
if "DEBUG" not in os.environ and "VERBOSE" not in os.environ:
    os.environ["DEBUG"] = "1"


def _recover_cwd_if_stale() -> None:
    """Ray (pulled in by lean_dojo) calls os.getcwd() at import time; that fails if
    the shell's current directory was deleted (e.g. after rm -rf on the LeanDojo cache).
    """
    try:
        os.getcwd()
    except FileNotFoundError:
        for d in (
            os.environ.get("HOME"),
            os.path.dirname(os.path.abspath(__file__)),
            "/tmp",
        ):
            if d and os.path.isdir(d):
                os.chdir(d)
                print(
                    f"note: previous cwd no longer exists; chdir to {d}",
                    file=sys.stderr,
                )
                return
        raise RuntimeError("could not chdir to HOME, script dir, or /tmp") from None


def _ensure_lean_dojo_cache_dir() -> None:
    """Set ``CACHE_DIR`` if LeanDojo's default ``~/.cache/lean_dojo`` cannot be created (common on AFS)."""
    if os.environ.get("CACHE_DIR"):
        return
    home_cache = os.path.join(os.path.expanduser("~"), ".cache")
    try:
        os.makedirs(home_cache, mode=0o755, exist_ok=True)
        probe = os.path.join(home_cache, ".lean_dojo_write_probe")
        with open(probe, "w", encoding="utf-8") as f:
            f.write("ok")
        os.remove(probe)
    except OSError:
        bench_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        fallback = os.path.join(bench_root, ".cache", "lean_dojo")
        os.makedirs(fallback, exist_ok=True)
        os.environ["CACHE_DIR"] = fallback
        print(
            f"note: cannot use writable cache under {home_cache}; "
            f"set CACHE_DIR={fallback} (override with export CACHE_DIR=...)",
            file=sys.stderr,
        )


def _smoke_evidence_path() -> str:
    override = os.environ.get("SMOKE_LEANDOJO_EVIDENCE_PATH")
    if override:
        return os.path.abspath(override)
    bench_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(bench_root, "results", "last_smoke_leandojo_evidence.txt")


def _write_smoke_evidence_preflight(lines: list[str]) -> None:
    path = _smoke_evidence_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    ts = datetime.now(timezone.utc).isoformat()
    with open(path, "w", encoding="utf-8") as oup:
        oup.write(f"timestamp_utc: {ts}\n")
        oup.write("\n".join(lines) + "\n")
        oup.flush()
        try:
            os.fsync(oup.fileno())
        except OSError:
            pass
    print(f"SMOKE_EVIDENCE_WROTE_AT_UTC={ts} path={path}", flush=True)


def _append_smoke_evidence(line: str) -> None:
    path = _smoke_evidence_path()
    try:
        with open(path, "a", encoding="utf-8") as oup:
            oup.write(line + "\n")
            oup.flush()
            try:
                os.fsync(oup.fileno())
            except OSError:
                pass
        print(f"SMOKE_EVIDENCE_APPENDED path={path}", flush=True)
    except OSError:
        pass


def _preflight_runtime_evidence() -> None:
    """Stdlib-only checks printed to stderr before importing lean_dojo (avoids GitHub on import)."""
    lines: list[str] = []
    lines.append(f"preflight: sys.executable={sys.executable}")
    container_py = None
    for d in sys.path:
        if not d:
            continue
        cand = os.path.join(d, "lean_dojo", "container.py")
        if os.path.isfile(cand):
            container_py = cand
            break
    if not container_py:
        lines.append(
            "preflight: lean_dojo/container.py not found on sys.path (wrong venv?)"
        )
        for L in lines:
            print(L, file=sys.stderr)
        _write_smoke_evidence_preflight(lines)
        return
    with open(container_py, encoding="utf-8") as f:
        text = f.read()
    i0 = text.find("def _mount_files")
    i1 = text.find("def _unmount_files", i0)
    mount = text[i0:i1] if i0 != -1 and i1 != -1 else ""
    uses_iterdir = "iterdir()" in mount
    lines.append(
        f"preflight: NativeContainer._mount_files uses iterdir() (copies .lake): {uses_iterdir}"
    )
    lines.append(f"preflight: container.py path: {container_py}")
    if not uses_iterdir:
        lines.append(
            "preflight: WARNING — without iterdir() native Dojo often misses Mathlib oleans."
        )

    dojo_py = None
    for d in sys.path:
        if not d:
            continue
        cand = os.path.join(d, "lean_dojo", "interaction", "dojo.py")
        if os.path.isfile(cand):
            dojo_py = cand
            break
    if dojo_py:
        with open(dojo_py, encoding="utf-8") as f:
            dtxt = f.read()
        build_before_patch = (
            "_install_lean4_repl_package()" in dtxt
            and "_write_modified_lean_file" in dtxt
            and "lake build Lean4Repl && (lake build Mathlib.Tactic" in dtxt
        )
        lines.append(
            f"preflight: dojo.py build-before-patch flow (LeanDojo patch): {build_before_patch}"
        )
        lines.append(f"preflight: dojo.py path: {dojo_py}")
        if not build_before_patch:
            lines.append(
                "preflight: WARNING — stale lean_dojo/interaction/dojo.py on this interpreter "
                "(symptoms: _modify_file in DEBUG log, only `lake build Lean4Repl`, Mathlib.Tactic.olean missing). "
                "Sync patched dojo.py into site-packages for this env, or check PYTHONPATH."
            )
    else:
        lines.append("preflight: lean_dojo/interaction/dojo.py not found on sys.path")

    if os.environ.get("GITHUB_ACCESS_TOKEN"):
        lines.append("preflight: GITHUB_ACCESS_TOKEN set (value not logged)")
    else:
        lines.append(
            "preflight: GITHUB_ACCESS_TOKEN unset — import may stall on GitHub API rate limits."
        )
    lines.append(f"preflight: python_executable: {sys.executable}")
    try:
        lines.append(f"preflight: hostname: {socket.gethostname()}")
    except OSError:
        lines.append("preflight: hostname: (unavailable)")
    lines.append(f"evidence_file: {_smoke_evidence_path()}")
    for L in lines:
        print(L, file=sys.stderr)
    _write_smoke_evidence_preflight(lines)


def _dojo_init_kwargs(dojo_cls: type, timeout_sec: int) -> dict:
    """Build kwargs for ``Dojo(theorem, ...)``: API differs across LeanDojo versions."""
    params = inspect.signature(dojo_cls.__init__).parameters
    kw: dict = {"additional_imports": ["Mathlib.Tactic"]}
    if "hard_timeout" in params:
        kw["hard_timeout"] = float(timeout_sec)
    elif "timeout" in params:
        kw["timeout"] = int(timeout_sec)
    return kw


def _bench_root() -> str:
    """Directory ``lean4_benchmark`` (parent of ``scripts/``)."""
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _default_data49_jsonl() -> str:
    return os.path.join(_bench_root(), "leandojo_data49_package", "data49_leandojo.jsonl")


def _resolve_smoke_jsonl_path() -> str:
    """JSONL path for this smoke run.

    Precedence:
    1. ``DATA49_LEANDOJO_JSONL`` if set (any LeanDojo-format JSONL, e.g. sliced data49).
    2. ``MINIF2F_JSONL`` if set and the file exists.
    3. If ``MINIF2F_JSONL`` is set but missing, fall back to bundled data49 JSONL if present.
    4. If neither env var is set: use ``leandojo_data49_package/data49_leandojo.jsonl`` when it
       exists, else default miniF2F under ``INTERNLM_MATH_ROOT`` (legacy default).

    So: export ``MINIF2F_JSONL=.../minif2f-lean4.*.jsonl`` when you explicitly want miniF2F while
    the data49 package is also checked out.
    """
    data49 = _default_data49_jsonl()
    if os.environ.get("DATA49_LEANDOJO_JSONL"):
        return os.path.abspath(os.environ["DATA49_LEANDOJO_JSONL"])
    minif2f_env = os.environ.get("MINIF2F_JSONL")
    internlm_root = os.environ.get(
        "INTERNLM_MATH_ROOT",
        "/export/jyuan98/InternLM-Math/minif2f",
    )
    default_minif2f = os.path.join(internlm_root, "data", "minif2f-lean4.7.0.jsonl")
    if minif2f_env:
        p = os.path.abspath(os.path.expanduser(minif2f_env))
        if os.path.isfile(p):
            return p
        if os.path.isfile(data49):
            print(
                f"note: MINIF2F_JSONL not found ({minif2f_env!r}); "
                f"using data49 package default:\n  {data49}",
                file=sys.stderr,
            )
            return data49
        return p
    if os.path.isfile(data49):
        print(
            f"note: using data49 JSONL (set DATA49_LEANDOJO_JSONL to override, or MINIF2F_JSONL for miniF2F):\n  {data49}",
            file=sys.stderr,
        )
        return data49
    return default_minif2f


def _load_first_n_test_examples(jsonl_path: str, n: int) -> list[dict]:
    """Return the first ``n`` JSONL records with split == \"test\" (order as in file)."""
    out: list[dict] = []
    with open(jsonl_path, encoding="utf-8") as f:
        for line in f:
            ex = json.loads(line)
            if ex.get("split") == "test":
                out.append(ex)
                if len(out) >= n:
                    break
    return out


def main() -> int:
    _recover_cwd_if_stale()
    _ensure_lean_dojo_cache_dir()
    _preflight_runtime_evidence()
    path = _resolve_smoke_jsonl_path()

    if not os.path.isfile(path):
        print(f"error: JSONL not found: {path}", file=sys.stderr)
        print(
            "  Fix: cd to lean4_benchmark and set e.g.\n"
            f"    export MINIF2F_JSONL=\"$PWD/leandojo_data49_package/data49_leandojo.jsonl\"\n"
            "  or: export DATA49_LEANDOJO_JSONL=\"$PWD/leandojo_data49_package/data49_leandojo.jsonl\"\n"
            "  or: unset MINIF2F_JSONL  # use default miniF2F JSONL under INTERNLM_MATH_ROOT",
            file=sys.stderr,
        )
        _append_smoke_evidence(f"dojo_outcome: exit=1 jsonl_missing path={path!r}")
        return 1

    try:
        smoke_n = int(os.environ.get("MINIF2F_SMOKE_N", "5"))
    except ValueError:
        print("error: MINIF2F_SMOKE_N must be an integer", file=sys.stderr)
        _append_smoke_evidence("dojo_outcome: exit=1 bad MINIF2F_SMOKE_N")
        return 1
    if smoke_n < 1:
        print("error: MINIF2F_SMOKE_N must be >= 1", file=sys.stderr)
        _append_smoke_evidence("dojo_outcome: exit=1 MINIF2F_SMOKE_N < 1")
        return 1

    examples = _load_first_n_test_examples(path, smoke_n)
    if not examples:
        print("error: no test example in", path, file=sys.stderr)
        _append_smoke_evidence("dojo_outcome: exit=1 no test example in jsonl")
        return 1
    if len(examples) < smoke_n:
        print(
            f"warning: only {len(examples)} test row(s) in jsonl (wanted {smoke_n})",
            file=sys.stderr,
        )

    try:
        from lean_dojo import Dojo, DojoInitError, LeanGitRepo, Theorem
    except Exception as ex:
        traceback.print_exc()
        _append_smoke_evidence(
            f"dojo_outcome: exit=4 import_lean_dojo_failed {type(ex).__name__}: {ex!r}"
        )
        return 4

    print("=== smoke Dojo init (multiple) ===", file=sys.stderr)
    print("jsonl:", path, file=sys.stderr)
    print(f"examples: {len(examples)} (MINIF2F_SMOKE_N={smoke_n})", file=sys.stderr)

    try:
        dojo_timeout = int(float(os.environ.get("SMOKE_DOJO_TIMEOUT_SEC", "600")))
    except ValueError:
        dojo_timeout = 600
    dojo_kw = _dojo_init_kwargs(Dojo, dojo_timeout)

    any_dojo_init_error = False
    any_other_error = False

    for idx, ex in enumerate(examples, start=1):
        print(file=sys.stderr)
        print(f"--- example {idx}/{len(examples)} ---", file=sys.stderr)
        try:
            repo = LeanGitRepo(ex["url"], ex["commit"])
            theorem = Theorem(repo, ex["file_path"], ex["full_name"])
        except Exception as exn:
            traceback.print_exc()
            any_other_error = True
            _append_smoke_evidence(
                f"dojo_outcome: idx={idx} exit=5 repo_or_theorem "
                f"{type(exn).__name__}: {exn!r} full_name={ex.get('full_name')!r}"
            )
            continue

        print("theorem:", theorem.full_name, file=sys.stderr)
        print("repo:", repo.url, repo.commit[:12], "...", file=sys.stderr)

        try:
            with Dojo(theorem, **dojo_kw) as (_dojo, init_state):
                print("OK: Dojo initialized.")
                print("init_state:", init_state)
                _append_smoke_evidence(
                    f"dojo_outcome: idx={idx} exit=0 OK full_name={theorem.full_name!r}"
                )
        except DojoInitError as e:
            any_dojo_init_error = True
            print("\n*** DojoInitError (message is often the real cause): ***")
            print(repr(e))
            print("\n*** Full traceback ***")
            traceback.print_exc()
            _append_smoke_evidence(
                f"dojo_outcome: idx={idx} exit=2 DojoInitError {e!r} "
                f"full_name={theorem.full_name!r}"
            )
        except Exception as exn:
            any_other_error = True
            traceback.print_exc()
            _append_smoke_evidence(
                f"dojo_outcome: idx={idx} exit=3 {type(exn).__name__}: {exn!r} "
                f"full_name={theorem.full_name!r}"
            )

    print(file=sys.stderr)
    print("=== smoke summary ===", file=sys.stderr)
    print(f"ran: {len(examples)}", file=sys.stderr)
    if any_dojo_init_error or any_other_error:
        _append_smoke_evidence(
            f"dojo_summary: exit=2 any_dojo_init_error={any_dojo_init_error} "
            f"any_other_error={any_other_error}"
        )
        return 2 if any_dojo_init_error else 3
    _append_smoke_evidence(
        f"dojo_summary: exit=0 all_ok count={len(examples)}"
    )
    return 0


if __name__ == "__main__":
    if "--preflight-only" in sys.argv:
        _recover_cwd_if_stale()
        _preflight_runtime_evidence()
        raise SystemExit(0)
    raise SystemExit(main())

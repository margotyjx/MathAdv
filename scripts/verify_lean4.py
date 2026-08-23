#!/usr/bin/env python3
"""
Shared Lean4 verifier: wrap theorem in standard header, send to lake exe repl,
parse JSON for pass/complete (no errors, no sorries).
Configurable lake_path and lean_workspace via env or arguments.
"""

import os
import sys
import json
import time
import tempfile
import traceback
import subprocess
import argparse

# Default header used by DeepSeek-Prover and LeanOfThought
import re


def extract_lean4_code(text):
    """Extract Lean4 code from markdown code block, e.g. ```lean4 ... ``` or ```lean ... ```."""
    for pattern in [
        r"```lean4\s*\n(.*?)\n```",
        r"```lean\s*\n(.*?)\n```",
    ]:
        m = re.search(pattern, text, re.DOTALL)
        if m:
            return m.group(1).strip()
    return text.strip()


def extract_lean4_blocks(text):
    """All fenced ```lean4 / ```lean blocks in order (may be multiple)."""
    blocks = []
    for pattern in [
        r"```lean4\s*\n(.*?)\n```",
        r"```lean\s*\n(.*?)\n```",
    ]:
        for m in re.finditer(pattern, text, re.DOTALL):
            blocks.append(m.group(1).strip())
    return blocks


def has_proof_after_by(lean_code: str) -> bool:
    """True if there is non-empty content after the first `:= by` (not just closing fence)."""
    m = re.search(r":=\s*by\s*(.*)", lean_code, re.DOTALL)
    if not m:
        return False
    body = m.group(1).strip()
    if not body:
        return False
    if body.lstrip().startswith("```"):
        return False
    return True


def extract_lean4_code_best(text):
    """
    Prefer the last fenced block that has a non-empty proof after `:= by`.
    Models often echo the prompt in the first ```lean4 block; the real proof may appear later.
    """
    lean, _ = extract_lean4_code_best_with_index(text)
    return lean


def extract_lean4_code_best_with_index(text):
    """
    Like extract_lean4_code_best, but also returns the index of the chosen block in
    extract_lean4_blocks (or None if no fenced blocks).
    """
    blocks = extract_lean4_blocks(text)
    if not blocks:
        return text.strip(), None
    for idx in range(len(blocks) - 1, -1, -1):
        b = blocks[idx]
        if has_proof_after_by(b):
            return b, idx
    return blocks[-1], len(blocks) - 1


def unwrap_nested_markdown_fences(text: str) -> str:
    """Repeatedly strip outer ```lean4 / ```lean / ``` wrappers (models nest fences)."""
    s = text.strip()
    changed = True
    while changed:
        changed = False
        for prefix in ("```lean4", "```lean"):
            if s.startswith(prefix):
                rest = s[len(prefix) :].lstrip()
                if rest.startswith("\n"):
                    rest = rest[1:]
                s = rest
                changed = True
                break
        if not changed and s.startswith("```"):
            rest = s[3:].lstrip()
            if rest.startswith("\n"):
                rest = rest[1:]
            s = rest
            changed = True
        if s.rstrip().endswith("```"):
            s = s.rstrip()[:-3].rstrip()
            changed = True
    return s.strip()


def _strip_stray_fence_artifacts(s: str) -> str:
    """Remove stray characters sometimes emitted after broken markdown (e.g. lone &)."""
    s = s.strip()
    s = re.sub(r"&\s*$", "", s)
    return s


def extract_lot_proof_from_model_output(text, header=None, return_diagnostics=False):
    """
    LeanOfThought (LoT-Solver) uses <Thought>...</Thought> and <Output>...</Output>; the official
    Prover may already return a single ```lean4 block. Normalize to bare Lean for verification:
    drop chain-of-thought, prefer <Output>, then best fenced block, strip duplicate header.

    If </Output> is missing (truncation), use everything after <Output> to EOF.

    If return_diagnostics is True, returns (lean_string, diagnostics_dict).
    """
    empty_diag = {
        "had_output_tag": False,
        "unclosed_output_fallback": False,
        "best_block_index": None,
        "extracted_proof_nonempty": False,
    }
    if text is None or text == -1:
        return ("", empty_diag) if return_diagnostics else ""

    if not isinstance(text, str):
        text = str(text)
    t = text.strip()
    if not t:
        return ("", empty_diag) if return_diagnostics else ""

    t = re.sub(r"<Thought>.*?</Thought>", "", t, flags=re.DOTALL | re.IGNORECASE)

    had_output_tag = bool(re.search(r"<Output\s*>", t, re.IGNORECASE))
    unclosed_output_fallback = False
    m_closed = re.search(r"<Output>\s*(.*?)\s*</Output>", t, re.DOTALL | re.IGNORECASE)
    if m_closed:
        t = m_closed.group(1).strip()
    else:
        m_open = re.search(r"<Output>\s*(.*)", t, re.DOTALL | re.IGNORECASE)
        if m_open:
            t = m_open.group(1).strip()
            unclosed_output_fallback = True

    lean, best_block_index = extract_lean4_code_best_with_index(t)
    lean = unwrap_nested_markdown_fences(lean)
    lean = lean.replace("```lean4", "").replace("```lean", "").replace("```", "").strip()
    lean = unwrap_nested_markdown_fences(lean)
    lean = _strip_stray_fence_artifacts(lean)
    lean = strip_default_header_prefix(lean, header)

    extracted_proof_nonempty = bool(lean) and has_proof_after_by(lean)
    diag = {
        "had_output_tag": had_output_tag,
        "unclosed_output_fallback": unclosed_output_fallback,
        "best_block_index": best_block_index,
        "extracted_proof_nonempty": extracted_proof_nonempty,
    }
    if return_diagnostics:
        return lean, diag
    return lean


def is_empty_proof_body_after_by(theorem_or_snippet: str) -> bool:
    """
    True if there is nothing to verify after `:= by` (empty body or missing `:= by` fragment).
    Skip REPL when extraction left only `... := by` with no tactics.
    If there is no `:= by` in the snippet, returns False so verification still runs (parse errors).
    """
    if not theorem_or_snippet or not theorem_or_snippet.strip():
        return True
    if not re.search(r":=\s*by", theorem_or_snippet):
        return False
    return not has_proof_after_by(theorem_or_snippet)


def strip_default_header_prefix(code: str, header: str = None) -> str:
    """If `code` starts with the standard benchmark header, strip it once (avoids duplicate imports)."""
    if header is None:
        header = DEFAULT_HEADER
    h = header.strip()
    c = code.strip()
    if c.startswith(h):
        return c[len(h) :].lstrip()
    return c


def normalize_proof_indent_for_splice(gen: str, base_indent: str = "  ") -> str:
    """
    Normalize generated tactics before splicing after ``:= by``.

    Prover models usually indent proof lines (e.g. two spaces). The benchmark used to
    prepend a fixed two spaces to *every* line, which doubled the indent and broke
    tactic block structure (nested ``have`` / ``exact`` scopes). Strip the common
    leading whitespace from non-empty lines, then apply ``base_indent`` once.
    """
    if not gen or not gen.strip():
        return ""
    lines = [ln.replace("\t", "    ") for ln in gen.splitlines()]
    nonempty = [ln for ln in lines if ln.strip()]
    if not nonempty:
        return ""
    min_ws = min(len(ln) - len(ln.lstrip(" ")) for ln in nonempty)
    out_lines = []
    for ln in lines:
        if not ln.strip():
            out_lines.append("")
            continue
        nsp = len(ln) - len(ln.lstrip(" "))
        if nsp >= min_ws:
            body = ln[min_ws:]
        else:
            body = ln.lstrip()
        out_lines.append(base_indent + body)
    return "\n".join(out_lines)


DEFAULT_HEADER = """import Mathlib
import Aesop

set_option maxHeartbeats 0

open BigOperators Real Nat Topology Rat

"""


def get_default_lake_path():
    for path in [
        os.environ.get("LAKE_PATH"),
        "/export/jyuan98/elan/bin/lake",
        os.path.expanduser("~/.elan/bin/lake"),
    ]:
        if path and os.path.isfile(path):
            return path
    return "lake"


def get_default_lean_workspace():
    return os.environ.get(
        "LEAN_WORKSPACE",
        os.path.join(os.path.dirname(__file__), "..", "..", "DeepSeek-Prover-V1.5", "mathlib4"),
    )


def verify_lean4_file(
    code,
    lake_path=None,
    lean_workspace=None,
    header=None,
    last_env=None,
    verbose=False,
    timeout=300,
):
    """
    Verify Lean4 code by sending it to lake exe repl in the given workspace.
    code: full Lean4 snippet (should include imports if not using header, or theorem with sorry).
    If header is used, it is prepended to code.
    Returns dict with pass, complete, errors, sorries, verify_time, system_errors.
    """
    lake_path = lake_path or get_default_lake_path()
    lean_workspace = lean_workspace or get_default_lean_workspace()
    lean_workspace = os.path.abspath(lean_workspace)
    if header is None:
        header = DEFAULT_HEADER
    if header == "" or (code and code.strip().startswith("import ")):
        full_code = code.strip() if code else ""
    else:
        full_code = header.strip() + "\n\n" + code.strip() if code else header.strip()

    command = {"cmd": full_code}
    if last_env is not None:
        command["env"] = last_env

    message_str = json.dumps(command, ensure_ascii=False)
    if verbose:
        print(message_str[:500], "...")

    start_time = time.time()
    system_messages = ""
    try:
        with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as temp_file:
            temp_file.write(message_str + "\r\n\r\n")
            temp_file.seek(0)
            proc = subprocess.run(
                [lake_path, "exe", "repl"],
                stdin=temp_file,
                capture_output=True,
                text=True,
                cwd=lean_workspace,
                timeout=timeout,
            )
        system_messages = proc.stderr or ""
        stdout_raw = proc.stdout or ""
        stdout = stdout_raw.strip()
        if proc.returncode != 0:
            raise RuntimeError(
                "lake exe repl exited with non-zero code "
                f"{proc.returncode}; stderr={system_messages[:1500]!r}; "
                f"stdout={stdout[:1500]!r}"
            )
        if not stdout:
            raise RuntimeError(
                "lake exe repl returned empty stdout; "
                f"stderr={system_messages[:1500]!r}"
            )
        try:
            result = json.loads(stdout)
        except json.JSONDecodeError as je:
            raise RuntimeError(
                "lake exe repl returned non-JSON stdout; "
                f"stderr={system_messages[:1500]!r}; "
                f"stdout={stdout[:1500]!r}"
            ) from je
        errors = [m for m in result.get("messages", []) if m.get("severity") == "error"]
        warnings = [m for m in result.get("messages", []) if m.get("severity") == "warning"]
        sorries = result.get("sorries", [])

        pass_ = not errors
        complete = (
            pass_
            and not sorries
            and not any(
                "declaration uses 'sorry'" in w.get("data", "") or "failed" in w.get("data", "")
                for w in warnings
            )
        )

        out = {
            "pass": pass_,
            "complete": complete,
            "errors": errors,
            "warnings": warnings,
            "sorries": sorries,
            "system_messages": system_messages,
            "system_errors": None,
            "verified_code": full_code,
        }
    except Exception as e:
        out = {
            "pass": False,
            "complete": False,
            "errors": [{"severity": "error", "data": f"verifier internal error: {e}"}],
            "warnings": [],
            "sorries": [],
            "system_messages": system_messages,
            "system_errors": traceback.format_exc(),
            "verified_code": full_code,
        }

    out["verify_time"] = time.time() - start_time
    return out


def main():
    parser = argparse.ArgumentParser(description="Verify Lean4 code via lake exe repl")
    parser.add_argument("--lake-path", default=None, help="Path to lake binary")
    parser.add_argument("--lean-workspace", default=None, help="Path to mathlib4 (or Lean project) root")
    parser.add_argument("--timeout", type=int, default=300, help="Timeout in seconds")
    parser.add_argument("--no-header", action="store_true", help="Do not prepend default header")
    parser.add_argument("file", nargs="?", help="Path to .lean file; if omitted, read from stdin")
    args = parser.parse_args()

    if args.file:
        with open(args.file, "r", encoding="utf-8") as f:
            code = f.read()
    else:
        code = sys.stdin.read()

    header = None if args.no_header else DEFAULT_HEADER
    result = verify_lean4_file(
        code,
        lake_path=args.lake_path,
        lean_workspace=args.lean_workspace,
        header=header,
        timeout=args.timeout,
        verbose=True,
    )
    print("pass:", result["pass"])
    print("complete:", result["complete"])
    print("verify_time:", result["verify_time"])
    if result["errors"]:
        print("errors:", result["errors"])
    if result["system_errors"]:
        print("system_errors:", result["system_errors"])


if __name__ == "__main__":
    main()

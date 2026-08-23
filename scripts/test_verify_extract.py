#!/usr/bin/env python3
"""Lightweight checks for LoT proof extraction (run: python scripts/test_verify_extract.py)."""

import os
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from verify_lean4 import extract_lot_proof_from_model_output, is_empty_proof_body_after_by


def test_paired_output():
    s = (
        "<Thought>think</Thought><Output>```lean4\n"
        "theorem T : True := by\n  trivial\n```</Output>"
    )
    lean, d = extract_lot_proof_from_model_output(s, return_diagnostics=True)
    assert "trivial" in lean, lean
    assert d["had_output_tag"]
    assert not d["unclosed_output_fallback"]


def test_unclosed_output():
    s = "<Output>```lean4\ntheorem T : True := by\n  trivial"
    lean, d = extract_lot_proof_from_model_output(s, return_diagnostics=True)
    assert d["unclosed_output_fallback"]
    assert "trivial" in lean


def test_empty_body():
    assert is_empty_proof_body_after_by("theorem T : True := by\n")
    assert not is_empty_proof_body_after_by("theorem T : True := by\n  trivial")


def main():
    test_paired_output()
    test_unclosed_output()
    test_empty_body()
    print("test_verify_extract: ok")


if __name__ == "__main__":
    main()

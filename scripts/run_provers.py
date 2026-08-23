#!/usr/bin/env python3
"""
Unified prover runner: read prover_problems.jsonl, run selected model (DeepSeek-Prover-V1.5,
DeepSeek-Prover-V2, InternLM-Math, InternLM2-Step-Prover (LeanDojo+vLLM search), Llemma, LeanOfThought),
extract Lean4 proof (or tactic-level search), verify with shared
verifier, write results to results/<model_name>/, or results/<model_name>/<category>/ when ``--category`` is set
(for lean_of_thought / llemma, <model_name> includes the HF model id).
With ``--model lean_of_thought --lot-search``, runs MA-LoT (prover + corrector loop like
``LoT_search_single_thm``) but verifies via ``verify_lean4_file`` (``--lake-path`` / ``--lean-workspace``);
results go under ``..._ma_search/``.
Also writes extracted_for_verification/<id>.lean: the exact Lean sent to verify_lean4_file.
"""

import os
import sys
import json
import time
import argparse
import re

# Allow importing verify_lean4 from same directory
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)
INTERNLM_MODEL_SCRIPTS = os.path.join(SCRIPT_DIR, "models", "internlm")
if INTERNLM_MODEL_SCRIPTS not in sys.path:
    sys.path.insert(0, INTERNLM_MODEL_SCRIPTS)
from hf_model_utils import hf_causal_lm_from_pretrained_kwargs
from benchmark_paths import category_folder_segment
from verify_lean4 import (
    verify_lean4_file,
    extract_lean4_code_best,
    extract_lot_proof_from_model_output,
    has_proof_after_by,
    is_empty_proof_body_after_by,
    normalize_proof_indent_for_splice,
    strip_default_header_prefix,
    DEFAULT_HEADER,
)

# lean_of_thought: defaults match LeanOfThought-Official `LoT_Prover` API (temperature/top_p/repetition_penalty/proof_num).
# `run_prover_single_theorem`: max_tokens=2048, batch_size=4, LongCoT_control=False.
# `LoT_search_single_thm`: max_tokens=8192 (prover + corrector), LongCoT_control=False;
# `quick_start.ipynb` uses max_tokens=4096 and LongCoT_control=True — use `--lot-max-tokens 4096 --lot-longcot` to match.
DEFAULT_LOT_MAX_TOKENS = 2048
DEFAULT_LOT_MA_SEARCH_MAX_TOKENS = 8192
DEFAULT_LOT_PROOF_NUM = 4
DEFAULT_LOT_BATCH_SIZE = 4
DEFAULT_LOT_CORRECTION_BATCH_SIZE = 2
DEFAULT_LOT_MAX_SEARCH_DEPTH = 5
DEFAULT_LOT_CORRECTION_NUM_PER_PROOF = 2

# Paper-style MA-LoT sample budgets (overwrites the four lot_* CLI values when --lot-sample-preset is set).
LOT_SAMPLE_PRESETS = {
    "paper_godel_malot": {
        "lot_proof_num": 16,
        "lot_correction_num_per_proof": 8,
        "lot_max_search_depth": 2,
        "lot_correction_batch_size": 8,
    },
    # Same MA-LoT budgets as paper_godel_malot (smaller than the old 64/32/16 defaults).
    "paper_deepseek_malot": {
        "lot_proof_num": 16,
        "lot_correction_num_per_proof": 8,
        "lot_max_search_depth": 2,
        "lot_correction_batch_size": 8,
    },
}

LOT_NL_MODES = ("use_json", "name_only", "formal_fallback", "append_formal")

# DeepSeek-Prover-V1.5: match DeepSeek-Prover-V1.5/prover/utils.py MODEL_FORMAT prefixes
DEEPSEEK_V15_PROMPT_NON_COT = "Complete the following Lean 4 code:\n\n```lean4\n"
DEEPSEEK_V15_PROMPT_COT = (
    "Complete the following Lean 4 code with explanatory comments preceding each line of code:\n\n"
    "```lean4\n"
)

DEEPSEEK_V15_MODEL_VARIANTS = {
    "base": "deepseek-ai/DeepSeek-Prover-V1.5-Base",
    "sft": "deepseek-ai/DeepSeek-Prover-V1.5-SFT",
    "rl": "deepseek-ai/DeepSeek-Prover-V1.5-RL",
}


def _deepseek_v15_apply_paper_post_process(generated_text: str) -> str:
    """
    Upstream-like post-process with an empty-output guard:
    - usual behavior: truncate at first markdown fence close
    - guard: if the first fence is leading (models sometimes emit a fence first),
      drop the leading fence marker and keep content until the next fence
    """
    if not generated_text:
        return generated_text
    idx = generated_text.find("```")
    if idx < 0:
        return generated_text

    # Normal case: keep text before first fence.
    before = generated_text[:idx]
    if before.strip():
        return before

    # Guard case: first fence appears at the beginning; avoid returning empty.
    # Strip the leading fence line and keep body up to the next fence if present.
    s = generated_text.lstrip()
    if s.startswith("```"):
        nl = s.find("\n")
        s = s[nl + 1 :] if nl >= 0 else ""
    idx2 = s.find("```")
    return (s[:idx2] if idx2 >= 0 else s).strip()


# Default paths
BENCHMARK_ROOT = os.path.dirname(SCRIPT_DIR)
DATA_DIR = os.path.join(BENCHMARK_ROOT, "data_4_9")
RESULTS_DIR = os.path.join(BENCHMARK_ROOT, "results")


def load_prover_problems(data_dir):
    path = os.path.join(data_dir, "prover_problems.jsonl")
    problems = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                problems.append(json.loads(line))
    return problems


def _lot_sidecar_text_from_row(row):
    """First non-empty informal-style string from a JSONL row (miniF2F or id-keyed sidecar)."""
    if not isinstance(row, dict):
        return None
    for key in ("informal_statement", "informal", "nl", "natural_language", "problem_nl"):
        v = row.get(key)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return None


def load_minif2f_informal_map(path):
    """JSONL with ``full_name`` → informal text (for ``--minif2f-informal-jsonl``)."""
    out = {}
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            fn = row.get("full_name")
            if not fn:
                continue
            text = _lot_sidecar_text_from_row(row)
            if text:
                out[fn] = text
    return out


def load_lot_problem_sidecar_by_id(path):
    """JSONL with ``id`` (e.g. ``0_main``) → problem/informal text (for ``--lot-problem-jsonl``)."""
    out = {}
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            pid = row.get("id")
            if pid is None or pid == "":
                continue
            text = _lot_sidecar_text_from_row(row)
            if text:
                out[str(pid)] = text
    return out


def _lot_formal_for_nl(row):
    """Normalized Lean statement (no trailing ``sorry``) for NL fallback/append."""
    lt = row.get("lean4_theorem") or ""
    return _normalize_lot_lean_statement(lt).strip()


def _apply_lot_nl_mode(
    problem,
    formal_lean,
    nl_mode,
    *,
    task_type,
    full_name=None,
    problem_id=None,
):
    """
    Shared NL / ``problem`` field logic for LoT (miniF2F and ``prover_problems`` rows).

    ``name_only`` only changes tasks with ``task_type == "minif2f"``; other rows keep ``problem``.
    """
    if nl_mode not in LOT_NL_MODES:
        raise ValueError(f"nl_mode must be one of {LOT_NL_MODES}, got {nl_mode!r}")
    if nl_mode == "use_json":
        return "" if problem is None else problem
    if nl_mode == "name_only":
        if task_type == "minif2f" and full_name:
            return full_name
        return "" if problem is None else problem

    prob = (problem or "").strip()
    formal = (formal_lean or "").strip()
    hint = full_name or problem_id or "theorem"

    if nl_mode == "formal_fallback":
        if not prob:
            if formal:
                return f"Prove the following Lean 4 theorem (name: {hint}).\n\n{formal}"
            return ""
        return "" if problem is None else problem

    if nl_mode == "append_formal":
        if not prob:
            if formal:
                return f"Prove the following Lean 4 theorem (name: {hint}).\n\n{formal}"
            return ""
        if not formal:
            return problem.rstrip() if isinstance(problem, str) else prob
        base = problem.rstrip() if isinstance(problem, str) else str(problem).rstrip()
        return f"{base}\n\nFormal (Lean 4):\n{formal}"

    return "" if problem is None else problem


def enrich_problems_for_lot(problems, nl_mode):
    """Mutates each row's ``problem`` per ``--lot-nl-mode`` (no-op when ``use_json``)."""
    if nl_mode == "use_json":
        return
    for row in problems:
        formal = _lot_formal_for_nl(row)
        row["problem"] = _apply_lot_nl_mode(
            row.get("problem"),
            formal,
            nl_mode,
            task_type=row.get("task_type") or "",
            full_name=row.get("minif2f_full_name"),
            problem_id=row.get("id"),
        )


def filter_problems_by_category(problems, category_args):
    """If category_args is set, keep rows whose ``category`` is in the parsed set."""
    if not category_args:
        return problems
    wanted = set()
    for item in category_args:
        for part in str(item).split(","):
            p = part.strip()
            if p:
                wanted.add(p)
    if not wanted:
        return problems
    return [r for r in problems if r.get("category") in wanted]


def load_minif2f_tasks(jsonl_path, split="all"):
    """
    Load InternLM-Math miniF2F JSONL (e.g. minif2f/data/minif2f-lean4.7.0.jsonl).
    Each row has ``statement`` (theorem without ``:= by``), ``full_name``, ``split`` (valid|test).

    Returns tasks compatible with ``run_deepseek_prover_v1_5`` / other runners that expect
    ``lean4_theorem`` ending with ``:= by`` + ``sorry``.
    For ``--model lean_of_thought``, ``run_provers`` ``main()`` merges optional informal/sidecar
    JSONL and applies ``--lot-nl-mode`` via ``enrich_problems_for_lot`` (not done inside this loader).

    Args:
        jsonl_path: Path to the JSONL file.
        split: ``"valid"``, ``"test"``, or ``"all"``.
    """
    if split not in ("valid", "test", "all"):
        raise ValueError("split must be 'valid', 'test', or 'all'")
    tasks = []
    with open(jsonl_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            sp = row.get("split", "")
            if split != "all" and sp != split:
                continue
            stmt = (row.get("statement") or "").rstrip()
            full_name = row.get("full_name") or "unknown"
            lean4_theorem = stmt + "\n  := by\n  sorry\n"
            tid = f"{sp}_{full_name}" if sp else full_name
            tasks.append(
                {
                    "id": tid,
                    "source_id": len(tasks),
                    "task_type": "minif2f",
                    "problem": full_name,
                    "lean4_theorem": lean4_theorem,
                    "minif2f_split": sp,
                    "minif2f_full_name": full_name,
                }
            )
    return tasks


def load_minif2f_step_prover_tasks(jsonl_path, split="test"):
    """
    Load miniF2F JSONL rows for InternLM2 / 2.5 Step-Prover (LeanDojo + vLLM).

    Each row must include ``url``, ``commit``, ``file_path``, ``full_name``, ``split`` (LeanDojo format).
    """
    if split not in ("valid", "test", "all"):
        raise ValueError("split must be 'valid', 'test', or 'all'")
    tasks = []
    with open(jsonl_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            sp = row.get("split", "")
            if split != "all" and sp != split:
                continue
            for k in ("url", "commit", "file_path", "full_name"):
                if not row.get(k):
                    raise ValueError(
                        f"minif2f row missing {k!r} for step prover (need LeanDojo fields): {row!r}"
                    )
            tid = f"{sp}_{row['full_name']}" if sp else str(row["full_name"])
            tasks.append(
                {
                    "id": tid,
                    "source_id": len(tasks),
                    "task_type": "minif2f_step_prover",
                    "minif2f_row": row,
                }
            )
    return tasks


def internlm2_step_prover_results_dir_name(model_id, variant):
    mid = (model_id or "default").replace("/", "__")
    return f"internlm2_step_prover_{variant}__{mid}"


def ensure_results_dir(model_name, category_segment=None, results_base=None):
    base = results_base if results_base is not None else RESULTS_DIR
    out_dir = os.path.join(base, model_name)
    if category_segment:
        out_dir = os.path.join(out_dir, category_segment)
    os.makedirs(out_dir, exist_ok=True)
    return out_dir


def write_extracted_for_verification(results_dir, task_id, extracted):
    """
    Save the exact Lean source passed to verify_lean4_file (DEFAULT_HEADER + filled theorem).
    Sibling to raw_outputs/ and prompts/ so you can diff model output vs what the verifier saw.
    """
    out_dir = os.path.join(results_dir, "extracted_for_verification")
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"{task_id}.lean")
    text = extracted if isinstance(extracted, str) else ""
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def _sanitize_hf_model_id_for_dir(model_id: str) -> str:
    """Turn e.g. RickyDeSkywalker/LoT-Solver into a safe directory name."""
    s = (model_id or "").strip()
    s = s.replace("/", "__").replace(":", "_")
    s = re.sub(r"[^a-zA-Z0-9._-]+", "_", s)
    return s or "model"


def lean_of_thought_results_dir_name(model_id_arg):
    """
    One folder per LoT HuggingFace model so LoT-Solver vs LoT-Solver-Godel do not overwrite.
    Must match default in run_lean_of_thought when --model-id is omitted.
    """
    resolved = model_id_arg or "RickyDeSkywalker/LoT-Solver"
    return f"lean_of_thought_{_sanitize_hf_model_id_for_dir(resolved)}"


def llemma_results_dir_name(model_id_arg):
    """Results subfolder for Llemma runs; distinct per --model-id."""
    resolved = model_id_arg or "EleutherAI/llemma_7b"
    return f"llemma_{_sanitize_hf_model_id_for_dir(resolved)}"


def _replace_sorry_with_generated_body(theorem_code, generated_text, preextracted=False):
    """
    For models like DeepSeek-Prover-V1.5 that often generate only the proof body,
    replace the trailing `sorry` after `:= by` with generated tactics.
    If preextracted=True, generated_text is already normalized Lean (e.g. from extract_lot_proof_from_model_output).
    """
    if not theorem_code:
        return generated_text.strip(), "no_theorem_input"
    if not generated_text:
        return theorem_code.strip(), "empty_generation"

    # Prefer best fenced block: first block is often an echo of the prompt; proof may be in a later block.
    if preextracted:
        gen = (generated_text or "").strip()
    else:
        gen = extract_lean4_code_best(generated_text).strip()
    # Remove stray markdown fences that sometimes appear alone.
    gen = gen.replace("```lean4", "").replace("```lean", "").replace("```", "").strip()
    # Avoid duplicate imports when we prepend DEFAULT_HEADER for verification.
    gen = strip_default_header_prefix(gen, DEFAULT_HEADER)

    # Fence-only or empty generation: keep original theorem (with sorry) instead of invalid syntax.
    if not gen:
        return theorem_code.strip(), "empty_or_fence_only_generation"

    sorry_m = re.search(r"(.*:=\s*by)\s*\n\s*sorry\s*$", theorem_code.strip(), re.DOTALL)

    # If model returned a theorem/lemma/example wrapper, extract only proof body.
    # This mirrors the robust extraction strategy used in run_llms.py.
    if re.search(r"\b(theorem|lemma|example)\b", gen):
        m_decl = re.search(r"\b(theorem|lemma|example)\b.*?:=\s*by", gen, flags=re.DOTALL)
        if m_decl:
            gen = gen[m_decl.end() :].strip()

    # Some models prepend a leading `by` before tactics.
    gen = re.sub(r"^\s*by\s+", "", gen)
    # Drop residual trailing sorry if present.
    gen = re.sub(r"\bsorry\s*$", "", gen).strip()

    # Model echoed preamble + stub but no proof tactics — do not treat as full file.
    if sorry_m and not has_proof_after_by(gen):
        prefix = sorry_m.group(1)
        # Sometimes only tactic lines appear (no theorem wrapper).
        if not gen.strip().startswith("theorem ") and not gen.strip().startswith("import"):
            indented = normalize_proof_indent_for_splice(gen)
            return prefix + "\n" + indented, "body_inserted"
        return theorem_code.strip(), "no_proof_in_generation"

    if sorry_m:
        prefix = sorry_m.group(1)
        # Full snippet starting with theorem/imports after header strip.
        if gen.strip().startswith("theorem ") or gen.strip().startswith("import "):
            return gen, "full_theorem_generation"
        indented = normalize_proof_indent_for_splice(gen)
        return prefix + "\n" + indented, "body_inserted"

    if gen.strip().startswith("import ") or gen.strip().startswith("theorem "):
        return gen, "full_theorem_generation"
    return theorem_code.strip(), "no_sorry_pattern_found"


def _strip_trailing_sorry_after_by(theorem_code):
    """
    Remove a terminal `sorry` so the model is prompted to continue after `:= by`.
    Keeps theorem unchanged if no such pattern exists.
    """
    if not theorem_code:
        return theorem_code
    m = re.search(r"(.*:=\s*by)\s*sorry\s*$", theorem_code.strip(), re.DOTALL)
    if m:
        return m.group(1)
    return theorem_code.strip()


def _normalize_lot_lean_statement(lean4_theorem: str) -> str:
    """
    Match LeanOfThought-Official expectations: FL_statement may end with `sorry` after `:= by`.
    The LoT Prover strips a trailing `sorry` internally; we normalize so prompts match quick_start.ipynb.
    """
    if not lean4_theorem:
        return lean4_theorem
    s = lean4_theorem.strip()
    s = re.sub(r"\bsorry\s*$", "", s, flags=re.DOTALL).rstrip()
    return s


def _truncate_at_next_top_level_decl(generated_text: str) -> str:
    """
    Keep only the first theorem's worth of output: drop text starting at a second
    top-level `theorem` / `lemma` / `example` (models often continue with Gallian_2, ...).
    """
    if not generated_text:
        return generated_text
    m = re.search(r"\n\s*(?:theorem|lemma|example)\s+\w", generated_text)
    if m:
        return generated_text[: m.start()].rstrip()
    return generated_text


def _lot_search_success(verification, criterion):
    """criterion: 'pass' (upstream LoT_search) or 'complete' (no sorries / benchmark default)."""
    if criterion == "pass":
        return bool(verification.get("pass"))
    return bool(verification.get("complete"))


def _lot_prepare_and_verify_attempt(
    lean4_theorem,
    raw_piece,
    lake_path,
    lean_workspace,
    lot_skip_empty_verify,
):
    """
    One LoT proof string -> extracted full Lean + benchmark verification dict (for MA-LoT / corrector).
    Ensures synthetic failures include ``verified_code`` for Corrector prompts.
    """
    if not isinstance(raw_piece, str) or raw_piece == -1:
        raw_text = ""
    else:
        raw_text = raw_piece
    gen_lean, diag = extract_lot_proof_from_model_output(raw_text, return_diagnostics=True)
    theorem_filled, generation_status = _replace_sorry_with_generated_body(
        lean4_theorem, gen_lean, preextracted=True
    )
    if not raw_text:
        generation_status = "empty_raw_output"
    elif not (gen_lean or "").strip():
        generation_status = "extraction_empty"
    extracted = DEFAULT_HEADER.strip() + "\n\n" + theorem_filled.strip()
    if not raw_text:
        verification = {
            "pass": False,
            "complete": False,
            "errors": [{"severity": "error", "data": "empty_raw_output"}],
            "verify_time": 0,
            "verified_code": extracted,
            "warnings": [],
            "sorries": [],
        }
    elif lot_skip_empty_verify and is_empty_proof_body_after_by(theorem_filled):
        verification = {
            "pass": False,
            "complete": False,
            "errors": [{"severity": "error", "data": "skipped_verify_empty_proof_body"}],
            "verify_time": 0,
            "verified_code": extracted,
            "warnings": [],
            "sorries": [],
        }
    else:
        verification = verify_lean4_file(extracted, lake_path=lake_path, lean_workspace=lean_workspace, header="")
    return {
        "raw_text": raw_text,
        "extracted": extracted,
        "theorem_filled": theorem_filled,
        "generation_status": generation_status,
        "diag": diag,
        "verification": verification,
    }


def _run_lean_of_thought_ma_search(
    problems,
    results_dir,
    limit,
    lake_path,
    lean_workspace,
    prover,
    **kwargs,
):
    """
    Replicate LeanOfThought-Official ``LoT_search_single_thm`` control flow using
    ``verify_lean4_file`` (--lake-path / --lean-workspace). Prover and corrector calls
    stay in the upstream repo; verification uses the benchmark REPL.
    """
    lot_max_tokens = int(kwargs.get("lot_max_tokens", DEFAULT_LOT_MA_SEARCH_MAX_TOKENS))
    lot_longcot = kwargs.get("lot_longcot_control", False)
    lot_proof_num = max(1, int(kwargs.get("lot_proof_num", DEFAULT_LOT_PROOF_NUM)))
    lot_batch_size = max(1, int(kwargs.get("lot_batch_size", DEFAULT_LOT_BATCH_SIZE)))
    lot_temperature = float(kwargs.get("lot_temperature", 0.8))
    lot_top_p = float(kwargs.get("lot_top_p", 0.8))
    lot_repetition_penalty = float(kwargs.get("lot_repetition_penalty", 1.0))
    lot_system_prompt = kwargs.get("lot_system_prompt")
    lot_system_prompt_file = kwargs.get("lot_system_prompt_file")
    if lot_system_prompt_file and os.path.isfile(lot_system_prompt_file):
        with open(lot_system_prompt_file, "r", encoding="utf-8") as sf:
            lot_system_prompt = sf.read().strip()
    lot_skip_empty_verify = kwargs.get("lot_skip_empty_verify", True)
    lot_max_search_depth = max(0, int(kwargs.get("lot_max_search_depth", DEFAULT_LOT_MAX_SEARCH_DEPTH)))
    lot_correction_num_per_proof = max(1, int(kwargs.get("lot_correction_num_per_proof", DEFAULT_LOT_CORRECTION_NUM_PER_PROOF)))
    lot_correction_batch_size = max(1, int(kwargs.get("lot_correction_batch_size", DEFAULT_LOT_CORRECTION_BATCH_SIZE)))
    lot_search_success = kwargs.get("lot_search_success", "complete")
    if lot_search_success not in ("pass", "complete"):
        raise ValueError("lot_search_success must be 'pass' or 'complete'")

    results_path = os.path.join(results_dir, "results.jsonl")
    raw_dir = os.path.join(results_dir, "raw_outputs")
    prompt_dir = os.path.join(results_dir, "prompts")
    thought_dir = os.path.join(results_dir, "thoughts")
    search_trace_dir = os.path.join(results_dir, "lot_search_traces")
    os.makedirs(raw_dir, exist_ok=True)
    os.makedirs(prompt_dir, exist_ok=True)
    os.makedirs(thought_dir, exist_ok=True)
    os.makedirs(search_trace_dir, exist_ok=True)

    passed = 0
    for i, task in enumerate(problems):
        if limit is not None and i >= limit:
            break
        task_id = task.get("id", i)
        lean4_theorem = task["lean4_theorem"]
        problem_nl = (task.get("problem") or "").strip()
        lean_for_lot = _normalize_lot_lean_statement(lean4_theorem)
        model_input = (
            "MA-LoT search (benchmark verify_lean4_file; same control flow as LoT_search_single_thm).\n\n"
            "Lean_statement (normalized):\n"
            f"{lean_for_lot}\n\n"
            f"NL_statement:\n{problem_nl}\n\n"
            f"proof_num={lot_proof_num} batch_size={lot_batch_size} max_tokens={lot_max_tokens} "
            f"max_search_depth={lot_max_search_depth} correction_num_per_proof={lot_correction_num_per_proof} "
            f"correction_batch_size={lot_correction_batch_size} success={lot_search_success}\n"
        )
        prompt_path = os.path.join(prompt_dir, f"{task_id}.txt")
        with open(prompt_path, "w", encoding="utf-8") as pf:
            pf.write(model_input)

        trace = {"task_id": task_id, "initial": [], "correction_rounds": []}
        generation_error = None
        proofs = []
        long_cot_list = []
        try:
            prover_kw = dict(
                Lean_statement=lean_for_lot,
                NL_statement=problem_nl,
                proof_num=lot_proof_num,
                batch_size=lot_batch_size,
                temperature=lot_temperature,
                top_p=lot_top_p,
                repetition_penalty=lot_repetition_penalty,
                max_tokens=lot_max_tokens,
                print_result=False,
                LongCoT_control=lot_longcot,
                LongCoT_begin_sign="<Thought>",
                LongCoT_stop_sign="</Thought>",
                output_begin_sign="<Output>",
                return_LongCoT_content=True,
            )
            if lot_system_prompt:
                prover_kw["system_prompt"] = lot_system_prompt
            proofs, long_cot_list = prover.run_prover_single_theorem(**prover_kw)
        except Exception as e:
            generation_error = str(e)
            proofs = []
            long_cot_list = []

        if not isinstance(proofs, list):
            proofs = []
        if not isinstance(long_cot_list, list):
            long_cot_list = []

        eval_results = []
        winning_idx = None
        winning_phase = None
        winning_depth = None
        winning_verification = None
        winning_extracted = None
        winning_generation_status = None
        winning_diag = None
        winning_raw_path = None
        winning_thought_path = None

        for j, raw_piece in enumerate(proofs):
            raw_path = os.path.join(raw_dir, f"{task_id}_init_{j}.txt")
            thought_path = os.path.join(thought_dir, f"{task_id}_init_{j}.txt")
            long_cot_text = long_cot_list[j] if j < len(long_cot_list) else ""
            with open(raw_path, "w", encoding="utf-8") as rf:
                piece = raw_piece if isinstance(raw_piece, str) and raw_piece != -1 else ""
                rf.write(piece or "")
            with open(thought_path, "w", encoding="utf-8") as tf:
                tf.write(long_cot_text or "")

            prep = _lot_prepare_and_verify_attempt(
                lean4_theorem,
                raw_piece,
                lake_path,
                lean_workspace,
                lot_skip_empty_verify,
            )
            ver = prep["verification"]
            eval_results.append(ver)
            att = {
                "phase": "initial",
                "attempt_index": j,
                "generation_status": prep["generation_status"],
                "pass": ver.get("pass", False),
                "complete": ver.get("complete", False),
                "errors": ver.get("errors", []),
                "verify_time": ver.get("verify_time", 0),
                "extraction_diagnostics": prep["diag"],
                "model_output_path": raw_path,
                "lot_thought_path": thought_path,
            }
            trace["initial"].append(att)

            if winning_idx is None and _lot_search_success(ver, lot_search_success):
                winning_idx = j
                winning_phase = "initial"
                winning_depth = None
                winning_verification = ver
                winning_extracted = prep["extracted"]
                winning_generation_status = prep["generation_status"]
                winning_diag = prep["diag"]
                winning_raw_path = raw_path
                winning_thought_path = thought_path

        if winning_idx is None and eval_results and lot_max_search_depth > 0:
            for depth in range(lot_max_search_depth):
                if not eval_results:
                    break
                try:
                    corrected_theorems, corrected_long_cot = prover.run_corrector_single_theorem(
                        Lean_statement=lean_for_lot,
                        NL_statement=problem_nl,
                        eval_results=eval_results,
                        correction_num=lot_correction_num_per_proof,
                        temperature=lot_temperature,
                        top_p=lot_top_p,
                        repetition_penalty=lot_repetition_penalty,
                        max_tokens=lot_max_tokens,
                        batch_size=lot_correction_batch_size,
                        print_result=False,
                        LongCoT_control=lot_longcot,
                        LongCoT_begin_sign="<Thought>",
                        LongCoT_stop_sign="</Thought>",
                        output_begin_sign="<Output>",
                        return_LongCoT_content=True,
                    )
                except Exception as e:
                    trace["correction_rounds"].append({"depth": depth, "error": str(e), "attempts": []})
                    break
                if not isinstance(corrected_theorems, list):
                    corrected_theorems = []
                if not isinstance(corrected_long_cot, list):
                    corrected_long_cot = []
                round_attempts = []
                for k, raw_piece in enumerate(corrected_theorems):
                    raw_path = os.path.join(raw_dir, f"{task_id}_c{depth}_{k}.txt")
                    thought_path = os.path.join(thought_dir, f"{task_id}_c{depth}_{k}.txt")
                    lc = corrected_long_cot[k] if k < len(corrected_long_cot) else ""
                    with open(raw_path, "w", encoding="utf-8") as rf:
                        p = raw_piece if isinstance(raw_piece, str) and raw_piece != -1 else ""
                        rf.write(p or "")
                    with open(thought_path, "w", encoding="utf-8") as tf:
                        tf.write(lc or "")
                    prep = _lot_prepare_and_verify_attempt(
                        lean4_theorem,
                        raw_piece,
                        lake_path,
                        lean_workspace,
                        lot_skip_empty_verify,
                    )
                    ver = prep["verification"]
                    round_attempts.append(
                        {
                            "k": k,
                            "generation_status": prep["generation_status"],
                            "pass": ver.get("pass", False),
                            "complete": ver.get("complete", False),
                            "errors": ver.get("errors", []),
                            "verify_time": ver.get("verify_time", 0),
                            "extraction_diagnostics": prep["diag"],
                            "model_output_path": raw_path,
                            "lot_thought_path": thought_path,
                        }
                    )
                    if winning_idx is None and _lot_search_success(ver, lot_search_success):
                        winning_idx = k
                        winning_phase = "correction"
                        winning_depth = depth
                        winning_verification = ver
                        winning_extracted = prep["extracted"]
                        winning_generation_status = prep["generation_status"]
                        winning_diag = prep["diag"]
                        winning_raw_path = raw_path
                        winning_thought_path = thought_path
                trace["correction_rounds"].append({"depth": depth, "attempts": round_attempts})
                if winning_idx is not None:
                    break

        if winning_extracted is None:
            if proofs:
                j = len(proofs) - 1
                raw_piece = proofs[j]
                prep = _lot_prepare_and_verify_attempt(
                    lean4_theorem,
                    raw_piece,
                    lake_path,
                    lean_workspace,
                    lot_skip_empty_verify,
                )
                winning_extracted = prep["extracted"]
                winning_verification = prep["verification"]
                winning_generation_status = prep["generation_status"]
                winning_diag = prep["diag"]
                winning_raw_path = os.path.join(raw_dir, f"{task_id}_init_{j}.txt")
                winning_thought_path = os.path.join(thought_dir, f"{task_id}_init_{j}.txt")
            else:
                winning_extracted = DEFAULT_HEADER.strip() + "\n\n" + lean4_theorem.strip()
                winning_verification = {
                    "pass": False,
                    "complete": False,
                    "errors": [{"severity": "error", "data": generation_error or "no_proof_output"}],
                    "verify_time": 0,
                    "verified_code": winning_extracted,
                    "warnings": [],
                    "sorries": [],
                }
                winning_generation_status = "empty_raw_output"
                winning_diag = {
                    "had_output_tag": False,
                    "unclosed_output_fallback": False,
                    "best_block_index": None,
                    "extracted_proof_nonempty": False,
                }
                winning_raw_path = os.path.join(raw_dir, f"{task_id}_init_0.txt")
                winning_thought_path = os.path.join(thought_dir, f"{task_id}_init_0.txt")
                with open(winning_raw_path, "w", encoding="utf-8") as rf:
                    rf.write("")
                with open(winning_thought_path, "w", encoding="utf-8") as tf:
                    tf.write("")

        extracted_path = write_extracted_for_verification(results_dir, task_id, winning_extracted or "")
        if winning_verification and _lot_search_success(winning_verification, lot_search_success):
            passed += 1

        trace_path = os.path.join(search_trace_dir, f"{task_id}.json")
        with open(trace_path, "w", encoding="utf-8") as tf:
            json.dump(trace, tf, ensure_ascii=False, indent=2)

        lot_pass_at_k_initial = any(
            _lot_search_success(eval_results[m], lot_search_success) for m in range(len(eval_results))
        )
        lot_pass_at_k = lot_pass_at_k_initial
        for cr in trace.get("correction_rounds", []):
            for a in cr.get("attempts", []):
                if _lot_search_success(
                    {"pass": a.get("pass"), "complete": a.get("complete")},
                    lot_search_success,
                ):
                    lot_pass_at_k = True

        raw_count = 0
        if winning_raw_path and os.path.isfile(winning_raw_path):
            with open(winning_raw_path, encoding="utf-8") as wf:
                raw_count = len(wf.read())

        record = {
            "id": task_id,
            "source_id": task.get("source_id"),
            "task_type": task.get("task_type", "main"),
            "lot_ma_search": True,
            "generation_status": winning_generation_status,
            "pass": winning_verification.get("pass", False) if winning_verification else False,
            "complete": winning_verification.get("complete", False) if winning_verification else False,
            "verify_time": winning_verification.get("verify_time") if winning_verification else 0,
            "errors": winning_verification.get("errors", []) if winning_verification else [],
            "model_output_path": winning_raw_path,
            "model_input_path": prompt_path,
            "extracted_for_verification_path": extracted_path,
            "lot_thought_path": winning_thought_path,
            "lot_longcot_control": lot_longcot,
            "lot_max_tokens": lot_max_tokens,
            "lot_proof_num_requested": lot_proof_num,
            "lot_batch_size": lot_batch_size,
            "lot_max_search_depth": lot_max_search_depth,
            "lot_correction_num_per_proof": lot_correction_num_per_proof,
            "lot_correction_batch_size": lot_correction_batch_size,
            "lot_search_success_criterion": lot_search_success,
            "lot_winning_phase": winning_phase,
            "lot_winning_depth": winning_depth,
            "lot_winning_attempt_index": winning_idx,
            "lot_pass_at_k": lot_pass_at_k,
            "extraction_diagnostics": winning_diag,
            "raw_output_char_count": raw_count,
            "lot_temperature": lot_temperature,
            "lot_top_p": lot_top_p,
            "lot_repetition_penalty": lot_repetition_penalty,
            "lot_skip_empty_verify": lot_skip_empty_verify,
            "lot_system_prompt_overridden": bool(lot_system_prompt),
            "lot_search_trace_path": trace_path,
            "generated_preview": (
                (winning_extracted[:500] + "...")
                if winning_extracted and len(winning_extracted) > 500
                else (winning_extracted or "")
            ),
        }
        with open(results_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    prover.scheduler.close()
    total = min(len(problems), limit) if limit else len(problems)
    print(f"LeanOfThought MA-LoT search: {passed}/{total} success ({lot_search_success})")
    return passed, total



# ---------- DeepSeek-Prover-V1.5 (vLLM) ----------
def run_deepseek_prover_v1_5(problems, results_dir, limit=None, lake_path=None, lean_workspace=None, **kwargs):
    try:
        import torch
        from vllm import LLM, SamplingParams
    except ImportError as e:
        raise RuntimeError("DeepSeek-Prover-V1.5 requires vLLM and transformers. Install with: pip install vllm transformers") from e

    model_name = kwargs.get("model_id", "deepseek-ai/DeepSeek-Prover-V1.5-RL")
    prompt_style = kwargs.get("deepseek_prompt_style", "non_cot")
    if prompt_style not in ("non_cot", "cot"):
        raise ValueError("deepseek_prompt_style must be 'non_cot' or 'cot'")
    prompt_start = DEEPSEEK_V15_PROMPT_COT if prompt_style == "cot" else DEEPSEEK_V15_PROMPT_NON_COT
    paper_post_process = bool(kwargs.get("paper_post_process", False))
    vllm_batch_size = max(1, int(kwargs.get("vllm_batch_size", 1)))
    num_samples = max(1, int(kwargs.get("deepseek_num_samples", 32)))

    model = LLM(model=model_name, max_num_batched_tokens=8192, seed=1, trust_remote_code=True)
    sampling_params = SamplingParams(temperature=1.0, max_tokens=2048, top_p=0.95, n=num_samples)
    truncate_extra = kwargs.get("truncate_extra_decls", True)

    results_path = os.path.join(results_dir, "results.jsonl")
    raw_dir = os.path.join(results_dir, "raw_outputs")
    prompt_dir = os.path.join(results_dir, "prompts")
    os.makedirs(raw_dir, exist_ok=True)
    os.makedirs(prompt_dir, exist_ok=True)
    subset = problems if limit is None else problems[:limit]
    total = len(subset)
    prepared = []
    for i, task in enumerate(subset):
        lean4_theorem = task["lean4_theorem"]
        prompt_theorem = _strip_trailing_sorry_after_by(lean4_theorem)
        code_prefix = DEFAULT_HEADER.strip() + "\n\n" + prompt_theorem
        model_input = prompt_start + code_prefix
        prepared.append((i, task, model_input))

    try:
        from tqdm import tqdm as _tqdm_cls
    except ImportError:
        _tqdm_cls = None
    pbar = (
        _tqdm_cls(total=total, desc="DeepSeek-Prover-V1.5", unit="problem", file=sys.stderr)
        if _tqdm_cls is not None
        else None
    )
    passed = 0
    done_idx = 0

    def _process_one(i, task, model_input, raw_candidates):
        nonlocal passed, done_idx
        lean4_theorem = task["lean4_theorem"]
        task_id = task.get("id", i)
        if not raw_candidates:
            raw_candidates = [""]
        chosen_idx = 0
        chosen_raw = ""
        chosen_proc = ""
        chosen_generation_status = "empty"
        chosen_extracted = DEFAULT_HEADER.strip() + "\n\n" + lean4_theorem.strip()
        chosen_verification = {
            "pass": False,
            "complete": False,
            "verify_time": 0.0,
            "errors": [],
        }
        deepseek_pass_at_k = False
        first_nonempty_candidate = None
        best_nonempty_candidate = None
        best_nonempty_score = -1
        longest_raw_nonempty = None
        verify_time_sum = 0.0
        for idx, cand in enumerate(raw_candidates):
            raw_text = cand or ""
            if raw_text.strip():
                if longest_raw_nonempty is None or len(raw_text.strip()) > len(longest_raw_nonempty.strip()):
                    longest_raw_nonempty = raw_text
            proc = _deepseek_v15_apply_paper_post_process(raw_text) if paper_post_process else raw_text
            # Guard: if paper post-process collapses a non-empty candidate to empty, keep raw text.
            if paper_post_process and not proc.strip() and raw_text.strip():
                proc = raw_text
            if truncate_extra:
                proc = _truncate_at_next_top_level_decl(proc)
            theorem_filled, generation_status = _replace_sorry_with_generated_body(lean4_theorem, proc)
            extracted = DEFAULT_HEADER.strip() + "\n\n" + theorem_filled.strip()
            start = time.time()
            verification = verify_lean4_file(extracted, lake_path=lake_path, lean_workspace=lean_workspace, header="")
            verify_time_sum += time.time() - start
            if verification.get("complete"):
                deepseek_pass_at_k = True
            if first_nonempty_candidate is None and proc.strip():
                first_nonempty_candidate = (
                    idx,
                    raw_text,
                    proc,
                    generation_status,
                    extracted,
                    verification,
                )
            if proc.strip():
                score = int(verification.get("complete", False)) * 1_000_000 + len(proc.strip())
                if score > best_nonempty_score:
                    best_nonempty_score = score
                    best_nonempty_candidate = (
                        idx,
                        raw_text,
                        proc,
                        generation_status,
                        extracted,
                        verification,
                    )
            if idx == 0:
                chosen_raw = raw_text
                chosen_proc = proc
                chosen_generation_status = generation_status
                chosen_extracted = extracted
                chosen_verification = verification
            if verification.get("complete"):
                chosen_idx = idx
                chosen_raw = raw_text
                chosen_proc = proc
                chosen_generation_status = generation_status
                chosen_extracted = extracted
                chosen_verification = verification
        if chosen_verification.get("complete"):
            pass
        elif best_nonempty_candidate is not None:
            (
                chosen_idx,
                chosen_raw,
                chosen_proc,
                chosen_generation_status,
                chosen_extracted,
                chosen_verification,
            ) = best_nonempty_candidate
        elif first_nonempty_candidate is not None:
            (
                chosen_idx,
                chosen_raw,
                chosen_proc,
                chosen_generation_status,
                chosen_extracted,
                chosen_verification,
            ) = first_nonempty_candidate
        elif longest_raw_nonempty is not None:
            # Final fallback: never write an empty raw output if model produced any non-empty sample.
            chosen_raw = longest_raw_nonempty
            chosen_proc = longest_raw_nonempty
            theorem_filled, generation_status = _replace_sorry_with_generated_body(lean4_theorem, chosen_proc)
            chosen_generation_status = generation_status
            chosen_extracted = DEFAULT_HEADER.strip() + "\n\n" + theorem_filled.strip()
            chosen_verification = verify_lean4_file(
                chosen_extracted,
                lake_path=lake_path,
                lean_workspace=lean_workspace,
                header="",
            )
        if not chosen_raw.strip():
            # Absolute safety net for file content; preserves traceability even when every sample is empty/whitespace.
            chosen_raw = "<EMPTY_GENERATION>"
        extracted_path = write_extracted_for_verification(results_dir, task_id, chosen_extracted)
        raw_output_path = os.path.join(raw_dir, f"{task_id}.txt")
        prompt_path = os.path.join(prompt_dir, f"{task_id}.txt")
        with open(raw_output_path, "w", encoding="utf-8") as rf:
            rf.write(chosen_raw or "")
        with open(prompt_path, "w", encoding="utf-8") as pf:
            pf.write(model_input)
        if chosen_verification.get("complete"):
            passed += 1
        record = {
            "id": task_id,
            "source_id": task.get("source_id"),
            "task_type": task.get("task_type", "main"),
            "deepseek_prompt_style": prompt_style,
            "deepseek_paper_post_process": paper_post_process,
            "deepseek_num_samples": num_samples,
            "deepseek_chosen_sample_index": chosen_idx,
            "deepseek_pass_at_k": deepseek_pass_at_k,
            "deepseek_k": num_samples,
            "vllm_batch_size": vllm_batch_size,
            "generation_status": chosen_generation_status,
            # For benchmark reporting, use ``complete`` semantics (no sorries) as ``pass``.
            "pass": chosen_verification.get("complete", False),
            "complete": chosen_verification.get("complete", False),
            "verify_time": verify_time_sum,
            "errors": chosen_verification.get("errors", []),
            "model_output_path": raw_output_path,
            "model_input_path": prompt_path,
            "extracted_for_verification_path": extracted_path,
            "raw_generation_preview": (chosen_proc[:500] + "...") if len(chosen_proc) > 500 else chosen_proc,
            "generated_preview": (chosen_extracted[:500] + "...") if len(chosen_extracted) > 500 else chosen_extracted,
        }
        with open(results_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        done_idx += 1
        if pbar is not None:
            pbar.update(1)
            pbar.set_postfix(id=str(task_id), ok=verification.get("complete"), passed=passed)
        else:
            print(
                f"[{done_idx}/{total}] id={task_id} complete={verification.get('complete')} "
                f"passed_so_far={passed}",
                file=sys.stderr,
                flush=True,
            )

    for b0 in range(0, len(prepared), vllm_batch_size):
        chunk = prepared[b0 : b0 + vllm_batch_size]
        batch_inputs = [c[2] for c in chunk]
        try:
            outputs = model.generate(batch_inputs, sampling_params, use_tqdm=False)
        except Exception:
            outputs = None
        for j, (i, task, model_input) in enumerate(chunk):
            if outputs is not None and j < len(outputs) and outputs[j].outputs:
                raw_candidates = [o.text for o in outputs[j].outputs]
            else:
                raw_candidates = []
            _process_one(i, task, model_input, raw_candidates)

    if pbar is not None:
        pbar.close()
    print(f"DeepSeek-Prover-V1.5: {passed}/{total} complete")
    return passed, total


# ---------- DeepSeek-Prover-V2 (Transformers) ----------
def run_deepseek_prover_v2(problems, results_dir, limit=None, lake_path=None, lean_workspace=None, **kwargs):
    try:
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer
    except ImportError as e:
        raise RuntimeError("DeepSeek-Prover-V2 requires transformers and torch.") from e

    model_id = kwargs.get("model_id", "deepseek-ai/DeepSeek-Prover-V2-7B")
    tokenizer = AutoTokenizer.from_pretrained(model_id, trust_remote_code=True)
    load_kw = hf_causal_lm_from_pretrained_kwargs("bfloat16")
    print(f"[hf] Loading DeepSeek-Prover-V2 weights: {model_id} {load_kw}", file=sys.stderr, flush=True)
    try:
        model = AutoModelForCausalLM.from_pretrained(model_id, trust_remote_code=True, **load_kw)
    except torch.cuda.OutOfMemoryError as e:
        raise RuntimeError(
            "CUDA OOM while loading DeepSeek-Prover-V2. "
            "Try selecting a less busy GPU via --cuda-visible-devices (e.g. --cuda-visible-devices 0), "
            "or free GPU memory and retry."
        ) from e

    # Match DeepSeek-Prover-V1.5: short instruction + open ```lean4 block (no closing fence);
    # model continues with proof tactics only.
    prompt_start = "Complete the following Lean 4 code:\n\n```lean4\n"
    results_path = os.path.join(results_dir, "results.jsonl")
    raw_dir = os.path.join(results_dir, "raw_outputs")
    prompt_dir = os.path.join(results_dir, "prompts")
    os.makedirs(raw_dir, exist_ok=True)
    os.makedirs(prompt_dir, exist_ok=True)
    truncate_extra = kwargs.get("truncate_extra_decls", True)
    num_samples = max(1, int(kwargs.get("deepseek_num_samples", 32)))
    passed = 0
    for i, task in enumerate(problems):
        if limit is not None and i >= limit:
            break
        task_id = task.get("id", i)
        lean4_theorem = task["lean4_theorem"]
        prompt_theorem = _strip_trailing_sorry_after_by(lean4_theorem)
        code_prefix = DEFAULT_HEADER.strip() + "\n\n" + prompt_theorem.strip()
        model_input = prompt_start + code_prefix
        chat = [{"role": "user", "content": model_input}]
        inputs = tokenizer.apply_chat_template(
            chat,
            tokenize=True,
            add_generation_prompt=True,
            return_tensors="pt",
            return_dict=True,
        )
        inputs = {k: v.to(model.device) for k, v in inputs.items()}
        input_len = inputs["input_ids"].shape[1]
        raw_candidates = []
        try:
            pad_token_id = tokenizer.pad_token_id
            if pad_token_id is None:
                pad_token_id = tokenizer.eos_token_id
            # Align with vLLM SamplingParams for v1.5: temperature=1.0, top_p=0.95, max_tokens=2048
            gen_kw = dict(
                max_new_tokens=kwargs.get("max_new_tokens", 2048),
                do_sample=True,
                temperature=kwargs.get("temperature", 1.0),
                top_p=kwargs.get("top_p", 0.95),
                pad_token_id=pad_token_id,
            )
            if num_samples > 1:
                gen_kw["num_return_sequences"] = num_samples
            outputs = model.generate(**inputs, **gen_kw)
            for row in range(outputs.shape[0]):
                gen_ids = outputs[row, input_len:]
                raw_candidates.append(tokenizer.decode(gen_ids, skip_special_tokens=True))
        except Exception:
            raw_candidates = [""]
        chosen_idx = 0
        chosen_raw = ""
        chosen_proc = ""
        chosen_generation_status = "empty"
        chosen_extracted = DEFAULT_HEADER.strip() + "\n\n" + lean4_theorem.strip()
        chosen_verification = {
            "pass": False,
            "complete": False,
            "verify_time": None,
            "errors": [],
        }
        verify_time_sum = 0.0
        for idx, raw_text in enumerate(raw_candidates or [""]):
            proc = raw_text
            if truncate_extra:
                proc = _truncate_at_next_top_level_decl(proc)
            theorem_filled, generation_status = _replace_sorry_with_generated_body(lean4_theorem, proc)
            extracted = DEFAULT_HEADER.strip() + "\n\n" + theorem_filled.strip()
            start = time.time()
            verification = verify_lean4_file(extracted, lake_path=lake_path, lean_workspace=lean_workspace, header="")
            verify_time_sum += time.time() - start
            if idx == 0:
                chosen_raw = raw_text
                chosen_proc = proc
                chosen_generation_status = generation_status
                chosen_extracted = extracted
                chosen_verification = verification
            if verification.get("complete"):
                chosen_idx = idx
                chosen_raw = raw_text
                chosen_proc = proc
                chosen_generation_status = generation_status
                chosen_extracted = extracted
                chosen_verification = verification
                break
        extracted_path = write_extracted_for_verification(results_dir, task_id, chosen_extracted)
        raw_output_path = os.path.join(raw_dir, f"{task_id}.txt")
        prompt_path = os.path.join(prompt_dir, f"{task_id}.txt")
        with open(raw_output_path, "w", encoding="utf-8") as rf:
            rf.write(chosen_raw or "")
        with open(prompt_path, "w", encoding="utf-8") as pf:
            pf.write(model_input)
        if chosen_verification.get("complete"):
            passed += 1
        record = {
            "id": task_id,
            "source_id": task.get("source_id"),
            "task_type": task.get("task_type", "main"),
            "deepseek_num_samples": num_samples,
            "deepseek_chosen_sample_index": chosen_idx,
            "generation_status": chosen_generation_status,
            "pass": chosen_verification.get("pass", False),
            "complete": chosen_verification.get("complete", False),
            "verify_time": verify_time_sum,
            "errors": chosen_verification.get("errors", []),
            "model_output_path": raw_output_path,
            "model_input_path": prompt_path,
            "extracted_for_verification_path": extracted_path,
            "raw_generation_preview": (chosen_proc[:500] + "...") if len(chosen_proc) > 500 else chosen_proc,
            "generated_preview": (chosen_extracted[:500] + "...") if len(chosen_extracted) > 500 else chosen_extracted,
        }
        with open(results_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    total = min(len(problems), limit) if limit else len(problems)
    print(f"DeepSeek-Prover-V2: {passed}/{total} complete")
    return passed, total


# ---------- InternLM-Math (Transformers, end-to-end) ----------
def run_internlm_math(problems, results_dir, limit=None, lake_path=None, lean_workspace=None, **kwargs):
    try:
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer
    except ImportError as e:
        raise RuntimeError("InternLM-Math requires transformers and torch.") from e

    model_id = kwargs.get("model_id", "internlm/internlm2-math-plus-7b")
    tokenizer = AutoTokenizer.from_pretrained(model_id, trust_remote_code=True)
    load_kw = hf_causal_lm_from_pretrained_kwargs("float16")
    print(f"[hf] Loading InternLM-Math weights: {model_id} {load_kw}", file=sys.stderr, flush=True)
    model = AutoModelForCausalLM.from_pretrained(model_id, trust_remote_code=True, **load_kw)

    # Same prompt shape as DeepSeek-Prover-V1.5: open ```lean4 fence, no closing fence; strip trailing sorry.
    prompt_start = "Complete the following Lean 4 code:\n\n```lean4\n"
    results_path = os.path.join(results_dir, "results.jsonl")
    raw_dir = os.path.join(results_dir, "raw_outputs")
    prompt_dir = os.path.join(results_dir, "prompts")
    os.makedirs(raw_dir, exist_ok=True)
    os.makedirs(prompt_dir, exist_ok=True)

    max_new_tokens = kwargs.get("max_new_tokens", 2048)
    temperature = kwargs.get("temperature", 1.0)
    top_p = kwargs.get("top_p", 0.95)
    do_sample = kwargs.get("do_sample", True)
    truncate_extra = kwargs.get("truncate_extra_decls", True)
    dev = next(model.parameters()).device

    passed = 0
    for i, task in enumerate(problems):
        if limit is not None and i >= limit:
            break
        task_id = task.get("id", i)
        lean4_theorem = task["lean4_theorem"]
        prompt_theorem = _strip_trailing_sorry_after_by(lean4_theorem)
        code_prefix = DEFAULT_HEADER.strip() + "\n\n" + prompt_theorem.strip()
        model_input = prompt_start + code_prefix
        inputs = tokenizer(model_input, return_tensors="pt")
        inputs = {k: v.to(dev) for k, v in inputs.items()}
        input_len = inputs["input_ids"].shape[1]
        pad_token_id = tokenizer.pad_token_id
        if pad_token_id is None:
            pad_token_id = tokenizer.eos_token_id
        try:
            gen_kw = dict(max_new_tokens=max_new_tokens, pad_token_id=pad_token_id)
            if do_sample:
                gen_kw.update(do_sample=True, temperature=temperature, top_p=top_p)
            else:
                gen_kw["do_sample"] = False
            outputs = model.generate(**inputs, **gen_kw)
            gen_ids = outputs[0, input_len:]
            raw_text = tokenizer.decode(gen_ids, skip_special_tokens=True)
        except Exception as e:
            raw_text = ""
        if truncate_extra:
            raw_text = _truncate_at_next_top_level_decl(raw_text)
        theorem_filled, generation_status = _replace_sorry_with_generated_body(lean4_theorem, raw_text)
        extracted = DEFAULT_HEADER.strip() + "\n\n" + theorem_filled.strip()
        extracted_path = write_extracted_for_verification(results_dir, task_id, extracted)
        raw_output_path = os.path.join(raw_dir, f"{task_id}.txt")
        prompt_path = os.path.join(prompt_dir, f"{task_id}.txt")
        with open(raw_output_path, "w", encoding="utf-8") as rf:
            rf.write(raw_text or "")
        with open(prompt_path, "w", encoding="utf-8") as pf:
            pf.write(model_input)
        start = time.time()
        verification = verify_lean4_file(extracted, lake_path=lake_path, lean_workspace=lean_workspace, header="")
        elapsed = time.time() - start
        if verification.get("complete"):
            passed += 1
        record = {
            "id": task_id,
            "source_id": task.get("source_id"),
            "task_type": task.get("task_type", "main"),
            "generation_status": generation_status,
            "pass": verification.get("pass", False),
            "complete": verification.get("complete", False),
            "verify_time": verification.get("verify_time", elapsed),
            "errors": verification.get("errors", []),
            "model_output_path": raw_output_path,
            "model_input_path": prompt_path,
            "extracted_for_verification_path": extracted_path,
            "raw_generation_preview": (raw_text[:500] + "...") if len(raw_text) > 500 else raw_text,
            "generated_preview": (extracted[:500] + "...") if len(extracted) > 500 else extracted,
        }
        with open(results_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    total = min(len(problems), limit) if limit else len(problems)
    print(f"InternLM-Math: {passed}/{total} complete")
    return passed, total


# ---------- InternLM2 / 2.5 Step-Prover (LeanDojo + vLLM best-first; arXiv:2410.15700 BF defaults) ----------
def run_internlm2_step_prover(problems, results_dir, limit=None, lake_path=None, lean_workspace=None, **kwargs):
    """
    Tactic-level best-first search with vLLM + LeanDojo (miniF2F-style JSONL only).

    Default hyperparameters match the miniF2F description in InternLM2.5-StepProver (arXiv:2410.15700):
    ``S=32`` samples per expansion, ``K=600`` iterations, ``T=0.7``.
    **Critic-guided search** from that paper is **not** implemented here (not present in public
    InternLM-Math ``minif2f`` scripts); this path is best-first (BF) only.

    **GitHub API:** LeanDojo queries GitHub for the Lean repo. Unauthenticated calls hit rate limits
    (403 on ``/repositories/.../branches``). Set ``export GITHUB_ACCESS_TOKEN=<PAT>`` before running
    (LeanDojo reads this env var; use a classic PAT with ``public_repo`` / read access).

    **Hugging Face:** Use ``--step-hf-force-download`` or ``INTERNLM_STEP_PROVER_HF_FORCE_DOWNLOAD=1``
    to pass ``force_download=True`` when loading the tokenizer (and vLLM when supported).
    """
    del lake_path, lean_workspace
    try:
        from tqdm import tqdm
    except ImportError:
        tqdm = None

    from internlm_step_prover_core import best_first_search, load_step_prover_vllm
    from lean_dojo import LeanGitRepo, Theorem

    variant = kwargs.get("step_prover_variant", "internlm2_5")
    model_id = kwargs.get("model_id")
    if not model_id:
        model_id = (
            "internlm/internlm2_5-step-prover"
            if variant == "internlm2_5"
            else "internlm/internlm2-step-prover"
        )
    tp = int(kwargs.get("step_tp_degree", 1))
    max_iters = int(kwargs.get("step_max_iters", 600))
    num_samples = int(kwargs.get("step_num_samples", 32))
    temperatures = kwargs.get("step_temperatures") or [0.7]
    if isinstance(temperatures, (int, float)):
        temperatures = [float(temperatures)]
    else:
        temperatures = [float(x) for x in temperatures]
    timeout = int(kwargs.get("step_timeout", 1200))
    max_tokens = int(kwargs.get("step_max_tokens", 256))
    early_stop = bool(kwargs.get("step_early_stop", False))
    step_hf_force_download = bool(kwargs.get("step_hf_force_download", False))

    core_variant = "internlm2" if variant == "internlm2" else "internlm2_5"

    subset = problems if limit is None else problems[:limit]
    if not subset:
        print("InternLM2 Step-Prover: 0 problems")
        return 0, 0

    rows = [p["minif2f_row"] for p in subset]
    urls = {r["url"] for r in rows}
    commits = {r["commit"] for r in rows}
    if len(urls) != 1 or len(commits) != 1:
        raise RuntimeError(
            "internlm2_step_prover expects a single LeanGitRepo (one url+commit) for all tasks, as in standard miniF2F JSONL."
        )

    print(
        f"[step-prover] model={model_id} variant={variant} max_iters={max_iters} num_samples={num_samples} "
        f"temperatures={temperatures} timeout={timeout}",
        file=sys.stderr,
        flush=True,
    )
    model, tokenizer = load_step_prover_vllm(model_id, tp_degree=tp, hf_force_download=step_hf_force_download)
    repo = LeanGitRepo(rows[0]["url"], rows[0]["commit"])

    results_path = os.path.join(results_dir, "results.jsonl")
    raw_dir = os.path.join(results_dir, "raw_traces")
    os.makedirs(raw_dir, exist_ok=True)

    n = len(subset)
    passed = 0
    iterator = subset
    if tqdm is not None:
        iterator = tqdm(subset, desc="InternLM2 Step-Prover", unit="thm")

    for task in iterator:
        row = task["minif2f_row"]
        task_id = task["id"]
        theorem = Theorem(repo, row["file_path"], row["full_name"])
        attempt_results = best_first_search(
            theorem,
            model,
            tokenizer,
            variant=core_variant,
            max_iters=max_iters,
            temperatures=temperatures,
            num_samples=num_samples,
            timeout=timeout,
            early_stop=early_stop,
            max_tokens=max_tokens,
        )
        success = any(a.get("success") for a in attempt_results)
        if success:
            passed += 1
        trace_path = os.path.join(raw_dir, f"{task_id}.json")
        with open(trace_path, "w", encoding="utf-8") as tf:
            json.dump(attempt_results, tf, ensure_ascii=False, indent=2)
        record = {
            "id": task_id,
            "source_id": task.get("source_id"),
            "task_type": "minif2f_step_prover",
            "success": success,
            "complete": success,
            "pass": success,
            "model_id": model_id,
            "step_prover_variant": variant,
            "step_max_iters": max_iters,
            "step_num_samples": num_samples,
            "step_temperatures": temperatures,
            "step_timeout": timeout,
            "step_max_tokens": max_tokens,
            "attempt_results_path": trace_path,
            "minif2f_full_name": row["full_name"],
            "minif2f_split": row.get("split"),
        }
        with open(results_path, "a", encoding="utf-8") as wf:
            wf.write(json.dumps(record, ensure_ascii=False) + "\n")

    print(f"InternLM2 Step-Prover: {passed}/{n} success")
    return passed, n


# ---------- Llemma (EleutherAI, Transformers — same Lean loop as InternLM-Math) ----------
def run_llemma(problems, results_dir, limit=None, lake_path=None, lean_workspace=None, **kwargs):
    try:
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer
    except ImportError as e:
        raise RuntimeError("Llemma requires transformers and torch.") from e

    model_id = kwargs.get("model_id", "EleutherAI/llemma_7b")
    tokenizer = AutoTokenizer.from_pretrained(model_id, trust_remote_code=True)
    load_kw = hf_causal_lm_from_pretrained_kwargs("float16")
    print(f"[hf] Loading Llemma weights: {model_id} {load_kw}", file=sys.stderr, flush=True)
    model = AutoModelForCausalLM.from_pretrained(model_id, trust_remote_code=True, **load_kw)

    prompt_start = "Complete the following Lean 4 code:\n\n```lean4\n"
    results_path = os.path.join(results_dir, "results.jsonl")
    raw_dir = os.path.join(results_dir, "raw_outputs")
    prompt_dir = os.path.join(results_dir, "prompts")
    os.makedirs(raw_dir, exist_ok=True)
    os.makedirs(prompt_dir, exist_ok=True)

    max_new_tokens = kwargs.get("max_new_tokens", 2048)
    temperature = kwargs.get("temperature", 1.0)
    top_p = kwargs.get("top_p", 0.95)
    do_sample = kwargs.get("do_sample", True)
    truncate_extra = kwargs.get("truncate_extra_decls", True)
    dev = next(model.parameters()).device

    passed = 0
    for i, task in enumerate(problems):
        if limit is not None and i >= limit:
            break
        task_id = task.get("id", i)
        lean4_theorem = task["lean4_theorem"]
        prompt_theorem = _strip_trailing_sorry_after_by(lean4_theorem)
        code_prefix = DEFAULT_HEADER.strip() + "\n\n" + prompt_theorem.strip()
        model_input = prompt_start + code_prefix
        inputs = tokenizer(model_input, return_tensors="pt")
        inputs = {k: v.to(dev) for k, v in inputs.items()}
        input_len = inputs["input_ids"].shape[1]
        pad_token_id = tokenizer.pad_token_id
        if pad_token_id is None:
            pad_token_id = tokenizer.eos_token_id
        try:
            gen_kw = dict(max_new_tokens=max_new_tokens, pad_token_id=pad_token_id)
            if do_sample:
                gen_kw.update(do_sample=True, temperature=temperature, top_p=top_p)
            else:
                gen_kw["do_sample"] = False
            outputs = model.generate(**inputs, **gen_kw)
            gen_ids = outputs[0, input_len:]
            raw_text = tokenizer.decode(gen_ids, skip_special_tokens=True)
        except Exception:
            raw_text = ""
        if truncate_extra:
            raw_text = _truncate_at_next_top_level_decl(raw_text)
        theorem_filled, generation_status = _replace_sorry_with_generated_body(lean4_theorem, raw_text)
        extracted = DEFAULT_HEADER.strip() + "\n\n" + theorem_filled.strip()
        extracted_path = write_extracted_for_verification(results_dir, task_id, extracted)
        raw_output_path = os.path.join(raw_dir, f"{task_id}.txt")
        prompt_path = os.path.join(prompt_dir, f"{task_id}.txt")
        with open(raw_output_path, "w", encoding="utf-8") as rf:
            rf.write(raw_text or "")
        with open(prompt_path, "w", encoding="utf-8") as pf:
            pf.write(model_input)
        start = time.time()
        verification = verify_lean4_file(extracted, lake_path=lake_path, lean_workspace=lean_workspace, header="")
        elapsed = time.time() - start
        if verification.get("complete"):
            passed += 1
        record = {
            "id": task_id,
            "source_id": task.get("source_id"),
            "task_type": task.get("task_type", "main"),
            "generation_status": generation_status,
            "pass": verification.get("pass", False),
            "complete": verification.get("complete", False),
            "verify_time": verification.get("verify_time", elapsed),
            "errors": verification.get("errors", []),
            "model_output_path": raw_output_path,
            "model_input_path": prompt_path,
            "extracted_for_verification_path": extracted_path,
            "raw_generation_preview": (raw_text[:500] + "...") if len(raw_text) > 500 else raw_text,
            "generated_preview": (extracted[:500] + "...") if len(extracted) > 500 else extracted,
        }
        with open(results_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    total = min(len(problems), limit) if limit else len(problems)
    print(f"Llemma: {passed}/{total} complete")
    return passed, total


# ---------- LeanOfThought (LoT_Prover from repo) ----------
def run_lean_of_thought(problems, results_dir, limit=None, lake_path=None, lean_workspace=None, **kwargs):
    lot_repo = kwargs.get("lean_of_thought_repo", "/export/jyuan98/LeanOfThought-Official")
    lot_gpu_memory_utilization = kwargs.get("lot_gpu_memory_utilization", 0.85)
    if lot_repo not in sys.path:
        sys.path.insert(0, lot_repo)
    try:
        from LoT_Prover import LoT_Prover
        from prover.lean.verifier import Lean4ServerScheduler
    except ImportError as e:
        raise RuntimeError(
            "LeanOfThought requires the LeanOfThought-Official repo on PYTHONPATH and its deps (vllm, etc.). "
            "Set --lean-of-thought-repo or run from that repo."
        ) from e

    model_id = kwargs.get("model_id", "RickyDeSkywalker/LoT-Solver")
    scheduler = Lean4ServerScheduler(max_concurrent_requests=2, timeout=120, memory_limit=-1, name="verifier")
    prover = LoT_Prover(
        model_id=model_id,
        scheduler=scheduler,
        gpu_memory_utilization=lot_gpu_memory_utilization,
    )

    if kwargs.get("lot_search"):
        return _run_lean_of_thought_ma_search(
            problems,
            results_dir,
            limit,
            lake_path,
            lean_workspace,
            prover,
            **kwargs,
        )

    results_path = os.path.join(results_dir, "results.jsonl")
    raw_dir = os.path.join(results_dir, "raw_outputs")
    prompt_dir = os.path.join(results_dir, "prompts")
    os.makedirs(raw_dir, exist_ok=True)
    os.makedirs(prompt_dir, exist_ok=True)
    lot_max_tokens = int(kwargs.get("lot_max_tokens", DEFAULT_LOT_MAX_TOKENS))
    lot_longcot = kwargs.get("lot_longcot_control", False)
    lot_batch_size = max(1, int(kwargs.get("lot_batch_size", DEFAULT_LOT_BATCH_SIZE)))
    thought_dir = os.path.join(results_dir, "thoughts")
    os.makedirs(thought_dir, exist_ok=True)

    lot_proof_num = max(1, int(kwargs.get("lot_proof_num", DEFAULT_LOT_PROOF_NUM)))
    lot_temperature = float(kwargs.get("lot_temperature", 0.8))
    lot_top_p = float(kwargs.get("lot_top_p", 0.8))
    lot_repetition_penalty = float(kwargs.get("lot_repetition_penalty", 1.0))
    lot_system_prompt = kwargs.get("lot_system_prompt")
    lot_system_prompt_file = kwargs.get("lot_system_prompt_file")
    if lot_system_prompt_file and os.path.isfile(lot_system_prompt_file):
        with open(lot_system_prompt_file, "r", encoding="utf-8") as sf:
            lot_system_prompt = sf.read().strip()
    lot_skip_empty_verify = kwargs.get("lot_skip_empty_verify", True)

    passed = 0
    for i, task in enumerate(problems):
        if limit is not None and i >= limit:
            break
        task_id = task.get("id", i)
        lean4_theorem = task["lean4_theorem"]
        problem_nl = (task.get("problem") or "").strip()
        lean_for_lot = _normalize_lot_lean_statement(lean4_theorem)
        model_input = (
            "Values passed to LoT_Prover.run_prover_single_theorem:\n\n"
            "NL_statement (informal problem only; name is taken from Lean by the repo):\n"
            f"{problem_nl}\n\n"
            "Lean_statement (normalized, trailing sorry removed):\n"
            f"{lean_for_lot}\n"
            f"\n(loT kwargs: proof_num={lot_proof_num}, batch_size={lot_batch_size}, temperature={lot_temperature}, "
            f"top_p={lot_top_p}, repetition_penalty={lot_repetition_penalty}, max_tokens={lot_max_tokens})\n"
        )
        generation_error = None
        proofs = []
        long_cot_list = []
        try:
            prover_kw = dict(
                Lean_statement=lean_for_lot,
                NL_statement=problem_nl,
                proof_num=lot_proof_num,
                batch_size=lot_batch_size,
                temperature=lot_temperature,
                top_p=lot_top_p,
                repetition_penalty=lot_repetition_penalty,
                max_tokens=lot_max_tokens,
                print_result=False,
                LongCoT_control=lot_longcot,
                LongCoT_begin_sign="<Thought>",
                LongCoT_stop_sign="</Thought>",
                output_begin_sign="<Output>",
                return_LongCoT_content=True,
            )
            if lot_system_prompt:
                prover_kw["system_prompt"] = lot_system_prompt
            proofs, long_cot_list = prover.run_prover_single_theorem(**prover_kw)
        except Exception as e:
            generation_error = str(e)
            proofs = []
            long_cot_list = []

        if not isinstance(proofs, list):
            proofs = []
        if not isinstance(long_cot_list, list):
            long_cot_list = []

        prompt_path = os.path.join(prompt_dir, f"{task_id}.txt")
        with open(prompt_path, "w", encoding="utf-8") as pf:
            pf.write(model_input)

        lot_attempts = []
        winning_idx = None
        winning_verification = None
        winning_extracted = None
        winning_generation_status = None
        winning_diag = None
        winning_raw_path = None
        winning_thought_path = None

        for j, raw_piece in enumerate(proofs):
            if not isinstance(raw_piece, str) or raw_piece == -1:
                raw_text = ""
            else:
                raw_text = raw_piece
            if lot_proof_num > 1:
                raw_output_path = os.path.join(raw_dir, f"{task_id}_attempt{j}.txt")
            else:
                raw_output_path = os.path.join(raw_dir, f"{task_id}.txt")
            with open(raw_output_path, "w", encoding="utf-8") as rf:
                rf.write(raw_text or "")

            long_cot_text = long_cot_list[j] if j < len(long_cot_list) else ""
            if lot_proof_num > 1:
                thought_path = os.path.join(thought_dir, f"{task_id}_attempt{j}.txt")
            else:
                thought_path = os.path.join(thought_dir, f"{task_id}.txt")
            with open(thought_path, "w", encoding="utf-8") as tf:
                tf.write(long_cot_text or "")

            gen_lean, diag = extract_lot_proof_from_model_output(raw_text, return_diagnostics=True)
            theorem_filled, generation_status = _replace_sorry_with_generated_body(
                lean4_theorem, gen_lean, preextracted=True
            )
            if not raw_text:
                generation_status = "empty_raw_output"
            elif not (gen_lean or "").strip():
                generation_status = "extraction_empty"

            extracted = DEFAULT_HEADER.strip() + "\n\n" + theorem_filled.strip()
            skip_reason = None
            if not raw_text:
                verification = {
                    "pass": False,
                    "complete": False,
                    "errors": [{"severity": "error", "data": "empty_raw_output"}],
                    "verify_time": 0,
                }
            elif lot_skip_empty_verify and is_empty_proof_body_after_by(theorem_filled):
                skip_reason = "skipped_verify_empty_proof_body"
                verification = {
                    "pass": False,
                    "complete": False,
                    "errors": [{"severity": "error", "data": skip_reason}],
                    "verify_time": 0,
                }
            else:
                verification = verify_lean4_file(extracted, lake_path=lake_path, lean_workspace=lean_workspace, header="")

            att = {
                "attempt_index": j,
                "generation_status": generation_status,
                "pass": verification.get("pass", False),
                "complete": verification.get("complete", False),
                "errors": verification.get("errors", []),
                "verify_time": verification.get("verify_time", 0),
                "extraction_diagnostics": diag,
                "raw_output_char_count": len(raw_text or ""),
                "model_output_path": raw_output_path,
                "lot_thought_path": thought_path,
                "skipped_verify": skip_reason is not None,
            }
            lot_attempts.append(att)

            if verification.get("complete"):
                winning_idx = j
                winning_verification = verification
                winning_extracted = extracted
                winning_generation_status = generation_status
                winning_diag = diag
                winning_raw_path = raw_output_path
                winning_thought_path = thought_path
                break

        if winning_idx is None and lot_attempts:
            last = lot_attempts[-1]
            winning_idx = last["attempt_index"]
            winning_generation_status = last["generation_status"]
            winning_diag = last["extraction_diagnostics"]
            winning_raw_path = last["model_output_path"]
            winning_thought_path = last["lot_thought_path"]
            j = last["attempt_index"]
            raw_piece = proofs[j] if j < len(proofs) else ""
            raw_text = raw_piece if isinstance(raw_piece, str) and raw_piece != -1 else ""
            gen_lean, _ = extract_lot_proof_from_model_output(raw_text, return_diagnostics=True)
            theorem_filled, _ = _replace_sorry_with_generated_body(lean4_theorem, gen_lean, preextracted=True)
            winning_extracted = DEFAULT_HEADER.strip() + "\n\n" + theorem_filled.strip()
            winning_verification = {
                "pass": last["pass"],
                "complete": last["complete"],
                "errors": last.get("errors", []),
                "verify_time": last.get("verify_time", 0),
            }

        if not lot_attempts:
            winning_extracted = DEFAULT_HEADER.strip() + "\n\n" + lean4_theorem.strip()
            winning_verification = {
                "pass": False,
                "complete": False,
                "errors": [{"severity": "error", "data": generation_error or "LeanOfThought produced no proof output."}],
                "verify_time": 0,
            }
            winning_generation_status = "empty_raw_output"
            winning_diag = {
                "had_output_tag": False,
                "unclosed_output_fallback": False,
                "best_block_index": None,
                "extracted_proof_nonempty": False,
            }
            winning_raw_path = os.path.join(raw_dir, f"{task_id}.txt")
            winning_thought_path = os.path.join(thought_dir, f"{task_id}.txt")
            with open(winning_raw_path, "w", encoding="utf-8") as rf:
                rf.write("")
            with open(winning_thought_path, "w", encoding="utf-8") as tf:
                tf.write("")

        extracted_path = write_extracted_for_verification(results_dir, task_id, winning_extracted or "")
        if winning_verification and winning_verification.get("complete"):
            passed += 1

        lot_pass_at_k = any(a.get("complete") for a in lot_attempts) if lot_attempts else False

        raw_count = 0
        if winning_raw_path and os.path.isfile(winning_raw_path):
            with open(winning_raw_path, encoding="utf-8") as wf:
                raw_count = len(wf.read())

        record = {
            "id": task_id,
            "source_id": task.get("source_id"),
            "task_type": task.get("task_type", "main"),
            "generation_status": winning_generation_status,
            "pass": winning_verification.get("pass", False) if winning_verification else False,
            "complete": winning_verification.get("complete", False) if winning_verification else False,
            "verify_time": winning_verification.get("verify_time") if winning_verification else 0,
            "errors": winning_verification.get("errors", []) if winning_verification else [],
            "model_output_path": winning_raw_path,
            "model_input_path": prompt_path,
            "extracted_for_verification_path": extracted_path,
            "lot_thought_path": winning_thought_path,
            "lot_longcot_control": lot_longcot,
            "lot_max_tokens": lot_max_tokens,
            "lot_proof_num_requested": lot_proof_num,
            "lot_batch_size": lot_batch_size,
            "lot_winning_attempt_index": winning_idx,
            "lot_attempts": lot_attempts,
            "lot_pass_at_k": lot_pass_at_k,
            "extraction_diagnostics": winning_diag,
            "raw_output_char_count": raw_count,
            "lot_temperature": lot_temperature,
            "lot_top_p": lot_top_p,
            "lot_repetition_penalty": lot_repetition_penalty,
            "lot_skip_empty_verify": lot_skip_empty_verify,
            "lot_system_prompt_overridden": bool(lot_system_prompt),
            "generated_preview": (
                (winning_extracted[:500] + "...")
                if winning_extracted and len(winning_extracted) > 500
                else (winning_extracted or "")
            ),
        }
        with open(results_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    prover.scheduler.close()
    total = min(len(problems), limit) if limit else len(problems)
    print(f"LeanOfThought: {passed}/{total} complete")
    return passed, total


MODELS = {
    "deepseek_prover_v1_5": run_deepseek_prover_v1_5,
    "deepseek_prover_v2": run_deepseek_prover_v2,
    "internlm_math": run_internlm_math,
    "internlm2_step_prover": run_internlm2_step_prover,
    "llemma": run_llemma,
    "lean_of_thought": run_lean_of_thought,
}


def main():
    parser = argparse.ArgumentParser(description="Run prover models on benchmark")
    parser.add_argument("--model", required=True, choices=list(MODELS.keys()), help="Model to run")
    parser.add_argument("--data-dir", default=DATA_DIR, help="Directory containing prover_problems.jsonl")
    parser.add_argument("--results-dir", default=RESULTS_DIR, help="Base directory for results")
    parser.add_argument("--limit", type=int, default=None, help="Limit number of problems (for testing)")
    parser.add_argument("--lake-path", default=None, help="Path to lake binary for verification")
    parser.add_argument("--lean-workspace", default=None, help="Path to mathlib4 workspace for verification")
    parser.add_argument("--model-id", default=None, help="Override model HuggingFace id")
    parser.add_argument(
        "--cuda-visible-devices",
        default=None,
        help="Set CUDA_VISIBLE_DEVICES for this run (e.g. '0' or '0,1')",
    )
    parser.add_argument("--lean-of-thought-repo", default="/export/jyuan98/LeanOfThought-Official", help="Path to LeanOfThought-Official repo")
    parser.add_argument(
        "--lot-gpu-memory-utilization",
        type=float,
        default=0.85,
        dest="lot_gpu_memory_utilization",
        help="(lean_of_thought) vLLM gpu_memory_utilization for LoT model loading",
    )
    parser.add_argument(
        "--lot-max-tokens",
        type=int,
        default=None,
        dest="lot_max_tokens",
        help=(
            "(lean_of_thought) Max tokens (prompt+output vLLM budget). Default: 2048 single-shot, 8192 with "
            "`--lot-search` (matches LoT_Prover / LoT_search_single_thm). Override e.g. 4096 for quick_start parity."
        ),
    )
    parser.add_argument(
        "--lot-longcot",
        action="store_true",
        dest="lot_longcot",
        help="(lean_of_thought) Enable two-phase LongCoT (<Thought> then <Output>); default off (upstream API default)",
    )
    parser.add_argument(
        "--lot-temperature",
        type=float,
        default=0.8,
        dest="lot_temperature",
        help="(lean_of_thought) Sampling temperature passed to LoT_Prover (default 0.8)",
    )
    parser.add_argument(
        "--lot-top-p",
        type=float,
        default=0.8,
        dest="lot_top_p_lot",
        help="(lean_of_thought) Top-p passed to LoT_Prover (default 0.8)",
    )
    parser.add_argument(
        "--lot-proof-num",
        type=int,
        default=DEFAULT_LOT_PROOF_NUM,
        dest="lot_proof_num",
        help=(
            "(lean_of_thought) proof_num; first successful sample wins (complete or pass per mode). "
            f"Default {DEFAULT_LOT_PROOF_NUM} matches LoT_Prover. Batch size from --lot-batch-size (default 4)."
        ),
    )
    parser.add_argument(
        "--lot-repetition-penalty",
        type=float,
        default=1.0,
        dest="lot_repetition_penalty",
        help="(lean_of_thought) Repetition penalty for LoT generation",
    )
    parser.add_argument(
        "--lot-system-prompt-file",
        default=None,
        dest="lot_system_prompt_file",
        help="(lean_of_thought) Optional path to a text file whose contents replace the default LoT system prompt",
    )
    parser.add_argument(
        "--no-lot-skip-empty-verify",
        action="store_true",
        dest="no_lot_skip_empty_verify",
        help="(lean_of_thought) Always run Lean even when proof body after 'by' is empty (default: skip REPL)",
    )
    parser.add_argument(
        "--lot-search",
        action="store_true",
        dest="lot_search",
        help=(
            "(lean_of_thought) MA-LoT: replicate LoT_search_single_thm (prover + benchmark verify + corrector loop); "
            "results under ..._ma_search/"
        ),
    )
    parser.add_argument(
        "--lot-batch-size",
        type=int,
        default=DEFAULT_LOT_BATCH_SIZE,
        dest="lot_batch_size",
        help="(lean_of_thought) vLLM batch_size for run_prover_single_theorem (upstream default 4)",
    )
    parser.add_argument(
        "--lot-correction-batch-size",
        type=int,
        default=DEFAULT_LOT_CORRECTION_BATCH_SIZE,
        dest="lot_correction_batch_size",
        help="(lean_of_thought + --lot-search) batch_size for run_corrector_single_theorem (upstream default 2)",
    )
    parser.add_argument(
        "--lot-max-search-depth",
        type=int,
        default=DEFAULT_LOT_MAX_SEARCH_DEPTH,
        dest="lot_max_search_depth",
        help="(lean_of_thought + --lot-search) max corrector rounds (upstream default 5)",
    )
    parser.add_argument(
        "--lot-correction-num-per-proof",
        type=int,
        default=DEFAULT_LOT_CORRECTION_NUM_PER_PROOF,
        dest="lot_correction_num_per_proof",
        help="(lean_of_thought + --lot-search) correction_num per wrong proof (upstream default 2)",
    )
    parser.add_argument(
        "--lot-sample-preset",
        choices=("none", "paper_godel_malot", "paper_deepseek_malot"),
        default="none",
        dest="lot_sample_preset",
        help=(
            "(lean_of_thought) Paper-style MA-LoT budgets: when not 'none', overwrites "
            "--lot-proof-num, --lot-correction-num-per-proof, --lot-max-search-depth, "
            "--lot-correction-batch-size (explicit values for those flags are ignored). "
            "VRAM use still depends on the LoT backbone; DeepSeek vs Gödel presets now share the same MA-LoT budgets."
        ),
    )
    parser.add_argument(
        "--lot-search-success",
        choices=("pass", "complete"),
        default="complete",
        dest="lot_search_success",
        help=(
            "(lean_of_thought + --lot-search) Default `complete` (no sorries; matches single-shot LoT path). "
            "`pass`: Lean no errors only (upstream LoT_search_single_thm)"
        ),
    )
    parser.add_argument(
        "--temperature",
        type=float,
        default=1.0,
        help="(deepseek_prover_v2, internlm_math, llemma) sampling temperature, aligned with v1.5 vLLM defaults",
    )
    parser.add_argument(
        "--top-p",
        type=float,
        default=0.95,
        dest="top_p",
        help="(deepseek_prover_v2, internlm_math, llemma) nucleus sampling p, aligned with v1.5 vLLM defaults",
    )
    parser.add_argument(
        "--max-new-tokens",
        type=int,
        default=2048,
        dest="max_new_tokens",
        help="(deepseek_prover_v2, internlm_math, llemma) max new tokens per problem",
    )
    parser.add_argument(
        "--no-truncate-extra-decls",
        action="store_true",
        help=(
            "Do not cut model output at a second top-level theorem/lemma/example "
            "(default: truncate so only one theorem is kept)"
        ),
    )
    parser.add_argument(
        "--deepseek-prompt-style",
        choices=("non_cot", "cot"),
        default="non_cot",
        help=(
            "(deepseek_prover_v1_5) non_cot matches quick_start.py; cot matches paper configs "
            "(MODEL_FORMAT cot_prompt in DeepSeek-Prover-V1.5)"
        ),
    )
    parser.add_argument(
        "--deepseek-paper-post-process",
        action="store_true",
        help=(
            "(deepseek_prover_v1_5) Truncate generation at first ``` like upstream post_process_output"
        ),
    )
    parser.add_argument(
        "--deepseek-v15-model-variant",
        choices=("base", "sft", "rl"),
        default="rl",
        help=(
            "(deepseek_prover_v1_5) Model variant shortcut mapping to official HF ids "
            "(overridden by explicit --model-id)"
        ),
    )
    parser.add_argument(
        "--deepseek-paper-no-rmaxts-preset",
        action="store_true",
        help=(
            "(deepseek_prover_v1_5) Apply no-RMaxTS pass@128 defaults: non_cot prompt, "
            "paper post-process, vllm-batch-size=32, deepseek-num-samples=128."
        ),
    )
    parser.add_argument(
        "--vllm-batch-size",
        type=int,
        default=1,
        dest="vllm_batch_size",
        help="(deepseek_prover_v1_5) Number of prompts per vLLM generate() call (throughput vs VRAM)",
    )
    parser.add_argument(
        "--deepseek-num-samples",
        type=int,
        default=32,
        dest="deepseek_num_samples",
        help=(
            "(deepseek_prover_v1_5, deepseek_prover_v2) Samples per problem (vLLM n / HF num_return_sequences); "
            "first Lean-complete candidate is scored and written to raw_outputs"
        ),
    )
    parser.add_argument(
        "--category",
        action="append",
        default=None,
        help=(
            "Restrict to this problem category (``source_file`` stem, e.g. combinatorial_4_9). "
            "Repeat flag or use comma-separated values. Results go under results/<model>/<category>/."
        ),
    )
    parser.add_argument(
        "--minif2f-jsonl",
        default=None,
        help=(
            "(internlm2_step_prover) LeanDojo-format miniF2F JSONL "
            "(fields: url, commit, file_path, full_name, split, …). Required for that model. "
            "(lean_of_thought) Optional: standard miniF2F JSONL with statement/full_name/split "
            "(e.g. InternLM-Math minif2f/data/minif2f-lean4.7.0.jsonl); uses load_minif2f_tasks; "
            "results dir gets suffix _minif2f_<split>."
        ),
    )
    parser.add_argument(
        "--minif2f-split",
        default="test",
        choices=("valid", "test", "all"),
        help="(internlm2_step_prover) Which split to load from --minif2f-jsonl (default: test)",
    )
    parser.add_argument(
        "--lot-nl-mode",
        choices=LOT_NL_MODES,
        default="use_json",
        dest="lot_nl_mode",
        help=(
            "(lean_of_thought) How to set each task's ``problem`` for LoT after optional sidecars: "
            "use_json=keep JSON ``problem``; name_only=miniF2F ``full_name`` only; "
            "formal_fallback=if empty, English prompt + formal Lean; append_formal=append formal Lean block."
        ),
    )
    parser.add_argument(
        "--minif2f-informal-jsonl",
        default=None,
        dest="minif2f_informal_jsonl",
        help=(
            "(lean_of_thought) Optional JSONL: ``full_name`` → informal text "
            "(keys: informal_statement, informal, nl, natural_language, problem_nl). "
            "Overrides ``problem`` before ``--lot-nl-mode``."
        ),
    )
    parser.add_argument(
        "--lot-problem-jsonl",
        default=None,
        dest="lot_problem_jsonl",
        help=(
            "(lean_of_thought) Optional JSONL: ``id`` (e.g. 0_main) → text with same informal keys as "
            "--minif2f-informal-jsonl. Overrides ``problem`` for ``prover_problems`` rows before ``--lot-nl-mode``."
        ),
    )
    parser.add_argument(
        "--step-prover-variant",
        dest="step_prover_variant",
        choices=("internlm2", "internlm2_5"),
        default="internlm2_5",
        help=(
            "(internlm2_step_prover) internlm2: DECL/GOAL prompts (InternLM2-Step-Prover); "
            "internlm2_5: NAME/PROOF_BEFORE/STATE_BEFORE/TACTIC (InternLM2.5-Step-Prover, arXiv:2410.15700)"
        ),
    )
    parser.add_argument(
        "--step-max-iters",
        type=int,
        default=600,
        dest="step_max_iters",
        help="(internlm2_step_prover) Max search iterations K per theorem (paper miniF2F: 600)",
    )
    parser.add_argument(
        "--step-num-samples",
        type=int,
        default=32,
        dest="step_num_samples",
        help="(internlm2_step_prover) Candidate tactics per expansion S (paper miniF2F: 32)",
    )
    parser.add_argument(
        "--step-temperatures",
        type=float,
        nargs="+",
        default=[0.7],
        dest="step_temperatures",
        help="(internlm2_step_prover) Sampling temperature(s); paper miniF2F uses 0.7",
    )
    parser.add_argument(
        "--step-timeout",
        type=int,
        default=1200,
        dest="step_timeout",
        help="(internlm2_step_prover) LeanDojo Dojo hard_timeout seconds per theorem",
    )
    parser.add_argument(
        "--step-max-tokens",
        type=int,
        default=256,
        dest="step_max_tokens",
        help="(internlm2_step_prover) Max new tokens per tactic generation",
    )
    parser.add_argument(
        "--step-tp-degree",
        type=int,
        default=1,
        dest="step_tp_degree",
        help="(internlm2_step_prover) vLLM tensor_parallel_size",
    )
    parser.add_argument(
        "--step-early-stop",
        action="store_true",
        dest="step_early_stop",
        help="(internlm2_step_prover) Stop after first successful proof for each theorem",
    )
    parser.add_argument(
        "--step-hf-force-download",
        action="store_true",
        dest="step_hf_force_download",
        help=(
            "(internlm2_step_prover) Pass force_download=True for HF tokenizer/vLLM load "
            "(also set INTERNLM_STEP_PROVER_HF_FORCE_DOWNLOAD=1)"
        ),
    )
    args = parser.parse_args()

    if args.cuda_visible_devices is not None:
        os.environ["CUDA_VISIBLE_DEVICES"] = args.cuda_visible_devices

    minif2f_supported_models = {
        "deepseek_prover_v1_5",
        "deepseek_prover_v2",
        "internlm_math",
        "llemma",
        "lean_of_thought",
    }

    if args.model == "internlm2_step_prover":
        if not args.minif2f_jsonl:
            parser.error("--minif2f-jsonl is required for --model internlm2_step_prover")
        problems = load_minif2f_step_prover_tasks(args.minif2f_jsonl, args.minif2f_split)
        if args.category:
            print(
                "warning: --category ignored for internlm2_step_prover (miniF2F JSONL has no category field)",
                file=sys.stderr,
            )
    elif args.model in minif2f_supported_models and args.minif2f_jsonl:
        problems = load_minif2f_tasks(args.minif2f_jsonl, args.minif2f_split)
        if args.category:
            print(
                f"warning: --category ignored for {args.model} with --minif2f-jsonl",
                file=sys.stderr,
            )
    else:
        problems = load_prover_problems(args.data_dir)

    if args.model == "lean_of_thought":
        if args.minif2f_informal_jsonl:
            _imap = load_minif2f_informal_map(args.minif2f_informal_jsonl)
            for _p in problems:
                _fn = _p.get("minif2f_full_name")
                if _fn and _fn in _imap:
                    _p["problem"] = _imap[_fn]
        if args.lot_problem_jsonl:
            _side = load_lot_problem_sidecar_by_id(args.lot_problem_jsonl)
            for _p in problems:
                _pid = _p.get("id")
                if _pid is not None and str(_pid) in _side:
                    _p["problem"] = _side[str(_pid)]
        enrich_problems_for_lot(problems, args.lot_nl_mode)
    elif args.lot_nl_mode != "use_json" or args.lot_problem_jsonl or args.minif2f_informal_jsonl:
        print(
            "warning: --lot-nl-mode / --lot-problem-jsonl / --minif2f-informal-jsonl apply only to "
            "--model lean_of_thought (ignored for this run)",
            file=sys.stderr,
        )
    if args.model == "internlm2_step_prover":
        pass  # miniF2F tasks have no ``category`` field; do not filter
    elif args.model in minif2f_supported_models and args.minif2f_jsonl:
        pass
    else:
        problems = filter_problems_by_category(problems, args.category)
    cat_seg = category_folder_segment(args.category)
    if args.model == "lean_of_thought":
        _lot_base = lean_of_thought_results_dir_name(args.model_id)
        if args.lot_search:
            _lot_base = _lot_base + "_ma_search"
        if args.minif2f_jsonl:
            _lot_base = f"{_lot_base}_minif2f_{args.minif2f_split}"
        results_dir = ensure_results_dir(_lot_base, cat_seg, args.results_dir)
    elif args.model == "llemma":
        results_dir = ensure_results_dir(llemma_results_dir_name(args.model_id), cat_seg, args.results_dir)
    elif args.model == "internlm2_step_prover":
        results_dir = ensure_results_dir(
            internlm2_step_prover_results_dir_name(args.model_id, args.step_prover_variant),
            cat_seg,
            args.results_dir,
        )
    else:
        results_dir = ensure_results_dir(args.model, cat_seg, args.results_dir)
    # Clear previous results for this run
    results_path = os.path.join(results_dir, "results.jsonl")
    if os.path.isfile(results_path):
        os.remove(results_path)

    kwargs = {}
    if args.model_id:
        kwargs["model_id"] = args.model_id
    if args.model == "lean_of_thought":
        kwargs["lean_of_thought_repo"] = args.lean_of_thought_repo
        kwargs["lot_gpu_memory_utilization"] = args.lot_gpu_memory_utilization
        if args.lot_max_tokens is not None:
            kwargs["lot_max_tokens"] = args.lot_max_tokens
        elif args.lot_search:
            kwargs["lot_max_tokens"] = DEFAULT_LOT_MA_SEARCH_MAX_TOKENS
        else:
            kwargs["lot_max_tokens"] = DEFAULT_LOT_MAX_TOKENS
        kwargs["lot_longcot_control"] = args.lot_longcot
        kwargs["lot_temperature"] = args.lot_temperature
        kwargs["lot_top_p"] = args.lot_top_p_lot
        kwargs["lot_proof_num"] = args.lot_proof_num
        kwargs["lot_repetition_penalty"] = args.lot_repetition_penalty
        kwargs["lot_system_prompt_file"] = args.lot_system_prompt_file
        kwargs["lot_skip_empty_verify"] = not args.no_lot_skip_empty_verify
        kwargs["lot_search"] = args.lot_search
        kwargs["lot_batch_size"] = args.lot_batch_size
        kwargs["lot_correction_batch_size"] = args.lot_correction_batch_size
        kwargs["lot_max_search_depth"] = args.lot_max_search_depth
        kwargs["lot_correction_num_per_proof"] = args.lot_correction_num_per_proof
        kwargs["lot_search_success"] = args.lot_search_success
        if args.lot_sample_preset != "none":
            kwargs.update(LOT_SAMPLE_PRESETS[args.lot_sample_preset])
    if args.model in ("deepseek_prover_v2", "internlm_math", "llemma"):
        kwargs["temperature"] = args.temperature
        kwargs["top_p"] = args.top_p
        kwargs["max_new_tokens"] = args.max_new_tokens
    if args.model in ("deepseek_prover_v1_5", "deepseek_prover_v2", "internlm_math", "llemma"):
        kwargs["truncate_extra_decls"] = not args.no_truncate_extra_decls
    if args.model == "deepseek_prover_v1_5":
        if args.model_id:
            kwargs["model_id"] = args.model_id
        else:
            kwargs["model_id"] = DEEPSEEK_V15_MODEL_VARIANTS[args.deepseek_v15_model_variant]
        if args.deepseek_paper_no_rmaxts_preset:
            kwargs["deepseek_prompt_style"] = "non_cot"
            kwargs["paper_post_process"] = True
            kwargs["vllm_batch_size"] = 32
            kwargs["deepseek_num_samples"] = 128
        else:
            kwargs["deepseek_prompt_style"] = args.deepseek_prompt_style
            kwargs["paper_post_process"] = args.deepseek_paper_post_process
            kwargs["vllm_batch_size"] = max(1, args.vllm_batch_size)
    if args.model in ("deepseek_prover_v1_5", "deepseek_prover_v2"):
        kwargs["deepseek_num_samples"] = max(1, kwargs.get("deepseek_num_samples", args.deepseek_num_samples))
    if args.model == "internlm2_step_prover":
        kwargs["step_prover_variant"] = args.step_prover_variant
        kwargs["step_max_iters"] = args.step_max_iters
        kwargs["step_num_samples"] = args.step_num_samples
        kwargs["step_temperatures"] = list(args.step_temperatures)
        kwargs["step_timeout"] = args.step_timeout
        kwargs["step_max_tokens"] = args.step_max_tokens
        kwargs["step_tp_degree"] = args.step_tp_degree
        kwargs["step_early_stop"] = args.step_early_stop
        kwargs["step_hf_force_download"] = args.step_hf_force_download

    MODELS[args.model](
        problems,
        results_dir,
        limit=args.limit,
        lake_path=args.lake_path,
        lean_workspace=args.lean_workspace,
        **kwargs,
    )


if __name__ == "__main__":
    main()

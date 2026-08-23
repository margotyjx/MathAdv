#!/usr/bin/env python3
"""
LLM evaluation: read full_problems.jsonl (Data49) or ``--minif2f-jsonl`` (InternLM miniF2F),
run GPT / Gemini / Claude / local HF (Llemma) on tasks
(lean4, multiple_choice, computational, computational_transformed), compare answers,
write results to results/llm/<provider>_<model>/ (and results/llm/.../<category>/ when ``--category`` is set).
Computational tasks use LIMO-style prompts (\\boxed{}) and local limo_style_grader
(extract_answer + check_is_correct).
API keys via env: OPENAI_API_KEY, GOOGLE_API_KEY (or GEMINI), ANTHROPIC_API_KEY.
Local HF models (e.g. EleutherAI/llemma_7b) need transformers + torch + GPU.
"""

import os
import re
import sys
import json
import time
import argparse
from typing import Callable, Dict, Optional, Tuple

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)
from benchmark_paths import category_folder_segment
from hf_model_utils import hf_causal_lm_from_pretrained_kwargs
from verify_lean4 import (
    verify_lean4_file,
    extract_lean4_code,
    normalize_proof_indent_for_splice,
    DEFAULT_HEADER,
)
from run_provers import load_minif2f_tasks

try:
    from limo_style_grader import extract_answer, check_is_correct
except Exception as exc:  # optional computational-task dependencies
    _LIMO_IMPORT_ERROR = exc

    def _missing_limo_grader(*_args, **_kwargs):
        raise RuntimeError(
            "Computational grading requires the optional LIMO-style grader "
            "dependencies. Install regex, sympy, latex2sympy2, "
            "antlr4-python3-runtime, and word2number."
        ) from _LIMO_IMPORT_ERROR

    extract_answer = _missing_limo_grader
    check_is_correct = _missing_limo_grader

BENCHMARK_ROOT = os.path.dirname(SCRIPT_DIR)

# Load lean4_benchmark/.env if present (python-dotenv optional but recommended).
try:
    from dotenv import load_dotenv

    load_dotenv(os.path.join(BENCHMARK_ROOT, ".env"))
except ImportError:
    # Fallback loader so .env still works without python-dotenv.
    env_path = os.path.join(BENCHMARK_ROOT, ".env")
    if os.path.isfile(env_path):
        with open(env_path, "r", encoding="utf-8") as ef:
            for line in ef:
                s = line.strip()
                if not s or s.startswith("#") or "=" not in s:
                    continue
                k, v = s.split("=", 1)
                key = k.strip()
                val = v.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = val
DATA_DIR = os.path.join(BENCHMARK_ROOT, "data_4_9")
RESULTS_DIR = os.path.join(BENCHMARK_ROOT, "results")


def load_full_problems(data_dir):
    path = os.path.join(data_dir, "full_problems.jsonl")
    problems = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                problems.append(json.loads(line))
    return problems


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


def normalize_mc_answer(s):
    """
    Normalize multiple choice answer to (a), (b), (c), (d).

    Prefer explicit ``(a)``..``(d)`` so letters inside words (e.g. "above" → ``a``)
    are not mistaken for a choice. Fall back to first-line / short-window patterns.
    """
    if not s:
        return ""
    text = s.strip()
    if not text:
        return ""
    low = text.lower()

    def _paren_choice(txt: str):
        m = re.search(r"\(([a-d])\)", txt)
        return "(" + m.group(1) + ")" if m else ""

    # 1) Explicit (a)-(d) anywhere (highest confidence)
    out = _paren_choice(low)
    if out:
        return out

    # 2) First line only: parentheses or word-bounded single letter
    first = low.split("\n", 1)[0].strip()
    out = _paren_choice(first)
    if out:
        return out
    # Word-bounded letter only (avoids matching "a" inside "above")
    m = re.search(r"\b([a-d])\b", first)
    if m:
        return "(" + m.group(1) + ")"

    # 3) First ~500 chars only (ignore long garbage tails)
    head = low[:500]
    out = _paren_choice(head)
    if out:
        return out

    # 4) Entire output is a single letter
    if re.fullmatch(r"[a-d]", low):
        return "(" + low + ")"

    return ""


def _normalize_mc_answer_label(answer: str) -> str:
    text = (answer or "").strip().lower()
    if not text:
        return ""
    m = re.search(r"\(([a-z])\)", text)
    if m:
        return m.group(1)
    m = re.search(r"\b([a-z])\b", text)
    if m:
        return m.group(1)
    return ""


def _extract_mc_option_map(question: str):
    text = (question or "").strip()
    if not text:
        return "", {}
    lines = text.splitlines()
    first_line = lines[0].strip()
    option_map = {}
    for line in lines:
        stripped = line.strip()
        m = re.match(r"^\(([a-z])\)\s*(.+?)\s*$", stripped, flags=re.IGNORECASE)
        if not m:
            continue
        option_map[m.group(1).lower()] = " ".join(m.group(2).split())
    return first_line, option_map


def _build_lean4_mc_hint(question: str, answer: str) -> str:
    label = _normalize_mc_answer_label(answer)
    first_line, option_map = _extract_mc_option_map(question)
    if not label or not first_line:
        return ""
    option_text = option_map.get(label)
    if not option_text:
        return ""
    safe_question = first_line.replace('"', "'")
    return f'Hint: the answer to "{safe_question}" is ({label}) {option_text}.'


# LIMO-style computational prompts (aligned with CurLLR/LIMO/eval).
COMPUTATIONAL_SYSTEM_PROMPT = (
    "Solve the computational question.\n"
    "Your final line must be exactly one boxed answer in the form \\boxed{...}.\n"
    "Do not include multiple boxed answers."
)
COMPUTATIONAL_FEW_SHOT_PROMPT = ""
COMPUTATIONAL_QUESTION_FORMAT = """{question}"""


def build_computational_user_prompt(question: str) -> str:
    q = question if question is not None else ""
    return COMPUTATIONAL_FEW_SHOT_PROMPT + COMPUTATIONAL_QUESTION_FORMAT.format(question=q)


def _parse_yes_no_answer(raw: str) -> Optional[bool]:
    if not raw:
        return None
    text = raw.strip().lower()
    # Accept exact yes/no and common punctuated variants.
    if re.fullmatch(r"yes[.!]?", text):
        return True
    if re.fullmatch(r"no[.!]?", text):
        return False
    # Conservative fallback: first token must be yes/no.
    m = re.match(r"^(yes|no)\b", text)
    if m:
        return m.group(1) == "yes"
    return None


def deepseek_equivalence_judge(prediction: str, reference: str) -> Tuple[Optional[bool], str, str]:
    """
    Stage-2 equivalence judge using deepseek-chat.
    Returns: (decision_or_none, raw_response, error_message)
    """
    system = (
        "You are a mathematical equivalence judge.\n"
        "Decide whether Candidate Answer and Reference Answer are mathematically equivalent.\n"
        "Reply with exactly one token: yes or no."
    )
    user = (
        "Candidate Answer:\n"
        f"{prediction}\n\n"
        "Reference Answer:\n"
        f"{reference}\n\n"
        "Equivalent? Reply only yes or no."
    )
    model_name = os.environ.get("DEEPSEEK_JUDGE_MODEL", "deepseek-chat")
    max_tokens = int(os.environ.get("DEEPSEEK_JUDGE_MAX_TOKENS", "8"))
    try:
        raw = call_deepseek(user, system, model=model_name, max_tokens=max_tokens)
    except Exception as e:
        return None, "", str(e)
    decision = _parse_yes_no_answer(raw)
    if decision is None:
        return None, raw, "non_yes_no_response"
    return decision, raw, ""


def evaluate_computational_prediction(
    model_pred: str,
    gold_answer: str,
    extract_answer_fn: Callable[[str], str],
    check_is_correct_fn: Callable[[str, str], bool],
) -> Tuple[bool, str, bool, Optional[bool], str, str]:
    """
    Match LIMO eval: parse \\boxed{} from model output, then check_is_correct vs gold.
    Two-stage:
      1) local grader
      2) if false, deepseek-chat yes/no equivalence judge
    Returns:
      (is_correct, extracted_answer, stage2_used, stage2_decision, stage2_raw, stage2_error)
    """
    extracted = extract_answer_fn(model_pred) if model_pred else ""
    if not extracted:
        # No boxed answer extracted -> keep as incorrect and skip stage-2 judge.
        return False, "", False, None, "", ""

    ok = bool(check_is_correct_fn(extracted, str(gold_answer)))
    if ok:
        return True, extracted, False, None, "", ""

    decision, judge_raw, judge_error = deepseek_equivalence_judge(extracted, str(gold_answer))
    return bool(decision), extracted, True, decision, judge_raw, judge_error


def call_openai_completion_parts(
    prompt, system_prompt, model="gpt-4o", max_tokens=4096
) -> Tuple[str, str, str]:
    """
    Call OpenAI chat completions and return (merged_text, content, reasoning_content).

    For models/endpoints that do not expose reasoning text, ``reasoning_content`` is empty.
    """
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("Set OPENAI_API_KEY for OpenAI (GPT) provider")
    try:
        from openai import OpenAI
    except ImportError:
        raise RuntimeError("Install openai: pip install openai") from None
    base_url = (os.environ.get("OPENAI_BASE_URL") or "").strip() or None
    client = OpenAI(api_key=api_key, base_url=base_url) if base_url else OpenAI(api_key=api_key)
    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})
    # Newer OpenAI models (e.g. gpt-5.x) reject ``max_tokens``; chat completions use ``max_completion_tokens``.
    resp = client.chat.completions.create(
        model=model,
        messages=messages,
        max_completion_tokens=max_tokens,
    )
    msg = resp.choices[0].message
    content = msg.content or ""
    reasoning = ""
    reasoning_attr = getattr(msg, "reasoning_content", None)
    if isinstance(reasoning_attr, str):
        reasoning = reasoning_attr
    elif reasoning_attr is not None:
        reasoning = str(reasoning_attr)
    merged = content if content else reasoning
    return merged, content, reasoning


def call_openai(prompt, system_prompt, model="gpt-4o", max_tokens=4096):
    merged, _content, _reasoning = call_openai_completion_parts(
        prompt, system_prompt, model=model, max_tokens=max_tokens
    )
    return merged


def call_deepseek_completion_parts(
    prompt, system_prompt, model="deepseek-chat", max_tokens=4096
) -> Tuple[str, str, str]:
    """
    Call DeepSeek chat completions and return (merged_text, content, reasoning_content).

    ``merged_text`` matches legacy ``call_deepseek`` behavior: non-empty ``content`` if present,
    else ``reasoning_content`` (deepseek-reasoner may leave ``content`` empty when the budget is
    exhausted during chain-of-thought).
    """
    api_key = os.environ.get("DEEPSEEK_API_KEY")
    if not api_key:
        raise RuntimeError("Set DEEPSEEK_API_KEY for DeepSeek provider")
    base_url = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1")
    try:
        from openai import OpenAI
    except ImportError:
        raise RuntimeError("Install openai: pip install openai") from None
    client = OpenAI(api_key=api_key, base_url=base_url)
    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})
    resp = client.chat.completions.create(model=model, messages=messages, max_tokens=max_tokens)
    msg = resp.choices[0].message
    content = msg.content or ""
    reasoning = (getattr(msg, "reasoning_content", None) or "") or ""
    merged = content if content else reasoning
    return merged, content, reasoning


def format_lean4_structured_raw_file(
    merged: str, content: str, reasoning_content: str, reasoning_label: str = "reasoning_content"
) -> str:
    """Write API ``content`` / reasoning section plus text used for proof extraction."""
    return (
        "### content\n\n"
        f"{content}\n\n"
        f"### {reasoning_label}\n\n"
        f"{reasoning_content}\n\n"
        "### used_for_extraction\n\n"
        f"{merged}"
    )


def call_deepseek(prompt, system_prompt, model="deepseek-chat", max_tokens=4096):
    merged, _content, _reasoning = call_deepseek_completion_parts(
        prompt, system_prompt, model=model, max_tokens=max_tokens
    )
    return merged


def _coerce_lean4_provider_output(out: object) -> Tuple[str, bool, str, str]:
    """
    Normalize provider return.

    Returns (extract_raw, deepseek_sections, content, reasoning_content).
    When ``deepseek_sections`` is True, ``content`` / ``reasoning_content`` are the API fields
    (possibly empty); ``extract_raw`` is ``content`` if non-empty else ``reasoning_content``.
    """
    if isinstance(out, dict) and "raw" in out:
        raw = str(out.get("raw", "") or "")
        c = out.get("content")
        r = out.get("reasoning_content")
        return raw, True, (c if isinstance(c, str) else ""), (r if isinstance(r, str) else "")
    return str(out or ""), False, "", ""


def call_google(prompt, system_prompt, model="gemini-1.5-flash", max_tokens=4096):
    api_key = os.environ.get("GOOGLE_API_KEY") or os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("Set GOOGLE_API_KEY or GEMINI_API_KEY for Google (Gemini) provider")
    try:
        import google.generativeai as genai
    except ImportError:
        raise RuntimeError("Install google-generativeai: pip install google-generativeai") from None
    genai.configure(api_key=api_key)
    full_content = (system_prompt or "") + "\n\n" + prompt
    gen_model = genai.GenerativeModel(model)
    resp = gen_model.generate_content(full_content, generation_config=genai.types.GenerationConfig(max_output_tokens=max_tokens))
    return (resp.text or "").strip()


def call_anthropic(prompt, system_prompt, model="claude-sonnet-4-20250514", max_tokens=4096):
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        raise RuntimeError("Set ANTHROPIC_API_KEY for Anthropic (Claude) provider")
    try:
        from anthropic import Anthropic
    except ImportError:
        raise RuntimeError("Install anthropic: pip install anthropic") from None
    client = Anthropic(api_key=api_key)
    resp = client.messages.create(
        model=model,
        max_tokens=max_tokens,
        system=system_prompt or "",
        messages=[{"role": "user", "content": prompt}],
    )
    return (resp.content[0].text if resp.content else "") or ""


# Lazy cache: one loaded model per Hugging Face model id (NL inference).
_HF_CAUSAL_RUNNERS: Dict[str, "_HFCausalLMRunner"] = {}


def normalize_hf_model_id(model_id: Optional[str], default: str = "EleutherAI/llemma_7b") -> str:
    """Stable cache key for HF ids (strip whitespace; treat None/empty as default)."""
    s = (model_id or "").strip()
    return s if s else default


def normalize_llama_sentencepiece_display(text: str) -> str:
    """
    Llama-family SentencePiece uses U+0120 (Ġ) and U+010A (Ċ) as piece symbols for
    space and newline. A correct ``tokenizer.decode`` maps these to real whitespace.
    If the string still contains them (e.g. outputs saved from token pieces, or a
    tokenizer edge case), normalize so raw logs are readable.
    """
    if not text or ("\u0120" not in text and "\u010a" not in text):
        return text
    return text.replace("\u010a", "\n").replace("\u0120", " ")


# UTF-8 sequences that sometimes appear instead of a correct ``encode('utf-8').decode('latin-1').encode('utf-8')``
# double-encoding (DeepSeek-R1-Distill-Llama tokenizer / decode quirk). Longest first.
_HF_MOJIBAKE_UTF8_EXACT: Tuple[Tuple[bytes, bytes], ...] = (
    (b"\xc3\xa2\xc4\xa3\xc2\xb5", b"\xe2\x81\xb5"),  # âģµ -> ⁵
    (b"\xc3\xa2\xc4\xa3\xc2\xb9", b"\xe2\x81\xb9"),  # âģ¹ -> ⁹
    (b"\xc3\xa2\xc4\xab\xc2\xa1", b"\xe2\x89\xa1"),  # âī¡ -> ≡
    (b"\xc3\xa2\xc4\xab\xc5\x82", b"\xe2\x89\xa0"),  # âīł -> ≠
)


def repair_hf_utf8_mojibake(text: str) -> str:
    """
    Fix common mojibake in Hugging Face causal-LM decode: double UTF-8 (Latin-1 round-trip)
    and a few model-specific corrupted triple-byte expansions for superscripts and relations.
    """
    if not text:
        return text
    try:
        b = text.encode("utf-8")
    except UnicodeEncodeError:
        return text
    for bad, good in _HF_MOJIBAKE_UTF8_EXACT:
        b = b.replace(bad, good)
    # Correctly double-encoded U+0080..U+00FF (UTF-8 always starts with C2): Â³ -> ³, Â¹ -> ¹, etc.
    b = re.sub(rb"\xc3\x82\xc2([\x80-\xbf])", lambda m: b"\xc2" + m.group(1), b)
    # Correctly double-encoded supplementary-plane math / superscript blocks (E2 81 xx, E2 89 xx).
    b = re.sub(rb"\xc3\xa2\xc2\x81\xc2([\x80-\xbf])", lambda m: b"\xe2\x81" + m.group(1), b)
    b = re.sub(rb"\xc3\xa2\xc2\x89\xc2([\x80-\xbf])", lambda m: b"\xe2\x89" + m.group(1), b)
    try:
        return b.decode("utf-8")
    except UnicodeDecodeError:
        return text


class _HFCausalLMRunner:
    """Local causal LM for NL tasks (Llemma, etc.): chat template when available."""

    def __init__(self, model_id: str) -> None:
        try:
            from transformers import AutoModelForCausalLM, AutoTokenizer
        except ImportError as e:
            raise RuntimeError(
                "Hugging Face local models require: pip install transformers torch accelerate"
            ) from e
        self.model_id = model_id
        load_kw = hf_causal_lm_from_pretrained_kwargs("float16")
        # Helpful when tqdm shows 0% for a long time on first download / NFS read.
        print(
            f"[hf] Loading tokenizer: {model_id}",
            file=sys.stderr,
            flush=True,
        )
        print(
            "[hf] Loading model weights (first run = large download; use HF_HOME on local disk if slow; "
            "single-GPU {\"\": 0} unless LEAN4_BENCHMARK_HF_DEVICE_MAP=auto): "
            f"{model_id}",
            file=sys.stderr,
            flush=True,
        )
        self.tokenizer = AutoTokenizer.from_pretrained(model_id, trust_remote_code=True)
        self.model = AutoModelForCausalLM.from_pretrained(
            model_id,
            trust_remote_code=True,
            **load_kw,
        )
        self._device = next(self.model.parameters()).device

    def generate(self, prompt: str, system_prompt: str, max_tokens: int = 4096) -> str:
        import torch

        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        chat_template = getattr(self.tokenizer, "chat_template", None)
        if chat_template:
            text = self.tokenizer.apply_chat_template(
                messages,
                tokenize=False,
                add_generation_prompt=True,
            )
        else:
            sys = (system_prompt or "").strip()
            text = (sys + "\n\n" if sys else "") + prompt

        inputs = self.tokenizer(text, return_tensors="pt")
        inputs = {k: v.to(self._device) for k, v in inputs.items()}
        input_len = inputs["input_ids"].shape[1]
        pad_id = self.tokenizer.pad_token_id
        if pad_id is None:
            pad_id = self.tokenizer.eos_token_id

        # Short answers (MC; max_new_tokens usually <= 1024): greedy avoids rambling.
        # Long answers (computational, default 2048): sampling for chain-of-thought + \\boxed{}.
        with torch.inference_mode():
            if max_tokens <= 1024:
                outputs = self.model.generate(
                    **inputs,
                    max_new_tokens=max_tokens,
                    pad_token_id=pad_id,
                    do_sample=False,
                )
            else:
                outputs = self.model.generate(
                    **inputs,
                    max_new_tokens=max_tokens,
                    pad_token_id=pad_id,
                    do_sample=True,
                    temperature=0.7,
                    top_p=0.95,
                )
        gen_ids = outputs[0, input_len:]
        raw = self.tokenizer.decode(gen_ids, skip_special_tokens=True) or ""
        raw = normalize_llama_sentencepiece_display(raw)
        return repair_hf_utf8_mojibake(raw)


def get_hf_causal_runner(model_id: Optional[str]) -> "_HFCausalLMRunner":
    mid = normalize_hf_model_id(model_id)
    if mid not in _HF_CAUSAL_RUNNERS:
        _HF_CAUSAL_RUNNERS[mid] = _HFCausalLMRunner(mid)
    return _HF_CAUSAL_RUNNERS[mid]


def call_huggingface_causal_lm(
    prompt: str,
    system_prompt: str,
    model: Optional[str] = None,
    max_tokens: int = 4096,
) -> str:
    runner = get_hf_causal_runner(model)
    return runner.generate(prompt, system_prompt or "", max_tokens=max_tokens)


PROVIDERS = {
    "openai": ("call_openai", "gpt-4o"),
    "gpt4": ("call_openai", "gpt-4o"),
    "gpt4o": ("call_openai", "gpt-4o"),
    "deepseek": ("call_deepseek", "deepseek-chat"),
    "gemini": ("call_google", "gemini-1.5-flash"),
    "google": ("call_google", "gemini-1.5-flash"),
    "claude": ("call_anthropic", "claude-sonnet-4-20250514"),
    "anthropic": ("call_anthropic", "claude-sonnet-4-20250514"),
    "llemma": ("call_huggingface", "EleutherAI/llemma_7b"),
    "huggingface": ("call_huggingface", "EleutherAI/llemma_7b"),
}


def extract_lean4_proof_body(raw: str) -> str:
    """
    Extract the proof/tactics that should replace the `sorry` after `:= by`.

    The LLM is instructed (by system prompt) to output only tactics, but we make
    this robust to outputs that include markdown fences or even a full theorem.
    """
    if not raw:
        return ""

    text = raw.strip()

    # DeepSeek-R1–style: tactics may appear after `</redacted_thinking>` or `</redacted_reasoning>`.
    for marker in ('</redacted_thinking>', '</redacted_reasoning>'):
        if marker in text:
            text = text.split(marker)[-1].strip()

    # If the model wrapped tactics in a ```lean4 fence, try to take only inside it.
    # We intentionally keep this permissive to handle truncated fences.
    m = re.search(r"```lean4\s*\n(.*?)(?:\n```|\Z)", text, flags=re.DOTALL)
    if m:
        text = m.group(1).strip()

    # If the model output includes markdown code fences still, strip them.
    text = text.replace("```", "").strip()

    # If the model returned a full theorem/lemma/example block, cut off the
    # theorem wrapper and keep only the body after `:= by`.
    if re.search(r"\b(theorem|lemma|example)\b", text):
        m_decl = re.search(r"\b(theorem|lemma|example)\b.*?:=\s*by", text, flags=re.DOTALL)
        if m_decl:
            text = text[m_decl.end() :].strip()

    # Some models might start tactics with a leading `by`.
    text = re.sub(r"^\s*by\s+", "", text)

    # Remove any trailing residual `sorry` tokens if present.
    text = re.sub(r"\bsorry\s*$", "", text).strip()
    return text


def replace_sorry_after_by(lean4_theorem: str, proof_body: str) -> str:
    """
    Given the dataset theorem containing a terminal `sorry`, replace it with
    `proof_body`. If replacement can't be applied, return the theorem unchanged.
    """
    thm = (lean4_theorem or "").rstrip()
    if not thm:
        return thm
    pb = (proof_body or "").strip()
    if not pb:
        return thm

    m = re.search(r"(.*:=\s*by)\s*\n\s*sorry\s*$", thm, flags=re.DOTALL)
    if not m:
        return thm
    prefix = m.group(1).rstrip()
    # Align with Mathlib ``:= by`` tactic block (avoid double-indent if model already indented).
    indented = normalize_proof_indent_for_splice(pb)
    return prefix + "\n" + indented


def run_lean4(
    problems,
    provider_fn,
    model_name,
    results_dir,
    lake_path=None,
    lean_workspace=None,
    limit=None,
    lean4_max_tokens=8192,
    lean4_pass_k=1,
    lean4_resume=False,
    lean4_use_mc_hint=False,
):
    system = (
        "You are a Lean 4 expert. Replace the final `sorry` in the given theorem.\n"
        "Output ONLY the proof/tactics that should appear after `:= by`.\n"
        "Do NOT output `import ...`, `theorem ...`, `:= by`, code fences, or markdown.\n"
        "Do NOT include `sorry` in your output."
    )
    prompt_tpl = """Problem (natural language):\n{problem}\n\nLean 4 theorem to complete (replace `sorry` with your proof):\n```lean4\n{header}\n{theorem}\n```"""
    results_path = os.path.join(results_dir, "lean4_results.jsonl")
    prompt_dir = os.path.join(results_dir, "lean4", "prompts")
    raw_dir = os.path.join(results_dir, "lean4", "raw_outputs")
    extracted_dir = os.path.join(results_dir, "lean4", "extracted")
    os.makedirs(prompt_dir, exist_ok=True)
    os.makedirs(raw_dir, exist_ok=True)
    os.makedirs(extracted_dir, exist_ok=True)

    existing_results = {}
    if lean4_resume and os.path.isfile(results_path):
        with open(results_path, "r", encoding="utf-8") as rf:
            for line in rf:
                s = line.strip()
                if not s:
                    continue
                try:
                    rec = json.loads(s)
                except json.JSONDecodeError:
                    continue
                rid = rec.get("id")
                if rid is None:
                    continue
                existing_results[str(rid)] = rec
    elif os.path.isfile(results_path):
        os.remove(results_path)

    passed = sum(1 for rec in existing_results.values() if rec.get("complete"))
    subset = problems if limit is None else problems[:limit]

    def _one_lean4(
        *,
        lean4_theorem: str,
        problem_nl: str,
        file_task_id: str,
        result_id,
        source_id,
        task_type: str,
        fallback_i: int,
        hint_nl: str,
    ) -> None:
        nonlocal passed
        header = DEFAULT_HEADER.strip()
        problem_block = problem_nl if problem_nl is not None else ""
        if lean4_use_mc_hint and hint_nl:
            if problem_block.strip():
                problem_block = f"{problem_block}\n\n{hint_nl}"
            else:
                problem_block = hint_nl
        prompt = prompt_tpl.format(
            problem=problem_block,
            header=header,
            theorem=lean4_theorem.strip(),
        )
        prompt_for_file = f"### system\n{system}\n\n### user\n{prompt}\n"
        generation_error = None
        safe_ftid = file_task_id.replace(os.sep, "_").replace("/", "_")
        final_raw = ""
        final_extracted = ""
        final_verification = {"pass": False, "complete": False, "verify_time": None, "errors": []}
        final_prompt_path = ""
        final_raw_output_path = ""
        final_extracted_path = ""
        attempts = []
        attempts_used = 0

        for attempt in range(1, int(lean4_pass_k) + 1):
            attempts_used = attempt
            generation_error = None
            try:
                provider_out = provider_fn(prompt, system, max_tokens=lean4_max_tokens)
            except Exception as e:
                provider_out = ""
                generation_error = str(e)
            raw, deepseek_sections, _c, _r = _coerce_lean4_provider_output(provider_out)
            proof_body = extract_lean4_proof_body(raw) if raw else ""
            theorem_filled = replace_sorry_after_by(lean4_theorem, proof_body)
            extracted = header + "\n\n" + theorem_filled
            prompt_path = os.path.join(prompt_dir, f"{safe_ftid}__attempt_{attempt}.txt")
            raw_output_path = os.path.join(raw_dir, f"{safe_ftid}__attempt_{attempt}.txt")
            extracted_path = os.path.join(extracted_dir, f"{safe_ftid}__attempt_{attempt}.txt")
            with open(prompt_path, "w", encoding="utf-8") as pf:
                pf.write(prompt_for_file)
            with open(raw_output_path, "w", encoding="utf-8") as rf:
                if generation_error and not raw:
                    rf.write(generation_error)
                elif deepseek_sections:
                    rf.write(format_lean4_structured_raw_file(raw, _c, _r))
                elif raw:
                    rf.write(raw)
                else:
                    rf.write("")
            with open(extracted_path, "w", encoding="utf-8") as ef:
                ef.write(extracted)
            verification = verify_lean4_file(extracted, lake_path=lake_path, lean_workspace=lean_workspace, header="")
            attempts.append(
                {
                    "attempt": attempt,
                    "pass": bool(verification.get("pass", False)),
                    "complete": bool(verification.get("complete", False)),
                    "verify_time": verification.get("verify_time"),
                    "errors": verification.get("errors", []),
                    "system_errors": verification.get("system_errors"),
                    "system_messages": verification.get("system_messages"),
                    "model_input_path": prompt_path,
                    "model_output_path": raw_output_path,
                    "extracted_path": extracted_path,
                    "generation_error": generation_error,
                }
            )
            final_raw = raw
            final_extracted = extracted
            final_verification = verification
            final_prompt_path = prompt_path
            final_raw_output_path = raw_output_path
            final_extracted_path = extracted_path
            if verification.get("complete"):
                break

        if final_verification.get("complete"):
            passed += 1
        raw_preview = (final_raw[:500] + "...") if len(final_raw) > 500 else final_raw
        gen_preview = (final_extracted[:500] + "...") if len(final_extracted) > 500 else final_extracted
        rec = {
            "id": result_id if result_id is not None else fallback_i,
            "task_type": task_type,
            "source_id": source_id,
            "pass": final_verification.get("pass", False),
            "complete": final_verification.get("complete", False),
            "verify_time": final_verification.get("verify_time"),
            "errors": final_verification.get("errors", []),
            "system_errors": final_verification.get("system_errors"),
            "system_messages": final_verification.get("system_messages"),
            "model_input_path": final_prompt_path,
            "model_output_path": final_raw_output_path,
            "extracted_path": final_extracted_path,
            "raw_generation_preview": raw_preview,
            "generated_preview": gen_preview,
            "pass_k": int(lean4_pass_k),
            "attempts_used": attempts_used,
            "attempts": attempts,
        }
        if generation_error:
            rec["generation_error"] = generation_error
        with open(results_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    # tqdm total = Lean4 verification tasks (main + optional transformed per row), not JSONL row count:
    # full_problems.jsonl mixes MC/computational-only rows (no lean4_theorem) with Lean rows.
    lean4_jobs = []
    for i, row in enumerate(subset):
        lean4_theorem = row.get("lean4_theorem")
        if not lean4_theorem:
            continue
        base_id = row.get("id", i)
        base_id_str = str(base_id).replace(os.sep, "_").replace("/", "_")
        problem = row.get("problem", "")
        hint_nl = ""
        if lean4_use_mc_hint:
            hint_nl = _build_lean4_mc_hint(row.get("question", ""), row.get("answer", ""))
        lean4_jobs.append(
            dict(
                lean4_theorem=lean4_theorem,
                problem_nl=problem,
                hint_nl=hint_nl,
                file_task_id=base_id_str,
                result_id=base_id,
                source_id=base_id,
                task_type="main",
                fallback_i=i,
            )
        )
        lt = row.get("lean4_transformed_theorem")
        if isinstance(lt, str) and lt.strip():
            tprob = row.get("transformed_problem") or row.get("lean4_transformed_question") or problem
            tid = f"{base_id_str}_transformed"
            lean4_jobs.append(
                dict(
                    lean4_theorem=lt,
                    problem_nl=tprob or "",
                    hint_nl=hint_nl,
                    file_task_id=tid,
                    result_id=tid,
                    source_id=base_id,
                    task_type="transformed",
                    fallback_i=i,
                )
            )

    pending_jobs = [
        job
        for job in lean4_jobs
        if str(job.get("result_id") if job.get("result_id") is not None else job.get("fallback_i")) not in existing_results
    ]
    if lean4_resume and existing_results:
        print(
            f"[lean4 resume] found {len(existing_results)} existing rows; "
            f"processing {len(pending_jobs)} pending rows",
            file=sys.stderr,
            flush=True,
        )

    total = len(lean4_jobs)
    for job in _iter_with_progress(
        pending_jobs,
        total=len(pending_jobs),
        desc="Lean4",
    ):
        _one_lean4(**job)
    print(f"LLM {model_name} Lean4: {passed}/{total} complete")
    return passed, total


def _safe_result_id(row, fallback_i) -> str:
    tid = row.get("id", fallback_i)
    return str(tid).replace(os.sep, "_").replace("/", "_")


def _write_full_raw_text(path: str, content: str) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as wf:
        wf.write(content if content is not None else "")
    return path


def _iter_with_progress(items, *, total, desc):
    """Best-effort tqdm progress iterator; falls back to plain iteration."""
    try:
        from tqdm import tqdm

        return tqdm(items, total=total, desc=desc, unit="problem", file=sys.stderr)
    except Exception:
        return items


def run_mc(problems, provider_fn, model_name, results_dir, limit=None, mc_max_tokens=1024):
    system = (
        "Answer ONLY the multiple-choice question.\n"
        "Treat the original problem as context only.\n"
        "Return only the option letter in parentheses, e.g. (a) or (b).\n"
        "Do not solve or answer the original problem directly."
    )
    results_path = os.path.join(results_dir, "mc_results.jsonl")
    if os.path.isfile(results_path):
        os.remove(results_path)
    correct = 0
    total = 0
    for i, row in enumerate(problems):
        if limit is not None and i >= limit:
            break
        question = row.get("question")
        problem_nl = row.get("problem")
        answer_gold = row.get("answer")
        if question is None or answer_gold is None:
            continue
        total += 1
        if problem_nl:
            prompt = (
                "Use the original problem only as background context.\n"
                "Your task is to answer the multiple-choice question below.\n\n"
                f"Original problem (natural language):\n{problem_nl}\n\n"
                f"Multiple-choice question (answer this only):\n{question}"
            )
        else:
            prompt = question
        generation_error = None
        try:
            raw = provider_fn(prompt, system, max_tokens=mc_max_tokens)
        except Exception as e:
            raw = ""
            generation_error = str(e)
        pred = normalize_mc_answer(raw)
        gold = normalize_mc_answer(answer_gold)
        ok = pred == gold
        if ok:
            correct += 1
        rid = _safe_result_id(row, i)
        raw_path = _write_full_raw_text(
            os.path.join(results_dir, "raw_outputs", "mc_results", f"{rid}.txt"),
            raw or "",
        )
        rec = {
            "id": row.get("id", i),
            "correct": ok,
            "pred": pred,
            "gold": gold,
            "model_output_path": raw_path,
            "raw_generation_preview": (raw[:200] + "...") if len(raw) > 200 else raw,
        }
        if generation_error:
            rec["generation_error"] = generation_error
        with open(results_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(f"LLM {model_name} MC: {correct}/{total} correct")
    return correct, total


def run_mc_additional_exams(problems, provider_fn, model_name, results_dir, limit=None, mc_max_tokens=1024):
    """
    Additional MC examinations:
    - original problem + MC options
    - transformed problem + MC options
    - computational problem + MC options
    """
    system = (
        "Answer ONLY the multiple-choice question.\n"
        "Treat the provided problem statement as context only.\n"
        "Return only the option letter in parentheses, e.g. (a) or (b).\n"
        "Do not solve or answer the problem statement directly."
    )
    variants = [
        ("mc_original_results.jsonl", "problem", "MC (from original problem)"),
        ("mc_transformed_results.jsonl", "transformed_problem", "MC (from transformed problem)"),
        ("mc_computational_results.jsonl", "computational_problem", "MC (from computational problem)"),
    ]
    for filename, stem_key, label in variants:
        results_path = os.path.join(results_dir, filename)
        raw_subdir = filename.replace("_results.jsonl", "")
        if os.path.isfile(results_path):
            os.remove(results_path)
        correct = 0
        total = 0
        subset = problems if limit is None else problems[:limit]
        for i, row in _iter_with_progress(
            enumerate(subset),
            total=len(subset),
            desc=f"MC {stem_key}",
        ):
            if limit is not None and i >= limit:
                break
            question = row.get("question")
            answer_gold = row.get("answer")
            stem = row.get(stem_key)
            if question is None or answer_gold is None or stem is None:
                continue
            total += 1
            prompt = (
                "Use the problem statement only as background context.\n"
                "Your task is to answer the multiple-choice question below.\n\n"
                f"Problem statement:\n{stem}\n\n"
                f"Multiple-choice question (answer this only):\n{question}"
            )
            generation_error = None
            try:
                raw = provider_fn(prompt, system, max_tokens=mc_max_tokens)
            except Exception as e:
                raw = ""
                generation_error = str(e)
            pred = normalize_mc_answer(raw)
            gold = normalize_mc_answer(answer_gold)
            ok = pred == gold
            if ok:
                correct += 1
            rid = _safe_result_id(row, i)
            raw_path = _write_full_raw_text(
                os.path.join(results_dir, "raw_outputs", raw_subdir, f"{rid}.txt"),
                raw or "",
            )
            rec = {
                "id": row.get("id", i),
                "correct": ok,
                "pred": pred,
                "gold": gold,
                "source_field": stem_key,
                "model_output_path": raw_path,
                "raw_generation_preview": (raw[:200] + "...") if len(raw) > 200 else raw,
            }
            if generation_error:
                rec["generation_error"] = generation_error
            with open(results_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        print(f"LLM {model_name} {label}: {correct}/{total} correct")


def run_computational(
    problems,
    provider_fn,
    model_name,
    results_dir,
    limit=None,
    computational_max_tokens=2048,
    pass_k=1,
):
    system = COMPUTATIONAL_SYSTEM_PROMPT
    results_path = os.path.join(results_dir, "computational_results.jsonl")
    if os.path.isfile(results_path):
        os.remove(results_path)
    correct = 0
    total = 0
    valid_rows = [row for row in problems if row.get("computational_problem") is not None and row.get("answer_to_computational_problem") is not None]
    if limit is not None:
        valid_rows = valid_rows[:limit]

    for i, row in _iter_with_progress(
        enumerate(valid_rows),
        total=len(valid_rows),
        desc="Computational",
    ):
        comp = row.get("computational_problem")
        answer_gold = row.get("answer_to_computational_problem")
        total += 1
        rid = _safe_result_id(row, i)
        prompt = build_computational_user_prompt(comp)
        ok = False
        extracted = ""
        raw = ""
        raw_path = ""
        generation_error = None
        stage2_used = False
        stage2_decision = None
        stage2_raw = ""
        stage2_error = ""
        stage1_correct = False
        attempts = []
        attempts_used = 0

        attempt_iter = range(1, int(pass_k) + 1)
        attempt_iter = _iter_with_progress(
            attempt_iter,
            total=int(pass_k),
            desc=f"Attempts id={row.get('id', i)}",
        )
        for attempt in attempt_iter:
            attempts_used = attempt
            generation_error = None
            try:
                raw = provider_fn(prompt, system, max_tokens=computational_max_tokens)
            except Exception as e:
                raw = ""
                generation_error = str(e)
            ok, extracted, stage2_used, stage2_decision, stage2_raw, stage2_error = evaluate_computational_prediction(
                raw, answer_gold, extract_answer, check_is_correct
            )
            stage1_correct = bool(check_is_correct(extracted, str(answer_gold))) if extracted else False
            raw_path = _write_full_raw_text(
                os.path.join(results_dir, "raw_outputs", "computational", f"{rid}__attempt_{attempt}.txt"),
                raw or "",
            )
            attempts.append(
                {
                    "attempt": attempt,
                    "correct": bool(ok),
                    "stage1_correct": stage1_correct,
                    "stage2_used": stage2_used,
                    "stage2_decision": stage2_decision,
                    "stage2_model": os.environ.get("DEEPSEEK_JUDGE_MODEL", "deepseek-chat") if stage2_used else None,
                    "stage2_raw_response": stage2_raw if stage2_used else "",
                    "stage2_error": stage2_error if stage2_used else "",
                    "extracted_answer": extracted,
                    "generation_error": generation_error,
                    "model_output_path": raw_path,
                }
            )
            if ok:
                break

        if ok:
            correct += 1
        raw_preview = (raw[:500] + "...") if len(raw) > 500 else raw
        rec = {
            "id": row.get("id", i),
            "correct": ok,
            "extracted_answer": extracted,
            "gold": answer_gold,
            "stage1_correct": stage1_correct,
            "stage2_used": stage2_used,
            "stage2_decision": stage2_decision,
            "stage2_model": os.environ.get("DEEPSEEK_JUDGE_MODEL", "deepseek-chat") if stage2_used else None,
            "stage2_raw_response": stage2_raw if stage2_used else "",
            "stage2_error": stage2_error if stage2_used else "",
            "model_output_path": raw_path,
            "raw_generation_preview": raw_preview,
            "pass_k": int(pass_k),
            "attempts_used": attempts_used,
            "attempts": attempts,
        }
        if generation_error:
            rec["generation_error"] = generation_error
        with open(results_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(f"LLM {model_name} Computational pass@{pass_k}: {correct}/{total} correct")
    return correct, total


def run_computational_transformed(
    problems,
    provider_fn,
    model_name,
    results_dir,
    limit=None,
    computational_max_tokens=2048,
    pass_k=1,
):
    system = COMPUTATIONAL_SYSTEM_PROMPT
    results_path = os.path.join(results_dir, "computational_transformed_results.jsonl")
    if os.path.isfile(results_path):
        os.remove(results_path)
    correct = 0
    total = 0
    valid_rows = [row for row in problems if row.get("computational_transformed_problem") is not None and row.get("answer_to_computational_transformed_problem") is not None]
    if limit is not None:
        valid_rows = valid_rows[:limit]

    for i, row in _iter_with_progress(
        enumerate(valid_rows),
        total=len(valid_rows),
        desc="ComputationalTransformed",
    ):
        comp = row.get("computational_transformed_problem")
        answer_gold = row.get("answer_to_computational_transformed_problem")
        total += 1
        rid = _safe_result_id(row, i)
        prompt = build_computational_user_prompt(comp)
        ok = False
        extracted = ""
        raw = ""
        raw_path = ""
        generation_error = None
        stage2_used = False
        stage2_decision = None
        stage2_raw = ""
        stage2_error = ""
        stage1_correct = False
        attempts = []
        attempts_used = 0

        attempt_iter = range(1, int(pass_k) + 1)
        attempt_iter = _iter_with_progress(
            attempt_iter,
            total=int(pass_k),
            desc=f"Attempts id={row.get('id', i)}",
        )
        for attempt in attempt_iter:
            attempts_used = attempt
            generation_error = None
            try:
                raw = provider_fn(prompt, system, max_tokens=computational_max_tokens)
            except Exception as e:
                raw = ""
                generation_error = str(e)
            ok, extracted, stage2_used, stage2_decision, stage2_raw, stage2_error = evaluate_computational_prediction(
                raw, answer_gold, extract_answer, check_is_correct
            )
            stage1_correct = bool(check_is_correct(extracted, str(answer_gold))) if extracted else False
            raw_path = _write_full_raw_text(
                os.path.join(results_dir, "raw_outputs", "computational_transformed", f"{rid}__attempt_{attempt}.txt"),
                raw or "",
            )
            attempts.append(
                {
                    "attempt": attempt,
                    "correct": bool(ok),
                    "stage1_correct": stage1_correct,
                    "stage2_used": stage2_used,
                    "stage2_decision": stage2_decision,
                    "stage2_model": os.environ.get("DEEPSEEK_JUDGE_MODEL", "deepseek-chat") if stage2_used else None,
                    "stage2_raw_response": stage2_raw if stage2_used else "",
                    "stage2_error": stage2_error if stage2_used else "",
                    "extracted_answer": extracted,
                    "generation_error": generation_error,
                    "model_output_path": raw_path,
                }
            )
            if ok:
                break

        if ok:
            correct += 1
        raw_preview = (raw[:500] + "...") if len(raw) > 500 else raw
        rec = {
            "id": row.get("id", i),
            "correct": ok,
            "extracted_answer": extracted,
            "gold": answer_gold,
            "stage1_correct": stage1_correct,
            "stage2_used": stage2_used,
            "stage2_decision": stage2_decision,
            "stage2_model": os.environ.get("DEEPSEEK_JUDGE_MODEL", "deepseek-chat") if stage2_used else None,
            "stage2_raw_response": stage2_raw if stage2_used else "",
            "stage2_error": stage2_error if stage2_used else "",
            "model_output_path": raw_path,
            "raw_generation_preview": raw_preview,
            "pass_k": int(pass_k),
            "attempts_used": attempts_used,
            "attempts": attempts,
        }
        if generation_error:
            rec["generation_error"] = generation_error
        with open(results_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(f"LLM {model_name} Computational (transformed) pass@{pass_k}: {correct}/{total} correct")
    return correct, total


def main():
    parser = argparse.ArgumentParser(description="Run LLMs on benchmark tasks")
    parser.add_argument(
        "--provider",
        required=True,
        choices=list(PROVIDERS.keys()),
        help="API or local HF: openai, deepseek, gemini, claude, llemma / huggingface, etc.",
    )
    parser.add_argument(
        "--task",
        default="all",
        choices=[
            "all",
            "nl_suite",
            "lean4",
            "mc",
            "computational",
            "computational_transformed",
            "computational_suite",
        ],
        help="Tasks: all (incl. lean4); nl_suite = mc + computational + computational_transformed (no lean4); "
        "or a single task. For Lean 4 prover eval use scripts/run_provers.py.",
    )
    parser.add_argument("--data-dir", default=DATA_DIR, help="Directory containing full_problems.jsonl")
    parser.add_argument(
        "--minif2f-jsonl",
        default=None,
        help=(
            "InternLM-style miniF2F JSONL (e.g. minif2f-lean4.7.0.jsonl). "
            "When set, loads tasks via load_minif2f_tasks instead of --data-dir/full_problems.jsonl."
        ),
    )
    parser.add_argument(
        "--minif2f-split",
        choices=("valid", "test", "all"),
        default="test",
        help="Split filter when using --minif2f-jsonl (default: test).",
    )
    parser.add_argument("--results-dir", default=RESULTS_DIR, help="Base directory for results")
    parser.add_argument("--limit", type=int, default=None, help="Limit number of problems per task")
    parser.add_argument("--lake-path", default=None, help="Path to lake (for Lean4 verification)")
    parser.add_argument("--lean-workspace", default=None, help="Path to mathlib4 (for Lean4 verification)")
    parser.add_argument("--model", default=None, help="Override model name (e.g. gpt-4o-mini)")
    parser.add_argument(
        "--lean4-max-tokens",
        type=int,
        default=8192,
        help="Max new tokens for the `lean4` task generation (reduce truncation).",
    )
    parser.add_argument(
        "--lean4-pass-k",
        type=int,
        default=1,
        help="For Lean4 task, try up to K generations per problem and stop early on first verified completion.",
    )
    parser.add_argument(
        "--lean4-resume",
        action="store_true",
        help=(
            "For Lean4 task, resume from existing lean4_results.jsonl in --results-dir by skipping "
            "already-recorded ids and appending only pending rows."
        ),
    )
    parser.add_argument(
        "--lean4-use-mc-hint",
        action="store_true",
        help=(
            "For Lean4 task, append an MC-derived hint sentence to the natural-language problem "
            "when question/answer fields are available."
        ),
    )
    parser.add_argument(
        "--computational-max-tokens",
        type=int,
        default=2048,
        help="Max new tokens for computational and computational_transformed tasks (chain-of-thought + \\boxed{})",
    )
    parser.add_argument(
        "--computational-pass-k",
        type=int,
        default=1,
        help="For computational tasks, try up to K times per question and stop early on first correct.",
    )
    parser.add_argument(
        "--mc-max-tokens",
        type=int,
        default=1024,
        help="Max new tokens for multiple-choice tasks (raised for local HF; use --mc-max-tokens 64 for short API replies).",
    )
    parser.add_argument(
        "--category",
        action="append",
        default=None,
        help=(
            "Restrict to this problem category (``source_file`` stem, e.g. combinatorial_4_9). "
            "Repeat flag or use comma-separated values. Results go under .../llm/<provider>_<model>/<category>/."
        ),
    )
    args = parser.parse_args()

    minif2f_path = (args.minif2f_jsonl or "").strip()
    use_minif2f = bool(minif2f_path)
    if use_minif2f:
        minif2f_abs = os.path.abspath(os.path.expanduser(minif2f_path))
        if not os.path.isfile(minif2f_abs):
            print(f"error: --minif2f-jsonl not found: {minif2f_abs}", file=sys.stderr)
            sys.exit(2)
        args.minif2f_jsonl = minif2f_abs

    if use_minif2f and args.task == "nl_suite":
        print(
            "error: miniF2F JSONL has no MC/computational rows; use --task lean4 or --task all.",
            file=sys.stderr,
        )
        sys.exit(2)

    key, default_model = PROVIDERS[args.provider]
    model_name = args.model or default_model

    def _sanitize_folder(s: str) -> str:
        return str(s).replace("/", "_").replace(" ", "_")

    provider_folder = _sanitize_folder(args.provider)
    model_folder = _sanitize_folder(model_name)
    results_dir = os.path.join(args.results_dir, "llm", f"{provider_folder}_{model_folder}")
    cat_seg = category_folder_segment(args.category)
    if cat_seg:
        results_dir = os.path.join(results_dir, cat_seg)
    os.makedirs(results_dir, exist_ok=True)

    if key == "call_openai":
        def provider(prompt, system, max_tokens=4096):
            return call_openai(prompt, system, model=model_name, max_tokens=max_tokens)

        def lean4_provider(prompt, system, max_tokens=4096):
            merged, content, reasoning = call_openai_completion_parts(
                prompt, system, model=model_name, max_tokens=max_tokens
            )
            return {"raw": merged, "content": content, "reasoning_content": reasoning}
    elif key == "call_deepseek":
        def provider(prompt, system, max_tokens=4096):
            return call_deepseek(prompt, system, model=model_name, max_tokens=max_tokens)

        def lean4_provider(prompt, system, max_tokens=4096):
            merged, content, reasoning = call_deepseek_completion_parts(
                prompt, system, model=model_name, max_tokens=max_tokens
            )
            return {"raw": merged, "content": content, "reasoning_content": reasoning}
    elif key == "call_google":
        def provider(prompt, system, max_tokens=4096):
            return call_google(prompt, system, model=model_name, max_tokens=max_tokens)
    elif key == "call_huggingface":
        def provider(prompt, system, max_tokens=4096):
            return call_huggingface_causal_lm(prompt, system, model=model_name, max_tokens=max_tokens)
    else:
        def provider(prompt, system, max_tokens=4096):
            return call_anthropic(prompt, system, model=model_name, max_tokens=max_tokens)

    if key != "call_deepseek":
        lean4_provider = provider

    if key == "call_huggingface":
        print(
            f"[hf] Preloading model once (avoids duplicate loads per task): {normalize_hf_model_id(model_name)}",
            file=sys.stderr,
            flush=True,
        )
        get_hf_causal_runner(model_name)

    if use_minif2f:
        problems = load_minif2f_tasks(args.minif2f_jsonl, split=args.minif2f_split)
        for row in problems:
            sp = row.get("minif2f_split") or ""
            row.setdefault("category", f"minif2f_{sp}" if sp else "minif2f")
    else:
        problems = load_full_problems(args.data_dir)
    problems = filter_problems_by_category(problems, args.category)
    if args.task == "all":
        if use_minif2f:
            print(
                "[run_llms] miniF2F: restricting --task all to lean4 only (no MC/computational fields).",
                file=sys.stderr,
                flush=True,
            )
            tasks = ["lean4"]
        else:
            tasks = ["lean4", "mc", "computational", "computational_transformed"]
    elif args.task == "nl_suite":
        tasks = ["mc", "computational", "computational_transformed"]
    elif args.task == "computational_suite":
        tasks = ["computational", "computational_transformed"]
    else:
        tasks = [args.task]

    for task in tasks:
        if task == "lean4":
            run_lean4(
                problems,
                lean4_provider,
                model_name,
                results_dir,
                args.lake_path,
                args.lean_workspace,
                args.limit,
                lean4_max_tokens=args.lean4_max_tokens,
                lean4_pass_k=args.lean4_pass_k,
                lean4_resume=args.lean4_resume,
                lean4_use_mc_hint=args.lean4_use_mc_hint,
            )
        elif task == "mc":
            # MC must always be contextual: stem + question (no question-only evaluation).
            run_mc_additional_exams(
                problems,
                provider,
                model_name,
                results_dir,
                args.limit,
                mc_max_tokens=args.mc_max_tokens,
            )
        elif task == "computational":
            run_computational(
                problems,
                provider,
                model_name,
                results_dir,
                args.limit,
                computational_max_tokens=args.computational_max_tokens,
                pass_k=args.computational_pass_k,
            )
        elif task == "computational_transformed":
            run_computational_transformed(
                problems,
                provider,
                model_name,
                results_dir,
                args.limit,
                computational_max_tokens=args.computational_max_tokens,
                pass_k=args.computational_pass_k,
            )


if __name__ == "__main__":
    main()

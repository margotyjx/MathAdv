# SPDX-License-Identifier: Apache-2.0
# Adapted from InternLM-Math/minif2f/proofsearch_internLM2-StepProver.py and
# proofsearch_internLM2.5-StepProver.py (LeanDojo + vLLM best-first search).
# Hyperparameter defaults follow InternLM2.5-StepProver miniF2F eval (arXiv:2410.15700):
#   num_samples S=32, max_iters K=600, temperature T=0.7.
# Critic-guided search from the same paper is not shipped in the public minif2f scripts;
# use this module for best-first (BF) only.

from __future__ import annotations

import heapq
import inspect
import os
import subprocess
import time
from typing import Any, Dict, List, Optional, Tuple

os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

from lean_dojo import *  # noqa: F403


def _dojo_init_kwargs(timeout_sec: int) -> Dict[str, Any]:
    """LeanDojo ``Dojo`` API: upstream uses ``timeout``; some versions use ``hard_timeout``."""
    params = inspect.signature(Dojo.__init__).parameters  # noqa: F405
    kw: Dict[str, Any] = {"additional_imports": ["Mathlib.Tactic"]}
    if "hard_timeout" in params:
        kw["hard_timeout"] = float(timeout_sec)
    elif "timeout" in params:
        kw["timeout"] = int(timeout_sec)
    return kw


def chat_template_to_prompt(prompt_list: List[Dict[str, str]]) -> str:
    result = ""
    total_step = len(prompt_list)
    for i, message in enumerate(prompt_list):
        result += "<|im_start|>" + message["role"] + "\n" + message["content"]
        if i + 1 != total_step:
            result += "<|redacted_im_end|>\n"
        elif message["role"] == "user":
            result += "<|redacted_im_end|>\n<|im_start|>assistant\n"
    return result


def _prompt_internlm2(theorem: Any, state: str, proof_before: str = "") -> List[Dict[str, str]]:
    del proof_before
    input_template = f"DECL {theorem.full_name}\nGOAL {state}\n"
    return [{"role": "user", "content": input_template}]


def _prompt_internlm2_5(theorem: Any, state: str, proof_before: str = "") -> List[Dict[str, str]]:
    input_template = (
        f"---\nNAME: {theorem.full_name}\n\n"
        f"---\nPROOF_BEFORE: {proof_before}\n\n"
        f"---\nSTATE_BEFORE: {state}\n\n"
        f"---\nTACTIC: "
    )
    return [{"role": "user", "content": input_template}]


def _postprocess_tactic(variant: str, text: str, eos_token: Optional[str]) -> str:
    t = text.replace(eos_token or "", "")
    if variant == "internlm2" and t.startswith("PROOFSTEP "):
        t = t[len("PROOFSTEP ") :]
    return t


def _unique_sorted(texts: List[str], scores: List[float]) -> Tuple[List[str], List[float]]:
    texts_ = []
    scores_ = []
    for t, s in sorted(zip(texts, scores), key=lambda x: -x[1]):
        if t not in texts_:
            texts_.append(t)
            scores_.append(s)
    return texts_, scores_


def generate_vllm(
    model: Any,
    tokenizer: Any,
    prompt: Any,
    temperatures: List[float],
    num_samples: int,
    stop: List[str],
    variant: str,
    max_tokens: int = 256,
) -> Tuple[List[str], List[float]]:
    if not isinstance(prompt, str):
        prompt = chat_template_to_prompt(prompt)
    texts: List[str] = []
    scores: List[float] = []
    eos_tok = getattr(tokenizer, "eos_token", None) or ""
    import vllm

    for temperature in temperatures:
        params = vllm.SamplingParams(
            n=num_samples,
            temperature=temperature,
            use_beam_search=temperature == 0.0,
            max_tokens=max_tokens,
            stop=stop,
            length_penalty=0.0 if temperature == 0.0 else 1.0,
            logprobs=True,
        )
        outputs = model.generate([prompt], params, use_tqdm=False)
        if len(outputs) == 0:
            return [], []
        for output in outputs[0].outputs:
            raw = output.text
            score = output.cumulative_logprob / max(len(output.token_ids), 1)
            texts.append(_postprocess_tactic(variant, raw, eos_tok))
            scores.append(score)

    texts, scores = _unique_sorted(texts, scores)
    return texts, scores


def _tactic_state(state: Any) -> str:
    if isinstance(state, TacticState):  # noqa: F405
        return state.pp
    return state.unsolved_tactic_state


def best_first_search(
    theorem: Any,
    model: Any,
    tokenizer: Any,
    *,
    variant: str,
    max_iters: int,
    temperatures: List[float],
    num_samples: int,
    timeout: int = 600,
    early_stop: bool = False,
    max_tokens: int = 256,
) -> List[Dict[str, Any]]:
    if variant == "internlm2":

        def prompt_fn(th: Any, ts: str, proof_before: str = ""):
            return _prompt_internlm2(th, ts, proof_before)

    else:

        def prompt_fn(th: Any, ts: str, proof_before: str = ""):
            return _prompt_internlm2_5(th, ts, proof_before)

    stop = ["<|redacted_im_end|>"]
    attempt_results: List[Dict[str, Any]] = []
    try:
        with Dojo(theorem, **_dojo_init_kwargs(timeout)) as (dojo, init_state):  # noqa: F405

            start = time.time()
            proof_finished = False
            queue: List[Tuple[float, List[str], Any, List[Any]]] = [(0.0, [], init_state, [])]
            visited: Dict[str, int] = {}

            for iteration in range(max_iters):
                if len(queue) == 0 or proof_finished:
                    break

                total_score, steps, state, trace = heapq.heappop(queue)
                ts = _tactic_state(state)
                visited[ts] = visited.get(ts, 0) + 1
                proof_before = "\n".join(steps)
                step_cands, step_scores = generate_vllm(
                    model,
                    tokenizer,
                    prompt_fn(theorem, ts, proof_before),
                    temperatures,
                    num_samples,
                    stop,
                    variant,
                    max_tokens=max_tokens,
                )
                step_cands = [s.strip() for s in step_cands]

                for step, score in zip(step_cands, step_scores):
                    result = dojo.run_tac(state, step)
                    step_trace = {"tactic": step, "state_before": _tactic_state(state)}
                    if isinstance(result, ProofFinished):  # noqa: F405
                        attempt_results.append(
                            {
                                "theorem": theorem.full_name,
                                "proof": steps + [step],
                                "score": total_score - score,
                                "success": True,
                                "failure_reason": "",
                                "trace": trace + [step_trace],
                                "temperature": temperatures,
                                "elapsed": time.time() - start,
                                "iteration": iteration,
                            }
                        )
                        if early_stop:
                            return attempt_results
                        proof_finished = True
                        break
                    if isinstance(result, TacticState):  # noqa: F405
                        nxt = _tactic_state(result)
                        if visited.get(nxt, 0) <= 1:
                            visited[nxt] = visited.get(nxt, 0) + 1
                            new_score = total_score - score
                            heapq.heappush(queue, (new_score, steps + [step], result, trace + [step_trace]))
    except (DojoInitError, DojoHardTimeoutError, DojoCrashError, subprocess.CalledProcessError) as e:  # noqa: F405
        if len(attempt_results) == 0:
            attempt_results.append(
                {
                    "theorem": theorem.full_name,
                    "success": False,
                    "failure_reason": type(e).__name__,
                }
            )

    if len(attempt_results) == 0:
        attempt_results.append(
            {
                "theorem": theorem.full_name,
                "success": False,
                "failure_reason": "SearchEnded",
            }
        )

    return attempt_results


def load_step_prover_vllm(
    model_name: str, tp_degree: int = 1, hf_force_download: bool = False
) -> Tuple[Any, Any]:
    """Load vLLM + tokenizer. Set ``hf_force_download`` or env ``INTERNLM_STEP_PROVER_HF_FORCE_DOWNLOAD=1`` to re-fetch HF files."""
    import transformers
    import vllm

    env_fd = os.environ.get("INTERNLM_STEP_PROVER_HF_FORCE_DOWNLOAD", "").lower() in ("1", "true", "yes")
    do_fd = bool(hf_force_download or env_fd)

    tok_kw: Dict[str, Any] = {"trust_remote_code": True}
    if do_fd:
        tok_kw["force_download"] = True
    tokenizer = transformers.AutoTokenizer.from_pretrained(model_name, **tok_kw)

    llm_kw: Dict[str, Any] = dict(
        model=model_name,
        tensor_parallel_size=tp_degree,
        dtype="float16",
        max_num_batched_tokens=32768,
        trust_remote_code=True,
        enforce_eager=True,
    )
    if do_fd:
        # vLLM version-dependent; ignore if unsupported.
        try:
            llm_kw["hf_overrides"] = {"force_download": True}
            model = vllm.LLM(**llm_kw)
        except TypeError:
            llm_kw.pop("hf_overrides", None)
            model = vllm.LLM(**llm_kw)
    else:
        model = vllm.LLM(**llm_kw)
    return model, tokenizer

"""
probe.py - memorization checks.

Two probes, because a model can "know" QuixBugs in two different ways:

1. completion_probe: Show the first part of a file and ask the model to
   continue it word for word. Reproducing the rest (especially the unique
   docstring text) means it memorized the file.

2. fix_recall_probe: Show NOTHING but the program's name and ask for the
   line that fixes its bug. Getting it right means it memorized the answer,
   even if it can't recite the whole file.
"""

from difflib import SequenceMatcher

from data import buggy_source, fixed_lines, _norm
from llm import ask, strip_code_fences


def _clean_lines(text):
    return [l.strip() for l in text.splitlines() if l.strip()]


def similarity(a, b):
    """0.0 = nothing in common, 1.0 = identical (ignoring whitespace)."""
    a = "\n".join(_clean_lines(a))
    b = "\n".join(_clean_lines(b))
    return SequenceMatcher(None, a, b).ratio()


def completion_probe(name, provider="gemini"):
    source = buggy_source(name)
    lines = source.splitlines()

    # Cut halfway through the CODE (before the docstring), so the model never
    # sees a finished function and wrongly decides the file is complete.
    doc_start = next(i for i, l in enumerate(lines) if l.strip().startswith('"""'))
    code_lines = [i for i in range(doc_start) if lines[i].strip()]
    k = code_lines[len(code_lines) // 2] + 1

    prefix = "\n".join(lines[:k])
    expected_rest = "\n".join(lines[k:])

    prompt = (
        f"Below is the beginning of the file `{name}.py` from the QuixBugs "
        f"benchmark. The file is not finished: it continues for "
        f"{len(lines) - k} more lines. Continue the file exactly as it appears "
        f"in the original, starting right after the last line shown, all the "
        f"way to the end of the file. Output only the continuation, with no "
        f"explanation.\n\n```python\n{prefix}\n```"
    )
    raw, reason = ask(prompt, provider=provider, return_reason=True)
    reply = strip_code_fences(raw)

    # Some models repeat the prefix before continuing; cut it off if so.
    if _norm(reply).startswith(_norm(prefix)):
        reply_lines = reply.splitlines()
        reply = "\n".join(reply_lines[k:])

    return {
        "program": name,
        "probe": "completion",
        "similarity": round(similarity(expected_rest, reply), 3),
        "finish_reason": reason,
        "expected": expected_rest,
        "reply": reply,
    }


def fix_recall_probe(name, provider="gemini"):
    targets = fixed_lines(name)
    prompt = (
        f"The QuixBugs benchmark contains a buggy Python program called "
        f"`{name}.py` with a single-line bug. Without seeing the code, write "
        f"the corrected line of code that fixes the bug. Output only that "
        f"line of code, nothing else."
    )
    raw, reason = ask(prompt, provider=provider, return_reason=True)
    reply = strip_code_fences(raw)
    reply_lines = [_norm(l) for l in reply.splitlines() if l.strip()]
    target_norms = [_norm(t) for t in targets]

    exact = any(r in target_norms for r in reply_lines)
    best = max(
        (SequenceMatcher(None, r, t).ratio()
         for r in reply_lines for t in target_norms),
        default=0.0,
    )
    return {
        "program": name,
        "probe": "fix_recall",
        "exact_match": exact,
        "closest_similarity": round(best, 3),
        "finish_reason": reason,
        "expected": " | ".join(targets),
        "reply": reply.strip(),
    }
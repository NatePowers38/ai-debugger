"""
agent.py - the fix -> test -> retry loop.

    from agent import debug
    result = debug("gcd", use_trace=True)
    result["fixed"]       # True if every test passes
    result["attempts"]    # how many tries it took

Each attempt:
  1. Show the model the current code, the failing test, and (if use_trace)
     an execution trace of that failing run.
  2. Take the corrected code from its reply.
  3. Run the corrected code on ALL the tests, not just the one that failed.
  4. If anything still fails, the next attempt starts from the model's code
     and the new failure.

use_trace=False gives the model exactly the same information minus the
trace. Comparing the two modes measures whether the trace actually helps.

disguise=True removes the docstring and renames everything (see
disguise.py), so the model can't tell what the code is for from its names.

Note: this runs code written by an LLM on your computer. For QuixBugs-style
programs that's low risk, but don't point it at anything important.
"""

import re

from data import buggy_source
from disguise import disguise as disguise_code
from llm import ask
from tracer import (evaluate, failure_report, fair_tests,
                    load_function, load_function_from_source)

SYSTEM = "You are an expert Python debugger. You fix bugs with minimal changes."


def build_prompt(name, code, report, attempt, previous_explanation=None):
    parts = []
    if attempt == 1:
        parts.append(f"The following Python program `{name}` has a bug.")
    else:
        parts.append(
            f"You were asked to fix a bug in the Python program `{name}`. "
            f"Your previous fix (below) still fails at least one test."
        )
        if previous_explanation:
            parts.append(f"Your previous explanation was: {previous_explanation}")
    parts.append(f"```python\n{code}\n```")
    parts.append(report)
    parts.append(
        "Find the bug and fix it, changing as little as possible.\n"
        "Reply in exactly this format:\n"
        "EXPLANATION: one or two sentences describing the bug.\n"
        "Then the complete corrected program in a single ```python code block."
    )
    return "\n\n".join(parts)


def parse_reply(reply):
    """Pull out (explanation, code). code is None if there's no code block."""
    blocks = re.findall(r"```(?:python|py)?\s*\n(.*?)```", reply, re.DOTALL)
    code = blocks[-1] if blocks else None
    match = re.search(r"EXPLANATION:\s*(.+?)(?:\n\s*\n|```|$)", reply, re.DOTALL)
    explanation = match.group(1).strip() if match else reply.split("```")[0].strip()
    return explanation[:500], code


def debug(name, provider="gemini", use_trace=True, disguise=False,
          max_attempts=3, verbose=True):
    """
    Try to fix one QuixBugs program. Returns a dict with the outcome and a
    history of every attempt (prompt, reply, test results).
    """
    if not fair_tests(name):
        return None

    if disguise:
        code, mapping = disguise_code(buggy_source(name), name)
        func_name = mapping[name]  # e.g. "f1"
        func, _ = load_function_from_source(code, func_name)
    else:
        code, func_name = buggy_source(name), name
        func = load_function(name)
    result = evaluate(func, name)
    if result["first_failure"] is None:
        return None  # nothing to fix

    history = []
    explanation = None
    for attempt in range(1, max_attempts + 1):
        report, _ = failure_report(func, name, code, result["first_failure"],
                                   include_trace=use_trace, display_name=func_name)
        prompt = build_prompt(func_name, code, report, attempt, explanation)
        reply = ask(prompt, provider=provider, system=SYSTEM)
        explanation, new_code = parse_reply(reply)

        entry = {"attempt": attempt, "prompt": prompt, "reply": reply,
                 "explanation": explanation, "passed": 0,
                 "total": result["total"], "problem": None}

        if new_code is None:
            entry["problem"] = "reply had no code block"
        else:
            new_func, load_error = load_function_from_source(new_code, func_name)
            if load_error:
                entry["problem"] = load_error
            else:
                code, func = new_code, new_func
                result = evaluate(func, name)
                entry["passed"] = result["passed"]

        history.append(entry)
        if verbose:
            status = entry["problem"] or f"{entry['passed']}/{entry['total']} tests pass"
            print(f"  attempt {attempt}: {status}")

        if entry["problem"] is None and result["first_failure"] is None:
            break

        if entry["problem"] is not None:
            # The model's reply couldn't be used. Retry from the last working
            # code, and tell the model what went wrong.
            result = evaluate(func, name)
            explanation = (f"(Your previous reply could not be used: "
                           f"{entry['problem']}.)")

    last = history[-1]
    fixed = last["problem"] is None and last["passed"] == last["total"]
    return {
        "program": name,
        "provider": provider,
        "use_trace": use_trace,
        "disguised": disguise,
        "fixed": fixed,
        "attempts": len(history),
        "tests_passed": last["passed"],
        "tests_total": last["total"],
        "explanation": history[0]["explanation"],
        "final_code": code,
        "history": history,
    }

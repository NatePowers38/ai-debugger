"""
tracer.py - run a buggy program on a failing test and record what happened,
line by line, in a form an LLM can read.

Main entry points:

    trace_failure("gcd")          report on the original buggy program
    evaluate(func, "gcd")         run any version of gcd on all the tests
    load_function_from_source()   import an LLM's proposed fix

How it works:
  1. Load the buggy program and its test cases.
  2. Try test cases from smallest input to largest, and pick the first one
     the buggy version fails (but the correct version passes). Smaller
     inputs give shorter traces.
  3. Re-run that case with sys.settrace, recording every line executed and
     the variable values just before that line ran.
  4. Stop after max_steps, so infinite loops don't hang the notebook.
  5. Format the trace, keeping the start and end and cutting the middle.
"""

import copy
import importlib.util
import inspect
import json
import reprlib
import sys
import tempfile
import types
from itertools import count
from pathlib import Path

from data import QUIX

# ---------------------------------------------------------------------------
# Loading programs and tests
# ---------------------------------------------------------------------------

_load_counter = count()


def load_function(name, correct=False):
    """Import a QuixBugs program fresh and return its main function."""
    folder = "correct_python_programs" if correct else "python_programs"
    path = QUIX / folder / f"{name}.py"
    spec = importlib.util.spec_from_file_location(
        f"_quix_{name}_{next(_load_counter)}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return getattr(module, name)


def load_tests(name):
    """List of (inputs, expected) pairs, or None if this program has no JSON tests."""
    path = QUIX / "json_testcases" / f"{name}.json"
    if not path.exists():
        return None
    with open(path) as f:
        return [tuple(json.loads(line)) for line in f if line.strip()]


def _normalize(value):
    """Make results comparable to JSON test data (tuples become lists, etc.)."""
    try:
        return json.loads(json.dumps(value))
    except (TypeError, ValueError):
        return value


def passes(name, inputs, actual, expected):
    if name == "sqrt":  # QuixBugs checks sqrt within a tolerance
        return isinstance(actual, (int, float)) and abs(actual - expected) <= inputs[-1]
    return _normalize(actual) == _normalize(expected)


# ---------------------------------------------------------------------------
# Tracing
# ---------------------------------------------------------------------------

class StepLimit(BaseException):
    """Raised inside the traced program when it runs too long.
    BaseException so the program's own `except Exception` can't swallow it."""


_short = reprlib.Repr()
_short.maxstring = 40
_short.maxother = 40
_short.maxlist = 8
_short.maxtuple = 8
_short.maxdict = 6
_short.maxset = 6
_short.maxlevel = 3


# A roomier version for the test's inputs/expected/actual, where cutting
# values short could hide the bug (e.g. a missing duplicate at the end).
_long = reprlib.Repr()
_long.maxstring = 300
_long.maxother = 300
_long.maxlist = 60
_long.maxtuple = 60
_long.maxdict = 30
_long.maxset = 30
_long.maxlevel = 5


def short_repr(value, long=False):
    try:
        return (_long if long else _short).repr(value)
    except Exception:
        return "<too deep to print>"


def _line_text(frame):
    try:
        return inspect.getframeinfo(frame, 1).code_context[0]
    except Exception:
        return ""


def run_traced(func, args, max_steps=2000, record=True):
    """
    Call func(*args) while recording every line it executes.

    With record=False, only counts steps (much faster), for running tests.

    Returns a dict:
        status: "ok" | "error" | "step_limit"
        n_steps: how many lines ran
        value:  the return value (if ok)
        error:  "TypeError: ..." (if error)
        steps:  list of recorded events
    """
    target_file = func.__code__.co_filename
    steps = []
    counter = [0]

    def count_only(frame, event, arg):
        if event == "line":
            counter[0] += 1
            if counter[0] > max_steps:
                raise StepLimit()
        return count_only

    def depth_of(frame):
        d, f = 0, frame.f_back
        while f is not None:
            if f.f_code.co_filename == target_file:
                d += 1
            f = f.f_back
        return d

    def local_trace(frame, event, arg):
        if event == "line":
            counter[0] += 1
            if counter[0] > max_steps:
                raise StepLimit()
            steps.append({
                "kind": "line",
                "func": frame.f_code.co_name,
                "frame": id(frame),
                "depth": depth_of(frame),
                "line": frame.f_lineno,
                "locals": {k: short_repr(v) for k, v in frame.f_locals.items()
                           if not k.startswith("__")},
            })
        elif event == "return" and not (steps and steps[-1]["kind"] == "exception"
                                         and steps[-1]["frame"] == id(frame)):
            is_yield = bool(frame.f_code.co_flags & inspect.CO_GENERATOR) and \
                "yield" in _line_text(frame)
            steps.append({"kind": "yield" if is_yield else "return",
                          "func": frame.f_code.co_name,
                          "frame": id(frame), "depth": depth_of(frame),
                          "line": frame.f_lineno, "value": short_repr(arg)})
        elif event == "exception":
            exc_type, exc, _ = arg
            if exc_type is not StepLimit:
                steps.append({"kind": "exception", "func": frame.f_code.co_name,
                              "frame": id(frame), "depth": depth_of(frame),
                              "line": frame.f_lineno,
                              "value": f"{exc_type.__name__}: {exc}"})
        return local_trace

    def global_trace(frame, event, arg):
        if frame.f_code.co_filename == target_file:
            return local_trace if record else count_only
        return None

    result = {"status": "ok", "value": None, "error": None, "steps": steps,
              "n_steps": 0}
    old_trace = sys.gettrace()
    sys.settrace(global_trace)
    try:
        value = func(*args)
        # Generators (e.g. flatten) only run when consumed, so consume them
        # while tracing is still on.
        if isinstance(value, types.GeneratorType):
            value = list(value)
        result["value"] = value
    except StepLimit:
        result["status"] = "step_limit"
    except RecursionError:
        result["status"] = "error"
        result["error"] = "RecursionError: maximum recursion depth exceeded"
    except Exception as e:
        result["status"] = "error"
        result["error"] = f"{type(e).__name__}: {e}"
    finally:
        sys.settrace(old_trace)
    result["n_steps"] = min(counter[0], max_steps)
    return result


# ---------------------------------------------------------------------------
# Loading candidate fixes
# ---------------------------------------------------------------------------

_TMP = Path(tempfile.mkdtemp(prefix="aidebug_"))


def load_function_from_source(source, name):
    """
    Import code written as a string (e.g. an LLM's proposed fix).
    Returns (function, None) on success or (None, error message).
    """
    path = _TMP / f"candidate_{next(_load_counter)}.py"
    path.write_text(source)
    try:
        spec = importlib.util.spec_from_file_location(path.stem, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    except Exception as e:
        return None, f"the code could not be loaded: {type(e).__name__}: {e}"
    func = getattr(module, name, None)
    if not callable(func):
        return None, f"the code does not define a function called {name}"
    return func, None


# ---------------------------------------------------------------------------
# Running the tests
# ---------------------------------------------------------------------------

_fair_cache = {}


def fair_tests(name, max_steps=2000):
    """
    Test cases (smallest input first) that the CORRECT version passes within
    max_steps. Cases even the correct version can't finish are left out, so
    no fix is ever judged on an unfair test.
    """
    key = (name, max_steps)
    if key not in _fair_cache:
        tests = load_tests(name)
        if tests is None:
            _fair_cache[key] = None
        else:
            correct = load_function(name, correct=True)
            fair = []
            for inputs, expected in sorted(tests, key=lambda t: len(json.dumps(t[0]))):
                run = run_traced(correct, copy.deepcopy(inputs), max_steps, record=False)
                if run["status"] == "ok" and passes(name, inputs, run["value"], expected):
                    fair.append((inputs, expected))
            _fair_cache[key] = fair
    return _fair_cache[key]


def evaluate(func, name, max_steps=2000, slack=5):
    """
    Run func on every fair test. A candidate fix gets `slack` times the step
    budget, so a fix that is a bit slower than the reference still counts.

    Returns {"passed": int, "total": int, "first_failure": (inputs, expected, run) or None}
    """
    tests = fair_tests(name, max_steps)
    passed, first_failure = 0, None
    for inputs, expected in tests:
        # Each run gets its own copy: some programs modify their input lists.
        run = run_traced(func, copy.deepcopy(inputs), max_steps * slack, record=False)
        if run["status"] == "ok" and passes(name, inputs, run["value"], expected):
            passed += 1
        elif first_failure is None:
            first_failure = (inputs, expected, run)
    return {"passed": passed, "total": len(tests), "first_failure": first_failure}


# ---------------------------------------------------------------------------
# Formatting for the LLM
# ---------------------------------------------------------------------------

def format_steps(steps, source_lines, head=8, tail=30):
    """
    One line of text per step. Variables are shown in full the first time a
    function call is seen, then only when they change. Long traces keep the
    first `head` and last `tail` steps.
    """
    last_locals = {}
    out = []
    for i, s in enumerate(steps, 1):
        indent = "  " * min(s["depth"], 4)  # cap so deep recursion stays readable
        prefix = f"#{i:<5} depth {s['depth']:<3} {indent}{s['func']}"
        if s["kind"] == "line":
            line_no = s["line"]
            code = source_lines[line_no - 1].strip() if 0 < line_no <= len(source_lines) else "?"
            prev = last_locals.get(s["frame"])
            if prev is None:
                shown = s["locals"]
            else:
                shown = {k: v for k, v in s["locals"].items() if prev.get(k) != v}
            last_locals[s["frame"]] = s["locals"]
            vars_text = ", ".join(f"{k}={v}" for k, v in shown.items())
            out.append(f"{prefix} line {line_no}: {code}"
                       + (f"    [{vars_text}]" if vars_text else ""))
        elif s["kind"] == "return":
            out.append(f"{prefix} returned {s['value']}")
        elif s["kind"] == "yield":
            out.append(f"{prefix} yielded {s['value']}")
        elif s["kind"] == "exception":
            out.append(f"{prefix} raised {s['value']} at line {s['line']}")

    if len(out) > head + tail:
        omitted = len(out) - head - tail
        out = out[:head] + [f"... ({omitted} steps omitted) ..."] + out[-tail:]
    return out


def describe_outcome(run):
    if run["status"] == "ok":
        return f"returned {short_repr(run['value'], long=True)}"
    if run["status"] == "error":
        return f"crashed with {run['error']}"
    return (f"did not finish: stopped after {run['n_steps']} steps "
            f"(probably an infinite loop or runaway recursion)")


def failure_report(func, name, source, failure, include_trace=True,
                   max_steps=2000, head=8, tail=30, display_name=None):
    """
    Text describing one failing test, optionally with an execution trace.
    `failure` is the (inputs, expected, run) tuple from evaluate().
    display_name: the function name to show (e.g. "f1" for disguised code).
    """
    inputs, expected, run = failure
    args_text = ", ".join(short_repr(a, long=True) for a in inputs)
    lines = [
        f"Failing test: {display_name or name}({args_text})",
        f"Expected:     {short_repr(expected, long=True)}",
        f"Actual:       {describe_outcome(run)}",
    ]
    n_steps = None
    if include_trace:
        traced = run_traced(func, copy.deepcopy(inputs), max_steps, record=True)
        n_steps = len(traced["steps"])
        note = (f", recording stopped at the {max_steps}-line limit"
                if traced["status"] == "step_limit" else "")
        lines += [
            "",
            f"Execution trace ({n_steps} events{note}). Each step shows "
            f"the recursion depth, the line about to run, and the variables "
            f"that changed since that function call's previous step:",
            *format_steps(traced["steps"], source.splitlines(), head, tail),
        ]
    return "\n".join(lines), n_steps


def trace_failure(name, max_steps=2000, head=8, tail=30):
    """
    Report for the ORIGINAL buggy QuixBugs program on its smallest failing
    fair test. Returns a dict (text, inputs, expected, status, n_steps) or
    None if there's no usable failing test.
    """
    if not fair_tests(name, max_steps):
        return None
    func = load_function(name)
    result = evaluate(func, name, max_steps)
    if result["first_failure"] is None:
        return None
    source = (QUIX / "python_programs" / f"{name}.py").read_text()
    text, n_steps = failure_report(func, name, source, result["first_failure"],
                                   True, max_steps, head, tail)
    inputs, expected, run = result["first_failure"]
    return {
        "program": name,
        "inputs": inputs,
        "expected": expected,
        "status": run["status"],
        "n_steps": n_steps,
        "text": text,
    }

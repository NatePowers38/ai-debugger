"""
data.py - loading QuixBugs programs and the dev/test split.

QuixBugs layout (inside data/quixbugs/):
    python_programs/<name>.py          the buggy version (code, then a docstring)
    correct_python_programs/<name>.py  the fixed version
    json_testcases/<name>.json         test inputs and expected outputs
"""

import json
import random
from pathlib import Path

ROOT = Path(__file__).parent
QUIX = ROOT / "data" / "quixbugs"
SPLIT_FILE = ROOT / "data" / "split.json"

# Helper files in python_programs that are not benchmark programs
_NOT_PROGRAMS = {"node"}


def list_programs():
    """Names of the 40 QuixBugs Python programs, e.g. 'gcd', 'quicksort'."""
    names = []
    for f in sorted((QUIX / "python_programs").glob("*.py")):
        name = f.stem
        if name in _NOT_PROGRAMS or name.endswith("_test"):
            continue
        names.append(name)
    return names


def buggy_source(name):
    return (QUIX / "python_programs" / f"{name}.py").read_text()


def correct_source(name):
    return (QUIX / "correct_python_programs" / f"{name}.py").read_text()


def _norm(line):
    """Compare lines ignoring all whitespace."""
    return "".join(line.split())


def fixed_lines(name):
    """
    Lines that appear in the correct version but not in the buggy one,
    i.e. what the fix added. Used to score whether a model 'knows' the fix.
    """
    buggy = {_norm(l) for l in buggy_source(name).splitlines()}
    out = []
    for line in correct_source(name).splitlines():
        n = _norm(line)
        if n and n not in buggy and not n.startswith("#"):
            out.append(line.strip())
    return out


def make_split(test_fraction=0.5, seed=42):
    """
    Split programs into dev (build and tune on these) and test (don't look
    until the end). The split is saved to data/split.json the first time and
    reused after that, so it can never silently change.
    """
    if SPLIT_FILE.exists():
        return json.loads(SPLIT_FILE.read_text())

    names = list_programs()
    rng = random.Random(seed)
    rng.shuffle(names)
    n_test = round(len(names) * test_fraction)
    split = {"dev": sorted(names[n_test:]), "test": sorted(names[:n_test])}
    SPLIT_FILE.write_text(json.dumps(split, indent=2))
    return split

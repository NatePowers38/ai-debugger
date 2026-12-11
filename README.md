# Can Execution Traces Help AI Debug Code?

An LLM debugging agent that records **line-by-line execution traces** of buggy Python programs, plus a controlled experiment testing whether those traces actually help the model fix bugs.

**Short answer: they didn't.** Across two very different models, a held-out test set, disguised code, and repeated runs, giving the model a trace never produced a consistent improvement over giving it just the failing test.

![Project poster](docs/poster.png)

*Final project for AI 2010: Introduction to Applied AI, Iowa State University (Fall 2026). Slides: [docs/slides.pdf](docs/slides.pdf) · Poster: [docs/poster.pdf](docs/poster.pdf)*

---

## The question

Human programmers debug by watching what code *does*: print statements, breakpoints, stepping through loops. Does an AI benefit from the same view? Or does it already have what it needs from the code and a failing test?

## How it works

For each buggy program, the agent runs a **generate → test → revise** loop:

1. **Find** the smallest test case the buggy code fails (and confirm the correct version passes it, so the test is fair).
2. **Trace** that test with `sys.settrace`, recording every line executed and which variables changed. A step limit stops infinite loops; long traces keep the first 8 and last 30 steps.
3. **Ask** the model for a fix, giving it the code, the failing test (input / expected / actual), and, in trace mode, the trace.
4. **Check** the proposed fix against *all* the tests. If anything still fails, trace the new failure and retry (up to 3 attempts).

Example of what the model sees for `bitcount(13)`, which loops forever:

```
Failing test: bitcount(13)
Expected:     3
Actual:       did not finish (infinite loop)

#3     line 5: n ^= n - 1
#4     line 6: count += 1    [n=1]
#5     line 4: while n:      [count=1]
...  (1,962 steps omitted)  ...
#2000  line 4: while n:      [count=666]
```

The **no-trace** condition sends exactly the same prompt minus the trace, so the trace is the only thing that changes.

## Methodology

- **Dataset:** [QuixBugs](https://github.com/jkoppel/QuixBugs): 40 classic algorithm programs, each with one human-written single-line bug, a corrected version, and tests. 31 are usable here (9 graph programs build their tests in code).
- **Dev/test split, made once up front:** 17 programs for building and tuning, 14 held out and run only at the end.
- **Memorization check:** QuixBugs has been public since 2017, so I checked whether Gemini had memorized it. Given only a program's name, it recalled **0/40** fixes; asked to recite files, it averaged **0.26** similarity (0 = nothing alike, 1 = identical).
- **Disguised code:** a second version of every program with docstrings removed and every name replaced (`bitcount` → `f1`, `count` → `v2`). Same logic, same bug (verified on all 31), so the failing test is the only clue to what the code is *supposed* to do.
- **Fair grading:** fixes are only graded on tests the correct reference solution passes within the step budget.

## Results

**Gemini 2.5 Flash** (fixed / programs, dev + test):

|                 | With trace | No trace |
|-----------------|-----------:|---------:|
| Original code   | 31/31      | 30/31    |
| Disguised code  | 30/31      | 30/31    |

**Qwen2.5-Coder-7B, running locally** (disguised code, 4 identical runs, out of 31):

|            | Run 1 | Run 2 | Run 3 | Run 4 | Average |
|------------|------:|------:|------:|------:|--------:|
| With trace | 15    | 15    | 12    | 11    | 13.3    |
| No trace   | 15    | 15    | 16    | 15    | 15.3    |

### Findings

- **No benefit from the trace.** For Gemini, the trace was one program behind on the dev set and one ahead on the test set. For the 7B model, it never came out ahead in four runs. 7 of the 62 local cases flipped between fixed and not fixed across *identical* reruns, so differences of a program or two are within run-to-run noise.
- **Model strength mattered far more:** 97% vs. 46% fixed on disguised code.
- **Intent matters:** disguised code needed more retries (≈1.3 attempts vs. 1.0–1.1 for Gemini), but the trace didn't make up for the missing intent. Gemini still named "Kadane's algorithm" in fully disguised code, so structure alone gives some intent away.
- **No time cost either:** about 6 seconds per attempt on the local model with or without the trace.

**Interpretation:** for short, single-function bugs, the failing test (input, expected output, actual output) already carries most of the signal a model needs. This contrasts with [LDB (Zhong et al., 2024)](https://arxiv.org/abs/2402.16906), which found gains from more *selective* runtime information with older models, which makes trace design a natural next thing to test.

## Limitations

- Small sample (14 held-out programs); differences of one or two programs aren't statistically meaningful.
- QuixBugs bugs are one-line bugs in short functions; real bugs often span files.
- The loop only works when tests define correct behavior.
- Gemini conditions ran once; the local model ran 4 times, on disguised code only.

## Repository layout

| File | What it does |
|---|---|
| `tracer.py` | Runs programs under `sys.settrace`, finds the smallest fair failing test, formats traces |
| `agent.py` | The generate → test → revise loop (trace or no-trace, original or disguised) |
| `disguise.py` | Strips docstrings/comments and renames every function and variable (AST-based) |
| `llm.py` | One interface for Gemini (API) and LM Studio (local), both via the OpenAI-compatible API |
| `probe.py` | The two memorization probes |
| `data.py` | Loads QuixBugs and makes the fixed dev/test split |
| `experiments.ipynb` | Runs the Gemini experiments and shows results |
| `run_local.py` | Runs the local-model experiment (resumable; `--run N` for repeats, `--compare`) |
| `results/` | Every result as CSV, plus full prompt/reply histories for the Gemini runs |
| `data/quixbugs/` | The QuixBugs benchmark (MIT license, see its LICENSE) |

## Running it

```bash
pip install -r requirements.txt
```

- **Gemini:** get a free API key from Google AI Studio and set `GEMINI_API_KEY` (the notebook will prompt for it), then run `experiments.ipynb`.
- **Local model:** install [LM Studio](https://lmstudio.ai), load `qwen2.5-coder-7b-instruct`, start its server, then `python run_local.py --check` followed by `python run_local.py`.

Note: the agent executes LLM-written code on your machine. That's low-risk for these small programs, but don't point it at anything important.

## Credits

- QuixBugs: Lin, Koppel, Chen & Solar-Lezama, *QuixBugs: A Multi-Lingual Program Repair Benchmark Set Based on the Quixey Challenge* (2017).
- LDB: Zhong, Wang & Shang, *Debug like a Human: A Large Language Model Debugger via Verifying Runtime Execution Step-by-step* (ACL Findings 2024).
- Course: AI 2010, Iowa State University; instructor Adisak Sukul.
- Code written with help from Claude (Anthropic); experiment design, runs and analysis by Nate.

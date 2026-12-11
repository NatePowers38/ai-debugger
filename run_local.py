"""
run_local.py - run the disguised experiment on the local LM Studio model.

Usage (from a Command Prompt in this folder, with LM Studio's server running):
    python run_local.py --check    quick test: one program, shows how long it takes
    python run_local.py            the full run (saves after every program; rerun to resume)
    python run_local.py --run 2    a repeat run, saved separately (agent_local_disguised_run2.csv)
    python run_local.py --compare  summary of every run side by side

No Gemini key needed.
"""
import os
import sys
import time

import pandas as pd

from agent import debug
from data import make_split
from llm import ask, PROVIDERS

PROVIDER = "lmstudio"
PATH = os.path.join("results", "agent_local_disguised.csv")  # run 1


def run_path(n):
    return PATH if n == 1 else os.path.join("results", f"agent_local_disguised_run{n}.csv")


def compare():
    rows = []
    n = 1
    while os.path.exists(run_path(n)):
        df = pd.read_csv(run_path(n))
        for (st, tr), g in df.groupby(["set", "use_trace"]):
            rows.append({"run": n, "set": st, "trace": tr, "fixed": int(g["fixed"].sum()), "programs": len(g)})
        n += 1
    t = pd.DataFrame(rows)
    print(t.pivot_table(index=["set", "trace"], columns="run", values="fixed"))
    tot = t.groupby(["run", "trace"])["fixed"].sum().unstack()
    tot.columns = ["no trace", "with trace"]
    print("\nTotals per run (out of 31):")
    print(tot)

    # Timing, for runs that recorded it
    timed = []
    n = 1
    while os.path.exists(run_path(n)):
        df = pd.read_csv(run_path(n))
        if "seconds" in df.columns:
            df["run"] = n
            timed.append(df)
        n += 1
    if timed:
        df = pd.concat(timed)
        print("\nSeconds per program (timed runs only):")
        print(df.groupby("use_trace")["seconds"].describe()[["count", "mean", "50%", "min", "max"]].round(1))
        print("\nSeconds per program, by whether it was fixed:")
        print(df.groupby(["use_trace", "fixed"])["seconds"].agg(["count", "mean"]).round(1))
        print("\nSeconds per attempt:")
        df["sec_per_attempt"] = df["seconds"] / df["attempts"]
        print(df.groupby("use_trace")["sec_per_attempt"].mean().round(1))


def check_server():
    print(f"Connecting to LM Studio (model: {PROVIDERS[PROVIDER]['model']})...")
    try:
        reply = ask("Reply with just the word OK.", provider=PROVIDER, retries=1)
    except Exception as e:
        print("\nCould not reach the model:", e)
        print("Check that LM Studio's server is running (lms server start), the model is loaded")
        print("(lms ps), and that the model name in llm.py matches what 'lms ps' shows.")
        sys.exit(1)
    print("Model replied:", reply.strip()[:50])


def summary():
    df = pd.read_csv(PATH)
    df["unusable_reply"] = df["last_problem"].notna()
    print(df.groupby(["set", "use_trace"]).agg(
        programs=("program", "count"), fixed=("fixed", "sum"),
        avg_attempts=("attempts", "mean"), unusable_replies=("unusable_reply", "sum")).round(2))


def main():
    global PATH
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    os.makedirs("results", exist_ok=True)
    if "--compare" in sys.argv:
        compare()
        return
    if "--run" in sys.argv:
        PATH = run_path(int(sys.argv[sys.argv.index("--run") + 1]))
        print("Saving to", PATH)
    check_server()
    split = make_split()

    if "--check" in sys.argv:
        t = time.time()
        r = debug("gcd", provider=PROVIDER, use_trace=True, disguise=True)
        print(f"\ngcd: fixed={r['fixed']}, attempts={r['attempts']}, took {time.time() - t:.0f}s")
        print("Last problem (if any):", r["history"][-1]["problem"])
        return

    done = pd.read_csv(PATH) if os.path.exists(PATH) else pd.DataFrame(columns=["program", "use_trace"])
    done_keys = set(zip(done["program"], done["use_trace"]))
    jobs = [(n, t) for n in split["dev"] + split["test"] for t in (True, False)]
    start = time.time()
    for i, (name, use_trace) in enumerate(jobs, 1):
        if (name, use_trace) in done_keys:
            continue
        t0 = time.time()
        print(f"[{i}/{len(jobs)}] {name} (trace={use_trace})", flush=True)
        try:
            r = debug(name, provider=PROVIDER, use_trace=use_trace, disguise=True)
        except Exception as e:
            print("  error:", e)
            continue
        if r is None:
            continue
        row = {k: v for k, v in r.items() if k not in ("history", "final_code")}
        row["set"] = "dev" if name in split["dev"] else "test"
        row["last_problem"] = r["history"][-1]["problem"]
        row["seconds"] = round(time.time() - t0, 1)
        pd.DataFrame([row]).to_csv(PATH, mode="a", header=not os.path.exists(PATH), index=False)
        print(f"  fixed={r['fixed']} attempts={r['attempts']} ({time.time() - t0:.0f}s, "
              f"{(time.time() - start) / 60:.0f} min so far)", flush=True)
    print("\nDone.\n")
    summary()


if __name__ == "__main__":
    main()

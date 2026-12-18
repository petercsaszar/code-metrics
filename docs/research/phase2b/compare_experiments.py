"""Compare baseline vs corrected experiment outputs and check them against the pre-registered predictions.

Usage: python3 compare_experiments.py baseline.txt observed.txt preregistered_expectations.json
Prints a Markdown table of every experiment whose output differs, with the verdict
(MATCH = observed equals the pre-registered prediction, MISMATCH otherwise) and a list of
experiments that were predicted unchanged but changed (or vice-versa).
"""
import json
import re
import sys


def parse(path):
    out, cur = {}, None
    for line in open(path, encoding="utf-8"):
        line = line.rstrip("\n")
        m = re.match(r"### (\S+) ?(.*)", line)
        if m:
            cur = m.group(1)
            out[cur] = {"title": m.group(2), "lines": []}
        elif cur and line.strip():
            out[cur]["lines"].append(line.strip())
    return out


def norm(lines):
    return sorted(l for l in lines if l != "(no diagnostics)" and not l.startswith("(compilation has"))


def main(base_path, obs_path, pre_path):
    base, obs = parse(base_path), parse(obs_path)
    pre = json.load(open(pre_path, encoding="utf-8"))["changed"]
    rows, problems = [], []
    for exp in base:
        b, o = norm(base[exp]["lines"]), norm(obs.get(exp, {"lines": ["<missing>"]})["lines"])
        predicted = norm(pre[exp]) if exp in pre else b
        changed = b != o
        if changed or exp in pre:
            verdict = "MATCH" if o == predicted else "MISMATCH"
            rows.append((exp, base[exp]["title"][:70], "; ".join(b) or "none", "; ".join(o) or "none", verdict))
        if o != predicted:
            problems.append(exp)
    print("| Experiment | Description | Baseline v1.0.0 | Corrected v1.1.0 | vs. pre-registered |\n|---|---|---|---|---|")
    for r in rows:
        print("| " + " | ".join(x.replace("|", "/") for x in r) + " |")
    unchanged = [e for e in base if norm(base[e]["lines"]) == norm(obs.get(e, {"lines": []})["lines"])]
    print(f"\nExperiments: {len(base)}; changed: {len(rows)}; unchanged: {len(unchanged)}; "
          f"prediction mismatches: {len(problems)} {problems}")


if __name__ == "__main__":
    main(*sys.argv[1:4])

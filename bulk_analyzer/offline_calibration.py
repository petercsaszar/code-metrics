"""
offline_calibration.py

Threshold calibration and sensitivity analysis computed OFFLINE from the analyzer's structured metrics exports
(``--metrics-output``); the static analyzer is never re-run. Replaces ``threshold_analyzer.py``, which re-ran the
analyzer with "extreme" thresholds and therefore only ever saw entities that violate threshold 0
(zero values, size-excluded classes and non-applicable entities were absent).

    python -m bulk_analyzer.offline_calibration --runs <results>/raw --out <results>/derived/calibration \
        [--milestone M] [--exclude-error-files] [--min-methods N --min-members N]

Layout read:  <runs>/<project_id>/<milestone>/metrics.json  (+ optional run.json with the batch runner's status)

This module produces DESCRIPTIVE material (distributions, violation counts per candidate threshold, knee points).
A knee point is a feature of the violation-count curve, not evidence that the threshold is optimal or diagnostically
relevant; choosing thresholds is a methodological decision for the researchers.

Population definitions (every share uses an explicit denominator):
  measured  = entities whose metric status is "value" in runs with project status != failed
  eligible  = measured AND (LCOM metrics only) the size policy is met; for all other metrics eligible == measured
Observations from different milestones of one project are repeated measures of the same entities: pooled counts are
descriptive only and must not be treated as independent samples (use --milestone or the per-project tables).
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from collections import defaultdict

from bulk_analyzer.metrics_export import (
    METRICS, SIZE_POLICY_METRICS, ExportError, configured_min_size, exceeds, is_eligible, iter_observations, load_export,
)

# Candidate-threshold grids (a threshold t means: violation iff value > t, or value < t for MI).
def _frange(start: float, stop: float, step: float) -> list[float]:
    n = int(round((stop - start) / step))
    return [round(start + i * step, 10) for i in range(n + 1)]

GRIDS: dict[str, list[float]] = {
    "bumpy_road": _frange(0, 10, 0.1),
    "parameter_count": _frange(0, 10, 1),
    "lcom4": _frange(0, 10, 1),
    "lcom5": _frange(0, 2, 0.05),          # LCOM5 is not bounded by 1 (it reaches k/(k-1) <= 2)
    "maintainability_index": _frange(0, 100, 5),
    "cyclomatic_complexity": _frange(0, 30, 1),
    "class_coupling": _frange(0, 40, 1),   # NOTE: no offset. The legacy script evaluated `v > 10 + t` (see THRESHOLD_ANALYSIS.md)
}


def percentile(sorted_values: list[float], p: float) -> float:
    """Linear-interpolation percentile (p in [0,100]) of an ascending list."""
    if not sorted_values:
        raise ValueError("empty sample")
    pos = (len(sorted_values) - 1) * p / 100.0
    lo = int(pos)
    hi = min(lo + 1, len(sorted_values) - 1)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


def mad(values: list[float]) -> float:
    s = sorted(values)
    med = percentile(s, 50)
    return percentile(sorted(abs(v - med) for v in values), 50)


def distribution_summary(values: list[float]) -> dict:
    s = sorted(values)
    if not s:
        return {"n": 0}
    return {
        "n": len(s), "zeros": sum(1 for v in s if v == 0), "min": s[0], "p25": percentile(s, 25), "median": percentile(s, 50),
        "p75": percentile(s, 75), "p90": percentile(s, 90), "p95": percentile(s, 95), "p99": percentile(s, 99), "max": s[-1],
        "mean": sum(s) / len(s), "mad": mad(s),
    }


def sweep(values: list[float], metric_key: str, grid: list[float] | None = None) -> list[tuple[float, int]]:
    """(threshold, number of violations) for every candidate threshold, with the analyzer's exact comparison."""
    op = METRICS[metric_key].op
    return [(t, sum(1 for v in values if exceeds(op, v, t))) for t in (grid if grid is not None else GRIDS[metric_key])]


def strictness_ordered(points: list[tuple[float, int]], metric_key: str) -> list[tuple[float, int]]:
    """Points ordered from the most permissive to the strictest threshold (descending threshold for '<' metrics)."""
    return sorted(points, key=lambda p: p[0], reverse=(METRICS[metric_key].op == "<"))


def knee_candidate(points: list[tuple[float, int]], metric_key: str) -> float | None:
    """
    Kneedle knee of the violation-count curve, computed in the direction in which the curve is monotone.
    The x axis is "strictness": for metrics violated when value > t, strictness grows with t; for Maintainability Index
    (violated when value < t) strictness grows as t FALLS, so the curve is reversed before the knee search.
    The legacy notebook applied (convex, decreasing) to the raw MI threshold axis, where the count INCREASES with t.
    Returns the knee in threshold units, or None (kneed missing, fewer than 3 points, or no knee).
    """
    try:
        from kneed import KneeLocator
    except ImportError:
        return None
    if len(points) < 3:
        return None
    ordered = strictness_ordered(points, metric_key)
    xs = list(range(len(ordered)))                      # strictness rank (equidistant, monotone)
    ys = [c for _, c in ordered]
    if len(set(ys)) < 2:
        return None
    knee = KneeLocator(xs, ys, curve="convex", direction="decreasing").knee
    return None if knee is None else ordered[int(knee)][0]


# ----------------------------------------------------------------------------------------------------------------
# run discovery
# ----------------------------------------------------------------------------------------------------------------

def discover_runs(runs_dir: str, milestone: str | None = None, skip_reused: bool = False) -> list[dict]:
    runs = []
    for project_id in sorted(os.listdir(runs_dir)):
        pdir = os.path.join(runs_dir, project_id)
        if not os.path.isdir(pdir):
            continue
        for ms in sorted(os.listdir(pdir)):
            mdir = os.path.join(pdir, ms)
            path = os.path.join(mdir, "metrics.json")
            if not os.path.isfile(path) or (milestone and ms != milestone):
                continue
            if skip_reused:
                run_json = os.path.join(mdir, "run.json")
                if os.path.isfile(run_json) and json.load(open(run_json, encoding="utf-8")).get("reused_from"):
                    continue    # identical commit already counted under an earlier milestone (no duplicate observations)
            runs.append({"project_id": project_id, "milestone": ms, "metrics_path": path})
    return runs


def collect(runs: list[dict], *, exclude_error_files: bool = False, min_methods: int | None = None,
            min_members: int | None = None) -> tuple[dict, list[dict]]:
    """Per metric: list of (project_id, milestone, value, eligible). Also returns per-run accounting rows."""
    data: dict[str, list[tuple[str, str, float, bool]]] = {k: [] for k in METRICS}
    accounting: list[dict] = []
    for run in runs:
        try:
            export = load_export(run["metrics_path"])
        except ExportError as exc:
            accounting.append({**run, "status": "unreadable", "detail": str(exc)})
            continue
        accounting.append({**run, "status": export["status"], "detail": export.get("failure") or ""})
        for key in METRICS:
            mm, mb = (min_methods, min_members)
            if key in SIZE_POLICY_METRICS and (mm is None or mb is None):
                cfg_mm, cfg_mb = configured_min_size(export, key)
                mm = cfg_mm if mm is None else mm
                mb = cfg_mb if mb is None else mb
            for obs in iter_observations(export, key):
                if obs.status != "value":
                    continue
                if exclude_error_files and obs.file_has_errors:
                    continue
                eligible = is_eligible(obs.attributes, mm, mb) if key in SIZE_POLICY_METRICS else True
                data[key].append((run["project_id"], run["milestone"], obs.value, eligible))
    return data, accounting


def build_tables(data: dict) -> tuple[list[dict], dict]:
    rows, summaries = [], {}
    for key, observations in data.items():
        spec = METRICS[key]
        for population in ("measured", "eligible"):
            vals = [v for _p, _m, v, el in observations if population == "measured" or el]
            if population == "eligible" and key not in SIZE_POLICY_METRICS:
                continue
            summaries[f"{key}/{population}"] = distribution_summary(vals)
            curve = sweep(vals, key)
            knee = knee_candidate(curve, key)
            n = len(vals)
            for t, c in curve:
                rows.append({"metric": key, "diagnostic_id": spec.diagnostic_id, "population": population, "operator": spec.op,
                             "threshold": t, "violations": c, "n": n, "share": (c / n) if n else "", "knee_candidate": "yes" if t == knee else ""})
    return rows, summaries


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--runs", required=True, help="raw results directory: <project>/<milestone>/metrics.json")
    ap.add_argument("--out", required=True, help="output directory for the derived tables")
    ap.add_argument("--milestone", help="restrict to one milestone key (avoids pooling repeated measures)")
    ap.add_argument("--skip-reused", action="store_true",
                    help="skip snapshots whose commit equals an earlier milestone's (avoids counting identical code twice)")
    ap.add_argument("--exclude-error-files", action="store_true", help="drop entities in files that contain compile errors")
    ap.add_argument("--min-methods", type=int, help="override the LCOM minimum instance-method count")
    ap.add_argument("--min-members", type=int, help="override the LCOM minimum tracked-member count")
    args = ap.parse_args(argv)

    runs = discover_runs(args.runs, args.milestone, args.skip_reused)
    if not runs:
        print(f"no metrics.json found under {args.runs}", file=sys.stderr)
        return 2
    data, accounting = collect(runs, exclude_error_files=args.exclude_error_files,
                               min_methods=args.min_methods, min_members=args.min_members)
    rows, summaries = build_tables(data)

    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, "threshold_sweep.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    with open(os.path.join(args.out, "distribution_summary.json"), "w", encoding="utf-8") as fh:
        json.dump(summaries, fh, indent=2, sort_keys=True)
    with open(os.path.join(args.out, "run_accounting.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["project_id", "milestone", "status", "detail", "metrics_path"])
        w.writeheader()
        w.writerows({k: r.get(k, "") for k in w.fieldnames} for r in accounting)
    print(f"{len(runs)} run(s) -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

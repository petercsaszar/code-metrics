"""
paper_results.py

Reproducible OFFLINE analysis for RQ1 and RQ2 from the analyzer's structured metric exports. Nothing is re-analysed, no GitLab access, no metric
implementation or configured threshold is touched.

    python -m bulk_analyzer.paper_results --runs results/study-2026-spring-r1/raw \
        --out results/study-2026-spring-r1/derived/paper-results

Layout read: <runs>/<repository>/<milestone>/metrics.json (+ run.json of the batch runner: status, commit, reused_from).

Datasets (validated against the expected counts; a mismatch stops the run unless --allow-count-mismatch):
  * descriptive:   every COMPLETE snapshot of the configured milestones (expected 145)
  * longitudinal:  repositories with a complete snapshot at ALL milestones (expected 45)
  * final:         complete M3 snapshots (expected 49)
Partial, failed, missing and unreadable snapshots are excluded from every primary analysis and only counted (snapshot_accounting.csv).

Threshold sets
  * reference:    the effective thresholds recorded in EACH export's own configuration (violation: value > t; Maintainability Index: value < t)
  * alternative:  exploratory fixed set (Bumpy 2, ParamCount 4, LCOM4 4, LCOM5 1.0, MI 55, CC 8, Coupling 25); it changes thresholds only, the LCOM
                  minimum-size policy stays the one recorded in the export. An exploratory sensitivity configuration, not a recommendation.

Denominators (always explicit in the tables)
  measured  = metric status "value";   eligible = measured, and for LCOM4/LCOM5 also the recorded minimum-size policy met.
  not_applicable / failed / missing entities are never counted as zero and never enter a rate.
Pooled entity-level rate = sum(violating) / sum(eligible) over all snapshots of the scope (entities of large projects weigh more).
Repository-level rate    = the rate of each repository (mean of its snapshot rates, each snapshot equal) averaged with EQUAL weight per repository.
Snapshots of one repository are repeated measures of (mostly) the same entities: pooled numbers over several milestones are descriptive only.

Matching (RQ2): entity key = (project name, Roslyn documentation id); a key that occurs more than once in a snapshot is AMBIGUOUS and is excluded from
matching (counted separately). A renamed/moved entity appears as removed + introduced (no rename detection). The disappearance of a flag is
not an improvement per se: removed entities and entities whose metric is no longer applicable/eligible are reported apart from "no longer flagged".

Output: anonymised aggregate CSV tables + RESULTS.md + manifest.json. No entity ids, class/method names, file names or project names are written;
repository labels are replaced by salted-hash codes (R001 ...).
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import math
import os
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from bulk_analyzer.metrics_export import (
    METRICS, SIZE_POLICY_METRICS, ExportError, configured_min_size, configured_threshold, exceeds, is_eligible, load_export,
)
from bulk_analyzer.offline_calibration import percentile

SCRIPT_VERSION = "1.0"
DEFAULT_MILESTONES = ("M1", "M2", "M3")
DEFAULT_EXPECTED = {"complete_snapshots": 145, "longitudinal_repositories": 45, "m3_complete_snapshots": 49}
ALTERNATIVE_THRESHOLDS = {"bumpy_road": 2.0, "parameter_count": 4.0, "lcom4": 4.0, "lcom5": 1.0, "maintainability_index": 55.0,
                          "cyclomatic_complexity": 8.0, "class_coupling": 25.0}
METRIC_ORDER = list(METRICS)
LEVELS = ("method", "class")
LEVEL_METRICS = {lv: [k for k, s in METRICS.items() if s.level == lv] for lv in LEVELS}
THRESHOLD_SETS = ("reference", "alternative")
DEFAULT_SALT = "paper-results-v1"


# --------------------------------------------------------------------------------------------------------------------
# loading
# --------------------------------------------------------------------------------------------------------------------

@dataclass
class Ent:
    __slots__ = ("key", "m")
    key: tuple                      # (project name, entity id) - never exported
    m: dict                         # metric -> (status, value, eligible)


@dataclass
class Snap:
    repo: str
    milestone: str
    status: str                     # complete | partial | failed | missing | not_selected | unreadable
    reason: str = ""
    commit: str | None = None
    reused: bool = False
    analyzer_version: str = ""
    config_sha: str = ""
    ref: dict = field(default_factory=dict)         # reference thresholds recorded in the export
    sizes: dict = field(default_factory=dict)       # LCOM size policy recorded in the export
    entities: dict = field(default_factory=lambda: {lv: [] for lv in LEVELS})
    dup_keys: dict = field(default_factory=lambda: {lv: set() for lv in LEVELS})
    file_sha: str = ""

    def thresholds(self, tset: str) -> dict:
        return self.ref if tset == "reference" else ALTERNATIVE_THRESHOLDS


def _read_json(path: str):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def build_snap(repo: str, milestone: str, export: dict, run: dict | None, file_sha: str) -> Snap:
    status = export["status"]
    reason = export.get("failure") or ""
    run_status = (run or {}).get("status")
    if status == "complete" and run_status not in (None, "complete"):
        status, reason = run_status, f"run.json status {run_status}"
    snap = Snap(repo=repo, milestone=milestone, status=status, reason=reason, file_sha=file_sha,
                commit=((run or {}).get("snapshot") or {}).get("commit_sha"), reused=bool((run or {}).get("reused_from")),
                analyzer_version=str(export.get("analyzer_version", "")), config_sha=str(export.get("configuration_sha256", "")))
    if status != "complete":
        return snap
    snap.ref = {k: configured_threshold(export, k) for k in METRICS}
    snap.sizes = {k: configured_min_size(export, k) for k in SIZE_POLICY_METRICS}
    seen: dict[str, set] = {lv: set() for lv in LEVELS}
    for project in export["projects"]:
        if project.get("status") == "failed":
            continue
        for e in project.get("entities", []):
            level = e.get("level")
            if level not in LEVELS:
                continue
            key = (project["name"], e["id"])
            if key in seen[level]:
                snap.dup_keys[level].add(key)
            seen[level].add(key)
            metrics = {}
            for mk in LEVEL_METRICS[level]:
                m = (e.get("metrics") or {}).get(mk)
                if m is None:
                    metrics[mk] = ("missing", None, False)
                    continue
                st, val = m.get("status"), m.get("value")
                eligible = st == "value" and val is not None
                if eligible and mk in SIZE_POLICY_METRICS:
                    eligible = is_eligible(m.get("attributes"), *snap.sizes[mk])
                metrics[mk] = (st, val, eligible)
            snap.entities[level].append(Ent(key, metrics))
    return snap


def load_snapshots(runs: str, milestones: tuple[str, ...]) -> list[Snap]:
    """Every <repo>/<milestone> directory; complete snapshots are fully loaded, the others only classified."""
    out: list[Snap] = []
    for repo in sorted(os.listdir(runs)):
        rdir = os.path.join(runs, repo)
        if not os.path.isdir(rdir):
            continue
        for ms in milestones:
            d = os.path.join(rdir, ms)
            if not os.path.isdir(d):
                continue
            run_path, metrics_path = os.path.join(d, "run.json"), os.path.join(d, "metrics.json")
            try:
                run = _read_json(run_path) if os.path.exists(run_path) else None
            except (OSError, ValueError):
                run = None
            if not os.path.exists(metrics_path):
                status = (run or {}).get("status") if (run or {}).get("status") in ("not_selected", "failed") else "missing"
                out.append(Snap(repo, ms, status, (run or {}).get("reason", ""), commit=((run or {}).get("snapshot") or {}).get("commit_sha")))
                continue
            try:
                export = load_export(metrics_path)
                with open(metrics_path, "rb") as fh:
                    sha = hashlib.sha256(fh.read()).hexdigest()
                out.append(build_snap(repo, ms, export, run, sha))
            except (ExportError, KeyError, TypeError, ValueError) as exc:
                out.append(Snap(repo, ms, "unreadable", f"{type(exc).__name__}"))
    return out


# --------------------------------------------------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------------------------------------------------

def anon_code(repo: str, salt: str, all_repos: list[str]) -> str:
    """R001... = rank of sha256(salt + label) among the repositories: stable for fixed data and salt, not derivable from the label order."""
    ranked = sorted(all_repos, key=lambda r: hashlib.sha256(f"{salt}|{r}".encode()).hexdigest())
    return f"R{ranked.index(repo) + 1:03d}"


def rate(num: int, den: int) -> float | None:
    return None if den == 0 else num / den


def r6(x):
    return "" if x is None else round(x, 6)


def mean(xs):
    return sum(xs) / len(xs) if xs else None


def median(xs):
    return percentile(sorted(xs), 50) if xs else None


def quant(xs, p):
    return percentile(sorted(xs), p) if xs else None


def sign_test_p(increased: int, decreased: int):
    """Exploratory two-sided exact sign test (ties excluded); None without non-tied pairs. Not corrected for multiple comparisons."""
    n = increased + decreased
    if n == 0:
        return None
    k = min(increased, decreased)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def violated(snap: Snap, ent: Ent, metric: str, tset: str) -> bool:
    st, val, eligible = ent.m[metric]
    return eligible and exceeds(METRICS[metric].op, val, snap.thresholds(tset)[metric])


@dataclass
class Summary:
    eligible: Counter = field(default_factory=Counter)
    violating: Counter = field(default_factory=Counter)
    sums: dict = field(default_factory=lambda: defaultdict(float))
    flagged: dict = field(default_factory=lambda: {lv: {"entities": 0, "measured_any": 0, "flagged": 0, "k": Counter()} for lv in LEVELS})
    pairs: dict = field(default_factory=lambda: {lv: Counter() for lv in LEVELS})


_CACHE: dict = {}


def summarise(snap: Snap, tset: str) -> Summary:
    key = (id(snap), tset)
    if key in _CACHE:
        return _CACHE[key]
    s = Summary()
    for level in LEVELS:
        block = s.flagged[level]
        for ent in snap.entities[level]:
            block["entities"] += 1
            hit, any_measured = [], False
            for mk in LEVEL_METRICS[level]:
                st, val, eligible = ent.m[mk]
                if st == "value":
                    any_measured = True
                if not eligible:
                    continue
                s.eligible[mk] += 1
                s.sums[mk] += val
                if violated(snap, ent, mk, tset):
                    s.violating[mk] += 1
                    hit.append(mk)
            block["measured_any"] += any_measured
            if hit:
                block["flagged"] += 1
                block["k"][min(len(hit), 3)] += 1
                for i, a in enumerate(hit):
                    for b in hit[i + 1:]:
                        s.pairs[level][(a, b)] += 1
    _CACHE[key] = s
    return s


def repo_groups(snaps: list[Snap]) -> dict[str, list[Snap]]:
    g: dict[str, list[Snap]] = defaultdict(list)
    for s in snaps:
        g[s.repo].append(s)
    return g


# --------------------------------------------------------------------------------------------------------------------
# RQ1 tables
# --------------------------------------------------------------------------------------------------------------------

def table_entity_counts(scopes: dict[str, list[Snap]]) -> list[dict]:
    rows = []
    for scope, snaps in scopes.items():
        for mk in METRIC_ORDER:
            spec = METRICS[mk]
            c = Counter()
            total = 0
            for snap in snaps:
                for ent in snap.entities[spec.level]:
                    total += 1
                    st, _v, eligible = ent.m[mk]
                    c[st] += 1
                    c["eligible"] += eligible
            rows.append({"scope": scope, "metric": mk, "level": spec.level, "snapshots": len(snaps), "repositories": len({s.repo for s in snaps}),
                         "entities_of_level": total, "measured": c["value"], "not_applicable": c["not_applicable"], "failed": c["failed"],
                         "metric_missing": c["missing"], "eligible": c["eligible"],
                         "eligible_share_of_level": r6(rate(c["eligible"], total))})
    return rows


def table_distributions(scopes: dict[str, list[Snap]]) -> list[dict]:
    rows = []
    for scope, snaps in scopes.items():
        for mk in METRIC_ORDER:
            spec = METRICS[mk]
            vals = sorted(ent.m[mk][1] for snap in snaps for ent in snap.entities[spec.level] if ent.m[mk][2])
            row = {"scope": scope, "metric": mk, "eligible_entities": len(vals)}
            if vals:
                n = len(vals)
                mu = sum(vals) / n
                row.update(mean=r6(mu), sd=r6(math.sqrt(sum((v - mu) ** 2 for v in vals) / (n - 1)) if n > 1 else None), min=r6(vals[0]),
                           p25=r6(percentile(vals, 25)), median=r6(percentile(vals, 50)), p75=r6(percentile(vals, 75)),
                           p90=r6(percentile(vals, 90)), p95=r6(percentile(vals, 95)), max=r6(vals[-1]), zero_share=r6(sum(1 for v in vals if v == 0) / n))
            rows.append(row)
    return rows


def violation_rates(scope: str, snaps: list[Snap], tset: str) -> list[dict]:
    rows = []
    groups = repo_groups(snaps)
    for mk in METRIC_ORDER:
        elig = sum(summarise(s, tset).eligible[mk] for s in snaps)
        viol = sum(summarise(s, tset).violating[mk] for s in snaps)
        repo_rates, with_violation = [], 0
        for repo_snaps in groups.values():
            per_snap = [rate(summarise(s, tset).violating[mk], summarise(s, tset).eligible[mk]) for s in repo_snaps]
            defined = [x for x in per_snap if x is not None]
            if defined:
                repo_rates.append(mean(defined))
            with_violation += any(summarise(s, tset).violating[mk] for s in repo_snaps)
        rows.append({"scope": scope, "threshold_set": tset, "metric": mk, "level": METRICS[mk].level, "snapshots": len(snaps), "repositories": len(groups),
                     "eligible_entities": elig, "violating_entities": viol, "pooled_entity_rate": r6(rate(viol, elig)),
                     "repositories_with_defined_rate": len(repo_rates), "repository_mean_rate": r6(mean(repo_rates)),
                     "repository_median_rate": r6(median(repo_rates)), "repository_p25_rate": r6(quant(repo_rates, 25)),
                     "repository_p75_rate": r6(quant(repo_rates, 75)), "repositories_with_any_violation": with_violation})
    return rows


def table_flagged(scope: str, snaps: list[Snap], tset: str) -> list[dict]:
    rows = []
    for level in LEVELS:
        tot = Counter()
        per_snap = []
        for s in snaps:
            b = summarise(s, tset).flagged[level]
            tot["entities"] += b["entities"]
            tot["measured_any"] += b["measured_any"]
            tot["flagged"] += b["flagged"]
            for k, n in b["k"].items():
                tot[f"k{k}"] += n
            per_snap.append((s.repo, rate(b["flagged"], b["measured_any"])))
        by_repo: dict[str, list] = defaultdict(list)
        for repo, r in per_snap:
            if r is not None:
                by_repo[repo].append(r)
        repo_shares = [mean(v) for v in by_repo.values()]
        rows.append({"scope": scope, "threshold_set": tset, "level": level, "snapshots": len(snaps), "entities": tot["entities"],
                     "entities_with_any_measured_metric": tot["measured_any"], "flagged_entities": tot["flagged"],
                     "pooled_flagged_share": r6(rate(tot["flagged"], tot["measured_any"])),
                     "flagged_by_1_metric": tot["k1"], "flagged_by_2_metrics": tot["k2"], "flagged_by_3plus_metrics": tot["k3"],
                     "multi_metric_share_of_flagged": r6(rate(tot["k2"] + tot["k3"], tot["flagged"])),
                     "multi_metric_share_of_measured": r6(rate(tot["k2"] + tot["k3"], tot["measured_any"])),
                     "repositories_with_defined_share": len(repo_shares), "repository_mean_flagged_share": r6(mean(repo_shares)),
                     "repository_median_flagged_share": r6(median(repo_shares))})
    return rows


def table_cooccurrence(scope: str, snaps: list[Snap], tset: str) -> list[dict]:
    rows = []
    for level in LEVELS:
        pairs = Counter()
        for s in snaps:
            pairs.update(summarise(s, tset).pairs[level])
        ms = LEVEL_METRICS[level]
        for i, a in enumerate(ms):
            for b in ms[i + 1:]:
                rows.append({"scope": scope, "threshold_set": tset, "level": level, "metric_a": a, "metric_b": b, "entities_violating_both": pairs[(a, b)],
                             "entities_violating_a": sum(summarise(s, tset).violating[a] for s in snaps),
                             "entities_violating_b": sum(summarise(s, tset).violating[b] for s in snaps)})
    return rows


def table_aggregation(scope: str, snaps: list[Snap], tset: str, unit: str) -> list[dict]:
    """ILLUSTRATIVE comparison, not a canonical project-level metric: units whose MEAN eligible value passes the threshold but that contain violating entities."""
    rows = []
    for mk in METRIC_ORDER:
        spec = METRICS[mk]
        units = ok_units = ok_with = viol_units = mean_viol = 0
        counts_in_ok = []
        for s in snaps:
            sm = summarise(s, tset)
            n = sm.eligible[mk]
            if n == 0:
                continue
            units += 1
            mean_value = sm.sums[mk] / n
            mean_violates = exceeds(spec.op, mean_value, s.thresholds(tset)[mk])
            has = sm.violating[mk] > 0
            viol_units += has
            mean_viol += mean_violates
            if not mean_violates:
                ok_units += 1
                if has:
                    ok_with += 1
                    counts_in_ok.append(sm.violating[mk])
        rows.append({"scope": scope, "threshold_set": tset, "unit": unit, "metric": mk, "units_with_eligible_entities": units,
                     "units_mean_violates_threshold": mean_viol, "units_mean_passes_threshold": ok_units,
                     "units_with_any_violating_entity": viol_units, "units_mean_passes_but_have_violating_entities": ok_with,
                     "share_of_mean_passing_units": r6(rate(ok_with, ok_units)),
                     "median_violating_entities_in_those_units": r6(median(counts_in_ok)),
                     "label": "illustrative aggregation comparison, not a canonical project-level metric"})
    return rows


# --------------------------------------------------------------------------------------------------------------------
# RQ2
# --------------------------------------------------------------------------------------------------------------------

def longitudinal_repos(snaps: list[Snap], milestones: tuple[str, ...]) -> dict[str, dict[str, Snap]]:
    by: dict[str, dict[str, Snap]] = defaultdict(dict)
    for s in snaps:
        if s.status == "complete":
            by[s.repo][s.milestone] = s
    return {r: m for r, m in sorted(by.items()) if all(ms in m for ms in milestones)}


def pairs_of(milestones: tuple[str, ...]) -> list[tuple[str, str]]:
    return [(a, b) for i, a in enumerate(milestones) for b in milestones[i + 1:]]


def identical(a: Snap, b: Snap) -> bool:
    """Same commit (run.json) or an export copied from the same analysis. Unknown -> False."""
    return bool(a.commit and a.commit == b.commit) or (bool(a.file_sha) and a.file_sha == b.file_sha)


def table_repo_changes(long_: dict[str, dict[str, Snap]], milestones: tuple[str, ...], codes: dict[str, str]) -> tuple[list[dict], list[dict]]:
    rows, summary_rows = [], []
    pairs = pairs_of(milestones)
    for tset in THRESHOLD_SETS:
        collected: dict[tuple, list] = defaultdict(list)
        for repo, per in long_.items():
            for mk in METRIC_ORDER:
                row = {"repository": codes[repo], "threshold_set": tset, "metric": mk}
                for ms in milestones:
                    sm = summarise(per[ms], tset)
                    row[f"eligible_{ms}"] = sm.eligible[mk]
                    row[f"violating_{ms}"] = sm.violating[mk]
                    row[f"rate_{ms}"] = r6(rate(sm.violating[mk], sm.eligible[mk]))
                for a, b in pairs:
                    ra = rate(summarise(per[a], tset).violating[mk], summarise(per[a], tset).eligible[mk])
                    rb = rate(summarise(per[b], tset).violating[mk], summarise(per[b], tset).eligible[mk])
                    delta = None if ra is None or rb is None else rb - ra
                    row[f"change_pp_{a}_{b}"] = r6(None if delta is None else 100 * delta)
                    row[f"identical_snapshots_{a}_{b}"] = identical(per[a], per[b])
                    if delta is not None:
                        collected[(mk, a, b)].append(delta)
                rows.append(row)
        for (mk, a, b), deltas in sorted(collected.items(), key=lambda kv: (METRIC_ORDER.index(kv[0][0]), kv[0][1], kv[0][2])):
            up, down = sum(1 for d in deltas if d > 0), sum(1 for d in deltas if d < 0)
            summary_rows.append({"threshold_set": tset, "metric": mk, "from": a, "to": b, "repositories_with_defined_change": len(deltas),
                                 "increased": up, "decreased": down, "unchanged": len(deltas) - up - down,
                                 "mean_change_pp": r6(100 * mean(deltas)), "median_change_pp": r6(100 * median(deltas)),
                                 "p25_change_pp": r6(100 * quant(deltas, 25)), "p75_change_pp": r6(100 * quant(deltas, 75)),
                                 "sign_test_p_exploratory": r6(sign_test_p(up, down))})
    return rows, summary_rows


def _unique(snap: Snap, level: str) -> tuple[dict, set]:
    dups = snap.dup_keys[level]
    return {e.key: e for e in snap.entities[level] if e.key not in dups}, dups


def transitions(long_: dict[str, dict[str, Snap]], milestones: tuple[str, ...]) -> tuple[list[dict], list[dict], list[dict]]:
    """(transition table, turnover table, turnover-flagged table)."""
    trans_rows, turn_rows, turn_flag_rows = [], [], []
    for a, b in pairs_of(milestones):
        turnover: dict[str, Counter] = {lv: Counter() for lv in LEVELS}
        acc: dict[tuple, Counter] = defaultdict(Counter)           # (tset, level, metric) -> counters
        repo_flags: dict[tuple, Counter] = defaultdict(Counter)    # (tset, level, metric) -> number of repositories with newly/persistent/gone
        for repo, per in long_.items():
            sa, sb = per[a], per[b]
            for level in LEVELS:
                ea, dups_a = _unique(sa, level)
                eb, dups_b = _unique(sb, level)
                ambiguous = dups_a | dups_b
                ka, kb = set(ea) - ambiguous, set(eb) - ambiguous
                matched, introduced, removed = ka & kb, kb - ka, ka - kb
                t = turnover[level]
                t["repositories"] += 1
                t["entities_t0"] += len(ka)
                t["entities_t1"] += len(kb)
                t["matched"] += len(matched)
                t["introduced"] += len(introduced)
                t["removed"] += len(removed)
                t["ambiguous_keys_excluded"] += len(ambiguous)
                for tset in THRESHOLD_SETS:
                    local: dict[str, Counter] = defaultdict(Counter)
                    for key in matched:
                        x, y = ea[key], eb[key]
                        common = [mk for mk in LEVEL_METRICS[level] if x.m[mk][2] and y.m[mk][2]]
                        for mk in LEVEL_METRICS[level]:
                            both = x.m[mk][2] and y.m[mk][2]
                            if not both:
                                local[mk]["matched_not_comparable"] += 1
                                continue
                            fa, fb = violated(sa, x, mk, tset), violated(sb, y, mk, tset)
                            local[mk]["persistently_flagged" if fa and fb else "newly_flagged" if fb else "no_longer_flagged" if fa else "never_flagged"] += 1
                        if not common:
                            local["any_metric"]["matched_not_comparable"] += 1
                        else:
                            fa = any(violated(sa, x, mk, tset) for mk in common)
                            fb = any(violated(sb, y, mk, tset) for mk in common)
                            local["any_metric"]["persistently_flagged" if fa and fb else "newly_flagged" if fb else "no_longer_flagged" if fa else "never_flagged"] += 1
                    for key in introduced:
                        y = eb[key]
                        elig = [mk for mk in LEVEL_METRICS[level] if y.m[mk][2]]
                        for mk in elig:
                            local[mk]["introduced_eligible"] += 1
                            local[mk]["introduced_flagged"] += violated(sb, y, mk, tset)
                        local["any_metric"]["introduced_eligible"] += bool(elig)
                        local["any_metric"]["introduced_flagged"] += any(violated(sb, y, mk, tset) for mk in elig)
                    for key in removed:
                        x = ea[key]
                        elig = [mk for mk in LEVEL_METRICS[level] if x.m[mk][2]]
                        for mk in elig:
                            local[mk]["removed_eligible"] += 1
                            local[mk]["removed_flagged"] += violated(sa, x, mk, tset)
                        local["any_metric"]["removed_eligible"] += bool(elig)
                        local["any_metric"]["removed_flagged"] += any(violated(sa, x, mk, tset) for mk in elig)
                    for mk, c in local.items():
                        acc[(tset, level, mk)].update(c)
                        for name in ("newly_flagged", "persistently_flagged", "no_longer_flagged"):
                            repo_flags[(tset, level, mk)][name] += c[name] > 0
                        repo_flags[(tset, level, mk)]["repositories"] += 1
        for level in LEVELS:
            t = turnover[level]
            turn_rows.append({"from": a, "to": b, "level": level, "repositories": t["repositories"], "entities_t0": t["entities_t0"],
                              "entities_t1": t["entities_t1"], "matched": t["matched"], "introduced": t["introduced"], "removed": t["removed"],
                              "introduced_share_of_t1": r6(rate(t["introduced"], t["entities_t1"])), "removed_share_of_t0": r6(rate(t["removed"], t["entities_t0"])),
                              "ambiguous_keys_excluded": t["ambiguous_keys_excluded"]})
        for (tset, level, mk), c in sorted(acc.items(), key=lambda kv: (THRESHOLD_SETS.index(kv[0][0]), LEVELS.index(kv[0][1]),
                                                                       -1 if kv[0][2] == "any_metric" else METRIC_ORDER.index(kv[0][2]))):
            rf = repo_flags[(tset, level, mk)]
            comparable = c["never_flagged"] + c["newly_flagged"] + c["persistently_flagged"] + c["no_longer_flagged"]
            trans_rows.append({"from": a, "to": b, "threshold_set": tset, "level": level, "metric": mk, "repositories": rf["repositories"],
                               "matched_comparable": comparable, "never_flagged": c["never_flagged"], "newly_flagged": c["newly_flagged"],
                               "persistently_flagged": c["persistently_flagged"], "no_longer_flagged": c["no_longer_flagged"],
                               "matched_not_comparable": c["matched_not_comparable"],
                               "newly_flagged_share_of_comparable": r6(rate(c["newly_flagged"], comparable)),
                               "persistent_share_of_flagged_at_t0": r6(rate(c["persistently_flagged"], c["persistently_flagged"] + c["no_longer_flagged"])),
                               "repositories_with_newly_flagged": rf["newly_flagged"], "repositories_with_persistently_flagged": rf["persistently_flagged"],
                               "repositories_with_no_longer_flagged": rf["no_longer_flagged"]})
            turn_flag_rows.append({"from": a, "to": b, "threshold_set": tset, "level": level, "metric": mk,
                                   "introduced_eligible": c["introduced_eligible"], "introduced_flagged": c["introduced_flagged"],
                                   "removed_eligible": c["removed_eligible"], "removed_flagged": c["removed_flagged"]})
    return trans_rows, turn_rows, turn_flag_rows


def sensitivity(rate_rows: list[dict], trans_rows: list[dict], change_rows: list[dict], milestones: tuple[str, ...]):
    """Reference vs alternative: rates per milestone, transition counts, and agreement of the direction of the per-repository change."""
    rates_out = []
    idx = {(r["scope"], r["threshold_set"], r["metric"]): r for r in rate_rows}
    for (scope, tset, mk), ref in sorted(idx.items(), key=lambda kv: (kv[0][0], METRIC_ORDER.index(kv[0][2]))):
        if tset != "reference":
            continue
        alt = idx[(scope, "alternative", mk)]
        def dv(k):
            return None if ref[k] == "" or alt[k] == "" else alt[k] - ref[k]
        rates_out.append({"scope": scope, "metric": mk, "eligible_entities": ref["eligible_entities"],
                          "reference_violating": ref["violating_entities"], "alternative_violating": alt["violating_entities"],
                          "reference_pooled_rate": ref["pooled_entity_rate"], "alternative_pooled_rate": alt["pooled_entity_rate"],
                          "pooled_rate_difference": r6(dv("pooled_entity_rate")),
                          "reference_repository_mean_rate": ref["repository_mean_rate"], "alternative_repository_mean_rate": alt["repository_mean_rate"],
                          "repository_mean_rate_difference": r6(dv("repository_mean_rate"))})
    tidx = {(r["from"], r["to"], r["level"], r["metric"], r["threshold_set"]): r for r in trans_rows}
    trans_out = []
    for (a, b, level, mk, tset), ref in tidx.items():
        if tset != "reference":
            continue
        alt = tidx[(a, b, level, mk, "alternative")]
        trans_out.append({"from": a, "to": b, "level": level, "metric": mk,
                          **{f"{k}_{name}": r[k] for name, r in (("reference", ref), ("alternative", alt))
                             for k in ("newly_flagged", "persistently_flagged", "no_longer_flagged", "matched_comparable")}})
    direction_out = []
    by: dict[tuple, dict] = defaultdict(dict)
    for r in change_rows:
        for a, b in pairs_of(milestones):
            by[(r["metric"], a, b)].setdefault(r["repository"], {})[r["threshold_set"]] = r[f"change_pp_{a}_{b}"]
    sign = lambda x: None if x == "" else (x > 0) - (x < 0)
    for (mk, a, b), repos in sorted(by.items(), key=lambda kv: (METRIC_ORDER.index(kv[0][0]), kv[0][1], kv[0][2])):
        both = [(sign(v["reference"]), sign(v["alternative"])) for v in repos.values() if sign(v["reference"]) is not None and sign(v["alternative"]) is not None]
        agree = sum(1 for x, y in both if x == y)
        direction_out.append({"metric": mk, "from": a, "to": b, "repositories_defined_under_both": len(both), "same_direction": agree,
                              "share_same_direction": r6(rate(agree, len(both)))})
    return rates_out, trans_out, direction_out


# --------------------------------------------------------------------------------------------------------------------
# accounting / validation
# --------------------------------------------------------------------------------------------------------------------

def accounting(snaps: list[Snap], milestones: tuple[str, ...]) -> list[dict]:
    c = Counter((s.milestone, s.status) for s in snaps)
    rows = [{"milestone": ms, "status": st, "snapshots": n} for (ms, st), n in sorted(c.items(), key=lambda kv: (milestones.index(kv[0][0]), kv[0][1]))]
    rows.append({"milestone": "all", "status": "complete", "snapshots": sum(1 for s in snaps if s.status == "complete")})
    return rows


def identifier_uniqueness(snaps: list[Snap]) -> list[dict]:
    rows = []
    for ms in sorted({s.milestone for s in snaps}):
        for level in LEVELS:
            sel = [s for s in snaps if s.status == "complete" and s.milestone == ms]
            rows.append({"milestone": ms, "level": level, "complete_snapshots": len(sel), "entities": sum(len(s.entities[level]) for s in sel),
                         "snapshots_with_duplicate_keys": sum(1 for s in sel if s.dup_keys[level]),
                         "duplicate_keys": sum(len(s.dup_keys[level]) for s in sel)})
    return rows


def thresholds_used(snaps: list[Snap]) -> list[dict]:
    groups: dict[tuple, list[Snap]] = defaultdict(list)
    for s in snaps:
        if s.status == "complete":
            groups[(s.analyzer_version, s.config_sha, tuple(s.ref[k] for k in METRIC_ORDER), tuple(sorted(s.sizes.items())))].append(s)
    rows = []
    for i, ((ver, sha, thr, sizes), members) in enumerate(sorted(groups.items()), start=1):
        row = {"configuration": f"C{i}", "snapshots": len(members), "analyzer_version": ver, "configuration_sha256": sha[:12]}
        row.update({f"reference_{k}": v for k, v in zip(METRIC_ORDER, thr)})
        for k, (mm, mem) in sizes:
            row[f"{k}_min_methods"], row[f"{k}_min_members"] = mm, mem
        rows.append(row)
    rows.append({"configuration": "alternative (exploratory)", **{f"reference_{k}": ALTERNATIVE_THRESHOLDS[k] for k in METRIC_ORDER}})
    return rows


def validate_counts(snaps: list[Snap], long_: dict, milestones: tuple[str, ...], expected: dict) -> list[dict]:
    last = milestones[-1]
    observed = {"complete_snapshots": sum(1 for s in snaps if s.status == "complete"), "longitudinal_repositories": len(long_),
                "m3_complete_snapshots": sum(1 for s in snaps if s.status == "complete" and s.milestone == last)}
    return [{"check": k, "expected": expected.get(k, ""), "observed": v, "ok": expected.get(k) is None or expected[k] == v} for k, v in observed.items()]


# --------------------------------------------------------------------------------------------------------------------
# output
# --------------------------------------------------------------------------------------------------------------------

def write_csv(path: str, rows: list[dict]) -> None:
    fields: list[str] = []
    for r in rows:
        for k in r:
            if k not in fields:
                fields.append(k)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields or ["empty"], lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def md_table(rows: list[dict], cols: list[str]) -> str:
    if not rows:
        return "_no data_\n"
    out = ["| " + " | ".join(cols) + " |", "|" + "|".join("---" for _ in cols) + "|"]
    for r in rows:
        out.append("| " + " | ".join("" if r.get(c, "") is None else str(r.get(c, "")) for c in cols) + " |")
    return "\n".join(out) + "\n"


def pick(rows, **where):
    return [r for r in rows if all(r.get(k) == v for k, v in where.items())]


def build_report(ctx: dict) -> str:
    t = ctx["tables"]
    ms = ctx["milestones"]
    last = ms[-1]
    L = []
    L.append("# RQ1/RQ2 offline results (anonymised aggregates)\n")
    L.append(f"Generated by `bulk_analyzer.paper_results` v{SCRIPT_VERSION}. Every number comes from the CSV tables in this directory; no analyzer was re-run, "
             "no threshold or metric definition was changed. Repository codes are salted-hash codes; no entity ids or names are exported.\n")
    if not all(v["ok"] for v in t["dataset_validation"]):
        L.append("> **COUNT VALIDATION FAILED** (`--allow-count-mismatch` was used): the dataset differs from the expected one; see the table below.\n")
    L.append("## 1. Dataset and denominators\n")
    L.append(md_table(t["dataset_validation"], ["check", "expected", "observed", "ok"]))
    L.append("Snapshot accounting (all configured milestones; only `complete` snapshots enter the primary analyses):\n")
    L.append(md_table(t["snapshot_accounting"], ["milestone", "status", "snapshots"]))
    L.append(f"Identical consecutive snapshots among the longitudinal repositories (same commit or copied export; they can only show zero change): "
             f"{ctx['identical_pairs']}.\n")
    cfgs = [r for r in t["thresholds_used"] if str(r.get("configuration", "")).startswith("C")]
    L.append(f"Reference thresholds are read from each export: {len(cfgs)} distinct configuration(s) among the complete snapshots"
             f"{' - **thresholds differ between snapshots**, see thresholds_used.csv' if len(cfgs) > 1 else ''}.\n")
    L.append(md_table(t["thresholds_used"], ["configuration", "snapshots", "analyzer_version"] + [f"reference_{k}" for k in METRIC_ORDER]))
    L.append("Entity-identifier uniqueness (checked before any matching):\n")
    L.append(md_table(t["identifier_uniqueness"], ["milestone", "level", "complete_snapshots", "entities", "snapshots_with_duplicate_keys", "duplicate_keys"]))

    L.append(f"## 2. RQ1 - fine-grained findings (scope: {last} complete snapshots; all scopes in the CSV files)\n")
    L.append(f"Violation rates, reference thresholds. *Pooled* = violating / eligible entities over all snapshots of the scope; *repository mean* = equal weight per repository.\n")
    L.append(md_table(pick(t["rq1_violation_rates"], scope=last, threshold_set="reference"),
                      ["metric", "eligible_entities", "violating_entities", "pooled_entity_rate", "repository_mean_rate", "repository_median_rate", "repositories_with_any_violation"]))
    L.append("Same, alternative (exploratory) thresholds:\n")
    L.append(md_table(pick(t["rq1_violation_rates"], scope=last, threshold_set="alternative"),
                      ["metric", "eligible_entities", "violating_entities", "pooled_entity_rate", "repository_mean_rate", "repository_median_rate"]))
    L.append("Unique flagged entities (an entity counts once however many metrics it violates; denominator = entities with at least one measured metric):\n")
    L.append(md_table(pick(t["rq1_flagged_entities"], scope=last), ["threshold_set", "level", "entities_with_any_measured_metric", "flagged_entities",
                                                                      "pooled_flagged_share", "flagged_by_1_metric", "flagged_by_2_metrics", "flagged_by_3plus_metrics",
                                                                      "multi_metric_share_of_flagged"]))
    L.append("Illustrative aggregation comparison (**not a canonical project-level metric**): repositories whose mean eligible value passes the threshold although individual entities violate it.\n")
    L.append(md_table(pick(t["rq1_aggregation_comparison"], scope=last, threshold_set="reference"),
                      ["metric", "units_with_eligible_entities", "units_mean_passes_threshold", "units_mean_passes_but_have_violating_entities", "share_of_mean_passing_units"]))

    L.append(f"## 3. RQ2 - {ctx['long_n']} repositories with complete snapshots at {', '.join(ms)}\n")
    L.append("Per-milestone violation rates (same repositories at every milestone), reference thresholds:\n")
    L.append(md_table([r for r in t["rq2_milestone_violation_rates"] if r["threshold_set"] == "reference"],
                      ["scope", "metric", "eligible_entities", "violating_entities", "pooled_entity_rate", "repository_mean_rate"]))
    L.append("Paired per-repository change in the violation rate (percentage points), reference thresholds; the sign test is exploratory and uncorrected:\n")
    L.append(md_table([r for r in t["rq2_repo_change_summary"] if r["threshold_set"] == "reference"],
                      ["metric", "from", "to", "repositories_with_defined_change", "increased", "decreased", "unchanged", "median_change_pp", "sign_test_p_exploratory"]))
    L.append("Matched-entity transitions (reference thresholds, any-metric flag; `matched_not_comparable` = matched but a metric not eligible at both ends):\n")
    L.append(md_table([r for r in t["rq2_transitions"] if r["threshold_set"] == "reference" and r["metric"] == "any_metric"],
                      ["from", "to", "level", "matched_comparable", "never_flagged", "newly_flagged", "persistently_flagged", "no_longer_flagged", "matched_not_comparable"]))
    L.append("Entity turnover, reported separately from flag transitions:\n")
    L.append(md_table(t["rq2_entity_turnover"], ["from", "to", "level", "entities_t0", "entities_t1", "matched", "introduced", "removed", "ambiguous_keys_excluded"]))
    L.append("Threshold sensitivity (pooled rate, reference vs alternative):\n")
    L.append(md_table([r for r in t["rq2_sensitivity_rates"] if r["scope"].startswith("longitudinal")],
                      ["scope", "metric", "reference_pooled_rate", "alternative_pooled_rate", "pooled_rate_difference"]))
    L.append("## 4. Methodological limitations\n")
    L += [f"* {x}\n" for x in LIMITATIONS]
    L.append("## 5. Reproducibility\n")
    L.append(f"* Command: `{ctx['command']}`\n* Input digest (sha256 over the sorted relative paths and file hashes of the complete metrics exports): `{ctx['input_digest']}`\n"
             f"* Salt for repository codes: `{ctx['salt']}` · script version {SCRIPT_VERSION}\n* Full file list with hashes: `manifest.json`.\n")
    return "\n".join(L)


LIMITATIONS = [
    "Primary analyses use complete snapshots only; partial/failed/missing snapshots are counted, not analysed, so results describe the analysable part of the dataset (possible selection bias: projects that fail to compile may differ systematically).",
    "Snapshots of one repository are repeated measures of mostly the same entities and repositories are nested in groups: pooled rates over milestones are descriptive, the entity is not an independent unit, and no inferential statistics are reported except an exploratory, uncorrected sign test on paired repository changes.",
    "Pooled entity-level rates are dominated by large repositories; repository-level rates weight every repository equally. Report both; they answer different questions.",
    "Violation status depends on the thresholds, which are not validated against diagnostic relevance. The alternative configuration is an exploratory sensitivity check, not a recommendation; the 'illustrative aggregation comparison' is not a canonical project-level metric.",
    "Entities are matched by (project, documentation id). Renamed, moved or re-signatured entities appear as removed + introduced; entities with duplicate keys are excluded. A flag that disappears is not necessarily an improvement: the entity may have been removed, or its metric may no longer be eligible (reported separately).",
    "Identical consecutive snapshots (same commit at two deadlines, or a copied export) cannot show change; they are counted and flagged per repository pair.",
    "LCOM metrics are evaluated only for classes meeting the recorded minimum-size policy; their denominators are therefore smaller than the number of classes. Bumpy Road, Cyclomatic Complexity and Maintainability Index follow the project conventions documented in METRIC_CONVENTIONS.md (project-specific heuristics where noted).",
    "Entity universes differ by level (methods including constructors and accessors vs classes/structs/records); method-level and class-level rates are never combined. Unity (Editor-generated) and dotnet-built projects are different measurement conditions; substituted Unity Editor patches are a recorded threat to validity (THREATS_TO_VALIDITY.md).",
]


def run(runs: str, out: str, milestones: tuple[str, ...] = DEFAULT_MILESTONES, expected: dict | None = None, allow_mismatch: bool = False,
        salt: str = DEFAULT_SALT, private_map: str | None = None, command: str = "") -> int:
    expected = DEFAULT_EXPECTED if expected is None else expected
    _CACHE.clear()
    snaps = load_snapshots(runs, milestones)
    complete = [s for s in snaps if s.status == "complete"]
    long_ = longitudinal_repos(snaps, milestones)
    validation = validate_counts(snaps, long_, milestones, expected)
    for v in validation:
        print(f"validation {v['check']}: expected {v['expected']}, observed {v['observed']} -> {'ok' if v['ok'] else 'MISMATCH'}")
    if not all(v["ok"] for v in validation) and not allow_mismatch:
        print("count validation failed: nothing was written (use --allow-count-mismatch to proceed and mark the report)")
        return 2

    os.makedirs(out, exist_ok=True)
    repos = sorted({s.repo for s in snaps})
    codes = {r: anon_code(r, salt, repos) for r in repos}
    last = milestones[-1]
    scopes = {"all_complete": complete, **{ms: [s for s in complete if s.milestone == ms] for ms in milestones}}
    long_scopes = {f"longitudinal_{ms}": [per[ms] for per in long_.values()] for ms in milestones}

    tables: dict[str, list[dict]] = {"dataset_validation": validation, "snapshot_accounting": accounting(snaps, milestones),
                                     "identifier_uniqueness": identifier_uniqueness(snaps), "thresholds_used": thresholds_used(snaps)}
    tables["rq1_entity_counts"] = table_entity_counts(scopes)
    tables["rq1_metric_distributions"] = table_distributions(scopes)
    tables["rq1_violation_rates"] = [r for sc, ss in scopes.items() for t in THRESHOLD_SETS for r in violation_rates(sc, ss, t)]
    tables["rq1_flagged_entities"] = [r for sc, ss in scopes.items() for t in THRESHOLD_SETS for r in table_flagged(sc, ss, t)]
    tables["rq1_cooccurrence"] = [r for sc, ss in scopes.items() for t in THRESHOLD_SETS for r in table_cooccurrence(sc, ss, t)]
    tables["rq1_aggregation_comparison"] = [r for sc, ss in scopes.items() for t in THRESHOLD_SETS
                                            for r in table_aggregation(sc, ss, t, "repository snapshot" if sc == "all_complete" else "repository")]
    tables["rq2_milestone_violation_rates"] = [r for sc, ss in long_scopes.items() for t in THRESHOLD_SETS for r in violation_rates(sc, ss, t)]
    changes, change_summary = table_repo_changes(long_, milestones, codes)
    tables["rq2_repo_paired_changes"], tables["rq2_repo_change_summary"] = changes, change_summary
    trans, turnover, turnover_flagged = transitions(long_, milestones)
    tables["rq2_transitions"], tables["rq2_entity_turnover"], tables["rq2_turnover_flagged"] = trans, turnover, turnover_flagged
    s_rates, s_trans, s_dir = sensitivity(tables["rq1_violation_rates"] + tables["rq2_milestone_violation_rates"], trans, changes, milestones)
    tables["rq2_sensitivity_rates"], tables["rq2_sensitivity_transitions"], tables["rq2_sensitivity_direction"] = s_rates, s_trans, s_dir

    files = {}
    for name, rows in tables.items():
        path = os.path.join(out, f"{name}.csv")
        write_csv(path, rows)
        with open(path, "rb") as fh:
            files[f"{name}.csv"] = hashlib.sha256(fh.read()).hexdigest()

    ident = sum(1 for per in long_.values() for a, b in zip(milestones, milestones[1:]) if identical(per[a], per[b]))     # consecutive milestone pairs
    digest = hashlib.sha256("\n".join(f"{codes[s.repo]}/{s.milestone}:{s.file_sha}" for s in sorted(complete, key=lambda s: (codes[s.repo], s.milestone))).encode()).hexdigest()
    ctx = {"tables": tables, "milestones": milestones, "long_n": len(long_), "identical_pairs": ident, "command": command or "python -m bulk_analyzer.paper_results ...",
           "input_digest": digest, "salt": salt}
    report = build_report(ctx)
    with open(os.path.join(out, "RESULTS.md"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(report)
    manifest = {"script": "bulk_analyzer.paper_results", "script_version": SCRIPT_VERSION, "generated_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "milestones": list(milestones), "expected_counts": expected, "validation": validation, "alternative_thresholds": ALTERNATIVE_THRESHOLDS,
                "input_digest": digest, "salt": salt, "command": ctx["command"], "files": dict(sorted(files.items()))}
    with open(os.path.join(out, "manifest.json"), "w", encoding="utf-8", newline="\n") as fh:
        json.dump(manifest, fh, indent=2, sort_keys=True)
    if private_map:
        with open(private_map, "w", encoding="utf-8") as fh:
            json.dump({codes[r]: r for r in repos}, fh, indent=2, sort_keys=True)
    print(f"wrote {len(tables)} tables, RESULTS.md and manifest.json to {out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--runs", required=True, help="<results>/<experiment>/raw")
    ap.add_argument("--out", help="default: <runs>/../derived/paper-results")
    ap.add_argument("--milestones", default=",".join(DEFAULT_MILESTONES))
    ap.add_argument("--expect-snapshots", type=int, default=DEFAULT_EXPECTED["complete_snapshots"])
    ap.add_argument("--expect-longitudinal", type=int, default=DEFAULT_EXPECTED["longitudinal_repositories"])
    ap.add_argument("--expect-final", type=int, default=DEFAULT_EXPECTED["m3_complete_snapshots"])
    ap.add_argument("--allow-count-mismatch", action="store_true")
    ap.add_argument("--salt", default=DEFAULT_SALT, help="salt of the repository codes")
    ap.add_argument("--private-map", help="optional path (OUTSIDE the published folder) for the code -> repository label mapping")
    args = ap.parse_args(argv)
    out = args.out or os.path.join(os.path.dirname(os.path.abspath(args.runs)), "derived", "paper-results")
    expected = {"complete_snapshots": args.expect_snapshots, "longitudinal_repositories": args.expect_longitudinal, "m3_complete_snapshots": args.expect_final}
    return run(args.runs, out, tuple(m.strip() for m in args.milestones.split(",")), expected, args.allow_count_mismatch, args.salt, args.private_map,
               command="python -m bulk_analyzer.paper_results " + " ".join(argv if argv is not None else sys.argv[1:]))


if __name__ == "__main__":
    sys.exit(main())

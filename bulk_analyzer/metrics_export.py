"""
metrics_export.py

Import-safe (standard library only) reader for the analyzer's structured ``--metrics-output`` JSON export
(schema 1.0, see docs/research/DATA_DICTIONARY.md), plus the ONE place where the metric/threshold semantics of the
Python side are defined.

Design rules
------------
* Thresholds are never hard-coded here: they are read from the ``configuration`` block of each export (the values the
  analyzer actually used). Alternative thresholds are passed explicitly by the caller.
* A metric value exists only when ``status == "value"``. ``not_applicable`` and ``failed`` are never treated as zero.
* Violation semantics mirror the analyzer exactly: strict ``>`` for every metric except Maintainability Index, which
  violates when strictly ``<`` the minimum.
"""

from __future__ import annotations

import json
import os
from collections import Counter
from dataclasses import dataclass
from typing import Iterable, Iterator

SCHEMA_VERSION = "1.0"


@dataclass(frozen=True)
class MetricSpec:
    key: str              # key in the export ("bumpy_road", ...)
    diagnostic_id: str    # CMAxxxx
    level: str            # "method" | "class"
    section: str          # configuration section holding the threshold
    setting: str          # configuration setting name
    op: str               # ">" : violation when value > threshold ; "<" : violation when value < threshold
    short: str            # short name used in calibration tables


METRICS: dict[str, MetricSpec] = {s.key: s for s in [
    MetricSpec("bumpy_road",            "CMA0001", "method", "BumpyRoadAnalysis",              "BumpynessThreshold",          ">", "bumpy"),
    MetricSpec("parameter_count",       "CMA0002", "method", "FunctionParameterCountAnalysis", "ParameterCountThreshold",     ">", "fpc"),
    MetricSpec("lcom4",                 "CMA0003", "class",  "LCOM4Analysis",                  "CohesionThreshold",           ">", "lcom4"),
    MetricSpec("lcom5",                 "CMA0004", "class",  "LCOM5Analysis",                  "CohesionThreshold",           ">", "lcom5"),
    MetricSpec("maintainability_index", "CMA0005", "method", "MaintainabilityIndexAnalysis",   "MinimumMaintainabilityIndex", "<", "mi"),
    MetricSpec("cyclomatic_complexity", "CMA0006", "method", "CyclomaticComplexityAnalysis",   "MaximumComplexity",           ">", "cc"),
    MetricSpec("class_coupling",        "CMA0007", "class",  "ClassCouplingAnalysis",          "MaximumClassCoupling",        ">", "coupling"),
]}

# LCOM metrics are reported only for classes meeting a minimum-size policy (min instance methods / min tracked members).
SIZE_POLICY_METRICS = ("lcom4", "lcom5")


class ExportError(ValueError):
    """The metrics export is missing, malformed or of an unsupported schema."""


def exceeds(op: str, value: float, threshold: float) -> bool:
    """Violation test with the analyzer's exact semantics (strict comparison)."""
    if op == ">":
        return value > threshold
    if op == "<":
        return value < threshold
    raise ValueError(f"unknown operator {op!r}")


def load_export(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        raise ExportError(f"cannot read metrics export {path}: {exc}") from exc
    if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION:
        raise ExportError(f"{path}: unsupported schema_version {data.get('schema_version') if isinstance(data, dict) else None!r}")
    for key in ("projects", "configuration", "status"):
        if key not in data:
            raise ExportError(f"{path}: missing '{key}'")
    return data


def configured_threshold(export: dict, metric_key: str) -> float:
    """The threshold the analyzer applied for this metric (from the export's own configuration)."""
    spec = METRICS[metric_key]
    try:
        return float(export["configuration"][spec.section][spec.setting])
    except (KeyError, ValueError, TypeError) as exc:
        raise ExportError(f"configuration lacks {spec.section}.{spec.setting}") from exc


def configured_min_size(export: dict, metric_key: str) -> tuple[int, int]:
    """(minimum instance methods, minimum tracked members) of the LCOM size policy that was configured."""
    section = export["configuration"][METRICS[metric_key].section]
    return int(float(section["MinimumMethodCount"])), int(float(section["MinimumMemberCount"]))


def is_eligible(attributes: dict | None, min_methods: int, min_members: int) -> bool:
    """Re-apply the LCOM minimum-size policy offline from the exported counts (policy can differ from the configured one)."""
    if not attributes:
        return False
    return attributes.get("method_count", 0) >= min_methods and attributes.get("member_count", 0) >= min_members


@dataclass(frozen=True)
class Observation:
    project: str
    entity_id: str
    kind: str
    level: str
    file: str | None
    status: str                 # value | not_applicable | failed
    value: float | None
    reason: str | None
    attributes: dict
    file_has_errors: bool       # entity's file contains at least one compile error (type resolution may be degraded)

    @property
    def key(self) -> tuple[str, str]:
        """Globally unique, revision-independent entity key."""
        return (self.project, self.entity_id)


def iter_observations(export: dict, metric_key: str) -> Iterator[Observation]:
    """Every entity of the right level, one observation per entity (also those with status != value)."""
    spec = METRICS[metric_key]
    for project in export["projects"]:
        if project.get("status") == "failed":
            continue
        error_files = {e.get("file") for e in (project.get("compilation") or {}).get("error_locations", [])}
        for entity in project.get("entities", []):
            if entity.get("level") != spec.level:
                continue
            m = entity.get("metrics", {}).get(metric_key)
            if m is None:
                continue
            yield Observation(
                project=project["name"], entity_id=entity["id"], kind=entity.get("kind", ""), level=spec.level,
                file=entity.get("file"), status=m["status"], value=m.get("value"), reason=m.get("reason"),
                attributes=m.get("attributes") or {}, file_has_errors=entity.get("file") in error_files)


def violations(export: dict, thresholds: dict[str, float] | None = None) -> Iterator[tuple[str, str, str, float]]:
    """
    Offline re-computation of the diagnostics: yields (project, entity_id, metric_key, value) for every entity that
    violates the threshold (default: the configuration recorded in the export). LCOM metrics honour the recorded size policy.
    """
    for key, spec in METRICS.items():
        threshold = (thresholds or {}).get(key, None)
        if threshold is None:
            threshold = configured_threshold(export, key)
        min_methods = min_members = 0
        if key in SIZE_POLICY_METRICS:
            min_methods, min_members = configured_min_size(export, key)
        for obs in iter_observations(export, key):
            if obs.status != "value":
                continue
            if key in SIZE_POLICY_METRICS and not is_eligible(obs.attributes, min_methods, min_members):
                continue
            if exceeds(spec.op, obs.value, threshold):
                yield obs.project, obs.entity_id, key, obs.value


def _round_like_message(metric_key: str, value: float) -> float:
    """Diagnostic messages carry rounded values: Bumpy/MI/LCOM5 to 2 decimals, the rest are integers."""
    if metric_key in ("bumpy_road", "maintainability_index", "lcom5"):
        return round(value + 0.0, 2)
    return float(round(value))


def verify_against_diagnostics(export: dict, diagnostics: Iterable[dict]) -> list[str]:
    """
    Integrity check: the violations recomputed from the export must equal the diagnostics the analyzer reported
    (multiset of (diagnostic id, message value)). ``diagnostics`` are records from diagnostic_parsing.parse_xml_output.
    Returns human-readable discrepancies; an empty list means the two outputs are consistent.
    """
    by_diag = {spec.diagnostic_id: key for key, spec in METRICS.items()}
    expected: Counter = Counter()
    for _project, _entity, key, value in violations(export):
        expected[(METRICS[key].diagnostic_id, _round_like_message(key, value))] += 1

    actual: Counter = Counter()
    for rec in diagnostics:
        key = by_diag.get(rec.get("diagnostic_id"))
        if key is None or rec.get("metric_value") is None:
            continue
        actual[(rec["diagnostic_id"], _round_like_message(key, float(rec["metric_value"])))] += 1

    problems = []
    for item in sorted(set(expected) | set(actual)):
        if expected[item] != actual[item]:
            problems.append(f"{item[0]} value {item[1]}: export implies {expected[item]} diagnostic(s), XML has {actual[item]}")
    return problems

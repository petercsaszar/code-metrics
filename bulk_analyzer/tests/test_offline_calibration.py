"""Tests for the structured-export reader and the offline calibration (synthetic fixtures, hand-derived expectations)."""
import json
import os
import shutil
import tempfile
import unittest

from bulk_analyzer import metrics_export as me
from bulk_analyzer import offline_calibration as oc
from bulk_analyzer.diagnostic_parsing import parse_xml_output

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")

CONFIG = {
    "BumpyRoadAnalysis": {"BumpynessThreshold": "2"},
    "FunctionParameterCountAnalysis": {"ParameterCountThreshold": "4"},
    "LCOM4Analysis": {"CohesionThreshold": "4", "MinimumMethodCount": "2", "MinimumMemberCount": "1"},
    "LCOM5Analysis": {"CohesionThreshold": "0.5", "MinimumMethodCount": "2", "MinimumMemberCount": "1"},
    "MaintainabilityIndexAnalysis": {"MinimumMaintainabilityIndex": "65"},
    "CyclomaticComplexityAnalysis": {"MaximumComplexity": "6"},
    "ClassCouplingAnalysis": {"MaximumClassCoupling": "15"},
}


def value(v, **attrs):
    d = {"status": "value", "value": v}
    if attrs:
        d["attributes"] = attrs
    return d


def method(eid, file="A.cs", **metrics):
    return {"id": eid, "kind": "method", "level": "method", "name": eid, "file": file, "start_line": 1, "end_line": 2, "metrics": metrics}


def klass(eid, file="A.cs", **metrics):
    return {"id": eid, "kind": "class", "level": "class", "name": eid, "file": file, "start_line": 1, "end_line": 9, "metrics": metrics}


def export(entities, status="complete", errors=(), project="P"):
    return {"schema_version": "1.0", "configuration": CONFIG, "status": status,
            "projects": [{"name": project, "status": status, "entities": entities,
                          "compilation": {"errors": len(errors), "error_locations": [{"file": f, "line": 1, "id": "CS0246"} for f in errors]}}]}


class ViolationSemantics(unittest.TestCase):
    def test_strict_comparison_at_the_boundary(self):
        e = export([
            method("M:a", cyclomatic_complexity=value(6), bumpy_road=value(2.0), parameter_count=value(4), maintainability_index=value(65.0)),
            method("M:b", cyclomatic_complexity=value(7), bumpy_road=value(2.01), parameter_count=value(5), maintainability_index=value(64.99)),
        ])
        got = sorted((eid, k) for _p, eid, k, _v in me.violations(e))
        # a sits exactly ON every threshold: no violation (strict > ; MI strict <). b is just past each one.
        self.assertEqual(got, sorted(("M:b", k) for k in ("cyclomatic_complexity", "bumpy_road", "parameter_count", "maintainability_index")))

    def test_not_applicable_and_failed_are_never_zero_and_never_counted(self):
        e = export([
            method("M:na", maintainability_index={"status": "not_applicable", "reason": "no_body"}),
            method("M:fail", maintainability_index={"status": "failed", "reason": "NullReferenceException"}),
            method("M:ok", maintainability_index=value(10.0)),
        ])
        self.assertEqual([x[1] for x in me.violations(e)], ["M:ok"])
        data, _ = oc.collect([_write_run(e)])
        self.assertEqual([v for *_x, v, _el in data["maintainability_index"]], [10.0])   # n = 1, not 3

    def test_lcom_size_policy_is_reapplied_from_exported_counts(self):
        small = klass("T:S", lcom4=value(9, method_count=1, member_count=1, eligible=0))
        e = export([small])
        self.assertEqual(list(me.violations(e)), [])                                      # configured policy: needs >= 2 methods
        data, _ = oc.collect([_write_run(e)], min_methods=1)
        self.assertEqual([(v, el) for *_x, v, el in data["lcom4"]], [(9, True)])          # policy relaxed offline
        data, _ = oc.collect([_write_run(e)])
        self.assertEqual([(v, el) for *_x, v, el in data["lcom4"]], [(9, False)])

    def test_failed_project_contributes_nothing(self):
        e = export([method("M:x", cyclomatic_complexity=value(99))], status="failed")
        self.assertEqual(list(me.violations(e)), [])

    def test_exclude_error_files(self):
        e = export([method("M:a", file="Bad.cs", cyclomatic_complexity=value(9)), method("M:b", file="Good.cs", cyclomatic_complexity=value(9))],
                   status="partial", errors=["Bad.cs"])
        run = _write_run(e)
        self.assertEqual(len(oc.collect([run])[0]["cyclomatic_complexity"]), 2)
        self.assertEqual(len(oc.collect([run], exclude_error_files=True)[0]["cyclomatic_complexity"]), 1)


class OfflineConsistencyWithTheAnalyzer(unittest.TestCase):
    """Real analyzer output (tiny synthetic project): violations recomputed from metrics.json must equal the XML diagnostics."""

    def setUp(self):
        self.export = me.load_export(os.path.join(FIXTURES, "tiny.metrics.json"))
        self.diagnostics = parse_xml_output(os.path.join(FIXTURES, "tiny.xml"))

    def test_export_and_diagnostics_agree(self):
        self.assertEqual(me.verify_against_diagnostics(self.export, self.diagnostics), [])

    def test_a_tampered_value_is_detected(self):
        for entity in self.export["projects"][0]["entities"]:
            if entity["id"].startswith("T:"):
                entity["metrics"]["lcom5"]["value"] = 0.1
        self.assertTrue(me.verify_against_diagnostics(self.export, self.diagnostics))

    def test_export_documents_incomplete_compilation(self):
        project = self.export["projects"][0]
        self.assertEqual(project["status"], "partial")           # the fixture contains one unresolved type (CS0246)
        self.assertEqual(project["compilation"]["error_ids"], {"CS0246": 1})


class RunDiscovery(unittest.TestCase):
    def test_skip_reused_avoids_double_counting_identical_commits(self):
        e = export([method("M:a", cyclomatic_complexity=value(3))])
        run1 = _write_run(e, milestone="M1")
        root = os.path.dirname(os.path.dirname(os.path.dirname(run1["metrics_path"])))   # <root>/<project>/<milestone>/metrics.json
        m2 = os.path.join(root, "P", "M2")
        os.makedirs(m2)
        shutil.copy(run1["metrics_path"], os.path.join(m2, "metrics.json"))
        with open(os.path.join(m2, "run.json"), "w", encoding="utf-8") as fh:
            json.dump({"reused_from": "M1", "status": "complete"}, fh)
        self.assertEqual(len(oc.discover_runs(root)), 2)
        self.assertEqual([r["milestone"] for r in oc.discover_runs(root, skip_reused=True)], ["M1"])


class Calibration(unittest.TestCase):
    def test_percentiles_and_mad(self):
        s = oc.distribution_summary([1, 2, 3, 4, 5])
        self.assertEqual((s["median"], s["p25"], s["p75"], s["mad"]), (3, 2, 4, 1))
        self.assertAlmostEqual(s["p90"], 4.6)

    def test_coupling_sweep_has_no_offset(self):
        # Legacy script counted `v > 10 + t`; the offline sweep counts `v > t`.
        curve = dict(oc.sweep([5, 12, 16], "class_coupling", [0, 4, 11, 15]))
        self.assertEqual(curve, {0: 3, 4: 3, 11: 2, 15: 1})

    def test_mi_counts_increase_with_the_threshold(self):
        curve = dict(oc.sweep([10, 50, 70, 90], "maintainability_index", [0, 60, 100]))
        self.assertEqual(curve, {0: 0, 60: 2, 100: 4})      # violation iff value < t

    def test_mi_is_searched_from_the_strict_end(self):
        pts = [(0, 0), (60, 2), (100, 4)]
        self.assertEqual([t for t, _ in oc.strictness_ordered(pts, "maintainability_index")], [100, 60, 0])
        self.assertEqual([t for t, _ in oc.strictness_ordered(pts, "cyclomatic_complexity")], [0, 60, 100])

    def test_zero_values_are_part_of_the_distribution(self):
        e = export([method(f"M:{i}", bumpy_road=value(v)) for i, v in enumerate([0, 0, 0, 3.0])])
        data, _ = oc.collect([_write_run(e)])
        self.assertEqual(len(data["bumpy_road"]), 4)
        rows, summaries = oc.build_tables(data)
        self.assertEqual(summaries["bumpy_road/measured"]["zeros"], 3)
        at2 = [r for r in rows if r["metric"] == "bumpy_road" and r["threshold"] == 2.0][0]
        self.assertEqual((at2["violations"], at2["n"], at2["share"]), (1, 4, 0.25))

    @unittest.skipUnless(shutil.which("python3") and __import__("importlib").util.find_spec("kneed"), "kneed not installed")
    def test_knee_of_a_decreasing_convex_curve(self):
        # steep drop then flat: knee at the transition
        values = [1] * 50 + [2] * 30 + [3] * 10 + [4] * 5 + [5] * 3 + [6] * 2 + [7, 8, 9, 10, 11, 12, 13, 14, 15, 16]
        knee = oc.knee_candidate(oc.sweep(values, "cyclomatic_complexity", list(range(0, 21))), "cyclomatic_complexity")
        self.assertIsNotNone(knee)
        self.assertTrue(1 <= knee <= 6)


_tmp_dirs = []


def _write_run(export_dict, project="P", milestone="m1"):
    root = tempfile.mkdtemp()
    _tmp_dirs.append(root)
    d = os.path.join(root, project, milestone)
    os.makedirs(d)
    with open(os.path.join(d, "metrics.json"), "w", encoding="utf-8") as fh:
        json.dump(export_dict, fh)
    return {"project_id": project, "milestone": milestone, "metrics_path": os.path.join(d, "metrics.json")}


def tearDownModule():
    for d in _tmp_dirs:
        shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()

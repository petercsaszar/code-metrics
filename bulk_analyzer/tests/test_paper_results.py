"""Tests for the offline RQ1/RQ2 analysis (synthetic exports; every expected value is derived by hand from the fixture below, not from the script).

Fixture (reference thresholds: CC > 6, MI < 65, LCOM4 > 4, LCOM5 > 0.5, Coupling > 15, LCOM size policy >= 2 methods and >= 1 member;
alternative: CC > 8, MI < 55, LCOM4 > 4, LCOM5 > 1.0, Coupling > 25). Methods carry (cc, mi); only these two method metrics are exported.

 repo alpha  M1 a1(7,70) a2(3,60) a3(9,50) | classes k1 k2 k3        M2 a1(5,80) a2(3,60) a4(10,40) a5(2,90) | k1      M3 a1(8,80) a2(3,66) a4(10,40) a6(4,70) | k1
 repo beta   M1 b1(7,70) b2(2,90)            M2 = M3: b1(7,70) b2(2,90) b2(2,90)   (b2 occurs TWICE: ambiguous key; M3 reuses M2: identical commit)
 repo gamma  M1 c1(10,30) c2(1,95)           M2 PARTIAL (excluded)                   M3 c1(10,30) c2(1,95)
 repo delta  M3 d1(7,70) with its OWN reference threshold CC > 8 (read from its export)
 repo eps    M1 FAILED
 classes of alpha: k1 lcom4=6 lcom5=0.8 (3 methods, 2 members) coupling=20 ; k2 lcom4=9 lcom5=1.5 (1 method: below the size policy) coupling=3 ;
                   k3 lcom4/lcom5 not_applicable, coupling=0 ;  k1 at M3: lcom4=3 lcom5=0.4 coupling=20
"""
import contextlib
import csv
import io
import json
import os
import shutil
import tempfile
import unittest

from bulk_analyzer import paper_results as pr

CONFIG = {
    "BumpyRoadAnalysis": {"BumpynessThreshold": "2"},
    "FunctionParameterCountAnalysis": {"ParameterCountThreshold": "4"},
    "LCOM4Analysis": {"CohesionThreshold": "4", "MinimumMethodCount": "2", "MinimumMemberCount": "1"},
    "LCOM5Analysis": {"CohesionThreshold": "0.5", "MinimumMethodCount": "2", "MinimumMemberCount": "1"},
    "MaintainabilityIndexAnalysis": {"MinimumMaintainabilityIndex": "65"},
    "CyclomaticComplexityAnalysis": {"MaximumComplexity": "6"},
    "ClassCouplingAnalysis": {"MaximumClassCoupling": "15"},
}


def config(changes):
    cfg = json.loads(json.dumps(CONFIG))
    for (section, setting), value in changes.items():
        cfg[section][setting] = str(value)
    return cfg


def method(eid, cc, mi):
    return {"id": eid, "kind": "method", "level": "method", "name": "SECRET_NAME_" + eid, "file": "SecretFile.cs",
            "metrics": {"cyclomatic_complexity": {"status": "value", "value": cc}, "maintainability_index": {"status": "value", "value": mi}}}


def klass(eid, lcom4=None, lcom5=None, coupling=0, methods=3, members=2):
    def lc(v):
        return {"status": "not_applicable", "reason": "x"} if v is None else {"status": "value", "value": v, "attributes": {"method_count": methods, "member_count": members}}
    return {"id": eid, "kind": "class", "level": "class", "name": "SECRET_NAME_" + eid, "file": "SecretFile.cs",
            "metrics": {"lcom4": lc(lcom4), "lcom5": lc(lcom5), "class_coupling": {"status": "value", "value": coupling}}}


def write_snapshot(raw, repo, ms, entities, status="complete", cfg=None, commit=None, reused_from=None, with_run=True):
    d = os.path.join(raw, repo, ms)
    os.makedirs(d, exist_ok=True)
    export = {"schema_version": "1.0", "analyzer_version": "1.3.0+test", "configuration": cfg or CONFIG, "configuration_sha256": "abc123def456",
              "status": status, "projects": [] if status == "failed" else [{"name": "SecretProject", "status": status, "entities": entities, "compilation": {"errors": 0}}]}
    with open(os.path.join(d, "metrics.json"), "w", encoding="utf-8") as fh:
        json.dump(export, fh)
    if with_run:
        run = {"status": status, "snapshot": {"commit_sha": commit}}
        if reused_from:
            run["reused_from"] = reused_from
        with open(os.path.join(d, "run.json"), "w", encoding="utf-8") as fh:
            json.dump(run, fh)


def build_fixture(raw):
    k1 = lambda l4, l5: klass("T:SecretK1", l4, l5, coupling=20)
    k2 = klass("T:SecretK2", 9, 1.5, coupling=3, methods=1, members=1)
    k3 = klass("T:SecretK3", None, None, coupling=0)
    write_snapshot(raw, "alpha-private", "M1", [method("M:a1", 7, 70), method("M:a2", 3, 60), method("M:a3", 9, 50), k1(6, 0.8), k2, k3], commit="a-1")
    write_snapshot(raw, "alpha-private", "M2", [method("M:a1", 5, 80), method("M:a2", 3, 60), method("M:a4", 10, 40), method("M:a5", 2, 90), k1(6, 0.8)], commit="a-2")
    write_snapshot(raw, "alpha-private", "M3", [method("M:a1", 8, 80), method("M:a2", 3, 66), method("M:a4", 10, 40), method("M:a6", 4, 70), k1(3, 0.4)], commit="a-3")
    write_snapshot(raw, "beta-private", "M1", [method("M:b1", 7, 70), method("M:b2", 2, 90)], commit="b-1")
    dup = [method("M:b1", 7, 70), method("M:b2", 2, 90), method("M:b2", 2, 90)]
    write_snapshot(raw, "beta-private", "M2", dup, commit="b-2")
    write_snapshot(raw, "beta-private", "M3", dup, commit="b-2", reused_from="M2")
    write_snapshot(raw, "gamma-private", "M1", [method("M:c1", 10, 30), method("M:c2", 1, 95)], commit="c-1")
    write_snapshot(raw, "gamma-private", "M2", [method("M:c1", 10, 30)], status="partial", commit="c-2")
    write_snapshot(raw, "gamma-private", "M3", [method("M:c1", 10, 30), method("M:c2", 1, 95)], commit="c-3")
    write_snapshot(raw, "delta-private", "M3", [method("M:d1", 7, 70)], cfg=config({("CyclomaticComplexityAnalysis", "MaximumComplexity"): 8}), commit="d-3")
    write_snapshot(raw, "eps-private", "M1", [], status="failed", commit="e-1")


EXPECTED = {"complete_snapshots": 9, "longitudinal_repositories": 2, "m3_complete_snapshots": 4}


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.raw = os.path.join(cls.tmp, "raw")
        build_fixture(cls.raw)
        cls.out = os.path.join(cls.tmp, "out")
        cls.private = os.path.join(cls.tmp, "private_map.json")
        with contextlib.redirect_stdout(io.StringIO()):
            cls.code = pr.run(cls.raw, cls.out, expected=EXPECTED, private_map=cls.private)
        with open(cls.private, encoding="utf-8") as fh:
            cls.codes = {v: k for k, v in json.load(fh).items()}              # label -> code

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def table(self, name, **where):
        with open(os.path.join(self.out, f"{name}.csv"), encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        return [r for r in rows if all(r.get(k) == str(v) for k, v in where.items())]

    def one(self, name, **where):
        rows = self.table(name, **where)
        self.assertEqual(len(rows), 1, f"{name} {where}: {len(rows)} rows")
        return rows[0]


class DatasetAndValidation(Base):
    def test_counts_are_validated_and_excluded_snapshots_are_accounted(self):
        self.assertEqual(self.code, 0)
        checks = {r["check"]: (r["observed"], r["ok"]) for r in self.table("dataset_validation")}
        self.assertEqual(checks, {"complete_snapshots": ("9", "True"), "longitudinal_repositories": ("2", "True"), "m3_complete_snapshots": ("4", "True")})
        acc = {(r["milestone"], r["status"]): r["snapshots"] for r in self.table("snapshot_accounting")}
        self.assertEqual(acc[("M1", "complete")], "3")           # alpha, beta, gamma
        self.assertEqual(acc[("M1", "failed")], "1")             # eps
        self.assertEqual(acc[("M2", "partial")], "1")            # gamma
        self.assertEqual(acc[("M3", "complete")], "4")           # alpha, beta, gamma, delta
        self.assertEqual(acc[("all", "complete")], "9")

    def test_a_count_mismatch_stops_before_anything_is_written(self):
        out = os.path.join(self.tmp, "mismatch")
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            code = pr.run(self.raw, out, expected={**EXPECTED, "complete_snapshots": 145})
        self.assertEqual(code, 2)
        self.assertFalse(os.path.exists(out))
        self.assertIn("MISMATCH", buf.getvalue())

    def test_the_mismatch_can_be_accepted_explicitly_and_is_marked_in_the_report(self):
        out = os.path.join(self.tmp, "mismatch-allowed")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(pr.run(self.raw, out, expected={**EXPECTED, "complete_snapshots": 145}, allow_mismatch=True), 0)
        with open(os.path.join(out, "RESULTS.md"), encoding="utf-8") as fh:
            self.assertIn("COUNT VALIDATION FAILED", fh.read())

    def test_default_expectations_are_the_study_counts(self):
        self.assertEqual(pr.DEFAULT_EXPECTED, {"complete_snapshots": 145, "longitudinal_repositories": 45, "m3_complete_snapshots": 49})

    def test_the_longitudinal_set_needs_three_complete_snapshots(self):
        # gamma has M1 and M3 complete but M2 partial; delta only M3: only alpha and beta qualify
        self.assertEqual(sorted({r["repository"] for r in self.table("rq2_repo_paired_changes")}), sorted([self.codes["alpha-private"], self.codes["beta-private"]]))

    def test_reference_thresholds_are_read_from_each_export(self):
        rows = self.table("thresholds_used")
        configs = [r for r in rows if r["configuration"].startswith("C")]
        self.assertEqual(sorted((r["snapshots"], r["reference_cyclomatic_complexity"]) for r in configs), [("1", "8.0"), ("8", "6.0")])
        alt = [r for r in rows if r["configuration"].startswith("alternative")][0]
        self.assertEqual((alt["reference_bumpy_road"], alt["reference_lcom5"], alt["reference_maintainability_index"], alt["reference_cyclomatic_complexity"],
                          alt["reference_class_coupling"], alt["reference_parameter_count"], alt["reference_lcom4"]), ("2.0", "1.0", "55.0", "8.0", "25.0", "4.0", "4.0"))

    def test_the_final_milestone_scope_honours_the_per_export_threshold(self):
        # M3 methods: alpha 4 + beta 3 records + gamma 2 + delta 1 = 10; reference CC violations: a1(8), a4(10), b1(7), c1(10) = 4; delta d1 = 7 is NOT > 8
        row = self.one("rq1_violation_rates", scope="M3", threshold_set="reference", metric="cyclomatic_complexity")
        self.assertEqual((row["eligible_entities"], row["violating_entities"], row["pooled_entity_rate"]), ("10", "4", "0.4"))


class Rq1(Base):
    def test_entity_counts_distinguish_measured_not_applicable_and_eligible(self):
        row = self.one("rq1_entity_counts", scope="M1", metric="lcom4")
        self.assertEqual((row["entities_of_level"], row["measured"], row["not_applicable"], row["eligible"]), ("3", "2", "1", "1"))   # k2 below the size policy
        cc = self.one("rq1_entity_counts", scope="M1", metric="cyclomatic_complexity")
        self.assertEqual((cc["entities_of_level"], cc["eligible"]), ("7", "7"))
        bumpy = self.one("rq1_entity_counts", scope="M1", metric="bumpy_road")
        self.assertEqual((bumpy["metric_missing"], bumpy["eligible"]), ("7", "0"))         # not exported in the fixture: missing, never zero

    def test_zero_values_are_eligible_and_visible_in_the_distribution(self):
        row = self.one("rq1_metric_distributions", scope="M1", metric="class_coupling")
        self.assertEqual((row["eligible_entities"], row["median"], row["max"], row["min"]), ("3", "3.0", "20", "0"))
        self.assertAlmostEqual(float(row["zero_share"]), 1 / 3, places=5)

    def test_pooled_and_repository_level_rates_differ_and_are_both_reported(self):
        cc = self.one("rq1_violation_rates", scope="M1", threshold_set="reference", metric="cyclomatic_complexity")
        # alpha 2/3, beta 1/2, gamma 1/2 -> pooled 4/7; repository mean (2/3+1/2+1/2)/3
        self.assertEqual((cc["eligible_entities"], cc["violating_entities"]), ("7", "4"))
        self.assertAlmostEqual(float(cc["pooled_entity_rate"]), 4 / 7, places=5)
        self.assertAlmostEqual(float(cc["repository_mean_rate"]), (2 / 3 + 0.5 + 0.5) / 3, places=5)
        self.assertEqual((cc["repository_median_rate"], cc["repositories_with_any_violation"], cc["repositories_with_defined_rate"]), ("0.5", "3", "3"))
        mi = self.one("rq1_violation_rates", scope="M1", threshold_set="reference", metric="maintainability_index")
        self.assertEqual(mi["violating_entities"], "3")                    # a2(60) a3(50) c1(30); b: 70, 90
        self.assertAlmostEqual(float(mi["repository_mean_rate"]), (2 / 3 + 0 + 0.5) / 3, places=5)

    def test_lcom_rates_use_only_eligible_classes(self):
        for metric, viol in (("lcom4", "1"), ("lcom5", "1")):
            row = self.one("rq1_violation_rates", scope="M1", threshold_set="reference", metric=metric)
            self.assertEqual((row["eligible_entities"], row["violating_entities"]), ("1", viol))     # k2 (lcom 9 / 1.5) is below the size policy: never counted
        coupling = self.one("rq1_violation_rates", scope="M1", threshold_set="reference", metric="class_coupling")
        self.assertEqual((coupling["eligible_entities"], coupling["violating_entities"]), ("3", "1"))

    def test_the_alternative_configuration_is_applied_with_its_own_comparison_semantics(self):
        cc = self.one("rq1_violation_rates", scope="M1", threshold_set="alternative", metric="cyclomatic_complexity")
        self.assertEqual(cc["violating_entities"], "2")                    # CC > 8: a3 (9), c1 (10)
        mi = self.one("rq1_violation_rates", scope="M1", threshold_set="alternative", metric="maintainability_index")
        self.assertEqual(mi["violating_entities"], "2")                    # MI < 55: a3 (50), c1 (30); a2 = 60 no longer
        self.assertEqual(self.one("rq1_violation_rates", scope="M1", threshold_set="alternative", metric="lcom5")["violating_entities"], "0")     # 0.8 <= 1.0
        self.assertEqual(self.one("rq1_violation_rates", scope="M1", threshold_set="alternative", metric="class_coupling")["violating_entities"], "0")

    def test_boundary_values_do_not_violate(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        write_snapshot(os.path.join(tmp, "raw"), "r", "M3", [method("M:x", 6, 65.0), method("M:y", 6.01, 64.99)])
        with contextlib.redirect_stdout(io.StringIO()):
            pr.run(os.path.join(tmp, "raw"), os.path.join(tmp, "out"), milestones=("M3",), expected={})
        with open(os.path.join(tmp, "out", "rq1_violation_rates.csv"), encoding="utf-8") as fh:
            rows = {(r["scope"], r["threshold_set"], r["metric"]): r for r in csv.DictReader(fh)}
        self.assertEqual(rows[("M3", "reference", "cyclomatic_complexity")]["violating_entities"], "1")       # only 6.01 > 6
        self.assertEqual(rows[("M3", "reference", "maintainability_index")]["violating_entities"], "1")       # only 64.99 < 65

    def test_lcom_size_policy_comes_from_the_export(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        strict = config({("LCOM4Analysis", "MinimumMethodCount"): 4})
        write_snapshot(os.path.join(tmp, "raw"), "r", "M3", [klass("T:K", 6, 0.8, coupling=20)], cfg=strict)       # 3 methods < 4
        with contextlib.redirect_stdout(io.StringIO()):
            pr.run(os.path.join(tmp, "raw"), os.path.join(tmp, "out"), milestones=("M3",), expected={})
        with open(os.path.join(tmp, "out", "rq1_violation_rates.csv"), encoding="utf-8") as fh:
            rows = {(r["scope"], r["threshold_set"], r["metric"]): r for r in csv.DictReader(fh)}
        self.assertEqual(rows[("M3", "reference", "lcom4")]["eligible_entities"], "0")
        self.assertEqual(rows[("M3", "reference", "lcom5")]["eligible_entities"], "1")                            # LCOM5 policy unchanged

    def test_unique_flagged_entities_and_multi_metric_violations(self):
        m = self.one("rq1_flagged_entities", scope="M1", threshold_set="reference", level="method")
        # flagged: a1(cc) a2(mi) a3(cc+mi) b1(cc) c1(cc+mi) = 5 of 7; exactly one metric: a1 a2 b1; two metrics: a3 c1
        self.assertEqual((m["entities"], m["entities_with_any_measured_metric"], m["flagged_entities"]), ("7", "7", "5"))
        self.assertEqual((m["flagged_by_1_metric"], m["flagged_by_2_metrics"], m["flagged_by_3plus_metrics"]), ("3", "2", "0"))
        self.assertAlmostEqual(float(m["multi_metric_share_of_flagged"]), 2 / 5, places=5)
        c = self.one("rq1_flagged_entities", scope="M1", threshold_set="reference", level="class")
        self.assertEqual((c["entities"], c["flagged_entities"], c["flagged_by_3plus_metrics"]), ("3", "1", "1"))      # k1 violates lcom4, lcom5 and coupling

    def test_cooccurrence_counts_entities_violating_both(self):
        row = self.one("rq1_cooccurrence", scope="M1", threshold_set="reference", level="method",
                       metric_a="maintainability_index", metric_b="cyclomatic_complexity")
        self.assertEqual((row["entities_violating_both"], row["entities_violating_a"], row["entities_violating_b"]), ("2", "3", "4"))

    def test_aggregation_comparison_finds_units_whose_mean_passes_despite_violating_entities(self):
        cc = self.one("rq1_aggregation_comparison", scope="M1", threshold_set="reference", metric="cyclomatic_complexity")
        # means: alpha 19/3 = 6.33 (> 6: mean violates), beta 4.5 and gamma 5.5 pass although b1 (7) and c1 (10) violate
        self.assertEqual((cc["units_with_eligible_entities"], cc["units_mean_violates_threshold"], cc["units_mean_passes_threshold"],
                          cc["units_mean_passes_but_have_violating_entities"], cc["share_of_mean_passing_units"]), ("3", "1", "2", "2", "1.0"))
        self.assertIn("not a canonical project-level metric", cc["label"])
        mi = self.one("rq1_aggregation_comparison", scope="M1", threshold_set="reference", metric="maintainability_index")
        # means: alpha 60 (< 65), beta 80 passes (no violator), gamma 62.5 (< 65)
        self.assertEqual((mi["units_mean_passes_threshold"], mi["units_mean_passes_but_have_violating_entities"], mi["share_of_mean_passing_units"]), ("1", "0", "0.0"))


class Rq2(Base):
    def test_per_milestone_rates_use_the_same_repositories(self):
        for ms, viol, elig in (("M1", "3", "5"), ("M2", "2", "7"), ("M3", "3", "7")):
            row = self.one("rq2_milestone_violation_rates", scope=f"longitudinal_{ms}", threshold_set="reference", metric="cyclomatic_complexity")
            # alpha+beta only (gamma and delta are not longitudinal): M1 a1 a2 a3 b1 b2 -> 2+1 violating of 5; M2 a1 a2 a4 a5 + b1 b2 b2 -> 1+1 of 7; M3 a1 a2 a4 a6 + 3 -> 2+1 of 7
            self.assertEqual((row["eligible_entities"], row["violating_entities"], row["repositories"]), (elig, viol, "2"), ms)

    def test_per_repository_paired_changes(self):
        a, b = self.codes["alpha-private"], self.codes["beta-private"]
        ra = self.one("rq2_repo_paired_changes", repository=a, threshold_set="reference", metric="cyclomatic_complexity")
        self.assertAlmostEqual(float(ra["rate_M1"]), 2 / 3, places=5)
        self.assertAlmostEqual(float(ra["rate_M2"]), 1 / 4, places=5)
        self.assertAlmostEqual(float(ra["rate_M3"]), 2 / 4, places=5)
        self.assertAlmostEqual(float(ra["change_pp_M1_M2"]), (0.25 - 2 / 3) * 100, places=3)
        self.assertAlmostEqual(float(ra["change_pp_M2_M3"]), 25.0, places=3)
        rb = self.one("rq2_repo_paired_changes", repository=b, threshold_set="reference", metric="cyclomatic_complexity")
        self.assertAlmostEqual(float(rb["change_pp_M2_M3"]), 0.0, places=6)
        self.assertEqual((rb["identical_snapshots_M2_M3"], rb["identical_snapshots_M1_M2"], ra["identical_snapshots_M2_M3"]), ("True", "False", "False"))

    def test_paired_change_summary_with_exploratory_sign_test(self):
        s = self.one("rq2_repo_change_summary", threshold_set="reference", metric="cyclomatic_complexity", **{"from": "M1", "to": "M2"})
        self.assertEqual((s["repositories_with_defined_change"], s["increased"], s["decreased"], s["unchanged"]), ("2", "0", "2", "0"))
        self.assertAlmostEqual(float(s["median_change_pp"]), 100 * ((0.25 - 2 / 3) + (1 / 3 - 0.5)) / 2, places=3)
        self.assertAlmostEqual(float(s["sign_test_p_exploratory"]), 0.5, places=6)          # n = 2, both decreased: p = 2 * (1/4)

    def test_matched_entity_transitions_m2_to_m3(self):
        cc = self.one("rq2_transitions", threshold_set="reference", level="method", metric="cyclomatic_complexity", **{"from": "M2", "to": "M3"})
        # alpha: a1 5->8 newly, a2 never, a4 persistent; beta: b1 persistent (b2 ambiguous, excluded)
        self.assertEqual((cc["matched_comparable"], cc["never_flagged"], cc["newly_flagged"], cc["persistently_flagged"], cc["no_longer_flagged"]), ("4", "1", "1", "2", "0"))
        self.assertEqual((cc["repositories_with_newly_flagged"], cc["repositories_with_persistently_flagged"], cc["repositories_with_no_longer_flagged"]), ("1", "2", "0"))
        mi = self.one("rq2_transitions", threshold_set="reference", level="method", metric="maintainability_index", **{"from": "M2", "to": "M3"})
        self.assertEqual((mi["never_flagged"], mi["newly_flagged"], mi["persistently_flagged"], mi["no_longer_flagged"]), ("2", "0", "1", "1"))       # a2: 60 -> 66
        anym = self.one("rq2_transitions", threshold_set="reference", level="method", metric="any_metric", **{"from": "M2", "to": "M3"})
        self.assertEqual((anym["newly_flagged"], anym["persistently_flagged"], anym["no_longer_flagged"], anym["never_flagged"]), ("1", "2", "1", "0"))

    def test_removed_and_introduced_entities_are_reported_separately_from_transitions(self):
        t = self.one("rq2_entity_turnover", level="method", **{"from": "M2", "to": "M3"})
        self.assertEqual((t["repositories"], t["entities_t0"], t["entities_t1"], t["matched"], t["introduced"], t["removed"], t["ambiguous_keys_excluded"]),
                         ("2", "5", "5", "4", "1", "1", "1"))
        f = self.one("rq2_turnover_flagged", threshold_set="reference", level="method", metric="cyclomatic_complexity", **{"from": "M2", "to": "M3"})
        self.assertEqual((f["introduced_eligible"], f["introduced_flagged"], f["removed_eligible"], f["removed_flagged"]), ("1", "0", "1", "0"))       # a6 / a5
        g = self.one("rq2_turnover_flagged", threshold_set="reference", level="method", metric="cyclomatic_complexity", **{"from": "M1", "to": "M3"})
        self.assertEqual((g["removed_eligible"], g["removed_flagged"]), ("1", "1"))      # a3 (CC 9) disappeared: a removed flagged entity is NOT a "no longer flagged" one
        self.assertEqual(self.one("rq2_transitions", threshold_set="reference", level="method", metric="cyclomatic_complexity", **{"from": "M1", "to": "M3"})["no_longer_flagged"], "0")

    def test_duplicate_entity_keys_are_excluded_from_matching_and_counted(self):
        u = {(r["milestone"], r["level"]): r for r in self.table("identifier_uniqueness")}
        self.assertEqual((u[("M2", "method")]["duplicate_keys"], u[("M2", "method")]["snapshots_with_duplicate_keys"]), ("1", "1"))
        self.assertEqual(u[("M1", "method")]["duplicate_keys"], "0")
        t = self.one("rq2_entity_turnover", level="method", **{"from": "M1", "to": "M2"})
        self.assertEqual(t["ambiguous_keys_excluded"], "1")

    def test_matched_entities_with_changed_eligibility_are_not_comparable_and_removed_ineligible_ones_are_not_counted(self):
        # class level M1 -> M2: k1 matched, k2 and k3 removed (alpha has the only classes); lcom4 of k1 persists, k2/k3 are not lcom4-eligible
        row = self.one("rq2_transitions", threshold_set="reference", level="class", metric="lcom4", **{"from": "M1", "to": "M2"})
        self.assertEqual((row["matched_comparable"], row["persistently_flagged"]), ("1", "1"))
        turn = self.one("rq2_turnover_flagged", threshold_set="reference", level="class", metric="lcom4", **{"from": "M1", "to": "M2"})
        self.assertEqual((turn["removed_eligible"], turn["removed_flagged"]), ("0", "0"))
        coupling = self.one("rq2_turnover_flagged", threshold_set="reference", level="class", metric="class_coupling", **{"from": "M1", "to": "M2"})
        self.assertEqual((coupling["removed_eligible"], coupling["removed_flagged"]), ("2", "0"))        # k2 (3) and k3 (0, a real zero)
        anyc = self.one("rq2_transitions", threshold_set="reference", level="class", metric="any_metric", **{"from": "M2", "to": "M3"})
        self.assertEqual(anyc["persistently_flagged"], "1")                # lcom4/lcom5 stop violating but class_coupling (20 > 15) still does

    def test_sensitivity_between_reference_and_alternative(self):
        t = self.one("rq2_sensitivity_transitions", level="method", metric="cyclomatic_complexity", **{"from": "M2", "to": "M3"})
        self.assertEqual((t["newly_flagged_reference"], t["persistently_flagged_reference"]), ("1", "2"))
        self.assertEqual((t["newly_flagged_alternative"], t["persistently_flagged_alternative"]), ("0", "1"))    # CC > 8: a1 = 8 and b1 = 7 are no longer flagged
        r = self.one("rq2_sensitivity_rates", scope="longitudinal_M1", metric="cyclomatic_complexity")
        self.assertAlmostEqual(float(r["reference_pooled_rate"]), 3 / 5, places=5)
        self.assertAlmostEqual(float(r["alternative_pooled_rate"]), 1 / 5, places=5)                              # only a3 (9) violates CC > 8
        d = self.one("rq2_sensitivity_direction", metric="cyclomatic_complexity", **{"from": "M1", "to": "M2"})
        # alpha decreases under both; beta decreases under the reference (1/2 -> 1/3) but stays at 0 under the alternative
        self.assertEqual((d["repositories_defined_under_both"], d["same_direction"], d["share_same_direction"]), ("2", "1", "0.5"))


class Anonymity(Base):
    def test_no_repository_label_entity_id_project_name_or_file_name_is_exported(self):
        secrets = ["private", "alpha", "beta", "gamma", "delta", "eps", "SECRET", "SecretProject", "SecretFile", "M:a1", "T:Secret"]
        for name in sorted(os.listdir(self.out)):
            with open(os.path.join(self.out, name), encoding="utf-8") as fh:
                text = fh.read()
            for s in secrets:
                self.assertNotIn(s, text, f"{s!r} found in {name}")

    def test_codes_are_stable_unique_and_salt_dependent(self):
        repos = ["a", "b", "c", "d"]
        codes = [pr.anon_code(r, "s1", repos) for r in repos]
        self.assertEqual(sorted(codes), ["R001", "R002", "R003", "R004"])
        self.assertEqual(codes, [pr.anon_code(r, "s1", repos) for r in repos])
        self.assertNotEqual(codes, [pr.anon_code(r, "another-salt", repos) for r in repos])


class Reproducibility(Base):
    def test_the_outputs_are_deterministic(self):
        other = os.path.join(self.tmp, "again")
        with contextlib.redirect_stdout(io.StringIO()):
            pr.run(self.raw, other, expected=EXPECTED)
        names = sorted(n for n in os.listdir(self.out) if n != "manifest.json")
        self.assertEqual(names, sorted(n for n in os.listdir(other) if n != "manifest.json"))
        for n in names:
            with open(os.path.join(self.out, n), "rb") as a, open(os.path.join(other, n), "rb") as b:
                self.assertEqual(a.read(), b.read(), n)

    def test_the_manifest_lists_every_table_with_its_hash_and_the_inputs_digest(self):
        with open(os.path.join(self.out, "manifest.json"), encoding="utf-8") as fh:
            m = json.load(fh)
        self.assertEqual(m["alternative_thresholds"], pr.ALTERNATIVE_THRESHOLDS)
        csvs = sorted(n for n in os.listdir(self.out) if n.endswith(".csv"))
        self.assertEqual(sorted(m["files"]), csvs)
        self.assertEqual(len(m["input_digest"]), 64)

    def test_the_report_states_denominators_limitations_and_the_aggregation_caveat(self):
        with open(os.path.join(self.out, "RESULTS.md"), encoding="utf-8") as fh:
            text = fh.read()
        for needle in ("Pooled", "repository mean", "not a canonical project-level metric", "Methodological limitations", "Identical consecutive snapshots",
                       "Input digest", "removed", "introduced"):
            self.assertIn(needle, text)

    def test_cli_entry_point_and_default_output_location(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        raw = os.path.join(tmp, "exp", "raw")
        build_fixture(raw)
        with contextlib.redirect_stdout(io.StringIO()):
            code = pr.main(["--runs", raw, "--expect-snapshots", "9", "--expect-longitudinal", "2", "--expect-final", "4"])
        self.assertEqual(code, 0)
        self.assertTrue(os.path.exists(os.path.join(tmp, "exp", "derived", "paper-results", "RESULTS.md")))


class Helpers(unittest.TestCase):
    def test_sign_test(self):
        self.assertIsNone(pr.sign_test_p(0, 0))
        self.assertAlmostEqual(pr.sign_test_p(2, 0), 0.5)
        self.assertAlmostEqual(pr.sign_test_p(5, 5), 1.0)
        self.assertAlmostEqual(pr.sign_test_p(9, 1), 2 * (1 + 10) / 1024)

    def test_unreadable_and_missing_exports_are_classified_not_crashed_on(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        os.makedirs(os.path.join(tmp, "r", "M1"))
        with open(os.path.join(tmp, "r", "M1", "metrics.json"), "w") as fh:
            fh.write("{not json")
        os.makedirs(os.path.join(tmp, "r", "M2"))
        snaps = pr.load_snapshots(tmp, ("M1", "M2", "M3"))
        self.assertEqual(sorted((s.milestone, s.status) for s in snaps), [("M1", "unreadable"), ("M2", "missing")])


if __name__ == "__main__":
    unittest.main()

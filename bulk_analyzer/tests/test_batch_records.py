"""Run records for the generation workflow, accounting columns, manifest and preflight (fake world, no external tools)."""
import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from bulk_analyzer import batch_runner as br

GENERATION = {"strategy": "unity_editor_sync", "degraded": False,
              "unity": {"version": "6000.1.15f1", "sync": {"exit_code": 0}},
              "dotnet_build": {"performed": False}}


class World:
    def __init__(self, result):
        self.result = result

    def checkout(self, project, sha):
        return "/fake"

    def analyze(self, repo, out_dir, cfg):
        os.makedirs(out_dir, exist_ok=True)
        if isinstance(self.result, br.AnalyzeResult) and self.result.exit_code == 0:
            with open(os.path.join(out_dir, "metrics.json"), "w", encoding="utf-8") as fh:
                json.dump({"status": "complete", "analyzer_version": "1.3.0", "configuration_sha256": "x", "projects": []}, fh)
        return self.result


class Records(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.paths = br.Paths(os.path.join(self.tmp, "e"))
        self.cfg = {"experiment_id": "e", "output_root": self.tmp, "timezone": "UTC", "_text_sha256": "h",
                    "milestones": [{"key": "M1", "title_regex": "a"}], "projects": [{"label": "P01", "gitlab_id": 1, "framework": "unity"}]}
        self.snap = {"milestone_key": "M1", "status": "selected", "commit_sha": "abc", "warnings": []}

    def run_one(self, result):
        return br.run_one(self.paths, self.cfg, World(result), self.cfg["projects"][0], self.snap, {}, False)

    def test_generation_record_is_written_to_run_json_and_reaches_the_accounting(self):
        self.run_one(br.AnalyzeResult(0, "ok", GENERATION))
        with open(self.paths.run_json("P01", "M1"), encoding="utf-8") as fh:
            stored = json.load(fh)
        self.assertEqual(stored["generation"]["strategy"], "unity_editor_sync")
        row = br.accounting(self.paths, self.cfg)[0]
        self.assertEqual((row["generation_strategy"], row["unity_version"], row["degraded"]), ("unity_editor_sync", "6000.1.15f1", False))

    def test_unity_warnings_reach_the_accounting(self):
        gen = {**GENERATION, "unity": {**GENERATION["unity"], "warnings": ["Game.sln was committed and not rewritten by the Editor"]}}
        self.run_one(br.AnalyzeResult(0, "ok", gen))
        self.assertIn("not rewritten", br.accounting(self.paths, self.cfg)[0]["warnings"])

    def test_degraded_fallback_is_visible_in_the_accounting(self):
        self.run_one(br.AnalyzeResult(0, "ok", {**GENERATION, "strategy": "unity_synthetic_fallback", "degraded": True}))
        row = br.accounting(self.paths, self.cfg)[0]
        self.assertEqual((row["generation_strategy"], row["degraded"]), ("unity_synthetic_fallback", True))

    def test_categorised_failure_is_the_reason_and_the_generation_record_survives(self):
        gen = {**GENERATION, "failed_category": "unity_sync_failed"}
        result = self.run_one(br.AnalyzeResult(None, "", gen, "unity_sync_failed: Editor exit code 1"))
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["reason"], "unity_sync_failed: Editor exit code 1")
        self.assertEqual(result["generation"]["failed_category"], "unity_sync_failed")

    def test_plain_tuple_results_still_work(self):
        self.assertEqual(self.run_one((2, "boom"))["status"], "failed")

    def test_accounting_has_the_new_columns_for_runs_that_never_happened(self):
        row = br.accounting(self.paths, self.cfg)[0]
        self.assertEqual((row["status"], row["generation_strategy"], row["unity_version"], row["degraded"]), ("not_run", "", "", False))


class VersionRecords(Records):
    UNITY = {**GENERATION["unity"], "requested_version": "6000.3.7f1", "actual_version": "6000.3.31f1", "version_substituted": True,
             "warnings": ["Unity Editor substituted: requested 6000.3.7f1, ran 6000.3.31f1 (closest newer stable patch)"]}

    def test_requested_actual_and_substitution_reach_run_json_and_accounting(self):
        self.run_one(br.AnalyzeResult(0, "ok", {**GENERATION, "unity": self.UNITY}))
        with open(self.paths.run_json("P01", "M1"), encoding="utf-8") as fh:
            u = json.load(fh)["generation"]["unity"]
        self.assertEqual((u["requested_version"], u["actual_version"], u["version_substituted"]), ("6000.3.7f1", "6000.3.31f1", True))
        row = br.accounting(self.paths, self.cfg)[0]
        self.assertEqual((row["unity_requested_version"], row["unity_actual_version"], row["unity_version_substituted"]), ("6000.3.7f1", "6000.3.31f1", True))
        self.assertIn("substituted", row["warnings"])

    def test_exact_versions_are_not_marked_substituted(self):
        self.run_one(br.AnalyzeResult(0, "ok", {**GENERATION, "unity": {**self.UNITY, "actual_version": "6000.3.7f1", "version_substituted": False}}))
        self.assertFalse(br.accounting(self.paths, self.cfg)[0]["unity_version_substituted"])

    def test_generation_level_warnings_reach_the_accounting(self):
        self.run_one(br.AnalyzeResult(0, "ok", {**GENERATION, "warnings": ["1 tracked .cs file(s) were modified in the working copy"]}))
        self.assertIn("modified in the working copy", br.accounting(self.paths, self.cfg)[0]["warnings"])

    def test_run_record_carries_the_pipeline_identity_and_it_reaches_the_accounting(self):
        self.cfg["_pipeline"] = {"commit": "abc123", "dirty": False, "workflow_sha256": "f" * 64}
        self.run_one(br.AnalyzeResult(0, "ok", GENERATION))
        row = br.accounting(self.paths, self.cfg)[0]
        self.assertEqual((row["pipeline_commit"], row["pipeline_dirty"], row["workflow_sha256"]), ("abc123", False, "f" * 12))


class Manifest(unittest.TestCase):
    def test_workflow_is_part_of_the_immutable_manifest_and_records_the_unity_policy(self):
        cfg = {"experiment_id": "e", "_text_sha256": "h", "timezone": "UTC", "milestones": [], "projects": [],
               "unity": {"fallback": "synthetic", "extra_args": ["-x"]}}
        manifest = br.build_manifest(cfg, {})
        self.assertIn("analysis_workflow", br.IMMUTABLE_KEYS)
        wf = manifest["analysis_workflow"]
        self.assertEqual((wf["unity"]["fallback"], wf["unity"]["extra_args"], wf["unity"]["dotnet_build_after_editor_sync"]), ("synthetic", ["-x"], False))
        self.assertEqual((wf["unity"]["version_policy"], wf["unity"]["substitutable_release_types"]), ("newer_patch_same_family", ["f"]))
        self.assertEqual(br.build_manifest({**cfg, "unity": {"version_policy": "exact"}}, {})["analysis_workflow"]["unity"]["version_policy"], "exact")
        self.assertFalse(wf["unity"]["remove_committed_generated_files"])                  # default = the validated manual workflow
        self.assertTrue(br.build_manifest({**cfg, "unity": {"remove_committed_generated_files": True}}, {})["analysis_workflow"]["unity"]["remove_committed_generated_files"])
        self.assertEqual(br.build_manifest({**cfg, "unity": {}}, {})["analysis_workflow"]["unity"]["fallback"], "none")

    def test_changing_the_fallback_policy_on_resume_is_refused(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        paths = br.Paths(os.path.join(tmp, "e"))
        cfg = {"experiment_id": "e", "_text_sha256": "h", "timezone": "UTC", "milestones": [], "projects": []}
        env = {"analyzer_repository_commit": "c", "dotnet_sdk": "8", "working_tree_dirty": False}
        br.ensure_manifest(paths, br.build_manifest({**cfg, "unity": {"fallback": "none"}}, env))
        with self.assertRaises(SystemExit):
            br.ensure_manifest(paths, br.build_manifest({**cfg, "unity": {"fallback": "synthetic"}}, env))


class Preflight(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.dll = os.path.join(self.tmp, "a.dll")
        self.msb = os.path.join(self.tmp, "sdk", "8.0.428")
        os.makedirs(self.msb)
        open(self.dll, "w").close()
        open(os.path.join(self.msb, "MSBuild.dll"), "w").close()
        self.cfg = {"projects": [{"label": "P01", "framework": "wpf"}], "analyzer": {"dll": self.dll, "msbuild_path": self.msb}}

    def run_preflight(self, cfg=None, tools=("git", "dotnet")):
        return br.preflight(cfg or self.cfg, which=lambda t: "/bin/" + t if t in tools else None, dotnet_version=lambda: "8.0.428")

    def errors(self, problems):
        return [p["check"] for p in problems if p["severity"] == "error"]

    def test_a_correct_setup_has_no_errors(self):
        self.assertEqual(self.run_preflight(), [])

    def test_missing_dll_msbuild_dir_and_tools_are_errors(self):
        cfg = {"projects": [], "analyzer": {"dll": os.path.join(self.tmp, "gone.dll"), "msbuild_path": os.path.join(self.tmp, "nope")}}
        self.assertEqual(sorted(self.errors(self.run_preflight(cfg, tools=()))),
                         ["analyzer.dll", "analyzer.msbuild_path", "dotnet", "git"])

    def test_unset_msbuild_path_is_warned_because_instance_selection_is_part_of_the_pilots_failure(self):
        cfg = {"projects": [], "analyzer": {"dll": self.dll}}
        problems = self.run_preflight(cfg)
        self.assertEqual([(p["severity"], p["check"]) for p in problems], [("warning", "analyzer.msbuild_path")])

    def test_both_or_neither_of_dll_and_project_is_an_error(self):
        self.assertEqual(self.errors(self.run_preflight({"projects": [], "analyzer": {"msbuild_path": self.msb}})), ["analyzer"])

    def test_unity_configuration_is_checked_when_unity_projects_exist(self):
        cfg = {**self.cfg, "projects": [{"label": "P03", "framework": "unity"}],
               "unity": {"editors": {"6000.1.15f1": os.path.join(self.tmp, "missing", "Unity")}, "fallback": "sometimes"}}
        self.assertEqual(sorted(self.errors(self.run_preflight(cfg))), ["unity.editors[6000.1.15f1]", "unity.fallback"])

    def test_unity_without_any_editor_location_is_a_warning_not_an_error(self):
        problems = self.run_preflight({**self.cfg, "projects": [{"label": "P03", "framework": "unity"}]})
        self.assertEqual([(p["severity"], p["check"]) for p in problems], [("warning", "unity")])

    def test_invalid_version_policy_is_an_error_and_valid_policies_list_installed_editors(self):
        bad = {**self.cfg, "projects": [{"label": "P", "framework": "unity"}], "unity": {"version_policy": "closest"}}
        self.assertIn("unity.version_policy", self.errors(self.run_preflight(bad)))
        hub = os.path.join(self.tmp, "Hub")
        for v in ("6000.3.31f1", "6000.3.2f1"):
            os.makedirs(os.path.join(hub, v))
            open(os.path.join(hub, v, "Unity"), "w").close()
        good = {**self.cfg, "unity": {"editor_path_template": os.path.join(hub, "{version}", "Unity")}}
        info = [p for p in self.run_preflight(good) if p["severity"] == "info"]
        self.assertEqual(len(info), 1)
        self.assertIn("6000.3.2f1, 6000.3.31f1", info[0]["message"])
        self.assertIn("closest newer stable patch", info[0]["message"])

    def test_synthetic_fallback_always_warns_that_results_will_be_degraded(self):
        cfg = {**self.cfg, "unity": {"editor_path_template": "/x/{version}", "fallback": "synthetic"}}
        warnings = [p for p in self.run_preflight(cfg) if p["check"] == "unity.fallback" and p["severity"] == "warning"]
        self.assertTrue(warnings and "degraded" in warnings[0]["message"])



class PipelineConsistency(unittest.TestCase):
    """Continuing an experiment with another pipeline version must not silently mix results."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.dll = os.path.join(self.tmp, "a.dll")
        open(self.dll, "w").close()
        self.config = os.path.join(self.tmp, "experiment.json")
        with open(self.config, "w", encoding="utf-8") as fh:
            json.dump({"experiment_id": "e1", "output_root": os.path.join(self.tmp, "results"), "timezone": "UTC", "deadline_scope": "project",
                       "milestones": [{"key": "M1", "title_regex": "a"}], "projects": [{"label": "P01", "gitlab_id": 1, "framework": "wpf"}],
                       "analyzer": {"dll": self.dll}}, fh)
        self.snap = [{"milestone_key": "M1", "status": "selected", "commit_sha": "abc", "warnings": []}]

        class W(World):
            def select(w, project, milestones, timezone):
                return self.snap
        self.factory = lambda cfg, root: W(br.AnalyzeResult(0, "ok", GENERATION))
        self.paths = br.Paths(os.path.join(self.tmp, "results", "e1"))

    def env(self, commit, dirty=False):
        return {"analyzer_repository_commit": commit, "python_pipeline_commit": commit, "working_tree_dirty": dirty, "dotnet_sdk": "8"}

    def main(self, *extra, commit="c1", dirty=False, command="run"):
        out = io.StringIO()
        with mock.patch.object(br, "capture_environment", lambda *a: self.env(commit, dirty)), contextlib.redirect_stdout(out):
            code = br.main([command, "--config", self.config, *extra], world_factory=self.factory)
        return code, out.getvalue()

    def test_same_pipeline_resumes_and_runs_record_their_identity(self):
        self.assertEqual(self.main()[0], 0)
        with open(self.paths.run_json("P01", "M1"), encoding="utf-8") as fh:
            recorded = json.load(fh)["pipeline"]
        self.assertEqual((recorded["commit"], recorded["dirty"]), ("c1", False))
        self.assertEqual(len(recorded["workflow_sha256"]), 64)
        self.assertEqual(self.main()[0], 0)                                        # resume with the same pipeline

    def test_a_different_commit_is_refused_with_instructions(self):
        self.main()
        code, out = self.main(commit="c2")
        self.assertEqual(code, 2)
        self.assertIn("different pipeline version", out)
        self.assertIn("NEW experiment_id", out)
        self.assertIn("P01/M1", out)

    def test_a_dirty_tree_is_a_different_pipeline(self):
        self.main()
        self.assertEqual(self.main(dirty=True)[0], 2)

    def test_runs_from_an_older_runner_without_identity_are_refused(self):
        self.main()
        with open(self.paths.run_json("P01", "M1"), encoding="utf-8") as fh:
            record = json.load(fh)
        del record["pipeline"]
        with open(self.paths.run_json("P01", "M1"), "w", encoding="utf-8") as fh:
            json.dump(record, fh)
        code, out = self.main()
        self.assertEqual(code, 2)
        self.assertIn("did not record its identity", out)

    def test_override_is_possible_but_recorded_and_the_report_warns(self):
        self.main()
        self.assertEqual(self.main("--allow-mixed-pipeline", "--retry-failed", commit="c2")[0], 0)
        with open(self.paths.manifest, encoding="utf-8") as fh:
            changes = json.load(fh)["environment_changes_on_resume"]
        self.assertTrue(any(c.get("mixed_pipeline_override") for c in changes))

    def test_the_report_command_prints_the_mixing_warning(self):
        with open(self.config, encoding="utf-8") as fh:
            cfg = json.load(fh)
        cfg["milestones"].append({"key": "M2", "title_regex": "b"})
        with open(self.config, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh)
        for ms, commit in (("M1", "c1"), ("M2", "c2")):
            os.makedirs(self.paths.run_dir("P01", ms), exist_ok=True)
            with open(self.paths.run_json("P01", ms), "w", encoding="utf-8") as fh:
                json.dump({"status": "complete", "attempt": 1, "pipeline": {"commit": commit, "dirty": False, "workflow_sha256": "w" * 64},
                           "generation": {"unity": {"version_substituted": ms == "M2"}}}, fh)
        code, out = self.main(command="report")
        self.assertEqual(code, 0)
        self.assertIn("2 different pipeline versions are mixed", out)
        self.assertIn("substituted Unity Editor patch version", out)


if __name__ == "__main__":
    unittest.main()
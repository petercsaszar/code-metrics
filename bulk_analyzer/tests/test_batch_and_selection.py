"""Tests for deterministic snapshot selection and the resumable batch runner (fake GitLab / analyzer, no network)."""
import json
import os
import shutil
import tempfile
import unittest

from bulk_analyzer import batch_runner as br
from bulk_analyzer import snapshot_selection as ss


# --------------------------------------------------------------------------------------------------------------
# snapshot selection
# --------------------------------------------------------------------------------------------------------------

class FakeGitLab:
    def __init__(self, milestones, commits_by_until=None, default_branch="main", page_size=2):
        self.milestones, self.default_branch, self.page_size = milestones, default_branch, page_size
        self.commits_by_until = commits_by_until or {}
        self.calls = []

    def __call__(self, path, params):
        self.calls.append((path, dict(params)))
        if path.endswith("/milestones"):
            page = int(params["page"])
            chunk = self.milestones[(page - 1) * self.page_size: page * self.page_size]
            more = page * self.page_size < len(self.milestones)
            return chunk, ({"X-Next-Page": str(page + 1)} if more else {"X-Next-Page": ""})
        if path.endswith("/commits"):
            sha = self.commits_by_until.get(params["until"])
            return ([{"id": sha, "committed_date": params["until"]}] if sha else []), {}
        return {"default_branch": self.default_branch}, {}


MS = [{"key": "M1", "title_regex": r"^Prototype I$"}, {"key": "M2", "title_regex": r"^Prototype II$"}]


class SnapshotSelection(unittest.TestCase):
    def test_deadline_day_commits_are_included(self):
        # Legacy code asked for commits `until` 00:00 of the due date, i.e. it EXCLUDED the whole deadline day.
        cutoff = ss.deadline_cutoff_utc("2026-03-27", "Europe/Budapest")
        self.assertEqual(cutoff.strftime("%Y-%m-%dT%H:%M:%SZ"), "2026-03-27T22:59:59Z")   # 23:59:59 CET (UTC+1)

    def test_daylight_saving_time_is_respected(self):
        cutoff = ss.deadline_cutoff_utc("2026-07-01", "Europe/Budapest")
        self.assertEqual(cutoff.strftime("%Y-%m-%dT%H:%M:%SZ"), "2026-07-01T21:59:59Z")   # 23:59:59 CEST (UTC+2)

    def test_exact_regex_distinguishes_prototype_I_from_II(self):
        api = FakeGitLab([{"title": "Prototype II", "due_date": "2026-05-01"}, {"title": "Prototype I", "due_date": "2026-03-27"}],
                         {"2026-03-27T22:59:59Z": "aaa", "2026-05-01T21:59:59Z": "bbb"})
        snaps = ss.select_snapshots(api, 7, MS, "Europe/Budapest")
        self.assertEqual([(s.status, s.milestone_title, s.commit_sha) for s in snaps],
                         [("selected", "Prototype I", "aaa"), ("selected", "Prototype II", "bbb")])

    def test_ambiguous_match_is_reported_not_guessed(self):
        api = FakeGitLab([{"title": "Prototype I", "due_date": "2026-03-27"}, {"title": "Prototype II", "due_date": "2026-05-01"}])
        (snap,) = ss.select_snapshots(api, 7, [{"key": "M1", "title_regex": "Prototype I"}], "Europe/Budapest")   # unanchored: matches both
        self.assertEqual(snap.status, "ambiguous_milestone")
        self.assertEqual(sorted(snap.candidates), ["Prototype I", "Prototype II"])
        self.assertIsNone(snap.commit_sha)

    def test_missing_milestone_missing_due_date_and_no_commit(self):
        api = FakeGitLab([{"title": "Prototype I", "due_date": None}])
        (a,) = ss.select_snapshots(api, 7, [{"key": "M1", "title_regex": r"^Prototype I$"}], "Europe/Budapest")
        (b,) = ss.select_snapshots(api, 7, [{"key": "M3", "title_regex": r"^Final$"}], "Europe/Budapest")
        self.assertEqual((a.status, b.status), ("no_due_date", "missing_milestone"))
        api = FakeGitLab([{"title": "Prototype I", "due_date": "2026-03-27"}])
        (c,) = ss.select_snapshots(api, 7, [{"key": "M1", "title_regex": r"^Prototype I$"}], "Europe/Budapest")
        self.assertEqual(c.status, "no_commit")
        api = FakeGitLab([{"title": "Prototype I", "due_date": "2026-03-27"}], default_branch=None)
        (d,) = ss.select_snapshots(api, 7, [{"key": "M1", "title_regex": r"^Prototype I$"}], "Europe/Budapest")
        self.assertEqual(d.status, "no_commit")

    def test_all_milestone_pages_are_read(self):
        many = [{"title": f"Other {i}", "due_date": "2026-01-01"} for i in range(5)] + [{"title": "Prototype I", "due_date": "2026-03-27"}]
        api = FakeGitLab(many, {"2026-03-27T22:59:59Z": "aaa"}, page_size=2)       # target is on page 3
        (snap,) = ss.select_snapshots(api, 7, [{"key": "M1", "title_regex": r"^Prototype I$"}], "Europe/Budapest")
        self.assertEqual(snap.commit_sha, "aaa")

    def test_commit_search_is_pinned_to_the_default_branch(self):
        api = FakeGitLab([{"title": "Prototype I", "due_date": "2026-03-27"}], {"2026-03-27T22:59:59Z": "aaa"}, default_branch="develop")
        ss.select_snapshots(api, 7, [{"key": "M1", "title_regex": r"^Prototype I$"}], "Europe/Budapest")
        commit_call = [p for path, p in api.calls if path.endswith("/commits")][0]
        self.assertEqual(commit_call["ref_name"], "develop")

    def test_identical_commits_in_two_milestones_are_flagged(self):
        api = FakeGitLab([{"title": "Prototype I", "due_date": "2026-03-27"}, {"title": "Prototype II", "due_date": "2026-05-01"}],
                         {"2026-03-27T22:59:59Z": "same", "2026-05-01T21:59:59Z": "same"})
        _a, b = ss.select_snapshots(api, 7, MS, "Europe/Budapest")
        self.assertTrue(any("same commit as milestone M1" in w for w in b.warnings))


class Candidates(unittest.TestCase):
    def test_candidates_list_ids_and_milestone_status_without_names(self):
        class Fake(br.GitLabWorld):
            def __init__(self): pass
            def _get(self, path, params):
                if path.endswith("/groups/9/subgroups"):
                    return [], {}
                if path.endswith("/groups/9/projects"):
                    return [{"id": 5, "default_branch": "main", "name": "student-secret-name", "path_with_namespace": "grp/secret"}], {}
                if path.endswith("/languages"):
                    return {"C#": 87.456, "Shell": 12.5}, {}
                if path.endswith("/milestones"):
                    return [{"title": "Prototype I", "due_date": "2026-03-27"}], {}
                if path.endswith("/commits"):
                    return [{"id": "abc", "committed_date": "x"}], {}
                return {"default_branch": "main"}, {}
        groups, projects = Fake().candidates(9, MS, "Europe/Budapest")
        self.assertEqual(groups, [{"group_gitlab_id": 9, "members": 1, "M1": "resolved", "M1_due": "2026-03-27",
                                   "M2": "no_reliable_date", "M2_due": None}])
        self.assertEqual(projects, [{"gitlab_id": 5, "group_gitlab_id": 9, "default_branch": "main", "csharp_percent": 87.5,
                                     "M1": "selected", "M2": "no_reliable_date", "distinct_commits": 1}])
        self.assertNotIn("secret", json.dumps([groups, projects]))


class ExampleConfig(unittest.TestCase):
    """The shipped example must map the real milestone titles (from config.example.yml) exactly, with no cross-matches."""

    TITLES = {"M1": ["Prototype I", "Prototípus I", "Prototípus 1", "Mérföldkő II", "II. Mérföldkő"],
              "M2": ["Prototype II", "Prototípus II", "Mérföldkő III", "3. Mérföldkő"],
              "M3": ["Kész termék", "Final product", "Mérföldkő IV", "4. Mérföldkő"]}

    def test_regexes_match_only_their_own_milestone(self):
        import re
        cfg = br.load_config(os.path.join(os.path.dirname(__file__), "..", "experiment.example.yml"))
        regex = {m["key"]: m["title_regex"] for m in cfg["milestones"]}
        for key, titles in self.TITLES.items():
            for title in titles:
                self.assertEqual([k for k, r in regex.items() if re.search(r, title, re.IGNORECASE)], [key], title)
        for title in ("Mérföldkő I", "Prototype III", "Prototype I (extra)"):
            self.assertEqual([k for k, r in regex.items() if re.search(r, title, re.IGNORECASE)], [], title)


# --------------------------------------------------------------------------------------------------------------
# batch runner
# --------------------------------------------------------------------------------------------------------------

class FakeWorld:
    """Counts calls; scripted analyzer outcomes per (label, sha)."""

    def __init__(self, selection, outcomes=None):
        self.selection, self.outcomes = selection, outcomes or {}
        self.select_calls = self.analyze_calls = 0
        self.analyzed = []
        self._current = None

    def select(self, project, milestones, timezone):
        self.select_calls += 1
        return self.selection[project["label"]]

    def checkout(self, project, sha):
        self._current = (project["label"], sha)
        return "/fake/" + project["label"]

    def analyze(self, repo, out_dir, cfg):
        self.analyze_calls += 1
        self.analyzed.append(self._current)
        outcome = self.outcomes.get(self._current, "complete")
        if outcome == "crash":
            raise RuntimeError("docker exploded")
        if outcome == "no_export":
            return 2, "boom"
        os.makedirs(out_dir, exist_ok=True)
        with open(os.path.join(out_dir, "metrics.json"), "w", encoding="utf-8") as fh:
            json.dump({"status": outcome, "analyzer_version": "1.2.0+x", "configuration_sha256": "abc",
                       "projects": [{"name": "P", "status": outcome, "compilation": {"errors": 0}, "summary": {}}]}, fh)
        return 0, "ok"


def snap(key, status="selected", sha=None):
    return {"milestone_key": key, "status": status, "commit_sha": sha, "warnings": []}


class BatchRunner(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.cfg = {"experiment_id": "exp1", "output_root": self.tmp, "timezone": "Europe/Budapest", "_text_sha256": "h1", "deadline_scope": "project",
                    "milestones": [{"key": "M1", "title_regex": "a"}, {"key": "M2", "title_regex": "b"}, {"key": "M3", "title_regex": "c"}],
                    "projects": [{"label": "P01", "gitlab_id": 11, "framework": "wpf"}, {"label": "P02", "gitlab_id": 22, "framework": "unity"}]}
        self.paths = br.Paths(os.path.join(self.tmp, "exp1"))
        self.selection = {"P01": [snap("M1", sha="s1"), snap("M2", sha="s2"), snap("M3", sha="s2")],      # M3 == M2 commit
                          "P02": [snap("M1", sha="t1"), snap("M2", status="missing_milestone"), snap("M3", sha="t3")]}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run_all(self, world, retry=False):
        out = {}
        for p in self.cfg["projects"]:
            out[p["label"]] = br.run_project(self.paths, self.cfg, world, p, self.selection[p["label"]], retry)
        return out

    def test_every_configured_snapshot_is_accounted_for(self):
        world = FakeWorld(self.selection, {("P01", "s2"): "partial"})
        self._run_all(world)
        rows = {(r["project"], r["milestone"]): r for r in br.accounting(self.paths, self.cfg)}
        self.assertEqual(len(rows), 6)
        self.assertEqual(rows[("P01", "M2")]["status"], "partial")
        self.assertEqual(rows[("P02", "M2")]["status"], "not_selected")
        self.assertEqual(rows[("P02", "M2")]["reason"], "missing_milestone")

    def test_identical_commit_is_analysed_once_and_reused(self):
        world = FakeWorld(self.selection)
        self._run_all(world)
        self.assertEqual(world.analyzed.count(("P01", "s2")), 1)
        m3 = br.read_json(self.paths.run_json("P01", "M3"))
        self.assertEqual(m3["reused_from"], "M2")
        self.assertTrue(os.path.exists(os.path.join(self.paths.run_dir("P01", "M3"), "metrics.json")))

    def test_resume_skips_finished_runs(self):
        world = FakeWorld(self.selection)
        self._run_all(world)
        first = world.analyze_calls
        again = self._run_all(world)
        self.assertEqual(world.analyze_calls, first)
        self.assertTrue(all(r["action"].startswith(("skipped", "recorded")) or r["action"] == "skipped_already_finished"
                            for rs in again.values() for r in rs))

    def test_interrupted_run_without_run_json_is_repeated(self):
        world = FakeWorld(self.selection)
        self._run_all(world)
        os.remove(self.paths.run_json("P01", "M1"))                    # killed before run.json was written
        before = world.analyze_calls
        self._run_all(world)
        self.assertEqual(world.analyze_calls, before + 1)

    def test_failed_runs_are_retried_only_on_request_and_attempts_are_counted(self):
        world = FakeWorld(self.selection, {("P01", "s1"): "crash"})
        self._run_all(world)
        self.assertEqual(br.read_json(self.paths.run_json("P01", "M1"))["status"], "failed")
        before = world.analyze_calls
        self._run_all(world)                                           # no retry flag
        self.assertEqual(world.analyze_calls, before)
        world.outcomes.clear()
        self._run_all(world, retry=True)
        rec = br.read_json(self.paths.run_json("P01", "M1"))
        self.assertEqual((rec["status"], rec["attempt"]), ("complete", 2))

    def test_failure_without_export_is_failed_not_empty_success(self):
        world = FakeWorld(self.selection, {("P01", "s1"): "no_export"})
        self._run_all(world)
        rec = br.read_json(self.paths.run_json("P01", "M1"))
        self.assertEqual(rec["status"], "failed")
        self.assertIn("no metrics export", rec["reason"])

    def test_selection_is_persisted_so_resume_uses_the_same_commits(self):
        world = FakeWorld(self.selection)
        first = br.resolve_selection(self.paths, self.cfg, world, self.cfg["projects"])
        world.selection = {"P01": [snap("M1", sha="CHANGED")], "P02": []}
        second = br.resolve_selection(self.paths, self.cfg, world, self.cfg["projects"])
        self.assertEqual(first, second)
        self.assertEqual(world.select_calls, 2)                        # one per project, never repeated
        self.assertEqual(br.read_json(self.paths.id_map), {"P01": 11, "P02": 22})

    def test_manifest_change_is_refused_on_resume(self):
        manifest = br.build_manifest(self.cfg, {"analyzer_repository_commit": "c", "dotnet_sdk": "8", "working_tree_dirty": False})
        br.ensure_manifest(self.paths, manifest)
        changed = dict(self.cfg, _text_sha256="h2")
        with self.assertRaises(SystemExit):
            br.ensure_manifest(self.paths, br.build_manifest(changed, manifest["environment"]))
        br.ensure_manifest(self.paths, br.build_manifest(changed, manifest["environment"]), allow_change=True)

    def test_environment_change_on_resume_is_recorded(self):
        env = {"analyzer_repository_commit": "c1", "dotnet_sdk": "8", "working_tree_dirty": False}
        br.ensure_manifest(self.paths, br.build_manifest(self.cfg, env))
        merged = br.ensure_manifest(self.paths, br.build_manifest(self.cfg, dict(env, analyzer_repository_commit="c2")))
        self.assertEqual(merged["environment_changes_on_resume"][0]["changed"]["analyzer_repository_commit"], "c2")


if __name__ == "__main__":
    unittest.main()

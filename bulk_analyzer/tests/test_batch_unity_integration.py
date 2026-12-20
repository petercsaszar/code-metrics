"""
Batch runner + Unity workflow + REAL analyzer CLI on synthetic local repositories.

A shell script stands in for the Unity Editor (it checks that every path it is given is absolute, writes a solution + project like
SyncSolution, and reports how many secret-looking variables it can see). Everything else - git clone/checkout/clean, the clean-checkout
proof, environment scrubbing, solution selection, the analyzer process, metrics.json - is the production code. Skipped when the
Release analyzer DLL or a POSIX shell is missing.

    dotnet build CodeMetricsAnalyzer/CodeMetricsAnalyzer.sln -c Release
"""
import json
import os
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from unittest import mock

from bulk_analyzer import batch_runner as br

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DLL = os.path.join(REPO_ROOT, "CodeMetricsAnalyzer", "CodeMetricsAnalyzer", "bin", "Release", "net8.0", "CodeMetricsAnalyzer.dll")
APPSETTINGS = os.path.join(REPO_ROOT, "CodeMetricsAnalyzer", "CodeMetricsAnalyzer", "appsettings.json")
READY = os.path.isfile(DLL) and shutil.which("dotnet") and shutil.which("git") and shutil.which("sh") and os.name == "posix"

FAKE_EDITOR = r'''#!/bin/sh
proj=""; log=""
while [ $# -gt 0 ]; do
  case "$1" in -projectPath) proj="$2"; shift;; -logFile) log="$2"; shift;; esac
  shift
done
case "$proj" in /*) ;; *) echo "relative -projectPath" >&2; exit 9;; esac
case "$log" in /*) ;; *) echo "relative -logFile" >&2; exit 9;; esac
mkdir -p "$(dirname "$log")"
echo "visible secret-like variables: $(env | grep -ci -e gitlab -e api_key -e glpat -e extraheader)" > "$log"
echo "Unity Editor version:    $(basename "$(dirname "$0")") (abcdef123456)" >> "$log"
echo "cwd-independent: $proj" >> "$log"
[ -n "$FAKE_UNITY_UPGRADE" ] && printf 'm_EditorVersion: %s\n' "$(basename "$(dirname "$0")")" > "$proj/ProjectSettings/ProjectVersion.txt"
[ -n "$FAKE_UNITY_TOUCH_CS" ] && echo "// rewritten by the editor (API updater)" >> "$proj/Assets/Game.cs"
[ -n "$FAKE_UNITY_EXIT" ] && [ "$FAKE_UNITY_EXIT" != "0" ] && exit "$FAKE_UNITY_EXIT"
name=$(basename "$proj")
cat > "$proj/Assembly-CSharp.csproj" <<'XML'
<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup><TargetFramework>net8.0</TargetFramework><EnableDefaultCompileItems>false</EnableDefaultCompileItems></PropertyGroup>
  <ItemGroup><Compile Include="Assets/**/*.cs" /></ItemGroup>
</Project>
XML
cat > "$proj/$name.sln" <<'SLN'
Microsoft Visual Studio Solution File, Format Version 12.00
Project("{FAE04EC0-301F-11D3-BF4B-00C04F79EFBC}") = "Assembly-CSharp", "Assembly-CSharp.csproj", "{11111111-1111-1111-1111-111111111111}"
EndProject
Global
	GlobalSection(SolutionConfigurationPlatforms) = preSolution
		Debug|Any CPU = Debug|Any CPU
	EndGlobalSection
	GlobalSection(ProjectConfigurationPlatforms) = postSolution
		{11111111-1111-1111-1111-111111111111}.Debug|Any CPU.ActiveCfg = Debug|Any CPU
		{11111111-1111-1111-1111-111111111111}.Debug|Any CPU.Build.0 = Debug|Any CPU
	EndGlobalSection
EndGlobal
SLN
exit 0
'''

GAME_CS = "public class Game { public int Score(int a, int b) { if (a > b) { if (a > 10) { return a; } } return b; } }\n"
LIB_CSPROJ = '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><TargetFramework>net8.0</TargetFramework></PropertyGroup></Project>\n'
LIB_SLN = textwrap.dedent('''\
    Microsoft Visual Studio Solution File, Format Version 12.00
    Project("{FAE04EC0-301F-11D3-BF4B-00C04F79EFBC}") = "Lib", "Lib.csproj", "{22222222-2222-2222-2222-222222222222}"
    EndProject
    Global
    \tGlobalSection(SolutionConfigurationPlatforms) = preSolution
    \t\tDebug|Any CPU = Debug|Any CPU
    \tEndGlobalSection
    \tGlobalSection(ProjectConfigurationPlatforms) = postSolution
    \t\t{22222222-2222-2222-2222-222222222222}.Debug|Any CPU.ActiveCfg = Debug|Any CPU
    \t\t{22222222-2222-2222-2222-222222222222}.Debug|Any CPU.Build.0 = Debug|Any CPU
    \tEndGlobalSection
    EndGlobal
''')


def sh(*args, cwd=None):
    return subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def make_origin(path, files):
    os.makedirs(path)
    sh("git", "init", "-q", "-b", "main", cwd=path)
    sh("git", "config", "user.email", "t@example.org", cwd=path)
    sh("git", "config", "user.name", "t", cwd=path)
    write(os.path.join(path, ".gitignore"), "Library/\nobj/\nbin/\nTemp/\n")
    for rel, text in files.items():
        write(os.path.join(path, rel), text)
    sh("git", "add", "-A", cwd=path)
    sh("git", "commit", "-qm", "snapshot", cwd=path)
    return sh("git", "rev-parse", "HEAD", cwd=path)


def local_world(cfg, origin_url, work_root):
    """The production GitLabWorld with only the GitLab REST call replaced (clone source = a local directory)."""
    world = br.GitLabWorld.__new__(br.GitLabWorld)
    world.api, world.token, world.cfg, world.repo_root = "http://invalid.example/api/v4", "glpat-integration-test-token", cfg, REPO_ROOT
    world.work_root = work_root
    world._expected_sha = {}
    import threading
    world._unity_lock = threading.Semaphore(1)
    world._get = lambda path, params: ({"http_url_to_repo": origin_url}, {})
    return world


@unittest.skipUnless(READY, "needs the Release analyzer DLL (dotnet build -c Release), dotnet, git and a POSIX shell")
class UnityEndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.editor = os.path.join(self.tmp, "Hub", "6000.1.15f1", "Unity")
        write(self.editor, FAKE_EDITOR)
        os.chmod(self.editor, 0o755)
        self.cfg = {"experiment_id": "t", "output_root": os.path.join(self.tmp, "results"), "timeout_seconds": 600,
                    "analyzer": {"dll": DLL, "config": APPSETTINGS},
                    "unity": {"editors": {"6000.1.15f1": self.editor}, "fallback": "none"}}
        self.paths = br.Paths(os.path.join(self.tmp, "results", "t"))

    def snapshot(self, sha, ms="M1"):
        return {"milestone_key": ms, "status": "selected", "commit_sha": sha, "milestone_title": "x", "due_date": "2026-01-01", "warnings": []}

    def run_snapshot(self, origin, sha, env_extra=None, work_name="work"):
        env = {"GITLAB_TOKEN": "glpat-integration-test-token", "MY_API_KEY": "key-key-key-key", **(env_extra or {})}
        with mock.patch.dict(os.environ, env):
            world = local_world(self.cfg, origin, os.path.join(self.tmp, work_name))
            return br.run_one(self.paths, self.cfg, world, {"label": "P01", "gitlab_id": 1}, self.snapshot(sha), {}, False), world

    def unity_origin(self):
        return os.path.join(self.tmp, "origin_unity"), {"Game/ProjectSettings/ProjectVersion.txt": "m_EditorVersion: 6000.1.15f1\nm_EditorVersionWithRevision: 6000.1.15f1 (abc123def456)\n",
                                                          "Game/Assets/Game.cs": GAME_CS}

    def test_editor_sync_analysis_end_to_end_without_dotnet_build_and_without_credentials(self):
        origin, files = self.unity_origin()
        sha = make_origin(origin, files)
        result, _ = self.run_snapshot(origin, sha)
        self.assertEqual(result["status"], "complete", result)
        g = result["generation"]
        self.assertEqual(g["strategy"], "unity_editor_sync")
        self.assertFalse(g["degraded"])
        self.assertFalse(g["dotnet_build"]["performed"])
        self.assertEqual(g["unity"]["version"], "6000.1.15f1")
        self.assertEqual(g["unity"]["sync"]["exit_code"], 0)
        self.assertTrue(g["checkout"]["clean"])
        self.assertEqual(g["solution"], os.path.join("Game", "Game.sln"))
        self.assertIn("GITLAB_TOKEN", g["environment_scrubbed"])
        self.assertIn("MY_API_KEY", g["environment_scrubbed"])
        out = self.paths.run_dir("P01", "M1")
        self.assertFalse(os.path.exists(os.path.join(out, "logs", "build.log")))           # no dotnet build happened
        with open(os.path.join(out, "logs", "unity_sync.log"), encoding="utf-8") as fh:
            self.assertIn("visible secret-like variables: 0", fh.read())                    # the Editor process saw no credentials
        self.assertTrue(os.path.isfile(os.path.join(out, "logs", "analyzer.log")))
        with open(os.path.join(out, "metrics.json"), encoding="utf-8") as fh:
            exported = json.load(fh)
        self.assertEqual(exported["status"], "complete")
        self.assertEqual(exported["projects"][0]["compilation"]["errors"], 0)
        self.assertEqual((exported["projects"][0]["summary"]["method_entities"], exported["projects"][0]["summary"]["class_entities"]), (1, 1))
        self.assertEqual(g["unity"]["sync"]["log"], "logs/unity_sync.log")
        command = g["unity"]["sync"]["command"]
        self.assertEqual(command[0], "Unity")                                                 # file name only
        self.assertEqual(command[command.index("-projectPath") + 1], "<repo>/Game")          # no user-specific absolute path in the record
        structural = json.loads(json.dumps(result["generation"]))                            # log tails are verbatim tool output (raw, private); the structure is portable
        structural["unity"]["sync"].pop("tail")
        structural["analyzer_log"].pop("tail")
        self.assertNotIn(self.tmp, json.dumps(structural))
        self.assertEqual(br.integrity_check(out), "ok")
        self.assertNotIn("glpat", json.dumps(result))                                      # the token appears nowhere in the run record

    # ---- editor version selection (author decision 2026-12-20) and protection of the student repository ---------------------------------
    def install(self, *versions):
        hub = os.path.join(self.tmp, "Hub3")
        for v in versions:
            write(os.path.join(hub, v, "Unity"), FAKE_EDITOR)
            os.chmod(os.path.join(hub, v, "Unity"), 0o755)
        self.cfg["unity"] = {"editor_path_template": os.path.join(hub, "{version}", "Unity"), "fallback": "none"}

    def p02_origin(self):
        origin = os.path.join(self.tmp, "origin_p02")
        files = {"Game/ProjectSettings/ProjectVersion.txt": "m_EditorVersion: 6000.3.7f1\nm_EditorVersionWithRevision: 6000.3.7f1 (aaaaaaaaaaaa)\n",
                 "Game/Assets/Game.cs": GAME_CS}
        return origin, make_origin(origin, files)

    def test_newer_patch_of_the_same_family_is_used_and_recorded_end_to_end(self):
        self.install("6000.3.31f1", "6000.3.2f1", "6000.4.1f1")
        origin, sha = self.p02_origin()
        result, _ = self.run_snapshot(origin, sha)
        self.assertEqual(result["status"], "complete", result)
        g = result["generation"]
        u = g["unity"]
        self.assertEqual((u["requested_version"], u["actual_version"], u["version_substituted"]), ("6000.3.7f1", "6000.3.31f1", True))
        self.assertEqual(u["editor_reported_version"], "6000.3.31f1")                       # the Editor that ran says so itself
        self.assertEqual(g["strategy"], "unity_editor_sync")
        self.assertFalse(g["degraded"])
        self.assertEqual(g["fallback"], {"policy": "none", "used": False, "reason": None})
        self.assertTrue(any("substituted" in w for w in u["warnings"]))
        row = br.accounting(self.paths, {**self.cfg, "milestones": [{"key": "M1"}], "projects": [{"label": "P01"}]})[0]
        self.assertEqual((row["unity_requested_version"], row["unity_actual_version"], row["unity_version_substituted"]), ("6000.3.7f1", "6000.3.31f1", True))

    def test_without_a_usable_patch_the_run_fails_and_no_solution_is_synthesised(self):
        self.install("6000.4.1f1", "6000.3.2f1")                                            # another family / older patch only
        origin, sha = self.p02_origin()
        result, _ = self.run_snapshot(origin, sha)
        self.assertEqual(result["status"], "failed")
        self.assertTrue(result["reason"].startswith("unity_editor_not_installed"))
        self.assertIn("never downgraded", result["reason"])
        self.assertFalse(result["generation"]["fallback"]["used"])
        self.assertFalse(os.path.exists(os.path.join(self.paths.run_dir("P01", "M1"), "metrics.json")))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "work", "P01", "Game", "Game.sln")))

    def test_the_student_repository_is_never_modified_and_pushing_from_the_analysis_copy_is_impossible(self):
        self.install("6000.3.31f1")
        origin, sha = self.p02_origin()
        before = (sh("git", "for-each-ref", cwd=origin), sh("git", "status", "--porcelain", "--ignored", cwd=origin))
        result, _ = self.run_snapshot(origin, sha, {"FAKE_UNITY_UPGRADE": "1", "FAKE_UNITY_TOUCH_CS": "1"})
        self.assertEqual(result["status"], "complete", result)
        self.assertEqual((sh("git", "for-each-ref", cwd=origin), sh("git", "status", "--porcelain", "--ignored", cwd=origin)), before)
        work = os.path.join(self.tmp, "work", "P01")
        self.assertEqual(sh("git", "remote", "get-url", "--push", "origin", cwd=work), br.PUSH_DISABLED_URL)
        self.assertEqual(sh("git", "remote", "get-url", "origin", cwd=work), origin)           # fetching still works
        push = subprocess.run(["git", "push", "origin", "HEAD:refs/heads/should-not-exist"], cwd=work, capture_output=True, text=True)
        self.assertNotEqual(push.returncode, 0)
        self.assertEqual(sh("git", "for-each-ref", cwd=origin), before[0])

    def test_changes_made_by_the_editor_in_the_local_copy_are_recorded_and_flagged(self):
        self.install("6000.3.31f1")
        origin, sha = self.p02_origin()
        result, _ = self.run_snapshot(origin, sha, {"FAKE_UNITY_UPGRADE": "1", "FAKE_UNITY_TOUCH_CS": "1"})
        wc = result["generation"]["working_copy"]
        self.assertEqual(sorted(wc["modified_tracked"]), ["Game/Assets/Game.cs", "Game/ProjectSettings/ProjectVersion.txt"])
        self.assertEqual(wc["modified_source_files"], ["Game/Assets/Game.cs"])
        self.assertGreaterEqual(wc["untracked_count"], 2)                                      # the generated solution and project
        self.assertTrue(any("tracked .cs file" in w for w in result["generation"]["warnings"]))
        self.assertEqual(result["generation"]["unity"]["requested_version"], "6000.3.7f1")    # read BEFORE the Editor rewrote ProjectVersion.txt
        row = br.accounting(self.paths, {**self.cfg, "milestones": [{"key": "M1"}], "projects": [{"label": "P01"}]})[0]
        self.assertIn("tracked .cs file", row["warnings"])

    def test_token_is_removed_from_the_batch_process_environment_once_read(self):
        pytest_requests = __import__("importlib").util.find_spec("requests")
        if pytest_requests is None:
            self.skipTest("requests not installed")
        with mock.patch.dict(os.environ, {"GITLAB_TOKEN": "glpat-xyz-123456"}):
            world = br.GitLabWorld({"gitlab": {"url": "http://x/api/v4"}, "output_root": self.tmp}, REPO_ROOT)
            self.assertEqual(world.token, "glpat-xyz-123456")          # kept in memory for the GitLab API and git auth only
            self.assertNotIn("GITLAB_TOKEN", os.environ)               # nothing spawned later (legacy helpers included) can inherit it

    def test_editor_failure_is_recorded_with_category_and_no_analysis_is_attempted(self):
        origin, files = self.unity_origin()
        sha = make_origin(origin, files)
        result, _ = self.run_snapshot(origin, sha, {"FAKE_UNITY_EXIT": "3"})
        self.assertEqual(result["status"], "failed")
        self.assertTrue(result["reason"].startswith("unity_sync_failed"), result["reason"])
        self.assertEqual(result["generation"]["unity"]["sync"]["exit_code"], 3)
        self.assertEqual(result["generation"]["failed_category"], "unity_sync_failed")
        self.assertFalse(os.path.exists(os.path.join(self.paths.run_dir("P01", "M1"), "metrics.json")))

    def test_missing_editor_version_is_recorded_not_silently_substituted(self):
        origin, files = self.unity_origin()
        files["Game/ProjectSettings/ProjectVersion.txt"] = "m_EditorVersion: 2022.3.10f1\n"
        sha = make_origin(origin, files)
        result, _ = self.run_snapshot(origin, sha)
        self.assertEqual(result["status"], "failed")
        self.assertTrue(result["reason"].startswith("unity_editor_not_installed"))
        self.assertIn("2022.3.10f1", result["reason"])

    def test_stale_output_from_an_earlier_milestone_cannot_survive_the_next_checkout(self):
        origin, files = self.unity_origin()
        sha1 = make_origin(origin, files)
        self.run_snapshot(origin, sha1, work_name="shared")
        work = os.path.join(self.tmp, "shared", "P01")
        write(os.path.join(work, "Game", "Library", "ScriptAssemblies", "Assembly-CSharp.dll"), "MZ stale")      # ignored by git
        write(os.path.join(work, "Game", "obj", "stale.dll"), "MZ stale")
        write(os.path.join(work, "Game", "Assets", "Leftover.cs"), "class Leftover {}")                          # untracked
        sh("git", "-C", origin, "commit", "--allow-empty", "-qm", "second")
        sha2 = sh("git", "rev-parse", "HEAD", cwd=origin)
        with mock.patch.dict(os.environ, {"GITLAB_TOKEN": "glpat-integration-test-token"}):
            world = local_world(self.cfg, origin, os.path.join(self.tmp, "shared"))
            repo = world.checkout({"label": "P01", "gitlab_id": 1}, sha2)
        for stale in ("Game/Library", "Game/obj", "Game/Assets/Leftover.cs", "Game/Game.sln", "Game/Assembly-CSharp.csproj"):
            self.assertFalse(os.path.exists(os.path.join(repo, stale)), stale)

    def test_non_unity_repository_keeps_the_dotnet_restore_and_build_path_and_records_it(self):
        origin = os.path.join(self.tmp, "origin_lib")
        sha = make_origin(origin, {"Lib.sln": LIB_SLN, "Lib.csproj": LIB_CSPROJ, "Lib.cs": GAME_CS})
        result, _ = self.run_snapshot(origin, sha)
        self.assertEqual(result["status"], "complete", result)
        g = result["generation"]
        self.assertEqual(g["strategy"], "dotnet_solution")
        self.assertTrue(g["dotnet_build"]["performed"])
        self.assertEqual(g["dotnet_build"]["exit_code"], 0)
        self.assertEqual(g["solution_candidate_count"], 1)
        self.assertTrue(os.path.isfile(os.path.join(self.paths.run_dir("P01", "M1"), "logs", "build.log")))
        self.assertNotIn("unity", g)

    def test_repository_without_any_solution_is_a_categorised_failure(self):
        origin = os.path.join(self.tmp, "origin_none")
        sha = make_origin(origin, {"a.cs": GAME_CS, "b/Lib.csproj": LIB_CSPROJ, "c/Lib.csproj": LIB_CSPROJ})
        result, _ = self.run_snapshot(origin, sha)
        self.assertEqual(result["status"], "failed")
        self.assertTrue(result["reason"].startswith("no_solution"))


if __name__ == "__main__":
    unittest.main()

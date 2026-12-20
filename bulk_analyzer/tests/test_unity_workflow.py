"""Unity Editor workflow, credential scrubbing, legacy config path handling, clean-checkout proof (no Unity, no network)."""
import os
import stat
import subprocess
import tempfile
import textwrap
import unittest

from bulk_analyzer import config_path as cp
from bulk_analyzer import subprocess_env as se
from bulk_analyzer import unity_workflow as uw


def write(path, text="", mode=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    if mode:
        os.chmod(path, mode)
    return path


PROJECT_VERSION = ("m_EditorVersion: 6000.1.15f1\n"
                   "m_EditorVersionWithRevision: 6000.1.15f1 (3d4c4e9d8ac5)\n")


class TempDir(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, ignore_errors=True))


# ---------------------------------------------------------------------------------------------------------------
class CredentialScrubbing(unittest.TestCase):
    def test_credential_like_names_are_removed_and_ordinary_ones_kept(self):
        env, removed = se.sanitized_env({
            "PATH": "/usr/bin", "HOME": "/h", "DOTNET_ROOT": "/d", "GIT_AUTHOR_NAME": "A",       # GIT_AUTHOR_* must survive
            "GITLAB_TOKEN": "glpat-abcdefghij", "CI_JOB_TOKEN": "t", "MY_API_KEY": "k", "DB_PASSWORD": "p",
            "NuGetPackageSourceCredentials_feed": "u", "NUGET_PACKAGES": "/n", "GIT_ASKPASS": "a", "SSH_AUTH_SOCK": "s",
            "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.extraHeader", "GIT_CONFIG_VALUE_0": "Authorization: Basic x"})
        self.assertEqual(sorted(env), ["DOTNET_ROOT", "GIT_AUTHOR_NAME", "HOME", "NUGET_PACKAGES", "PATH"])        # NuGet cache location is not a secret
        self.assertIn("GITLAB_TOKEN", removed)
        self.assertIn("GIT_CONFIG_VALUE_0", removed)         # the git auth header must never reach Unity/MSBuild

    def test_a_secret_value_under_an_innocent_name_is_removed(self):
        env, removed = se.sanitized_env({"PATH": "/p", "WHATEVER": "prefix-glpat-abcdefghij-suffix"}, secret_values=["glpat-abcdefghij"])
        self.assertNotIn("WHATEVER", env)
        self.assertEqual(removed, ["WHATEVER"])

    def test_short_secret_values_do_not_wipe_the_environment(self):
        env, _ = se.sanitized_env({"PATH": "/p", "X": "abc"}, secret_values=["a"])
        self.assertIn("X", env)

    def test_keep_readmits_a_reviewed_name(self):
        env, removed = se.sanitized_env({"UNITY_TOKEN": "t", "PATH": "/p"}, keep=["unity_token"])
        self.assertIn("UNITY_TOKEN", env)
        self.assertEqual(removed, [])

    def test_only_names_are_returned(self):
        _, removed = se.sanitized_env({"GITLAB_TOKEN": "glpat-supersecretvalue"})
        self.assertEqual(removed, ["GITLAB_TOKEN"])


# ---------------------------------------------------------------------------------------------------------------
class LegacyConfigPath(TempDir):
    def test_env_var_absolute(self):
        f = write(os.path.join(self.tmp, "c.yml"), "a: 1")
        self.assertEqual(cp.resolve_config_path({"ANALYZER_CONFIG": f}, cwd="/"), f)

    def test_config_path_variable_is_still_honoured_and_analyzer_config_wins(self):
        a = write(os.path.join(self.tmp, "a.yml"), "")
        b = write(os.path.join(self.tmp, "b.yml"), "")
        self.assertEqual(cp.resolve_config_path({"CONFIG_PATH": b}, cwd="/"), b)
        self.assertEqual(cp.resolve_config_path({"ANALYZER_CONFIG": a, "CONFIG_PATH": b}, cwd="/"), a)

    def test_relative_env_value_is_resolved_against_the_cwd_and_returned_absolute(self):
        write(os.path.join(self.tmp, "sub", "c.yml"), "")
        got = cp.resolve_config_path({"ANALYZER_CONFIG": "sub/c.yml"}, cwd=self.tmp)
        self.assertTrue(os.path.isabs(got))
        self.assertEqual(got, os.path.join(self.tmp, "sub", "c.yml"))

    def test_default_is_config_yml_in_the_cwd(self):
        f = write(os.path.join(self.tmp, "config.yml"), "")
        self.assertEqual(cp.resolve_config_path({}, cwd=self.tmp), f)

    def test_missing_config_lists_every_location_tried(self):
        with self.assertRaises(cp.ConfigNotFound) as ctx:
            cp.resolve_config_path({}, cwd=self.tmp)
        msg = str(ctx.exception)
        self.assertIn(os.path.join(self.tmp, "config.yml"), msg)
        self.assertIn("config.example.yml", msg)

    def test_env_var_pointing_nowhere_is_an_explicit_error_not_a_silent_default(self):
        write(os.path.join(self.tmp, "config.yml"), "")
        with self.assertRaises(cp.ConfigNotFound) as ctx:
            cp.resolve_config_path({"ANALYZER_CONFIG": "nope.yml"}, cwd=self.tmp)
        self.assertIn("nope.yml", str(ctx.exception))

    def test_relative_tool_paths_resolve_against_the_config_file_when_not_found_from_the_cwd(self):
        cfgdir = os.path.join(self.tmp, "repo", "bulk_analyzer")
        os.makedirs(os.path.join(self.tmp, "repo", "CodeMetricsAnalyzer"))
        os.makedirs(cfgdir)
        elsewhere = os.path.join(self.tmp, "elsewhere")
        os.makedirs(elsewhere)
        conf = {"analyzer": {"solution_dir": "../CodeMetricsAnalyzer", "project_dir": "does/not/exist", "msbuild_dir": "C:/MSBuild"}}
        notes = cp.resolve_config_relative_paths(conf, os.path.join(cfgdir, "config.yml"), cwd=elsewhere)
        self.assertEqual(conf["analyzer"]["solution_dir"], os.path.join(self.tmp, "repo", "CodeMetricsAnalyzer"))
        self.assertEqual(conf["analyzer"]["project_dir"], "does/not/exist")             # unresolvable: untouched but reported
        self.assertTrue(any("project_dir" in n for n in notes))
        self.assertEqual(conf["analyzer"]["msbuild_dir"], "C:/MSBuild")               # absolute (drive letters on Windows are not touched on Linux either)

    def test_cwd_relative_value_that_exists_keeps_its_previous_meaning(self):
        os.makedirs(os.path.join(self.tmp, "cwd", "tools"))
        os.makedirs(os.path.join(self.tmp, "cfg", "tools"))
        conf = {"analyzer": {"project_dir": "tools"}}
        cp.resolve_config_relative_paths(conf, os.path.join(self.tmp, "cfg", "config.yml"), cwd=os.path.join(self.tmp, "cwd"))
        self.assertEqual(conf["analyzer"]["project_dir"], os.path.join(self.tmp, "cwd", "tools"))

    def test_clone_dir_and_other_sections_are_never_rewritten(self):
        conf = {"project": {"clone_dir": "./repos"}, "analyzer": {}}
        cp.resolve_config_relative_paths(conf, "/x/config.yml", cwd="/")
        self.assertEqual(conf["project"]["clone_dir"], "./repos")


# ---------------------------------------------------------------------------------------------------------------
class Detection(TempDir):
    def test_shallowest_project_first_and_cache_dirs_ignored(self):
        write(os.path.join(self.tmp, "Game", "ProjectSettings", "ProjectVersion.txt"), PROJECT_VERSION)
        write(os.path.join(self.tmp, "Game", "Library", "PackageCache", "x", "ProjectSettings", "ProjectVersion.txt"), PROJECT_VERSION)
        write(os.path.join(self.tmp, "Deep", "er", "ProjectSettings", "ProjectVersion.txt"), PROJECT_VERSION)
        roots = uw.find_unity_project_roots(self.tmp)
        self.assertEqual(roots, [os.path.join(self.tmp, "Game"), os.path.join(self.tmp, "Deep", "er")])

    def test_version_and_revision_are_parsed(self):
        write(os.path.join(self.tmp, "ProjectSettings", "ProjectVersion.txt"), PROJECT_VERSION)
        self.assertEqual(uw.parse_project_version(self.tmp), {"version": "6000.1.15f1", "revision": "3d4c4e9d8ac5"})

    def test_version_without_revision_and_with_bom(self):
        p = os.path.join(self.tmp, "ProjectSettings", "ProjectVersion.txt")
        os.makedirs(os.path.dirname(p))
        with open(p, "wb") as fh:
            fh.write(b"\xef\xbb\xbfm_EditorVersion: 2022.3.10f1\r\n")
        self.assertEqual(uw.parse_project_version(self.tmp), {"version": "2022.3.10f1", "revision": None})

    def test_unreadable_version_is_a_categorised_failure(self):
        write(os.path.join(self.tmp, "ProjectSettings", "ProjectVersion.txt"), "garbage")
        with self.assertRaises(uw.UnityFailure) as ctx:
            uw.parse_project_version(self.tmp)
        self.assertEqual(ctx.exception.category, "unity_version_unreadable")


class EditorResolution(TempDir):
    def test_exact_version_from_template(self):
        exe = write(os.path.join(self.tmp, "Hub", "6000.1.15f1", "Unity"), "")
        cfg = {"editor_path_template": os.path.join(self.tmp, "Hub", "{version}", "Unity")}
        r = uw.resolve_editor("6000.1.15f1", cfg)
        self.assertEqual((r.path, r.source), (exe, "editor_path_template"))

    def test_explicit_mapping_wins_over_template(self):
        exe = write(os.path.join(self.tmp, "custom", "Unity"), "")
        r = uw.resolve_editor("1.0f1", {"editors": {"1.0f1": exe}, "editor_path_template": "/nope/{version}"})
        self.assertEqual((r.path, r.source), (exe, "editors"))

    def test_explicit_mapping_to_a_missing_file_is_unresolved_not_a_fallback_to_the_template(self):
        write(os.path.join(self.tmp, "Hub", "1.0f1", "Unity"), "")
        r = uw.resolve_editor("1.0f1", {"editors": {"1.0f1": os.path.join(self.tmp, "gone")},
                                        "editor_path_template": os.path.join(self.tmp, "Hub", "{version}", "Unity")})
        self.assertIsNone(r.path)

    def test_default_hub_locations_per_platform_are_scanned_not_probed(self):
        listed = []

        def listdir(path):
            listed.append(path.replace("\\", "/"))
            return ["6000.1.15f1", "readme.txt"]
        found = uw.installed_editors({}, isfile=lambda p: True, system="Windows", listdir=listdir)
        self.assertTrue(listed[0].endswith("Unity/Hub/Editor"))
        self.assertEqual(list(found), ["6000.1.15f1"])                      # non-version entries are ignored
        self.assertTrue(found["6000.1.15f1"][0].replace("\\", "/").endswith("Unity/Hub/Editor/6000.1.15f1/Editor/Unity.exe"))
        self.assertEqual(found["6000.1.15f1"][1], "default_template")


class EditorSelectionPolicy(TempDir):
    """Author decision 2026-12-20: exact if installed, else the closest NEWER stable patch of the SAME major.minor family; never a downgrade,
    never another family, never a pre-release."""
    POLICY = "newer_patch_same_family"

    def select(self, requested, installed, policy=POLICY):
        return uw.select_editor_version(requested, installed, policy)[0]

    def test_exact_is_preferred_even_when_newer_patches_are_installed(self):
        self.assertEqual(self.select("6000.3.7f1", ["6000.3.31f1", "6000.3.7f1", "6000.3.12f1"]), "6000.3.7f1")

    def test_the_closest_newer_stable_patch_is_chosen(self):
        self.assertEqual(self.select("6000.3.7f1", ["6000.3.31f1", "6000.3.12f1", "6000.3.9f1"]), "6000.3.9f1")
        self.assertEqual(self.select("6000.3.7f1", ["6000.3.31f1"]), "6000.3.31f1")                  # the author's P02 situation

    def test_ordering_is_numeric_not_lexicographic(self):
        self.assertEqual(self.select("6000.3.7f1", ["6000.3.31f1", "6000.3.10f1"]), "6000.3.10f1")  # '10' < '31' but '10' < '7' as strings

    def test_never_downgrades(self):
        version, reason = uw.select_editor_version("6000.3.7f1", ["6000.3.2f1", "6000.3.6f1"], self.POLICY)
        self.assertIsNone(version)
        self.assertIn("never downgraded", reason)
        self.assertIn("6000.3.6f1", reason)

    def test_never_crosses_version_families(self):
        for other in ("6000.4.1f1", "6000.2.20f1", "6000.0.60f1", "2022.3.60f1", "6001.3.9f1"):
            self.assertIsNone(self.select("6000.3.7f1", [other]), other)

    def test_pre_release_and_hotfix_builds_are_never_substituted_in(self):
        self.assertIsNone(self.select("6000.3.7f1", ["6000.3.9b1", "6000.3.10a2", "6000.3.11p1", "6000.3.12c1"]))
        self.assertEqual(self.select("6000.3.7f1", ["6000.3.9b1", "6000.3.12f1"]), "6000.3.12f1")

    def test_a_non_final_requested_version_only_matches_exactly(self):
        self.assertIsNone(self.select("6000.3.0b5", ["6000.3.9f1"]))
        self.assertEqual(self.select("6000.3.0b5", ["6000.3.0b5"]), "6000.3.0b5")

    def test_an_unparseable_requested_version_only_matches_exactly(self):
        self.assertIsNone(self.select("2019.x", ["2019.4.1f1"]))
        self.assertEqual(self.select("weird", ["weird"]), "weird")

    def test_exact_policy_never_substitutes(self):
        version, reason = uw.select_editor_version("6000.3.7f1", ["6000.3.31f1"], "exact")
        self.assertIsNone(version)
        self.assertIn("exact", reason)

    def test_a_newer_build_of_the_same_patch_counts_as_newer(self):
        self.assertEqual(self.select("6000.3.7f1", ["6000.3.7f2"]), "6000.3.7f2")

    def test_resolution_reports_requested_actual_reason_and_family_evidence(self):
        for v in ("6000.3.31f1", "6000.3.2f1", "6000.4.1f1"):
            write(os.path.join(self.tmp, "Hub", v, "Unity"), "")
        write(os.path.join(self.tmp, "Hub", "6000.3.40f1", "NotTheEditor"), "")          # directory without the binary: not installed
        os.makedirs(os.path.join(self.tmp, "Hub", "6000.3.31f1.bak"))                    # not a version directory
        r = uw.resolve_editor("6000.3.7f1", {"editor_path_template": os.path.join(self.tmp, "Hub", "{version}", "Unity")})
        self.assertEqual((r.version, r.actual_version, r.substituted), ("6000.3.7f1", "6000.3.31f1", True))
        self.assertEqual(r.path, os.path.join(self.tmp, "Hub", "6000.3.31f1", "Unity"))
        self.assertEqual(r.installed_in_family, ["6000.3.2f1", "6000.3.31f1"])
        self.assertIn("closest newer stable patch", r.reason)

    def test_explicit_editors_take_part_in_the_selection(self):
        exe = write(os.path.join(self.tmp, "custom", "Unity"), "")
        r = uw.resolve_editor("6000.3.7f1", {"editors": {"6000.3.31f1": exe}, "editor_path_template": os.path.join(self.tmp, "none", "{version}")})
        self.assertEqual((r.actual_version, r.source, r.substituted), ("6000.3.31f1", "editors", True))

    def test_unresolved_resolution_has_no_path_and_a_reason(self):
        write(os.path.join(self.tmp, "Hub", "6000.4.1f1", "Unity"), "")
        r = uw.resolve_editor("6000.3.7f1", {"editor_path_template": os.path.join(self.tmp, "Hub", "{version}", "Unity")})
        self.assertIsNone(r.path)
        self.assertIsNone(r.actual_version)
        self.assertIn("other families are never used", r.reason)

    def test_invalid_policy_is_rejected(self):
        with self.assertRaises(uw.UnityFailure) as ctx:
            uw.resolve_editor("6000.3.7f1", {"version_policy": "closest"})
        self.assertEqual(ctx.exception.category, "unity_config_invalid")


# ---------------------------------------------------------------------------------------------------------------
class SyncCommand(TempDir):
    def test_every_path_in_the_command_is_absolute(self):
        old = os.getcwd()
        os.chdir(self.tmp)
        self.addCleanup(os.chdir, old)
        cmd = uw.build_sync_command("rel/Unity", "rel/proj", "rel/logs/u.log")
        self.assertTrue(all(os.path.isabs(cmd[i]) for i in (0, cmd.index("-projectPath") + 1, cmd.index("-logFile") + 1)))
        self.assertEqual(cmd[cmd.index("-executeMethod") + 1], "UnityEditor.SyncVS.SyncSolution")
        for flag in ("-batchmode", "-quit"):
            self.assertIn(flag, cmd)

    def test_flag_sequence_is_exactly_the_manually_validated_invocation(self):
        cmd = uw.build_sync_command("/u/Unity", "/p/Game", "/l/u.log")
        self.assertEqual(cmd[1:], ["-batchmode", "-nographics", "-projectPath", os.path.abspath("/p/Game"),
                                   "-executeMethod", "UnityEditor.SyncVS.SyncSolution", "-logFile", os.path.abspath("/l/u.log"), "-quit"])

    def test_extra_args_are_appended_after_the_validated_flags(self):
        cmd = uw.build_sync_command("/u", "/p", "/l", ["-accept-apiupdate"])
        self.assertEqual(cmd[-2:], ["-quit", "-accept-apiupdate"])


class GeneratedFiles(TempDir):
    def test_snapshot_lists_only_root_level_solution_and_project_files_with_hashes(self):
        write(os.path.join(self.tmp, "Game.sln"), "a")
        write(os.path.join(self.tmp, "Assets", "Plugins", "Keep.csproj"), "b")
        write(os.path.join(self.tmp, "readme.md"), "c")
        snap = uw.snapshot_root_generated(self.tmp)
        self.assertEqual(list(snap), ["Game.sln"])
        self.assertEqual(len(snap["Game.sln"]), 64)

    def test_opt_in_removal_deletes_only_root_level_solution_and_project_files(self):
        write(os.path.join(self.tmp, "Game.sln"), "")
        write(os.path.join(self.tmp, "Assembly-CSharp.csproj"), "")
        write(os.path.join(self.tmp, "Assets", "Plugins", "Keep.csproj"), "")
        write(os.path.join(self.tmp, "readme.md"), "")
        self.assertEqual(uw.remove_tracked_generated_files(self.tmp), ["Assembly-CSharp.csproj", "Game.sln"])
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "Assets", "Plugins", "Keep.csproj")))
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "readme.md")))


class Solutions(TempDir):
    def test_sln_projects_are_listed_without_solution_folders(self):
        write(os.path.join(self.tmp, "G.sln"), textwrap.dedent('''\
            Project("{FAE04EC0-301F-11D3-BF4B-00C04F79EFBC}") = "Assembly-CSharp", "Assembly-CSharp.csproj", "{1}"
            EndProject
            Project("{2150E333-8FDC-42A3-9474-1A3956D46DE8}") = "Folder", "Folder", "{2}"
            EndProject
            Project("{FAE04EC0-301F-11D3-BF4B-00C04F79EFBC}") = "Game.Core", "Sub\\Game.Core.csproj", "{3}"
            EndProject'''))
        got = uw.solution_projects(os.path.join(self.tmp, "G.sln"))
        self.assertEqual(got, [os.path.join(self.tmp, "Assembly-CSharp.csproj"), os.path.join(self.tmp, "Sub", "Game.Core.csproj")])

    def test_slnx_projects(self):
        write(os.path.join(self.tmp, "G.slnx"), '<Solution><Project Path="A.csproj" /><Folder Name="/x/"><Project Path="B/B.csproj" /></Folder></Solution>')
        self.assertEqual([os.path.basename(p) for p in uw.solution_projects(os.path.join(self.tmp, "G.slnx"))], ["A.csproj", "B.csproj"])

    def test_deterministic_order_shallow_first_and_sln_before_slnx(self):
        for rel in ("z/Deep.sln", "B.slnx", "A.sln", "Library/Hidden.sln"):
            write(os.path.join(self.tmp, rel), "")
        got = [os.path.relpath(p, self.tmp) for p in uw.find_solutions(self.tmp)]
        self.assertEqual(got, ["A.sln", "B.slnx", os.path.join("z", "Deep.sln")])


# ---------------------------------------------------------------------------------------------------------------
def git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True).stdout


def make_repo(path):
    os.makedirs(path)
    git(path, "init", "-q")
    git(path, "config", "user.email", "t@example.org")
    git(path, "config", "user.name", "t")
    write(os.path.join(path, ".gitignore"), "Library/\nobj/\nbin/\n")
    write(os.path.join(path, "a.cs"), "class A{}")
    git(path, "add", "-A")
    git(path, "commit", "-qm", "c1")
    return git(path, "rev-parse", "HEAD").strip()


@unittest.skipUnless(subprocess.run(["git", "--version"], capture_output=True).returncode == 0, "git required")
class CleanCheckout(TempDir):
    def run_git(self, repo):
        return lambda args: git(repo, *args)

    def test_clean_tree_at_the_expected_commit_passes(self):
        repo = os.path.join(self.tmp, "r")
        sha = make_repo(repo)
        self.assertEqual(uw.verify_clean_checkout(repo, sha, self.run_git(repo)), {"head": sha, "clean": True})

    def test_stale_ignored_dll_is_detected(self):                      # exactly the pilot's failure: a DLL left behind by an earlier build
        repo = os.path.join(self.tmp, "r")
        sha = make_repo(repo)
        write(os.path.join(repo, "Library", "ScriptAssemblies", "Assembly-CSharp.dll"), "MZ")
        with self.assertRaises(uw.UnityFailure) as ctx:
            uw.verify_clean_checkout(repo, sha, self.run_git(repo))
        self.assertEqual(ctx.exception.category, "checkout_not_clean")

    def test_untracked_and_modified_files_are_detected(self):
        repo = os.path.join(self.tmp, "r")
        sha = make_repo(repo)
        write(os.path.join(repo, "a.cs"), "class A{int x;}")
        with self.assertRaises(uw.UnityFailure):
            uw.verify_clean_checkout(repo, sha, self.run_git(repo))

    def test_wrong_commit_is_detected(self):
        repo = os.path.join(self.tmp, "r")
        make_repo(repo)
        with self.assertRaises(uw.UnityFailure) as ctx:
            uw.verify_clean_checkout(repo, "0" * 40, self.run_git(repo))
        self.assertEqual(ctx.exception.category, "checkout_wrong_commit")


# ---------------------------------------------------------------------------------------------------------------
class FakeEditor:
    """Stands in for subprocess.run of the Unity Editor: records the call and (optionally) generates the solution like SyncSolution."""

    def __init__(self, exit_code=0, generate=True, missing_project=False, timeout=False, reported=None):
        self.exit_code, self.generate, self.missing_project, self.timeout, self.reported = exit_code, generate, missing_project, timeout, reported
        self.calls = []

    def __call__(self, command, **kw):
        self.calls.append((command, kw))
        if self.timeout:
            raise subprocess.TimeoutExpired(command, kw["timeout"])
        root = command[command.index("-projectPath") + 1]
        header = f"Unity Editor version:    {self.reported} (abcdef123456)\n" if self.reported else ""
        write(command[command.index("-logFile") + 1], header + "Unity batchmode log\nExiting batchmode successfully now!\n")
        if self.generate and self.exit_code == 0:
            name = os.path.basename(root)
            write(os.path.join(root, "Assembly-CSharp.csproj"), "<Project/>")
            refs = ['Project("{FAE04EC0-301F-11D3-BF4B-00C04F79EFBC}") = "Assembly-CSharp", "Assembly-CSharp.csproj", "{1}"',
                    'Project("{FAE04EC0-301F-11D3-BF4B-00C04F79EFBC}") = "Other", "Other.csproj", "{2}"']
            write(os.path.join(root, "Other.csproj"), "<Project/>") if not self.missing_project else None
            write(os.path.join(root, name + ".sln"), "\n".join(refs))
        return subprocess.CompletedProcess(command, self.exit_code)


class PrepareUnity(TempDir):
    def setUp(self):
        super().setUp()
        self.repo = os.path.join(self.tmp, "repo")
        self.root = os.path.join(self.repo, "Game")
        write(os.path.join(self.root, "ProjectSettings", "ProjectVersion.txt"), PROJECT_VERSION)
        self.editor = write(os.path.join(self.tmp, "Hub", "6000.1.15f1", "Unity"), "")
        self.cfg = {"editors": {"6000.1.15f1": self.editor}}
        self.out = os.path.join(self.tmp, "out")
        self.env = {"PATH": "/p"}

    def prepare(self, runner, cfg=None, synthetic=None):
        return uw.prepare_unity_solution(self.repo, self.root, cfg or self.cfg, self.out, self.env, runner=runner, synthetic_generator=synthetic)

    def test_success_records_version_strategy_exit_code_log_and_skips_the_dotnet_build(self):
        fake = FakeEditor()
        out = self.prepare(fake)
        g = out.generation
        self.assertEqual(out.solution, os.path.join(self.root, "Game.sln"))
        self.assertEqual(g["strategy"], "unity_editor_sync")
        self.assertFalse(g["degraded"])
        self.assertFalse(g["dotnet_build"]["performed"])
        self.assertEqual(g["unity"]["version"], "6000.1.15f1")
        self.assertEqual(g["unity"]["revision"], "3d4c4e9d8ac5")
        self.assertEqual(g["unity"]["sync"]["exit_code"], 0)
        self.assertEqual(g["unity"]["solution_projects"], 2)
        self.assertEqual(g["unity"]["project_root"], "Game")
        self.assertEqual(g["fallback"], {"policy": "none", "used": False, "reason": None})
        self.assertTrue(os.path.isfile(os.path.join(self.out, "logs", "unity_sync.log")))
        self.assertEqual(len(g["unity"]["sync"]["sha256"]), 64)
        self.assertIn("Exiting batchmode", g["unity"]["sync"]["tail"])

    def test_editor_is_called_with_absolute_paths_the_scrubbed_env_and_the_project_as_cwd(self):
        fake = FakeEditor()
        self.prepare(fake)
        command, kw = fake.calls[0]
        self.assertTrue(os.path.isabs(command[command.index("-projectPath") + 1]))
        self.assertEqual(kw["env"], self.env)                      # exactly the (already scrubbed) environment, not os.environ
        self.assertEqual(kw["cwd"], os.path.abspath(self.root))

    SLN_REFS = ('Project("{FAE04EC0-301F-11D3-BF4B-00C04F79EFBC}") = "Assembly-CSharp", "Assembly-CSharp.csproj", "{1}"\n'
                'Project("{FAE04EC0-301F-11D3-BF4B-00C04F79EFBC}") = "Other", "Other.csproj", "{2}"')

    def test_default_keeps_committed_solution_and_project_files_and_records_them(self):
        # the manually validated workflow did not remove version-controlled files; a root-level csproj must not be silently dropped
        write(os.path.join(self.root, "Game.sln"), 'Project("{X}") = "Old", "Old.csproj", "{1}"')
        write(os.path.join(self.root, "Old.csproj"), "<Project/>")
        write(os.path.join(self.root, "Student.Tools.csproj"), "<Project/>")
        seen = {}

        def runner(command, **kw):
            seen["present_when_editor_ran"] = sorted(f for f in os.listdir(self.root) if f.endswith((".sln", ".csproj")))
            return FakeEditor()(command, **kw)
        out = self.prepare(runner)
        u = out.generation["unity"]
        self.assertEqual(seen["present_when_editor_ran"], ["Game.sln", "Old.csproj", "Student.Tools.csproj"])
        self.assertEqual(u["removed_generated_files"], [])
        self.assertEqual(u["committed_generated_files"], ["Game.sln", "Old.csproj", "Student.Tools.csproj"])
        self.assertEqual(u["rewritten_by_editor"], ["Game.sln"])
        self.assertEqual(u["created_by_editor"], ["Assembly-CSharp.csproj", "Other.csproj"])
        self.assertTrue(os.path.exists(os.path.join(self.root, "Student.Tools.csproj")))
        self.assertEqual(u["warnings"], [])

    def test_opt_in_removal_makes_the_solution_provably_editor_generated(self):
        write(os.path.join(self.root, "Game.sln"), 'Project("{X}") = "Old", "Old.csproj", "{1}"')
        write(os.path.join(self.root, "Old.csproj"), "<Project/>")
        seen = {}

        def runner(command, **kw):
            seen["present_when_editor_ran"] = [f for f in os.listdir(self.root) if f.endswith((".sln", ".csproj"))]
            return FakeEditor()(command, **kw)
        out = self.prepare(runner, cfg={**self.cfg, "remove_committed_generated_files": True})
        self.assertEqual(seen["present_when_editor_ran"], [])
        self.assertEqual(sorted(out.generation["unity"]["removed_generated_files"]), ["Game.sln", "Old.csproj"])
        self.assertEqual(out.generation["unity"]["committed_generated_files"], ["Game.sln", "Old.csproj"])

    def test_a_committed_solution_the_editor_did_not_touch_is_accepted_but_flagged(self):
        write(os.path.join(self.root, "Game.sln"), self.SLN_REFS)
        write(os.path.join(self.root, "Assembly-CSharp.csproj"), "<Project/>")
        write(os.path.join(self.root, "Other.csproj"), "<Project/>")
        out = self.prepare(FakeEditor(generate=False))
        u = out.generation["unity"]
        self.assertEqual(u["rewritten_by_editor"], [])
        self.assertEqual(len(u["warnings"]), 1)
        self.assertIn("cannot distinguish regeneration", u["warnings"][0])

    def test_a_committed_solution_that_references_missing_projects_still_fails(self):
        write(os.path.join(self.root, "Game.sln"), self.SLN_REFS)           # its projects are not committed and the Editor did nothing
        with self.assertRaises(uw.UnityFailure) as ctx:
            self.prepare(FakeEditor(generate=False))
        self.assertEqual(ctx.exception.category, "unity_sync_incomplete")

    def test_the_solution_named_like_the_project_folder_wins_over_other_committed_solutions(self):
        write(os.path.join(self.root, "Aaa.sln"), 'Project("{X}") = "Old", "Old.csproj", "{1}"')   # first by name, stale, incomplete
        out = self.prepare(FakeEditor())
        self.assertEqual(os.path.basename(out.solution), "Game.sln")
        self.assertIn("2 solutions", out.generation["unity"]["warnings"][0])
        self.assertIn("named like the project folder", out.generation["unity"]["warnings"][0])

    def test_unity_project_at_the_repository_root_is_recorded_portably(self):
        repo = os.path.join(self.tmp, "rootrepo")
        write(os.path.join(repo, "ProjectSettings", "ProjectVersion.txt"), PROJECT_VERSION)
        out = uw.prepare_unity_solution(repo, repo, self.cfg, self.out, self.env, runner=FakeEditor())
        command = out.generation["unity"]["sync"]["command"]
        self.assertEqual(command[command.index("-projectPath") + 1], "<repo>/.")
        self.assertEqual(out.generation["unity"]["project_root"], ".")

    def test_nonzero_exit_without_fallback_fails_with_the_partial_record(self):
        with self.assertRaises(uw.UnityFailure) as ctx:
            self.prepare(FakeEditor(exit_code=1))
        self.assertEqual(ctx.exception.category, "unity_sync_failed")
        self.assertEqual(ctx.exception.generation["unity"]["sync"]["exit_code"], 1)
        self.assertFalse(ctx.exception.generation["fallback"]["used"])

    def test_missing_editor_version_fails_and_names_the_version(self):
        with self.assertRaises(uw.UnityFailure) as ctx:
            self.prepare(FakeEditor(), cfg={"editors": {}, "editor_path_template": os.path.join(self.tmp, "none", "{version}")})
        self.assertEqual(ctx.exception.category, "unity_editor_not_installed")
        self.assertIn("6000.1.15f1", ctx.exception.message)

    def hub(self, *versions):
        for v in versions:
            write(os.path.join(self.tmp, "Hub2", v, "Unity"), "")
        return {"editor_path_template": os.path.join(self.tmp, "Hub2", "{version}", "Unity")}

    def test_exact_version_is_recorded_as_not_substituted(self):
        g = self.prepare(FakeEditor(reported="6000.1.15f1")).generation["unity"]
        self.assertEqual((g["requested_version"], g["actual_version"], g["version_substituted"]), ("6000.1.15f1", "6000.1.15f1", False))
        self.assertEqual(g["editor_reported_version"], "6000.1.15f1")
        self.assertEqual(g["warnings"], [])

    def test_patch_substitution_is_recorded_and_runs_the_substituted_editor_without_enabling_the_fallback(self):
        fake = FakeEditor(reported="6000.1.31f1")
        called = []
        out = self.prepare(fake, cfg=self.hub("6000.1.31f1", "6000.1.2f1", "6000.2.1f1"), synthetic=lambda r: called.append(r))
        g = out.generation
        u = g["unity"]
        self.assertEqual((u["requested_version"], u["actual_version"], u["version_substituted"]), ("6000.1.15f1", "6000.1.31f1", True))
        self.assertEqual(u["version"], "6000.1.15f1")                                     # the project's own request stays what ProjectVersion.txt says
        self.assertIn("closest newer stable patch", u["version_selection_reason"])
        self.assertEqual(u["version_policy"], "newer_patch_same_family")
        self.assertEqual(u["installed_in_requested_family"], ["6000.1.2f1", "6000.1.31f1"])
        self.assertTrue(any("substituted" in w and "6000.1.15f1" in w and "6000.1.31f1" in w for w in u["warnings"]))
        self.assertEqual(os.path.dirname(fake.calls[0][0][0]), os.path.join(self.tmp, "Hub2", "6000.1.31f1"))
        self.assertEqual(g["strategy"], "unity_editor_sync")
        self.assertEqual(g["fallback"], {"policy": "none", "used": False, "reason": None})
        self.assertFalse(g["degraded"])
        self.assertEqual(called, [])

    def test_no_usable_patch_fails_and_never_enables_the_synthetic_generator(self):
        called = []
        for installed in (("6000.2.9f1", "6000.1.2f1"), ()):                              # other family + older patch only / nothing
            with self.assertRaises(uw.UnityFailure) as ctx:
                self.prepare(FakeEditor(), cfg=self.hub(*installed), synthetic=lambda r: called.append(r))
            self.assertEqual(ctx.exception.category, "unity_editor_not_installed")
            u = ctx.exception.generation["unity"]
            self.assertEqual((u["requested_version"], u["actual_version"], u["version_substituted"]), ("6000.1.15f1", None, False))
            self.assertFalse(ctx.exception.generation["fallback"]["used"])
        self.assertEqual(called, [])

    def test_exact_policy_refuses_a_newer_patch(self):
        with self.assertRaises(uw.UnityFailure) as ctx:
            self.prepare(FakeEditor(), cfg={**self.hub("6000.1.31f1"), "version_policy": "exact"})
        self.assertEqual(ctx.exception.category, "unity_editor_not_installed")

    def test_substitution_with_fallback_synthetic_still_prefers_the_editor_and_is_not_degraded(self):
        out = self.prepare(FakeEditor(), cfg={**self.hub("6000.1.31f1"), "fallback": "synthetic"}, synthetic=lambda r: self.fail("must not be used"))
        self.assertEqual(out.generation["strategy"], "unity_editor_sync")
        self.assertFalse(out.generation["degraded"])

    def test_a_mismatch_between_the_editors_own_version_report_and_the_selection_is_flagged(self):
        u = self.prepare(FakeEditor(reported="6000.1.99f1")).generation["unity"]
        self.assertTrue(any("reports version 6000.1.99f1" in w for w in u["warnings"]))

    def test_timeout_is_recorded(self):
        with self.assertRaises(uw.UnityFailure) as ctx:
            self.prepare(FakeEditor(timeout=True))
        self.assertEqual(ctx.exception.category, "unity_sync_timeout")
        self.assertTrue(ctx.exception.generation["unity"]["sync"]["timed_out"])

    def test_exit_zero_without_a_solution_is_not_success(self):
        with self.assertRaises(uw.UnityFailure) as ctx:
            self.prepare(FakeEditor(generate=False))
        self.assertEqual(ctx.exception.category, "unity_sync_no_solution")

    def test_solution_referencing_missing_projects_is_not_success(self):
        with self.assertRaises(uw.UnityFailure) as ctx:
            self.prepare(FakeEditor(missing_project=True))
        self.assertEqual(ctx.exception.category, "unity_sync_incomplete")
        self.assertEqual(ctx.exception.generation["unity"]["missing_project_count"], 1)

    def test_synthetic_fallback_is_explicit_degraded_and_keeps_the_reason(self):
        synthetic = os.path.join(self.root, "Synthetic.sln")          # written by the generator when it runs (root-level files are cleared before the sync)
        out = self.prepare(FakeEditor(exit_code=3), cfg={**self.cfg, "fallback": "synthetic"}, synthetic=lambda root: write(synthetic, ""))
        g = out.generation
        self.assertEqual(g["strategy"], "unity_synthetic_fallback")
        self.assertTrue(g["degraded"])
        self.assertTrue(g["fallback"]["used"])
        self.assertIn("unity_sync_failed", g["fallback"]["reason"])
        self.assertEqual(g["unity"]["sync"]["exit_code"], 3)                    # the failed Editor attempt stays in the record
        self.assertEqual(out.solution, synthetic)

    def test_successful_editor_sync_never_uses_the_fallback_even_if_configured(self):
        called = []
        out = self.prepare(FakeEditor(), cfg={**self.cfg, "fallback": "synthetic"}, synthetic=lambda r: called.append(r))
        self.assertEqual(out.generation["strategy"], "unity_editor_sync")
        self.assertEqual(called, [])

    def test_fallback_that_produces_nothing_fails(self):
        with self.assertRaises(uw.UnityFailure) as ctx:
            self.prepare(FakeEditor(exit_code=1), cfg={**self.cfg, "fallback": "synthetic"}, synthetic=lambda r: None)
        self.assertEqual(ctx.exception.category, "unity_fallback_failed")

    def test_invalid_fallback_policy_is_rejected(self):
        with self.assertRaises(uw.UnityFailure) as ctx:
            self.prepare(FakeEditor(), cfg={**self.cfg, "fallback": "sometimes"})
        self.assertEqual(ctx.exception.category, "unity_config_invalid")


if __name__ == "__main__":
    unittest.main()

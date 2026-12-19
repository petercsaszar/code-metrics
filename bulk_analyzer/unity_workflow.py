"""
unity_workflow.py

Editor-based solution generation for Unity snapshots (validated manually on a pilot project, Unity 6000.1.15f1):

  1. clean checkout of the exact commit (no stale ``Library``/``obj``/``bin`` output; see ``verify_clean_checkout``);
  2. Unity Editor of the version in ProjectSettings/ProjectVersion.txt, batch mode, ABSOLUTE project path,
     ``-executeMethod UnityEditor.SyncVS.SyncSolution``;
  3. exit code 0 AND a solution whose projects exist  ->  analyse that solution;
  4. NO additional ``dotnet build`` of the generated solution (the Editor already produced the projects; building them only
     creates stale output and failed on the pilot).

Why not the legacy path: ``analyzer.find_solution_file`` silently fell back to a pure-Python solution generator whenever the
editor sync was not requested/failed, and that synthetic solution produced hundreds of compilation errors on the pilot project.
Here a fallback is NEVER silent: it is only used when ``unity.fallback: synthetic`` is configured, and then it is recorded as
``generation.strategy = "unity_synthetic_fallback"`` with ``degraded = true`` and the reason.

Import-safe (stdlib only); every external effect goes through injectable callables so the logic is unit-testable without Unity.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import os
import platform
import re
import subprocess
import threading
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Callable, Optional

SYNC_METHOD = "UnityEditor.SyncVS.SyncSolution"
EXCLUDED_DIRS = {".git", "Library", "Temp", "Logs", "obj", "bin", "node_modules", "UserSettings"}
SOLUTION_EXTENSIONS = (".sln", ".slnx")
GENERATED_AT_ROOT = (".sln", ".slnx", ".csproj")

# Default Unity Hub install locations; only used when neither `editors` nor `editor_path_template` is configured.
DEFAULT_TEMPLATES = {
    "Windows": "C:/Program Files/Unity/Hub/Editor/{version}/Editor/Unity.exe",
    "Darwin": "/Applications/Unity/Hub/Editor/{version}/Unity.app/Contents/MacOS/Unity",
    "Linux": "~/Unity/Hub/Editor/{version}/Editor/Unity",
}

_VERSION_RE = re.compile(r"^\s*m_EditorVersion:\s*(\S+)\s*$", re.MULTILINE)
_REVISION_RE = re.compile(r"^\s*m_EditorVersionWithRevision:\s*(\S+)(?:\s*\(([0-9a-fA-F]+)\))?", re.MULTILINE)


class UnityFailure(Exception):
    """A categorised, recorded failure (never swallowed). ``category`` becomes the run's failure reason prefix."""

    def __init__(self, category: str, message: str, generation: Optional[dict] = None):
        super().__init__(f"{category}: {message}")
        self.category, self.message, self.generation = category, message, generation or {}


# --------------------------------------------------------------------------------------------------------------------
# detection and version
# --------------------------------------------------------------------------------------------------------------------

def find_unity_project_roots(repo_path: str) -> list[str]:
    """All directories containing ProjectSettings/ProjectVersion.txt, shallowest first (then alphabetical)."""
    roots = []
    for root, dirs, files in os.walk(repo_path):
        dirs[:] = sorted(d for d in dirs if d not in EXCLUDED_DIRS)
        if os.path.basename(root) == "ProjectSettings" and "ProjectVersion.txt" in files:
            roots.append(os.path.dirname(root))
    roots.sort(key=lambda p: (p.count(os.sep), p))
    return roots


def parse_project_version(unity_root: str) -> dict:
    path = os.path.join(unity_root, "ProjectSettings", "ProjectVersion.txt")
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as fh:
            text = fh.read()
    except OSError as exc:
        raise UnityFailure("unity_version_unreadable", f"{type(exc).__name__} reading ProjectVersion.txt") from exc
    match = _VERSION_RE.search(text)
    if not match:
        raise UnityFailure("unity_version_unreadable", "no m_EditorVersion entry in ProjectVersion.txt")
    revision = _REVISION_RE.search(text)
    return {"version": match.group(1), "revision": revision.group(2) if revision and revision.group(2) else None}


# --------------------------------------------------------------------------------------------------------------------
# editor resolution (exact version only - a nearby version is a different compiler/API and must not be substituted)
# --------------------------------------------------------------------------------------------------------------------

@dataclass
class EditorResolution:
    version: str
    path: Optional[str]
    source: str                      # editors | editor_path_template | default_template | unresolved
    tried: list[str] = field(default_factory=list)


def resolve_editor(version: str, unity_cfg: dict, isfile: Callable[[str], bool] = os.path.isfile,
                   system: Optional[str] = None) -> EditorResolution:
    tried: list[str] = []
    explicit = (unity_cfg.get("editors") or {}).get(version)
    if explicit:
        explicit = os.path.abspath(os.path.expanduser(str(explicit)))
        tried.append(explicit)
        return EditorResolution(version, explicit if isfile(explicit) else None, "editors" if isfile(explicit) else "unresolved", tried)
    template, source = unity_cfg.get("editor_path_template"), "editor_path_template"
    if not template:
        template, source = DEFAULT_TEMPLATES.get(system or platform.system()), "default_template"
    if template:
        candidate = os.path.abspath(os.path.expanduser(template.replace("{version}", version)))
        tried.append(candidate)
        if isfile(candidate):
            return EditorResolution(version, candidate, source, tried)
    return EditorResolution(version, None, "unresolved", tried)


# --------------------------------------------------------------------------------------------------------------------
# checkout hygiene
# --------------------------------------------------------------------------------------------------------------------

def verify_clean_checkout(repo_path: str, expected_sha: str, git: Callable[[list[str]], str]) -> dict:
    """Prove the working tree is exactly ``expected_sha`` with no untracked/ignored leftovers (stale DLLs, Library, obj, bin).

    Raises UnityFailure('checkout_not_clean') otherwise. ``git`` runs ``git -C repo <args>`` and returns stdout.
    """
    head = git(["rev-parse", "HEAD"]).strip()
    if not head.startswith(expected_sha[:12]) and head != expected_sha:
        raise UnityFailure("checkout_wrong_commit", f"HEAD {head[:12]} != expected {expected_sha[:12]}")
    leftovers = [line for line in git(["status", "--porcelain", "--ignored", "--untracked-files=all"]).splitlines() if line.strip()]
    if leftovers:
        raise UnityFailure("checkout_not_clean", f"{len(leftovers)} modified/untracked/ignored paths remain after git clean (e.g. {leftovers[0][:80]})")
    return {"head": head, "clean": True}


def _sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def snapshot_root_generated(unity_root: str) -> dict:
    """{file name: sha256} of the ``*.sln/*.slnx/*.csproj`` files sitting DIRECTLY in the Unity project root (where the Editor writes them)."""
    return {name: _sha256_file(os.path.join(unity_root, name)) for name in sorted(os.listdir(unity_root))
            if name.lower().endswith(GENERATED_AT_ROOT) and os.path.isfile(os.path.join(unity_root, name))}


def remove_tracked_generated_files(unity_root: str) -> list[str]:
    """OPT-IN (``unity.remove_committed_generated_files: true``; default OFF = the validated manual workflow, which kept them).

    Deletes the root-level solution/project files from the working copy (never from the repository) so that a solution existing after the
    sync is proof of Editor generation. Off by default because a root-level ``*.csproj`` could in principle be student-authored; instead the
    default records which committed files existed and whether the Editor rewrote them (``committed_generated_files``).
    """
    removed = []
    for name in sorted(snapshot_root_generated(unity_root)):
        os.remove(os.path.join(unity_root, name))
        removed.append(name)
    return removed


# --------------------------------------------------------------------------------------------------------------------
# solution discovery / verification
# --------------------------------------------------------------------------------------------------------------------

_SLN_PROJECT = re.compile(r'^Project\("\{[^}]+\}"\)\s*=\s*"[^"]*",\s*"([^"]+)"', re.MULTILINE)


def solution_projects(solution_path: str) -> list[str]:
    """Absolute paths of the project files a .sln/.slnx references (solution folders excluded)."""
    base = os.path.dirname(solution_path)
    with open(solution_path, encoding="utf-8-sig", errors="replace") as fh:
        text = fh.read()
    if solution_path.lower().endswith(".slnx"):
        try:
            refs = [e.attrib["Path"] for e in ET.fromstring(text).iter("Project") if "Path" in e.attrib]
        except ET.ParseError:
            refs = []
    else:
        refs = [m.group(1) for m in _SLN_PROJECT.finditer(text)]
    return [os.path.normpath(os.path.join(base, r.replace("\\", os.sep))) for r in refs if r.lower().endswith((".csproj", ".vbproj", ".fsproj"))]


def find_solutions(directory: str, recursive: bool = True) -> list[str]:
    """Solution files, shallowest first, .sln before .slnx at equal depth, then alphabetical (deterministic)."""
    found = []
    for root, dirs, files in os.walk(directory):
        dirs[:] = sorted(d for d in dirs if d not in EXCLUDED_DIRS)
        found += [os.path.join(root, f) for f in sorted(files) if f.lower().endswith(SOLUTION_EXTENSIONS)]
        if not recursive:
            break
    found.sort(key=lambda p: (p.count(os.sep), p.lower().endswith(".slnx"), p))
    return found


# --------------------------------------------------------------------------------------------------------------------
# the Editor run
# --------------------------------------------------------------------------------------------------------------------

def build_sync_command(editor: str, unity_root: str, log_file: str, extra_args: list[str] = ()) -> list[str]:
    # every path is absolute: Unity resolves a relative -projectPath/-logFile against ITS OWN working directory, which broke the pilot
    # exactly the manually validated invocation (author, 2026-12): -batchmode -nographics -projectPath <abs> -executeMethod <m> -logFile <abs> -quit
    return [os.path.abspath(editor), "-batchmode", "-nographics",
            "-projectPath", os.path.abspath(unity_root),
            "-executeMethod", SYNC_METHOD,
            "-logFile", os.path.abspath(log_file), "-quit", *extra_args]


def file_info(path: str) -> dict:
    if not os.path.isfile(path):
        return {"bytes": 0, "sha256": None, "tail": ""}
    digest, size = hashlib.sha256(), 0
    with open(path, "rb") as fh:
        while chunk := fh.read(1 << 20):
            digest.update(chunk)
            size += len(chunk)
        fh.seek(max(0, size - 3000))
        tail = fh.read().decode("utf-8", errors="replace")
    return {"bytes": size, "sha256": digest.hexdigest(), "tail": tail[-2000:]}


def run_editor_sync(editor: str, unity_root: str, log_file: str, env: dict, timeout: int, extra_args: list[str] = (),
                    runner: Callable = subprocess.run, lock: Optional[threading.Semaphore] = None) -> dict:
    os.makedirs(os.path.dirname(os.path.abspath(log_file)), exist_ok=True)
    command = build_sync_command(editor, unity_root, log_file, extra_args)
    started = dt.datetime.now(dt.timezone.utc)
    timed_out, exit_code = False, None
    if lock:
        lock.acquire()
    try:
        done = runner(command, cwd=os.path.abspath(unity_root), env=env, timeout=timeout, check=False,
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        exit_code = done.returncode
    except subprocess.TimeoutExpired:
        timed_out = True
    except OSError as exc:
        return {"command": _redact_command(command), "exit_code": None, "error": f"{type(exc).__name__}: {exc}"[:300],
                "timed_out": False, "duration_s": 0.0, "log": log_file, **file_info(log_file)}
    finally:
        if lock:
            lock.release()
    return {"command": _redact_command(command), "exit_code": exit_code, "timed_out": timed_out,
            "duration_s": round((dt.datetime.now(dt.timezone.utc) - started).total_seconds(), 1),
            "log": log_file, **file_info(log_file)}


def _redact_command(command: list[str]) -> list[str]:
    return list(command)          # no secret ever enters a Unity command line (credentials are not passed on); kept as a hook for tests


def portable_sync_record(sync: dict, repo_path: str, out_dir: str) -> dict:
    """The recorded sync result without machine-specific absolute paths (user names, drive letters): paths become relative to the
    repository / run directory, the Editor executable becomes its file name. The real command line is what was executed; this is the record."""
    repo_path, out_dir = os.path.abspath(repo_path), os.path.abspath(out_dir)
    def inside(path, root):                                                # Windows: case-insensitive; the root itself counts as inside
        path, root = os.path.normcase(os.path.abspath(path)), os.path.normcase(root)
        return path == root or path.startswith(root + os.sep)
    command = list(sync.get("command") or [])
    shown = []
    for i, part in enumerate(command):
        if i == 0:
            shown.append(os.path.basename(part))
        elif os.path.isabs(part) and inside(part, repo_path):
            shown.append("<repo>/" + os.path.relpath(part, repo_path).replace(os.sep, "/"))
        elif os.path.isabs(part) and inside(part, out_dir):
            shown.append("<run>/" + os.path.relpath(part, out_dir).replace(os.sep, "/"))
        else:
            shown.append(part)
    record = dict(sync, command=shown)
    if sync.get("log"):
        record["log"] = os.path.relpath(sync["log"], out_dir).replace(os.sep, "/")
    return record


# --------------------------------------------------------------------------------------------------------------------
# orchestration
# --------------------------------------------------------------------------------------------------------------------

@dataclass
class UnityOutcome:
    solution: str
    generation: dict


def prepare_unity_solution(repo_path: str, unity_root: str, unity_cfg: dict, out_dir: str, env: dict,
                           runner: Callable = subprocess.run, lock: Optional[threading.Semaphore] = None,
                           isfile: Callable[[str], bool] = os.path.isfile, synthetic_generator: Optional[Callable[[str], Optional[str]]] = None
                           ) -> UnityOutcome:
    """Generate the solution with the Editor; raise UnityFailure (carrying the partial record) unless a configured fallback applies."""
    policy = unity_cfg.get("fallback", "none")
    if policy not in ("none", "synthetic"):
        raise UnityFailure("unity_config_invalid", f"unity.fallback must be 'none' or 'synthetic', got {policy!r}")
    version = parse_project_version(unity_root)
    gen_unity = {"project_root": os.path.relpath(unity_root, repo_path) or ".", "version": version["version"], "revision": version["revision"]}
    generation = {"strategy": "unity_editor_sync", "degraded": False, "unity": gen_unity,
                  "fallback": {"policy": policy, "used": False, "reason": None},
                  "dotnet_build": {"performed": False, "skipped_reason": "solution generated by the Unity Editor; building it is redundant and leaves stale output"}}

    def fall_back(category: str, message: str) -> UnityOutcome:
        generation["unity"]["failure"] = f"{category}: {message}"
        if policy != "synthetic":
            raise UnityFailure(category, message, generation)
        if synthetic_generator is None:
            raise UnityFailure("unity_fallback_unavailable", f"{category}: {message}; synthetic generator not available", generation)
        solution = synthetic_generator(unity_root)
        if not solution or not os.path.isfile(solution):
            raise UnityFailure("unity_fallback_failed", f"{category}: {message}; synthetic generator produced no solution", generation)
        generation.update(strategy="unity_synthetic_fallback", degraded=True,
                          fallback={"policy": policy, "used": True, "reason": f"{category}: {message}"},
                          dotnet_build={"performed": None, "skipped_reason": None})        # the caller builds (restore) a synthetic solution
        return UnityOutcome(solution, generation)

    editor = resolve_editor(version["version"], unity_cfg, isfile)
    gen_unity.update(editor_found=editor.path is not None, editor_source=editor.source, editor_candidates_tried=len(editor.tried))
    if editor.path is None:
        return fall_back("unity_editor_not_installed", f"Unity {version['version']} not found (exact version required; tried {len(editor.tried)} location(s))")

    before = snapshot_root_generated(unity_root)
    gen_unity["removed_generated_files"] = remove_tracked_generated_files(unity_root) if unity_cfg.get("remove_committed_generated_files") else []
    gen_unity["committed_generated_files"] = sorted(before)           # present in the commit (kept unless the opt-in removal is enabled)
    sync = run_editor_sync(editor.path, unity_root, os.path.join(out_dir, "logs", "unity_sync.log"), env,
                           int(unity_cfg.get("timeout_seconds", 1800)), list(unity_cfg.get("extra_args") or []), runner, lock)
    gen_unity["sync"] = portable_sync_record(sync, repo_path, out_dir)
    if sync.get("timed_out"):
        return fall_back("unity_sync_timeout", f"Editor did not finish within {unity_cfg.get('timeout_seconds', 1800)} s")
    if sync.get("exit_code") != 0:
        return fall_back("unity_sync_failed", f"Editor exit code {sync.get('exit_code')}" + (f" ({sync['error']})" if sync.get("error") else ""))

    after = snapshot_root_generated(unity_root)
    gen_unity["rewritten_by_editor"] = sorted(n for n in before if n in after and after[n] != before[n])
    gen_unity["created_by_editor"] = sorted(n for n in after if n not in before)
    gen_unity["deleted_by_editor"] = sorted(n for n in before if n not in after)
    candidates = find_solutions(unity_root, recursive=False)
    gen_unity["solution_candidates"] = [os.path.relpath(c, repo_path) for c in candidates]
    if not candidates:
        return fall_back("unity_sync_no_solution", "exit code 0 but no .sln/.slnx was generated in the project root")
    # SyncSolution writes "<project folder name>.sln"; prefer that over any other solution committed next to it (stale or hand-made)
    preferred = [c for c in candidates if os.path.splitext(os.path.basename(c))[0] == os.path.basename(os.path.abspath(unity_root))]
    solution = (preferred or candidates)[0]
    name = os.path.basename(solution)
    warnings = []
    if len(candidates) > 1:
        warnings.append(f"{len(candidates)} solutions in the Unity project root; analysed {name}" + (" (named like the project folder)" if preferred else " (first by name)"))
    if name in before and name not in gen_unity["rewritten_by_editor"]:
        warnings.append(f"{name} was committed and not rewritten by the Editor: cannot distinguish regeneration from the committed file")
    gen_unity["warnings"] = warnings
    projects = solution_projects(solution)
    missing = [os.path.relpath(p, repo_path) for p in projects if not os.path.isfile(p)]
    gen_unity.update(solution_projects=len(projects), missing_projects=missing[:20], missing_project_count=len(missing))
    if not projects or missing:
        return fall_back("unity_sync_incomplete", f"{len(projects)} project(s) referenced, {len(missing)} missing on disk")
    return UnityOutcome(solution, generation)

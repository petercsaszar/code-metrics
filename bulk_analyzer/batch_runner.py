"""
batch_runner.py

Reproducible, resumable batch execution of the analyzer over (project x milestone) snapshots.

    python -m bulk_analyzer.batch_runner candidates --config experiment.yml --group <id>   # which projects have all milestones? (ids only)
    python -m bulk_analyzer.batch_runner plan   --config experiment.yml     # resolve snapshots + write manifest; clones/builds NOTHING
    python -m bulk_analyzer.batch_runner run    --config experiment.yml [--workers N] [--only P01,P02] [--retry-failed]
    python -m bulk_analyzer.batch_runner report --config experiment.yml     # accounting of every attempted/missing snapshot

Output layout (raw results are never rewritten by derived steps):
    <output_root>/<experiment_id>/
        manifest.json                      immutable description of the experiment (analyzer/python commits, SDK, config hash, selection rules)
        selection/<project>.json           resolved snapshots with the full decision trail (reused on resume => same commits)
        raw/<project>/<milestone>/         metrics.json, diagnostics.xml, run.json (run.json is written LAST: its presence = finished)
        private/id_map.json                project label -> GitLab project id (NOT for publication)
        derived/                           offline calibration tables, accounting, figures

Resume semantics: a run is finished iff raw/<project>/<milestone>/run.json exists. Finished runs with status complete/partial
are never repeated; "failed" runs are retried only with --retry-failed (each attempt is counted). Interrupted runs have no run.json
and are repeated from scratch. Identical commits across milestones of one project are analysed once and copied (reused_from).
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
from dataclasses import dataclass
from typing import Callable, Protocol

SCHEMA = "1.0"
FINISHED_OK = ("complete", "partial")


# --------------------------------------------------------------------------------------------------------------------
# small utilities
# --------------------------------------------------------------------------------------------------------------------

def now_utc() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def write_json_atomic(path: str, data) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, sort_keys=True)
    os.replace(tmp, path)


def read_json(path: str):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_config(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    if path.endswith(".json"):
        cfg = json.loads(text)
    else:
        import yaml
        cfg = yaml.safe_load(text)
    cfg["_text_sha256"] = sha256_text(text)
    for key in ("experiment_id", "projects", "milestones", "timezone", "output_root"):
        if key not in cfg:
            raise SystemExit(f"experiment config lacks '{key}'")
    labels = [p["label"] for p in cfg["projects"]]
    if len(labels) != len(set(labels)):
        raise SystemExit("project labels must be unique")
    return cfg


@dataclass
class Paths:
    root: str

    @property
    def manifest(self): return os.path.join(self.root, "manifest.json")
    def selection(self, label): return os.path.join(self.root, "selection", f"{label}.json")
    def run_dir(self, label, ms): return os.path.join(self.root, "raw", label, ms)
    def run_json(self, label, ms): return os.path.join(self.run_dir(label, ms), "run.json")
    @property
    def id_map(self): return os.path.join(self.root, "private", "id_map.json")
    @property
    def derived(self): return os.path.join(self.root, "derived")


# --------------------------------------------------------------------------------------------------------------------
# environment capture (manifest)
# --------------------------------------------------------------------------------------------------------------------

def _cmd(args: list[str], cwd: str | None = None) -> str:
    try:
        return subprocess.run(args, capture_output=True, text=True, check=False, cwd=cwd, timeout=60).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "unavailable"


def capture_environment(repo_root: str, analyzer_config_path: str | None) -> dict:
    head = _cmd(["git", "rev-parse", "HEAD"], repo_root)
    dirty = bool(_cmd(["git", "status", "--porcelain", "--untracked-files=no"], repo_root))
    return {
        "analyzer_repository_commit": head,        # the analyzer and the Python pipeline live in one repository
        "python_pipeline_commit": head,
        "working_tree_dirty": dirty,               # a dirty tree means the commit does not fully describe the code that ran
        "dotnet_sdk": _cmd(["dotnet", "--version"]),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "docker_image": os.environ.get("IMAGE_DIGEST") or os.environ.get("DOCKER_IMAGE_ID") or None,
        "analyzer_config_file_sha256": (hashlib.sha256(open(analyzer_config_path, "rb").read()).hexdigest()
                                        if analyzer_config_path and os.path.exists(analyzer_config_path) else None),
    }


def build_manifest(cfg: dict, env: dict) -> dict:
    return {
        "schema": SCHEMA,
        "experiment_id": cfg["experiment_id"],
        "created_utc": now_utc(),
        "environment": env,
        "experiment_config_sha256": cfg["_text_sha256"],
        "dataset_selection": {"projects": [{"label": p["label"], "group": p.get("group"), "framework": p.get("framework")}
                                           for p in cfg["projects"]],
                              "criteria": cfg.get("selection_criteria", "")},
        "milestone_rules": {"timezone": cfg["timezone"], "milestones": cfg["milestones"],
                            "rule": "last commit on the default branch at or before the end of the milestone due date (local time zone)"},
        "analyzer_cli": cfg.get("analyzer", {}),
    }


IMMUTABLE_KEYS = ("experiment_config_sha256", "dataset_selection", "milestone_rules")


def ensure_manifest(paths: Paths, manifest: dict, allow_change: bool = False) -> dict:
    """Create the manifest, or verify that a resumed run belongs to the same experiment."""
    if os.path.exists(paths.manifest):
        existing = read_json(paths.manifest)
        changed = [k for k in IMMUTABLE_KEYS if existing.get(k) != manifest.get(k)]
        if changed and not allow_change:
            raise SystemExit(f"refusing to resume: the experiment configuration changed ({', '.join(changed)}). "
                             "Use a new experiment_id, or --allow-manifest-change if the change is intentional.")
        env_changed = [k for k in ("analyzer_repository_commit", "dotnet_sdk", "working_tree_dirty")
                       if existing["environment"].get(k) != manifest["environment"].get(k)]
        if env_changed:
            existing.setdefault("environment_changes_on_resume", []).append(
                {"at_utc": now_utc(), "changed": {k: manifest["environment"].get(k) for k in env_changed}})
            write_json_atomic(paths.manifest, existing)
        return existing
    write_json_atomic(paths.manifest, manifest)
    return manifest


# --------------------------------------------------------------------------------------------------------------------
# the injectable "world": GitLab + git + analyzer
# --------------------------------------------------------------------------------------------------------------------

class World(Protocol):
    def select(self, project: dict, milestones: list[dict], timezone: str) -> list[dict]: ...
    def checkout(self, project: dict, commit_sha: str) -> str: ...                      # returns repo path
    def analyze(self, repo_path: str, out_dir: str, cfg: dict) -> tuple[int, str]: ...  # (exit code, log tail)


# --------------------------------------------------------------------------------------------------------------------
# core
# --------------------------------------------------------------------------------------------------------------------

def resolve_selection(paths: Paths, cfg: dict, world: World, projects: list[dict], refresh: bool = False) -> dict[str, list[dict]]:
    """Resolved snapshots per project label; persisted so that a resumed experiment analyses exactly the same commits."""
    out: dict[str, list[dict]] = {}
    id_map = read_json(paths.id_map) if os.path.exists(paths.id_map) else {}
    for project in projects:
        label = project["label"]
        path = paths.selection(label)
        if os.path.exists(path) and not refresh:
            out[label] = read_json(path)
            continue
        out[label] = world.select(project, cfg["milestones"], cfg["timezone"])
        write_json_atomic(path, out[label])
        id_map[label] = project["gitlab_id"]
    write_json_atomic(paths.id_map, id_map)
    return out


def run_one(paths: Paths, cfg: dict, world: World, project: dict, snapshot: dict, siblings: dict[str, str],
            retry_failed: bool) -> dict:
    """Analyse one (project, milestone). ``siblings`` maps commit sha -> milestone key already finished for this project."""
    label, ms = project["label"], snapshot["milestone_key"]
    run_json = paths.run_json(label, ms)
    previous = read_json(run_json) if os.path.exists(run_json) else None
    if previous and (previous["status"] in FINISHED_OK or previous["status"] == "not_selected" or not retry_failed):
        return {**previous, "action": "skipped_already_finished"}

    attempt = (previous["attempt"] + 1) if previous else 1
    record = {"schema": SCHEMA, "experiment_id": cfg["experiment_id"], "project": label, "milestone": ms,
              "attempt": attempt, "started_utc": now_utc(), "snapshot": snapshot}

    if snapshot["status"] != "selected":
        record.update(status="not_selected", reason=snapshot["status"], finished_utc=now_utc())
        write_json_atomic(run_json, record)
        return {**record, "action": "recorded_not_selected"}

    out_dir = paths.run_dir(label, ms)
    sha = snapshot["commit_sha"]
    started = dt.datetime.now(dt.timezone.utc)

    donor = siblings.get(sha)
    if donor and os.path.exists(os.path.join(paths.run_dir(label, donor), "metrics.json")):
        for name in ("metrics.json", "diagnostics.xml"):
            src = os.path.join(paths.run_dir(label, donor), name)
            if os.path.exists(src):
                os.makedirs(out_dir, exist_ok=True)
                shutil.copy2(src, os.path.join(out_dir, name))
        record.update(reused_from=donor, exit_code=0, log_tail="")
    else:
        try:
            repo = world.checkout(project, sha)
            code, tail = world.analyze(repo, out_dir, cfg)
            record.update(exit_code=code, log_tail=tail[-2000:])
        except Exception as exc:  # noqa: BLE001 - every failure must be recorded, never swallowed
            record.update(exit_code=None, log_tail="", error=f"{type(exc).__name__}: {str(exc)[:300]}")

    metrics_path = os.path.join(out_dir, "metrics.json")
    status, reason = "failed", record.get("error") or "no metrics export produced"
    if os.path.exists(metrics_path):
        try:
            exported = read_json(metrics_path)
            status = exported["status"]                       # complete | partial | failed (set by the analyzer)
            reason = exported.get("failure") or ""
            record["analyzer_version"] = exported.get("analyzer_version")
            record["configuration_sha256"] = exported.get("configuration_sha256")
            record["metrics_summary"] = {"projects": [{"name": p["name"], "status": p["status"],
                                                      "compile_errors": (p.get("compilation") or {}).get("errors"),
                                                      "summary": p.get("summary")} for p in exported["projects"]]}
        except (OSError, ValueError, KeyError) as exc:
            status, reason = "failed", f"unreadable metrics export: {exc}"
    record.update(status=status, reason=reason, finished_utc=now_utc(),
                  duration_s=round((dt.datetime.now(dt.timezone.utc) - started).total_seconds(), 1))
    write_json_atomic(run_json, record)                       # LAST: marks the run as finished
    return {**record, "action": "analysed" if "reused_from" not in record else "reused"}


def run_project(paths: Paths, cfg: dict, world: World, project: dict, snapshots: list[dict], retry_failed: bool) -> list[dict]:
    siblings: dict[str, str] = {}
    results = []
    for snap in snapshots:
        result = run_one(paths, cfg, world, project, snap, siblings, retry_failed)
        results.append(result)
        if snap["status"] == "selected" and result.get("status") in FINISHED_OK:
            siblings.setdefault(snap["commit_sha"], snap["milestone_key"])
    return results


def integrity_check(run_dir: str) -> str:
    """'ok' | 'mismatch: ...' | 'n/a': metrics.json (threshold-independent) must reproduce exactly the diagnostics.xml violations."""
    metrics, xml = os.path.join(run_dir, "metrics.json"), os.path.join(run_dir, "diagnostics.xml")
    if not (os.path.exists(metrics) and os.path.exists(xml)):
        return "n/a"
    try:
        from bulk_analyzer.diagnostic_parsing import parse_xml_output
        from bulk_analyzer.metrics_export import load_export, verify_against_diagnostics
        problems = verify_against_diagnostics(load_export(metrics), parse_xml_output(xml))
    except Exception as exc:  # noqa: BLE001
        return f"error: {type(exc).__name__}"
    return "ok" if not problems else "mismatch: " + "; ".join(problems[:3])


def accounting(paths: Paths, cfg: dict) -> list[dict]:
    """One row per configured (project, milestone) - nothing silently missing."""
    rows = []
    for project in cfg["projects"]:
        for ms in cfg["milestones"]:
            rj = paths.run_json(project["label"], ms["key"])
            if os.path.exists(rj):
                r = read_json(rj)
                rows.append({"project": project["label"], "milestone": ms["key"], "framework": project.get("framework", ""),
                             "status": r["status"], "reason": r.get("reason", ""), "attempt": r.get("attempt", 1),
                             "commit": (r.get("snapshot") or {}).get("commit_sha", ""), "reused_from": r.get("reused_from", ""),
                             "integrity": integrity_check(paths.run_dir(project["label"], ms["key"])),
                             "warnings": "; ".join((r.get("snapshot") or {}).get("warnings", []))})
            else:
                rows.append({"project": project["label"], "milestone": ms["key"], "framework": project.get("framework", ""),
                             "status": "not_run", "reason": "", "attempt": 0, "commit": "", "reused_from": "", "integrity": "n/a", "warnings": ""})
    return rows


# --------------------------------------------------------------------------------------------------------------------
# real world: GitLab + git + analyzer CLI
# --------------------------------------------------------------------------------------------------------------------

def find_single_project(repo_path: str) -> str | None:
    """Fallback for repositories without a .sln/.slnx: the one and only .csproj (ambiguous or none -> None)."""
    found = []
    for root, dirs, files in os.walk(repo_path):
        dirs[:] = [d for d in dirs if d not in (".git", "obj", "bin", "node_modules", "Library")]
        found += [os.path.join(root, f) for f in files if f.endswith(".csproj")]
    return found[0] if len(found) == 1 else None


class GitLabWorld:
    """Real implementation. Token only from the GITLAB_TOKEN environment variable; never written to disk or put on a command line."""

    def __init__(self, cfg: dict, repo_root: str):
        import requests  # lazy: tests never touch the network
        self._requests = requests
        self.api = cfg["gitlab"]["url"].rstrip("/")        # e.g. https://gitlab.example.edu/api/v4
        self.token = os.environ.get("GITLAB_TOKEN")
        if not self.token:
            raise SystemExit("GITLAB_TOKEN environment variable is not set")
        self.work_root = cfg.get("work_dir", os.path.join(cfg["output_root"], "work"))
        self.repo_root = repo_root
        self.cfg = cfg

    def _get(self, path: str, params: dict):
        r = self._requests.get(self.api + path, headers={"PRIVATE-TOKEN": self.token}, params=params, timeout=60)
        r.raise_for_status()
        return r.json(), dict(r.headers)

    def select(self, project: dict, milestones: list[dict], timezone: str) -> list[dict]:
        from bulk_analyzer.snapshot_selection import select_snapshots
        return [s.as_dict() for s in select_snapshots(self._get, project["gitlab_id"], milestones, timezone)]

    def candidates(self, group_id: str | int, milestones: list[dict], timezone: str) -> list[dict]:
        """Pilot helper: every non-archived project of a group (incl. subgroups) with its C# share and the milestone resolution status.
        Prints GitLab ids only (no names/paths) so the console output contains no student-identifying text."""
        from bulk_analyzer.snapshot_selection import paginate, select_snapshots
        rows = []
        for project in paginate(self._get, f"/groups/{group_id}/projects", {"include_subgroups": "true", "archived": "false"}):
            pid = project["id"]
            try:
                languages, _ = self._get(f"/projects/{pid}/languages", {})
                snaps = select_snapshots(self._get, pid, milestones, timezone)
                row = {"gitlab_id": pid, "default_branch": project.get("default_branch") or "-",
                       "csharp_percent": round(float(languages.get("C#", 0.0)), 1)}
                row.update({s.milestone_key: s.status for s in snaps})
                row["distinct_commits"] = len({s.commit_sha for s in snaps if s.status == "selected"})
            except Exception as exc:  # noqa: BLE001
                row = {"gitlab_id": pid, "error": f"{type(exc).__name__}"}
            rows.append(row)
        return rows

    def _git_env(self) -> dict:
        import base64
        basic = base64.b64encode(f"oauth2:{self.token}".encode()).decode()
        env = dict(os.environ)
        env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="http.extraHeader",
                   GIT_CONFIG_VALUE_0=f"Authorization: Basic {basic}", GIT_TERMINAL_PROMPT="0")
        return env

    def checkout(self, project: dict, commit_sha: str) -> str:
        info, _ = self._get(f"/projects/{project['gitlab_id']}", {})
        path = os.path.join(self.work_root, project["label"])
        env = self._git_env()
        if not os.path.isdir(os.path.join(path, ".git")):
            os.makedirs(self.work_root, exist_ok=True)
            subprocess.run(["git", "clone", "--quiet", info["http_url_to_repo"], path], check=True, env=env, timeout=1800)
        subprocess.run(["git", "-C", path, "fetch", "--quiet", "origin", commit_sha], check=False, env=env, timeout=1800)
        subprocess.run(["git", "-C", path, "checkout", "--quiet", "--force", "--detach", commit_sha], check=True, env=env)
        subprocess.run(["git", "-C", path, "clean", "-fdxq"], check=True, env=env)          # no stale build output between snapshots
        return path

    def analyze(self, repo_path: str, out_dir: str, cfg: dict) -> tuple[int, str]:
        """Build with the existing pipeline helpers, then run the analyzer CLI with the structured export enabled."""
        from bulk_analyzer.analyzer import find_solution_file, build_solution   # needs config.yml (existing workflow)
        os.makedirs(out_dir, exist_ok=True)
        solution = find_solution_file(repo_path) or find_single_project(repo_path)
        if not solution:
            return 4, "no solution file and not exactly one project file (coverage gap: recorded as failed, not skipped)"
        try:
            build_solution(repo_path, solution, cfg.get("custom_build_command"))
        except subprocess.CalledProcessError as exc:       # historic behaviour: analyse anyway; compile health is recorded in the export
            build_note = f"build failed ({exc.returncode}); analysing anyway\n"
        else:
            build_note = ""
        cli = cfg.get("analyzer", {})
        command = (["dotnet", cli["dll"]] if cli.get("dll") else ["dotnet", "run", "-c", "Release", "--no-launch-profile", "--project", cli["project"], "--"])
        command += ["analyze", solution, "--output", os.path.join(out_dir, "diagnostics.xml"),
                    "--metrics-output", os.path.join(out_dir, "metrics.json")]
        if cli.get("config"):
            command += ["--config", cli["config"]]
        if cli.get("msbuild_path"):
            command += ["--msbuild-path", cli["msbuild_path"]]
        done = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=cfg.get("timeout_seconds", 3600))
        return done.returncode, build_note + (done.stdout + done.stderr)


# --------------------------------------------------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------------------------------------------------

def _paths(cfg: dict) -> Paths:
    return Paths(os.path.join(cfg["output_root"], cfg["experiment_id"]))


def _select_projects(cfg: dict, only: str | None) -> list[dict]:
    if not only:
        return cfg["projects"]
    wanted = set(only.split(","))
    return [p for p in cfg["projects"] if p["label"] in wanted]


def main(argv: list[str] | None = None, world_factory: Callable[[dict, str], World] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("command", choices=["candidates", "plan", "run", "report"])
    ap.add_argument("--group", help="candidates: GitLab group id to list")
    ap.add_argument("--config", required=True)
    ap.add_argument("--only", help="comma-separated project labels")
    ap.add_argument("--workers", type=int, default=1, help="projects analysed in parallel (default 1)")
    ap.add_argument("--retry-failed", action="store_true")
    ap.add_argument("--refresh-selection", action="store_true", help="re-resolve the commits (changes the dataset!)")
    ap.add_argument("--allow-manifest-change", action="store_true")
    args = ap.parse_args(argv)

    cfg = load_config(args.config)
    paths = _paths(cfg)
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    if args.command == "report":
        rows = accounting(paths, cfg)
        import csv
        os.makedirs(paths.derived, exist_ok=True)
        with open(os.path.join(paths.derived, "accounting.csv"), "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
        from collections import Counter
        print(dict(Counter(r["status"] for r in rows)))
        return 0

    if args.command == "candidates":
        if not args.group:
            raise SystemExit("candidates needs --group <gitlab group id>")
        world = (world_factory or (lambda c, r: GitLabWorld(c, r)))(cfg, repo_root)
        for row in world.candidates(args.group, cfg["milestones"], cfg["timezone"]):
            print("  ".join(f"{k}={v}" for k, v in row.items()))
        return 0

    manifest = build_manifest(cfg, capture_environment(repo_root, (cfg.get("analyzer") or {}).get("config")))
    ensure_manifest(paths, manifest, args.allow_manifest_change)
    world = (world_factory or (lambda c, r: GitLabWorld(c, r)))(cfg, repo_root)
    projects = _select_projects(cfg, args.only)
    selection = resolve_selection(paths, cfg, world, projects, args.refresh_selection)

    if args.command == "plan":
        for p in projects:
            for s in selection[p["label"]]:
                print(f"{p['label']} {s['milestone_key']}: {s['status']:<20} {s.get('milestone_title') or '-':<28} "
                      f"due {s.get('due_date') or '-'}  commit {(s.get('commit_sha') or '-')[:10]}  {'; '.join(s.get('warnings', []))}")
        return 0

    def work(project):
        return run_project(paths, cfg, world, project, selection[project["label"]], args.retry_failed)

    failures = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        for project, results in zip(projects, pool.map(work, projects)):
            for r in results:
                print(f"{project['label']} {r['milestone']}: {r['status']} ({r['action']})")
                failures += r["status"] == "failed"
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())

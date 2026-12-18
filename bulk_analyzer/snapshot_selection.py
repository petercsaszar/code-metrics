"""
snapshot_selection.py

Deterministic, auditable selection of the repository snapshot (commit) that represents each implementation milestone.
Import-safe (standard library only; the HTTP layer is injected so the logic is unit-testable without GitLab).

Differences from the legacy ``milestone_commit_finder.py`` (which is left untouched for reproducibility of earlier results):
  * milestones are matched with an explicit regular expression per milestone key (no fuzzy matching: ``partial_ratio``
    scores "Prototype I" as 100 against "Prototype II"); an ambiguous or missing match is REPORTED, never guessed;
  * the deadline is the END of the due date in the configured time zone (the legacy code queried commits up to
    00:00 of the due date, which excluded every commit made on the deadline day itself);
  * the commit is searched on the project's default branch, explicitly (``ref_name``), and the branch is recorded;
  * all list endpoints are paginated;
  * every decision (title, due date, UTC cut-off, commit, commit date, warnings) is returned for the audit trail.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field, asdict
from typing import Callable
from zoneinfo import ZoneInfo

# get(path, params) -> (json_payload, response_headers). Injected: real implementation wraps requests + token.
HttpGet = Callable[[str, dict], tuple]


def paginate(get: HttpGet, path: str, params: dict | None = None, max_pages: int = 1000) -> list:
    """Collect every page of a GitLab list endpoint (follows the X-Next-Page header)."""
    items: list = []
    page = "1"
    for _ in range(max_pages):
        payload, headers = get(path, {**(params or {}), "per_page": 100, "page": page})
        if not isinstance(payload, list):
            raise RuntimeError(f"unexpected payload from {path}: {str(payload)[:200]}")
        items.extend(payload)
        page = (headers or {}).get("X-Next-Page") or (headers or {}).get("x-next-page") or ""
        if not page:
            return items
    raise RuntimeError(f"pagination did not terminate for {path}")


def deadline_cutoff_utc(due_date: str, tz_name: str) -> dt.datetime:
    """End of the due date (23:59:59 local time; commit timestamps have one-second resolution) as an aware UTC datetime. Date-only deadlines include their whole day."""
    day = dt.date.fromisoformat(due_date)
    local = dt.datetime.combine(day, dt.time(23, 59, 59), tzinfo=ZoneInfo(tz_name))
    return local.astimezone(dt.timezone.utc)


@dataclass
class Snapshot:
    milestone_key: str
    status: str = "pending"           # selected | missing_milestone | ambiguous_milestone | no_due_date | no_commit
    milestone_title: str | None = None
    due_date: str | None = None
    cutoff_utc: str | None = None
    branch: str | None = None
    commit_sha: str | None = None
    committed_date: str | None = None
    warnings: list[str] = field(default_factory=list)
    candidates: list[str] = field(default_factory=list)   # titles that matched (for ambiguity reports)

    def as_dict(self) -> dict:
        return asdict(self)


def select_snapshots(get: HttpGet, project_id: int | str, milestones: list[dict], timezone: str) -> list[Snapshot]:
    """
    ``milestones``: [{"key": "M1", "title_regex": "^Prototype\\s*I$", "due_date": "optional YYYY-MM-DD override"}, ...]
    Returns one Snapshot per configured milestone, in order.
    """
    project, _ = get(f"/projects/{project_id}", {})
    branch = project.get("default_branch")
    titles = paginate(get, f"/projects/{project_id}/milestones")
    results: list[Snapshot] = []

    for spec in milestones:
        snap = Snapshot(milestone_key=spec["key"], branch=branch)
        matches = [m for m in titles if re.search(spec["title_regex"], m.get("title", ""), re.IGNORECASE)]
        snap.candidates = [m.get("title", "") for m in matches]

        due = spec.get("due_date")            # explicit override wins (documented in the experiment config)
        if due is None:
            if not matches:
                snap.status = "missing_milestone"
                results.append(snap)
                continue
            due_dates = {m.get("due_date") for m in matches}
            if len(matches) > 1 and len(due_dates) > 1:
                snap.status = "ambiguous_milestone"
                results.append(snap)
                continue
            snap.milestone_title = matches[0].get("title")
            due = matches[0].get("due_date")
            if not due:
                snap.status = "no_due_date"
                results.append(snap)
                continue
        else:
            snap.milestone_title = matches[0].get("title") if matches else None
            snap.warnings.append("due_date taken from the experiment configuration override")

        snap.due_date = due
        cutoff = deadline_cutoff_utc(due, timezone)
        snap.cutoff_utc = cutoff.strftime("%Y-%m-%dT%H:%M:%SZ")

        if not branch:
            snap.status = "no_commit"
            snap.warnings.append("project has no default branch (empty repository)")
            results.append(snap)
            continue

        commits, _ = get(f"/projects/{project_id}/repository/commits",
                         {"ref_name": branch, "until": snap.cutoff_utc, "per_page": 1})
        if not isinstance(commits, list) or not commits:
            snap.status = "no_commit"
            snap.warnings.append("no commit on the default branch at or before the deadline")
            results.append(snap)
            continue

        commit = commits[0]
        snap.status = "selected"
        snap.commit_sha = commit["id"]
        snap.committed_date = commit.get("committed_date")
        results.append(snap)

    # duplicate detection across milestones of one project: no development between two deadlines (or a force-push)
    seen: dict[str, str] = {}
    for snap in results:
        if snap.status == "selected":
            if snap.commit_sha in seen:
                snap.warnings.append(f"same commit as milestone {seen[snap.commit_sha]} (no commits between the deadlines)")
            else:
                seen[snap.commit_sha] = snap.milestone_key
    return results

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

Group-level deadlines (restores the baseline ``get_subgroup_milestone_date`` / ``get_milestone_commits`` semantics of f1de9ce):
the course has ~12 practical groups; the deadline of a milestone is a property of the GROUP, not of one project. The baseline read it from
all member projects (the group's projects + the projects of its direct subgroups, nothing deeper), let a project without its own milestone
inherit it, silently let the best fuzzy-scoring project win when dates disagreed, and silently skipped groups without any date.
Here the inheritance is kept, but a disagreement is reported as ``conflicting_deadlines`` and a group without a dated matching milestone as
``no_reliable_date``: in both cases NO commit is selected and nothing is guessed. Only an explicit override in the experiment config
resolves them (recorded, with the observed dates kept as evidence). Cut-off (end of the due day in the configured zone), default-branch
pinning and persistence are shared with the project-level path.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field, asdict
from typing import Callable
from zoneinfo import ZoneInfo

GROUP_DEADLINE_RULE = (
    "The deadline of a milestone is voted on by the member projects of the practical group (the group's projects plus the projects of its direct "
    "subgroups). A project votes once if its milestone title matches the configured regular expression and all its matching milestones that carry a "
    "valid due date agree on one date (duplicate entries with the same date count once). A project whose matching milestones carry several different "
    "dates is ambiguous and is excluded from the vote (recorded). One distinct voted date: that date (group_consensus). Several: the date with MORE "
    "than 50% of the valid votes is selected (group_majority); without a strict majority (e.g. a tie) the status is conflicting_deadlines and NO commit "
    "is selected. No valid vote: no_reliable_date, NO commit is selected. An explicit due_date override in the experiment configuration always takes "
    "precedence; it is recorded together with the observed dates and votes. The selected date applies to every member of the group (a project without "
    "its own milestone inherits it).")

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
                                      # group scope only: conflicting_deadlines | no_reliable_date | project_not_in_group
    milestone_title: str | None = None
    due_date: str | None = None
    cutoff_utc: str | None = None
    branch: str | None = None
    commit_sha: str | None = None
    committed_date: str | None = None
    warnings: list[str] = field(default_factory=list)
    candidates: list[str] = field(default_factory=list)   # titles that matched (for ambiguity reports)
    deadline_scope: str = "project"   # project | group
    group: str | None = None          # group label (group scope)
    deadline_origin: str | None = None   # own_milestone | inherited_from_group | override (group scope)
    group_dates: list[str] = field(default_factory=list)  # distinct dates observed in the group when they conflict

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

        _attach_commit(get, project_id, snap, branch, due, timezone)
        results.append(snap)

    _flag_duplicate_commits(results)
    return results


def _attach_commit(get: HttpGet, project_id: int | str, snap: Snapshot, branch: str | None, due: str, timezone: str) -> None:
    """Shared by the project-level and the group-level path: cut-off = end of the due day in the configured zone, commit searched on the
    default branch only. Sets ``status`` to selected / no_commit."""
    snap.due_date = due
    cutoff = deadline_cutoff_utc(due, timezone)
    snap.cutoff_utc = cutoff.strftime("%Y-%m-%dT%H:%M:%SZ")

    if not branch:
        snap.status = "no_commit"
        snap.warnings.append("project has no default branch (empty repository)")
        return

    commits, _ = get(f"/projects/{project_id}/repository/commits",
                     {"ref_name": branch, "until": snap.cutoff_utc, "per_page": 1})
    if not isinstance(commits, list) or not commits:
        snap.status = "no_commit"
        snap.warnings.append("no commit on the default branch at or before the deadline")
        return

    commit = commits[0]
    snap.status = "selected"
    snap.commit_sha = commit["id"]
    snap.committed_date = commit.get("committed_date")


def _flag_duplicate_commits(results: list[Snapshot]) -> None:
    """Duplicate detection across milestones of one project: no development between two deadlines (or a force-push)."""
    seen: dict[str, str] = {}
    for snap in results:
        if snap.status == "selected":
            if snap.commit_sha in seen:
                snap.warnings.append(f"same commit as milestone {seen[snap.commit_sha]} (no commits between the deadlines)")
            else:
                seen[snap.commit_sha] = snap.milestone_key


# --------------------------------------------------------------------------------------------------------------------
# group-level deadline resolution
# --------------------------------------------------------------------------------------------------------------------

def list_group_projects(get: HttpGet, group_id: int | str) -> list[dict]:
    """Members of a practical group with the baseline's depth rule (``get_projects`` of f1de9ce): the group's own projects plus the
    projects of its DIRECT subgroups; deeper subgroups are ignored. Unique, sorted by project id, every page read. ``include_subgroups`` is
    passed explicitly so the depth rule does not depend on a GitLab default."""
    found: dict[int, dict] = {}
    for project in paginate(get, f"/groups/{group_id}/projects", {"include_subgroups": "false"}):
        found[project["id"]] = project
    for sub in paginate(get, f"/groups/{group_id}/subgroups"):
        for project in paginate(get, f"/groups/{sub['id']}/projects", {"include_subgroups": "false"}):
            found.setdefault(project["id"], project)
    return [found[k] for k in sorted(found)]


def _valid_date(value) -> bool:
    try:
        dt.date.fromisoformat(str(value or "").strip())
        return True
    except ValueError:
        return False


@dataclass
class GroupResolution:
    label: str
    members: list[str]                       # member refs: the experiment's project labels, otherwise member-01, member-02 ... (by project id)
    milestones: dict[str, dict]              # milestone key -> resolution record (see resolve_group_deadlines)
    member_ids: dict[str, int] = field(default_factory=dict)   # PRIVATE: ref -> GitLab project id (never exported with results)

    def as_dict(self) -> dict:
        """The shareable record: pseudonymous refs only, no GitLab ids."""
        return {"group": self.label, "member_count": len(self.members), "members": list(self.members),
                "milestones": self.milestones, "rule": GROUP_DEADLINE_RULE}


def resolve_group_deadlines(get: HttpGet, group_id: int | str, milestones: list[dict], *, label: str,
                            pilot_refs: dict[int, str] | None = None, overrides: dict[str, str] | None = None) -> GroupResolution:
    """
    Deadline of every configured milestone for one practical group.

    Sources: every member project (see ``list_group_projects``), every milestone of it whose title matches ``title_regex`` (anchored regular
    expressions, not fuzzy scores). Per milestone key the record holds
      status          resolved | conflicting_deadlines | no_reliable_date
      due_date        the deadline (only when resolved)
      origin          group_consensus | group_majority | override_group | override_milestone_config
      observed_dates  {date: [refs]}      every distinct valid due date found in the group and who has it (ambiguous projects included)
      votes, vote_counts, valid_votes     the votes: one per project with ONE valid date (ambiguous projects excluded)
      ambiguous_projects {ref: [dates]}   projects whose matching milestones carry several different dates (excluded from the vote)
      undated_matches [refs]              members with a matching milestone that has no (valid) due date
      members_without_match [refs]
      titles, warnings
    ``overrides`` ({"M1": "YYYY-MM-DD"}, from the experiment config) wins over everything and is the only way to resolve a conflict or a
    missing date; the observed evidence is kept. A ``due_date`` in the milestone spec is a configuration-wide override of lower precedence.
    """
    pilot_refs = pilot_refs or {}
    overrides = overrides or {}
    members = list_group_projects(get, group_id)
    refs: dict[str, int] = {}
    anonymous = 0
    for project in members:                                   # sorted by id -> deterministic member-NN numbering
        if project["id"] in pilot_refs:
            refs[pilot_refs[project["id"]]] = project["id"]
        else:
            anonymous += 1
            refs[f"member-{anonymous:02d}"] = project["id"]
    ordered = sorted(refs)

    titles_of: dict[str, list[dict]] = {}
    for ref in ordered:
        titles_of[ref] = paginate(get, f"/projects/{refs[ref]}/milestones")

    records: dict[str, dict] = {}
    for spec in milestones:
        key = spec["key"]
        observed: dict[str, list[str]] = {}          # every valid date found -> refs (ambiguous projects included: evidence)
        ambiguous: dict[str, list[str]] = {}         # ref -> its several different dates (excluded from the vote)
        undated: list[str] = []
        without: list[str] = []
        titles: set[str] = set()
        for ref in ordered:
            matches = [m for m in titles_of[ref] if re.search(spec["title_regex"], m.get("title", "") or "", re.IGNORECASE)]
            if not matches:
                without.append(ref)
                continue
            titles.update(m.get("title", "") for m in matches)
            dated = {str(m["due_date"]).strip() for m in matches if _valid_date(m.get("due_date"))}    # a set: duplicate entries count once
            if not dated:
                undated.append(ref)
            for date in dated:
                observed.setdefault(date, []).append(ref)
            if len(dated) > 1:
                ambiguous[ref] = sorted(dated)
        votes = {d: sorted(r for r in refs_ if r not in ambiguous) for d, refs_ in sorted(observed.items())}
        votes = {d: r for d, r in votes.items() if r}
        valid = sum(len(r) for r in votes.values())
        record = {"milestone_key": key, "status": "no_reliable_date", "due_date": None, "origin": None,
                  "observed_dates": {d: sorted(r) for d, r in sorted(observed.items())},
                  "votes": votes, "vote_counts": {d: len(r) for d, r in votes.items()}, "valid_votes": valid,
                  "ambiguous_projects": ambiguous,
                  "undated_matches": undated, "members_without_match": without, "titles": sorted(titles), "warnings": []}
        if ambiguous:
            record["warnings"].append("excluded from the vote as ambiguous (several matching milestones with different dates): "
                                      + "; ".join(f"{r} ({', '.join(d)})" for r, d in ambiguous.items()))

        override, origin = overrides.get(key), "override_group"
        if override is None and spec.get("due_date") is not None:
            override, origin = spec["due_date"], "override_milestone_config"
        if override is not None:                                           # explicit configuration always wins
            record.update(status="resolved", due_date=str(override), origin=origin)
            if observed and (len(observed) > 1 or str(override) not in observed):
                seen = "; ".join(f"{d} ({', '.join(r)})" for d, r in record["observed_dates"].items())
                record["warnings"].append(f"explicit due date override {override} replaces the dates observed in the group: {seen}")
            elif not observed:
                record["warnings"].append(f"explicit due date override {override}: no dated matching milestone exists in the group")
        elif valid == 0:
            pass                                                           # no_reliable_date
        elif len(votes) == 1:
            (date, supporters), = votes.items()
            record.update(status="resolved", due_date=date, origin="group_consensus")
            if len(supporters) == 1 and len(ordered) > 1:
                record["warnings"].append(f"deadline rests on a single member project ({len(supporters)} of {len(ordered)} members have a dated matching milestone)")
        else:
            top, supporters = max(votes.items(), key=lambda kv: (len(kv[1]), kv[0]))
            if len(supporters) * 2 > valid:                                # strictly more than 50% of the valid votes
                record.update(status="resolved", due_date=top, origin="group_majority")
                others = "; ".join(f"{d} x{len(r)} ({', '.join(r)})" for d, r in votes.items() if d != top)
                record["warnings"].append(f"resolved by strict majority: {top} has {len(supporters)} of {valid} valid votes; dissenting: {others}")
            else:
                record["status"] = "conflicting_deadlines"
        records[key] = record

    previous: tuple[str, str] | None = None            # deadlines of consecutive milestones must increase (reported, never corrected)
    for spec in milestones:
        record = records[spec["key"]]
        if record["status"] != "resolved":
            continue
        if previous and record["due_date"] <= previous[1]:
            record["warnings"].append(f"due date {record['due_date']} is not after {previous[0]} ({previous[1]})")
        previous = (spec["key"], record["due_date"])
    return GroupResolution(label=label, members=ordered, milestones=records, member_ids=dict(refs))


def select_group_member_snapshots(get: HttpGet, project_id: int | str, project_ref: str, resolution: dict, milestones: list[dict],
                                  timezone: str) -> list[Snapshot]:
    """One Snapshot per configured milestone for a member of a resolved group. ``resolution`` is the persisted ``GroupResolution.as_dict()``.
    Unresolved group milestones yield a snapshot with the group's status and NO commit; a project that is not a member of the group it is
    configured for never receives that group's deadline (``project_not_in_group``)."""
    project, _ = get(f"/projects/{project_id}", {})
    branch = project.get("default_branch")
    members = set(resolution["members"])
    results: list[Snapshot] = []
    for spec in milestones:
        key = spec["key"]
        record = resolution["milestones"][key]
        snap = Snapshot(milestone_key=key, branch=branch, deadline_scope="group", group=resolution["group"])
        if project_ref not in members:
            snap.status = "project_not_in_group"
            snap.warnings.append("the project is not among the members of its configured group (same group, or its direct subgroups): "
                                 "no deadline was taken from that group")
            results.append(snap)
            continue
        if record["status"] != "resolved":
            snap.status = record["status"]
            snap.group_dates = sorted(record["observed_dates"])
            snap.warnings.append("no strict majority among the group's votes: " + "; ".join(f"{d} x{len(r)} ({', '.join(r)})" for d, r in record.get("votes", {}).items())
                                 if record["status"] == "conflicting_deadlines"
                                 else "no member project of the group has a dated milestone matching this key")
            results.append(snap)
            continue

        if record["origin"] in ("override_group", "override_milestone_config"):
            snap.deadline_origin = "override"
            snap.warnings.append(f"due_date taken from the experiment configuration override ({record['origin']})")
        else:
            own_dates = [d for d, refs in record["observed_dates"].items() if project_ref in refs]
            if project_ref in record.get("ambiguous_projects", {}):
                snap.deadline_origin = "group_deadline_over_own_date"
                snap.warnings.append(f"the project's own matching milestones are ambiguous ({', '.join(own_dates)}); the group deadline {record['due_date']} was used")
            elif own_dates and own_dates != [record["due_date"]]:
                snap.deadline_origin = "group_deadline_over_own_date"
                snap.warnings.append(f"the project's own milestone date {own_dates[0]} differs from the group deadline {record['due_date']} (strict majority)")
            else:
                snap.deadline_origin = "own_milestone" if own_dates else "inherited_from_group"
        snap.milestone_title = record["titles"][0] if record["titles"] else None
        snap.warnings.extend(record["warnings"])
        _attach_commit(get, project_id, snap, branch, record["due_date"], timezone)
        results.append(snap)

    _flag_duplicate_commits(results)
    return results

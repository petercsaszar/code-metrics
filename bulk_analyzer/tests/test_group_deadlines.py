"""Regression tests for GROUP-level milestone deadline resolution (restores the baseline get_subgroup_milestone_date semantics).

Baseline (f1de9ce, milestone_commit_finder.py): the deadline of a practical group is read from ALL member projects of the group (the group's
projects + the projects of its direct subgroups, nothing deeper); a project without its own milestone inherits it; the date of the best-scoring
project silently wins when projects disagree; a group without any date is skipped with a console message only.
New behaviour under test: the same group-level inheritance, but conflicting dates and groups without a reliable date are REPORTED and never guessed;
the end-of-deadline-day cut-off in the configured time zone, the default-branch pinning and the persisted/reproducible selection are retained.
Expected values are derived by hand from the scenarios, not from the implementation.
"""
import contextlib
import io
import json
import os
import re
import shutil
import tempfile
import unittest

from bulk_analyzer import batch_runner as br
from bulk_analyzer import snapshot_selection as ss

MS = [{"key": "M1", "title_regex": r"^Prototype I$"}, {"key": "M2", "title_regex": r"^Prototype II$"}]
TZ = "Europe/Budapest"
# end of the deadline day in Europe/Budapest, expressed in UTC (CET before 2026-03-29, CEST afterwards)
CUT_0327, CUT_0403, CUT_0501 = "2026-03-27T22:59:59Z", "2026-04-03T21:59:59Z", "2026-05-01T21:59:59Z"


class FakeApi:
    """GitLab stand-in. subgroups: {group: [ids]}; group_projects: {group: [project ids]}; milestones: {project: [..]}; commits: {(project, until): sha}."""

    def __init__(self, subgroups=None, group_projects=None, milestones=None, commits=None, page_size=2, branches=None):
        self.subgroups, self.group_projects = subgroups or {}, group_projects or {}
        self.milestones, self.commits, self.page_size = milestones or {}, commits or {}, page_size
        self.branches = branches or {}
        self.calls = []

    def _page(self, items, params):
        page = int(params["page"])
        chunk = items[(page - 1) * self.page_size: page * self.page_size]
        more = page * self.page_size < len(items)
        return chunk, {"X-Next-Page": str(page + 1) if more else ""}

    def __call__(self, path, params):
        self.calls.append((path, dict(params)))
        if m := re.fullmatch(r"/groups/(\d+)/subgroups", path):
            return self._page([{"id": s} for s in self.subgroups.get(int(m[1]), [])], params)
        if m := re.fullmatch(r"/groups/(\d+)/projects", path):
            return self._page([{"id": p, "default_branch": self.branches.get(p, "main"), "archived": False}
                               for p in self.group_projects.get(int(m[1]), [])], params)
        if m := re.fullmatch(r"/projects/(\d+)/milestones", path):
            return self._page(self.milestones.get(int(m[1]), []), params)
        if m := re.fullmatch(r"/projects/(\d+)/repository/commits", path):
            sha = self.commits.get((int(m[1]), params["until"]))
            return ([{"id": sha, "committed_date": params["until"]}] if sha else []), {}
        if m := re.fullmatch(r"/projects/(\d+)", path):
            return {"default_branch": self.branches.get(int(m[1]), "main")}, {}
        raise AssertionError(f"unexpected request {path}")

    def commit_requests(self):
        return [(p, q) for p, q in self.calls if p.endswith("/commits")]


def ms(title, due):
    return {"title": title, "due_date": due}


def resolve(api, group=11, pilot=None, overrides=None, milestones=MS, label="G01"):
    return ss.resolve_group_deadlines(api, group, milestones, label=label, pilot_refs=pilot or {}, overrides=overrides)


def select(api, project, ref, resolution, milestones=MS):
    return ss.select_group_member_snapshots(api, project, ref, resolution.as_dict(), milestones, TZ)


class MemberDiscovery(unittest.TestCase):
    def test_group_members_follow_the_baseline_depth_rule(self):
        # baseline get_projects(): the group's own projects + the projects of its DIRECT subgroups; deeper subgroups are ignored
        api = FakeApi(subgroups={11: [111], 111: [1111]}, group_projects={11: [101], 111: [102], 1111: [103]})
        self.assertEqual([p["id"] for p in ss.list_group_projects(api, 11)], [101, 102])

    def test_members_are_unique_sorted_and_all_pages_are_read(self):
        api = FakeApi(subgroups={11: [111, 112]}, group_projects={11: [105, 101, 103], 111: [102, 103], 112: [104]}, page_size=1)
        self.assertEqual([p["id"] for p in ss.list_group_projects(api, 11)], [101, 102, 103, 104, 105])


class GroupInheritance(unittest.TestCase):
    def api(self):
        return FakeApi(group_projects={11: [101, 102, 103]},
                       milestones={101: [ms("Prototype I", "2026-03-27")], 102: [], 103: [ms("Other", "2026-01-01")]},
                       commits={(101, CUT_0327): "c101", (102, CUT_0327): "c102", (103, CUT_0327): "c103"})

    def test_a_project_without_its_own_milestone_inherits_the_group_deadline(self):
        api = self.api()
        res = resolve(api, pilot={101: "P01", 102: "P02", 103: "P03"})
        self.assertEqual((res.milestones["M1"]["status"], res.milestones["M1"]["due_date"]), ("resolved", "2026-03-27"))
        own, = select(api, 101, "P01", res, MS[:1])
        inherited, = select(api, 102, "P02", res, MS[:1])
        self.assertEqual((own.status, own.commit_sha, own.deadline_origin), ("selected", "c101", "own_milestone"))
        self.assertEqual((inherited.status, inherited.commit_sha, inherited.deadline_origin), ("selected", "c102", "inherited_from_group"))
        self.assertEqual((inherited.due_date, inherited.group, inherited.deadline_scope), ("2026-03-27", "G01", "group"))

    def test_agreeing_dates_from_several_projects_are_one_deadline(self):
        api = FakeApi(group_projects={11: [101, 102, 103]},
                      milestones={101: [ms("Prototype I", "2026-03-27")], 102: [ms("Prototype I", "2026-03-27")], 103: []})
        m1 = resolve(api, pilot={101: "P01", 102: "P02"}).milestones["M1"]
        self.assertEqual(m1["status"], "resolved")
        self.assertEqual(m1["observed_dates"], {"2026-03-27": ["P01", "P02"]})
        self.assertEqual(m1["members_without_match"], ["member-01"])

    def test_cutoff_is_the_end_of_the_deadline_day_in_the_configured_time_zone(self):
        api = FakeApi(group_projects={11: [101]}, milestones={101: [ms("Prototype I", "2026-03-27"), ms("Prototype II", "2026-05-01")]},
                      commits={(101, CUT_0327): "winter", (101, CUT_0501): "summer"}, branches={101: "develop"})
        res = resolve(api, pilot={101: "P01"})
        m1, m2 = select(api, 101, "P01", res)
        self.assertEqual((m1.commit_sha, m1.cutoff_utc, m2.commit_sha, m2.cutoff_utc), ("winter", CUT_0327, "summer", CUT_0501))
        self.assertTrue(all(q["ref_name"] == "develop" for _p, q in api.commit_requests()))      # default branch pinned

    def test_prototype_I_never_takes_the_date_of_prototype_II(self):
        # baseline fuzzy partial_ratio scored both titles 100 against either keyword, so the first project's date could win for the wrong milestone
        api = FakeApi(group_projects={11: [101, 102]},
                      milestones={101: [ms("Prototype II", "2026-05-01")], 102: [ms("Prototype I", "2026-03-27")]})
        res = resolve(api)
        self.assertEqual(res.milestones["M1"]["due_date"], "2026-03-27")
        self.assertEqual(res.milestones["M2"]["due_date"], "2026-05-01")

    def test_result_is_independent_of_member_order(self):
        kw = dict(milestones={101: [ms("Prototype I", "2026-03-27")], 102: [ms("Prototype I", "2026-04-03")]})
        a = resolve(FakeApi(group_projects={11: [101, 102]}, **kw)).as_dict()
        b = resolve(FakeApi(group_projects={11: [102, 101]}, **kw)).as_dict()
        self.assertEqual(a, b)


class ConflictingDeadlines(unittest.TestCase):
    """No strict majority (here a 1:1 tie, the third member has no milestone) -> reported, nothing guessed."""

    def api(self):
        return FakeApi(group_projects={11: [101, 102, 103]},
                       milestones={101: [ms("Prototype I", "2026-03-27")], 102: [ms("Prototype I", "2026-04-03")], 103: []},
                       commits={(101, CUT_0327): "x", (101, CUT_0403): "y", (102, CUT_0403): "z"})

    def test_a_tie_is_reported_with_its_supporters_and_nothing_is_guessed(self):
        api = self.api()
        m1 = resolve(api, pilot={101: "P01", 102: "P02", 103: "P03"}).milestones["M1"]
        self.assertEqual(m1["status"], "conflicting_deadlines")
        self.assertIsNone(m1["due_date"])
        self.assertEqual(m1["observed_dates"], {"2026-03-27": ["P01"], "2026-04-03": ["P02"]})
        self.assertEqual((m1["vote_counts"], m1["valid_votes"]), ({"2026-03-27": 1, "2026-04-03": 1}, 2))

    def test_no_commit_is_selected_for_a_conflicting_group(self):
        api = self.api()
        res = resolve(api, pilot={101: "P01", 102: "P02", 103: "P03"})
        snaps = [select(api, pid, ref, res, MS[:1])[0] for pid, ref in ((101, "P01"), (102, "P02"))]
        self.assertEqual([(s.status, s.commit_sha, s.due_date) for s in snaps], [("conflicting_deadlines", None, None)] * 2)
        self.assertTrue(all("no strict majority" in s.warnings[0] for s in snaps))
        self.assertEqual(snaps[0].group_dates, ["2026-03-27", "2026-04-03"])
        self.assertEqual(api.commit_requests(), [])

    def test_a_project_with_two_matching_milestones_of_different_dates_is_excluded_not_a_conflict(self):
        api = FakeApi(group_projects={11: [101]}, milestones={101: [ms("Prototype I", "2026-03-27"), ms("prototype i", "2026-03-28")]})
        m1 = resolve(api, pilot={101: "P01"}).milestones["M1"]
        self.assertEqual((m1["status"], m1["valid_votes"]), ("no_reliable_date", 0))
        self.assertEqual(m1["ambiguous_projects"], {"P01": ["2026-03-27", "2026-03-28"]})
        self.assertEqual(sorted(m1["observed_dates"]), ["2026-03-27", "2026-03-28"])           # kept as evidence

    def test_explicit_group_override_resolves_the_conflict_and_keeps_the_evidence(self):
        api = self.api()
        m1 = resolve(api, pilot={101: "P01", 102: "P02", 103: "P03"}, overrides={"M1": "2026-04-03"}).milestones["M1"]
        self.assertEqual((m1["status"], m1["due_date"], m1["origin"]), ("resolved", "2026-04-03", "override_group"))
        self.assertEqual(sorted(m1["observed_dates"]), ["2026-03-27", "2026-04-03"])
        self.assertTrue(any("override" in w and "2026-03-27" in w for w in m1["warnings"]))
        snap, = select(api, 102, "P02", resolve(api, pilot={102: "P02"}, overrides={"M1": "2026-04-03"}), MS[:1])
        self.assertEqual((snap.status, snap.commit_sha, snap.deadline_origin), ("selected", "z", "override"))

    def test_a_conflict_in_one_milestone_does_not_block_the_other_milestones(self):
        api = FakeApi(group_projects={11: [101, 102]},
                      milestones={101: [ms("Prototype I", "2026-03-27"), ms("Prototype II", "2026-05-01")],
                                  102: [ms("Prototype I", "2026-04-03"), ms("Prototype II", "2026-05-01")]})
        res = resolve(api)
        self.assertEqual([res.milestones[k]["status"] for k in ("M1", "M2")], ["conflicting_deadlines", "resolved"])


class MajorityRule(unittest.TestCase):
    """Strict majority (> 50% of the valid votes); one vote per project; ambiguous projects excluded; explicit configuration wins."""

    def votes(self, *dates, extra=None, commits=None):
        """One member project per entry (ids 101, 102, ...); None = no milestone, a list = several entries."""
        milestones = {}
        for i, d in enumerate(dates, start=101):
            milestones[i] = [] if d is None else [ms("Prototype I", x) for x in (d if isinstance(d, list) else [d])]
        return FakeApi(group_projects={11: list(milestones)}, milestones=milestones, commits=commits or {}, page_size=50)

    def test_two_of_three_is_a_strict_majority_and_the_dissenter_is_recorded(self):
        api = self.votes("2026-03-27", "2026-04-03", "2026-04-03", commits={(101, CUT_0403): "c101", (102, CUT_0403): "c102"})
        res = resolve(api, pilot={101: "P01", 102: "P02", 103: "P03"})
        m1 = res.milestones["M1"]
        self.assertEqual((m1["status"], m1["due_date"], m1["origin"]), ("resolved", "2026-04-03", "group_majority"))
        self.assertEqual((m1["vote_counts"], m1["valid_votes"]), ({"2026-03-27": 1, "2026-04-03": 2}, 3))
        self.assertEqual(m1["votes"], {"2026-03-27": ["P01"], "2026-04-03": ["P02", "P03"]})
        self.assertTrue(any("strict majority" in w and "2 of 3" in w and "2026-03-27" in w and "P01" in w for w in m1["warnings"]))
        dissenter, = select(api, 101, "P01", res, MS[:1])
        self.assertEqual((dissenter.status, dissenter.commit_sha, dissenter.deadline_origin), ("selected", "c101", "group_deadline_over_own_date"))
        self.assertTrue(any("2026-03-27" in w and "differs" in w for w in dissenter.warnings))
        winner, = select(api, 102, "P02", res, MS[:1])
        self.assertEqual((winner.commit_sha, winner.deadline_origin), ("c102", "own_milestone"))

    def test_a_tie_is_not_a_majority(self):
        for dates in (("2026-03-27", "2026-04-03"), ("2026-03-27", "2026-03-27", "2026-04-03", "2026-04-03")):
            with self.subTest(dates):
                m1 = resolve(self.votes(*dates)).milestones["M1"]
                self.assertEqual((m1["status"], m1["due_date"]), ("conflicting_deadlines", None))

    def test_a_plurality_without_more_than_half_is_not_a_majority(self):
        m1 = resolve(self.votes("2026-03-27", "2026-03-27", "2026-04-03", "2026-04-10")).milestones["M1"]        # 2 of 4 = exactly 50%
        self.assertEqual((m1["status"], m1["vote_counts"]), ("conflicting_deadlines", {"2026-03-27": 2, "2026-04-03": 1, "2026-04-10": 1}))

    def test_three_of_five_is_a_majority(self):
        m1 = resolve(self.votes("2026-03-27", "2026-04-03", "2026-04-03", "2026-04-03", "2026-04-10")).milestones["M1"]
        self.assertEqual((m1["status"], m1["due_date"]), ("resolved", "2026-04-03"))

    def test_members_without_a_vote_do_not_dilute_the_majority(self):
        m1 = resolve(self.votes("2026-03-27", "2026-03-27", "2026-04-03", None, None, None)).milestones["M1"]       # 2 of 3 VALID votes (not 2 of 6)
        self.assertEqual((m1["status"], m1["due_date"], m1["valid_votes"]), ("resolved", "2026-03-27", 3))

    def test_duplicate_entries_of_one_project_count_once(self):
        # if the duplicates counted twice the vote would be 2:2 (a tie); one vote per project gives 1:2
        api = self.votes(["2026-03-27", "2026-03-27"], "2026-04-03", "2026-04-03")
        m1 = resolve(api, pilot={101: "P01"}).milestones["M1"]
        self.assertEqual((m1["status"], m1["due_date"], m1["vote_counts"]), ("resolved", "2026-04-03", {"2026-03-27": 1, "2026-04-03": 2}))
        # and two identical entries do not make a project ambiguous
        self.assertEqual(m1["ambiguous_projects"], {})

    def test_duplicate_entries_cannot_manufacture_a_majority(self):
        m1 = resolve(self.votes(["2026-03-27"] * 5, "2026-04-03", "2026-04-03")).milestones["M1"]      # one project, five identical entries
        self.assertEqual((m1["due_date"], m1["vote_counts"]), ("2026-04-03", {"2026-03-27": 1, "2026-04-03": 2}))

    def test_ambiguous_projects_are_excluded_from_the_vote_and_recorded(self):
        api = self.votes(["2026-03-27", "2026-05-01"], "2026-04-03", "2026-04-03")
        res = resolve(api, pilot={101: "P01", 102: "P02", 103: "P03"})
        m1 = res.milestones["M1"]
        self.assertEqual((m1["status"], m1["due_date"], m1["origin"], m1["valid_votes"]), ("resolved", "2026-04-03", "group_consensus", 2))
        self.assertEqual(m1["ambiguous_projects"], {"P01": ["2026-03-27", "2026-05-01"]})
        self.assertEqual(m1["votes"], {"2026-04-03": ["P02", "P03"]})
        self.assertEqual(m1["observed_dates"]["2026-03-27"], ["P01"])
        self.assertTrue(any("excluded from the vote" in w and "P01" in w for w in m1["warnings"]))
        snap, = select(api, 101, "P01", res, MS[:1])
        self.assertEqual(snap.deadline_origin, "group_deadline_over_own_date")

    def test_excluding_an_ambiguous_project_can_leave_a_tie(self):
        m1 = resolve(self.votes(["2026-03-27", "2026-04-03"], "2026-03-27", "2026-04-03")).milestones["M1"]
        self.assertEqual((m1["status"], m1["valid_votes"]), ("conflicting_deadlines", 2))

    def test_projects_without_a_valid_date_do_not_vote(self):
        api = FakeApi(group_projects={11: [101, 102, 103]},
                      milestones={101: [ms("Prototype I", "2026-03-27")], 102: [ms("Prototype I", None)], 103: [ms("Prototype I", "27.03.2026")]})
        m1 = resolve(api, pilot={101: "P01", 102: "P02", 103: "P03"}).milestones["M1"]
        self.assertEqual((m1["status"], m1["valid_votes"], m1["undated_matches"]), ("resolved", 1, ["P02", "P03"]))

    def test_explicit_group_deadline_takes_precedence_over_a_strict_majority(self):
        api = self.votes("2026-03-27", "2026-04-03", "2026-04-03")
        m1 = resolve(api, overrides={"M1": "2026-03-27"}).milestones["M1"]
        self.assertEqual((m1["status"], m1["due_date"], m1["origin"]), ("resolved", "2026-03-27", "override_group"))
        self.assertEqual(m1["vote_counts"], {"2026-03-27": 1, "2026-04-03": 2})                    # the vote stays as evidence
        self.assertTrue(any("override" in w and "2026-04-03" in w for w in m1["warnings"]))

    def test_explicit_milestone_level_date_also_beats_a_majority(self):
        api = self.votes("2026-03-27", "2026-04-03", "2026-04-03")
        m1 = resolve(api, milestones=[{"key": "M1", "title_regex": r"^Prototype I$", "due_date": "2026-03-27"}]).milestones["M1"]
        self.assertEqual((m1["due_date"], m1["origin"]), ("2026-03-27", "override_milestone_config"))

    def test_the_outcome_is_independent_of_member_order(self):
        a = resolve(self.votes("2026-03-27", "2026-04-03", "2026-04-03")).as_dict()
        b = resolve(self.votes("2026-04-03", "2026-04-03", "2026-03-27")).as_dict()
        self.assertEqual(a["milestones"]["M1"]["due_date"], b["milestones"]["M1"]["due_date"])
        self.assertEqual(a["milestones"]["M1"]["vote_counts"], b["milestones"]["M1"]["vote_counts"])

    def test_the_rule_text_documents_the_majority(self):
        self.assertIn("MORE than 50%", ss.GROUP_DEADLINE_RULE)
        self.assertIn("precedence", ss.GROUP_DEADLINE_RULE)


class NoReliableDate(unittest.TestCase):
    def test_group_without_any_matching_milestone_is_reported(self):
        api = FakeApi(group_projects={11: [101, 102]}, milestones={101: [ms("Retrospective", "2026-03-27")], 102: []},
                      commits={(101, CUT_0327): "x"})
        res = resolve(api, pilot={101: "P01", 102: "P02"})
        m1 = res.milestones["M1"]
        self.assertEqual((m1["status"], m1["due_date"], m1["observed_dates"]), ("no_reliable_date", None, {}))
        self.assertEqual(m1["members_without_match"], ["P01", "P02"])
        snap, = select(api, 101, "P01", res, MS[:1])
        self.assertEqual((snap.status, snap.commit_sha), ("no_reliable_date", None))
        self.assertEqual(api.commit_requests(), [])

    def test_matching_milestones_without_a_due_date_are_not_a_date(self):
        api = FakeApi(group_projects={11: [101, 102]}, milestones={101: [ms("Prototype I", None)], 102: [ms("Prototype I", "")]})
        m1 = resolve(api, pilot={101: "P01", 102: "P02"}).milestones["M1"]
        self.assertEqual((m1["status"], m1["undated_matches"]), ("no_reliable_date", ["P01", "P02"]))

    def test_an_empty_group_has_no_reliable_date(self):
        m1 = resolve(FakeApi(group_projects={11: []})).milestones["M1"]
        self.assertEqual(m1["status"], "no_reliable_date")

    def test_override_supplies_a_date_for_a_group_without_one_and_is_recorded(self):
        api = FakeApi(group_projects={11: [101]}, milestones={101: []}, commits={(101, CUT_0327): "c"})
        res = resolve(api, pilot={101: "P01"}, overrides={"M1": "2026-03-27"})
        self.assertEqual((res.milestones["M1"]["status"], res.milestones["M1"]["origin"]), ("resolved", "override_group"))
        snap, = select(api, 101, "P01", res, MS[:1])
        self.assertEqual((snap.status, snap.commit_sha), ("selected", "c"))
        self.assertTrue(any("override" in w for w in snap.warnings))

    def test_milestone_level_due_date_from_the_experiment_config_still_overrides(self):
        api = FakeApi(group_projects={11: [101]}, milestones={101: []}, commits={(101, CUT_0327): "c"})
        res = resolve(api, pilot={101: "P01"}, milestones=[{"key": "M1", "title_regex": r"^Prototype I$", "due_date": "2026-03-27"}])
        self.assertEqual((res.milestones["M1"]["status"], res.milestones["M1"]["origin"]), ("resolved", "override_milestone_config"))

    def test_group_override_beats_the_milestone_level_override(self):
        api = FakeApi(group_projects={11: [101]}, milestones={101: []})
        res = resolve(api, pilot={101: "P01"}, overrides={"M1": "2026-04-03"},
                      milestones=[{"key": "M1", "title_regex": r"^Prototype I$", "due_date": "2026-03-27"}])
        self.assertEqual((res.milestones["M1"]["due_date"], res.milestones["M1"]["origin"]), ("2026-04-03", "override_group"))


class ReliabilityWarnings(unittest.TestCase):
    def test_a_date_resting_on_one_member_is_flagged(self):
        api = FakeApi(group_projects={11: [101, 102, 103]}, milestones={101: [ms("Prototype I", "2026-03-27")]})
        m1 = resolve(api, pilot={101: "P01"}).milestones["M1"]
        self.assertEqual(m1["status"], "resolved")
        self.assertTrue(any("single member" in w and "1 of 3" in w for w in m1["warnings"]))

    def test_unanimous_dates_carry_no_single_source_warning(self):
        api = FakeApi(group_projects={11: [101, 102]}, milestones={101: [ms("Prototype I", "2026-03-27")], 102: [ms("Prototype I", "2026-03-27")]})
        self.assertEqual(resolve(api).milestones["M1"]["warnings"], [])

    def test_deadlines_that_are_not_increasing_are_flagged_but_not_changed(self):
        api = FakeApi(group_projects={11: [101, 102]},
                      milestones={101: [ms("Prototype I", "2026-05-01"), ms("Prototype II", "2026-03-27")],
                                  102: [ms("Prototype I", "2026-05-01"), ms("Prototype II", "2026-03-27")]})
        res = resolve(api)
        m2 = res.milestones["M2"]
        self.assertEqual((m2["status"], m2["due_date"]), ("resolved", "2026-03-27"))
        self.assertTrue(any("not after" in w and "M1" in w for w in m2["warnings"]))


class Membership(unittest.TestCase):
    def test_a_configured_project_outside_the_group_does_not_receive_a_foreign_deadline(self):
        api = FakeApi(group_projects={11: [101]}, milestones={101: [ms("Prototype I", "2026-03-27")]}, commits={(999, CUT_0327): "foreign"})
        res = resolve(api, pilot={101: "P01"})
        snap, = select(api, 999, "P99", res, MS[:1])
        self.assertEqual((snap.status, snap.commit_sha), ("project_not_in_group", None))
        self.assertEqual(api.commit_requests(), [])

    def test_a_deeper_subgroup_project_is_not_a_member_and_its_dates_are_not_sources(self):
        api = FakeApi(subgroups={11: [111], 111: [1111]}, group_projects={11: [101], 1111: [103]},
                      milestones={101: [ms("Prototype I", "2026-03-27")], 103: [ms("Prototype I", "2026-04-03")]})
        self.assertEqual(resolve(api).milestones["M1"]["status"], "resolved")

    def test_the_shareable_resolution_contains_no_gitlab_ids_of_unselected_members(self):
        api = FakeApi(group_projects={11: [101, 7777]}, milestones={7777: [ms("Prototype I", "2026-03-27")]})
        res = resolve(api, pilot={101: "P01"})
        self.assertNotIn("7777", json.dumps(res.as_dict()))
        self.assertEqual(res.member_ids, {"P01": 101, "member-01": 7777})
        self.assertEqual(res.milestones["M1"]["observed_dates"], {"2026-03-27": ["member-01"]})


# --------------------------------------------------------------------------------------------------------------------------
# batch runner integration (config validation, persistence, accounting, selection-only report)
# --------------------------------------------------------------------------------------------------------------------------

def group_resolution_for(label, **milestone_overrides):
    """A persisted-style group resolution for fake worlds."""
    base = {"status": "resolved", "due_date": "2026-03-27", "origin": "group_consensus", "observed_dates": {"2026-03-27": ["P01"]},
            "undated_matches": [], "members_without_match": [], "titles": ["Prototype I"], "warnings": []}
    return {"group": label, "member_count": 2, "members": ["P01", "P02"], "milestones": {"M1": {**base, "milestone_key": "M1", **milestone_overrides}}}


class GroupWorld:
    """World double: counts group resolutions; scripted per-group outcomes."""

    def __init__(self, resolutions):
        self.resolutions, self.resolve_calls, self.select_calls, self.checkouts = resolutions, [], [], 0

    def resolve_group(self, label, group_cfg, pilot_refs, milestones, timezone):
        self.resolve_calls.append((label, dict(pilot_refs)))
        return self.resolutions[label], {ref: pid for pid, ref in pilot_refs.items()}

    def select_in_group(self, project, resolution, milestones, timezone):
        self.select_calls.append(project["label"])
        m1 = resolution["milestones"]["M1"]
        if m1["status"] != "resolved":
            return [{"milestone_key": "M1", "status": m1["status"], "commit_sha": None, "warnings": [], "group": resolution["group"]}]
        return [{"milestone_key": "M1", "status": "selected", "commit_sha": "sha-" + project["label"], "due_date": m1["due_date"],
                 "milestone_title": "Prototype I", "deadline_origin": "inherited_from_group", "group": resolution["group"], "warnings": []}]

    def select(self, *a):                     # project scope must not be used in group scope
        raise AssertionError("project-scope select() called in group scope")

    def checkout(self, project, sha):
        self.checkouts += 1
        return "/fake/" + project["label"]

    def analyze(self, repo, out, cfg):
        raise AssertionError("selection-only commands must not analyse")


def group_cfg(tmp, **extra):
    cfg = {"experiment_id": "exp1", "output_root": tmp, "timezone": TZ, "_text_sha256": "h", "deadline_scope": "group",
           "milestones": [{"key": "M1", "title_regex": r"^Prototype I$"}],
           "groups": {"G01": {"gitlab_id": 11}, "G02": {"gitlab_id": 12, "due_dates": {"M1": "2026-04-03"}}},
           "projects": [{"label": "P01", "gitlab_id": 1, "group": "G01", "framework": "wpf"},
                        {"label": "P02", "gitlab_id": 2, "group": "G01", "framework": "unity"},
                        {"label": "P03", "gitlab_id": 3, "group": "G02", "framework": "godot"}]}
    cfg.update(extra)
    return cfg


class ConfigValidation(unittest.TestCase):
    def load(self, **mods):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        cfg = {k: v for k, v in group_cfg(tmp).items() if k != "_text_sha256"}
        cfg.update(mods)
        path = os.path.join(tmp, "e.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh)
        return br.load_config(path)

    def test_valid_group_configuration_loads_and_group_scope_is_the_default(self):
        cfg = self.load()
        self.assertEqual(cfg["deadline_scope"], "group")
        cfg = self.load(deadline_scope=None)               # null -> default
        self.assertEqual(cfg["deadline_scope"], "group")

    def test_group_scope_requires_every_project_to_name_a_configured_group(self):
        projects = [{"label": "P01", "gitlab_id": 1, "framework": "wpf"}]
        with self.assertRaises(SystemExit) as ctx:
            self.load(projects=projects)
        self.assertIn("P01", str(ctx.exception))
        with self.assertRaises(SystemExit):
            self.load(projects=[{"label": "P01", "gitlab_id": 1, "group": "NOPE"}])
        with self.assertRaises(SystemExit):
            self.load(groups={"G01": {"due_dates": {}}})   # no gitlab_id

    def test_overrides_must_name_a_milestone_and_be_iso_dates(self):
        for bad in ({"M9": "2026-04-03"}, {"M1": "03/04/2026"}, {"M1": "2026-02-30"}):
            with self.assertRaises(SystemExit, msg=str(bad)):
                self.load(groups={"G01": {"gitlab_id": 11, "due_dates": bad}})

    def test_unknown_scope_is_rejected_and_project_scope_needs_no_groups(self):
        with self.assertRaises(SystemExit):
            self.load(deadline_scope="subgroup")
        cfg = self.load(deadline_scope="project", groups=None, projects=[{"label": "P01", "gitlab_id": 1, "framework": "wpf"}])
        self.assertEqual(cfg["deadline_scope"], "project")

    def test_shipped_example_config_is_valid_in_group_scope(self):
        cfg = br.load_config(os.path.join(os.path.dirname(__file__), "..", "experiment.example.yml"))
        self.assertEqual(cfg["deadline_scope"], "group")
        self.assertTrue(all(p["group"] in cfg["groups"] for p in cfg["projects"]))

    def test_manifest_records_scope_and_overrides_but_never_gitlab_ids(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        cfg = group_cfg(tmp)
        manifest = br.build_manifest(cfg, {"analyzer_repository_commit": "c"})
        rules = manifest["milestone_rules"]
        self.assertEqual((rules["deadline_scope"], rules["group_overrides"]), ("group", {"G02": {"M1": "2026-04-03"}}))
        self.assertIn("conflict", rules["group_rule"].lower())
        self.assertNotIn('"gitlab_id"', json.dumps(manifest["milestone_rules"]))


class GroupSelectionPersistence(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.cfg = group_cfg(self.tmp)
        self.paths = br.Paths(os.path.join(self.tmp, "exp1"))
        self.world = GroupWorld({"G01": group_resolution_for("G01"), "G02": group_resolution_for("G02")})

    def test_each_group_is_resolved_once_with_all_configured_projects_as_pilot_refs(self):
        br.resolve_selection(self.paths, self.cfg, self.world, [self.cfg["projects"][0]])        # --only P01
        self.assertEqual(self.world.resolve_calls, [("G01", {1: "P01", 2: "P02"})])               # P02 keeps its label although not selected

    def test_group_resolution_and_private_map_are_persisted_and_reused_on_resume(self):
        first = br.resolve_selection(self.paths, self.cfg, self.world, self.cfg["projects"])
        self.assertEqual(sorted(self.world.resolve_calls), [("G01", {1: "P01", 2: "P02"}), ("G02", {3: "P03"})])
        self.assertTrue(os.path.exists(self.paths.group_selection("G01")))
        private = br.read_json(self.paths.group_map)
        self.assertEqual(private["G01"], {"gitlab_id": 11, "members": {"P01": 1, "P02": 2}})
        self.assertNotIn("gitlab", json.dumps(br.read_json(self.paths.group_selection("G01"))))   # shareable file: no ids
        self.world.resolutions["G01"] = group_resolution_for("G01", due_date="2030-01-01")
        second = br.resolve_selection(self.paths, self.cfg, self.world, self.cfg["projects"])
        self.assertEqual(first, second)
        self.assertEqual(len(self.world.resolve_calls), 2)                                          # nothing recomputed

    def test_refresh_recomputes_group_resolutions(self):
        br.resolve_selection(self.paths, self.cfg, self.world, self.cfg["projects"])
        br.resolve_selection(self.paths, self.cfg, self.world, self.cfg["projects"], refresh=True)
        self.assertEqual(len(self.world.resolve_calls), 4)

    def test_per_group_override_is_handed_to_the_world(self):
        seen = {}
        orig = self.world.resolve_group

        def spy(label, group_cfg_, *a):
            seen[label] = group_cfg_.get("due_dates")
            return orig(label, group_cfg_, *a)
        self.world.resolve_group = spy
        br.resolve_selection(self.paths, self.cfg, self.world, self.cfg["projects"])
        self.assertEqual(seen, {"G01": None, "G02": {"M1": "2026-04-03"}})


class UnresolvedGroupsAreAccounted(unittest.TestCase):
    def test_conflicting_and_undated_groups_appear_in_the_accounting_with_their_reason(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        cfg = group_cfg(tmp)
        paths = br.Paths(os.path.join(tmp, "exp1"))
        world = GroupWorld({"G01": group_resolution_for("G01", status="conflicting_deadlines", due_date=None,
                                                         observed_dates={"2026-03-27": ["P01"], "2026-04-03": ["P02"]}),
                            "G02": group_resolution_for("G02", status="no_reliable_date", due_date=None, observed_dates={})})
        selection = br.resolve_selection(paths, cfg, world, cfg["projects"])
        for p in cfg["projects"]:
            br.run_project(paths, cfg, world, p, selection[p["label"]], False)
        rows = {r["project"]: r for r in br.accounting(paths, cfg)}
        self.assertEqual((rows["P01"]["status"], rows["P01"]["reason"]), ("not_selected", "conflicting_deadlines"))
        self.assertEqual((rows["P03"]["status"], rows["P03"]["reason"]), ("not_selected", "no_reliable_date"))
        self.assertEqual(world.checkouts, 0)


class SelectionOnlyReport(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.config = os.path.join(self.tmp, "experiment.json")
        cfg = {k: v for k, v in group_cfg(self.tmp).items() if k != "_text_sha256"}
        cfg["output_root"] = os.path.join(self.tmp, "results")
        cfg["analyzer"] = {"dll": os.path.join(self.tmp, "a.dll")}
        open(cfg["analyzer"]["dll"], "w").close()
        with open(self.config, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh)
        self.world = GroupWorld({
            "G01": group_resolution_for("G01", status="conflicting_deadlines", due_date=None,
                                        observed_dates={"2026-03-27": ["P01", "member-01"], "2026-04-03": ["member-02"]}),
            "G02": group_resolution_for("G02", status="no_reliable_date", due_date=None, observed_dates={}, members_without_match=["P03"])})

    def plan(self):
        out = io.StringIO()
        from unittest import mock
        env = {"analyzer_repository_commit": "c1", "python_pipeline_commit": "c1", "working_tree_dirty": False, "dotnet_sdk": "8"}
        with mock.patch.object(br, "capture_environment", lambda *a: env), contextlib.redirect_stdout(out):
            code = br.main(["plan", "--config", self.config], world_factory=lambda c, r: self.world)
        return code, out.getvalue()

    def test_plan_reports_conflicts_and_groups_without_a_date_explicitly(self):
        code, out = self.plan()
        self.assertEqual(code, 0)
        self.assertIn("G01 M1", out)
        self.assertIn("CONFLICTING_DEADLINES", out)
        self.assertIn("2026-03-27", out)
        self.assertIn("2026-04-03", out)
        self.assertIn("P01", out)
        self.assertIn("G02 M1", out)
        self.assertIn("NO_RELIABLE_DATE", out)
        self.assertIn("groups.<label>.due_dates", out)                  # tells the author how to resolve it
        self.assertRegex(out, r"unresolved.*2 of 2")

    def test_plan_lists_every_project_snapshot_and_never_checks_out_or_analyses(self):
        _code, out = self.plan()
        for label in ("P01", "P02", "P03"):
            self.assertIn(f"{label} M1: ", out)
        self.assertIn("conflicting_deadlines", out)
        self.assertEqual(self.world.checkouts, 0)

    def test_plan_writes_shareable_csv_reports(self):
        self.plan()
        derived = os.path.join(self.tmp, "results", "exp1", "derived")
        import csv
        with open(os.path.join(derived, "selection_groups.csv"), encoding="utf-8") as fh:
            groups = list(csv.DictReader(fh))
        self.assertEqual([(g["group"], g["milestone"], g["status"]) for g in groups],
                         [("G01", "M1", "conflicting_deadlines"), ("G02", "M1", "no_reliable_date")])
        self.assertIn("2026-03-27", groups[0]["observed_dates"])
        with open(os.path.join(derived, "selection_snapshots.csv"), encoding="utf-8") as fh:
            snaps = list(csv.DictReader(fh))
        self.assertEqual([(s["project"], s["status"]) for s in snaps],
                         [("P01", "conflicting_deadlines"), ("P02", "conflicting_deadlines"), ("P03", "no_reliable_date")])
        self.assertNotIn("gitlab", json.dumps(groups) + json.dumps(snaps))

    def test_resolved_groups_are_summarised_as_such(self):
        self.world.resolutions["G01"] = group_resolution_for("G01")
        self.world.resolutions["G02"] = group_resolution_for("G02")
        code, out = self.plan()
        self.assertIn("resolved", out)
        self.assertNotIn("CONFLICTING", out)
        self.assertRegex(out, r"unresolved.*0 of 2")

    def test_plan_shows_candidate_dates_vote_counts_excluded_projects_and_the_selected_date(self):
        record = dict(status="resolved", due_date="2026-04-03", origin="group_majority", valid_votes=3,
                      observed_dates={"2026-03-27": ["P01", "member-03"], "2026-04-03": ["P02", "member-01"]},
                      votes={"2026-03-27": ["P01"], "2026-04-03": ["P02", "member-01"]}, vote_counts={"2026-03-27": 1, "2026-04-03": 2},
                      ambiguous_projects={"member-03": ["2026-03-27", "2026-05-01"]}, warnings=["resolved by strict majority: 2026-04-03 has 2 of 3 valid votes"])
        self.world.resolutions["G01"] = group_resolution_for("G01", **record)
        self.world.resolutions["G02"] = group_resolution_for("G02")
        _code, out = self.plan()
        self.assertIn("G01 M1: RESOLVED", out)
        self.assertIn("[group_majority]", out)
        self.assertIn("votes 2 of 3", out)
        self.assertIn("2026-03-27: 1 (P01)", out)
        self.assertIn("2026-04-03: 2 (P02, member-01)", out)
        self.assertIn("excluded (ambiguous): member-03 (2026-03-27, 2026-05-01)", out)
        import csv
        with open(os.path.join(self.tmp, "results", "exp1", "derived", "selection_groups.csv"), encoding="utf-8") as fh:
            row = next(csv.DictReader(fh))
        self.assertEqual((row["status"], row["due_date"], row["origin"], row["valid_votes"]), ("resolved", "2026-04-03", "group_majority", "3"))
        self.assertIn("2026-04-03: 2 (P02, member-01)", row["votes"])
        self.assertIn("member-03", row["ambiguous_projects"])

    def test_a_group_without_a_majority_lists_the_votes_in_the_report(self):
        _code, out = self.plan()                                    # setUp: G01 conflicting
        self.assertIn("no strict majority", out)


class _LegacyBaseline(unittest.TestCase):
    """Helpers (no tests): runs the REAL baseline code (milestone_commit_finder.get_subgroup_milestone_date; its logic is byte-identical to f1de9ce, only the config
    loading differs) against the same fake GitLab data as the new resolver. Where the baseline is well defined the results must agree; where the
    baseline silently guessed, the new resolver must report instead."""

    @classmethod
    def setUpClass(cls):
        import importlib.util
        import textwrap
        cls.tmp = tempfile.mkdtemp()
        cfg = os.path.join(cls.tmp, "config.yml")
        with open(cfg, "w", encoding="utf-8") as fh:
            fh.write(textwrap.dedent("""
                gitlab: {url: 'https://gitlab.invalid/api/v4', group_id: '10', subgroup_id: '', token: 'unused'}
            """))
        old = os.environ.get("ANALYZER_CONFIG")
        os.environ["ANALYZER_CONFIG"] = cfg
        try:
            spec = importlib.util.spec_from_file_location("bulk_analyzer._baseline_copy", os.path.join(os.path.dirname(br.__file__), "milestone_commit_finder.py"))
            cls.legacy = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cls.legacy)           # isolated copy: the cached legacy module of other tests is untouched
        except ImportError as exc:                        # fuzzywuzzy / requests / yaml are legacy-pipeline dependencies
            raise unittest.SkipTest(f"legacy pipeline dependencies missing: {exc}")
        finally:
            if old is None:
                os.environ.pop("ANALYZER_CONFIG", None)
            else:
                os.environ["ANALYZER_CONFIG"] = old

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def baseline_date(self, api, keywords):
        """The baseline's group date for one milestone; ``keywords`` is one keyword or the list of title variants of that milestone."""
        from unittest import mock
        keywords = [keywords] if isinstance(keywords, str) else list(keywords)

        class Resp:
            def __init__(self, payload): self.payload, self.status_code = payload, 200
            def json(self): return self.payload

        def fake_get(url, headers=None, params=None):
            path = url.split("/api/v4", 1)[1].split("?", 1)[0]
            payload, _hdr = api(path, {"page": "1", **(params or {})})
            return Resp(payload)
        with mock.patch.object(self.legacy.requests, "get", fake_get):
            return self.legacy.get_subgroup_milestone_date(11, keywords)

    def new_date(self, api, key="M1", regex=r"^Prototype I$"):
        return resolve(api, milestones=[{"key": key, "title_regex": regex}]).milestones[key]

class BaselineDifferential(_LegacyBaseline):
    """Well-defined and ill-defined baseline cases against the new resolver (same fake GitLab data)."""

    def test_agreement_with_the_baseline_where_the_baseline_is_well_defined(self):
        scenarios = {
            "inherited by projects without a milestone": FakeApi(group_projects={11: [101, 102]}, milestones={101: [ms("Prototype I", "2026-03-27")], 102: []}),
            "member in a direct subgroup": FakeApi(subgroups={11: [111]}, group_projects={11: [101], 111: [102]},
                                                   milestones={101: [], 102: [ms("Prototype I", "2026-03-27")]}),
            "several agreeing projects": FakeApi(group_projects={11: [101, 102, 103]},
                                                 milestones={i: [ms("Prototype I", "2026-03-27")] for i in (101, 102, 103)}),
            "other milestones are ignored": FakeApi(group_projects={11: [101]}, milestones={101: [ms("Retrospective", "2026-01-01"), ms("Prototype I", "2026-03-27")]}),
        }
        for name, api in scenarios.items():
            with self.subTest(name):
                self.assertEqual(self.baseline_date(api, "Prototype I"), "2026-03-27")
                self.assertEqual(self.new_date(api)["due_date"], "2026-03-27")

    def test_group_without_any_date_baseline_skipped_it_silently_new_code_reports_it(self):
        api = FakeApi(group_projects={11: [101, 102]}, milestones={101: [ms("Retrospective", "2026-01-01")], 102: []})
        self.assertIsNone(self.baseline_date(api, "Prototype I"))                    # baseline: group dropped, a console line only
        self.assertEqual(self.new_date(api)["status"], "no_reliable_date")

    def test_conflicting_dates_baseline_picked_one_silently_new_code_reports_the_conflict(self):
        api = FakeApi(group_projects={11: [101, 102]}, milestones={101: [ms("Prototype I", "2026-04-03")], 102: [ms("Prototype I", "2026-03-27")]})
        self.assertEqual(self.baseline_date(api, "Prototype I"), "2026-04-03")       # first of the equal scores wins (strict >): an arbitrary pick
        record = self.new_date(api)
        self.assertEqual((record["status"], record["due_date"]), ("conflicting_deadlines", None))
        self.assertEqual(sorted(record["observed_dates"]), ["2026-03-27", "2026-04-03"])

    def test_fuzzy_title_matching_of_the_baseline_confuses_prototype_I_and_II(self):
        # partial_ratio("prototype ii", "prototype i") == 100: the first project's "Prototype II" date is taken for "Prototype I"
        api = FakeApi(group_projects={11: [101, 102]}, milestones={101: [ms("Prototype II", "2026-05-01")], 102: [ms("Prototype I", "2026-03-27")]})
        self.assertEqual(self.baseline_date(api, "Prototype I"), "2026-05-01")       # wrong milestone's date
        self.assertEqual(self.new_date(api)["due_date"], "2026-03-27")


class BaselineKeywordListsCollapseMilestones(_LegacyBaseline):
    """Characterisation of the baseline with the REAL keyword lists of config.example.yml (the fuzzy matching of the old pipeline).
    Evidence on synthetic titles modelled on the example; whether the actual course data triggered it depends on the real milestone titles."""

    def keyword_lists(self):
        import yaml
        path = os.path.join(os.path.dirname(br.__file__), "config.example.yml")
        with open(path, encoding="utf-8") as fh:
            return yaml.safe_load(fh)["gitlab"]["milestone_keywords"]

    def test_both_prototypes_receive_the_date_of_whichever_is_listed_first(self):
        listing_orders = {
            "I first": [ms("Prototípus I", "2026-03-27"), ms("Prototípus II", "2026-05-01"), ms("Kész termék", "2026-06-12")],
            "II first": [ms("Prototípus II", "2026-05-01"), ms("Prototípus I", "2026-03-27"), ms("Kész termék", "2026-06-12")],
        }
        expected_wrong = {"I first": ["2026-03-27", "2026-03-27", "2026-06-12"], "II first": ["2026-05-01", "2026-05-01", "2026-06-12"]}
        regexes = br.load_config(os.path.join(os.path.dirname(br.__file__), "experiment.example.yml"))["milestones"]
        for order, titles in listing_orders.items():
            api = FakeApi(group_projects={11: [101]}, milestones={101: titles}, page_size=100)
            with self.subTest(order):
                self.assertEqual([self.baseline_date(api, kw) for kw in self.keyword_lists()], expected_wrong[order])     # M1 == M2: one of them is wrong
                new = resolve(api, milestones=regexes).milestones
                self.assertEqual([new[k]["due_date"] for k in ("M1", "M2", "M3")], ["2026-03-27", "2026-05-01", "2026-06-12"])


class RealWorldGroupScope(unittest.TestCase):
    """GitLabWorld.resolve_group / select_in_group against the fake GitLab (the stub world above bypasses them)."""

    def test_inheritance_end_to_end_with_persistence_and_no_ids_in_shareable_files(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        api = FakeApi(group_projects={11: [101, 102, 4242]},
                      milestones={101: [ms("Prototype I", "2026-03-27")], 102: [], 4242: [ms("Prototype I", "2026-03-27")]},
                      commits={(101, CUT_0327): "c101", (102, CUT_0327): "c102"})

        class W(br.GitLabWorld):
            def __init__(self): pass
            def _get(self, path, params): return api(path, params)
        cfg = group_cfg(tmp, groups={"G01": {"gitlab_id": 11}},
                        projects=[{"label": "P01", "gitlab_id": 101, "group": "G01"}, {"label": "P02", "gitlab_id": 102, "group": "G01"}])
        paths = br.Paths(os.path.join(tmp, "exp1"))
        selection = br.resolve_selection(paths, cfg, W(), cfg["projects"])
        p01, p02 = selection["P01"][0], selection["P02"][0]
        self.assertEqual((p01["status"], p01["commit_sha"], p01["deadline_origin"], p01["cutoff_utc"]), ("selected", "c101", "own_milestone", CUT_0327))
        self.assertEqual((p02["status"], p02["commit_sha"], p02["deadline_origin"]), ("selected", "c102", "inherited_from_group"))
        group_file = json.dumps(br.read_json(paths.group_selection("G01")))
        for private_id in ("4242", "101", "102"):                                           # the shareable group record holds refs, never ids
            self.assertNotRegex(group_file, rf"(?<!\d){private_id}(?!\d)", private_id)
        self.assertNotIn("gitlab", group_file + json.dumps(selection))
        self.assertEqual(br.read_json(paths.group_map)["G01"]["members"], {"P01": 101, "P02": 102, "member-01": 4242})
        # the commit searches used the persisted resolution: deadlines were not re-read for the second project
        milestone_reads = [p for p, _q in api.calls if p.endswith("/milestones")]
        self.assertEqual(sorted(milestone_reads), sorted({f"/projects/{i}/milestones" for i in (101, 102, 4242)}))


class Candidates(unittest.TestCase):
    def test_candidates_resolve_the_deadline_per_practical_group_and_print_ids_only(self):
        api = FakeApi(subgroups={10: [11]}, group_projects={11: [101, 102]},
                      milestones={101: [ms("Prototype I", "2026-03-27")], 102: []},
                      commits={(101, CUT_0327): "a", (102, CUT_0327): "b"})

        class W(br.GitLabWorld):
            def __init__(self): pass
            def _get(self, path, params):
                if path.endswith("/languages"):
                    return {"C#": 80.0}, {}
                return api(path, params)
        groups, projects = W().candidates(10, MS[:1], TZ)
        self.assertEqual(groups, [{"group_gitlab_id": 11, "members": 2, "M1": "resolved", "M1_due": "2026-03-27"}])
        self.assertEqual([(p["gitlab_id"], p["group_gitlab_id"], p["M1"], p["distinct_commits"]) for p in projects],
                         [(101, 11, "selected", 1), (102, 11, "selected", 1)])

    def test_a_course_group_without_subgroups_is_itself_the_group(self):
        api = FakeApi(group_projects={10: [101]}, milestones={101: [ms("Prototype I", "2026-03-27")]}, commits={(101, CUT_0327): "a"})

        class W(br.GitLabWorld):
            def __init__(self): pass
            def _get(self, path, params):
                return ({"C#": 1.0}, {}) if path.endswith("/languages") else api(path, params)
        groups, _projects = W().candidates(10, MS[:1], TZ)
        self.assertEqual([g["group_gitlab_id"] for g in groups], [10])

    def test_conflicts_are_visible_in_the_candidates_overview(self):
        api = FakeApi(subgroups={10: [11]}, group_projects={11: [101, 102]},
                      milestones={101: [ms("Prototype I", "2026-03-27")], 102: [ms("Prototype I", "2026-04-03")]})

        class W(br.GitLabWorld):
            def __init__(self): pass
            def _get(self, path, params):
                return ({"C#": 1.0}, {}) if path.endswith("/languages") else api(path, params)
        groups, projects = W().candidates(10, MS[:1], TZ)
        self.assertEqual(groups[0]["M1"], "conflicting_deadlines")
        self.assertTrue(all(p["M1"] == "conflicting_deadlines" for p in projects))


if __name__ == "__main__":
    unittest.main()

# EXPERIMENT_PROTOCOL — pilot (5–10 projects × 3 milestones), then full experiment

Status: **pilot prepared, NOT run** (the sandbox cannot reach the course GitLab). The full experiment is **not** started and needs your approval of the pilot report and of the dataset scope (semesters, groups). Tool/pipeline state: analyzer **1.2.0**; see `IMPLEMENTATION_CHANGES.md` §7 for the exact commit and test results. Nothing below was run against real student data; the end-to-end path (clone → checkout → build → analyze → `metrics.json` → `run.json` → accounting → offline calibration → integrity check) was rehearsed on a synthetic two-commit repository (`IMPLEMENTATION_CHANGES.md` §4.6).

## 1. What the pilot must answer
1. Does acquisition work (clone by token, checkout of exactly the selected commit, build/restore per framework)?
2. Are the milestone snapshots right? (title regexes match the real titles; deadline-day commits included; `until` filters committer date — verify on 2–3 projects by comparing `committed_date` with the GitLab UI; duplicate commits across milestones)
3. Health: share of runs `complete` / `partial` (compile errors) / `failed`, by framework and cause (`compilation.error_ids`, `run.json.reason`).
4. Instrument checks on real code: generated-code exclusion on WPF/Avalonia `*.g.cs`; unresolved-type share of Class Coupling (`unresolved_types`) in Unity/Godot projects; LCOM4 vs event-handler wiring (**investigation only**, no redefinition **[D]**); MI/CC/Bumpy distributions (zeros, saturation at 10, `mi_unclamped` < 0).
5. Integrity: `integrity = ok` for every run (metrics.json reproduces the XML diagnostics exactly).
6. Cost: wall-clock per snapshot, disk, memory (decides worker count for the full run).

## 2. Required inputs and environment (blockers if missing)
| Need | Detail |
|---|---|
| Machine | .NET SDK 8 (the pilot machine used **8.0.428**; analyzer `net8.0`, Roslyn **5.6.0**; student projects may need others — the helper installs missing SDKs only if `DOTNET_INSTALL_SCRIPT` exists, otherwise it warns and continues), Python ≥ 3.10 (3.11+ recommended; `pip install tzdata` on Windows), git, ~2 GB free per project clone, network to GitLab and NuGet. Docker is **not** required for the pilot (the Docker orchestrator is not used; see `RESEARCH_AUDIT.md`). |
| MSBuild | `analyzer.msbuild_path` = the **.NET 8 SDK directory** (contains `MSBuild.dll`, e.g. `C:/Program Files/dotnet/sdk/8.0.428`). Select it explicitly; `preflight` warns when it is unset (instance selection is part of the Roslyn issue 82931 failure seen on Unity solutions). |
| Unity (only for Unity projects) | The Unity Editor for every Unity snapshot (`ProjectSettings/ProjectVersion.txt`; P01 needed 6000.1.15f1, P02 needs 6000.3.7f1), installed via Unity Hub and licensed on the machine; set `unity.editor_path_template` (or `unity.editors`). **Selection (`unity.version_policy`, default `newer_patch_same_family`)**: the exact version if installed, otherwise the closest newer stable patch of the same major.minor family (6000.3.7f1 → 6000.3.31f1); never a downgrade, never another family, never a beta; `exact` disables it. Substitutions are recorded (requested/actual/reason) and are a threat to validity (`THREATS_TO_VALIDITY.md` T-U1). No usable Editor ⇒ recorded failure (`unity_editor_not_installed`), never synthetic generation. Run Unity snapshots with `--workers 1` (the first import of a project takes minutes and Editors compete for the licence). |
| GitLab | API base URL (`…/api/v4`), a token with `read_api` + `read_repository` in the **environment variable `GITLAB_TOKEN`** (never in files/args), the group id. |
| Projects | 5–10 GitLab project ids. Criteria: ≥ 1 project each of WPF, Avalonia, Unity, Godot, MonoGame (as available); all three milestones present (`candidates` shows it); include **one project with known compile problems** and **one with a missing milestone** to exercise failure accounting; mix of project sizes; different groups. **Decision for you:** the ids. |
| Milestone titles | The shipped regexes follow the title variants in `config.example.yml` (Prototípus/Prototype I, II; Kész termék/Final product; Mérföldkő II–IV). Adjust if the real titles differ — `plan` reports every mismatch. |
| Legacy config | **No longer needed** (since 1.3.0 the batch runner does not import the legacy `analyzer.py`). Only `unity.fallback: synthetic` loads it lazily; `preflight` then requires `config.yml`. The legacy modules now find `config.yml` themselves (`ANALYZER_CONFIG` → `./config.yml` → `bulk_analyzer/config.yml` → repository root) and resolve `analyzer.{solution_dir,project_dir,msbuild_dir}` relative to the config file when they do not exist relative to the working directory. |

## 3. Commands (run from the repository root)
```bash
# 0. get exactly this code and record the commit (the manifest records it, and warns if the tree is dirty)
git fetch origin claude/peaceful-allen-9ozqix && git checkout claude/peaceful-allen-9ozqix && git rev-parse HEAD
```
```bash
# 1. build + verify the instrument (expect: 203 C# tests, 207 Python tests, all passing; the Python integration tests need the Release build)
dotnet build CodeMetricsAnalyzer/CodeMetricsAnalyzer.sln -c Release
dotnet test  CodeMetricsAnalyzer/CodeMetricsAnalyzer.sln
pip install -r bulk_analyzer/requirements.txt tzdata
python -m unittest discover -s bulk_analyzer/tests -t .
```
```bash
# 2. configuration (gitignored; edit it). Use a NEW experiment_id for every rerun (the manifest refuses a changed workflow under an existing id).
cp bulk_analyzer/experiment.example.yml experiment.yml     # set experiment_id (e.g. pilot-2026-12-r2), gitlab.url, projects, analyzer.dll,
                                                            # analyzer.msbuild_path (.NET 8 SDK dir), the unity: block (editor_path_template, fallback: none) and,
                                                            # NEW: `groups:` (GitLab id of each practical group) + a `group:` label on every project (section 3a)
export GITLAB_TOKEN='...'                                   # PowerShell: $env:GITLAB_TOKEN = '...'  (read once, then removed from the process environment)
```
```bash
# 2b. check machine + configuration BEFORE touching GitLab (no network, no token needed). Errors stop the run; warnings are listed.
python -m bulk_analyzer.batch_runner preflight --config experiment.yml
```
```bash
# 3. choose projects. <COURSE_GROUP_ID> = the course group whose direct subgroups are the practical groups (no subgroups: the group itself).
#    Prints, per practical group, its GitLab id and the deadline resolution of every milestone (resolved / conflicting_deadlines / no_reliable_date),
#    then every member project with its C# share and snapshot status. Ids only - no names. Put the group ids into `groups:` of experiment.yml.
python -m bulk_analyzer.batch_runner candidates --config experiment.yml --group <COURSE_GROUP_ID>
```
```bash
# 4. SELECTION-ONLY REPORT: resolves the group deadlines and the commits, writes manifest + selection + derived/selection_{groups,snapshots}.csv,
#    clones/builds/analyses NOTHING. READ THIS OUTPUT (section 3a) before step 5.
python -m bulk_analyzer.batch_runner plan --config experiment.yml
```
```bash
# 5. the pilot (resumable: re-running the same command continues; add --retry-failed to retry failures; --only P01,P02 to restrict)
#    `run` repeats the preflight and refuses to start on errors. Keep --workers 1 while Unity snapshots are included.
python -m bulk_analyzer.batch_runner run --config experiment.yml --workers 1
```
```bash
# 6. accounting + integrity + offline calibration tables (no analyzer re-run)
python -m bulk_analyzer.batch_runner report --config experiment.yml
python -m bulk_analyzer.offline_calibration --runs results/<experiment_id>/raw --out results/<experiment_id>/derived/calibration --skip-reused
```

## 3a. Group-level deadlines and the selection-only report (since 2026-12-20)
The deadline of a milestone is a property of the **practical group**, not of one project (restores the baseline `get_subgroup_milestone_date` /
`get_milestone_commits` of `f1de9ce`, which resolved one date per group and applied it to every member; a project without its own milestone
inherited it). `deadline_scope: group` (default) does the same, with these differences:

| Situation in a practical group | Baseline (`milestone_commit_finder.py`) | `deadline_scope: group` |
|---|---|---|
| members agree on the date (some members have no milestone) | that date for all members | same; each snapshot records `deadline_origin` = `own_milestone` / `inherited_from_group` |
| members disagree | the best-scoring project's date, first one on ties — **silently** | **strict majority** (> 50% of the valid votes, one vote per project) selects that date, reported with all candidate dates, vote counts and dissenters; **no strict majority** (e.g. a tie): `conflicting_deadlines`, **no commit is selected** |
| no member has a valid vote | group skipped, one console line | `no_reliable_date`: reported; **no commit is selected** |
| title matching | fuzzy `partial_ratio > 70` (scores "Prototype I" = 100 against "Prototype II") | anchored regular expressions (`milestones[].title_regex`) |
| cut-off | commits `until` 00:00 of the due date (deadline day excluded) | end of the due day (23:59:59) in `timezone`, converted to UTC; default branch pinned |
| members | group's projects + projects of its direct subgroups | same (explicit `include_subgroups=false`; deeper subgroups ignored; all pages read) |

**Voting rule (author decision 2026-12-20, D-39):** every project with a *valid, unambiguous* date for the milestone casts **one** vote. Duplicate
entries with the same date count once. A project whose matching milestones carry **several different dates** is *ambiguous*: it is excluded from the
vote and listed (`ambiguous_projects`). Projects without a matching milestone, with a milestone without (valid) due date, or outside the group do not
vote and do not dilute the majority. One distinct voted date: it is the deadline (`group_consensus`). Several: the date with **more than 50% of the
valid votes** wins (`group_majority`; 2 of 3, 3 of 5, 3 of 4 — but not 1 of 2, 2 of 4 or 2 of 5 with a 2-2-1 split). The selected date applies to every
member; a dissenting project is analysed at the group's deadline, flagged `deadline_origin = group_deadline_over_own_date`. **An explicit due date in
the config (`groups.<label>.due_dates`, or the per-milestone `due_date`) always takes precedence over any vote.**

Reliability warnings (reported, nothing is changed): a date resting on a **single** member project; consecutive milestone dates that do not increase.
A strict-majority resolution always carries a warning naming the dissenting dates and projects. A configured project that is not a member of its configured group is `project_not_in_group` (it never receives that group's date).

`plan` prints, per group and milestone, `RESOLVED` (with `[group_consensus]`, `[group_majority]` + votes, or an override) / `CONFLICTING_DEADLINES` / `NO_RELIABLE_DATE`, the candidate dates with vote counts and voters, the projects excluded as ambiguous and the selected date, then every
project snapshot, then a summary line (`unresolved group deadlines: n of m`). It also writes `derived/selection_groups.csv` and
`derived/selection_snapshots.csv` (`selection_groups.csv` has `votes`, `valid_votes`, `ambiguous_projects`; pseudonymous labels and member refs only; GitLab ids stay in `private/`). `run` records unresolved snapshots as
`not_selected` with the status as reason, so the accounting is complete.

**A tie, a split without strict majority or a missing date is your decision, never the runner's**: add the deadline explicitly to the config
(`groups.<label>.due_dates.<milestone>: 'YYYY-MM-DD'`, e.g. from the course schedule). It is recorded in the manifest and the observed dates stay in the
report. Because the config hash is part of the manifest, re-plan under a **new `experiment_id`** (or delete `results/<id>/` while no run exists yet).
No earliest/latest rule exists; the only automatic rule is the strict majority above (Q-G1, D-36 → D-39 in `RESEARCH_DECISIONS.md`).

## 3b. Continuing the pilot without mixing pipeline versions (since 2026-12-20)
Every `run.json` now records the pipeline identity (commit, dirty flag, workflow hash). Results may be pooled only if these are identical, and `run` enforces it. **Every new commit — also documentation-only — is a new pipeline version**, so the experiment you started with an earlier commit cannot be continued; this is intended.

**Recommended (clean): a new experiment id for the whole pilot; the previous one stays untouched as evidence.**
```bash
# 1. the pipeline version you will use: the pushed branch tip, clean tree (a dirty tree is recorded as a different pipeline)
git fetch origin claude/peaceful-allen-9ozqix && git checkout claude/peaceful-allen-9ozqix && git pull --ff-only
git status --porcelain            # must print nothing
git rev-parse HEAD                # note it; it is recorded in manifest.json and every run.json
dotnet build CodeMetricsAnalyzer/CodeMetricsAnalyzer.sln -c Release
python -m unittest discover -s bulk_analyzer/tests -t .      # expect 159 tests OK
```
```bash
# 2. experiment.yml: copy your previous one, change ONLY experiment_id (e.g. pilot-2026-12-r3) and add the new unity.version_policy line
#    (keep: unity.fallback: none, the same projects, milestones, timezone, analyzer.msbuild_path, editor_path_template). Do not edit anything else.
python -m bulk_analyzer.batch_runner preflight --config experiment.yml     # expect an 'info' line listing your installed Editors (e.g. 6000.3.31f1)
python -m bulk_analyzer.batch_runner plan      --config experiment.yml     # compare the commits with the previous experiment's selection/*.json
python -m bulk_analyzer.batch_runner run       --config experiment.yml --workers 1
python -m bulk_analyzer.batch_runner report    --config experiment.yml     # expect NO "mixed pipeline" warning; P02 rows: unity_version_substituted=True
```
* **Interrupted run:** repeat the same `run` command with the same checkout (same commit, clean tree): it resumes. If you changed the checkout in between, `run` refuses and prints which snapshots came from another pipeline.
* **Reusing finished runs of the previous experiment** (e.g. P01) is *not* supported without mixing. `--allow-mixed-pipeline` exists, writes an override record into the manifest and the report then warns; such results must not be pooled. The P01/M3 equality you verified (5 projects, 0 errors, 443/71 entities, 124 diagnostics) is the acceptance check: the new experiment must reproduce it, which also shows that the pipeline change did not alter an exact-version snapshot.
* Never pool across experiment ids unless `manifest.environment.analyzer_repository_commit`, `dirty` and `workflow_sha256` of both are identical.


## 3c. Offline RQ1/RQ2 analysis of existing exports (`bulk_analyzer/paper_results.py`, since 2026-12-20)

Reads only `<runs>/<repo>/<milestone>/metrics.json` (+ `run.json`); no analyzer, GitLab or network access; metric definitions and configured thresholds are untouched.

```bash
python -m bulk_analyzer.paper_results --runs results/study-2026-spring-r1/raw --out results/study-2026-spring-r1/derived/paper-results
```

- **Datasets:** complete snapshots (metrics.json and run.json both `complete`) for descriptive tables; repositories with complete M1, M2 and M3 for longitudinal tables; complete M3 snapshots for the final-milestone scope. Expected counts 145 / 45 / 49 are validated first; a mismatch prints `MISMATCH`, writes nothing and exits with 2 (`--allow-count-mismatch` writes the tables with a banner in `RESULTS.md`; `--expect-snapshots/--expect-longitudinal/--expect-final` change the expectations).
- **Thresholds:** `reference` = effective thresholds and LCOM size policy read from each export (exports with different configurations are each judged by their own; the configurations are listed in `thresholds_used.csv`). `alternative` (exploratory): Bumpy 2, FPC 4, LCOM4 4, LCOM5 1.0, MI 55, CC 8, Coupling 25; the LCOM size policy stays the export's. Violation = strict `>` (MI: strict `<`); `not_applicable`, `failed` and missing metrics are never zero and never in a denominator.
- **Denominators:** every rate table lists eligible entities (measured, and for LCOM size-eligible), violating entities, the pooled entity rate, and the repository-equal-weight statistics (mean/median of per-repository rates over repositories with a defined rate; a repository's rate over milestones is the mean of its snapshot rates).
- **RQ2:** the same 45 repositories at every milestone; per-repository percentage-point changes (M1→M2, M2→M3, M1→M3) with an exploratory exact sign test; matched-entity transitions (never / newly / persistently / no longer flagged) per metric and `any_metric`; introduced, removed and ambiguous-key entities are reported separately (`rq2_entity_turnover.csv`, `rq2_turnover_flagged.csv`) and are never counted as "no longer flagged"; entities whose key occurs twice in a snapshot are excluded from matching and counted (`identifier_uniqueness.csv`); identical consecutive snapshots (same commit or identical export) are flagged per repository pair.
- **Anonymity:** repositories get stable codes `R001…` (rank of SHA-256(salt|label)); entity ids, names, file names, project names and repository labels are not written. The code-to-label map is only written with `--private-map PATH` (keep it outside the repository). `manifest.json` records file hashes, an input digest, the salt, the command and the timestamp.
- **Limitations:** listed in `RESULTS.md` (`LIMITATIONS` in the script): complete-only selection bias; repeated measures and nesting (descriptive, no inference except the exploratory sign test); pooled vs repository weighting; unvalidated thresholds; matching by documentation id (renames appear as removed + introduced; a disappearing flag is not proof of improvement); identical snapshots; LCOM eligibility; different entity universes and Unity vs dotnet builds.
- **Verification so far:** 33 tests with hand-derived expectations on synthetic fixtures (`bulk_analyzer/tests/test_paper_results.py`). Not yet run on the real exports.

## 4. Expected outputs (`results/<experiment_id>/`, see `DATA_DICTIONARY.md`)
`manifest.json` · `selection/<label>.json` · `raw/<label>/<M1|M2|M3>/{metrics.json,diagnostics.xml,run.json}` · `private/id_map.json` (never publish) · `derived/accounting.csv` (**one row per configured project × milestone**, 3 × #projects rows; statuses `complete|partial|failed|not_selected|not_run`; column `integrity`) · `derived/calibration/{threshold_sweep.csv,distribution_summary.json,run_accounting.csv}`.

**Send back for the pilot report** (no student code is needed): `manifest.json`, `derived/accounting.csv` (now with `generation_strategy`, `degraded`, `unity_version`), `derived/calibration/*`, the `status`/`reason`/`generation` (without `tail` fields) of each `run.json`, the `plan` and `preflight` console output, and wall-clock/disk observations. Do not send `raw/` or `private/` unless you decide to; `raw/` contains student-authored identifiers and relative file paths.

## 5. Go / no-go criteria for the full experiment (proposed; yours to change)
* every configured project × milestone has a row; no `not_run`; every `failed`/`not_selected` has a categorised reason;
* `integrity = ok` for all runs with both files;
* milestone commits spot-checked against the GitLab UI (≥ 2 projects) and the deadline-day rule confirmed;
* `partial` runs understood (which compile errors; share of entities in affected files via `--exclude-error-files`);
* resource profile known; failure categories either fixed or accepted as exclusions with a documented reason.

## 6. Full experiment (only after your approval)
Same commands with the full project list and a **new `experiment_id`** (the manifest refuses a changed configuration under an existing id); `--workers N` from the pilot's cost profile; semesters/groups = the scope **you** approve; `report` then `offline_calibration` (use `--milestone` and per-project tables, not only the pooled sweep: milestones are repeated measures of the same entities). Raw results are never rewritten; derived tables are regenerated from `raw/`. Threshold selection follows `THRESHOLD_ANALYSIS.md` §3 — on held-out projects/semester.

## 7. Known limitations of the runner (documented, not hidden)
* Projects without a `.sln/.slnx` are analysed only if exactly one `.csproj` exists; otherwise the run is `failed` (reason recorded) — a coverage gap, not a silent skip.
* Snapshots are the default branch at the deadline; work on other branches is not seen. `until` is assumed to filter by *committer* date (verify in the pilot).
* `--workers > 1` parallelises across projects only; each project's milestones run sequentially in one working directory.
* A rebuilt/updated analyzer between invocations does not invalidate finished runs; it is logged in `manifest.environment_changes_on_resume` and `analyzer_version` per run — use a new experiment id when the analyzer changes.
* `public_project_analyzer.py`, the Docker orchestrator and the legacy `analyzer.py`/`method_analyzer.py` flows are unchanged and are not part of this protocol.
* **Unity** (1.3.0): validated by hand on one project (P01/M3, Editor 6000.1.15f1, Windows); the automated Editor invocation is covered only by tests with a stand-in editor script (paths, exit codes, generated solution checks, credential-free environment), not by a real Editor — **the pilot rerun is its first real validation**. The command line is exactly the author's manually validated sequence `-batchmode -nographics -projectPath <abs> -executeMethod UnityEditor.SyncVS.SyncSolution -logFile <abs> -quit` (no other flags; `unity.extra_args` stays empty).
* Every Unity snapshot is imported from scratch (`git clean -ffdx` removes `Library/` by design: stale DLLs were a pilot failure cause). Expect minutes per snapshot; identical commits across milestones are still analysed once.
* A Unity repository with several Unity projects: only the shallowest is analysed; the others are listed in `generation.unity.other_unity_projects_ignored`.
* Editor-generated solutions contain Unity's own assemblies (`Assembly-CSharp`, `Assembly-CSharp-Editor`, asmdef projects, possibly package projects): which of them count as "student code" is **not** filtered here (same as the manual P01/M3 run: 5 projects); compare per-project summaries in `run.json.metrics_summary` before pooling.
* Not covered at all: Godot/MonoGame specifics beyond the generic `.sln` path, LFS-stored assets (git-lfs would need its own credential handling — none is provided to child processes).
* Version-controlled `*.sln/*.csproj` in the Unity project root are kept (as in the validated manual run). If the Editor leaves a committed solution untouched it is still analysed, with a warning in `generation.unity.warnings` / `accounting.csv`; check those rows against the editor-generated expectation before pooling.* **Patch substitution** (T-U1): a substituted Editor patch can change the generated projects (defines, references) and therefore possibly measured values; filter/report `unity_version_substituted` and run pooled analyses with and without those snapshots. The Editor may also upgrade `ProjectSettings/ProjectVersion.txt` and, in principle, rewrite `.cs` files in the **local** copy (student repositories are never modified; pushing from the clones is disabled); this is recorded in `generation.working_copy` and flagged for `.cs` files.
* **Group-level deadlines** (2026-12-20): validated only against a fake GitLab and against the baseline code run on the same fake data (`test_group_deadlines.py`); the real GitLab HTTP layer (pagination headers of the groups endpoints, `include_subgroups=false`, archived and shared projects, the `until` semantics) is first exercised by the pilot `candidates`/`plan`. Parent-group milestones (GitLab group milestones) are **not** read — as in the baseline — so a course that defines its deadlines only at group level will show `no_reliable_date`. Archived projects of a group are members (as in the baseline). `plan` writes the manifest: iterating on the config means a new experiment id.

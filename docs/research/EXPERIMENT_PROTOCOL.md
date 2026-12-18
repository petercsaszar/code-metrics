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
| Machine | .NET SDK 8 (analyzer `net8.0`; student projects may need others — the legacy helper only installs missing SDKs if `DOTNET_INSTALL_SCRIPT` exists, otherwise it prints a warning and continues), Python ≥ 3.10 (3.11+ recommended; `pip install tzdata` on Windows), git, ~2 GB free per project clone, network to GitLab and NuGet. Unity projects use the legacy built-in solution generator (no Unity editor). Docker is **not** required for the pilot (the Docker orchestrator is not used; see `RESEARCH_AUDIT.md`). |
| GitLab | API base URL (`…/api/v4`), a token with `read_api` + `read_repository` in the **environment variable `GITLAB_TOKEN`** (never in files/args), the group id. |
| Projects | 5–10 GitLab project ids. Criteria: ≥ 1 project each of WPF, Avalonia, Unity, Godot, MonoGame (as available); all three milestones present (`candidates` shows it); include **one project with known compile problems** and **one with a missing milestone** to exercise failure accounting; mix of project sizes; different groups. **Decision for you:** the ids. |
| Milestone titles | The shipped regexes follow the title variants in `config.example.yml` (Prototípus/Prototype I, II; Kész termék/Final product; Mérföldkő II–IV). Adjust if the real titles differ — `plan` reports every mismatch. |
| Legacy config | `bulk_analyzer/config.yml` (gitignored) must exist because the reused build helpers import it (copy `config.example.yml`; token may stay a dummy — the batch runner uses `GITLAB_TOKEN`; set `analyzer.msbuild_dir`/`project_dir` as for the legacy pipeline). |

## 3. Commands (run from the repository root)
```bash
# 0. get exactly this code and record the commit (the manifest records it, and warns if the tree is dirty)
git fetch origin claude/peaceful-allen-9ozqix && git checkout claude/peaceful-allen-9ozqix && git rev-parse HEAD
```
```bash
# 1. build + verify the instrument (expect: 203 C# tests, 45 Python tests, all passing)
dotnet build CodeMetricsAnalyzer/CodeMetricsAnalyzer.sln -c Release
dotnet test  CodeMetricsAnalyzer/CodeMetricsAnalyzer.sln
pip install -r bulk_analyzer/requirements.txt tzdata
python -m unittest discover -s bulk_analyzer/tests -t .
```
```bash
# 2. configuration (both files are gitignored; edit them)
cp bulk_analyzer/config.example.yml bulk_analyzer/config.yml
cp bulk_analyzer/experiment.example.yml experiment.yml     # set experiment_id, gitlab.url, projects (label + gitlab_id + framework), analyzer.dll path
export GITLAB_TOKEN='...'                                   # PowerShell: $env:GITLAB_TOKEN = '...'
```
```bash
# 3. choose projects: which projects of the group resolve all three milestones? (prints ids, C# share, milestone status — no names)
python -m bulk_analyzer.batch_runner candidates --config experiment.yml --group <GROUP_ID>
```
```bash
# 4. dry run: resolves milestones + commits, writes manifest + selection, clones/builds NOTHING. READ THIS OUTPUT before step 5.
python -m bulk_analyzer.batch_runner plan --config experiment.yml
```
```bash
# 5. the pilot (resumable: re-running the same command continues; add --retry-failed to retry failures; --only P01,P02 to restrict)
python -m bulk_analyzer.batch_runner run --config experiment.yml --workers 1
```
```bash
# 6. accounting + integrity + offline calibration tables (no analyzer re-run)
python -m bulk_analyzer.batch_runner report --config experiment.yml
python -m bulk_analyzer.offline_calibration --runs results/<experiment_id>/raw --out results/<experiment_id>/derived/calibration --skip-reused
```

## 4. Expected outputs (`results/<experiment_id>/`, see `DATA_DICTIONARY.md`)
`manifest.json` · `selection/<label>.json` · `raw/<label>/<M1|M2|M3>/{metrics.json,diagnostics.xml,run.json}` · `private/id_map.json` (never publish) · `derived/accounting.csv` (**one row per configured project × milestone**, 3 × #projects rows; statuses `complete|partial|failed|not_selected|not_run`; column `integrity`) · `derived/calibration/{threshold_sweep.csv,distribution_summary.json,run_accounting.csv}`.

**Send back for the pilot report** (no student code is needed): `manifest.json`, `derived/accounting.csv`, `derived/calibration/*`, the `status`/`reason` of each `run.json`, the `plan` console output, and wall-clock/disk observations. Do not send `raw/` or `private/` unless you decide to; `raw/` contains student-authored identifiers and relative file paths.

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

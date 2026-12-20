# PILOT_REPORT

**Status: pilot run 1 partly reported by the author (manual, legacy workflow, Windows); the automated rerun with the 1.3.0 batch runner has NOT been run.** Section A records what the author reported; nothing in it was observed in this sandbox. The template below is filled in from the rerun's `manifest.json`, `accounting.csv` and calibration tables.

## A. Findings of pilot run 1 (reported by the author; not independently verified)
Machine: Windows, .NET SDK 8.0.428, Unity Editor 6000.1.15f1. Verified by hand on project **P01, milestone M3** (commit `9415f77e4c`). The remaining projects/milestones of run 1 were not reported to me, so no counts for them are given.

| # | Finding | Evidence / status | Consequence in 1.3.0 |
|---|---|---|---|
| A1 | The pure-Python Unity solution generator (legacy `find_solution_file` fallback) produced **hundreds of compilation errors** | author-reported | Never used silently: only with `unity.fallback: synthetic`, recorded as `degraded` (D-26) |
| A2 | Unity Editor synchronisation failed at first because of **relative project paths** and **stale DLLs** left by earlier builds | author-reported; consistent with legacy code (`-projectPath` taken from a relative `repo_path`, shared clone, builds before the sync) | Absolute paths everywhere; per-snapshot `git clean -ffdx` + proof of a clean tree; no dotnet build before/after the Editor (D-27) |
| A3 | `MSBuildWorkspace` threw while opening the Unity solution; the exception is **consistent with Roslyn issue #82931**, fixed by PR #83477 | author's diagnosis; not reproduced here | Roslyn **5.6.0** (author commit `3b30c7d`); explicit .NET 8 `msbuild_path`, checked by `preflight` (D-25) |
| A4 | Successful analysis of the Editor-generated solution: **5 projects `complete`, 0 compilation errors, 443 method-level entities, 71 class-level entities, 124 diagnostics** | author-reported (manual workflow; analyzer built from `3b30c7d`, i.e. Roslyn 5.6.0 with the version string still `1.2.0`) | The rerun must reproduce these numbers for P01/M3 (acceptance check below); version string is now `1.3.0` |
| A5 | Required steps: clean checkout → Editor batch sync (exit 0) → **no** `dotnet build` of the generated solution → analyze with the upgraded analyzer and an explicit MSBuild path | author-validated | Implemented as the default Unity path (`generation.strategy = unity_editor_sync`) |

| A6 | **The automated P01/M3 run reproduces the manual result exactly**: 5 C# projects, 0 compilation errors, 443 method entities, 71 class entities, 124 diagnostics | author-reported (batch runner 1.3.0, exact Unity version installed) | Acceptance check below is **met** for P01/M3 (as reported; the pipeline commit of that run is the author's to state — it predates the `pipeline` record) |
| A7 | **P02 requests Unity 6000.3.7f1 for all three milestones; 6000.3.31f1 is installed** | author-reported | Editor patch policy `newer_patch_same_family` (D-31): P02 snapshots will run on 6000.3.31f1 and be recorded as substituted; threat T-U1 |
| A8 | **Milestone selection is group-level in the baseline** (one deadline per practical group, inherited by projects without their own milestone) — the Phase 2c runner resolved each project on its own | found by the author's review of `milestone_commit_finder.py` | restored as `deadline_scope: group` (D-35/D-36); conflicts and groups without a reliable date are reported, never guessed; `plan` is now the selection-only report (`EXPERIMENT_PROTOCOL.md` §3a). **Pilot results obtained with the project-level selection (pipeline `2f95b2a` and earlier) must not be pooled with group-level runs** |

**Acceptance check for the rerun (P01/M3, same commit):** `generation.strategy = unity_editor_sync`, `unity.version = 6000.1.15f1`, `unity.sync.exit_code = 0`, `dotnet_build.performed = false`, `metrics.json` status `complete`, 5 projects, 0 compile errors, 443 method + 71 class entities (`summary.method_entities` / `class_entities` summed over projects) and 124 diagnostics in `diagnostics.xml`. A difference is a finding to explain, not to adjust away.

## B. Rerun (1.3.0) — template
The rerun has to be executed on a machine with GitLab access, a licensed Unity Editor and the .NET 8 SDK (`EXPERIMENT_PROTOCOL.md` §3). No value below may be written before the corresponding output exists.

| Item | Value |
|---|---|
| Experiment id / analyzer commit / SDK | _from manifest_ |
| Projects (labels, frameworks) | _from experiment.yml_ |
| Selected commits per milestone | _from selection/*.json (labels only)_ |
| Attempted / complete / partial / failed / not_selected | _from accounting.csv_ |
| Failure categories (count) | _compile errors by id, restore, no solution, timeout, other_ |
| Integrity checks (`ok` / total) | |
| Milestone spot-check result | |
| Wall-clock per snapshot, disk, memory | |
| Findings on instrument behaviour (generated code, coupling unresolved share, LCOM4 event handlers, MI scale, Bumpy saturation) | |
| Remaining blockers / decisions for the author | |

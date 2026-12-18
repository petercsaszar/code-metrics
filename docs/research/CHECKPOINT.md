# CHECKPOINT — resume here

Last updated: 2026-12-18 · end of **Phase 2c — data-collection readiness** · branch `claude/peaceful-allen-9ozqix` · tool **v1.2.0**
Read order for a new session: this file → `RESEARCH_DECISIONS.md` (D-1…D-24) → `IMPLEMENTATION_CHANGES.md` §8 → `EXPERIMENT_PROTOCOL.md`.

## Done
- [x] Phase 1 audit (`RESEARCH_AUDIT.md`); Phase 2 metric audit M1–M12 + 49 synthetic experiments (`METRIC_VALIDATION.md`).
- [x] Phase 2b: baseline `analyzer-baseline-v1.0.0-f1de9ce` (**local tag only — push blocked by HTTP 403; recreate with `git tag analyzer-baseline-v1.0.0-f1de9ce f1de9ce && git push origin analyzer-baseline-v1.0.0-f1de9ce`**), LCOM4/partial/record/Bumpy fixes (1.1.0).
- [x] Phase 2c (1.2.0), author decisions D-17…D-24 implemented: generated-code exclusion; one CC convention; structured `--metrics-output` export (every metric, `value|not_applicable|failed`, entity ids, denominators, compile health, effective config + hash); one authoritative threshold file; offline calibration (`offline_calibration.py`); `snapshot_selection.py` + `batch_runner.py` (manifest, resume, retry, reuse, accounting, integrity check); process exit-code fix; legacy sweep/notebook deprecated.
- [x] Verification: C# **203/203**, Python **45/45**, 49 experiments 0 prediction mismatches; real-CLI and batch rehearsals on synthetic repos (details `IMPLEMENTATION_CHANGES.md` §8.2). **Not exercised: GitLab HTTP layer, Unity/Godot/MonoGame builds.**
- [x] Documentation: `METRIC_CONVENTIONS.md`, `DATA_DICTIONARY.md`, `THRESHOLD_ANALYSIS.md`, `EXPERIMENT_PROTOCOL.md` (pilot commands), `PILOT_REPORT.md` (template, **not run**).

## Open — needs the author
1. **Pilot inputs:** GitLab URL, `GITLAB_TOKEN`, group id, 5–10 project ids (+ framework labels), analyzer DLL path, a machine with .NET SDK 8 (`EXPERIMENT_PROTOCOL.md` §2–3).
2. Confirm real milestone titles (`plan` output) — regexes are modelled on `config.example.yml`.
3. OPEN-1 (which binary/commit the instructors ran) and OPEN-2 (paper's CC/MI/coupling from `Metrics.exe`?) — still unanswered; no new change is attributed to the instructors' version.
4. Provenance of the `10 + threshold` coupling offset (`7a98f16`) — author question; legacy code deprecated either way.
5. Push the baseline tag (see above); approve dataset scope (semesters/groups) only after the pilot.

## Open — investigate in the pilot / calibration (no code change now)
- `until` = committer vs author date; deadline-day rule on 2–3 projects vs GitLab UI.
- LCOM4 vs event-handler wiring (no redefinition); unresolved-type share of coupling (Unity/Godot); `*.g.cs` exclusion on WPF/Avalonia; MI scale/threshold review; Bumpy zeros/saturation; held-out calibration (`THRESHOLD_ANALYSIS.md` §3).
- Runner limits: default branch only; no `.sln/.slnx` ⇒ exactly one `.csproj` required; Docker/Unity-editor paths untouched; `public_project_analyzer.py` keeps its own third threshold set.

## Next
Run the pilot on your side → send back `manifest.json`, `derived/accounting.csv`, `derived/calibration/*`, `run.json` statuses, `plan` output → I fill `PILOT_REPORT.md` and propose go/no-go. **Full experiment only after your approval.** Remaining docs to write once data exist: `DATA_INTEGRITY.md`, `THREATS_TO_VALIDITY.md`, `EXPERIMENT_RESULTS.md`, `RESEARCH_EXTENSION_PROPOSALS.md` (Phase 6, deferred).

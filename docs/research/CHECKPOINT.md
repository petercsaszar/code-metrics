# CHECKPOINT — resume here

Last updated: 2026-12-15 · Branch `claude/peaceful-allen-9ozqix` @ `f1de9ce` + uncommitted `docs/research/*`.

## Done
- [x] Phase 1 — repo/environment audit (read-only). Details: `RESEARCH_AUDIT.md` (§1 architecture & data flow, §3 environment, §4 config/effective thresholds, §5 failure recording, §6 paper-vs-HEAD, §7 findings F1–F13, §8 carried hypotheses).
- [x] Previous paper read (`ICAI2026-pp81-95.pdf`; Table 1 thresholds confirmed: student 2/2/4/0.5/65/6/15 for Bumpy/FPC/LCOM4/LCOM5/MI/CC/Coupling).
- Not done on purpose: build, tests, any execution, any code change (Phase 7/8).

## Verified headline results
1. LCOM4 parse regression (F2, Critical) — regex test: only LCOM4 message fails to match.
2. Threshold sets conflict: C# `appsettings.json` 2/4/4/0.5/65/6/15 vs Python filter 5/4/7/0.3/65/5/21; C# FPC class default 2 ≠ file 4; Python only tightens (F3).
3. Paper's CC/MI/Coupling very probably came from Microsoft `Metrics.exe`; HEAD values are not comparable (F1).
4. No entity denominators; coupling counted as method; success ≠ valid analysis; resume overwrites results; `student_container_analyzer.py` likely broken (F4–F7).

## Open questions for the author (needed before Phase 2+)
- OPEN-1: Which commit/date/binary did the 4 instructors run? (repo has no tags.) Which commit produced the paper's figures?
- OPEN-2: Confirm the paper's CC/MI/class-coupling came from Microsoft.CodeAnalysis.Metrics (`Metrics.exe`).
- OPEN-3: Which GitLab instance/group(s) and semesters are in scope? Where can the pilot run (laptop / university server with .NET SDK + Docker + GitLab access)? The cloud sandbox cannot reach GitLab or install .NET.
- OPEN-4: Is the `f31c4a2` "correct metric bugs" commit the baseline you consider already-fixed, or should its diff be re-audited from scratch? (Planned: re-audit.)
- OPEN-5: May I commit/push `docs/research/` to `claude/peaceful-allen-9ozqix`? (Nothing pushed so far.)

## Next (Phase 2 — needs your approval; ~metric correctness audit)
Order by research risk: (1) read `f31c4a2` diff + MetricsHelper.cs; (2) LCOM4 edge direction, LCOM5 formula/range, partial-class coupling; (3) Bumpy Road region/normalisation; (4) CC/MI/Halstead definitions & comparator semantics; (5) check each against existing tests and write synthetic hand-computed cases (design only; implementation after approval). Output → `METRIC_VALIDATION.md`.
Then: Phase 3 (`THRESHOLD_ANALYSIS.md`), Phase 4 (`DATA_INTEGRITY.md`), … per the brief; stop after each.

## Draft priority map (provisional, from Phase 1 only)
- P0: F2 LCOM4 parse; F3 single threshold source + record thresholds in output; F4 compilation-health flag/exit semantics; F5 denominators + stable entity IDs (structured export of **all** metric values); F7 resume semantics; F8 milestone selection checks; F10 manifest/pinning; F11 calibration dataset & Kneedle parameters.
- P1: F6 container orchestration for method-level pipeline; F9 single LOC definition; F12 document pipeline B.
- P2/P3: F13 housekeeping; additional metrics (Phase 6).

## Pilot procedure (draft — to be run by you, after Phase 2/3 approvals; do NOT run full corpus)
```bash
# on a machine with .NET SDK 8+, Python 3.11+, git, cloc, GitLab access
python -m venv .venv && source .venv/bin/activate && pip install -r bulk_analyzer/requirements.txt
dotnet build CodeMetricsAnalyzer/CodeMetricsAnalyzer.sln && dotnet test CodeMetricsAnalyzer/CodeMetricsAnalyzer.sln   # baseline (Phase 7)
cp bulk_analyzer/config.example.yml bulk_analyzer/config.yml     # fill group_id; token via file stays gitignored
# select ~6 projects (2 WPF/Avalonia, 2 Unity, 1 Godot, 1 MonoGame) and restrict the group/subgroup accordingly
python -m bulk_analyzer.method_analyzer          # pipeline B; record wall time and failures
```
Pilot report template and acceptance checks: Phase 8.

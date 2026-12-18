# CHECKPOINT — resume here

Last updated: 2026-12-18 (end of **Phase 2b — implementation correction & regression validation**) · Branch `claude/peaceful-allen-9ozqix` (Phase 1 + 2 pushed; Phase 2b committed locally, push needs your approval). **Stopped here as instructed — no calibration, pilot or data collection started.**

## Done
- [x] Phase 1 — repo/environment audit (read-only). Details: `RESEARCH_AUDIT.md` (§1 architecture & data flow, §3 environment, §4 config/effective thresholds, §5 failure recording, §6 paper-vs-HEAD, §7 findings F1–F13, §8 carried hypotheses).
- [x] Previous paper read (`ICAI2026-pp81-95.pdf`; Table 1 thresholds confirmed: student 2/2/4/0.5/65/6/15 for Bumpy/FPC/LCOM4/LCOM5/MI/CC/Coupling).
- [x] Phase 2 — metric correctness audit. Results: `METRIC_VALIDATION.md` (findings M1–M12, verdict per metric, hand-derived regression-test spec, open decisions). Evidence: runnable experiments in `phase2_experiments/` + `expected_output_f1de9ce.txt` (49 experiments, real analyzers, synthetic code).
- Baseline run (early Phase 7 item): `dotnet test` = 80 passed / 0 failed / 0 skipped; warnings RS1030 x2, RS2000 x7. .NET SDK 8.0.134 was installed in the *sandbox* via apt (not part of the repo).
- Still not done on purpose: any analyzer/threshold/pipeline code change, Python pipeline execution, pilot (Phase 8).

## Phase 2b result (read `IMPLEMENTATION_CHANGES.md` first)
- [x] Baseline preserved (local tag `analyzer-baseline-v1.0.0-f1de9ce`); corrected tool = **v1.1.0**.
- [x] Tests written first and committed red (C# 69 of 97 new failing; Python 8 of 9 failing), then fixed → **C# 178/178, Python 9/9 pass** (SDK 8.0.134, Python 3.13.18).
- [x] Fixed (objective): LCOM4 order dependence · synthesised record members in LCOM4/LCOM5 · partial/generated type selection · coupling over all hand-written partial parts · CC catch-all switch-expression arm · Bumpy nesting hidden by using/lock/checked/unsafe/fixed/labeled · Python LCOM4 parsing · single threshold source (XML `<Configuration>`) · Python Bumpy `>` · coupling counted as class.
- [x] 49 synthetic experiments re-run: 18 changed / 31 unchanged / **0 mismatches** with the pre-registered predictions. Real-code diff (repo's own solution, 834 entities): 7 values changed.
- [x] [L] claims checked against secondary sources (`METRIC_VALIDATION.md` §7).
- **Provisional, needs your decision:** Bumpy Road per-statement unit (`99755f9`; up to ~3x higher scores for compact layouts, identical otherwise).
- **Not changed, needs your decision:** `IMPLEMENTATION_CHANGES.md` §6 (11 items: Bumpy status/constants, CC conventions, MI scale, LCOM5 guard, coupling variants/generated parts, FPC scope, event-handler edges, threshold values, ...).

## Revised plan (D-9)
1. **You:** approve/revert the provisional Bumpy change; answer §6 items that block calibration (MI scale, coupling variant, CC conventions); approve pushing the branch and the baseline tag; answer OPEN-1..3.
2. Phase 3 — threshold calibration & configuration audit (`threshold_analyzer.py` `10 + threshold`, Kneedle direction for MI, strict/non-strict operators, permissive-threshold completeness) on synthetic XML fixtures; recommend a procedure, do not set values.
3. Phase 4/7 — structured all-values export with stable entity ids, denominators, milestone selection tests (Python fixtures).
4. Phase 8 pilot (runs on your side: .NET + GitLab access) → Phase 9 full experiment after approval.

## Phase 2 headline results (see METRIC_VALIDATION.md)
1. LCOM4 depends on method declaration order (call edges one-way): same code gives 1, 2 or 3 components (EXP-1) — P0.
2. Records/record structs: compiler-synthesised methods become isolated LCOM4 components (7-8) and inflate LCOM5 — P0.
3. Partial types: if the "canonical" part (ordinal path order) is generated, the type is never analysed; coupling ignores code in non-canonical parts (3 vs 0) — P0.
4. Bumpy Road = custom heuristic; formatting-sensitive (one-line packing 0.21 -> 0.05), blind to nesting in lock/using/lambda/local functions, zero scores never emitted, saturates at 10; paper's thresholds were on a different scale — P0 decision.
5. MI formula/LOC/Halstead verified by hand; threshold 65 applied on the normalised 0-100 scale flags ordinary 9-statement methods (62.7) — P0 interpretation.
6. CC: switch statement default excluded but switch-expression discard counted (3 vs 4); patterns and/or, when-guards, ??= uncounted; expression-bodied properties/indexers/operators/destructors not analysed at all.
7. Class coupling counts all BCL/framework types and unresolved types; FPC ignores primary-constructor/indexer/operator parameters; LCOM5 can reach 2.0; small-class guard (k>=2,l>=1) does not prevent 1.0.
8. Test suite: 80 pass but written with the fixes (same commit), single-path-less helper, MI test copies the formula; no tests for the above.

## Verified headline results (Phase 1)
1. LCOM4 parse regression (F2, Critical) — regex test: only LCOM4 message fails to match.
2. Threshold sets conflict: C# `appsettings.json` 2/4/4/0.5/65/6/15 vs Python filter 5/4/7/0.3/65/5/21; C# FPC class default 2 ≠ file 4; Python only tightens (F3).
3. Paper's CC/MI/Coupling very probably came from Microsoft `Metrics.exe`; HEAD values are not comparable (F1).
4. No entity denominators; coupling counted as method; success ≠ valid analysis; resume overwrites results; `student_container_analyzer.py` likely broken (F4–F7).

## Open questions for the author (needed before Phase 2+)
- OPEN-1: Which commit/date/binary did the 4 instructors run? (repo has no tags.) Which commit produced the paper's figures?
- OPEN-2: Confirm the paper's CC/MI/class-coupling came from Microsoft.CodeAnalysis.Metrics (`Metrics.exe`).
- OPEN-3: Which GitLab instance/group(s) and semesters are in scope? Where can the pilot run (laptop / university server with .NET SDK + Docker + GitLab access)? The cloud sandbox cannot reach GitLab or install .NET.
- OPEN-4 (answered by audit): `f31c4a2` fixed some issues but introduced the LCOM4 message change, records/ctor/accessor scope and shipped tests written with the fixes; treated as untrusted baseline.
- OPEN-5: May I commit/push `docs/research/` to `claude/peaceful-allen-9ozqix`? (Nothing pushed so far.)

## Next — Phase 3 (threshold calibration & configuration audit; needs your approval)
Plan: (1) quantify F2/F3/F11 on synthetic XML (Python parse, filtering, `10+threshold`, Kneedle direction for MI) using fixtures, no GitLab needed; (2) confirm C# comparator per metric (all strict `>` / `<` except Python Bumpy `>=`); (3) show effect of 2-decimal rounding and zero-truncation on sweeps; (4) propose calibration protocol (percentiles/MAD/sensitivity, project-level hold-out) without choosing thresholds. Output -> `THRESHOLD_ANALYSIS.md`. Then Phase 4 (`DATA_INTEGRITY.md`), per the brief; stop after each.
**Decisions needed before any code change** (METRIC_VALIDATION.md §6): Bumpy status, MI threshold scale, coupling variants, LCOM5 small-class policy, FPC scope, and whether to fix M1/M2/M3 now (changes metric values -> new analyzer commit before data collection).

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

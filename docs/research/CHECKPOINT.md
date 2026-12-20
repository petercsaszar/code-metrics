# CHECKPOINT — resume here

Last updated: 2026-12-20 · end of **Phase 2e — Unity Editor patch selection & pipeline identity** · branch `claude/peaceful-allen-9ozqix` · analyzer **v1.3.0** (unchanged DLL; Roslyn 5.6.0) · pipeline = commit + workflow hash
Read order for a new session: this file → `RESEARCH_DECISIONS.md` (D-1…D-34) → `IMPLEMENTATION_CHANGES.md` §8–§10 → `THREATS_TO_VALIDITY.md` → `EXPERIMENT_PROTOCOL.md` → `PILOT_REPORT.md` §A.

## Done
- [x] Phases 1, 2, 2b, 2c (audit, metric validation, corrections, structured export, offline calibration, batch runner) — see earlier sections; metric definitions and thresholds unchanged since 1.2.0 (Bumpy 2 · FPC 4 · LCOM4 4 · LCOM5 0.5 · MI 65 · CC 6 · Coupling 15).
- [x] Author commit `3b30c7d` (`pilot/roslyn-compatibility`: Roslyn 5.6.0, unused `Microsoft.Build.Tasks` import removed) taken over unchanged by fast-forward.
- [x] Phase 2d (1.3.0): Unity Editor workflow (exact version, absolute paths, `SyncVS.SyncSolution`, no dotnet build afterwards, explicit recorded fallback), per-snapshot clean checkout with proof, credential scrubbing for all student-code subprocesses, legacy config path handling, batch runner independent of legacy `analyzer.py`, `preflight`, `run.json` schema 1.1 (`generation`, logs), accounting columns, immutable `analysis_workflow` manifest key.
- [x] Phase 2e: author-approved Editor policy (exact, else closest newer stable patch of the same family; never downgrade/cross-family; recorded; `fallback: none` unaffected), pipeline identity in every run + refusal to mix, push-disabled local clones + recorded working-copy changes, `THREATS_TO_VALIDITY.md` started (T-U1 patch substitution).
- [x] Author-reported: automated P01/M3 reproduces the manual result exactly (5 projects, 0 errors, 443/71 entities, 124 diagnostics).
- [x] Verification: C# **203/203** (unchanged); Python **159/159** (incl. 7 end-to-end tests with the real analyzer and a stand-in Unity editor); 49 synthetic experiments **identical to 1.2.0** (0 mismatches). **Not exercised: a real Unity Editor, Windows, GitLab HTTP, real student repositories.**
- [x] Docs: `IMPLEMENTATION_CHANGES.md` §9, `DATA_DICTIONARY.md` (`generation`), `EXPERIMENT_PROTOCOL.md` (Unity requirements, preflight, rerun commands, limitations), `PILOT_REPORT.md` §A (author-reported run-1 findings + acceptance check for P01/M3).

## Open — needs the author
1. **Continue the pilot with a NEW `experiment_id`** on the pushed commit (`EXPERIMENT_PROTOCOL.md` §3b): P02 will run on Editor 6000.3.31f1 (substituted, flagged); send back `manifest.json`, `accounting.csv`, `calibration/*`, `run.json` (without `tail`), `preflight`/`plan` output.
2. Decide later (after seeing data): restore Editor-modified `.cs` files or not (D-34); whether `p` (hotfix) Editor builds may be substituted in; sensitivity analysis with/without substituted snapshots (T-U1) and an optional two-Editor equivalence check.
3. Still unanswered: which binary the instructors ran (OPEN-1); whether the paper's CC/MI/coupling came from `Metrics.exe` (OPEN-2); origin of the `10 + threshold` offset; dataset scope (after the pilot); baseline tag push (`git tag analyzer-baseline-v1.0.0-f1de9ce f1de9ce && git push origin analyzer-baseline-v1.0.0-f1de9ce`).
4. Pilot results other than P01/M3 were not supplied; nothing is claimed for them.

## Open — investigate in the pilot / calibration (no code change now)
- `until` = committer vs author date; deadline-day rule on 2–3 projects vs GitLab UI; which Editor-generated Unity projects count as student code; LCOM4 vs event handlers; unresolved-type share of coupling; MI scale; Bumpy zeros/saturation; Roslyn 4.13 vs 5.6 on real code (only synthetic equivalence shown).
- Runner limits: default branch only; no `.sln/.slnx` ⇒ exactly one `.csproj`; one Unity project per repository analysed; LFS not handled; Docker orchestrator and `public_project_analyzer.py` untouched.

## Next
Pilot rerun on your side → send back `manifest.json`, `accounting.csv`, `calibration/*`, `run.json` (without `tail`), `preflight`/`plan` output → I fill `PILOT_REPORT.md` §B and recommend go/no-go. **Full experiment only after your approval.**

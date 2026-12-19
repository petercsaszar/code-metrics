# CHECKPOINT — resume here

Last updated: 2026-12-19 · end of **Phase 2d — Unity integration & safer batch execution** · branch `claude/peaceful-allen-9ozqix` · tool **v1.3.0** (Roslyn 5.6.0)
Read order for a new session: this file → `RESEARCH_DECISIONS.md` (D-1…D-30) → `IMPLEMENTATION_CHANGES.md` §8–§9 → `EXPERIMENT_PROTOCOL.md` → `PILOT_REPORT.md` §A.

## Done
- [x] Phases 1, 2, 2b, 2c (audit, metric validation, corrections, structured export, offline calibration, batch runner) — see earlier sections; metric definitions and thresholds unchanged since 1.2.0 (Bumpy 2 · FPC 4 · LCOM4 4 · LCOM5 0.5 · MI 65 · CC 6 · Coupling 15).
- [x] Author commit `3b30c7d` (`pilot/roslyn-compatibility`: Roslyn 5.6.0, unused `Microsoft.Build.Tasks` import removed) taken over unchanged by fast-forward.
- [x] Phase 2d (1.3.0): Unity Editor workflow (exact version, absolute paths, `SyncVS.SyncSolution`, no dotnet build afterwards, explicit recorded fallback), per-snapshot clean checkout with proof, credential scrubbing for all student-code subprocesses, legacy config path handling, batch runner independent of legacy `analyzer.py`, `preflight`, `run.json` schema 1.1 (`generation`, logs), accounting columns, immutable `analysis_workflow` manifest key.
- [x] Verification: C# **203/203**; Python **112/112** (incl. 7 end-to-end tests with the real analyzer and a stand-in Unity editor); 49 synthetic experiments **identical to 1.2.0** (0 mismatches). **Not exercised: a real Unity Editor, Windows, GitLab HTTP, real student repositories.**
- [x] Docs: `IMPLEMENTATION_CHANGES.md` §9, `DATA_DICTIONARY.md` (`generation`), `EXPERIMENT_PROTOCOL.md` (Unity requirements, preflight, rerun commands, limitations), `PILOT_REPORT.md` §A (author-reported run-1 findings + acceptance check for P01/M3).

## Open — needs the author
1. Confirm **`unity.fallback: none`** as the default (D-26) — or choose `synthetic` (degraded snapshots).
2. Confirm the Editor command line (`-batchmode -nographics -quit -projectPath <abs> -executeMethod UnityEditor.SyncVS.SyncSolution -logFile <abs>`) matches the manually validated one; confirm removal of root-level committed `*.sln/*.csproj` in the working copy (D-27) is acceptable.
3. Run the pilot rerun (`EXPERIMENT_PROTOCOL.md` §3) with a NEW `experiment_id`; check the P01/M3 acceptance numbers (5 projects, 0 errors, 443 method + 71 class entities, 124 diagnostics) and send back the listed files.
4. Still unanswered: which binary the instructors ran (OPEN-1); whether the paper's CC/MI/coupling came from `Metrics.exe` (OPEN-2); origin of the `10 + threshold` offset; approval of dataset scope (after the pilot); baseline tag push (`git tag analyzer-baseline-v1.0.0-f1de9ce f1de9ce && git push origin analyzer-baseline-v1.0.0-f1de9ce`).
5. Results of run 1 other than P01/M3 were not supplied; nothing is claimed for them.

## Open — investigate in the pilot / calibration (no code change now)
- `until` = committer vs author date; deadline-day rule on 2–3 projects vs GitLab UI; which Editor-generated Unity projects count as student code; LCOM4 vs event handlers; unresolved-type share of coupling; MI scale; Bumpy zeros/saturation; Roslyn 4.13 vs 5.6 on real code (only synthetic equivalence shown).
- Runner limits: default branch only; no `.sln/.slnx` ⇒ exactly one `.csproj`; one Unity project per repository analysed; LFS not handled; Docker orchestrator and `public_project_analyzer.py` untouched.

## Next
Pilot rerun on your side → send back `manifest.json`, `accounting.csv`, `calibration/*`, `run.json` (without `tail`), `preflight`/`plan` output → I fill `PILOT_REPORT.md` §B and recommend go/no-go. **Full experiment only after your approval.**

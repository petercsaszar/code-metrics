# RESEARCH_DECISIONS

Append-only log of methodological decisions, with rationale and rejected alternatives. Confirmed decisions only; open questions live in CHECKPOINT.md.

| ID | Date | Decision | Why | Rejected / open |
|---|---|---|---|---|
| D-1 | 2026-12-15 | Research questions RQ1–RQ3 are unchanged; "module level" = method/class level. | Fixed by the author's brief. | Any RQ change must be discussed first. |
| D-2 | 2026-12-15 | Treat the HEAD analyzer as a **new measurement instrument**, not a continuation of the ICAI 2026 numbers. | Audit F1: CC/MI/coupling were (very probably) Microsoft Metrics.exe in the paper, Bumpy Road was redefined, LCOM4 output format changed, LOC basis changed. | Presenting old and new numbers on one axis (rejected: not comparable). Needs author confirmation of the Metrics.exe inference (OPEN-2). |
| D-3 | 2026-12-15 | Phase 1 was read-only; no source, threshold or metric definition was changed. Only `docs/research/*` was added. | Brief: audit first, discuss before implementing. | — |
| D-4 | 2026-12-15 | Instructor-evaluation results are attributed to the analyzer version the instructors actually ran, **not** to HEAD. | Brief. | Version not yet identified (OPEN-1). |
| D-5 | 2026-12-15 | Research docs live in `docs/research/` (CLAUDE.md: deep docs go under `docs/`). Only documents with content are created; the others listed in the brief are created when their phase starts. | Avoid empty stubs and token waste. | — |
| D-6 | 2026-12-15 | Phase 2 verified behaviour by running the *unmodified* analyzers on synthetic C# (`phase2_experiments/`), not by changing code or adding tests to the solution. | Brief: no silent changes; hand-derived expectations, independent of the implementation. | Adding xunit regression tests now (deferred to Phase 7 after decisions in METRIC_VALIDATION.md §6). |
| D-7 | 2026-12-15 | Findings marked [L] rely on literature recalled from memory and must be citation-checked before publication (sandbox cannot reach publisher sites). | No fabricated references. | — |
| D-8 | 2026-12-15 | A .NET 8 SDK was installed in the sandbox with apt to run tests/experiments. | Needed to verify hypotheses empirically. | Not a repo change. |

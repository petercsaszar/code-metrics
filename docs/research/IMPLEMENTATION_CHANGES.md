# IMPLEMENTATION_CHANGES — Phase 2b/2c/2d: implementation correction, data-collection readiness, Unity integration

> **Phase 2e (Unity Editor patch selection, pipeline identity, local-copy protection) is documented in §10.** **Phase 2d (analyzer 1.3.0: Roslyn 5.6.0, Unity Editor workflow, credential scrubbing, config-path fix) is documented in §9.** Phase 2c (analyzer 1.2.0) is documented in §8 (author decisions of 2026-12, structured export, offline calibration, batch runner). §1–§7 describe Phase 2b (1.1.0) and remain valid except where §8 says otherwise.

Analyzer tool version **1.1.0** (baseline: 1.0.0). Branch `claude/peaceful-allen-9ozqix`. Scope: correct the defects confirmed in `METRIC_VALIDATION.md` (M1–M12) **without** redefining metrics, changing threshold values, excluding library dependencies or adding features. Full data collection, threshold calibration and the pilot have **not** been started.

## 1. Baseline preservation

| Item | Value |
|---|---|
| Baseline commit | `f1de9ce` (repository HEAD when the audit started; analyzer tool version 1.0.0) |
| Baseline tag | `analyzer-baseline-v1.0.0-f1de9ce` (annotated, created in the analysis sandbox; **could not be pushed** — the session's git proxy returns HTTP 403 for tag refs). Recreate it with `git tag analyzer-baseline-v1.0.0-f1de9ce f1de9ce && git push origin analyzer-baseline-v1.0.0-f1de9ce`; the commit `f1de9ce` itself is in the remote history. |
| Rebuild the baseline | `git worktree add ../baseline f1de9ce && dotnet build ../baseline/CodeMetricsAnalyzer/CodeMetricsAnalyzer/CodeMetricsAnalyzer.csproj -c Release` |
| Caveat | The tag marks the repo state at audit start. It is **not** proven to be the build the four instructors ran (OPEN-1). Nothing in this phase is attributed to the instructor version. |
| Distinguishing outputs | v1.1.0 XML exports carry `<AnalyzerInfo Version="1.1.0+<git sha>"/>` and `<Configuration>`; v1.0.0 exports have neither. |

## 2. Classification used

* **Objective defect** — violates the metric's own definition (LCOM4 on an *undirected* graph), the analyzer's own documented convention (switch `default` not counted; compiler-generated backing fields excluded), or makes the value depend on something unrelated to the code's logic (declaration order, file path, generated-file sort order). Fixed.
* **Methodological choice** — choice of definition, scope, constant or threshold (what a "decision point" is, whether BCL types couple, the 189 constant, threshold values). **Not changed**; listed in §6.
* **Provisional** — a fix with a methodological component. Isolated in its own commit, flagged, and awaiting your approval (`git revert` restores the old behaviour).

## 3. Changes

| # | Defect (Phase 2 id) | Class | Commit | Files | Effect on measured values |
|---|---|---|---|---|---|
| C1 | LCOM4 depended on method declaration order: call edges one-way, shared-member edges symmetric (M1) | Objective | `ee6f1ae` | `LCOM4Analyzer.cs` | Components can only merge: value ≤ old. Same logic gave 1, 2, 3 (EXP-1); now always the true count. |
| C2 | Compiler-synthesised record members counted as methods (7–8 isolated LCOM4 components) and the synthesised `EqualityContract` property as an attribute (M2) | Objective | `ee6f1ae` | `LCOM4Analyzer.cs`, `LCOM5Analyzer.cs`, `MetricsHelper.cs` | Records / record structs only. LCOM4 now reflects only author-written methods (EXP-2a: 8 components → not analysed); LCOM5 likewise (1.05 → not analysed; discriminating test: 0.93/1.0 → 0.5). Records with <2 author-written methods are no longer analysed (previously they were always flagged). Positional-record properties (`IsImplicitlyDeclared == false`) still count as attributes. |
| C3 | Partial type silently skipped when its lexically-first part is generated; canonical part chosen among *all* declarations, but the host only delivers hand-written ones (M3) | Objective | `ee6f1ae` | `ClassAnalyzer.cs`, `ClassAnalysisContext.cs` (new), 3 class analyzers | Types that were **missing** from the output now appear (LCOM4, LCOM5, Class Coupling). Whether a type was lost in the baseline depended on directory-name casing (`obj/…g.cs` sorts before `views/…` but after `Views/…`). Diagnostic location = first hand-written part in ordinal path order, now deterministic. |
| C4 | Class Coupling ignored executable code in non-canonical partial parts (M4a) | Objective | `ee6f1ae` | `ClassCouplingAnalyzer.cs` | Coupling of split partial classes rises to the single-file value (EXP-4b: 0 → 3). |
| C5 | CC: switch statement `default` not counted but the equivalent unguarded switch-expression discard arm counted (M6a) | Objective | `0d4c3e6` | `MetricsHelper.cs` | −1 for each switch expression with an unguarded `_`/`var x` arm (EXP-7b 4 → 3); MI rises slightly through CC. Guarded arms still count. |
| C6a | Bumpy Road: everything inside `using`/`lock`/`checked`/`unsafe`/`fixed`/labeled statements invisible (M5b) | Objective (invariance principle: wrapping statements in a non-branching block must not change their score) | `99755f9` | `BumpyRoadAnalyzer.cs` | Methods whose nesting sits inside such wrappers: none → real score (B-4: none → 0.21). Wrappers add **no** depth (alternative: +1, see §6). |
| C6b | Bumpy Road formatting sensitivity: area counted per source-line *start*, regions merged by line overlap (M5a) | **Provisional** | `99755f9` | `BumpyRoadAnalyzer.cs` | Area per statement on syntax spans. **Identical** for one-statement-per-line layouts; **higher** where several statements share a line (up to ~3× for compact `if (x) { a; b; }` styles, B-10 0.33 → 1.00). 189, cap 10, ln penalty, depth ≥ 2, try-as-level unchanged. |
| C7 | Python LCOM4 regex did not match `(6 components)` → value and symbol lost, and such diagnostics bypassed the threshold filter (Phase 1 F2) | Objective | `bae7673` | `diagnostic_parsing.py` | All 7 message formats parse (LCOM5 `-0.00` too). A known diagnostic with an unparsable value now logs a warning. |
| C8 | Two divergent threshold sets (C# 2/4/4/0.5/65/6/15 vs Python 5/4/7/0.3/65/5/21) (Phase 1 F3) | Objective (mechanism); values **unchanged** | `bae7673` | `XmlResultExporter.cs`, `ResultExporterArguments.cs`, `ConfigurationSnapshot.cs` (new), `AnalyzeCommand.cs`, `diagnostic_parsing.py`, `method_analyzer.py` | XML now records the effective configuration; Python filters with *those* values, falling back to the legacy `THRESHOLDS` (with a warning) only for pre-1.1.0 files. Python Bumpy comparison `>=` → `>` (C# uses `>`). Tool version 1.0.0 → 1.1.0. |
| C9 | Class Coupling counted as a *method* finding in `_count_methods_and_classes` | Objective | `bae7673` | `diagnostic_parsing.py` | Class counts rise by the number of coupling findings; method counts fall equally. |
| C10 | Test/pipeline infrastructure | — | `e054f76`, `528365b` | `diagnostic_parsing.py` (verbatim extraction, no behaviour change), `RoslynTestHelper` multi-file overload, `Regression/*.cs`, `bulk_analyzer/tests/` | — |

No new diagnostic, threshold value, metric constant or configuration key was added, so `AnalyzerReleases.Unshipped.md` and the `QUICKSTART.md` threshold table needed no change. RS1030 warnings (baseline ×2) are gone; only the pre-existing RS2000 release-tracking warnings remain.

## 4. Validation

### 4.1 Red → green (tests written before the fixes, commit `528365b`)
Independent hand-derived expectations: `Regression/*.cs` (97 new C# tests), `bulk_analyzer/tests/test_diagnostic_parsing.py` (9 tests).

| Suite | Baseline analyzer (red) | Corrected (green) |
|---|---|---|
| C# existing | 80 / 80 pass | 80 / 80 pass |
| C# new regression (97 at red time, 98 after one added guarded-`var` case; incl. 54 declaration-order permutations) | **69 fail**, 28 pass (controls/guards) | **0 fail** |
| Python (stdlib `unittest`) | **8 of 9 fail** (6 failures, 2 errors) | 9 / 9 pass |
| **C# total** | 69 failed / 108 passed / 177 | **178 passed, 0 failed, 0 skipped** |

Red details: `phase2b/red_csharp_summary.md`, `phase2b/red_python_summary.txt`. Green: `phase2b/green_csharp_summary.md`, `phase2b/green_python_summary.txt`. Control tests (conventional layout Bumpy areas 9 and 2×2, single-file coupling = 3, user-part-first partial types) passed before *and* after, which also validates the hand derivations. One test was corrected after the fact: `case _:` is not valid C# in a *switch statement* (CS0103); the catch-all label is `case var _:` — a test mis-specification, not an analyzer behaviour (a count of 178 vs 177 reflects the added guarded-`var` case).

### 4.2 The 49 synthetic experiments (v1.0.0 vs v1.1.0)
Predictions were written **before** the re-run (`phase2b/preregistered_expectations.json`, commit `1e27ecf`). Result: **18 changed, 31 unchanged, 0 prediction mismatches** — full table `phase2b/experiments_comparison.md`, raw output `phase2b/observed_output_corrected_v1.1.0.txt`. Unchanged by design: MI (4), coupling policy (EXP-5a/b/c), FPC scope (EXP-9), CC by member kind (EXP-6/8), CC patterns/guards/`??=` (EXP-7c = 5), event-handler edges (EXP-1g = 2), LCOM5 range cases (EXP-3), B-1/B-2/B-5/B-11 (one statement per line or no region), saturation (B-9/9b).

### 4.3 Impact on real code (both versions on the same source tree)
`CodeMetricsAnalyzer.sln` itself (professionally formatted, 245 methods, 4 classes with LCOM, 55 coupling findings; "emit everything" thresholds; `phase2b/self_analysis_impact.txt`): 834 entities in both versions; **only 7 values changed** — Bumpy 3 of 37 (e.g. 2.33→2.87, 0.05→0.11), CC 2 of 245 (switch-expression discard arms, −1), MI 2 of 245 (via CC); LCOM4/LCOM5/Class Coupling 0 changes (no records or partial classes in this code base). This sample is **not** student code; the real effect on student projects must be measured in the pilot (compact-layout code and records/partial WPF classes are where the differences will concentrate).

### 4.4 End-to-end
The real CLI (`analyze … --output`) was run through `MSBuildWorkspace` on a small project; the XML contains `<AnalyzerInfo Version="1.1.0+<sha>"/>` and the seven `<Configuration>` sections, and `parse_xml_output` / `read_xml_thresholds` / `_passes_threshold` consume it correctly.

## 5. Literature-dependent claims
See `METRIC_VALIDATION.md` §7.

## 6. Remaining methodological limitations / decisions awaiting your approval (none applied)

1. **C6b per-statement unit (provisional).** Approve, or `git revert 99755f9` (C6a would then need re-applying alone). Alternatives: keep line-based and document the formatting sensitivity; or CodeScene-like indentation-per-physical-line.
2. **Bumpy Road status** (M5): still a project-specific heuristic: constant 189 has no empirical basis, score saturates at 10 (B-9/9b), zero scores are never emitted, lambdas / local functions are not descended, `try` counts as a nesting level (existing choice), `using`/`lock` add no depth (alternative +1). Paper thresholds (4/2) were on mean nesting depth and are not comparable.
3. **Cyclomatic Complexity conventions** (M6): pattern `and`/`or`, `catch … when`, `case … when` guards and `??=` count 0 while `&&`, `||`, `??` count 1 (EXP-7c = 5); `?.` counts per occurrence; expression-bodied properties, indexers, operators and destructors are not analysed; local functions/lambdas are folded into the enclosing method.
4. **Maintainability Index threshold scale** (M7): 65 on the normalised 0–100 scale flags ordinary 9-statement methods (62.68); the literature's 65/85 are raw-scale values (raw 65 ≙ normalised 38.0). Not touched.
5. **LCOM5** (M9): range is [0, k/(k−1)] ⊆ [0, 2]; the guard `k ≥ 2, l ≥ 1` still lets a 2-method/1-field class score 1.0; `-0.00` is printable (now parsed).
6. **Class Coupling variants** (M4): standard-library and unresolved types are still counted (explains instructors' complaint); bodies of *generated* partial parts are still not visited while their *signatures* are (policy unchanged — decide whether generated parts should count in LCOM/coupling at all; today LCOM includes their members).
7. **FPC scope** (M8): primary-constructor, indexer, operator and local-function parameters not counted; class default 2 vs `appsettings.json` 4.
8. **LCOM4 event-handler edges** (M10): method-group references (`btn.Click += Handler`) create no edge (EXP-1g = 2).
9. **Threshold values** (Phase 1 F3): untouched. C# `appsettings.json` 2/4/4/0.5/65/6/15 is what the analyzer applies; Python's legacy `THRESHOLDS` (5/4/7/0.3/65/5/21) now only serve pre-1.1.0 XML; `public_project_analyzer.py` still has a *third* private set (5/3/5/0.3/65/10/9) and its own filter copy (not part of the student pipeline).
10. **Not addressed here (Phase 3/4 scope):** `threshold_analyzer.py` offset `10 + threshold` and Kneedle direction for MI; entity denominators; stable entity ids; structured export of all values; milestone selection; resume semantics; compilation-health flags.
11. **Host dependency of C3:** a type whose declarations are *all* generated is, as before, not analysed (Roslyn host skips generated trees; `generated_code` editorconfig and `[GeneratedCode]` are honoured by the host, not by this code). Class-level diagnostics are now reported at compilation end (same content, deterministic order).

## 7. Reproducibility manifest

| Item | Value |
|---|---|
| Branch / tip | `claude/peaceful-allen-9ozqix` (see `git log f1de9ce..HEAD`) |
| Code commits | `e054f76` refactor · `528365b` red tests · `ee6f1ae` LCOM/partial/coupling · `0d4c3e6` CC · `99755f9` Bumpy (provisional) · `bae7673` pipeline/thresholds · `1e27ecf` pre-registration · `ff4a700` experiment outputs |
| .NET SDK / runtime | 8.0.134 / Microsoft.NETCore.App 8.0.34 (Ubuntu apt, sandbox only) |
| Roslyn | Microsoft.CodeAnalysis 4.13.0; xunit 2.9.3 |
| Python | 3.13.18; Python tests use the standard library only |
| OS | Linux 6.18 (sandbox) |
| Shipped analyzer config | `appsettings.json`: Bumpy 2 · FPC 4 · LCOM4 4 (min 2 methods/1 member) · LCOM5 0.5 (min 2/1) · MI 65 · CC 6 · Coupling 15 (unchanged); C# class defaults FPC 2, others as above |
| Tests | `dotnet test CodeMetricsAnalyzer/CodeMetricsAnalyzer.sln` → 178 total, 178 passed, 0 failed, 0 skipped · `python3 -m unittest discover -s bulk_analyzer/tests -t .` → 9 / 9 |
| Build warnings | RS2000 (release-tracking files empty, pre-existing). RS1030 ×2 of the baseline removed. |
| Experiments | `dotnet run -c Release --project docs/research/phase2_experiments` → `phase2b/observed_output_corrected_v1.1.0.txt`; compare with `python3 docs/research/phase2b/compare_experiments.py docs/research/phase2_experiments/expected_output_f1de9ce.txt docs/research/phase2b/observed_output_corrected_v1.1.0.txt docs/research/phase2b/preregistered_expectations.json` |
| Real-code impact | Both tool builds analyse the *same* tree with emit-everything thresholds; `phase2b/compare_tool_outputs.py old.xml new.xml` |

---

## 8. Phase 2c — preparing the analyzer for reliable data collection (analyzer 1.2.0)

Author decisions (2026-12; `RESEARCH_DECISIONS.md` D-17…D-24): Bumpy Road per-statement change **approved** and the heuristic **retained** unchanged; CC counted by one documented convention; LCOM5 **not** clamped; standard-library coupling **retained** with unresolved types distinguished; compiler-generated code excluded consistently; FPC scope retained; LCOM4 event-handler edges investigated in the pilot, not redefined; MI threshold/scale reviewed during calibration; one authoritative threshold configuration. Priority: obtain data, no new metrics.

### 8.1 Changes

| ID | Change | Class | Commit | Impact on measured values |
|---|---|---|---|---|
| C11 | **Generated code excluded consistently** from class-level metrics: `ClassAnalysisContext.IsAuthored` (not implicit, declared in a hand-written tree). LCOM4/LCOM5 methods, tracked members and accesses; Class Coupling member signatures, **base-list entries** and attributes come only from author-written code. Record-synthesised members no longer couple a record to `StringBuilder` etc. | Author decision (policy) | `569fb64` | Partial classes with designer/generated parts: LCOM4 3 → 2 (EXP-4d), LCOM5 unchanged at 1.00 on the experiment; coupling of records `record P(int X)` 3 → 0; interfaces listed only in a generated base list no longer count. |
| C12 | **CC convention** (`METRIC_CONVENTIONS.md`): `??=`, pattern `and`/`or`, `when` guards (case label, switch-expression arm, catch filter) +1 each; unguarded catch-all and `not` 0; expression-bodied properties and indexers analysed (CC/MI/Bumpy; FPC scope unchanged). | Author decision (convention) | `569fb64` | CC rises for methods using those constructs (EXP-7c 5 → 10); MI falls slightly through CC; expression-bodied properties/indexers appear as new entities (EXP-6: +2). |
| C13 | Python threshold defaults loaded from the analyzer's `appsettings.json` (`THRESHOLDS`); error instead of silent fallback when unavailable. | Objective | `d174559` | Legacy-XML filtering uses 2/4/4/0.5/65/6/15 instead of 5/4/7/0.3/65/5/21. |
| C14 | **Structured export model**: `IMetricsSink`/`MetricsCollector`; every analyzer records status (`value`/`not_applicable`/`failed`), unrounded value and policy inputs for **every** entity regardless of thresholds; Roslyn doc-comment-id entity ids; per-entity exception isolation (only when a sink is attached; without a sink behaviour is unchanged). LCOM values are computed whenever defined, `eligible` marks the size policy; LCOM5 `not_applicable` for `k ≤ 1` / `l = 0`. Attributes: MI inputs, Bumpy `raw_score`/`bump_area`/`bump_count`, LCOM counts, coupling `unresolved/external/project`. | Feature (no change to diagnostics: test `DiagnosticsAreIdenticalWithAndWithoutTheSink`) | `83d825a` | None on diagnostics. |
| C15 | **CLI**: `--metrics-output`, `--config`; per-project compilation health (error ids/locations); project/run status `complete/partial/failed`; failed project recorded and run continues (only with `--metrics-output`); atomic write; failure export when the workspace cannot be opened. **Exit code fix:** `Main` discarded `InvokeAsync`'s result, so the process *always* exited 0 (the legacy Python `returncode != 0` check could never fire). | Feature + objective bug fix | `bdfdd94` + this phase's follow-up | Process exit codes are now 0/1/2/3 (see QUICKSTART). |
| C16 | **Offline calibration**: `metrics_export.py` (schema reader, strict-comparison semantics, offline violations, `verify_against_diagnostics`), `offline_calibration.py` (sweeps, percentiles, MAD, knee in the correct direction, explicit populations, `--milestone`, `--exclude-error-files`, `--skip-reused`, LCOM policy override). Legacy `threshold_analyzer.py`/notebook deprecated with the verified defects (coupling `+10` axis, MI direction, `>=`, extreme-threshold truncation). | Objective | `d174559` | None on the analyzer; new derived tables. |
| C17 | **Snapshot selection** (`snapshot_selection.py`, new; legacy `milestone_commit_finder.py` untouched): explicit regex per milestone (no fuzzy matching), deadline = **end of the due date** in the configured time zone (legacy `until` = 00:00 of the due date excluded the whole deadline day), default branch pinned, pagination, missing/ambiguous/no-commit reported, duplicate commits flagged. | Objective (deadline day) | this phase | Snapshots are the last commit up to 23:59:59 local on the due date. |
| C18 | **Batch runner** (`batch_runner.py`): manifest (analyzer/pipeline commit + dirty flag, SDK, Python, config hashes, selection rules), persisted selection (resume = same commits), per-run `run.json` written last, resume/retry/attempt counting, identical-commit reuse, parallelism across projects, accounting with integrity check, `candidates` helper. | Feature | this phase | — |
| C19 | Tests: C# 178 → **203** (generated/CC regression tests committed red first, then export tests); Python 9 → **45** (offline calibration, selection, batch runner, authoritative thresholds). | — | `f5bf418`, `569fb64`, `83d825a`, … | — |

Version: `1.1.0` → **`1.2.0`** (metric values change by C11/C12; results from 1.1.0 and 1.2.0 must not be pooled without the version in the manifest).

### 8.2 Validation

* **Red → green** (generated-code and CC tests, `f5bf418`): 24 of 191 failing; fixes `569fb64`: 191/191. Export tests (12) were written after the implementation with hand-derived expectations (documentation-comment-id grammar, formulas by hand); `Failed` status is exercised with a throwing analyzer.
* **49 experiments**: 21 changed, 28 unchanged, **0 mismatches** against `preregistered_expectations_v1.2.0.json`. Caveat: the four entries amended after the new decisions (EXP-4c, 4d, 6, 7c) were hand-derived *after* the policy decision, not blind pre-registrations; the other 17 changed entries retain their blind pre-registration from Phase 2b. Output: `phase2b/observed_output_corrected_v1.2.0.txt`.
* **Final state**: `dotnet test` 203/203; `python3 -m unittest discover -s bulk_analyzer/tests -t .` 45/45; build warnings only the pre-existing RS2000.
* **CLI end-to-end (synthetic projects, real analyzer)**: project with an unresolved type → `status: partial`, `error_ids {CS0246: 1}`, hand-checked LCOM4 = 3, LCOM5 = 1.25; unparsable `.csproj` → `status: failed`, workspace diagnostic recorded, exit code 1; invalid `--config` → exit 1; two-project solution → per-project status. A project with an unresolvable *NuGet reference that no code uses* compiles and is `complete` (the workspace does not restore).
* **Batch rehearsal** (§ `EXPERIMENT_PROTOCOL.md`; synthetic two-commit repo, real build + analyzer, GitLab calls replaced): a missing legacy-config key was recorded as `failed` (not swallowed); `--retry-failed` retried (attempt counter 2, 3); no-solution repository was `failed` with reason until the single-`.csproj` fallback was added; M3 (same commit as M2) reused M2's results; hand-checked Bumpy value 7/189·10 = 0.3704 matches; `report` integrity `ok` ×3; offline calibration ran on the output. **Not exercised: the GitLab HTTP layer, token handling in git, Unity/Godot/MonoGame projects.**

### 8.3 Remaining limitations / open points
1. GitLab layer untested here (injected in tests): `until` filters committer vs author date — **pilot check**.
2. Only the **default branch** snapshot is analysed; repositories without `.sln/.slnx` need exactly one `.csproj`.
3. `ClassCoupling` still counts unresolved and standard-library types by decision; both are separable offline via the exported composition.
4. MI scale, Bumpy normalisation and all threshold values: calibration phase (`THRESHOLD_ANALYSIS.md`).
5. LCOM4 event-handler edges: pilot investigation; no export of a variant yet (add only if the pilot shows it matters).
6. Real-code impact of C11/C12 (1.1.0 vs 1.2.0 on one tree) was not re-measured.
7. Public-project analyzer, Docker orchestrator and legacy `analyzer.py` flows unchanged (their own known issues remain, `RESEARCH_AUDIT.md`).
8. The baseline tag could not be pushed (HTTP 403); recreate with `git tag analyzer-baseline-v1.0.0-f1de9ce f1de9ce && git push origin analyzer-baseline-v1.0.0-f1de9ce`.

### 8.4 Reproducibility record (Phase 2c)
| Item | Value |
|---|---|
| Code commits | `f5bf418` red tests · `569fb64` generated code + CC (1.2.0) · `83d825a` export model · `bdfdd94` CLI export · `d174559` Python offline calibration · later commits on the branch for the batch runner/docs (`git log 569fb64..HEAD`) |
| SDK / Python | .NET SDK 8.0.134, Python 3.13.18 (sandbox) |
| Tests | C# 203/203 · Python 45/45 · 49 experiments, 0 prediction mismatches |
| Shipped config | unchanged: Bumpy 2 · FPC 4 · LCOM4 4 · LCOM5 0.5 · MI 65 · CC 6 · Coupling 15 |

---

## 9. Phase 2d — Unity integration, safer batch execution (analyzer 1.3.0)

Input: the author's Windows pilot (`PILOT_REPORT.md` §A) and the author's commit `3b30c7d` on `pilot/roslyn-compatibility` (Roslyn 5.6.0 for all `Microsoft.CodeAnalysis.*` references; unused `Microsoft.Build.Tasks` import removed; 203/203 tests passed on the author's machine). That commit was taken over **unchanged** (fast-forward), not repeated or reverted. **Metric definitions, thresholds, `appsettings.json` and all analyzer source files are unchanged in this phase**; only the version number, the experiment harness' Roslyn reference and Python/batch code changed.

### 9.1 Changes

| ID | Change | Class | Impact on measured values |
|---|---|---|---|
| C20 | Version `1.2.0` → **`1.3.0`**: the measuring instrument changed (Roslyn 4.13.0 → 5.6.0, author commit `3b30c7d`) and the same version string (`1.2.0`) would otherwise label two different builds. `docs/research/phase2_experiments` also referenced Roslyn 4.13.0 (not part of the solution, so the author's commit did not cover it) and now references 5.6.0. | Instrument/dependency | None observed: the 49 synthetic experiments give identical normalised diagnostics under 4.13.0 and 5.6.0 (§9.2). Real-code equivalence across Roslyn versions was **not** measured. |
| C21 | `bulk_analyzer/unity_workflow.py`: Unity snapshots are detected by `ProjectSettings/ProjectVersion.txt` (shallowest project; others recorded). The Editor of the **exact** version is resolved (`unity.editors` map, `unity.editor_path_template`, platform default Hub path; no nearby version is ever substituted). Run: `-batchmode -nographics -projectPath <abs> -executeMethod UnityEditor.SyncVS.SyncSolution -logFile <abs> -quit` — **exactly the flag sequence the author validated by hand** (author confirmation 2026-12-19; no other flags) — all paths absolute, cwd = project, timeout, log kept. Success = exit code 0 **and** a `.sln/.slnx` in the project root whose referenced projects all exist. | Methodological workflow (author-validated by hand) | Unity projects are measured on the Editor-generated project set instead of the synthetic one; entity sets differ from any earlier synthetic-solution analysis (those had hundreds of compile errors and must not be used). |
| C22 | **No `dotnet build` of an Editor-generated solution** (`generation.dotnet_build.performed = false`, reason recorded). Non-Unity snapshots keep restore + build (the analyzer's MSBuildWorkspace does not restore), same sequence as before (clean, `build -p:EnableWindowsTargeting=true` or the custom command, clean). | Author decision | None for non-Unity. |
| C23 | **No silent substitution.** `unity.fallback: none` (default) records a failed Editor step as a failed run with a category (`unity_sync_failed`, `unity_sync_timeout`, `unity_editor_not_installed`, `unity_sync_no_solution`, `unity_sync_incomplete`, …). `unity.fallback: synthetic` uses the legacy generator, records `strategy = unity_synthetic_fallback`, `degraded = true`, the reason and keeps the failed Editor attempt; it appears in `accounting.csv` and in the immutable manifest. | Policy (**default needs your confirmation**, D-26) | Degraded snapshots exist only if you enable the fallback. |
| C24 | **Clean checkout with proof**: `git reset --hard`, `checkout --detach <sha>`, `clean -ffdx` (was `-fdx`: nested repositories survived), then HEAD == selected commit and an empty `git status --porcelain --ignored --untracked-files=all` are verified before anything runs; otherwise `checkout_not_clean` / `checkout_wrong_commit`. **Version-controlled solution/project files are NOT removed** (the validated manual run kept them; a root-level `.csproj` could be student-authored). Instead the record lists the committed root-level `*.sln/*.slnx/*.csproj` with before/after hashes (`committed_generated_files`, `rewritten_by_editor`, `created_by_editor`, `deleted_by_editor`) and warns when the analysed solution was committed and not rewritten by the Editor (regeneration cannot be proven). The solution named like the project folder (what `SyncSolution` writes) wins over other solutions in the root; several solutions are warned about. Removal is available as opt-in `unity.remove_committed_generated_files: true` (part of the immutable manifest). Success additionally requires every project referenced by the solution to exist on disk. | Objective (clean tree) + author-confirmed policy (D-27) | None on `.cs` content; the analysed `.cs` files are exactly the commit's. |
| C25 | **Credentials**: `GITLAB_TOKEN` is read once and removed from the batch process environment (so even legacy helpers cannot inherit it); the token reaches only `git` (clone/fetch) via a transient `http.extraHeader`. Unity, `dotnet build`, custom build commands and the analyzer CLI (MSBuildWorkspace loads student build logic) run with `subprocess_env.sanitized_env()`: names matching TOKEN/SECRET/PASSWORD/PASSWD/CREDENTIAL/API_KEY/PRIVATE_KEY/ACCESS_KEY/SESSION_KEY, `GITLAB_*`, `CI_JOB_*`, `CI_REGISTRY_*`, `GIT_CONFIG_*` (auth header), `GIT_ASKPASS`, `SSH_*ASKPASS/AUTH_SOCK`, and any variable whose value contains the token, are dropped; only the **names** removed are recorded. NuGet cache/location variables are kept. | Security | None. |
| C26 | **Legacy config path handling** (`config_path.py`, used by `analyzer.py`, `milestone_commit_finder.py`, `latest_snapshot_analyzer.py`, `method_analyzer.py`, `public_project_analyzer.py`): `ANALYZER_CONFIG` → `CONFIG_PATH` → `./config.yml` → `bulk_analyzer/config.yml` → `<repo>/config.yml`, always absolute, explicit error listing the locations tried (before: a bare `FileNotFoundError`, CWD-only default). Relative `analyzer.{solution_dir,project_dir,msbuild_dir}` stay CWD-relative when they exist there, otherwise resolve against the config file's directory (the example's `../CodeMetricsAnalyzer/…` is written relative to `bulk_analyzer/`). Clone/output directories are untouched. | Objective | None. |
| C27 | **Batch runner**: independent of the legacy `analyzer.py` (no `config.yml`, no import-time side effects; the legacy module is imported only for the opt-in synthetic fallback); `AnalyzeResult` (exit code, tail, `generation`, categorised `failure`) with plain tuples still accepted; `run.json` schema 1.1 with `generation`; per-run `logs/` (Unity, build, analyzer; size + SHA-256 recorded); accounting columns `generation_strategy`, `degraded`, `unity_version`; manifest `analysis_workflow` is **immutable** on resume; new `preflight` command (also run by `run`): analyzer dll/config, `msbuild_path` (**warns when unset**, errors when missing), git/dotnet on PATH, Unity editors/fallback settings; absolute output/work paths; per-project expected commit (no shared state between parallel projects); `max_parallel` semaphore for Editors. The analyzer's working directory is unchanged on purpose (a student `global.json` must not steer MSBuild instance selection). | Feature | None. |

### 9.2 Validation
* **C# tests**: `dotnet test` **203/203** on the Roslyn 5.6.0 tree (SDK 8.0.134 in the sandbox; the author reports 203/203 with SDK 8.0.428). Build warnings now include `CS9057` (the transitive `Microsoft.CodeAnalysis.Analyzers 5.3.0` references compiler 4.12 while the sandbox SDK's compiler is 4.8) and the pre-existing RS2000; neither affects results.
* **49 synthetic experiments** (`docs/research/phase2b/observed_output_v1.3.0.txt`, comparison `experiments_comparison_v1.3.0.md`): 21 changed / 28 unchanged / **0 prediction mismatches** against `preregistered_expectations_v1.2.0.json`; after normalisation (sorted, build warnings removed) the output is **identical to the 1.2.0/Roslyn 4.13 output for all 49 experiments**. Hence the Roslyn upgrade changed no value on these inputs. The four caveat entries (EXP-4c/4d/6/7c) are the same hand-derived amendments as in §8.
* **Python**: **119/119** (45 before; +52 `test_unity_workflow`, +15 `test_batch_records`, +7 `test_batch_unity_integration`). The integration tests run the production code on synthetic git repositories with the **real Release analyzer** and a stand-in Editor script that rejects relative paths, writes a solution like SyncSolution and counts the secret-like variables it can see (expected 0): Editor-sync path end to end (complete, 0 compile errors, no build log, no credentials visible, `integrity: ok`), Editor failure / missing version recorded with category and no analysis attempted, stale `Library/`, `obj/` and untracked files removed by the next checkout, non-Unity restore+build path, no-solution failure, token removed from the process environment.
* **Not validated here**: a real Unity Editor, Windows, the GitLab HTTP layer, real student repositories. The stand-in editor tests prove the orchestration (paths, exit codes, post-conditions, environment), not that Unity accepts the command line.

### 9.3 Remaining limitations / decisions for the author
1. ~~Default fallback policy~~ **Confirmed by the author 2026-12-19: `unity.fallback: none`** (D-26).
2. ~~Editor command line~~ **Resolved 2026-12-19**: the author's manually validated invocation is `-batchmode -nographics -projectPath <abs> -executeMethod UnityEditor.SyncVS.SyncSolution -logFile <abs> -quit`, no other flags; the runner now uses exactly this sequence (`extra_args` stays empty).
3. ~~Removal of committed solution/project files~~ **Resolved 2026-12-19**: not done by default (the validated run did not); recorded instead (C24). Consequence: a committed solution that the Editor leaves untouched is analysed with a warning, because Editor regeneration cannot be proven in that case; `unity_sync_incomplete` still catches a committed solution whose projects are missing.
4. Which Editor-generated projects count as student code (Assembly-CSharp-Editor, package/asmdef projects) is not filtered; the P01/M3 run had 5 projects.
5. Roslyn-version equivalence on real code is unmeasured (only synthetic); the pilot rerun on P01/M3 vs the reported 443/71/124 is the first real check.
6. The pilot results of run 1 other than P01/M3 were not supplied; no counts are claimed.
7. Everything listed in §8.3 that this phase did not touch remains open.

### 9.4 Reproducibility record (Phase 2d)
| Item | Value |
|---|---|
| Base | `3946b64` (Phase 2c) + author commit `3b30c7d` (`pilot/roslyn-compatibility`, fast-forwarded) |
| Phase 2d commit(s) | `git log 3b30c7d..HEAD` on `claude/peaceful-allen-9ozqix` |
| Tool | `1.3.0` (Roslyn 5.6.0); shipped thresholds unchanged: Bumpy 2 · FPC 4 · LCOM4 4 · LCOM5 0.5 · MI 65 · CC 6 · Coupling 15 |
| Sandbox | .NET SDK 8.0.134, Python 3.13.18; author machine: SDK 8.0.428, Unity 6000.1.15f1 |
| Tests | C# 203/203 · Python 119/119 · 49 experiments 0 mismatches, identical to 1.2.0 |

---

## 10. Phase 2e — Unity Editor patch selection and protection against mixed pipelines

Input: the author's report that the automated P01/M3 run **exactly reproduces** the manual result (5 C# projects, 0 compilation errors, 443 method entities, 71 class entities, 124 diagnostics) and that P02 requests Unity `6000.3.7f1` for all three milestones while only `6000.3.31f1` is installed. **Not changed:** C# sources, metric definitions, thresholds, analyzer version (**stays 1.3.0**: the DLL is unchanged; the pipeline is identified by its commit and workflow hash, see C31).

### 10.1 Changes

| ID | Change | Class | Impact on measured values |
|---|---|---|---|
| C28 | **Editor selection policy** (`unity.version_policy`, default `newer_patch_same_family`, author decision): exact requested version if installed; otherwise the **closest newer stable (`f`) patch of the same major.minor family** (numeric order by patch, then build: `6000.3.7f1 → 6000.3.9f1` before `6000.3.31f1`); never a downgrade, never another family (`6000.4.x`, `6000.0.x`, `2022.3.x`), never alpha/beta/`p`/`c` builds; a non-final or unparseable *requested* version matches only exactly. `exact` disables substitution. Installed Editors are found by scanning the `editor_path_template` / platform Hub directory plus the explicit `unity.editors` map (a version directory without the binary is not installed). The whole policy is the pure function `select_editor_version`. | Author decision (methodological) | **Possibly** differs for substituted snapshots (T-U1): compilation success ≠ metric equivalence. Unchanged for snapshots whose exact Editor is installed (same code path as before: P01/M3 reproduced). |
| C29 | **Recording**: `generation.unity` gains `requested_version`, `actual_version`, `version_substituted`, `version_selection_reason`, `version_policy`, `installed_in_requested_family`, `editor_reported_version` (best-effort parse of the Editor's own log; a mismatch with the selection is a warning) and a substitution warning; `accounting.csv` gains `unity_requested_version`, `unity_actual_version`, `unity_version_substituted`. The policy is part of the immutable manifest (`analysis_workflow.unity.version_policy`). A failure names the reason (`unity_editor_not_installed: Unity 6000.3.7f1: no exact or newer stable patch of family 6000.3 installed … older, never downgraded: …`). `preflight` validates the policy and lists the installed Editors. | Recording | None. |
| C30 | **Substitution never enables the synthetic generator**: `unity.fallback` and `unity.version_policy` are independent; an unusable Editor with `fallback: none` is a recorded failure (tests assert the generator is never called). | Author requirement | None. |
| C31 | **Pipeline identity and no silent mixing**: every `run.json` records `pipeline = {commit, dirty, workflow_sha256}`; `run` **refuses** to continue an experiment containing finished runs with a different identity or none (`--allow-mixed-pipeline` overrides, is written to the manifest, and the results must not be pooled); `report` warns when `accounting.csv` mixes identities and notes substituted snapshots; accounting gains `pipeline_commit`, `pipeline_dirty`, `workflow_sha256`. Consequence: **any new commit (also docs-only) requires a new `experiment_id`** — deliberate strictness. | Reproducibility | None. |
| C32 | **Student repositories are never modified**: all work happens in local clones; each clone's *push URL is disabled* (`push-disabled://…`) at every checkout (fetch keeps working), `reset --hard`/`clean -ffdx` only touch the local copy. What generation changed locally is recorded in `generation.working_copy` (modified tracked files incl. `ProjectVersion.txt`, modified `.cs` files, untracked count) and a tracked `.cs` modification raises a warning (the analysed code would differ from the commit). It is **not** restored automatically (open decision, §10.3). | Safety + recording | None observed. |

### 10.2 Validation
* **Python 159/159** (119 before). New tests: the policy (exact preferred, closest newer, numeric ordering, no downgrade, no family crossing, no pre-release/hotfix, non-final request, unparseable request, `exact` policy, same-patch newer build, evidence fields, explicit map, invalid policy), recording/accounting, preflight, pipeline consistency (same pipeline resumes; different commit / dirty tree / missing identity refused with instructions; override recorded; report warnings) and four end-to-end tests with the **real analyzer** and the stand-in Editor: substituted Editor used and recorded (the stand-in reports its own directory version, `editor_reported_version = 6000.3.31f1`), no usable patch ⇒ failed without synthetic solution, student repository byte-identical after the run and `git push` from the clone fails (checked that the same push *succeeds* without the guard), Editor-made `ProjectVersion.txt`/`.cs` changes recorded and flagged while `requested_version` is still the original.
* **C# 203/203** and **49 experiments** are unaffected (no C# change; not re-run in this phase beyond the unchanged build used by the integration tests).
* **Not validated**: a real Unity Editor patch substitution (the P02 situation itself), Windows path discovery of the Hub directory, real student repositories.

### 10.3 Remaining limitations / decisions for the author
1. **Substitution is a threat to validity (T-U1, `THREATS_TO_VALIDITY.md`)**; sensitivity analysis with/without substituted snapshots is recommended; a direct two-Editor equivalence check has not been done.
2. `p` (hotfix) builds are excluded as substitution targets; say if `p` should count as stable.
3. Modified tracked `.cs` files are flagged, not restored. If the pilot shows any, decide between restoring them to the commit (analyse committed code) or accepting the Editor-updated code.
4. The Editor's log-version check is best effort (format not verified against a real Editor log).
5. §9.3 items 4–7 and §8.3 remain open.

### 10.4 Reproducibility record (Phase 2e)
| Item | Value |
|---|---|
| Base | `05ef374` (Phase 2d + flag sequence/committed-files decision) |
| Phase 2e commit | `git log 05ef374..HEAD` on `claude/peaceful-allen-9ozqix` |
| Tool | analyzer `1.3.0` (unchanged DLL); pipeline = commit + `workflow_sha256` (new `version_policy` key in `analysis_workflow`) |
| Tests | Python 159/159 (see §10.2); C# 203/203 and experiments unchanged |

## 11. Phase 2f — group-level milestone deadlines and the selection-only report

Input: the author's instruction to restore the baseline group-level resolution (`get_subgroup_milestone_date`, `get_milestone_commits` at `f1de9ce`) in the batch runner while keeping the end-of-day cut-off, time zone handling and reproducibility, to report conflicting deadlines and groups without a reliable date explicitly (no guessing), to add regression tests and to provide a selection-only report before any analysis. No analyzer, metric or threshold code was touched (analyzer stays `1.3.0`).

### 11.1 Baseline → new (read from the code at `f1de9ce`)
`get_milestone_commits`: practical groups = direct subgroups of the configured group (none → the group itself). `get_subgroup_milestone_date`: for every member project (`get_projects`: the group's projects + the projects of its direct subgroups) `get_project_milestone_date` returns the due date of the best fuzzy match (`partial_ratio > 70`, strict `>`, milestones without a due date skipped); the project with the highest score wins, the first one on ties. That date is used for **all** projects of the group; commits are queried `until` 00:00 of that date. A group without a date: console line, no result entry. No pagination.

### 11.2 Changes
| ID | Change | Class | Impact |
|---|---|---|---|
| C33 | `snapshot_selection.list_group_projects` / `resolve_group_deadlines` / `select_group_member_snapshots`: group deadline from all members (baseline depth rule, explicit `include_subgroups=false`, all pages), anchored regexes, inheritance, shared cut-off and commit lookup (`_attach_commit`, extracted from `select_snapshots`, behaviour unchanged) | restoration + improvement | selection only; no metric affected |
| C34 | New statuses `conflicting_deadlines`, `no_reliable_date`, `project_not_in_group`; evidence (`observed_dates` with supporters, undated matches, members without match) persisted in `selection/groups/<label>.json`; member refs pseudonymous, ids only in `private/group_map.json` | audit trail | — |
| C35 | Config: `deadline_scope` (default `group`), `groups: {label: {gitlab_id, due_dates}}`, `group:` on every project (validated; YAML dates normalised); explicit overrides only way to resolve a case; manifest `milestone_rules` records scope, rule text and overrides | methodological guard | **existing experiment configs need `groups:` or `deadline_scope: project`** |
| C36 | `plan` = selection-only report (console + `derived/selection_groups.csv`, `derived/selection_snapshots.csv`); `run` prints a NOTE for unresolved groups and accounts them as `not_selected` | reporting | — |
| C37 | `candidates --group <course group>` now resolves the deadline per practical group and prints group rows (id, members, status per milestone) before the member rows; returns `(group_rows, project_rows)` | pilot helper | output format changed |

### 11.3 Validation
* Tests written first against the intended API (red: 42/42 failed), then implemented; Python **207/207** (159 before; 48 new in `test_group_deadlines.py`, the old `Candidates` test rewritten, `deadline_scope: project` added to two existing test configs that exercise the project path). C# tests and the 49 experiments were not re-run: no C# change.
* **Differential tests against the real baseline function** (`BaselineDifferential`, 4 tests): identical date where the baseline is well defined (inherited, subgroup member, several agreeing projects, other milestones ignored); baseline silently drops a group without dates (new: `no_reliable_date`); baseline silently picks the first of two conflicting dates (new: `conflicting_deadlines`); baseline fuzzy matching returns Prototype II's date for Prototype I (new: correct).
* **Finding (T-S2, `BaselineKeywordListsCollapseMilestones`)**: with the keyword lists of `config.example.yml` the baseline returns the same date for M1 and M2 (listing order I,II → both M1's date; II,I → both M2's date); M3 is correct. Synthetic titles modelled on the example; real titles unseen.
* Not validated: the real GitLab API (pagination headers on group endpoints, shared/archived projects), real course data, `plan` against real groups.

### 11.4 Decisions for the author
1. **Q-G1** — first closed as "report only", then superseded by D-39 (§12).
2. Are `groups:` ids obtainable (`candidates --group <course group id>`) and is "group + direct subgroups" the real structure of the course in GitLab?
3. Compare the earlier pipeline's M1/M2 selections with `plan` for the same groups (T-S2).
4. Open items of §10.3 / §9.3 / §8.3 unchanged.

### 11.5 Reproducibility record (Phase 2f)
| Item | Value |
|---|---|
| Base | `2f95b2a` (Phase 2e) |
| Phase 2f commit | `git log 2f95b2a..HEAD` on `claude/peaceful-allen-9ozqix` |
| Tool | analyzer `1.3.0` (unchanged); pipeline = commit + `workflow_sha256` (workflow unchanged; `milestone_rules` in the manifest is new) |
| Tests | Python 207/207; C# unchanged (203/203 at `2f95b2a`) |

## 12. Phase 2g — strict-majority rule for conflicting group deadlines; Windows workload fix integrated

Input: the author's instruction (supersedes "report only"): resolve conflicting group-level deadlines by a strict majority; explicit configured dates take precedence; record everything; add tests and document; integrate `pilot/group-deadline-workload-fix`. No analyzer, metric or threshold code touched (analyzer `1.3.0`).

| ID | Change | Class | Impact |
|---|---|---|---|
| C38 | `resolve_group_deadlines`: **one vote per project** with exactly one valid date (a set of dates per project: duplicates count once); projects with several different dates are **ambiguous → excluded** (`ambiguous_projects`, kept in `observed_dates` as evidence, warned); one voted date → `group_consensus`; otherwise the date with `count*2 > valid_votes` → `group_majority` (+ warning naming dissenters); else `conflicting_deadlines`; no valid vote → `no_reliable_date`; explicit overrides first (unchanged precedence) | methodological (author) | **selection only**; a project with two different matching milestones no longer causes a conflict, it is excluded |
| C39 | Record: `votes`, `vote_counts`, `valid_votes`, `ambiguous_projects`, origin `group_majority`; snapshot `deadline_origin = group_deadline_over_own_date` (+ warning) when a project's own date differs or is ambiguous; `plan`/CSV show candidates, counts, voters, exclusions, selected date | audit trail | — |
| C40 | Merge of `pilot/group-deadline-workload-fix` (`32c574b`, author): `dotnet_environment._refresh_installed_workloads` accepts `dotnet workload list --machine-readable` entries given as strings or objects. Merged unchanged (merge commit); not part of the analysis path of the batch runner | integration | — |

**Validation.** The three tests that encoded the superseded rule failed first (2-of-3 now a majority; an ambiguous project is now excluded instead of a conflict) and were rewritten; 16 net new tests (majority 2/3, 3/5, ties 1:1 and 2:2, 2 of 4 plurality, non-voters do not dilute, duplicates count once and cannot manufacture a majority, ambiguous excluded, exclusion can leave a tie, invalid/undated do not vote, explicit date beats majority, order independence, report/CSV content). Python **223/223** (207 before). The merged workload fix has no test of its own in this repository (not exercised here). **Not validated:** real GitLab data; how often majorities of 2 of 3 occur.

**Open:** Q-G3 minimum number of voters (a thin majority of 2 of 3); the earlier items of §11.4.


## 13. Offline RQ1/RQ2 analysis script (2026-12-20, uncommitted pending approval)

New `bulk_analyzer/paper_results.py` + `tests/test_paper_results.py` (33 tests, hand-derived expectations). It only reads existing `metrics.json`/`run.json`; no analyzer, metric, threshold or runner change (analyzer stays 1.3.0). Python suite 256/256. Usage, scopes, denominators, limitations: `EXPERIMENT_PROTOCOL.md` §3c. Not yet run on real data.

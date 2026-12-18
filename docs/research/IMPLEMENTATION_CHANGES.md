# IMPLEMENTATION_CHANGES — Phase 2b: implementation correction and regression validation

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

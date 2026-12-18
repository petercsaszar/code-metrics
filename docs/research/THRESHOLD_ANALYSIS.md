# THRESHOLD_ANALYSIS — threshold configuration audit and calibration method

Status: **audit complete; no threshold value was changed.** Calibration itself waits for the pilot data (`EXPERIMENT_PROTOCOL.md`).
Evidence: `RESEARCH_AUDIT.md` F3/F11 (Phase 1), `IMPLEMENTATION_CHANGES.md` C7/C8/C11–C16, tests in `bulk_analyzer/tests/`.

## 1. Threshold inventory

| Metric (violation rule) | Paper "general" | Paper "student" | `appsettings.json` (**authoritative since 1.2.0**) | Legacy Python `THRESHOLDS` (removed) | `public_project_analyzer.py` (separate tool, untouched) |
|---|---:|---:|---:|---:|---:|
| Bumpy Road (`>`) | 4 | 2 | **2** | 5 (`>=`) | 5 |
| Function Parameter Count (`>`) | 5 | 2 | **4** | 4 | 3 |
| LCOM4 (`>`, ≥2 methods & ≥1 member) | 1 | 4 | **4** | 7 | 5 |
| LCOM5 (`>`, ≥2 methods & ≥1 member) | 0.5 | 0.5 | **0.5** | 0.3 | 0.3 |
| Maintainability Index (`<`) | 65 | 65 | **65** | 65 | 65 |
| Cyclomatic Complexity (`>`) | 10 | 6 | **6** | 5 | 10 |
| Class Coupling (`>`) | 9 | 15 | **15** | 21 | 9 |

* The paper's Bumpy Road threshold refers to a **different metric** (mean statement nesting depth) than the one now implemented (region-based, 0–10 scale): the numbers are not comparable across the two versions.
* C# class defaults differ from the shipped file (FPC default 2 vs 4); the shipped file always wins because the CLI loads it. `--config <path>` (new) selects another file; the **effective values and their SHA-256 are written into every `metrics.json` and XML**.
* Docker: `dotnet publish` bakes `appsettings.json` into the image (thresholds frozen per image); the export now records what was applied, so images can be compared after the fact.
* `public_project_analyzer.py` keeps its own third set; it is outside the student-project pipeline and is deliberately not unified (documented, not used for the dataset).

## 2. What happened to each suspected calibration issue

| Issue (prompt) | Verdict | Evidence | Resolution |
|---|---|---|---|
| LCOM4 message `(6 components)` vs Python regex `(6)` | **Confirmed, P0** (value and entity lost; unparsed diagnostics bypassed the filter) | Phase 1 F2 | Fixed (C7); 9 regression tests |
| Two threshold sets (C# vs Python) | **Confirmed, P0** | F3 | One authoritative configuration; Python reads the exported/applied values; legacy literals deleted (C8, C13); a test asserts `THRESHOLDS == appsettings.json` |
| Coupling count `v > 10 + threshold` | **Confirmed, undocumented; no justification found** (introduced in `7a98f16` "rework threshold analyzer concept"; no comment, no commit rationale). The analyzer was run with coupling threshold 0, so the offset only shifts the x-axis: a plotted threshold *t* actually meant *t + 10*. A knee read off that axis understates the analyzer threshold by 10. Whether the paper's 15 was derived this way **cannot be determined from the repository** (open question to the author). | `threshold_analyzer.py:159` | Not reproduced in `offline_calibration.py` (`v > t`); test `test_coupling_sweep_has_no_offset`; legacy script marked deprecated |
| Kneedle assumes decreasing/convex for MI | **Confirmed.** For `value < t` the violation count *increases* with `t`. | `visualize_threshold.ipynb` (one cell per metric, all `curve="convex", direction="decreasing"`) | `offline_calibration.knee_candidate` searches from the *strict* end (descending `t` for MI); test `test_mi_is_searched_from_the_strict_end`; notebook marked deprecated |
| Bumpy `>=` vs `>` | **Confirmed** (legacy sweep `>=`, analyzer `>`, legacy Python filter `>=`) | | All Python code uses `exceeds()` = strict, mirroring C# |
| "Incomplete metric distributions" | **Confirmed, P0 for calibration.** The sweep sets thresholds to `> 0`/`>100`, so only entities strictly above 0 were ever emitted: zero values (e.g. FPC 0, coupling 0, bumpy 0), LCOM size-excluded classes and non-applicable entities are absent from the sample. Counts above the sweep floor are right; **distributions, percentiles, shares and "findings per entity" are not recoverable.** It also analysed the checked-out commit, not milestone snapshots. | `threshold_analyzer.py:80-100` | Structured export (`--metrics-output`) + `offline_calibration.py`; denominators explicit |
| Floating-point effects at the boundary | **Possible, not observed.** C# compares unrounded doubles, while the message carries a value rounded to 2 decimals (Bumpy/MI/LCOM5). A Bumpy score of 2.004 is reported (2.004 > 2) but prints "2", and a message-based Python filter with strict `>` would drop it. Only boundary cases within 0.005 of a threshold are affected. | reasoning from `Math.Round(score, 2)` in the reporting call vs the comparison on the unrounded score | The structured export carries the unrounded value and the offline violation test uses it; XML consistency is checked on rounded values (`verify_against_diagnostics`) and passes on the fixture |
| Filtering done more than once | The analyzer filters once at generation (diagnostics); `method_analyzer` filters the XML a second time. Both now use the same applied values (second pass is idempotent). Diagnostics excluded at generation **cannot** be recovered in post-processing — which is why the research path uses `metrics.json`. | | No double standard remains for the research path |
| Inconsistent configs across projects/milestones | Possible whenever the image/appsettings changes mid-experiment | | `configuration_sha256` per run; the batch runner records it and refuses to resume with a changed experiment config; an analyzer-commit/SDK change on resume is logged in the manifest |

## 3. Recommended calibration procedure (decisions are yours; nothing is auto-selected)

1. **Collect** complete values with `--metrics-output` (pilot, then full experiment). No thresholds are needed at collection time.
2. **Describe** every metric's distribution on its explicit populations (`measured`, and `eligible` for LCOM): n, zeros, percentiles, MAD (`distribution_summary.json`).
3. **Sensitivity**: violation counts and shares for a grid of thresholds (`threshold_sweep.csv`); per milestone (`--milestone`) and with/without compile-error files (`--exclude-error-files`); LCOM with alternative size policies (`--min-methods/--min-members`); for Class Coupling, the `external/project/unresolved` composition allows "project-only" and "resolved-only" variants.
4. **Candidates**: (a) percentile-based (e.g. top 5 %/10 % of measured entities), (b) robust outlier rule (median + c·MAD) per metric, (c) knee candidates *as descriptive features*, (d) existing thresholds (paper/appsettings) as the reference rows. A knee is a property of a count curve, **not** evidence of diagnostic relevance.
5. **Relevance check** with independent evidence (instructor judgements on a *sample* of flagged vs unflagged entities, RQ3) — not with the same data used to pick the threshold.
6. **Overfitting control**: calibrate on a subset of **projects** (or one semester) and evaluate on held-out projects/semester; never split by snapshot or entity (they are nested in projects and repeated across milestones).
7. **Maintainability Index** needs a separate decision first: its scale (see `METRIC_CONVENTIONS.md`). Candidates: keep 65 on the 0–100 scale, adopt the published raw-scale bands (65/85 raw ≙ 38/49.7 normalised), or a data-driven percentile. Both scales can be evaluated offline because `mi_unclamped`, `halstead_volume`, `cyclomatic_complexity` and `logical_loc` are exported.
8. Report thresholds as **calibration outcomes with their data and procedure**, not as optimal values.

## 4. Open items
* Which commit/configuration produced the paper's student thresholds, and whether the `+10` coupling axis was part of it (author).
* MI scale decision (calibration step 7).
* Threshold unification of `public_project_analyzer.py` (out of scope for the student dataset).

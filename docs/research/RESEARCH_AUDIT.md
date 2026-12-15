# RESEARCH_AUDIT — Phase 1: repository & execution-environment audit

Status: **Phase 1 complete (read-only)**. Audited commit `f1de9ce335e33eee5f084b421c487b6d029b70c1` (2026-07-30), branch `claude/peaceful-allen-9ozqix` (identical to `origin/v3-remove-ms-builtin-metrics`; no tags; working tree clean at audit start).
Evidence levels: **[V]** verified by reading code/git history (not executed) · **[H]** hypothesis, to be verified in the named phase · **[I]** inference needing author confirmation.
Severity: Critical / High / Medium / Low. Priority: P0–P3 as defined in the research prompt.
Nothing was built or executed: the sandbox has no .NET SDK and cannot reach the course GitLab (see §3).

## 1. Architecture overview

```
CodeMetricsAnalyzer/                 .NET 8 solution (relative ProjectReferences; do not restructure)
  .Analyzers/         7 Roslyn DiagnosticAnalyzers CMA0001-7, Configurations/*.cs, MetricsHelper.cs
  .Commands/          AnalyzeCommand: MSBuildWorkspace -> CompilationWithAnalyzers -> DTOs
  .ResultExporter/    XmlResultExporter, HtmlReportGenerator (1707 lines), history DTOs, GitInfoProvider
  CodeMetricsAnalyzer/ CLI (System.CommandLine) `analyze <sln|slnx|csproj> --output --report-output --history-dir --msbuild-path`
  .Analyzers.Tests/   xunit, 77 [Fact]/[Theory] attributes (not yet run)
bulk_analyzer/                        top-level Python package (python -m bulk_analyzer.<mod>)
  milestone_commit_finder.py  GitLab API: projects, milestones (fuzzy), last commit <= date
  analyzer.py                 SUMMARY pipeline: clone, build, run CLI, regex the console counts, LOC (cloc)
  method_analyzer.py          METHOD-LEVEL pipeline: CLI --output XML -> regex-parse messages -> threshold filter -> JSON
  latest_snapshot_analyzer.py HEAD-of-default-branch variant of the summary pipeline
  threshold_analyzer.py       threshold-sweep data collection (extreme thresholds) -> threshold_analysis_results.json
  public_project_analyzer.py  open-source repos by tag (repos.json), uses container_runner.py
  student_container_analyzer.py / run_container_batch.py / container_runner.py   Docker orchestration
  dotnet_environment.py       installs SDKs/workloads per global.json / TFMs at runtime
  html_report_generator.py    standalone bulk HTML report
  visualization/method_level_visualization.py + 5 notebooks
docker/  Dockerfile (Linux, Unity-CI base), Dockerfile.dotnet, Dockerfile.windows, entrypoint.sh (ANALYSIS_MODE switch)
```

### Data flow (three disjoint pipelines)
**A. Summary (counts only)** — GitLab → `milestone_commit_finder` → `analyzer.analyze_milestone` → `git checkout` + `dotnet build` → `CodeMetricsAnalyzer analyze` → console regex `(\d+)\s+CMA000N` (analyzer.py:287-293) → `analysis_results_<n>.json` (7 counts + `lines_of_code`) + per-project HTML. **No entity-level data.**
**B. Method-level (the RQ1/RQ2 pipeline)** — same acquisition → `method_analyzer.run_analyzers_with_output` → `xml_outputs/<project>_<sha8>.xml` → `parse_xml_output` (regex over message text) → `_passes_threshold` → `method_analysis_results_<n>.json` and accumulated `method_analysis_results.json` → `visualization/method_level_visualization.py` (sunbursts, top-list with problem score, CSV) .
**C. Threshold sweep** — `threshold_analyzer.py`: rewrites source `appsettings.json` to extreme thresholds, analyses every project once, counts diagnostics per candidate threshold → `threshold_analysis_results.json` → `visualize_threshold.ipynb` (Kneedle).
**D. Public/open-source** — `public_project_analyzer.py` → `public_analysis_results.json` → notebooks.

## 2. Execution workflows: current vs legacy
| Workflow | Status | Note |
|---|---|---|
| `python -m bulk_analyzer.method_analyzer` (host) | **Active, research-critical, undocumented** | `grep method_analyzer` in README/docs = 0 hits; not reachable from `docker/entrypoint.sh` (only `analyzer` / `latest_snapshot_analyzer`). Run from repo root with `config.yml` found via `bulk_analyzer/config.yml` fallback (method_analyzer.py:40-42). |
| `docker run code-metrics-analyzer` (README "recommended") | Active but **summary-only** | produces pipeline A outputs, not entity-level data. |
| `student_container_analyzer.py` | **Suspect / likely broken** — see F6 | |
| `run_container_batch.py`, `container_runner.py` | Used for public analysis (`--analysis-mode method`) | |
| `threshold_analyzer.py` | Active; import style (`from analyzer import …`) requires cwd = `bulk_analyzer/` and a `config.yml` in cwd, unlike `-m bulk_analyzer.*` | |
| 4 builtin notebooks (`visualize_builtin*.ipynb`) | **Legacy** — consume Microsoft `Metrics.exe` output removed in 2026-03 (`baa2a87`) | keep for provenance of the paper only |
| `Dockerfile.windows`, `Dockerfile.dotnet` | Alternatives; not audited in depth | |

## 3. Environment status
- Sandbox: Ubuntu 24.04, Python 3.13.18, Docker CLI 29.9.3 (daemon not probed), **no `dotnet`**, no `cloc`; pip lacks `fuzzywuzzy`, `gitpython`, `kneed`, `matplotlib`, `seaborn` (pandas/numpy/pyyaml/requests present). Network allow-list excludes the course GitLab, `dot.net` and `builds.dotnet.microsoft.com`. → **The pilot cannot run in this sandbox**; it must run on the author's machine / university infrastructure (see Phase 8 plan in CHECKPOINT.md). Host `publikacio.uni-eszterhazy.hu` was allowed on request to read the paper.
- Required toolchain (from code): analyzer `net8.0`, built in Docker with `sdk:10.0` and run with `DOTNET_ROLL_FORWARD=latestMajor` (AnalyzeCommand.cs:218); `Microsoft.CodeAnalysis.* 4.13.0`; System.CommandLine `2.0.0-beta4`; Python deps in `bulk_analyzer/requirements.txt` — **all unpinned** (F10). `cloc` optional (changes LOC definition, F9).
- Supported inputs: `.sln`, `.slnx`, `.csproj` (Program.cs:47). Solution discovery: first `*.sln|*.slnx` found by `os.walk` (analyzer.py:`find_solution_file`) — **arbitrary if several exist**. Unity: pure-Python generator builds `.csproj`/`.sln` from `*.asmdef` (no real Unity compilation → references to UnityEngine unresolved unless generator adds them [H, pilot]).
- Framework handling: `dotnet_environment.ensure_dotnet_environment` reads `global.json`, all `*.csproj` TargetFrameworks/workloads, installs SDK channels with `dotnet-install.sh --channel` (floating patch version). `EnableWindowsTargeting=true` for WPF on Linux.

## 4. Configuration loading & propagation [V]
1. C# thresholds: `Program.LoadAppSettingsAsync` (Program.cs:119-136) reads **only** `appsettings.json` next to the executing assembly, via `System.Text.Json` (case-sensitive; **not** `Microsoft.Extensions.Configuration` as `.claude/CLAUDE.md` states). No CLI/env override. Missing keys silently fall back to C# property defaults — which differ from the tracked file for FPC (default **2**, file **4**).
2. Local run (`dotnet run --project`): `appsettings.json` is copied from source on each build (`CopyToOutputDirectory=Always`). Docker: `dotnet publish` bakes the file at image build → **thresholds are frozen into the image**.
3. Python thresholds: hard-coded dict `THRESHOLDS` (method_analyzer.py:572-596), independent of C#; plus threshold-sweep ranges (threshold_analyzer.py:21-29) and a third copy of metric patterns in `method_level_visualization.py`.
4. `config.yml` (GitLab URL/token/group/milestones/paths) via `ANALYZER_CONFIG`/`CONFIG_PATH`; entrypoint.sh merges env overrides into `/tmp/runtime-config.yml`. Token never baked (OK).
5. **Effective thresholds, current HEAD (generation → post-filter):**

| Metric | C# generation (`appsettings.json`) | C# class default | Python post-filter | Paper "student" | Effective in `method_analysis_results*.json` |
|---|---|---|---|---|---|
| Bumpy Road | 2 | 2 | ≥5 | 2 | ≥5 (Python stricter) |
| Param count | >4 | 2 | >4 | 2 | >4 (paper: 2) |
| LCOM4 | 4 | 4 | >7 | 4 | **>4** — Python filter never applied (F2) |
| LCOM5 | 0.5 | 0.5 | >0.3 | 0.5 | >0.5 (Python looser, ineffective) |
| MI | <65 | 65 | <65 | 65 | <65 |
| CC | 6 | 6 | >5 | 6 | >6 (Python looser, ineffective) |
| Coupling | 15 | 15 | >21 | 15 | >21 |

   Python can only **tighten** what C# emitted. Comparator semantics in C# not yet checked (Phase 2/3). Whether the C# comparator is `>` or `>=` for each metric is **[H]**.

## 5. How results and failures are recorded [V]
- C# exit codes: 0 success (**also when compilation has errors**), 1 workspace failure diagnostics, 2 any other exception. Compilation diagnostics are never inspected (AnalyzeCommand.cs:301-309) — missing references produce error types and silently depress/perturb every semantic metric.
- `.slnx` mode: a failing project is skipped with a console warning, exit 0 (AnalyzeCommand.cs:157-160). `.sln` mode: any project throwing aborts the whole run.
- Build failure is ignored on purpose: `"Build error, trying analyzers anyway"` (analyzer.py:239, method_analyzer.py:352).
- Python: failures go to `logger`/stdout and `analysis_errors.log` only; **no per-(project, milestone) status record** distinguishing {not found, no milestone, no commit, clone failed, no sln, build failed, analyzer failed, partial, ok}. Projects silently vanish from result files.
- XML carries Id/Severity/Message/FilePath/Line/Character only: no analyzer version/commit, no thresholds, no entity ID, no compilation-error count, no entity denominators.

## 6. Comparison with the previous publication and history [V unless noted]
Paper: Császár & Cserép, ICAI 2026 (Eger, 19–21 Feb 2026), DOI 10.17048/icai.2026.81. Last pre-conference commit with relevant code: `7289e35` (2026-02-09).

| Aspect | Paper / `7289e35` | HEAD | Consequence |
|---|---|---|---|
| Custom analyzers | 4: BumpyRoad, FPC, LCOM4, LCOM5 | 7 | |
| CC, MI, Class coupling | not custom analyzers; tree contains `Metrics.exe` handling (`analyzer.py:108-213`, `visualize_builtin*.ipynb`) → **[I] Microsoft.CodeAnalysis.Metrics** | custom CMA0005-7 (`52364f1`, 2026-03-07) | **Paper's CC/MI/coupling values are not reproducible with HEAD and not comparable.** Confirm with author. |
| Bumpy Road | mean statement-nesting depth (Methodology §3.1.1); threshold 5 in appsettings at `7289e35` | region-based rewrite (`38747cf`, 2026-03-26) | different metric under same name |
| LCOM4 message | `({1:F2})` | `({1} components)` (`f31c4a2`, 2026-05-19) | parse regression F2 |
| LOC | cloc / non-empty lines | logical statements in MI (`e22c2a7`, 2026-05-23) + cloc for normalisation (`44153d4`, 2026-04-15) | normalisation basis may differ from paper ("per 1000 LOC" source unspecified) |
| Thresholds (paper Table 1, student) | 2/2/4/0.5/65/6/15 | see §4 | `appsettings.json` matches paper except FPC (4 vs 2) |
| Calibration | Kneedle `convex/decreasing` on count of warnings vs threshold, sweep 1..9 re-running analyzer | one run with extreme thresholds + offline counting | method changed (`7a98f16`) |
| Dataset | 61 projects → 41 analysed → ≤123 versions; LOC-normalised | to be determined from actual runs | do not reuse paper counts |
Other history: `f02019a` fixed a partial-class `ArgumentException` crash; `f31c4a2` "correct metric bugs and add full test coverage" — its diff must be read in Phase 2 to know what was previously wrong. Neither the instructor-evaluation version nor the paper's exact code state is tagged: **ask the author which commit/date the 4 instructors used** (OPEN-1).

## 7. Findings (Phase 1)

| ID | Sev | Pri | Ev | Finding |
|---|---|---|---|---|
| F1 | Critical | P0 | V/I | No result in the ICAI paper can be reproduced with HEAD: 3 of 7 metrics did not exist as custom code, Bumpy Road was redefined, LOC basis changed. The new paper must be framed as a new instrument, not a continuation of the old numbers (see RESEARCH_DECISIONS D-2). |
| F2 | Critical | P0 | V | **LCOM4 parse regression.** `method_analyzer.py:110` expects `\(([\d.]+)\)`; message since `f31c4a2` is `(6 components)`; regex test: NO MATCH (the other 6 match). Effects: `symbol=None`, `metric_value=None` for every CMA0003; `_passes_threshold` returns True when the value is None (l.609-611) so the Python LCOM4 threshold (7) is never applied; `_count_methods_and_classes` skips symbol-less records (LCOM4 classes uncounted); `threshold_analyzer` collects **zero** LCOM4 values → LCOM4 sweep all-zero. Downstream visualization has its own parser (`_extract_class_from_message`) — not yet checked (Phase 5). |
| F3 | High | P0 | V | Two independent, partly contradictory threshold sets (§4); Python hard-coded; C# class defaults ≠ tracked file; thresholds frozen in Docker image; none recorded in outputs. |
| F4 | High | P0 | V | Compilation errors ignored, exit code 0, build failures ignored → "success" ≠ valid analysis; no completeness flag per project. Multi-target projects load once per TFM in MSBuildWorkspace → duplicate diagnostics possible **[H]**. |
| F5 | High | P0 | V | Entity denominators wrong: `_count_methods_and_classes` (method_analyzer.py:651-675) counts only entities **with ≥1 diagnostic**, and classifies CMA0007 Class Coupling as *method* (only CMA0003/4 are classes) while `method_level_visualization.py` treats `class_coupling` as a class metric. No count of all eligible methods/classes exists anywhere. Entity identity = bare symbol name from the message (namespace/file/project/signature absent) **[H collisions, Phase 4]**. |
| F6 | High | P1 | V(code)/H(behaviour) | `student_container_analyzer.py`: launches one container per project×milestone but passes neither project id nor commit (lines 128-134); the entrypoint then analyses the **whole GitLab group** each time; JSON is kept in memory only (`milestone_outputs`) and never written to `out_dir`; HTML copy uses top-level `*.html` glob (l.156) whereas reports live in `project_<id>/` subdirs; `summary.json` has only counts/errors. Shared `processed_commits.json` + `concurrency` → race. Needs a pilot to confirm; do not use for the research dataset until fixed. |
| F7 | High | P0 | V(code)/H(effect) | Resume semantics: skipped (already-processed) commits produce no result row and `analysis_results_<n>.json` is **overwritten** with only the newly processed projects (analyzer.py:369, 436). Interrupted/resumed runs yield incomplete datasets without warning. |
| F8 | Medium | P0 | H | Milestone selection (milestone_commit_finder.py): no pagination (`per_page=100`, one page, for projects/milestones/commits); one milestone date per subgroup taken from the single best fuzzy match; `fuzz.partial_ratio` >70 so "Prototype I" fully matches "Prototype II" (100) → first-max wins, possible duplicate/misassigned milestones; `until` = naive midnight of the due date although docstring says "on the date" → deadline-day commits excluded and TZ undefined; default branch only; matched title/score not recorded. Verify with synthetic test in Phase 4. |
| F9 | Medium | P1 | V | LOC denominator depends on environment: cloc (code lines, C#) if installed else non-empty-line fallback (analyzer.py:67-160); includes tests/generated code; differs from analyzer's logical-statement LOC. Needs one explicit definition. |
| F10 | Medium | P0 | V | Reproducibility: unpinned Python deps (incl. `notebook`), unpinned base images (`sdk:10.0`, `unityci/editor:…`), net8.0 analyzer on .NET 10 roll-forward, runtime floating SDK installs, no manifest, no analyzer commit/version stamped into outputs, `git clean -xdf` + force checkout on cached clones. |
| F11 | Medium | P0 | V(code)/Phase 3 | Calibration script issues seen at read time: sweep dataset is **whatever commit is checked out** (not milestone snapshots; `clone_repo` never resets); `v > (10 + threshold)` for coupling (threshold_analyzer.py:159, undocumented); bumpy uses `>=` while others `>`; extreme config uses 0 so zero-valued entities are never in the distribution; `KneeLocator(curve="convex", direction="decreasing")` for **all** metrics including MI whose violation count *increases* with threshold. Quantification deferred to Phase 3. |
| F12 | Medium | P1 | V | Method-level pipeline (B) is undocumented and Docker-unreachable; notebooks' input wiring (`visualize.ipynb` references `public_analysis_results.json`) unclear. |
| F13 | Low | P2 | V | Docs drift: CLAUDE.md says `Microsoft.Extensions.Configuration`; FPC default 2 vs docs 4; `.idea/` and a WinForms `appsettings.Designer.json` stub are tracked; `GeneratedCodeAnalysisFlags.None` is set (generated code skipped — good, but must be stated in methods). |

## 8. Hypotheses carried to later phases
Phase 2: LCOM4 one-directional call edges; partial-class coupling (ClassCouplingAnalyzer dedup vs executable code of other partials); MI/CC/Bumpy definitions vs literature; `f31c4a2` diff review. Phase 3: comparator semantics, rounding (`{1:F2}` in messages loses precision: Python sees rounded values), zero-value truncation, MI curve direction, 10+offset. Phase 4: entity-ID collisions, milestone selection (F8), duplicates across milestones, structured export. Phase 5: problem score `P = F×(1+D/M)+V` **matches** `generate_problematic_toplist` (method_level_visualization.py:663-666: `findings*(1+bad_metric_count/max_metric_count)+milestone_coverage`, M = 4 method metrics / 3 class metrics); redundancy of F and V, entity identity, missing-milestone bias.

# DATA_DICTIONARY — files produced by the pipeline (schema 1.0)

## `metrics.json` (analyzer `--metrics-output`; one per analysed snapshot)
Compact UTF-8 JSON, snake_case, written atomically (temp file + move). Numbers use the invariant culture. `null` fields are omitted.

| Path | Type | Meaning |
|---|---|---|
| `schema_version` | string | `"1.0"` |
| `analyzer_version` | string | `<semver>+<git sha of the analyzer build>` |
| `configuration` | object | effective configuration: `section → setting → string` (e.g. `CyclomaticComplexityAnalysis.MaximumComplexity`); exactly what the analyzers applied |
| `configuration_sha256` | string | SHA-256 of the canonical (sorted) JSON of `configuration` |
| `source` | string | file name of the analysed `.sln/.slnx/.csproj` (no directories) |
| `started_utc`, `finished_utc`, `duration_seconds` | | run timing |
| `status` | `complete` \| `partial` \| `failed` | `complete`: every project compiled without errors and no measurement failed. `partial`: ≥ 1 project with compile errors or failed measurements. `failed`: workspace could not be opened or no project could be analysed |
| `failure` | string? | reason when `failed` |
| `workspace_diagnostics[]` | string | MSBuild workspace messages (max 50, truncated) |
| `projects[].name`, `.path` | | project name; path relative to the solution directory |
| `projects[].status` | `complete` \| `partial` \| `failed` | per project (`failed`: exception, no entities) |
| `projects[].failure` | string? | `ExceptionType: message` (≤ 300 chars) |
| `projects[].compilation` | object | `errors`, `warnings`, `source_files`, `error_ids{CSxxxx: n}`, `error_locations[{file,line,id}]` (≤ 200), `error_locations_omitted` |
| `projects[].summary` | object | `method_entities`, `class_entities`, `values`, `not_applicable`, `failed` (measurement counts) |
| `projects[].entities[]` | object | one analysed entity (below) |

Entity: `id` (Roslyn documentation-comment id, e.g. `M:Ns.C.M(System.Int32)`, `T:Ns.C`, `P:Ns.C.P`; **unique within a project**; the global key is `(project, id)` and is stable across revisions while namespace/type/name/signature are unchanged), `kind` (`method|constructor|accessor|property|indexer|class|struct|record|record_struct`), `level` (`method|class`), `name`, `containing_type`, and the **revision-specific** `file` (relative), `start_line`, `end_line` (do not use for longitudinal matching), `metrics{<metric>: {status, value?, reason?, attributes?}}`.

| Metric key | Level | Attributes |
|---|---|---|
| `cyclomatic_complexity` | method | — |
| `maintainability_index` | method | `halstead_volume`, `cyclomatic_complexity`, `logical_loc`, `mi_unclamped` |
| `bumpy_road` | method | `bump_count`, `bump_area`, `raw_score` (before the cap at 10) |
| `parameter_count` | method | — |
| `lcom4` | class | `method_count` (k), `member_count` (l), `eligible` (1/0) |
| `lcom5` | class | `method_count`, `member_count`, `access_pairs` (a), `eligible` |
| `class_coupling` | class | `unresolved_types`, `external_types`, `project_types` |

Violations are **not** stored; they are derived with the thresholds in `configuration` (or alternative ones): value `>` threshold, except Maintainability Index: value `<` threshold; LCOM only for `eligible` classes (re-computable from `method_count`/`member_count`). `bulk_analyzer.metrics_export.verify_against_diagnostics` proves that the recomputation equals the XML diagnostics.

### Denominators (always explicit)
* *measured* (per metric): entities with `status = value` in projects that are not `failed`.
* *eligible*: LCOM only — measured **and** size policy met. All other metrics: eligible = measured.
* Entity universes differ by level (methods incl. constructors/accessors/expression-bodied members vs classes/structs/records); never mix them in one rate.
* Findings per 1,000 logical LOC: sum `logical_loc` (MI attribute) over measured methods.

## `diagnostics.xml`
Legacy analyzer XML (diagnostics above the configured thresholds only) with `<AnalyzerInfo Version>` and `<Configuration>`. Retained for the HTML report and consistency checks; **not** a source of metric distributions.

## Batch layout (`<output_root>/<experiment_id>/`)
| Path | Content |
|---|---|
| `manifest.json` | experiment id, creation time, analyzer/pipeline commit (`working_tree_dirty` flag), .NET SDK, Python, platform, Docker image digest (env `IMAGE_DIGEST`), analyzer config-file hash, experiment-config hash, dataset selection (labels, groups, frameworks), milestone rules (regex per milestone, time zone), analyzer CLI settings; `environment_changes_on_resume[]` if the code/SDK changed between invocations |
| `selection/<project>.json` | per milestone: `status` (`selected`, `missing_milestone`, `ambiguous_milestone`, `no_due_date`, `no_commit`), `milestone_title`, `due_date`, `cutoff_utc`, `branch`, `commit_sha`, `committed_date`, `warnings[]`, `candidates[]` |
| `raw/<project>/<milestone>/run.json` | `status` (`complete|partial|failed|not_selected`), `reason`, `attempt`, timings, `snapshot` (copy of the selection), `analyzer_version`, `configuration_sha256`, `exit_code`, `log_tail` (≤ 2 kB), `metrics_summary`, `reused_from` (identical commit analysed under another milestone). **Written last: its presence means the run finished.** |
| `raw/<project>/<milestone>/metrics.json`, `diagnostics.xml` | analyzer outputs (immutable) |
| `private/id_map.json` | project label → GitLab project id. **Never publish.** |
| `derived/accounting.csv` | one row per configured (project, milestone): `status` (`complete|partial|failed|not_selected|not_run`), reason, attempts, commit, `reused_from`, warnings |
| `derived/calibration/threshold_sweep.csv` | `metric, diagnostic_id, population, operator, threshold, violations, n, share, knee_candidate` |
| `derived/calibration/distribution_summary.json` | per `metric/population`: `n, zeros, min, p25, median, p75, p90, p95, p99, max, mean, mad` |
| `derived/calibration/run_accounting.csv` | runs read by the calibration (status, detail) |

Pseudonymisation: project labels (`P01…`) are chosen by the researcher in `experiment.yml`; raw outputs contain student-authored *identifiers* (namespaces, class and method names) and relative file paths but no GitLab ids, author names or repository URLs. Treat `raw/` as private; publish only derived, aggregated tables.

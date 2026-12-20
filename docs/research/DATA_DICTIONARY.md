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
| `manifest.json` | experiment id, creation time, analyzer/pipeline commit (`working_tree_dirty` flag), .NET SDK, Python, platform, Docker image digest (env `IMAGE_DIGEST`), analyzer config-file hash, experiment-config hash, dataset selection (labels, groups, frameworks), milestone rules (regex per milestone, time zone, `deadline_scope`, the group-resolution rule text, explicit `group_overrides` — no GitLab ids), analyzer CLI settings; `environment_changes_on_resume[]` if the code/SDK changed between invocations |
| `selection/<project>.json` | per milestone: `status` (`selected`, `no_commit`; project scope: `missing_milestone`, `ambiguous_milestone`, `no_due_date`; **group scope: `conflicting_deadlines`, `no_reliable_date`, `project_not_in_group`**), `milestone_title`, `due_date`, `cutoff_utc`, `branch`, `commit_sha`, `committed_date`, `warnings[]`, `candidates[]`, and (new) `deadline_scope` (`group`\|`project`), `group` (label), `deadline_origin` (`own_milestone` = the project's own matching milestone carries the group date, `inherited_from_group`, `group_deadline_over_own_date` = the project's own date differs or is ambiguous and the group deadline was used, `override`), `group_dates[]` (the distinct dates observed when they conflict) |
| `selection/groups/<group>.json` | **new.** The persisted group-level resolution (reproducible resume uses exactly this): `members[]` (refs: project labels of the experiment, else `member-01…` by GitLab project id), `member_count`, and per milestone `status` (`resolved` \| `conflicting_deadlines` \| `no_reliable_date`), `due_date`, `origin` (`group_consensus` \| `group_majority` \| `override_group` \| `override_milestone_config`), `observed_dates` (`{date: [refs]}` — every distinct valid date found in the group and who has it, ambiguous projects included), `votes` (`{date: [refs]}`), `vote_counts`, `valid_votes` (one vote per project with exactly one valid date), `ambiguous_projects` (`{ref: [dates]}` — excluded from the vote), `undated_matches[]`, `members_without_match[]`, `titles[]`, `warnings[]`; `rule` = the resolution rule text. No GitLab ids. |
| `raw/<project>/<milestone>/run.json` | `status` (`complete|partial|failed|not_selected`), `reason`, `attempt`, timings, `snapshot` (copy of the selection), `analyzer_version`, `configuration_sha256`, `exit_code`, `log_tail` (≤ 2 kB), `metrics_summary`, **`generation`** (below), `reused_from` (identical commit analysed under another milestone). **Written last: its presence means the run finished.** |
| `raw/<project>/<milestone>/metrics.json`, `diagnostics.xml` | analyzer outputs (immutable) |
| `raw/<project>/<milestone>/logs/` | `unity_sync.log` (Unity Editor, verbatim), `build.log` (dotnet restore/build, only where a build ran), `analyzer.log` (analyzer CLI stdout/stderr). Verbatim tool output: raw/private (contains absolute paths and student identifiers). Size and SHA-256 are in `run.json`. |
| `private/id_map.json` | project label → GitLab project id. **Never publish.** |
| `private/group_map.json` | **new.** group label → `{gitlab_id, members: {ref → GitLab project id}}` (links the pseudonymous member refs to ids). **Never publish.** |
| `derived/selection_groups.csv` | **new** (written by `plan`). One row per group × milestone: `status`, `due_date`, `origin`, `member_count`, `observed_dates` (`date <- refs \| …`), `votes` (`date: n (refs) \| …`), `valid_votes`, `ambiguous_projects`, `undated_matches`, `members_without_match`, `warnings`. Shareable (pseudonymous). |
| `derived/selection_snapshots.csv` | **new** (written by `plan`). One row per project × milestone: `group`, `status`, `due_date`, `deadline_origin`, `cutoff_utc`, `branch`, `commit`, `committed_date`, `warnings`. |
| `derived/accounting.csv` | one row per configured (project, milestone): `status` (`complete|partial|failed|not_selected|not_run`), reason, attempts, commit, `reused_from`, `integrity`, **`generation_strategy`, `degraded`, `unity_version`**, warnings |
| `derived/calibration/threshold_sweep.csv` | `metric, diagnostic_id, population, operator, threshold, violations, n, share, knee_candidate` |
| `derived/calibration/distribution_summary.json` | per `metric/population`: `n, zeros, min, p25, median, p75, p90, p95, p99, max, mean, mad` |
| `derived/calibration/run_accounting.csv` | runs read by the calibration (status, detail) |

Pseudonymisation: project labels (`P01…`) are chosen by the researcher in `experiment.yml`; raw outputs contain student-authored *identifiers* (namespaces, class and method names) and relative file paths but no GitLab ids, author names or repository URLs. Treat `raw/` as private; publish only derived, aggregated tables.

## `run.json` → `generation` (schema 1.1, analyzer 1.3.0): how the solution that was analysed was produced
| Field | Meaning |
|---|---|
| `strategy` | `unity_editor_sync` (Editor-generated solution, no dotnet build) · `unity_synthetic_fallback` (legacy generator, **degraded**) · `dotnet_solution` (shallowest `.sln`, then `.slnx`; restore+build) · `single_project` (exactly one `.csproj`) · `none` |
| `degraded` | `true` only for `unity_synthetic_fallback`. **Exclude or analyse separately; never pool silently.** |
| `solution`, `solution_candidates[]`, `solution_candidate_count` | chosen solution (relative to the repository) and the candidates it was chosen from (`dotnet_solution`: shallowest first, `.sln` before `.slnx`, then alphabetical) |
| `checkout` | `{head, clean}`: HEAD equals the selected commit and `git status --porcelain --ignored` was empty before anything ran (no stale `Library/`, `obj/`, `bin/`, DLLs) |
| `unity.version`, `unity.revision`, `unity.requested_version` | from `ProjectSettings/ProjectVersion.txt`, read **before** the Editor ran (a newer Editor rewrites that file): the version the project *requests* |
| `unity.actual_version`, `unity.version_substituted`, `unity.version_selection_reason`, `unity.version_policy`, `unity.installed_in_requested_family[]` | the Editor that was run (`null` if none usable), whether it differs from the request, why this one (or why none), the policy (`newer_patch_same_family` or `exact`) and the installed versions of the requested major.minor family. **Substituted snapshots must be reportable separately** (see `THREATS_TO_VALIDITY.md` T-U1) |
| `unity.editor_reported_version` | version printed in the Editor's own log (best effort; a difference to `actual_version` is a warning) |
| `unity.project_root`, `unity.other_unity_projects_ignored[]` | the Unity project analysed (shallowest) and any further Unity projects in the repository (not analysed) |
| `unity.editor_found`, `editor_source`, `editor_candidates_tried` | how the Editor was located (`editors` / `editor_path_template` / `default_template` / `unresolved`) |
| `unity.committed_generated_files[]`, `rewritten_by_editor[]`, `created_by_editor[]`, `deleted_by_editor[]` | root-level `*.sln/*.slnx/*.csproj` present in the commit, and what the Editor changed (content hash before/after), created or deleted. Version-controlled files are **kept** by default |
| `unity.removed_generated_files[]` | non-empty only with the opt-in `unity.remove_committed_generated_files: true` (files removed from the working copy before the sync) |
| `unity.warnings[]` | e.g. several solutions in the project root (which was analysed and why); the analysed solution was committed and not rewritten by the Editor (regeneration not provable). Copied into `accounting.csv.warnings` |
| `unity.sync` | `command` (flag sequence `-batchmode -nographics -projectPath .. -executeMethod UnityEditor.SyncVS.SyncSolution -logFile .. -quit`; paths shown as `<repo>/…`, `<run>/…`; Editor as file name), `exit_code` (null on timeout/launch error), `timed_out`, `duration_s`, `log` (relative), `bytes`, `sha256`, `tail` |
| `unity.solution_projects`, `missing_project_count`, `missing_projects[]` | project files the generated solution references, and how many do not exist on disk (≠ 0 ⇒ `unity_sync_incomplete`) |
| `unity.failure` | the categorised reason of a failed Editor attempt (kept even when a configured fallback then succeeded) |
| `fallback` | `{policy: none\|synthetic, used, reason}`. Independent of Editor substitution: a missing Editor never enables the synthetic generator |
| `working_copy` | what generation changed in the LOCAL analysis copy relative to the commit: `modified_tracked[]`, `modified_tracked_count`, `modified_source_files[]` (`.cs`), `untracked_count`. The student repository itself is never modified (clones have pushing disabled); `ProjectVersion.txt` is expected to appear here after a substituted/newer Editor ran |
| `warnings[]` | generation-level warnings, e.g. tracked `.cs` files modified before the analysis. Copied into `accounting.csv.warnings` |
| `dotnet_build` | `{performed, exit_code, log, skipped_reason, environment_note}`. `performed: false` for Editor-generated solutions |
| `analyzer_command_args` | the analyzer command with absolute paths reduced to file names |
| `analyzer_log` | `{path, bytes, sha256, tail}` |
| `environment_scrubbed[]` | **names** (never values) of environment variables withheld from every child process that executes or loads student code |
| `failed_category` | set when no analysis was attempted: `checkout_not_clean`, `checkout_wrong_commit`, `unity_editor_not_installed`, `unity_sync_failed`, `unity_sync_timeout`, `unity_sync_no_solution`, `unity_sync_incomplete`, `unity_version_unreadable`, `unity_fallback_failed`, `unity_config_invalid`; `no_solution` and `analyzer_timeout` appear in `reason` only |

`reason` of a failed run starts with the category (`unity_sync_failed: Editor exit code 1`). Compilation health of the analysed solution stays in `metrics.json` (`projects[].compilation`: errors, warnings, `error_ids`, locations) and is summarised in `run.json.metrics_summary`.

Manifest: `analysis_workflow` (immutable on resume) records the checkout rule, solution selection rule, Unity policy (`fallback`, `extra_args`, `timeout_seconds`, `remove_committed_generated_files`, `dotnet_build_after_editor_sync: false`), the custom build command and the credential-scrubbing rule. Editor *paths* are deliberately not part of it (machine specific).

## `run.json` → `pipeline` and the accounting columns for pooling (since 2026-12-20)
`pipeline = {commit, dirty, workflow_sha256}`: repository commit of the analyzer + Python pipeline, whether the working tree was dirty, and the SHA-256 of the manifest's `analysis_workflow`. Two runs may be pooled only if all three are equal. `accounting.csv` adds `pipeline_commit`, `pipeline_dirty`, `workflow_sha256` (12 chars), `unity_requested_version`, `unity_actual_version`, `unity_version_substituted` (`unity_version` = requested, kept for compatibility). `batch_runner run` refuses to continue an experiment containing finished runs with another (or no) pipeline identity (override: `--allow-mixed-pipeline`, recorded in the manifest and not poolable); `report` prints a warning when identities are mixed and a note when substituted Editors were used.


## `derived/paper-results/` (offline RQ1/RQ2 analysis, `bulk_analyzer.paper_results`)

Anonymised aggregates only (repository codes `R001…`; no entity ids/names/files). All rates carry explicit denominators.
`dataset_validation`, `snapshot_accounting`, `identifier_uniqueness`, `thresholds_used`; RQ1: `rq1_entity_counts`, `rq1_metric_distributions`, `rq1_violation_rates` (pooled + repository-equal-weight), `rq1_flagged_entities` (unique flagged entities, 1/2/3+ metrics), `rq1_cooccurrence`, `rq1_aggregation_comparison` (illustrative, not a canonical project-level metric); RQ2: `rq2_milestone_violation_rates`, `rq2_repo_paired_changes`, `rq2_repo_change_summary`, `rq2_transitions`, `rq2_entity_turnover`, `rq2_turnover_flagged`, `rq2_sensitivity_rates|transitions|direction`; plus `RESULTS.md` and `manifest.json`. Column meanings are in the `RESULTS.md` tables and in `EXPERIMENT_PROTOCOL.md` §3c.

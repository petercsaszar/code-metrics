# PILOT_REPORT

**Status: NOT RUN.** The pilot has to be executed on a machine with GitLab access (`EXPERIMENT_PROTOCOL.md` §3). This file is a template that is filled in from the returned `manifest.json`, `accounting.csv` and calibration tables; no value below may be written before it exists.

| Item | Value |
|---|---|
| Experiment id / analyzer commit / SDK | _from manifest_ |
| Projects (labels, frameworks) | _from experiment.yml_ |
| Selected commits per milestone | _from selection/*.json (labels only)_ |
| Attempted / complete / partial / failed / not_selected | _from accounting.csv_ |
| Failure categories (count) | _compile errors by id, restore, no solution, timeout, other_ |
| Integrity checks (`ok` / total) | |
| Milestone spot-check result | |
| Wall-clock per snapshot, disk, memory | |
| Findings on instrument behaviour (generated code, coupling unresolved share, LCOM4 event handlers, MI scale, Bumpy saturation) | |
| Remaining blockers / decisions for the author | |

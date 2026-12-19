"""
config_path.py

Locating and interpreting the LEGACY ``config.yml`` (used by analyzer.py, milestone_commit_finder.py, latest_snapshot_analyzer.py,
method_analyzer.py, public_project_analyzer.py). Import-safe (stdlib only).

Defects of the previous handling (``os.getenv("ANALYZER_CONFIG", os.getenv("CONFIG_PATH", "config.yml"))``):
  1. the default ``config.yml`` was resolved against the current working directory only, so ``python -m bulk_analyzer.x`` from
     any other directory (or a scheduler/IDE/Windows shortcut) failed with a bare FileNotFoundError;
  2. a relative ANALYZER_CONFIG was silently CWD-relative as well, with no hint which file was meant;
  3. relative tool locations *inside* the file (``../CodeMetricsAnalyzer/...`` in config.example.yml) are written relative to the
     config file, but were used relative to the CWD, so ``analyzer.project_dir`` pointed outside the repository.

Behaviour kept: ANALYZER_CONFIG, then CONFIG_PATH, then ``./config.yml`` - and everything that worked before resolves to the same file.
New: fall back to ``bulk_analyzer/config.yml`` and ``<repo>/config.yml``; always return an ABSOLUTE path; a clear error that lists
every location tried; config-file-relative resolution of the analyzer tool locations (CWD-relative still wins when it exists).
"""

from __future__ import annotations

import os
from typing import Mapping

PACKAGE_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(PACKAGE_DIR)
ENV_VARS = ("ANALYZER_CONFIG", "CONFIG_PATH")

# keys under ``analyzer:`` that hold file-system locations of tools (NOT clone/output directories: their CWD-relative meaning
# is relied upon by Docker and by documented workflows and is deliberately left unchanged)
PATH_KEYS = ("solution_dir", "project_dir", "msbuild_dir")


class ConfigNotFound(FileNotFoundError):
    pass


def resolve_config_path(env: Mapping[str, str] | None = None, cwd: str | None = None) -> str:
    env = os.environ if env is None else env
    cwd = os.getcwd() if cwd is None else cwd
    tried: list[str] = []
    for var in ENV_VARS:
        value = env.get(var)
        if value:
            expanded = os.path.expanduser(value)
            # a relative value is looked up in the cwd first (previous behaviour), then next to the package (milestone_commit_finder's old fallback)
            options = [os.path.abspath(os.path.join(cwd, expanded))]
            if not os.path.isabs(expanded):
                options += [os.path.join(PACKAGE_DIR, expanded), os.path.join(REPO_ROOT, expanded)]
            for candidate in options:
                if os.path.isfile(candidate):
                    return os.path.abspath(candidate)
            raise ConfigNotFound(f"{var} points to '{value}', which does not exist. Tried:\n  " + "\n  ".join(os.path.abspath(o) for o in options))
    for candidate in (os.path.join(cwd, "config.yml"), os.path.join(PACKAGE_DIR, "config.yml"), os.path.join(REPO_ROOT, "config.yml")):
        candidate = os.path.abspath(candidate)
        tried.append(candidate)
        if os.path.isfile(candidate):
            return candidate
    raise ConfigNotFound("legacy config.yml not found. Tried:\n  " + "\n  ".join(tried) +
                         "\nCopy bulk_analyzer/config.example.yml to bulk_analyzer/config.yml, or set ANALYZER_CONFIG to its path.")


def resolve_config_relative_paths(config: dict, config_path: str, cwd: str | None = None) -> list[str]:
    """Make the ``analyzer.*`` tool locations absolute. Returns human-readable notes about what was changed/unresolvable.

    A relative value is kept CWD-relative when it exists there (backwards compatible); otherwise it is resolved against the
    directory of the config file; otherwise it is left untouched and reported.
    """
    cwd = os.getcwd() if cwd is None else cwd
    base = os.path.dirname(os.path.abspath(config_path))
    notes: list[str] = []
    section = config.get("analyzer") if isinstance(config, dict) else None
    if not isinstance(section, dict):
        return notes
    for key in PATH_KEYS:
        value = section.get(key)
        if not isinstance(value, str) or not value or os.path.isabs(value):
            continue
        by_cwd = os.path.abspath(os.path.join(cwd, value))
        by_config = os.path.abspath(os.path.join(base, value))
        if os.path.exists(by_cwd):
            section[key] = by_cwd
        elif os.path.exists(by_config):
            section[key] = by_config
            notes.append(f"analyzer.{key}: '{value}' resolved relative to the config file")
        else:
            notes.append(f"analyzer.{key}: '{value}' does not exist relative to the working directory or the config file")
    return notes

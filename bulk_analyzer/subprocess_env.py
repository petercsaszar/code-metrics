"""
subprocess_env.py

Environment hygiene for processes that execute or load STUDENT-AUTHORED code (Unity Editor, ``dotnet build``/MSBuild,
the analyzer CLI via MSBuildWorkspace, custom build commands). Such code can contain build tasks, source generators,
analyzers, editor scripts and test hooks, so it must never inherit GitLab or other credentials from the batch process.

Import-safe (stdlib only). Only variable NAMES are ever returned or logged, never values.
"""

from __future__ import annotations

import os
import re
from typing import Iterable, Mapping

# Names that look like credentials. Deliberately NOT a bare "AUTH" (would match GIT_AUTHOR_NAME, OAUTH-less tooling ...).
_SECRET_NAME = re.compile(
    r"(TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|API[_-]?KEY|APIKEY|PRIVATE[_-]?KEY|ACCESS[_-]?KEY|SESSION[_-]?KEY)", re.IGNORECASE)

# Credential carriers that do not look like secrets by name.
_EXPLICIT_NAMES = {"SSH_AUTH_SOCK", "SSH_ASKPASS", "GIT_ASKPASS", "GIT_CONFIG_PARAMETERS", "CI_JOB_JWT", "CI_JOB_JWT_V2"}
_EXPLICIT_PREFIXES = ("GITLAB_", "GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_", "GIT_CONFIG_COUNT", "CI_JOB_", "CI_REGISTRY_")
# NuGet feed credentials (NuGetPackageSourceCredentials_<feed>) are caught by the CREDENTIAL pattern; NUGET_PACKAGES / NUGET_HTTP_CACHE_PATH and
# other NUGET_* settings are NOT secrets and are kept (removing them would silently change restore behaviour).
# Variables that merely LOOK secret but are required for tooling can be re-admitted explicitly via ``keep``.

MIN_SECRET_VALUE_LENGTH = 8


def is_secret_name(name: str) -> bool:
    upper = name.upper()
    return (name in _EXPLICIT_NAMES or upper in _EXPLICIT_NAMES or upper.startswith(tuple(p.upper() for p in _EXPLICIT_PREFIXES))
            or bool(_SECRET_NAME.search(name)))


def sanitized_env(base: Mapping[str, str] | None = None, secret_values: Iterable[str] = (), keep: Iterable[str] = ()) -> tuple[dict, list[str]]:
    """Return ``(env, removed_names)``.

    * drops variables whose NAME looks like a credential (see above);
    * drops variables whose VALUE contains one of ``secret_values`` (e.g. the GitLab token under an unexpected name);
    * ``keep`` re-admits specific names (case-insensitive) after review.
    """
    base = dict(os.environ if base is None else base)
    keep_upper = {k.upper() for k in keep}
    secrets = [s for s in secret_values if s and len(s) >= MIN_SECRET_VALUE_LENGTH]
    env, removed = {}, []
    for name, value in base.items():
        if name.upper() in keep_upper:
            env[name] = value
        elif is_secret_name(name) or any(s in value for s in secrets):
            removed.append(name)
        else:
            env[name] = value
    return env, sorted(removed)

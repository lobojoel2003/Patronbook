"""Version and build information.

The semantic version lives in ``patronbook.__version__``. CI stamps the build number
and commit into the environment (``PATRONBOOK_BUILD`` and ``PATRONBOOK_COMMIT``) when it
builds a release image, so a running instance can say exactly what it is.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from patronbook import __version__


@dataclass(frozen=True)
class BuildInfo:
    version: str
    build: str
    commit: str

    @property
    def short_commit(self) -> str:
        return self.commit[:7]

    @property
    def label(self) -> str:
        parts = [f"v{self.version}"]
        if self.build:
            parts.append(f"build {self.build}")
        if self.commit:
            parts.append(self.short_commit)
        return " · ".join(parts)


def build_info() -> BuildInfo:
    return BuildInfo(
        version=__version__,
        build=os.environ.get("PATRONBOOK_BUILD", "").strip(),
        commit=os.environ.get("PATRONBOOK_COMMIT", "").strip(),
    )

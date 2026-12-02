from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import urlsplit

REDIRECT = "redirect"  # old URL must answer with a permanent redirect to a target
GONE = "gone"  # retired URL must answer 410
KEEP = "keep"  # URL keeps its address: must answer 200 and name itself as canonical


@dataclass(frozen=True)
class Rule:
    source: str  # path (and query) of the old URL, e.g. /old-page/
    kind: str  # REDIRECT, GONE or KEEP
    code: int  # expected status: 301/308, 410, 200
    target: str = ""  # where a redirect must lead (path or full URL)
    line: str = ""  # where the rule came from, for the report


@dataclass
class Skipped:
    source: str
    reason: str


@dataclass
class Failure:
    source: str
    kind: str
    check: str  # short machine name of the check that failed
    expected: str
    actual: str

    def as_dict(self) -> dict:
        return self.__dict__.copy()


@dataclass
class Result:
    checked: int = 0
    failures: list[Failure] = field(default_factory=list)
    skipped: list[Skipped] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.failures


def path_of(url: str) -> str:
    """Path plus query of a URL, so staging and production hosts compare equal."""
    parts = urlsplit(url)
    path = parts.path or "/"
    return path + ("?" + parts.query if parts.query else "")


def host_of(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()

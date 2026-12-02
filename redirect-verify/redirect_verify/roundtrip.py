from __future__ import annotations

from .model import Rule


def _key(rule: Rule) -> str:
    return rule.source.rstrip("/").lower() or "/"


def compare(intended: list[Rule], actual: list[Rule]) -> dict[str, list[str]]:
    """Compare the map you meant to load with what the redirect plugin now holds.

    An import can drop or alter rows without an error. This catches that
    before any URL is requested.
    """
    want = {_key(r): r for r in intended}
    have = {_key(r): r for r in actual}
    missing = [want[k].source for k in want if k not in have]
    extra = [have[k].source for k in have if k not in want]
    changed = []
    for k in want.keys() & have.keys():
        w, h = want[k], have[k]
        if (w.kind, w.code, w.target.rstrip("/")) != (h.kind, h.code, h.target.rstrip("/")):
            changed.append(f"{w.source}: meant {w.code} {w.target or '(no target)'}, loaded {h.code} {h.target or '(no target)'}")
    return {"missing": sorted(missing), "extra": sorted(extra), "changed": sorted(changed)}

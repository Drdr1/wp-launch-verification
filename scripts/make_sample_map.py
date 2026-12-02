#!/usr/bin/env python3
"""Build a redirect map the size of a real relaunch: 320 redirects, 580 retired pages, 120 unchanged.

Writes sample/redirect-map.json (Redirection import format), sample/keep.txt and
sample/pages.txt (the pages that must exist for the map to be valid).
"""

from __future__ import annotations

import json
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "sample"
TARGETS = [f"/services/topic-{n}/" for n in range(20)]
SECTIONS = ["blog", "articles", "resources", "news", "library"]


def redirect(source: str, target: str) -> dict:
    return {
        "url": source,
        "match_type": "url",
        "regex": False,
        "enabled": True,
        "action_type": "url",
        "action_code": 301,
        "action_data": {"url": target},
        "group_id": 1,
    }


def retired(source: str) -> dict:
    return {"url": source, "match_type": "url", "regex": False, "enabled": True, "action_type": "error", "action_code": 410, "action_data": "", "group_id": 1}


def main() -> None:
    OUT.mkdir(exist_ok=True)
    items = []
    for n in range(320):
        section = SECTIONS[n % len(SECTIONS)]
        # A mix of the shapes old sites really have: .html files, dated posts, no trailing slash.
        source = [f"/{section}/old-article-{n}.html", f"/{section}/2014/0{n % 9 + 1}/post-{n}/", f"/{section}/legacy-page-{n}"][n % 3]
        items.append(redirect(source, TARGETS[n % len(TARGETS)]))
    for n in range(580):
        section = SECTIONS[n % len(SECTIONS)]
        items.append(retired([f"/{section}/retired-{n}/", f"/tag/old-tag-{n}/", f"/{section}/archive-{n}.html"][n % 3]))
    keep = [f"/insights/unchanged-{n}/" for n in range(120)]

    (OUT / "redirect-map.json").write_text(json.dumps({"plugin": {"version": "5.10.1"}, "redirects": items}, indent=1) + "\n")
    (OUT / "keep.txt").write_text("# URLs that keep their address\n" + "\n".join(keep) + "\n")
    (OUT / "pages.txt").write_text("\n".join(TARGETS + keep) + "\n")
    print(f"{len(items)} rules, {len(keep)} unchanged URLs, {len(TARGETS) + len(keep)} pages")


if __name__ == "__main__":
    main()

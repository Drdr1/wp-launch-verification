from __future__ import annotations

import csv
import json
from pathlib import Path

from .model import GONE, KEEP, REDIRECT, Rule, Skipped, host_of, path_of

PERMANENT = {301, 308}


def load_redirection_json(path: str | Path) -> tuple[list[Rule], list[Skipped]]:
    """Read a Redirection-plugin export/import file.

    Rules the tool cannot judge by itself (regular expressions, rules that
    depend on login state or headers, disabled rules) are returned as skipped,
    with the reason, so they are reviewed by hand and not silently ignored.
    """
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    items = data["redirects"] if isinstance(data, dict) else data
    rules: list[Rule] = []
    skipped: list[Skipped] = []

    for n, item in enumerate(items, start=1):
        source = str(item.get("url", "")).strip()
        where = f"{Path(path).name}#{n}"
        if not source:
            skipped.append(Skipped(where, "no source URL"))
            continue
        if not item.get("enabled", True):
            skipped.append(Skipped(source, "rule is disabled"))
            continue
        if item.get("regex"):
            skipped.append(Skipped(source, "regular expression: test with real example URLs"))
            continue
        if item.get("match_type", "url") != "url":
            skipped.append(Skipped(source, f"depends on {item.get('match_type')}: test by hand"))
            continue

        action = item.get("action_type", "url")
        code = int(item.get("action_code", 301) or 0)
        if action == "url":
            data_field = item.get("action_data")
            target = data_field.get("url", "") if isinstance(data_field, dict) else str(data_field or "")
            if not target:
                skipped.append(Skipped(source, "redirect has no target"))
                continue
            rules.append(Rule(path_of(source), REDIRECT, code, target.strip(), where))
        elif action == "error":
            rules.append(Rule(path_of(source), GONE, code, "", where))
        else:
            skipped.append(Skipped(source, f"action '{action}' is not a redirect or an error"))
    return rules, skipped


def load_keep_list(path: str | Path) -> list[Rule]:
    """One URL per line: addresses that stay the same and must answer 200."""
    rules = []
    for n, raw in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if line and not line.startswith("#"):
            rules.append(Rule(path_of(line), KEEP, 200, "", f"{Path(path).name}:{n}"))
    return rules


def load_csv(path: str | Path) -> tuple[list[Rule], list[Skipped]]:
    """Plain spreadsheet map with columns: source, code, target.

    code 301/308 with a target is a redirect, 410 is a retired page,
    200 is an address that stays.
    """
    rules: list[Rule] = []
    skipped: list[Skipped] = []
    with Path(path).open(newline="", encoding="utf-8-sig") as handle:
        for n, row in enumerate(csv.DictReader(handle), start=2):
            source = (row.get("source") or "").strip()
            where = f"{Path(path).name}:{n}"
            if not source:
                continue
            try:
                code = int((row.get("code") or "").strip())
            except ValueError:
                skipped.append(Skipped(source, "status code is not a number"))
                continue
            target = (row.get("target") or "").strip()
            if code in PERMANENT or code in (302, 307):
                if not target:
                    skipped.append(Skipped(source, "redirect has no target"))
                    continue
                rules.append(Rule(path_of(source), REDIRECT, code, target, where))
            elif code == 200:
                rules.append(Rule(path_of(source), KEEP, 200, "", where))
            else:
                rules.append(Rule(path_of(source), GONE, code, "", where))
    return rules, skipped


def find_conflicts(rules: list[Rule], site_hosts: frozenset[str] = frozenset()) -> list[str]:
    """Problems visible in the map itself, before any request is made.

    site_hosts: hostnames that are this site (production and staging), so a
    full-URL target on one of them is treated like a path on the site.
    """
    problems: list[str] = []
    by_source: dict[str, Rule] = {}
    for rule in rules:
        key = rule.source.rstrip("/").lower() or "/"
        other = by_source.get(key)
        if other and (other.kind, other.target) != (rule.kind, rule.target):
            problems.append(f"{rule.source}: listed twice with different outcomes ({other.line} and {rule.line})")
        by_source.setdefault(key, rule)

    redirect_sources = {r.source.rstrip("/").lower() or "/" for r in rules if r.kind == REDIRECT}
    gone_sources = {r.source.rstrip("/").lower() or "/" for r in rules if r.kind == GONE}
    for rule in rules:
        if rule.kind != REDIRECT:
            continue
        target = path_of(rule.target).rstrip("/").lower() or "/"
        if "://" not in rule.target or host_of(rule.target) in site_hosts:
            if target in redirect_sources:
                problems.append(f"{rule.source}: target {rule.target} is itself redirected (chain)")
            if target in gone_sources:
                problems.append(f"{rule.source}: target {rule.target} is a retired page (410)")
        if rule.code not in PERMANENT:
            problems.append(f"{rule.source}: redirect is {rule.code}, not permanent")
    return problems

import json

from redirect_verify.cli import main
from redirect_verify.loader import find_conflicts, load_csv, load_keep_list, load_redirection_json
from redirect_verify.model import GONE, KEEP, REDIRECT, Rule
from redirect_verify.roundtrip import compare


def redirection_file(tmp_path, items):
    path = tmp_path / "map.json"
    path.write_text(json.dumps({"plugin": {"version": "5.10.1"}, "redirects": items}))
    return path


def item(url, target=None, code=301, **extra):
    base = {"url": url, "match_type": "url", "regex": False, "enabled": True, "action_code": code}
    if target is None:
        base.update(action_type="error", action_data="")
    else:
        base.update(action_type="url", action_data={"url": target})
    base.update(extra)
    return base


def test_reads_redirects_and_retired_pages(tmp_path):
    rules, skipped = load_redirection_json(redirection_file(tmp_path, [item("/old/", "/new/"), item("/retired/", None, 410)]))
    assert [(r.source, r.kind, r.code, r.target) for r in rules] == [("/old/", REDIRECT, 301, "/new/"), ("/retired/", GONE, 410, "")]
    assert skipped == []


def test_rules_it_cannot_judge_are_listed_not_dropped(tmp_path):
    rules, skipped = load_redirection_json(
        redirection_file(
            tmp_path,
            [
                item("^/blog/(.*)", "/news/$1", regex=True),
                item("/members/", "/login/", match_type="login"),
                item("/off/", "/new/", enabled=False),
                item("/empty/", ""),
                item("/passthrough/", "/x/", action_type="pass"),
            ],
        )
    )
    assert rules == []
    assert len(skipped) == 5
    assert any("regular expression" in s.reason for s in skipped)


def test_csv_and_keep_list(tmp_path):
    csv_file = tmp_path / "map.csv"
    csv_file.write_text("source,code,target\n/old/,301,/new/\n/retired/,410,\n/same/,200,\n/bad/,abc,\n")
    rules, skipped = load_csv(csv_file)
    assert [r.kind for r in rules] == [REDIRECT, GONE, KEEP]
    assert len(skipped) == 1
    keep = tmp_path / "keep.txt"
    keep.write_text("# unchanged\nhttps://www.example.com/services/\n\n/about/\n")
    assert [r.source for r in load_keep_list(keep)] == ["/services/", "/about/"]


def test_map_problems_found_before_any_request():
    rules = [
        Rule("/a/", REDIRECT, 301, "/b/"),
        Rule("/b/", REDIRECT, 301, "/c/"),  # /a/ -> /b/ -> /c/ is a chain
        Rule("/d/", REDIRECT, 301, "/gone/"),
        Rule("/gone/", GONE, 410),  # redirecting into a retired page
        Rule("/e/", REDIRECT, 302, "/c/"),  # temporary
        Rule("/f/", REDIRECT, 301, "/x/"),
        Rule("/F", REDIRECT, 301, "/y/"),  # same URL listed twice, two outcomes
        Rule("/g/", REDIRECT, 301, "https://www.example.com/b/"),
    ]
    problems = find_conflicts(rules, frozenset({"www.example.com"}))
    text = "\n".join(problems)
    assert "/a/: target /b/ is itself redirected" in text
    assert "/d/: target /gone/ is a retired page" in text
    assert "/e/: redirect is 302" in text
    assert "listed twice" in text
    assert "/g/: target https://www.example.com/b/ is itself redirected" in text


def test_roundtrip_spots_dropped_and_altered_rows():
    intended = [Rule("/a/", REDIRECT, 301, "/x/"), Rule("/b/", GONE, 410), Rule("/c/", REDIRECT, 301, "/y/")]
    loaded = [Rule("/a/", REDIRECT, 301, "/x"), Rule("/c/", REDIRECT, 301, "/"), Rule("/z/", GONE, 410)]
    diff = compare(intended, loaded)
    assert diff["missing"] == ["/b/"]
    assert diff["extra"] == ["/z/"]
    assert len(diff["changed"]) == 1 and diff["changed"][0].startswith("/c/")


def test_cli_exit_codes_and_report(site, tmp_path, capsys):
    site.ok("/new/")
    site.redirect("/old/", "/new/")
    good = redirection_file(tmp_path, [item("/old/", "/new/")])
    report = tmp_path / "report.json"
    assert main(["check", "--map", str(good), "--base", site.base, "--report", str(report)]) == 0
    assert "RESULT: PASS" in capsys.readouterr().out
    assert json.loads(report.read_text())["failures"] == []

    site.routes.pop("/old/")
    assert main(["check", "--map", str(good), "--base", site.base, "--report", str(report)]) == 1
    out = capsys.readouterr().out
    assert "RESULT: FAIL" in out and "/old/" in out
    assert json.loads(report.read_text())["failures"][0]["check"] == "status"
    assert (tmp_path / "report.csv").read_text().count("\n") == 2

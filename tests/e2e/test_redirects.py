"""The redirect map, loaded into the real Redirection plugin on a real WordPress site."""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import BASE, ROOT, sql, wp
from redirect_verify.checker import Checker
from redirect_verify.loader import find_conflicts, load_keep_list, load_redirection_json
from redirect_verify.model import GONE, REDIRECT
from redirect_verify.roundtrip import compare

MAP = ROOT / "sample" / "redirect-map.json"
KEEP = ROOT / "sample" / "keep.txt"


def site_sql(query: str, args: tuple = ()) -> list[dict]:
    return sql(query, args, database="wp_site")


def set_query_handling(mode: str) -> None:
    wp("option", "patch", "update", "redirection_options", "flag_query", mode)


@pytest.fixture(scope="module")
def loaded():
    """Import the 900-rule map exactly as a launch would."""
    wp("plugin", "activate", "redirection")
    wp("eval-file", str(ROOT / "tests" / "e2e" / "make-pages.php"), str(ROOT / "sample" / "pages.txt"))
    site_sql("TRUNCATE TABLE wp_redirection_items")
    out = wp("redirection", "import", str(MAP))
    set_query_handling("pass")
    rules, skipped = load_redirection_json(MAP)
    return {"import_output": out, "rules": rules, "skipped": skipped, "keep": load_keep_list(KEEP)}


@pytest.fixture(autouse=True)
def restore_after(loaded):
    yield
    wp("plugin", "activate", "redirection")
    set_query_handling("pass")


def sample(rules, kind, n=25):
    return [r for r in rules if r.kind == kind][:n]


def test_map_is_sound_before_anything_is_loaded(loaded):
    assert loaded["skipped"] == []
    assert find_conflicts(loaded["rules"] + loaded["keep"]) == []
    kinds = [r.kind for r in loaded["rules"]]
    assert (kinds.count(REDIRECT), kinds.count(GONE), len(loaded["keep"])) == (320, 580, 120)


def test_import_loads_every_rule_unchanged(loaded, tmp_path):
    assert "900 created" in loaded["import_output"]
    export = tmp_path / "export.json"
    wp("redirection", "export", "wordpress", str(export))
    held, _ = load_redirection_json(export)
    assert compare(loaded["rules"], held) == {"missing": [], "extra": [], "changed": []}


def test_whole_map_passes_on_the_running_site(loaded):
    result = Checker(BASE, workers=8).run(loaded["rules"] + loaded["keep"])
    assert result.checked == 1020
    assert result.ok, [f.as_dict() for f in result.failures[:10]]


def test_default_plugin_setting_breaks_every_link_that_carries_a_tracking_parameter(loaded):
    """Found while building this lab, and the reason the verifier tests URL variants.

    Redirection's default is to match the query string exactly. An old URL that
    arrives from an ad or a newsletter with ?utm_source=... then misses its rule
    and lands on a 404, although the plain URL redirects correctly.
    """
    rules = sample(loaded["rules"], REDIRECT) + sample(loaded["rules"], GONE)
    set_query_handling("exact")
    broken = Checker(BASE).run(rules)
    assert {f.check for f in broken.failures} == {"variant_query"}
    assert len(broken.failures) == len(rules)

    set_query_handling("pass")
    assert Checker(BASE).run(rules).ok


def test_a_rule_lost_after_import_is_named_exactly(loaded, tmp_path):
    victim = sample(loaded["rules"], REDIRECT, 40)[-1]
    saved = site_sql("SELECT * FROM wp_redirection_items WHERE url = %s", (victim.source,))
    site_sql("DELETE FROM wp_redirection_items WHERE url = %s", (victim.source,))
    try:
        result = Checker(BASE, variants=()).run(sample(loaded["rules"], REDIRECT, 40))
        assert [(f.source, f.check) for f in result.failures] == [(victim.source, "status")]

        export = tmp_path / "export.json"
        wp("redirection", "export", "wordpress", str(export))
        assert compare(loaded["rules"], load_redirection_json(export)[0])["missing"] == [victim.source]
    finally:
        row = saved[0]
        columns = ", ".join(f"`{c}`" for c in row)
        site_sql(f"INSERT INTO wp_redirection_items ({columns}) VALUES ({', '.join(['%s'] * len(row))})", tuple(row.values()))


def test_a_redirect_quietly_repointed_at_the_homepage_is_caught(loaded):
    victim = sample(loaded["rules"], REDIRECT, 5)[-1]
    original = site_sql("SELECT action_data FROM wp_redirection_items WHERE url = %s", (victim.source,))[0]["action_data"]
    site_sql("UPDATE wp_redirection_items SET action_data = '/' WHERE url = %s", (victim.source,))
    try:
        result = Checker(BASE, variants=()).run(sample(loaded["rules"], REDIRECT, 5))
        assert [(f.source, f.check) for f in result.failures] == [(victim.source, "target")]
    finally:
        site_sql("UPDATE wp_redirection_items SET action_data = %s WHERE url = %s", (original, victim.source))


def test_redirect_plugin_switched_off_fails_everything(loaded):
    """The real incident behind this lab: a migration restore left the plugin inactive."""
    rules = sample(loaded["rules"], REDIRECT) + sample(loaded["rules"], GONE)
    wp("plugin", "deactivate", "redirection")
    result = Checker(BASE, variants=()).run(rules)
    assert len(result.failures) == len(rules)
    assert {f.check for f in result.failures} == {"status"}

    wp("plugin", "activate", "redirection")
    assert Checker(BASE, variants=()).run(rules).ok


def test_retired_pages_answer_410_and_unknown_pages_a_real_404(loaded):
    checker = Checker(BASE)
    gone = sample(loaded["rules"], GONE, 3)
    assert [checker.fetch(r.source).status for r in gone] == [410, 410, 410]
    assert checker.check_404() == []


def test_sample_files_are_the_ones_the_generator_writes():
    assert MAP.exists() and KEEP.exists() and Path(ROOT / "sample" / "pages.txt").exists()

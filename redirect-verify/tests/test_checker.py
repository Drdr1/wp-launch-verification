"""Every way a redirect map goes wrong in practice, and proof the tool catches it."""

from redirect_verify.checker import Checker
from redirect_verify.model import GONE, KEEP, REDIRECT, Rule


def checks(result):
    return sorted({f.check for f in result.failures})


def run(site, rules, **kw):
    kw.setdefault("workers", 4)
    return Checker(site.base, **kw).run(rules)


def test_clean_map_passes(site):
    site.ok("/new/")
    site.ok("/about/")
    site.redirect("/old/", "/new/")
    site.gone("/retired/")
    result = run(site, [Rule("/old/", REDIRECT, 301, "/new/"), Rule("/retired/", GONE, 410), Rule("/about/", KEEP, 200)])
    assert result.ok, result.failures
    assert result.checked == 3


def test_redirect_missing_is_caught(site):
    site.ok("/new/")
    result = run(site, [Rule("/old/", REDIRECT, 301, "/new/")])
    assert checks(result) == ["status"]
    assert "404" in result.failures[0].actual


def test_temporary_redirect_is_caught(site):
    site.ok("/new/")
    site.redirect("/old/", "/new/", code=302)
    result = run(site, [Rule("/old/", REDIRECT, 301, "/new/")])
    assert checks(result) == ["status"]
    assert "temporary" in result.failures[0].actual


def test_wrong_target_is_caught(site):
    site.ok("/new/")
    site.ok("/")
    site.redirect("/old/", "/")  # the classic: everything dumped on the homepage
    result = run(site, [Rule("/old/", REDIRECT, 301, "/new/")])
    assert checks(result) == ["target"]


def test_chain_is_caught(site):
    site.ok("/final/")
    site.redirect("/middle/", "/final/")
    site.redirect("/old/", "/middle/")
    result = run(site, [Rule("/old/", REDIRECT, 301, "/middle/")])
    assert checks(result) == ["chain"]


def test_redirect_to_missing_page_is_caught(site):
    site.redirect("/old/", "/new/")  # /new/ was never created
    result = run(site, [Rule("/old/", REDIRECT, 301, "/new/")])
    assert checks(result) == ["target_broken"]


def test_retired_page_answering_404_or_200_is_caught(site):
    site.ok("/still-here/")
    result = run(site, [Rule("/retired/", GONE, 410), Rule("/still-here/", GONE, 410)])
    assert checks(result) == ["status"]
    assert len(result.failures) == 2


def test_trailing_slash_variant_is_caught(site):
    site.ignore_slash = False
    site.ok("/new/")
    site.redirect("/old/", "/new/")  # /old (no slash) is not covered
    result = run(site, [Rule("/old/", REDIRECT, 301, "/new/")])
    assert checks(result) == ["variant_slash"]


def test_query_string_variant_is_caught(site):
    site.ignore_query = False
    site.ok("/new/")
    site.redirect("/old/", "/new/")  # /old/?utm_source=... falls through to a 404
    result = run(site, [Rule("/old/", REDIRECT, 301, "/new/")])
    assert checks(result) == ["variant_query"]


def test_query_string_passed_through_to_target_is_fine(site):
    site.ignore_query = False
    site.ok("/new/")
    site.redirect("/old/", "/new/")
    site.redirect("/old/?utm_source=verify", "/new/?utm_source=verify")
    site.routes["/new/?utm_source=verify"] = site.routes["/new/"]
    result = run(site, [Rule("/old/", REDIRECT, 301, "/new/")])
    assert result.ok, result.failures


def test_full_production_url_in_map_matches_staging(site):
    site.ok("/new/")
    site.redirect("/old/", "/new/")
    rule = Rule("/old/", REDIRECT, 301, "https://www.example.com/new/")
    assert not run(site, [rule]).ok  # unknown host: treated as off-site
    assert run(site, [rule], site_hosts=frozenset({"www.example.com"})).ok


def test_redirect_leaving_the_site_when_it_should_not_is_caught(site):
    site.ok("/new/")
    site.redirect("/old/", "https://other.example.net/new/")
    result = run(site, [Rule("/old/", REDIRECT, 301, "/new/")])
    assert checks(result) == ["target"]


def test_unchanged_page_problems_are_caught(site):
    site.ok("/fine/")
    site.ok("/no-canonical/", canonical=None)
    site.ok("/wrong-canonical/", canonical="/somewhere-else/")
    site.redirect("/moved/", "/fine/")
    rules = [Rule(p, KEEP, 200) for p in ("/fine/", "/no-canonical/", "/wrong-canonical/", "/moved/", "/missing/")]
    result = run(site, rules)
    assert checks(result) == ["canonical", "canonical_missing", "status"]
    assert len(result.failures) == 4


def test_canonical_pointing_at_production_host_is_accepted_on_staging(site):
    site.ok("/page/", canonical="https://www.example.com/page/")
    rule = Rule("/page/", KEEP, 200)
    assert checks(run(site, [rule])) == ["canonical"]
    assert run(site, [rule], site_hosts=frozenset({"www.example.com"})).ok


def test_noindex_only_fails_when_launch_mode_is_on(site):
    site.ok("/page/", robots="noindex, nofollow")
    rule = Rule("/page/", KEEP, 200)
    assert run(site, [rule]).ok  # staging is allowed to be noindex
    assert checks(run(site, [rule], expect_indexable=True)) == ["noindex"]


def test_soft_404_is_caught(site):
    site.ok("/")
    original = site.lookup
    site.lookup = lambda raw: (200, "", "we could not find that") if raw.startswith("/__verify-") else original(raw)
    result = run(site, [])
    assert checks(result) == ["real_404"]


def test_site_down_is_reported_not_crashed():
    result = Checker("http://127.0.0.1:9", timeout=1).run([Rule("/old/", REDIRECT, 301, "/new/")])
    assert "unreachable" in checks(result)


def test_never_follows_a_redirect_by_itself(site):
    site.ok("/new/")
    site.redirect("/old/", "/new/")
    run(site, [Rule("/old/", REDIRECT, 301, "/new/")], variants=())
    assert site.hits.count("/old/") == 1 and site.hits.count("/new/") == 1


def test_large_map(site):
    site.ok("/landing/")
    rules = []
    for n in range(320):
        site.redirect(f"/old-{n}/", "/landing/")
        rules.append(Rule(f"/old-{n}/", REDIRECT, 301, "/landing/"))
    for n in range(580):
        site.gone(f"/retired-{n}/")
        rules.append(Rule(f"/retired-{n}/", GONE, 410))
    for n in range(120):
        site.ok(f"/kept-{n}/")
        rules.append(Rule(f"/kept-{n}/", KEEP, 200))
    site.routes.pop("/old-17/")  # one redirect lost
    site.routes["/retired-200/"] = (404, "", "")  # one 410 downgraded to 404
    result = run(site, rules, workers=16)
    assert result.checked == 1020
    assert sorted(f.source for f in result.failures) == ["/old-17/", "/retired-200/"]

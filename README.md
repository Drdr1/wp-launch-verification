# wp-launch-verification

Two things decide whether a WordPress relaunch keeps its search traffic and its leads:

1. every old URL answers the way the redirect map says it should, and
2. every inquiry from the new forms reaches the CRM once, even on a bad day.

This repository contains a working tool for each, and the tests that prove them
on a real WordPress site.

| | What it is | How it is tested |
|---|---|---|
| [`redirect-verify/`](redirect-verify) | A command-line checker for a redirect map: redirects, retired pages (410) and unchanged URLs. Reads the Redirection plugin's import file directly. | 25 tests against a fake site, one per way a redirect map goes wrong. 9 more against the real Redirection plugin with a 900-rule map. |
| [`plugin/lead-bridge/`](plugin/lead-bridge) | A WordPress plugin that writes partial and completed form entries to an outside CRM database as a single record. | 22 tests on real WordPress with the CRM on a separate database and its own restricted login. |

All 56 tests pass locally on WordPress 6.8, PHP 8.3, MariaDB 10.11 and Redirection 5.10.1.

## What building it turned up

**Redirection's default setting breaks every old link that carries a tracking parameter.**
Out of the box the plugin matches the query string exactly. `/old-page/` redirects,
but `/old-page/?utm_source=newsletter` misses its rule and returns a 404. On the
900-rule sample map, all 900 rules failed this check until the setting was changed
to ignore and pass parameters. Ad clicks, newsletter links and anything tagged for
analytics are exactly the visits that arrive this way.

A status-code check of the plain URLs passes in that state. It is caught here
because the checker also requests each URL with a parameter added and with the
trailing slash flipped. The test is
[`test_default_plugin_setting_breaks_every_link_that_carries_a_tracking_parameter`](tests/e2e/test_redirects.py).

## 1. redirect-verify

```
cd redirect-verify

# after importing the map: did the plugin load what you meant to load?
python -m redirect_verify roundtrip --source map.json --export plugin-export.json

# before launch, against staging (the map's targets name the production host)
python -m redirect_verify check --map map.json --keep unchanged-urls.txt \
    --base https://staging.example.com --site-host www.example.com --report report.json

# after launch, against the live site: unchanged pages must also be indexable
python -m redirect_verify check --map map.json --keep unchanged-urls.txt \
    --base https://www.example.com --expect-indexable --delay 0.2 --report report.json
```

It exits with status 1 on any failure, so it can gate a launch. No dependencies
beyond Python 3.10.

For every rule it checks:

| Check | What it catches |
|---|---|
| Status | A redirect that is missing, or temporary (302) when it should be permanent. A retired page answering 404 or 200 when it should answer 410. |
| Target | A redirect that leads somewhere other than the map says, including everything quietly sent to the homepage. |
| One hop | A redirect whose target redirects again, or whose target is a missing page. |
| Variants | The same URL without its trailing slash, and with a tracking parameter, getting a different answer. |
| Unchanged URLs | A page that should have kept its address but moved or vanished; a missing canonical tag, or one pointing elsewhere; `noindex` left on after launch. |
| Real 404 | A page that never existed answering 200 or a redirect. |
| The map itself | Chains, redirects into retired pages, and the same URL listed twice with two outcomes, found before a single request is made. |

Rules it cannot judge alone (regular expressions, rules that depend on login
state, disabled rules) are listed for a manual check. They are never dropped
silently.

It never follows a redirect by itself, so what it reports is what a search
engine's first request sees.

## 2. Lead Bridge

A visitor starts typing, leaves, comes back and submits. That must be one CRM
record with the final answers, not two, and it must not vanish if the CRM
server is restarting at that moment.

How it works:

- The site gives each form fill a signed token. Partial saves and the final
  submission carry it, so they update the same record.
- Every entry is written to a table on the website first, then sent to the CRM.
  If the CRM cannot be reached, the visitor still gets a normal thank-you, staff
  still get their emails, and the entry is retried after 1, 5, 15 and then 60
  minutes until it lands.
- A completed inquiry is final. A double click on Send, or a slow partial save
  arriving late, changes nothing.
- Only one request at a time can send a given entry, so parallel requests
  cannot create two CRM records.
- The CRM credentials live in `wp-config.php`. The website's CRM login can add
  and update inquiries and nothing else: it cannot read inquiries back, delete
  them, or see any other table.
- Field-to-column mapping is one table in [`Forms.php`](plugin/lead-bridge/src/Forms.php).
  The CRM needs no schema change.
- Spam: a hidden honeypot field, a minimum fill time, a per-visitor rate limit,
  and a hook for Turnstile or reCAPTCHA.
- The thank-you page pushes a `generate_lead` event to Tag Manager's dataLayer
  only for a real inquiry completed in the last 30 minutes, and once. Opening
  the page directly, reloading it or using an old link does nothing.
- The website's copy of an entry is deleted 30 days after the CRM has it.

```
wp lead-bridge status          # stored, waiting, failing
wp lead-bridge retry [--all]   # send what is waiting
wp lead-bridge purge
```

The tests break things on purpose: the CRM login is locked mid-submission,
twelve requests are fired at once for one visitor, tokens are forged, a
visitor's name contains SQL and mail-header injection. Five safeguards were
also removed one at a time to confirm that a test fails for each.

## Run it

Needs PHP 8 with mysqli, MySQL or MariaDB, Python 3.10+, and
[wp-cli](https://wp-cli.org).

```
pip install -r requirements-dev.txt

# the checker's own tests need nothing else
(cd redirect-verify && python -m pytest -q)

# the WordPress tests: build a throwaway site and a CRM database, serve it, test it
DB_ROOT_PW=yourpassword ./scripts/setup-wp.sh
./scripts/serve.sh &
DB_ROOT_PW=yourpassword python -m pytest -q tests/e2e
```

`scripts/make_sample_map.py` rebuilds the sample map: 320 redirects, 580 retired
pages and 120 unchanged URLs.

## What this does not cover

- The form's browser script is not exercised by an automated browser test. The
  endpoints it calls are.
- The Turnstile and reCAPTCHA hook has not been run against the live services.
- The CRM here is a stand-in table on MariaDB. A real CRM's columns and rules
  go into the mapping table, and its old integration code should be read first.
- If the web server dies in the instant between the CRM accepting a new record
  and the website noting its id, the retry would create a second record. Closing
  that gap completely needs one extra column on the CRM table.
- The checker tests one site at a time and does not crawl. It verifies the map
  you give it.
- The CI workflow in this repository has been written but had not yet run on
  GitHub when this was first published.

## Licence

MIT

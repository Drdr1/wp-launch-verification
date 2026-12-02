"""The CRM form, tested on a real WordPress site writing to a separate CRM database."""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor

import pymysql
import pytest
from conftest import BASE, FULL, Visitor, connect, emails, http, inquiries, outbox, sql, wp

# ---- the core promise: a partial entry and its completion are ONE record ------


def test_partial_then_complete_is_one_crm_record():
    v = Visitor(page="/services/business-plans/?utm_source=newsletter")
    status, body = v.send({"first_name": "Ana", "email": "ana@example.com"})
    assert (status, body["saved"], body["queued"]) == (200, "partial", False)

    rows = inquiries()
    assert len(rows) == 1 and rows[0]["status"] == "partial" and rows[0]["first_name"] == "Ana"
    crm_id = rows[0]["id"]

    status, body = v.send(FULL, complete=True)
    assert status == 200 and body["saved"] == "complete" and "/thank-you/?lb=" in body["redirect"]

    rows = inquiries()
    assert len(rows) == 1, "the completed form must update the partial record, not add a second one"
    row = rows[0]
    assert row["id"] == crm_id
    assert row["status"] == "complete"
    assert (row["first_name"], row["last_name"], row["email"]) == ("Ana", "Lopez", "ana@example.com")
    assert row["company"] == "Lopez Robotics" and row["notes"] == "We are raising a seed round."
    assert row["service"] == "business-plan"
    assert row["form_name"] == "contact"
    assert row["source_page"] == "/services/business-plans/?utm_source=newsletter"
    assert row["assigned_to"] == "plans@example.test"


def test_many_partials_keep_updating_the_same_record():
    v = Visitor()
    for n, fields in enumerate(
        [{"first_name": "A"}, {"first_name": "An", "email": "an@example.com"}, {"first_name": "Ana", "email": "ana@example.com", "phone": "555 0100"}]
    ):
        assert v.send(fields)[0] == 200, n
    rows = inquiries()
    assert len(rows) == 1
    assert (rows[0]["first_name"], rows[0]["phone"], rows[0]["status"]) == ("Ana", "555 0100", "partial")
    assert emails() == [], "no emails for a form that was never submitted"


def test_short_form_maps_to_the_same_crm_columns():
    v = Visitor(form="short", page="/")
    assert v.send({"name": "Sam", "email": "sam@example.com"}, complete=True)[0] == 200
    row = inquiries()[0]
    assert (row["first_name"], row["email"], row["form_name"], row["source_page"]) == ("Sam", "sam@example.com", "short", "/")
    assert row["assigned_to"] == "inquiries@example.test"


def test_two_visitors_are_two_records():
    a, b = Visitor(), Visitor()
    a.send(FULL, complete=True)
    b.send({**FULL, "email": "ben@example.com"}, complete=True)
    assert sorted(r["email"] for r in inquiries()) == ["ana@example.com", "ben@example.com"]


# ---- double clicks, late requests, parallel requests -------------------------


def test_submitting_twice_changes_nothing_and_emails_once():
    v = Visitor()
    first = v.send(FULL, complete=True)[1]
    second = v.send({**FULL, "first_name": "Changed"}, complete=True)[1]
    assert first["redirect"] == second["redirect"]
    rows = inquiries()
    assert len(rows) == 1 and rows[0]["first_name"] == "Ana"
    assert sorted(m["to"] for m in emails()) == ["inquiries@example.test", "plans@example.test"]


def test_a_late_partial_cannot_overwrite_a_completed_inquiry():
    v = Visitor()
    v.send(FULL, complete=True)
    status, body = v.send({"first_name": "Stale"})  # a slow partial request arriving afterwards
    assert status == 200 and body["saved"] == "complete"
    rows = inquiries()
    assert len(rows) == 1 and (rows[0]["first_name"], rows[0]["status"]) == ("Ana", "complete")
    assert '"first_name":"Ana"' in outbox()[0]["payload"], "the website's own copy is not overwritten either"


def test_parallel_requests_for_one_visitor_still_make_one_record():
    v = Visitor()
    time.sleep(1.2)

    def fire(n: int):
        return v.send({**FULL, "message": f"attempt {n}"}, complete=(n % 2 == 0), wait=False)[0]

    with ThreadPoolExecutor(max_workers=12) as pool:
        statuses = list(pool.map(fire, range(12)))
    assert set(statuses) == {200}
    wp("lead-bridge", "retry", "--all")  # flush anything still queued
    rows = inquiries()
    assert len(rows) == 1, f"{len(rows)} CRM records for one visitor"
    assert rows[0]["status"] == "complete"
    assert len(outbox()) == 1 and outbox()[0]["synced_rev"] == outbox()[0]["rev"]
    assert len(emails()) == 2, "admin and assignment email, once each"


# ---- the CRM is down ---------------------------------------------------------


def test_no_lead_is_lost_when_the_crm_is_unreachable():
    sql("ALTER USER 'crm_writer'@'%' ACCOUNT LOCK")  # the CRM refuses the website's login
    v = Visitor()
    status, body = v.send({"first_name": "Ana", "email": "ana@example.com"})
    assert (status, body["queued"]) == (200, True)
    status, body = v.send(FULL, complete=True)
    assert status == 200 and body["queued"] is True and "redirect" in body, "the visitor still gets a normal thank-you"

    assert inquiries() == []
    box = outbox()
    assert len(box) == 1 and box[0]["status"] == "complete" and box[0]["attempts"] >= 1
    assert "CRM unreachable" in box[0]["last_error"]
    assert len(emails()) == 2, "staff are still told about the lead while the CRM is down"
    assert '"pending":1' in wp("lead-bridge", "status", "--format=json").replace(" ", "")

    # The normal retry respects the back-off, so nothing is hammered...
    assert "Tried 0" in wp("lead-bridge", "retry")

    sql("ALTER USER 'crm_writer'@'%' ACCOUNT UNLOCK")  # CRM is back
    assert "synced 1" in wp("lead-bridge", "retry", "--all")
    rows = inquiries()
    assert len(rows) == 1 and (rows[0]["status"], rows[0]["last_name"]) == ("complete", "Lopez")
    assert "Tried 0" in wp("lead-bridge", "retry", "--all")  # nothing left, and no duplicate on a second run
    assert len(inquiries()) == 1 and len(emails()) == 2


def test_back_off_grows_with_each_failure():
    sql("ALTER USER 'crm_writer'@'%' ACCOUNT LOCK")
    v = Visitor()
    v.send(FULL, complete=True)
    waits = []
    for _ in range(4):
        row = sql("SELECT attempts, TIMESTAMPDIFF(SECOND, UTC_TIMESTAMP(), next_attempt) AS wait FROM wp_lead_bridge_outbox", database="wp_site")[0]
        waits.append(round(row["wait"] / 60))
        wp("lead-bridge", "retry", "--all")
    assert waits == [1, 5, 15, 60]


# ---- spam and abuse ----------------------------------------------------------


def test_forged_or_altered_token_is_rejected():
    v = Visitor()
    for bad in ({"sig": "0" * 64}, {"token": "f" * 32}, {"issued": v.token["issued"] - 5}):
        status, _ = http("POST", "/wp-json/lead-bridge/v1/entry", {**v.token, **bad, "form": "contact", "fields": FULL, "complete": True}, v.client)
        assert status == 403, bad
    assert inquiries() == [] and outbox() == []


def test_honeypot_submissions_are_dropped_silently():
    v = Visitor()
    status, body = v.send(FULL, complete=True, website_url="http://spam.example")
    assert status == 200 and body["ok"] is True, "a bot sees success and learns nothing"
    assert inquiries() == [] and outbox() == [] and emails() == []


def test_form_completed_instantly_is_dropped():
    v = Visitor()
    status, body = v.send(FULL, complete=True, wait=False)
    assert status == 200 and "lb=" not in body["redirect"]
    assert inquiries() == [] and emails() == []


def test_invalid_final_submission_gets_field_errors_and_is_not_marked_complete():
    v = Visitor()
    status, body = v.send({"first_name": "Ana", "email": "not-an-email"}, complete=True)
    assert status == 422
    assert set(body["fields"]) == {"last_name", "email"}
    assert [r for r in inquiries() if r["status"] == "complete"] == [] and emails() == []


def test_hostile_input_is_stored_as_plain_text():
    v = Visitor()
    nasty = "Robert'); DROP TABLE inquiries;--"
    v.send(
        {
            **FULL,
            "first_name": nasty,
            "message": "<script>alert(1)</script>\nline two",
            "not_a_field": "x",
            "status": "complete",
            "assigned_to": "evil@example.com",
        },
        complete=True,
    )
    row = inquiries()[0]  # the table still exists
    assert row["first_name"] == nasty
    assert "<script>" not in row["notes"] and "line two" in row["notes"]
    assert row["assigned_to"] == "plans@example.test", "a visitor cannot choose who a lead is assigned to"


def test_reply_to_cannot_be_used_to_inject_mail_headers():
    v = Visitor()
    v.send({**FULL, "first_name": "Ana\r\nBcc: victim@example.com"}, complete=True)
    for mail in emails():
        assert "\n" not in mail["subject"] and "\r" not in mail["subject"]
        assert mail["headers"] == ["Reply-To: ana@example.com"]


def test_source_page_from_another_site_is_ignored():
    v = Visitor()
    v.page = "https://evil.example/phish?x=1"
    v.send(FULL, complete=True)
    assert inquiries()[0]["source_page"] == ""


def test_start_endpoint_is_rate_limited_per_visitor():
    client = "ratelimit-test"
    statuses = [http("POST", "/wp-json/lead-bridge/v1/start", {}, client)[0] for _ in range(12)]
    assert statuses[:10] == [200] * 10 and statuses[10:] == [429, 429]
    assert http("POST", "/wp-json/lead-bridge/v1/start", {}, "someone-else")[0] == 200


# ---- the website's CRM login can do only what it needs -----------------------


def test_website_login_cannot_read_or_delete_crm_data():
    Visitor().send(FULL, complete=True)
    with connect("crm_writer", "crm_writer_pw") as db, db.cursor() as cur:
        cur.execute("SELECT id FROM inquiries")
        assert len(cur.fetchall()) == 1
        for forbidden in (
            "SELECT email FROM inquiries",
            "SELECT * FROM inquiries",
            "DELETE FROM inquiries",
            "SELECT * FROM clients",
            "DROP TABLE inquiries",
            "CREATE TABLE x (id INT)",
        ):
            with pytest.raises(pymysql.err.OperationalError):
                cur.execute(forbidden)
    assert len(inquiries()) == 1


# ---- thank-you page and the GA4 lead event -----------------------------------


def test_lead_event_fires_only_for_a_real_completed_inquiry():
    v = Visitor(page="/services/pitch-decks/")
    redirect = v.send({**FULL, "service": "pitch-deck"}, complete=True)[1]["redirect"]
    status, html = http("GET", redirect.replace(BASE, ""))
    assert status == 200
    assert '"event":"generate_lead"' in html and '"form_name":"contact"' in html
    assert '"lead_source_page":"\\/services\\/pitch-decks\\/"' in html
    assert "sessionStorage" in html, "a reload must not fire the event a second time"

    for path in ("/thank-you/", "/thank-you/?lb=" + "a" * 24, "/thank-you/?lb=%3Cscript%3E"):
        status, html = http("GET", path)
        assert status == 200 and "generate_lead" not in html, path


def test_lead_event_does_not_fire_from_an_old_link():
    v = Visitor()
    redirect = v.send(FULL, complete=True)[1]["redirect"]
    sql("UPDATE wp_lead_bridge_outbox SET completed_at = DATE_SUB(UTC_TIMESTAMP(), INTERVAL 31 MINUTE)", database="wp_site")
    assert "generate_lead" not in http("GET", redirect.replace(BASE, ""))[1]


def test_form_page_renders_fields_honeypot_and_script():
    status, html = http("GET", "/contact/")
    assert status == 200
    html = html.replace("\\/", "/")   # WordPress versions differ on escaping slashes in inline JSON
    for needle in ('class="lead-bridge-form"', 'name="email"', 'name="website_url"', 'aria-hidden="true"', "assets/lead-bridge.js", "/wp-json/lead-bridge/v1"):
        assert needle in html, needle
    assert "crm_writer" not in html and "LEAD_BRIDGE_CRM" not in html, "no CRM credentials in the page"


# ---- housekeeping ------------------------------------------------------------


def test_old_synced_entries_are_purged_but_unsent_ones_are_kept():
    done, stuck = Visitor(), Visitor()
    done.send(FULL, complete=True)
    sql("ALTER USER 'crm_writer'@'%' ACCOUNT LOCK")
    stuck.send({**FULL, "email": "stuck@example.com"}, complete=True)
    sql("UPDATE wp_lead_bridge_outbox SET updated_at = DATE_SUB(UTC_TIMESTAMP(), INTERVAL 40 DAY)", database="wp_site")
    assert "Deleted 1" in wp("lead-bridge", "purge")
    left = outbox()
    assert len(left) == 1 and "stuck@example.com" in left[0]["payload"]

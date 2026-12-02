"""Helpers for tests that run against a real WordPress site and a separate CRM database.

Start the site first: scripts/setup-wp.sh, then scripts/serve.sh.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import pymysql
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "redirect-verify"))

BASE = os.environ.get("SITE_URL", "http://127.0.0.1:8088")
WP_DIR = Path(os.environ.get("WP_DIR", ROOT / ".wp"))
WP_CLI = shlex.split(os.environ.get("WP_CLI", "wp"))
DB_HOST, _, DB_PORT = os.environ.get("DB_HOST", "127.0.0.1:3306").partition(":")
DB_ROOT_PW = os.environ.get("DB_ROOT_PW", "")
MAIL_LOG = WP_DIR / "wp-content" / "lab-mail.log"


def wp(*args: str, check: bool = True) -> str:
    done = subprocess.run([*WP_CLI, "--allow-root", f"--path={WP_DIR}", *args], capture_output=True, text=True, check=False)
    if check and done.returncode != 0:
        raise AssertionError(f"wp {' '.join(args)} failed: {done.stderr or done.stdout}")
    return done.stdout.strip()


def connect(user: str = "root", password: str | None = None, database: str = "crm"):
    return pymysql.connect(
        host=DB_HOST,
        port=int(DB_PORT or 3306),
        user=user,
        password=DB_ROOT_PW if password is None else password,
        database=database,
        autocommit=True,
        cursorclass=pymysql.cursors.DictCursor,
    )


def sql(query: str, args: tuple = (), database: str = "crm") -> list[dict]:
    with connect(database=database) as db, db.cursor() as cur:
        cur.execute(query, args or None)  # None: a literal % in the SQL is left alone
        return list(cur.fetchall())


def inquiries() -> list[dict]:
    return sql("SELECT * FROM inquiries ORDER BY id")


def outbox() -> list[dict]:
    return sql("SELECT * FROM wp_lead_bridge_outbox ORDER BY created_at", database="wp_site")


def emails() -> list[dict]:
    if not MAIL_LOG.exists():
        return []
    return [json.loads(line) for line in MAIL_LOG.read_text().splitlines() if line.strip()]


def http(method: str, path: str, body: dict | None = None, client: str = "", timeout: float = 30) -> tuple[int, dict | str]:
    headers = {"Content-Type": "application/json"}
    if client:
        headers["X-Test-Client"] = client
    request = urllib.request.Request(BASE + path, data=json.dumps(body).encode() if body is not None else None, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as r:
            raw, status = r.read().decode(), r.status
    except urllib.error.HTTPError as e:
        raw, status = e.read().decode(), e.code
    try:
        return status, json.loads(raw)
    except ValueError:
        return status, raw


class Visitor:
    """One person filling in one form."""

    def __init__(self, form: str = "contact", page: str = "/contact/") -> None:
        self.client = uuid.uuid4().hex[:12]
        self.form = form
        self.page = BASE + page
        status, self.token = http("POST", "/wp-json/lead-bridge/v1/start", {}, self.client)
        assert status == 200, self.token

    def send(self, fields: dict, complete: bool = False, wait: bool = True, **extra) -> tuple[int, dict]:
        if complete and wait:
            # The site refuses forms "completed" within a second of loading.
            time.sleep(max(0.0, self.token["issued"] + 1.2 - time.time()))
        body = {**self.token, "form": self.form, "complete": complete, "page": self.page, "fields": fields, **extra}
        return http("POST", "/wp-json/lead-bridge/v1/entry", body, self.client)


FULL = {
    "first_name": "Ana",
    "last_name": "Lopez",
    "email": "ana@example.com",
    "phone": "+1 (520) 555-0100",
    "company": "Lopez Robotics",
    "service": "Business Plan",
    "message": "We are raising a seed round.",
}


@pytest.fixture(scope="session", autouse=True)
def site_is_up():
    for _ in range(30):
        try:
            if http("GET", "/wp-json/")[0] == 200:
                return
        except OSError:
            pass
        time.sleep(1)
    pytest.exit(f"No site at {BASE}. Run scripts/setup-wp.sh and scripts/serve.sh first.")


@pytest.fixture(autouse=True)
def clean_state():
    sql("ALTER USER 'crm_writer'@'%' ACCOUNT UNLOCK")
    sql("TRUNCATE TABLE inquiries")
    sql("TRUNCATE TABLE wp_lead_bridge_outbox", database="wp_site")
    sql("DELETE FROM wp_options WHERE option_name LIKE %s", ("%lead_bridge_rl_%",), database="wp_site")
    MAIL_LOG.unlink(missing_ok=True)
    yield
    sql("ALTER USER 'crm_writer'@'%' ACCOUNT UNLOCK")

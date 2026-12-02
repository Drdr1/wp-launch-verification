from __future__ import annotations

import http.client
import secrets
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, urlunsplit

from .model import GONE, REDIRECT, Failure, Result, Rule, host_of, path_of

USER_AGENT = "redirect-verify/1.0 (+launch check)"


@dataclass
class Response:
    status: int
    location: str = ""
    robots_header: str = ""
    body: str = ""
    error: str = ""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class _HeadParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.canonical = ""
        self.robots = ""

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "link" and "canonical" in a.get("rel", "").lower().split():
            self.canonical = self.canonical or a.get("href", "")
        if tag == "meta" and a.get("name", "").lower() == "robots":
            self.robots = a.get("content", "").lower()


class Checker:
    """Requests each URL once, never following redirects by itself."""

    def __init__(
        self,
        base_url: str,
        site_hosts: frozenset[str] = frozenset(),
        timeout: float = 15.0,
        workers: int = 8,
        delay: float = 0.0,
        variants: tuple[str, ...] = ("slash", "query"),
        expect_indexable: bool = False,
        permanent_codes: frozenset[int] = frozenset({301, 308}),
    ) -> None:
        self.base = base_url.rstrip("/")
        self.base_host = host_of(self.base)
        # Hosts that all mean "this site": the one being tested plus production.
        self.site_hosts = frozenset({self.base_host}) | {h.lower() for h in site_hosts}
        self.timeout = timeout
        self.workers = workers
        self.delay = delay
        self.variants = variants
        self.expect_indexable = expect_indexable
        self.permanent_codes = permanent_codes
        self._opener = urllib.request.build_opener(_NoRedirect)
        self._lock = threading.Lock()
        self._last = 0.0

    # ---- HTTP -----------------------------------------------------------------

    def fetch(self, path: str, want_body: bool = False) -> Response:
        if self.delay:
            with self._lock:
                wait = self._last + self.delay - time.monotonic()
                if wait > 0:
                    time.sleep(wait)
                self._last = time.monotonic()
        request = urllib.request.Request(self.base + path, headers={"User-Agent": USER_AGENT, "Accept": "text/html,*/*"})
        try:
            with self._opener.open(request, timeout=self.timeout) as r:
                body = r.read(400_000).decode("utf-8", "replace") if want_body else ""
                return Response(r.status, "", r.headers.get("X-Robots-Tag", "").lower(), body)
        except urllib.error.HTTPError as e:
            return Response(e.code, e.headers.get("Location", "") or "", (e.headers.get("X-Robots-Tag", "") or "").lower())
        except (OSError, ValueError, http.client.HTTPException) as e:  # refused, timeout, TLS, bad reply
            return Response(0, error=f"{type(e).__name__}: {e}")

    # ---- helpers --------------------------------------------------------------

    def _on_site(self, url: str) -> bool:
        host = host_of(url)
        return host == "" or host in self.site_hosts

    def _same_place(self, got: str, expected: str, source_path: str) -> bool:
        """Compare where a redirect leads with where the map says it should."""
        got_abs = urljoin(self.base + source_path, got)
        exp_abs = urljoin(self.base + "/", expected)
        if self._on_site(got_abs) != self._on_site(exp_abs):
            return False
        if self._on_site(exp_abs):
            return _norm(path_of(got_abs)) == _norm(path_of(exp_abs))
        return _norm_url(got_abs) == _norm_url(exp_abs)

    # ---- checks ---------------------------------------------------------------

    def check(self, rule: Rule) -> list[Failure]:
        if rule.kind == REDIRECT:
            return self._check_redirect(rule)
        if rule.kind == GONE:
            return self._check_status(rule, rule.code, "gone")
        return self._check_keep(rule)

    def _fail(self, rule: Rule, check: str, expected: str, actual: str) -> Failure:
        return Failure(rule.source, rule.kind, check, expected, actual)

    def _check_redirect(self, rule: Rule) -> list[Failure]:
        out: list[Failure] = []
        r = self.fetch(rule.source)
        if r.status == 0:
            return [self._fail(rule, "unreachable", "a response", r.error)]
        if r.status != rule.code:
            what = "temporary redirect" if r.status in (302, 303, 307) else f"status {r.status}"
            return [self._fail(rule, "status", f"{rule.code} to {rule.target}", what + (f" to {r.location}" if r.location else ""))]
        if rule.code not in self.permanent_codes:
            out.append(self._fail(rule, "not_permanent", "301 or 308", str(rule.code)))
        if not self._same_place(r.location, rule.target, rule.source):
            out.append(self._fail(rule, "target", rule.target, r.location))
            return out

        # One hop only: the place it lands must be a real page, not another redirect.
        landing = urljoin(self.base + rule.source, r.location)
        if self._on_site(landing):
            t = self.fetch(path_of(landing))
            if t.status in (301, 302, 303, 307, 308):
                out.append(self._fail(rule, "chain", "one hop", f"{rule.target} redirects again to {t.location}"))
            elif t.status != 200:
                out.append(self._fail(rule, "target_broken", "200 at the target", f"{rule.target} answers {t.status or t.error}"))

        for name, variant in self._variants(rule.source):
            v = self.fetch(variant)
            if v.status != rule.code or not self._same_place(_strip_probe(v.location), rule.target, variant):
                out.append(
                    self._fail(
                        rule, f"variant_{name}", f"{rule.code} to {rule.target}", f"{variant} answers {v.status}" + (f" to {v.location}" if v.location else "")
                    )
                )
        return out

    def _check_status(self, rule: Rule, code: int, label: str) -> list[Failure]:
        out: list[Failure] = []
        r = self.fetch(rule.source)
        if r.status == 0:
            return [self._fail(rule, "unreachable", "a response", r.error)]
        if r.status != code:
            out.append(self._fail(rule, "status", str(code), f"{r.status}" + (f" to {r.location}" if r.location else "")))
            return out
        for name, variant in self._variants(rule.source):
            v = self.fetch(variant)
            if v.status != code:
                out.append(self._fail(rule, f"variant_{name}", str(code), f"{variant} answers {v.status}"))
        return out

    def _check_keep(self, rule: Rule) -> list[Failure]:
        r = self.fetch(rule.source, want_body=True)
        if r.status == 0:
            return [self._fail(rule, "unreachable", "a response", r.error)]
        if r.status != 200:
            return [self._fail(rule, "status", "200", f"{r.status}" + (f" to {r.location}" if r.location else ""))]
        out: list[Failure] = []
        head = _HeadParser()
        head.feed(r.body)
        if not head.canonical:
            out.append(self._fail(rule, "canonical_missing", f"canonical {rule.source}", "no canonical tag"))
        elif not self._on_site(head.canonical) or _norm(path_of(head.canonical)) != _norm(rule.source):
            out.append(self._fail(rule, "canonical", f"canonical {rule.source}", head.canonical))
        if self.expect_indexable and ("noindex" in head.robots or "noindex" in r.robots_header):
            out.append(self._fail(rule, "noindex", "indexable", "noindex is set"))
        return out

    def check_404(self) -> list[Failure]:
        """A page that never existed must answer 404, not 200 or a redirect."""
        probe = f"/__verify-{secrets.token_hex(6)}/"
        r = self.fetch(probe)
        if r.status != 404:
            return [Failure(probe, "probe", "real_404", "404", f"{r.status}" + (f" to {r.location}" if r.location else ""))]
        return []

    def _variants(self, source: str) -> list[tuple[str, str]]:
        parts = urlsplit(source)
        out: list[tuple[str, str]] = []
        if "slash" in self.variants and parts.path not in ("", "/") and "." not in parts.path.rsplit("/", 1)[-1]:
            flipped = parts.path[:-1] if parts.path.endswith("/") else parts.path + "/"
            out.append(("slash", urlunsplit(("", "", flipped, parts.query, ""))))
        if "query" in self.variants and not parts.query:
            out.append(("query", parts.path + "?utm_source=verify"))
        return out

    def run(self, rules: list[Rule], progress=None) -> Result:
        result = Result()
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            for n, failures in enumerate(pool.map(self.check, rules), start=1):
                result.checked += 1
                result.failures.extend(failures)
                if progress and n % 100 == 0:
                    progress(n, len(rules))
        result.failures.extend(self.check_404())
        return result


def _norm(path: str) -> str:
    """Compare paths without caring about a trailing slash or letter case of escapes."""
    parts = urlsplit(path)
    p = parts.path.rstrip("/") or "/"
    return p + ("?" + parts.query if parts.query else "")


def _norm_url(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{(parts.hostname or '').lower()}{_norm(path_of(url))}"


def _strip_probe(location: str) -> str:
    """A redirect may pass our test query string through to the target. Ignore it."""
    for tail in ("?utm_source=verify", "&utm_source=verify"):
        if location.endswith(tail):
            return location[: -len(tail)]
    return location

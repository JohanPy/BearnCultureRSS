from __future__ import annotations

import time
from urllib.parse import urlparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

DEFAULT_HEADERS: dict[str, str] = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "*/*;q=0.8"
    ),
    "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.5",
    "Accept-Encoding": "gzip, deflate",
    "Connection": "keep-alive",
}

_ANTIBOT_MARKERS = (
    "cf-turnstile",
    "cf_chl_",
    "challenge-platform",
    "just a moment",
    "un instant, nous vérifions votre connexion",
    "un instant, nous v&eacute;rifions votre connexion",
    "checking your browser",
    "attention required! | cloudflare",
)


class AntiBotBlockedError(RuntimeError):
    """Raised when a remote site returns an anti-bot or CAPTCHA challenge."""

    def __init__(self, url: str, status_code: int, reason: str) -> None:
        self.url = url
        self.status_code = status_code
        self.reason = reason
        super().__init__(
            f"Anti-bot challenge detected for {url} (HTTP {status_code}): {reason}"
        )


def _detect_antibot_reason(resp: requests.Response) -> str | None:
    cf_mitigated = (resp.headers.get("cf-mitigated") or "").strip().lower()
    if cf_mitigated == "challenge":
        return "Cloudflare cf-mitigated: challenge"

    if resp.status_code in (403, 503):
        sample = resp.text[:20000].lower()
        for marker in _ANTIBOT_MARKERS:
            if marker in sample:
                return f"Challenge marker found in response ({marker})"

    return None


class HttpClient:
    """Polite HTTP client with retries, realistic browser headers, and anti-bot detection."""

    def __init__(
        self,
        timeout: int = 20,
        delay_seconds: float = 0.3,
        max_retries: int = 3,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.timeout = timeout
        self.delay_seconds = delay_seconds
        self._last_request_by_host: dict[str, float] = {}

        self.session = requests.Session()
        self.session.headers.update(DEFAULT_HEADERS)
        if headers:
            self.session.headers.update(headers)

        retry = Retry(
            total=max_retries,
            backoff_factor=1.0,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["GET", "HEAD"],
            raise_on_status=False,
        )
        adapter = HTTPAdapter(max_retries=retry)
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)

    def _respect_delay(self, url: str) -> None:
        if self.delay_seconds <= 0:
            return
        host = urlparse(url).netloc.lower()
        last = self._last_request_by_host.get(host)
        if last is not None:
            elapsed = time.monotonic() - last
            if elapsed < self.delay_seconds:
                time.sleep(self.delay_seconds - elapsed)
        self._last_request_by_host[host] = time.monotonic()

    def get_html(self, url: str) -> tuple[str, str]:
        """Fetch an HTML page and return (html_text, final_url)."""
        self._respect_delay(url)
        resp = self.session.get(url, timeout=self.timeout)

        reason = _detect_antibot_reason(resp)
        if reason is not None:
            raise AntiBotBlockedError(resp.url or url, resp.status_code, reason)

        resp.raise_for_status()
        if resp.encoding is None or resp.encoding.lower() == "iso-8859-1":
            resp.encoding = resp.apparent_encoding or "utf-8"
        return resp.text, resp.url

    def get_json(
        self, url: str, params: dict[str, object] | None = None
    ) -> tuple[object, str]:
        """Fetch a JSON endpoint and return (parsed_json, final_url)."""
        self._respect_delay(url)
        resp = self.session.get(
            url,
            params=params,
            headers={"Accept": "application/json, */*;q=0.8"},
            timeout=self.timeout,
        )

        reason = _detect_antibot_reason(resp)
        if reason is not None:
            raise AntiBotBlockedError(resp.url or url, resp.status_code, reason)

        resp.raise_for_status()
        return resp.json(), resp.url

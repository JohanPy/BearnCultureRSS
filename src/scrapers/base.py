from __future__ import annotations

import copy
import json
import mimetypes
import re
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, NavigableString, Tag

from src.http_client import HttpClient
from src.models import FeedConfig, FeedItem

_ALLOWED_TAGS = {
    "h2",
    "h3",
    "h4",
    "p",
    "ul",
    "ol",
    "li",
    "a",
    "img",
    "strong",
    "b",
    "em",
    "i",
    "br",
    "blockquote",
}
_DROP_TAGS = {"script", "style", "noscript", "svg", "iframe", "button", "form"}


def normalize_url(base_url: str, href: str) -> str:
    """Resolve href against base_url, fixing malformed leading '//slug/' paths."""
    cleaned = href.strip()
    if not cleaned:
        return base_url
    if cleaned.startswith("//"):
        rest = cleaned.lstrip("/")
        first_segment = rest.split("/", 1)[0]
        if "." not in first_segment and ":" not in first_segment:
            cleaned = "/" + rest
    return urljoin(base_url, cleaned)


def parse_iso_datetime(value: str | None) -> datetime | None:
    """Parse an ISO 8601 date/datetime string into a timezone-aware UTC datetime."""
    if not value or not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw:
        return None
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _iter_jsonld_nodes(obj: object):
    if isinstance(obj, dict):
        if "@graph" in obj and isinstance(obj["@graph"], list):
            for node in obj["@graph"]:
                yield from _iter_jsonld_nodes(node)
        else:
            yield obj
    elif isinstance(obj, list):
        for item in obj:
            yield from _iter_jsonld_nodes(item)


def extract_jsonld_dates(
    soup: BeautifulSoup,
) -> tuple[datetime | None, datetime | None]:
    """Extract (datePublished, dateModified) from JSON-LD script blocks."""
    published: datetime | None = None
    modified: datetime | None = None

    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        raw = script.string or script.get_text()
        if not raw or not raw.strip():
            continue
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            continue

        for node in _iter_jsonld_nodes(data):
            if published is None and "datePublished" in node:
                published = parse_iso_datetime(node.get("datePublished"))
            if modified is None and "dateModified" in node:
                modified = parse_iso_datetime(node.get("dateModified"))
            if published and modified:
                return published, modified

    return published, modified


def guess_image_mime(url: str | None) -> str:
    """Guess image MIME type from URL extension, defaulting to image/jpeg."""
    if not url:
        return "image/jpeg"
    path = urlparse(url).path
    mime, _ = mimetypes.guess_type(path)
    if mime and mime.startswith("image/"):
        return mime
    return "image/jpeg"


def truncate_text(text: str, max_chars: int = 300) -> str:
    """Normalize whitespace and truncate text cleanly on a word boundary."""
    collapsed = re.sub(r"\s+", " ", text).strip()
    if len(collapsed) <= max_chars:
        return collapsed
    cut = collapsed[: max_chars - 1].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return f"{cut}…"


def clean_html_fragment(container: Tag, base_url: str) -> str:
    """Sanitize a BeautifulSoup element into clean, reader-friendly HTML."""
    fragment = copy.copy(container)

    for tag in fragment.find_all(_DROP_TAGS):
        tag.decompose()

    # Replace h1 with h2 inside item body (feed title already holds the main title).
    for h1 in fragment.find_all("h1"):
        h1.name = "h2"

    # Unwrap disallowed structural tags while keeping their children.
    for tag in list(fragment.find_all(True)):
        if tag.decomposed:
            continue
        name = tag.name.lower()
        if name not in _ALLOWED_TAGS:
            tag.unwrap()
            continue

        if name == "a":
            href = tag.get("href")
            if not href or href.strip().startswith("#"):
                tag.unwrap()
                continue
            tag.attrs = {"href": normalize_url(base_url, href)}
        elif name == "img":
            src = tag.get("src") or tag.get("data-src")
            if not src:
                tag.decompose()
                continue
            alt = (tag.get("alt") or "").strip()
            tag.attrs = {"src": normalize_url(base_url, src), "alt": alt}
        else:
            tag.attrs = {}

    # Remove empty elements (except <br> and <img>).
    for tag in reversed(fragment.find_all(True)):
        if tag.decomposed or tag.name in ("br", "img"):
            continue
        if not tag.get_text(strip=True) and not tag.find("img"):
            tag.decompose()

    # Serialize cleaned children.
    parts: list[str] = []
    for child in fragment.children:
        if isinstance(child, NavigableString):
            txt = str(child).strip()
            if txt:
                parts.append(txt)
        elif isinstance(child, Tag):
            parts.append(str(child))

    html = "\n".join(parts)
    html = re.sub(r"\n{3,}", "\n\n", html).strip()
    return html


class BaseScraper(ABC):
    """Abstract base class for site scrapers."""

    config: FeedConfig

    def __init__(self, client: HttpClient) -> None:
        self.client = client

    @abstractmethod
    def fetch_items(self) -> list[FeedItem]:
        """Fetch and return FeedItem objects for this site."""

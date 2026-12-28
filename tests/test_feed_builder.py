from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock

import requests
from bs4 import BeautifulSoup
from lxml import etree

from src.feed_builder import ATOM_NS, CONTENT_NS, MEDIA_NS, build_atom, build_opml, build_rss
from src.http_client import _detect_antibot_reason
from src.models import FeedConfig, FeedItem
from src.scrapers.base import extract_jsonld_dates, normalize_url


def test_normalize_url_fixes_malformed_double_slash_path() -> None:
    base = "https://www.espace-chambaud.fr/saison-culturelle/"
    assert (
        normalize_url(base, "//monologue-culinaire/")
        == "https://www.espace-chambaud.fr/monologue-culinaire/"
    )
    assert (
        normalize_url(base, "/bertrand-belin/")
        == "https://www.espace-chambaud.fr/bertrand-belin/"
    )
    assert (
        normalize_url(base, "//cdn.example.org/img/poster.jpg")
        == "https://cdn.example.org/img/poster.jpg"
    )
    assert (
        normalize_url(base, "https://www.espace-chambaud.fr/candide/")
        == "https://www.espace-chambaud.fr/candide/"
    )


def test_extract_jsonld_dates_from_yoast_graph() -> None:
    html = """
    <html><head>
    <script type="application/ld+json">
    {
      "@context": "https://schema.org",
      "@graph": [
        {"@type": "Organization", "name": "Espace James Chambaud"},
        {
          "@type": "WebPage",
          "datePublished": "2026-02-05T11:34:46+00:00",
          "dateModified": "2026-11-13T15:47:19+00:00"
        }
      ]
    }
    </script>
    </head><body></body></html>
    """
    soup = BeautifulSoup(html, "lxml")
    published, modified = extract_jsonld_dates(soup)
    assert published == datetime(2026, 2, 5, 11, 34, 46, tzinfo=timezone.utc)
    assert modified == datetime(2026, 11, 13, 15, 47, 19, tzinfo=timezone.utc)


def test_detect_antibot_challenge_header() -> None:
    resp = MagicMock(spec=requests.Response)
    resp.headers = {"cf-mitigated": "challenge"}
    resp.status_code = 403
    resp.text = "<html></html>"
    assert _detect_antibot_reason(resp) == "Cloudflare cf-mitigated: challenge"


def test_detect_antibot_challenge_body_marker() -> None:
    resp = MagicMock(spec=requests.Response)
    resp.headers = {}
    resp.status_code = 403
    resp.text = "<title>Un instant, nous v&eacute;rifions votre connexion | C3RB</title>"
    reason = _detect_antibot_reason(resp)
    assert reason is not None
    assert "Challenge marker" in reason


def test_detect_antibot_ignores_normal_200() -> None:
    resp = MagicMock(spec=requests.Response)
    resp.headers = {}
    resp.status_code = 200
    resp.text = "<html><title>Saison culturelle</title></html>"
    assert _detect_antibot_reason(resp) is None


def _sample_config_and_items() -> tuple[FeedConfig, list[FeedItem], datetime]:
    cfg = FeedConfig(
        slug="espace-chambaud",
        title="Espace James Chambaud — Saison culturelle",
        description="Programmation de l'Espace James Chambaud.",
        site_url="https://www.espace-chambaud.fr/saison-culturelle/",
        language="fr",
    )
    items = [
        FeedItem(
            id="https://www.espace-chambaud.fr/spectacles-saison-culturelle/bertrand-belin/",
            title="Bertrand Belin — Vendredi 5 fév.",
            link="https://www.espace-chambaud.fr/spectacles-saison-culturelle/bertrand-belin/",
            summary="Concert rock / chanson avec Franck Basly.",
            content_html=(
                '<p><img src="https://www.espace-chambaud.fr/img.jpg" alt="Bertrand Belin" /></p>'
                "<p>Tarifs : 26€ / 29€ — note ]]> test</p>"
            ),
            published=datetime(2026, 2, 5, 11, 34, 46, tzinfo=timezone.utc),
            updated=datetime(2026, 11, 13, 15, 47, 19, tzinfo=timezone.utc),
            image_url="https://www.espace-chambaud.fr/img.jpg",
            image_type="image/jpeg",
            categories=["Rock / Chanson", "INFILTRÉ"],
        )
    ]
    build_time = datetime(2026, 12, 28, 10, 0, 0, tzinfo=timezone.utc)
    return cfg, items, build_time


def test_build_rss_valid_xml_and_fields() -> None:
    cfg, items, build_time = _sample_config_and_items()
    raw = build_rss(
        cfg,
        items,
        "https://example.github.io/BearnCultureRSS/feeds/espace-chambaud.rss.xml",
        build_time,
    )
    root = etree.fromstring(raw)
    assert root.tag == "rss"
    assert root.get("version") == "2.0"

    item = root.find("channel/item")
    assert item is not None
    assert item.findtext("title") == "Bertrand Belin — Vendredi 5 fév."
    assert item.findtext("pubDate") == "Thu, 05 Feb 2026 11:34:46 GMT"
    assert item.find(f"{{{CONTENT_NS}}}encoded") is not None
    assert "]]>" in item.findtext(f"{{{CONTENT_NS}}}encoded")
    assert item.find("enclosure").get("url") == "https://www.espace-chambaud.fr/img.jpg"
    assert item.find(f"{{{MEDIA_NS}}}content").get("medium") == "image"
    cats = [c.text for c in item.findall("category")]
    assert cats == ["Rock / Chanson", "INFILTRÉ"]

    self_link = root.find(f"channel/{{{ATOM_NS}}}link")
    assert self_link is not None
    assert self_link.get("rel") == "self"


def test_build_atom_valid_xml_and_fields() -> None:
    cfg, items, build_time = _sample_config_and_items()
    raw = build_atom(
        cfg,
        items,
        "https://example.github.io/BearnCultureRSS/feeds/espace-chambaud.atom.xml",
        build_time,
    )
    root = etree.fromstring(raw)
    assert root.tag == f"{{{ATOM_NS}}}feed"

    entry = root.find(f"{{{ATOM_NS}}}entry")
    assert entry is not None
    assert entry.findtext(f"{{{ATOM_NS}}}title") == "Bertrand Belin — Vendredi 5 fév."
    assert entry.findtext(f"{{{ATOM_NS}}}published") == "2026-02-05T11:34:46Z"
    assert entry.findtext(f"{{{ATOM_NS}}}updated") == "2026-11-13T15:47:19Z"
    content = entry.find(f"{{{ATOM_NS}}}content")
    assert content is not None and content.get("type") == "html"
    assert "img.jpg" in (content.text or "")
    enclosure = entry.find(f"{{{ATOM_NS}}}link[@rel='enclosure']")
    assert enclosure is not None
    assert enclosure.get("href") == "https://www.espace-chambaud.fr/img.jpg"
    assert entry.find(f"{{{MEDIA_NS}}}content") is not None


def test_build_opml_valid_xml() -> None:
    cfg, _, _ = _sample_config_and_items()
    raw = build_opml(
        [(cfg, "https://example.github.io/BearnCultureRSS/feeds/espace-chambaud.rss.xml")]
    )
    root = etree.fromstring(raw)
    assert root.tag == "opml"
    outline = root.find("body/outline")
    assert outline is not None
    assert outline.get("type") == "rss"
    assert outline.get("xmlUrl", "").endswith("espace-chambaud.rss.xml")

from __future__ import annotations

import html as html_lib
import re
from dataclasses import dataclass

from bs4 import BeautifulSoup, Tag

from src.models import FeedConfig, FeedItem
from src.scrapers.base import (
    BaseScraper,
    clean_html_fragment,
    extract_jsonld_dates,
    guess_image_mime,
    normalize_url,
    parse_iso_datetime,
    truncate_text,
)

_HIDDEN_ALL_CLASSES = {
    "elementor-hidden-desktop",
    "elementor-hidden-tablet",
    "elementor-hidden-mobile",
}
_BG_URL_RE = re.compile(r"""url\((['"]?)(.*?)\1\)""", re.IGNORECASE)
_KNOWN_BADGES = ("COMPLET", "INFILTRÉ", "ANNULÉ", "REPORTÉ", "NOUVEAU")


@dataclass
class _CardInfo:
    url: str
    title: str
    date_label: str | None
    description_lines: list[str]
    categories: list[str]
    thumb_url: str | None


def _meta_content(soup: BeautifulSoup, prop: str) -> str | None:
    tag = soup.find("meta", attrs={"property": prop}) or soup.find(
        "meta", attrs={"name": prop}
    )
    if tag and tag.get("content"):
        return str(tag["content"]).strip()
    return None


def _extract_cards(soup: BeautifulSoup, base_url: str) -> list[_CardInfo]:
    cards: list[_CardInfo] = []
    seen_urls: set[str] = set()

    for widget in soup.select(".elementor-widget-call-to-action"):
        classes = set(widget.get("class") or [])
        if _HIDDEN_ALL_CLASSES.issubset(classes):
            continue

        link_el = widget.select_one("a.elementor-cta[href]")
        if not link_el:
            continue

        url = normalize_url(base_url, str(link_el["href"]))
        if url in seen_urls:
            continue
        seen_urls.add(url)

        title_el = widget.select_one(".elementor-cta__title")
        title = title_el.get_text(" ", strip=True) if title_el else ""
        if not title:
            continue

        desc_el = widget.select_one(".elementor-cta__description")
        desc_lines: list[str] = []
        categories: list[str] = []
        if desc_el:
            for line in desc_el.get_text("\n", strip=True).splitlines():
                cleaned = re.sub(r"\s+", " ", line).strip()
                if cleaned:
                    desc_lines.append(cleaned)
            for italic in desc_el.select("i, em"):
                genre = re.sub(r"\s+", " ", italic.get_text(" ", strip=True)).strip()
                if genre and genre not in categories:
                    categories.append(genre)
            upper_desc = desc_el.get_text(" ", strip=True).upper()
            for badge in _KNOWN_BADGES:
                if badge in upper_desc and badge not in categories:
                    categories.append(badge)

        date_label: str | None = None
        if desc_lines:
            first_line = desc_lines[0]
            # Keep the first line as date only if it looks like a French schedule entry.
            if re.search(
                r"\b(lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche|\d{1,2}\s+(?:janv|fév|fev|mars|avr|mai|juin|juil|août|aout|sept|oct|cot|nov|déc|dec))",
                first_line,
                re.IGNORECASE,
            ):
                date_label = first_line
                if first_line.endswith("&") and len(desc_lines) > 1:
                    date_label = f"{first_line} {desc_lines[1]}"

        thumb_url: str | None = None
        bg_el = widget.select_one(".elementor-cta__bg")
        if bg_el and bg_el.get("style"):
            match = _BG_URL_RE.search(str(bg_el["style"]))
            if match and match.group(2):
                thumb_url = normalize_url(base_url, match.group(2))

        cards.append(
            _CardInfo(
                url=url,
                title=title,
                date_label=date_label,
                description_lines=desc_lines,
                categories=categories,
                thumb_url=thumb_url,
            )
        )

    return cards


def _remove_redundant_title(container: Tag, expected_title: str) -> None:
    norm_expected = re.sub(r"\s+", " ", expected_title).strip().lower()
    for heading in container.select("h1, h2"):
        text = re.sub(r"\s+", " ", heading.get_text(" ", strip=True)).strip().lower()
        if text == norm_expected:
            heading.decompose()
            return


class EspaceChambaudScraper(BaseScraper):
    config = FeedConfig(
        slug="espace-chambaud",
        title="Espace James Chambaud — Saison culturelle",
        description=(
            "Programmation et spectacles de l'Espace James Chambaud "
            "(Lons, Agglomération de Pau)."
        ),
        site_url="https://www.espace-chambaud.fr/saison-culturelle/",
        language="fr",
    )

    def fetch_items(self) -> list[FeedItem]:
        list_html, list_final_url = self.client.get_html(self.config.site_url)
        list_soup = BeautifulSoup(list_html, "lxml")
        cards = _extract_cards(list_soup, list_final_url)

        items: list[tuple[int, FeedItem]] = []
        for idx, card in enumerate(cards):
            detail_html, detail_final_url = self.client.get_html(card.url)
            detail_soup = BeautifulSoup(detail_html, "lxml")

            canonical_tag = detail_soup.find("link", attrs={"rel": "canonical"})
            canonical_url = (
                normalize_url(detail_final_url, str(canonical_tag["href"]))
                if canonical_tag and canonical_tag.get("href")
                else _meta_content(detail_soup, "og:url") or detail_final_url
            )

            published, modified = extract_jsonld_dates(detail_soup)
            if modified is None:
                modified = parse_iso_datetime(
                    _meta_content(detail_soup, "article:modified_time")
                )
            if published is None:
                published = modified

            image_url = _meta_content(detail_soup, "og:image") or card.thumb_url
            if image_url:
                image_url = normalize_url(detail_final_url, image_url)

            main_container = detail_soup.select_one(
                '[data-elementor-type="single-page"]'
            ) or detail_soup.select_one("main, article")

            body_html = ""
            plain_text = ""
            if main_container is not None:
                _remove_redundant_title(main_container, card.title)
                body_html = clean_html_fragment(main_container, detail_final_url)
                plain_text = main_container.get_text(" ", strip=True)

            og_desc = _meta_content(detail_soup, "og:description")
            summary = truncate_text(og_desc or plain_text or " — ".join(card.description_lines))

            content_parts: list[str] = []
            if image_url:
                escaped_img = html_lib.escape(image_url, quote=True)
                escaped_alt = html_lib.escape(card.title, quote=True)
                content_parts.append(f'<p><img src="{escaped_img}" alt="{escaped_alt}" /></p>')
            if card.description_lines:
                meta_line = " · ".join(
                    html_lib.escape(line) for line in card.description_lines
                )
                content_parts.append(f"<p><strong>{meta_line}</strong></p>")
            if body_html:
                content_parts.append(body_html)

            content_html = "\n".join(content_parts)
            item_title = (
                f"{card.title} — {card.date_label}" if card.date_label else card.title
            )

            items.append(
                (
                    idx,
                    FeedItem(
                        id=canonical_url,
                        title=item_title,
                        link=canonical_url,
                        summary=summary,
                        content_html=content_html,
                        published=published,
                        updated=modified or published,
                        image_url=image_url,
                        image_type=guess_image_mime(image_url) if image_url else None,
                        categories=card.categories,
                    ),
                )
            )

        # Sort newest first by published/updated date, preserving page order on ties.
        items.sort(
            key=lambda pair: (
                pair[1].published is not None or pair[1].updated is not None,
                (pair[1].published or pair[1].updated or datetime_min_utc()),
                -pair[0],
            ),
            reverse=True,
        )
        return [item for _, item in items]


def datetime_min_utc():
    from datetime import datetime, timezone

    return datetime.min.replace(tzinfo=timezone.utc)

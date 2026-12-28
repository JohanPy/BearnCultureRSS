from __future__ import annotations

import html as html_lib
import json
import logging
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timezone

from bs4 import BeautifulSoup

from src.http_client import AntiBotBlockedError, HttpClient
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
from src.scrapers.espace_chambaud import _extract_cards as extract_chambaud_cards
from src.scrapers.espace_chambaud import _meta_content

logger = logging.getLogger(__name__)

# Pau coordinates (Place Royale) and search radius for OpenAgenda / Opendatasoft
_PAU_LON = -0.3708
_PAU_LAT = 43.2951
_OPENAGENDA_RADIUS_KM = 40
_OPENAGENDA_API_URL = (
    "https://public.opendatasoft.com/api/explore/v2.1/catalog/datasets/"
    "evenements-publics-openagenda/records"
)
_ZENITH_CONCERTS_URL = "https://www.zenith-pau.com/project_category/concerts/"
_AMPLI_API_URL = "https://www.ampli.asso.fr/wp-json/tribe/events/v1/events"
_CHAMBAUD_URL = "https://www.espace-chambaud.fr/saison-culturelle/"
_LAGESPE_URL = "https://www.lagespe.com/p5-la-prog.html"

_FRENCH_MONTHS: dict[str, int] = {
    "janvier": 1,
    "janv": 1,
    "jan": 1,
    "fevrier": 2,
    "fev": 2,
    "mars": 3,
    "mar": 3,
    "avril": 4,
    "avr": 4,
    "mai": 5,
    "juin": 6,
    "juillet": 7,
    "juil": 7,
    "aout": 8,
    "septembre": 9,
    "sept": 9,
    "sep": 9,
    "octobre": 10,
    "oct": 10,
    "cot": 10,  # typo observed on espace-chambaud.fr
    "novembre": 11,
    "nov": 11,
    "decembre": 12,
    "dec": 12,
}

_FRENCH_MONTH_NAMES = [
    "",
    "janvier",
    "février",
    "mars",
    "avril",
    "mai",
    "juin",
    "juillet",
    "août",
    "septembre",
    "octobre",
    "novembre",
    "décembre",
]

_FRENCH_WEEKDAYS = [
    "Lundi",
    "Mardi",
    "Mercredi",
    "Jeudi",
    "Vendredi",
    "Samedi",
    "Dimanche",
]

_CHAMBAUD_MUSIC_KEYWORDS = (
    "chanson",
    "rock",
    "pop",
    "jazz",
    "musique",
    "world",
    "concert",
    "rap",
    "electro",
    "folk",
    "blues",
    "classique",
    "opera",
    "symphonique",
    "metal",
    "reggae",
    "soul",
    "funk",
    "hip-hop",
    "hip hop",
    "punk",
)

_OPENAGENDA_EXCLUDED_AGENDAS = (
    "don du sang",
    "randodate",
    "bicentenaire de la photographie",
    "musee des beaux-arts",
    "structures d'accueil",
    "hebergement",
)

_OPENAGENDA_NON_CONCERT_KEYWORDS = (
    "one man show",
    "one-man-show",
    "one woman show",
    "stand-up",
    "stand up",
    "humoriste",
    "humour",
    "hilarant",
    "fou rire",
    "faire rire",
    "plaisanteries",
    "autoderision",
    "sketches",
    "sketch",
    "blagues",
    "spectacle d'humour",
    "spectacle comique",
    "comedie musicale" if False else "piece de theatre",
    "theatre",
    "seul en scene",
    "seule en scene",
    "magie",
    "magicien",
    "illusionniste",
    "mentaliste",
    "hypnose",
    "hypnotiseur",
    "cirque",
    "patinage",
    "basket",
    "betclic",
    "elan bearnais",
    "handball",
    "rugby",
    "football",
    "match",
    "championnat",
    "don du sang",
    "collecte de sang",
    "randonnee",
    "exposition",
    "conference",
    "atelier",
    "visite guidee",
    "visite flash",
    "salon du",
    "foire",
    "brocante",
    "vide-grenier",
    "festival mondial de la magie",
    "soiree entre meufs",
    "irish celtic",
    "lac des cygnes",
    "casse-noisette",
    "ballet",
    "le roi est de retour",
)

_OPENAGENDA_CONCERT_KEYWORDS = (
    "concert",
    "tribute",
    "symphonique",
    "philharmonique",
    "orchestre",
    "recital",
    "chanson",
    "chanteur",
    "chanteuse",
    "musicien",
    "musiciens",
    "musique",
    "album",
    "disque",
    "rock",
    "jazz",
    "blues",
    "soul",
    "funk",
    "reggae",
    "rap",
    "hip-hop",
    "hip hop",
    "metal",
    "punk",
    "electro",
    "folk",
    "gospel",
    "chorale",
    "guitare",
    "guitariste",
    "piano",
    "pianiste",
    "violon",
    "cuivres",
    "tubes",
    "live",
    "chansons",
    "quatuor",
    "trio",
    "duo musical",
    "opera",
)

_STOP_TITLE_TOKENS = {
    "concert",
    "en",
    "tournee",
    "live",
    "the",
    "show",
    "tribute",
    "to",
    "le",
    "la",
    "les",
    "de",
    "du",
    "des",
    "et",
    "a",
    "au",
    "aux",
    "un",
    "une",
    "hommage",
    "symphonique",
    "best",
    "of",
    "2026",
    "2027",
    "2028",
    "2029",
    "pau",
    "zenith",
}


@dataclass
class ConcertEvent:
    """Normalized concert representation aggregated across Béarn sources."""

    source_name: str
    source_priority: int  # lower number = higher priority during deduplication
    id: str
    title: str
    link: str
    venue: str
    city: str
    event_date: date | None
    date_label: str | None
    address: str | None = None
    price: str | None = None
    ticket_url: str | None = None
    summary: str = ""
    description_html: str = ""
    image_url: str | None = None
    published: datetime | None = None
    updated: datetime | None = None
    categories: list[str] = field(default_factory=list)


def strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def normalize_text(text: str) -> str:
    cleaned = strip_accents(text).lower()
    cleaned = re.sub(r"[^a-z0-9]+", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def normalize_venue_key(venue: str, city: str = "") -> str:
    v = normalize_text(venue)
    if "zenith" in v:
        return "zenith-pau"
    if "chambaud" in v:
        return "espace-chambaud"
    if "route du son" in v or "ampli" in v:
        return "ampli-billere"
    if "gespe" in v:
        return "la-gespe"
    if "foirail" in v:
        return "le-foirail"
    if "beaumont" in v or "alfred vigny" in v or "alfed vigny" in v:
        return "palais-beaumont"
    if "palais des sports" in v:
        return "palais-des-sports-pau"
    if "saint louis" in v or "saint-louis" in v:
        return "theatre-saint-louis"
    if "robert hossein" in v:
        return "espace-robert-hossein"
    if "jeliote" in v:
        return "espace-jeliote"
    if "atelier du neez" in v:
        return "atelier-du-neez"
    if "alexis peyret" in v:
        return "theatre-alexis-peyret"
    c = normalize_text(city)
    return f"{v}|{c}" if v else c


def title_tokens(title: str) -> set[str]:
    norm = normalize_text(title)
    tokens = {t for t in norm.split() if len(t) >= 2 and t not in _STOP_TITLE_TOKENS}
    if not tokens:
        tokens = set(norm.split())
    return tokens


def format_french_date(d: date, time_str: str | None = None) -> str:
    weekday = _FRENCH_WEEKDAYS[d.weekday()]
    month = _FRENCH_MONTH_NAMES[d.month]
    base = f"{weekday} {d.day} {month} {d.year}"
    if time_str:
        return f"{base} à {time_str}"
    return base


def parse_french_date_label(label: str) -> tuple[date | None, str | None]:
    """Parse French date strings like 'Samedi 23 Janvier 2027 - 21:00' or 'jeudi 14 janvier 2027 - 20 h 30'."""
    norm = strip_accents(label).lower()
    m = re.search(
        r"\b(\d{1,2})\s+([a-z]+)\.?\s+(20\d{2})\b",
        norm,
    )
    parsed_date: date | None = None
    if m:
        day = int(m.group(1))
        month_key = m.group(2)
        year = int(m.group(3))
        month = _FRENCH_MONTHS.get(month_key)
        if month:
            try:
                parsed_date = date(year, month, day)
            except ValueError:
                parsed_date = None

    tm = re.search(r"\b(\d{1,2})\s*(?:h|:)\s*(\d{2})?\b", norm)
    time_str: str | None = None
    if tm:
        hh = int(tm.group(1))
        mm = tm.group(2) or "00"
        if 0 <= hh <= 23:
            time_str = f"{hh:02d}h{mm}" if mm != "00" else f"{hh:02d}h"

    return parsed_date, time_str


def infer_season_date(label: str | None, reference_today: date | None = None) -> date | None:
    """Parse a partial French date without year (e.g. 'Vendredi 5 fév.') against the current season."""
    if not label:
        return None
    full_date, _ = parse_french_date_label(label)
    if full_date is not None:
        return full_date

    norm = strip_accents(label).lower()
    m = re.search(r"\b(\d{1,2})\s+([a-z]+)\.?\b", norm)
    if not m:
        return None
    day = int(m.group(1))
    month = _FRENCH_MONTHS.get(m.group(2))
    if not month:
        return None

    today = reference_today or datetime.now(timezone.utc).date()
    # Cultural season runs Sept..Aug: if today is Sept..Dec, Jan..Aug belongs to next year.
    if today.month >= 9:
        year = today.year if month >= 9 else today.year + 1
    else:
        year = today.year - 1 if month >= 9 else today.year

    try:
        return date(year, month, day)
    except ValueError:
        return None


def _is_chambaud_concert(categories: list[str]) -> bool:
    joined = normalize_text(" ".join(categories))
    if not joined:
        return False
    return any(kw in joined for kw in _CHAMBAUD_MUSIC_KEYWORDS)


def is_openagenda_concert(record: dict[str, object]) -> bool:
    """Classify whether an OpenAgenda record is a concert (rejecting humour, sport, theatre, etc.)."""
    agenda = normalize_text(str(record.get("originagenda_title") or ""))
    if any(excl in agenda for excl in _OPENAGENDA_EXCLUDED_AGENDAS):
        return False

    title = normalize_text(str(record.get("title_fr") or ""))
    desc = normalize_text(str(record.get("description_fr") or ""))
    long_desc = normalize_text(
        BeautifulSoup(str(record.get("longdescription_fr") or ""), "lxml").get_text(" ")
    )
    kws_raw = record.get("keywords_fr")
    kws = normalize_text(" ".join(kws_raw)) if isinstance(kws_raw, list) else ""
    full_text = f"{title} {desc} {long_desc} {kws}"

    # Hard exclusions (humour, sport, magie, cirque, théâtre, ballet pur, etc.)
    for bad in _OPENAGENDA_NON_CONCERT_KEYWORDS:
        if bad in title:
            return False
        if bad in f"{desc} {long_desc}":
            # Allow "concert symphonique" or explicit "en concert" even if description mentions danse/théâtre
            if bad in ("ballet", "theatre", "comedie") and (
                "en concert" in full_text or "concert symphonique" in full_text
            ):
                continue
            return False

    # Positive music / concert signal required
    return any(
        re.search(rf"\b{re.escape(kw)}\b", full_text)
        for kw in _OPENAGENDA_CONCERT_KEYWORDS
    )


def _are_duplicate_concerts(a: ConcertEvent, b: ConcertEvent) -> bool:
    """Return True if two ConcertEvents represent the same concert."""
    if a.event_date is None or b.event_date is None:
        return False
    if a.event_date != b.event_date:
        return False

    venue_a = normalize_venue_key(a.venue, a.city)
    venue_b = normalize_venue_key(b.venue, b.city)

    norm_a = normalize_text(a.title)
    norm_b = normalize_text(b.title)
    if norm_a == norm_b:
        return True

    tokens_a = title_tokens(a.title)
    tokens_b = title_tokens(b.title)
    if not tokens_a or not tokens_b:
        return False

    inter = tokens_a & tokens_b
    min_len = min(len(tokens_a), len(tokens_b))
    overlap = len(inter) / min_len if min_len else 0.0

    # Same venue + same date: moderate title overlap is enough (e.g. "Bertrand Belin + Franck Basly" vs "Bertrand Belin")
    if venue_a == venue_b:
        if overlap >= 0.5 or norm_a in norm_b or norm_b in norm_a:
            return True

    # Different venue labels (e.g. moved venue or slight mismatch) + same date + very strong title match
    if overlap >= 0.8 and len(inter) >= 2:
        return True

    return False


def deduplicate_concerts(events: list[ConcertEvent]) -> list[ConcertEvent]:
    """Deduplicate concerts keeping the highest-priority source and enriching missing metadata."""
    ordered = sorted(
        events,
        key=lambda ev: (
            ev.source_priority,
            ev.event_date or date.max,
            ev.title.lower(),
        ),
    )
    kept: list[ConcertEvent] = []

    for candidate in ordered:
        matched: ConcertEvent | None = None
        for existing in kept:
            if _are_duplicate_concerts(existing, candidate):
                matched = existing
                break

        if matched is None:
            kept.append(candidate)
        else:
            # Enrich kept event with any missing metadata from the duplicate
            if not matched.price and candidate.price:
                matched.price = candidate.price
            if not matched.ticket_url and candidate.ticket_url:
                matched.ticket_url = candidate.ticket_url
            if not matched.address and candidate.address:
                matched.address = candidate.address
            if not matched.image_url and candidate.image_url:
                matched.image_url = candidate.image_url
            if not matched.description_html and candidate.description_html:
                matched.description_html = candidate.description_html
            if not matched.summary and candidate.summary:
                matched.summary = candidate.summary
            if matched.published is None and candidate.published is not None:
                matched.published = candidate.published
            if matched.updated is None and candidate.updated is not None:
                matched.updated = candidate.updated
            for cat in candidate.categories:
                if cat not in matched.categories:
                    matched.categories.append(cat)

    return kept


def _clean_title_case(title: str) -> str:
    """Convert SHOUTING ALL-CAPS titles to cleaner title case while keeping normal titles intact."""
    stripped = re.sub(r"\s+", " ", html_lib.unescape(title)).strip()
    letters = [c for c in stripped if c.isalpha()]
    if letters and sum(1 for c in letters if c.isupper()) / len(letters) > 0.85 and len(letters) > 5:
        return stripped.title()
    return stripped


def _clean_city_name(city: str) -> str:
    """Normalize ALL-CAPS city names like 'PAU' or 'LONS' to proper casing."""
    stripped = re.sub(r"\s+", " ", html_lib.unescape(city)).strip()
    if not stripped:
        return ""
    letters = [c for c in stripped if c.isalpha()]
    if letters and all(c.isupper() for c in letters):
        titled = stripped.title()
        # Restore common French lowercase particles inside compound city names
        titled = re.sub(
            r"\b(De|Du|Des|En|Sur|Sous|Les|Lès|La|Le|D'|L')\b",
            lambda m: m.group(1).lower(),
            titled,
        )
        return titled[0].upper() + titled[1:]
    return stripped


def _extract_registration_url(registration: object) -> str | None:
    if not registration:
        return None
    if isinstance(registration, str):
        try:
            registration = json.loads(registration)
        except json.JSONDecodeError:
            return registration if registration.startswith("http") else None
    if isinstance(registration, list):
        for entry in registration:
            if isinstance(entry, dict) and entry.get("type") == "link":
                val = str(entry.get("value") or "").strip()
                if val.startswith("http"):
                    return val
    return None


def _guess_lagespe_city(venue: str) -> str:
    v = normalize_text(venue)
    if "lourdes" in v or "robert hossein" in v:
        return "Lourdes"
    if "bagneres" in v or "alamzic" in v:
        return "Bagnères-de-Bigorre"
    if "vic" in v:
        return "Vic-en-Bigorre"
    if "pau" in v:
        return "Pau"
    return "Tarbes"


def _build_feed_item(ev: ConcertEvent) -> FeedItem:
    date_display = ev.date_label
    if not date_display and ev.event_date is not None:
        date_display = format_french_date(ev.event_date)

    venue_display = f"{ev.venue} ({ev.city})" if ev.city and ev.city.lower() not in ev.venue.lower() else ev.venue
    status_prefix = "[Annulé / Reporté] " if "Annulé / Reporté" in ev.categories else ""
    if date_display:
        item_title = f"{status_prefix}{ev.title} — {date_display} · {venue_display}"
    else:
        item_title = f"{status_prefix}{ev.title} — {venue_display}"

    summary_prefix = f"Concert"
    if date_display:
        summary_prefix += f" le {date_display}"
    summary_prefix += f" à {venue_display}."
    if ev.price:
        summary_prefix += f" {ev.price}."
    summary = truncate_text(
        f"{summary_prefix} {ev.summary}".strip() if ev.summary else summary_prefix
    )

    parts: list[str] = []
    if ev.image_url:
        escaped_img = html_lib.escape(ev.image_url, quote=True)
        escaped_alt = html_lib.escape(ev.title, quote=True)
        parts.append(f'<p><img src="{escaped_img}" alt="{escaped_alt}" /></p>')

    meta_items: list[str] = []
    if date_display:
        meta_items.append(f"<li><strong>Date :</strong> {html_lib.escape(date_display)}</li>")
    lieu_text = venue_display
    if ev.address:
        lieu_text = f"{venue_display} — {ev.address}"
    meta_items.append(f"<li><strong>Lieu :</strong> {html_lib.escape(lieu_text)}</li>")
    if ev.price:
        meta_items.append(f"<li><strong>Tarif :</strong> {html_lib.escape(ev.price)}</li>")
    if ev.ticket_url and ev.ticket_url != ev.link:
        escaped_ticket = html_lib.escape(ev.ticket_url, quote=True)
        meta_items.append(
            f'<li><strong>Billetterie :</strong> <a href="{escaped_ticket}">Réserver</a></li>'
        )
    meta_items.append(f"<li><strong>Source :</strong> {html_lib.escape(ev.source_name)}</li>")
    parts.append("<ul>\n" + "\n".join(meta_items) + "\n</ul>")

    if ev.description_html:
        parts.append(ev.description_html)

    categories: list[str] = []
    for c in [ev.city, ev.venue, *ev.categories]:
        cleaned = re.sub(r"\s+", " ", c).strip()
        if cleaned and cleaned not in categories:
            categories.append(cleaned)

    return FeedItem(
        id=ev.id,
        title=item_title,
        link=ev.link,
        summary=summary,
        content_html="\n".join(parts),
        published=ev.published,
        updated=ev.updated or ev.published,
        image_url=ev.image_url,
        image_type=guess_image_mime(ev.image_url) if ev.image_url else None,
        categories=categories,
    )


class ConcertsPauScraper(BaseScraper):
    """Multi-source concert aggregator for Pau, Béarn, and surrounding venues (no API key)."""

    config = FeedConfig(
        slug="concerts-pau",
        title="Concerts à Pau et alentours (Béarn & Bigorre)",
        description=(
            "Agenda des concerts à Pau et dans les environs : Zénith de Pau, "
            "Ampli / La Route du Son (Billère), Espace James Chambaud (Lons), "
            "La Gespe (Tarbes), Palais Beaumont, Le Foirail et billetteries "
            "OpenAgenda (Fnac Spectacles & Seeticket)."
        ),
        site_url="https://www.zenith-pau.com/project_category/concerts/",
        language="fr",
    )

    def fetch_items(self) -> list[FeedItem]:
        today = datetime.now(timezone.utc).date()
        all_events: list[ConcertEvent] = []
        source_errors: list[str] = []

        fetchers = [
            ("Zénith de Pau", self._fetch_zenith),
            ("Ampli / La Route du Son", self._fetch_ampli),
            ("Espace James Chambaud", self._fetch_chambaud),
            ("La Gespe", self._fetch_lagespe),
            ("OpenAgenda (Fnac / Seeticket)", self._fetch_openagenda),
        ]

        for name, fetcher in fetchers:
            try:
                found = fetcher(today)
                logger.info("[%s] %s: %d concert(s)", self.config.slug, name, len(found))
                all_events.extend(found)
            except AntiBotBlockedError as exc:
                logger.warning("[%s] %s bloqué (anti-bot): %s", self.config.slug, name, exc)
                source_errors.append(f"{name}: {exc}")
            except Exception as exc:
                logger.warning("[%s] %s en échec: %s", self.config.slug, name, exc)
                source_errors.append(f"{name}: {exc}")

        if not all_events:
            raise RuntimeError(
                f"Aucune source de concerts n'a retourné d'événement ({'; '.join(source_errors)})"
            )

        deduped = deduplicate_concerts(all_events)
        # Keep upcoming concerts (and those without a parsed date) sorted chronologically.
        upcoming = [
            ev for ev in deduped if ev.event_date is None or ev.event_date >= today
        ]
        upcoming.sort(
            key=lambda ev: (
                ev.event_date is None,
                ev.event_date or date.max,
                ev.title.lower(),
            )
        )

        return [_build_feed_item(ev) for ev in upcoming]

    def _fetch_zenith(self, today: date) -> list[ConcertEvent]:
        list_html, list_url = self.client.get_html(_ZENITH_CONCERTS_URL)
        soup = BeautifulSoup(list_html, "lxml")

        events: list[ConcertEvent] = []
        seen_urls: set[str] = set()

        for card in soup.select(".et_pb_portfolio_item"):
            link_el = card.find("a", href=re.compile(r"/evenements/"))
            if not link_el or not link_el.get("href"):
                continue
            url = normalize_url(list_url, str(link_el["href"]))
            if url in seen_urls:
                continue
            seen_urls.add(url)

            # Parse YYYYMMDD from data-event-date attribute if present
            raw_date = str(card.get("data-event-date") or "").strip()
            event_date: date | None = None
            if re.fullmatch(r"\d{8}", raw_date):
                try:
                    event_date = date(
                        int(raw_date[0:4]), int(raw_date[4:6]), int(raw_date[6:8])
                    )
                except ValueError:
                    event_date = None

            if event_date is not None and event_date < today:
                continue

            title_attr = str(card.get("data-event-title") or "").strip()
            heading = card.select_one("h2, h3, .et_pb_module_header")
            raw_title = (
                heading.get_text(" ", strip=True)
                if heading
                else title_attr
            )
            title = _clean_title_case(raw_title) if raw_title else ""

            card_text = re.sub(r"\s+", " ", card.get_text(" ", strip=True))
            parsed_d, time_str = parse_french_date_label(card_text)
            if event_date is None:
                event_date = parsed_d
            date_label = (
                format_french_date(event_date, time_str) if event_date else None
            )

            thumb_el = card.select_one("img")
            thumb_url = (
                normalize_url(list_url, str(thumb_el["src"]))
                if thumb_el and thumb_el.get("src")
                else None
            )

            ticket_url: str | None = None
            for a in card.find_all("a", href=True):
                if "réserver" in a.get_text(" ", strip=True).lower():
                    href = normalize_url(list_url, str(a["href"]))
                    if href != url:
                        ticket_url = href
                        break

            classes = set(card.get("class") or [])
            categories = ["Concert"]
            if "annule-reporte" in classes:
                categories.append("Annulé / Reporté")

            # Fetch detail page for high-res poster, description, and JSON-LD dates
            canonical_url = url
            image_url = thumb_url
            published: datetime | None = None
            modified: datetime | None = None
            description_html = ""
            summary = ""

            try:
                det_html, det_url = self.client.get_html(url)
                det_soup = BeautifulSoup(det_html, "lxml")

                canon_tag = det_soup.find("link", attrs={"rel": "canonical"})
                if canon_tag and canon_tag.get("href"):
                    canonical_url = normalize_url(det_url, str(canon_tag["href"]))

                og_title = _meta_content(det_soup, "og:title")
                if og_title and not title:
                    title = _clean_title_case(og_title)

                og_img = _meta_content(det_soup, "og:image")
                if og_img:
                    image_url = normalize_url(det_url, og_img)

                published, modified = extract_jsonld_dates(det_soup)
                if modified is None:
                    modified = parse_iso_datetime(
                        _meta_content(det_soup, "article:modified_time")
                    )
                if published is None:
                    published = modified

                desc_blocks = det_soup.select(".et_pb_text_inner")
                cleaned_blocks: list[str] = []
                for blk in desc_blocks:
                    txt = blk.get_text(" ", strip=True)
                    if len(txt) >= 40 and "partager" not in txt.lower():
                        frag = clean_html_fragment(blk, det_url)
                        if frag:
                            cleaned_blocks.append(frag)
                if cleaned_blocks:
                    description_html = "\n".join(cleaned_blocks[:2])

                og_desc = _meta_content(det_soup, "og:description")
                if og_desc:
                    summary = og_desc
                elif cleaned_blocks:
                    summary = BeautifulSoup(cleaned_blocks[0], "lxml").get_text(" ", strip=True)

                if not ticket_url:
                    for a in det_soup.find_all("a", href=True):
                        href = str(a["href"])
                        if any(
                            dom in href.lower()
                            for dom in (
                                "ticketmaster",
                                "fnacspectacles",
                                "seetickets",
                                "digitick",
                                "box.fr",
                                "bleucitron",
                                "billetterie",
                            )
                        ):
                            ticket_url = normalize_url(det_url, href)
                            break
            except Exception as exc:
                logger.debug("[concerts-pau] Zénith detail error for %s: %s", url, exc)

            if not title:
                continue

            events.append(
                ConcertEvent(
                    source_name="Zénith de Pau",
                    source_priority=1,
                    id=canonical_url,
                    title=title,
                    link=canonical_url,
                    venue="Le Zénith de Pau",
                    city="Pau",
                    address="Rue Suzanne Bacarisse, 64000 Pau",
                    event_date=event_date,
                    date_label=date_label,
                    ticket_url=ticket_url,
                    summary=summary,
                    description_html=description_html,
                    image_url=image_url,
                    published=published,
                    updated=modified or published,
                    categories=categories,
                )
            )

        return events

    def _fetch_ampli(self, today: date) -> list[ConcertEvent]:
        data, api_url = self.client.get_json(
            _AMPLI_API_URL,
            params={"per_page": 50, "start_date": today.isoformat()},
        )
        if not isinstance(data, dict):
            return []

        events: list[ConcertEvent] = []
        for raw in data.get("events", []) or []:
            if not isinstance(raw, dict):
                continue

            raw_cats = raw.get("categories") or []
            cat_names = [
                str(c.get("name", "")).strip()
                for c in raw_cats
                if isinstance(c, dict) and c.get("name")
            ]
            cat_slugs = {
                str(c.get("slug", "")).strip().lower()
                for c in raw_cats
                if isinstance(c, dict)
            }
            if cat_slugs and "concerts" not in cat_slugs and "concert" not in cat_slugs:
                continue

            url = str(raw.get("url") or "").strip()
            title = _clean_title_case(str(raw.get("title") or ""))
            if not url or not title:
                continue

            start_str = str(raw.get("start_date") or "").strip()
            event_date: date | None = None
            time_str: str | None = None
            if start_str:
                m = re.match(r"(\d{4}-\d{2}-\d{2})(?:[ T](\d{2}):(\d{2}))?", start_str)
                if m:
                    try:
                        event_date = date.fromisoformat(m.group(1))
                    except ValueError:
                        event_date = None
                    if m.group(2):
                        hh, mm = int(m.group(2)), m.group(3)
                        time_str = f"{hh:02d}h{mm}" if mm != "00" else f"{hh:02d}h"

            if event_date is not None and event_date < today:
                continue

            date_label = (
                format_french_date(event_date, time_str) if event_date else None
            )

            venue_obj = raw.get("venue")
            venue_name = "La Route du Son — Ampli"
            city = "Billère"
            address: str | None = "51 Allée Montesquieu, 64140 Billère"
            if isinstance(venue_obj, dict) and venue_obj.get("venue"):
                venue_name = str(venue_obj["venue"]).strip()
                city = str(venue_obj.get("city") or "Billère").strip()
                addr_parts = [
                    str(venue_obj.get("address") or "").strip(),
                    str(venue_obj.get("zip") or "").strip(),
                    city,
                ]
                address = ", ".join(p for p in addr_parts if p) or None

            img_obj = raw.get("image")
            image_url = (
                str(img_obj.get("url")).strip()
                if isinstance(img_obj, dict) and img_obj.get("url")
                else None
            )

            desc_raw = str(raw.get("description") or "").strip()
            description_html = ""
            summary = ""
            if desc_raw:
                frag_soup = BeautifulSoup(desc_raw, "lxml")
                body = frag_soup.body or frag_soup
                description_html = clean_html_fragment(body, url)
                summary = body.get_text(" ", strip=True)
            if not summary and raw.get("excerpt"):
                summary = BeautifulSoup(str(raw["excerpt"]), "lxml").get_text(" ", strip=True)

            published = parse_iso_datetime(str(raw.get("date_utc") or ""))
            updated = parse_iso_datetime(str(raw.get("modified_utc") or "")) or published

            cost = str(raw.get("cost") or "").strip() or None
            ticket_url = str(raw.get("website") or "").strip() or None
            if ticket_url and not ticket_url.startswith("http"):
                ticket_url = None

            events.append(
                ConcertEvent(
                    source_name="Ampli / La Route du Son",
                    source_priority=3,
                    id=url,
                    title=title,
                    link=url,
                    venue=venue_name,
                    city=city,
                    address=address,
                    event_date=event_date,
                    date_label=date_label,
                    price=cost,
                    ticket_url=ticket_url,
                    summary=summary,
                    description_html=description_html,
                    image_url=image_url,
                    published=published,
                    updated=updated,
                    categories=cat_names or ["Concert"],
                )
            )

        return events

    def _fetch_chambaud(self, today: date) -> list[ConcertEvent]:
        list_html, list_url = self.client.get_html(_CHAMBAUD_URL)
        cards = extract_chambaud_cards(BeautifulSoup(list_html, "lxml"), list_url)

        events: list[ConcertEvent] = []
        for card in cards:
            if not _is_chambaud_concert(card.categories):
                continue

            event_date = infer_season_date(card.date_label, today)
            if event_date is not None and event_date < today:
                continue

            date_label = card.date_label
            if event_date is not None and date_label and str(event_date.year) not in date_label:
                _, time_str = parse_french_date_label(date_label)
                date_label = format_french_date(event_date, time_str)

            canonical_url = card.url
            image_url = card.thumb_url
            published: datetime | None = None
            modified: datetime | None = None
            description_html = ""
            summary = " — ".join(card.description_lines)

            try:
                det_html, det_url = self.client.get_html(card.url)
                det_soup = BeautifulSoup(det_html, "lxml")

                canon_tag = det_soup.find("link", attrs={"rel": "canonical"})
                if canon_tag and canon_tag.get("href"):
                    canonical_url = normalize_url(det_url, str(canon_tag["href"]))

                published, modified = extract_jsonld_dates(det_soup)
                if modified is None:
                    modified = parse_iso_datetime(
                        _meta_content(det_soup, "article:modified_time")
                    )
                if published is None:
                    published = modified

                og_img = _meta_content(det_soup, "og:image")
                if og_img:
                    image_url = normalize_url(det_url, og_img)

                main_container = det_soup.select_one(
                    '[data-elementor-type="single-page"]'
                ) or det_soup.select_one("main, article")
                if main_container is not None:
                    description_html = clean_html_fragment(main_container, det_url)

                og_desc = _meta_content(det_soup, "og:description")
                if og_desc:
                    summary = og_desc
            except Exception as exc:
                logger.debug("[concerts-pau] Chambaud detail error for %s: %s", card.url, exc)

            events.append(
                ConcertEvent(
                    source_name="Espace James Chambaud",
                    source_priority=2,
                    id=canonical_url,
                    title=_clean_title_case(card.title),
                    link=canonical_url,
                    venue="Espace James Chambaud",
                    city="Lons",
                    address="1 Allée des Arts, 64140 Lons",
                    event_date=event_date,
                    date_label=date_label,
                    summary=summary,
                    description_html=description_html,
                    image_url=image_url,
                    published=published,
                    updated=modified or published,
                    categories=card.categories or ["Concert"],
                )
            )

        return events

    def _fetch_lagespe(self, today: date) -> list[ConcertEvent]:
        list_html, list_url = self.client.get_html(_LAGESPE_URL)
        soup = BeautifulSoup(list_html, "lxml")

        events: list[ConcertEvent] = []
        seen_urls: set[str] = set()

        for card in soup.select(".prog-line"):
            link_el = card.select_one("a.more-detail[href]")
            if not link_el or not link_el.get("href"):
                continue
            url = normalize_url(list_url, str(link_el["href"]))
            if url in seen_urls:
                continue
            seen_urls.add(url)

            band_el = card.select_one(".first-band")
            title = _clean_title_case(band_el.get_text(" ", strip=True)) if band_el else ""
            if not title:
                continue

            date_el = card.select_one(".date-event")
            raw_date_venue = date_el.get_text(" ", strip=True) if date_el else ""
            venue = "La Gespe"
            raw_date_part = raw_date_venue
            if "/" in raw_date_venue:
                raw_date_part, raw_venue_part = raw_date_venue.rsplit("/", 1)
                if raw_venue_part.strip():
                    venue = raw_venue_part.strip()

            event_date, time_str = parse_french_date_label(raw_date_part)
            if event_date is not None and event_date < today:
                continue
            date_label = (
                format_french_date(event_date, time_str)
                if event_date
                else raw_date_part.strip() or None
            )

            city = _guess_lagespe_city(venue)

            img_el = card.select_one("img[src]")
            image_url = (
                normalize_url(list_url, str(img_el["src"]))
                if img_el and img_el.get("src")
                else None
            )

            ticket_url: str | None = None
            for a in card.find_all("a", href=True):
                href = str(a["href"])
                if any(w in href.lower() for w in ("digitick", "seeticket", "billet", "ticket")):
                    ticket_url = normalize_url(list_url, href)
                    break

            content_el = card.select_one(".content-event")
            description_html = ""
            summary = ""
            if content_el is not None:
                desc_text = re.sub(r"\s+", " ", content_el.get_text(" ", strip=True)).strip()
                # Strip leading title/date repetition if present
                if desc_text:
                    summary = desc_text
                    description_html = f"<p>{html_lib.escape(desc_text)}</p>"

            events.append(
                ConcertEvent(
                    source_name="La Gespe (SMAC)",
                    source_priority=4,
                    id=url,
                    title=title,
                    link=url,
                    venue=venue,
                    city=city,
                    event_date=event_date,
                    date_label=date_label,
                    ticket_url=ticket_url,
                    summary=summary,
                    description_html=description_html,
                    image_url=image_url,
                    categories=["Concert", "Musiques actuelles"],
                )
            )

        return events

    def _fetch_openagenda(self, today: date) -> list[ConcertEvent]:
        where_clause = (
            f"within_distance(location_coordinates, "
            f"geom'POINT({_PAU_LON} {_PAU_LAT})', {_OPENAGENDA_RADIUS_KM}km) "
            f"AND lastdate_end >= now()"
        )

        records: list[dict[str, object]] = []
        for offset in range(0, 300, 100):
            data, _ = self.client.get_json(
                _OPENAGENDA_API_URL,
                params={
                    "where": where_clause,
                    "limit": 100,
                    "offset": offset,
                    "order_by": "firstdate_begin asc",
                },
            )
            if not isinstance(data, dict):
                break
            batch = data.get("results") or []
            if not isinstance(batch, list) or not batch:
                break
            records.extend(r for r in batch if isinstance(r, dict))
            if len(batch) < 100:
                break

        events: list[ConcertEvent] = []
        for rec in records:
            if not is_openagenda_concert(rec):
                continue

            title = _clean_title_case(str(rec.get("title_fr") or ""))
            link = str(rec.get("canonicalurl") or "").strip()
            if not title or not link:
                continue

            begin_dt = parse_iso_datetime(str(rec.get("firstdate_begin") or ""))
            event_date = begin_dt.date() if begin_dt else None
            if event_date is not None and event_date < today:
                continue

            date_label = str(rec.get("daterange_fr") or "").strip() or (
                format_french_date(event_date) if event_date else None
            )

            venue = str(rec.get("location_name") or "").strip() or "Lieu à préciser"
            raw_city = str(rec.get("location_city") or "").strip()
            city = _clean_city_name(raw_city) if raw_city else "Pau"
            address = str(rec.get("location_address") or "").strip() or None
            price = str(rec.get("conditions_fr") or "").strip() or None
            ticket_url = _extract_registration_url(rec.get("registration"))

            image_url = (
                str(rec.get("image") or rec.get("originalimage") or rec.get("thumbnail") or "").strip()
                or None
            )

            long_html_raw = str(rec.get("longdescription_fr") or "").strip()
            description_html = ""
            if long_html_raw:
                frag = BeautifulSoup(long_html_raw, "lxml")
                description_html = clean_html_fragment(frag.body or frag, link)

            summary = str(rec.get("description_fr") or "").strip()
            if not summary and description_html:
                summary = BeautifulSoup(description_html, "lxml").get_text(" ", strip=True)

            updated = parse_iso_datetime(str(rec.get("updatedat") or ""))
            agenda_name = str(rec.get("originagenda_title") or "OpenAgenda").strip()

            # Prefer Fnac Spectacles slightly over Seeticket on OpenAgenda ties
            prio = 5 if "fnac" in agenda_name.lower() else 6

            events.append(
                ConcertEvent(
                    source_name=f"OpenAgenda — {agenda_name}",
                    source_priority=prio,
                    id=link,
                    title=title,
                    link=link,
                    venue=venue,
                    city=city,
                    address=address,
                    event_date=event_date,
                    date_label=date_label,
                    price=price,
                    ticket_url=ticket_url,
                    summary=summary,
                    description_html=description_html,
                    image_url=image_url,
                    published=updated,
                    updated=updated,
                    categories=["Concert"],
                )
            )

        return events

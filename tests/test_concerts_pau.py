from __future__ import annotations

from datetime import date, datetime, timezone

from src.scrapers.concerts_pau import (
    ConcertEvent,
    _build_feed_item,
    _clean_city_name,
    deduplicate_concerts,
    infer_season_date,
    is_openagenda_concert,
    normalize_venue_key,
    parse_french_date_label,
)


def test_parse_french_date_label_with_time() -> None:
    d, t = parse_french_date_label("Samedi 23 Janvier 2027 - 21:00")
    assert d == date(2027, 1, 23)
    assert t == "21h"

    d2, t2 = parse_french_date_label("jeudi 14 janvier 2027 - 20 h 30")
    assert d2 == date(2027, 1, 14)
    assert t2 == "20h30"


def test_infer_season_date_handles_year_rollover() -> None:
    ref = date(2026, 12, 28)
    assert infer_season_date("Vendredi 5 fév.", ref) == date(2027, 2, 5)
    assert infer_season_date("Vendredi 2 oct.", ref) == date(2026, 10, 2)
    assert infer_season_date("Vendredi 9 cot.", ref) == date(2026, 10, 9)


def test_clean_city_name() -> None:
    assert _clean_city_name("PAU") == "Pau"
    assert _clean_city_name("LONS") == "Lons"
    assert _clean_city_name("OLORON-SAINTE-MARIE") == "Oloron-Sainte-Marie"
    assert _clean_city_name("Arthez-de-Béarn") == "Arthez-de-Béarn"


def test_normalize_venue_key_unifies_variants() -> None:
    assert normalize_venue_key("ZENITH DE PAU", "Pau") == "zenith-pau"
    assert normalize_venue_key("Le Zénith de Pau", "PAU") == "zenith-pau"
    assert normalize_venue_key("ESPACE JAMES CHAMBAUD", "LONS") == "espace-chambaud"
    assert normalize_venue_key("Auditorium Alfed Vigny - Palais Beaumont", "PAU") == "palais-beaumont"


def test_is_openagenda_concert_filters_non_concerts() -> None:
    concert = {
        "originagenda_title": "Fnac Spectacles",
        "title_fr": "Ibrahim Maalouf - 20 ans de Live !",
        "description_fr": "Concert exceptionnel du trompettiste et compositeur.",
        "longdescription_fr": "<p>Un nouvel album en tournée.</p>",
        "keywords_fr": [],
    }
    assert is_openagenda_concert(concert) is True

    standup = {
        "originagenda_title": "Fnac Spectacles",
        "title_fr": "Samuel Bambi - Machine ! - Tournée",
        "description_fr": "Un spectacle audacieux et hilarant.",
        "longdescription_fr": "<p>Il serait l'orchestre du Titanic. Hilarant !</p>",
        "keywords_fr": [],
    }
    assert is_openagenda_concert(standup) is False

    basket = {
        "originagenda_title": "Seeticket",
        "title_fr": "ELAN BEARNAIS / JL BOURG BASKET",
        "description_fr": "15ème journée du Championnat de France Betclic ELITE",
        "longdescription_fr": "",
        "keywords_fr": [],
    }
    assert is_openagenda_concert(basket) is False

    blood = {
        "originagenda_title": "Collectes de don du sang",
        "title_fr": "Collecte de sang - Concert solidaire",
        "description_fr": "Don du sang",
        "longdescription_fr": "",
        "keywords_fr": ["don du sang"],
    }
    assert is_openagenda_concert(blood) is False


def test_deduplicate_concerts_prefers_higher_priority_and_enriches() -> None:
    zenith_ev = ConcertEvent(
        source_name="Zénith de Pau",
        source_priority=1,
        id="https://www.zenith-pau.com/evenements/vianney/",
        title="Vianney",
        link="https://www.zenith-pau.com/evenements/vianney/",
        venue="Le Zénith de Pau",
        city="Pau",
        event_date=date(2028, 3, 23),
        date_label="Jeudi 23 mars 2028 à 20h",
        image_url="https://www.zenith-pau.com/vianney.jpg",
        published=datetime(2026, 11, 1, 10, 0, tzinfo=timezone.utc),
    )
    fnac_dup = ConcertEvent(
        source_name="OpenAgenda — Fnac Spectacles",
        source_priority=5,
        id="https://openagenda.com/fnac-spectacles/events/vianney",
        title="Vianney - Tournée",
        link="https://openagenda.com/fnac-spectacles/events/vianney",
        venue="Le Zénith de Pau",
        city="Pau",
        event_date=date(2028, 3, 23),
        date_label="Jeudi 23 mars 2028, 20h00",
        price="Tarif : 39 € - 79 €",
        ticket_url="https://tickets.example.com/vianney",
    )
    seeticket_dup = ConcertEvent(
        source_name="OpenAgenda — Seeticket",
        source_priority=6,
        id="https://openagenda.com/seeticket/events/vianney",
        title="VIANNEY",
        link="https://openagenda.com/seeticket/events/vianney",
        venue="ZENITH DE PAU",
        city="Pau",
        event_date=date(2028, 3, 23),
        date_label="Jeudi 23 mars 2028, 20h00",
    )

    deduped = deduplicate_concerts([seeticket_dup, fnac_dup, zenith_ev])
    assert len(deduped) == 1
    kept = deduped[0]
    assert kept.source_name == "Zénith de Pau"
    assert kept.price == "Tarif : 39 € - 79 €"
    assert kept.ticket_url == "https://tickets.example.com/vianney"


def test_build_feed_item_includes_metadata_and_status_badge() -> None:
    ev = ConcertEvent(
        source_name="Zénith de Pau",
        source_priority=1,
        id="https://www.zenith-pau.com/evenements/axel-bauer/",
        title="Axel Bauer",
        link="https://www.zenith-pau.com/evenements/axel-bauer/",
        venue="Le Zénith de Pau",
        city="Pau",
        address="Rue Suzanne Bacarisse, 64000 Pau",
        event_date=date(2027, 1, 14),
        date_label="Jeudi 14 janvier 2027 à 20h30",
        price="35 €",
        ticket_url="https://billetterie.example.com/axel-bauer",
        summary="Icône du rock français.",
        description_html="<p>Icône du rock français.</p>",
        image_url="https://www.zenith-pau.com/axel.jpg",
        categories=["Concert", "Annulé / Reporté"],
    )
    item = _build_feed_item(ev)
    assert item.title.startswith("[Annulé / Reporté] Axel Bauer — Jeudi 14 janvier 2027 à 20h30")
    assert "<li><strong>Date :</strong>" in item.content_html
    assert "<li><strong>Lieu :</strong>" in item.content_html
    assert "<li><strong>Tarif :</strong> 35 €</li>" in item.content_html
    assert "https://billetterie.example.com/axel-bauer" in item.content_html

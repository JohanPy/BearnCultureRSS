from __future__ import annotations

from src.scrapers.base import BaseScraper
from src.scrapers.espace_chambaud import EspaceChambaudScraper

SCRAPERS: dict[str, type[BaseScraper]] = {
    EspaceChambaudScraper.config.slug: EspaceChambaudScraper,
}

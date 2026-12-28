from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class FeedConfig:
    slug: str
    title: str
    description: str
    site_url: str
    language: str = "fr"
    icon_url: str | None = None


@dataclass
class FeedItem:
    id: str
    title: str
    link: str
    summary: str
    content_html: str
    published: datetime | None = None
    updated: datetime | None = None
    image_url: str | None = None
    image_type: str | None = None
    categories: list[str] = field(default_factory=list)

from __future__ import annotations

import html as html_lib
from datetime import datetime, timezone
from email.utils import format_datetime

from lxml import etree

from src.models import FeedConfig, FeedItem

ATOM_NS = "http://www.w3.org/2005/Atom"
CONTENT_NS = "http://purl.org/rss/1.0/modules/content/"
MEDIA_NS = "http://search.yahoo.com/mrss/"

RSS_NSMAP = {
    "atom": ATOM_NS,
    "content": CONTENT_NS,
    "media": MEDIA_NS,
}
ATOM_NSMAP = {
    None: ATOM_NS,
    "media": MEDIA_NS,
}


def _to_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _format_rfc2822(dt: datetime) -> str:
    return format_datetime(_to_utc(dt), usegmt=True)


def _format_rfc3339(dt: datetime) -> str:
    return _to_utc(dt).isoformat().replace("+00:00", "Z")


def _safe_cdata(text: str) -> etree.CDATA:
    # Prevent premature closing of CDATA sections if input contains "]]>".
    return etree.CDATA(text.replace("]]>", "]]]]><![CDATA[>"))


def build_rss(
    config: FeedConfig,
    items: list[FeedItem],
    feed_url: str,
    build_time: datetime,
) -> bytes:
    """Build a valid RSS 2.0 XML document."""
    rss = etree.Element("rss", version="2.0", nsmap=RSS_NSMAP)
    channel = etree.SubElement(rss, "channel")

    etree.SubElement(channel, "title").text = config.title
    etree.SubElement(channel, "link").text = config.site_url
    etree.SubElement(channel, "description").text = config.description
    etree.SubElement(channel, "language").text = config.language
    etree.SubElement(channel, "lastBuildDate").text = _format_rfc2822(build_time)
    etree.SubElement(channel, "generator").text = "BearnCultureRSS"

    etree.SubElement(
        channel,
        f"{{{ATOM_NS}}}link",
        href=feed_url,
        rel="self",
        type="application/rss+xml",
    )

    if config.icon_url:
        image_el = etree.SubElement(channel, "image")
        etree.SubElement(image_el, "url").text = config.icon_url
        etree.SubElement(image_el, "title").text = config.title
        etree.SubElement(image_el, "link").text = config.site_url

    for item in items:
        item_el = etree.SubElement(channel, "item")
        etree.SubElement(item_el, "title").text = item.title
        etree.SubElement(item_el, "link").text = item.link
        etree.SubElement(item_el, "guid", isPermaLink="true").text = item.id

        pub_dt = item.published or item.updated
        if pub_dt is not None:
            etree.SubElement(item_el, "pubDate").text = _format_rfc2822(pub_dt)

        etree.SubElement(item_el, "description").text = _safe_cdata(
            item.content_html or item.summary
        )
        if item.content_html:
            etree.SubElement(item_el, f"{{{CONTENT_NS}}}encoded").text = _safe_cdata(
                item.content_html
            )

        for cat in item.categories:
            etree.SubElement(item_el, "category").text = cat

        if item.image_url:
            mime = item.image_type or "image/jpeg"
            etree.SubElement(
                item_el,
                "enclosure",
                url=item.image_url,
                type=mime,
                length="0",
            )
            etree.SubElement(
                item_el,
                f"{{{MEDIA_NS}}}content",
                url=item.image_url,
                medium="image",
                type=mime,
            )

    return etree.tostring(
        rss,
        encoding="utf-8",
        xml_declaration=True,
        pretty_print=True,
    )


def build_atom(
    config: FeedConfig,
    items: list[FeedItem],
    feed_url: str,
    build_time: datetime,
) -> bytes:
    """Build a valid Atom 1.0 XML document."""
    feed = etree.Element("feed", nsmap=ATOM_NSMAP)
    feed.set("{http://www.w3.org/XML/1998/namespace}lang", config.language)

    etree.SubElement(feed, "id").text = feed_url
    etree.SubElement(feed, "title").text = config.title
    etree.SubElement(feed, "subtitle").text = config.description

    item_dates = [
        _to_utc(it.updated or it.published)
        for it in items
        if (it.updated or it.published) is not None
    ]
    feed_updated = max(item_dates) if item_dates else _to_utc(build_time)
    etree.SubElement(feed, "updated").text = _format_rfc3339(feed_updated)

    etree.SubElement(
        feed,
        "link",
        href=config.site_url,
        rel="alternate",
        type="text/html",
    )
    etree.SubElement(
        feed,
        "link",
        href=feed_url,
        rel="self",
        type="application/atom+xml",
    )
    etree.SubElement(feed, "generator").text = "BearnCultureRSS"

    if config.icon_url:
        etree.SubElement(feed, "icon").text = config.icon_url

    for item in items:
        entry = etree.SubElement(feed, "entry")
        etree.SubElement(entry, "id").text = item.id
        etree.SubElement(entry, "title").text = item.title
        etree.SubElement(
            entry,
            "link",
            href=item.link,
            rel="alternate",
            type="text/html",
        )

        if item.published is not None:
            etree.SubElement(entry, "published").text = _format_rfc3339(item.published)
        updated_dt = item.updated or item.published or build_time
        etree.SubElement(entry, "updated").text = _format_rfc3339(updated_dt)

        if item.summary:
            summary_el = etree.SubElement(entry, "summary", type="text")
            summary_el.text = item.summary

        if item.content_html:
            content_el = etree.SubElement(entry, "content", type="html")
            content_el.text = item.content_html

        for cat in item.categories:
            etree.SubElement(entry, "category", term=cat)

        if item.image_url:
            mime = item.image_type or "image/jpeg"
            etree.SubElement(
                entry,
                "link",
                href=item.image_url,
                rel="enclosure",
                type=mime,
            )
            etree.SubElement(
                entry,
                f"{{{MEDIA_NS}}}content",
                url=item.image_url,
                medium="image",
                type=mime,
            )

    return etree.tostring(
        feed,
        encoding="utf-8",
        xml_declaration=True,
        pretty_print=True,
    )


def build_opml(
    feeds: list[tuple[FeedConfig, str]],
    title: str = "BearnCultureRSS",
) -> bytes:
    """Build an OPML 2.0 subscription file listing all generated RSS feeds."""
    opml = etree.Element("opml", version="2.0")
    head = etree.SubElement(opml, "head")
    etree.SubElement(head, "title").text = title
    body = etree.SubElement(opml, "body")

    for config, rss_url in feeds:
        etree.SubElement(
            body,
            "outline",
            type="rss",
            text=config.title,
            title=config.title,
            xmlUrl=rss_url,
            htmlUrl=config.site_url,
        )

    return etree.tostring(
        opml,
        encoding="utf-8",
        xml_declaration=True,
        pretty_print=True,
    )


def build_index_html(
    feeds: list[dict],
    build_time: datetime,
    base_url: str = "",
) -> str:
    """Build a minimal, responsive HTML index page for GitHub Pages."""
    formatted_time = _to_utc(build_time).strftime("%Y-%m-%d %H:%M UTC")
    cards_html = []
    for entry in feeds:
        cfg: FeedConfig = entry["config"]
        count: int = entry["item_count"]
        rss_rel: str = entry["rss_path"]
        atom_rel: str = entry["atom_path"]
        rss_href = f"{base_url.rstrip('/')}/{rss_rel}" if base_url else rss_rel
        atom_href = f"{base_url.rstrip('/')}/{atom_rel}" if base_url else atom_rel

        cards_html.append(
            f"""      <article class="card">
        <h2>{html_lib.escape(cfg.title)}</h2>
        <p class="desc">{html_lib.escape(cfg.description)}</p>
        <p class="meta">{count} élément{"s" if count > 1 else ""} · <a href="{html_lib.escape(cfg.site_url, quote=True)}" target="_blank" rel="noopener noreferrer">Site officiel</a></p>
        <div class="actions">
          <a class="btn primary" href="{html_lib.escape(rss_href, quote=True)}">RSS 2.0</a>
          <a class="btn" href="{html_lib.escape(atom_href, quote=True)}">Atom 1.0</a>
        </div>
      </article>"""
        )

    opml_href = f"{base_url.rstrip('/')}/feeds.opml" if base_url else "feeds.opml"
    cards_joined = "\n".join(cards_html)

    return f"""<!doctype html>
<html lang="fr">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>BearnCultureRSS — Flux culturels du Béarn</title>
  <style>
    :root {{
      color-scheme: light dark;
      --bg: #f6f7f9;
      --surface: #ffffff;
      --text: #1b1f24;
      --muted: #57606a;
      --border: #d0d7de;
      --accent: #0969da;
      --accent-text: #ffffff;
    }}
    @media (prefers-color-scheme: dark) {{
      :root {{
        --bg: #0d1117;
        --surface: #161b22;
        --text: #e6edf3;
        --muted: #8b949e;
        --border: #30363d;
        --accent: #2f81f7;
        --accent-text: #ffffff;
      }}
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }}
    main {{
      max-width: 780px;
      margin: 0 auto;
      padding: 2rem 1rem 3rem;
    }}
    header {{ margin-bottom: 1.5rem; }}
    h1 {{ margin: 0 0 0.4rem; font-size: 1.75rem; }}
    .subtitle {{ margin: 0; color: var(--muted); }}
    .grid {{
      display: grid;
      gap: 1rem;
      margin: 1.5rem 0;
    }}
    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 1.1rem 1.25rem;
    }}
    .card h2 {{ margin: 0 0 0.35rem; font-size: 1.15rem; }}
    .desc {{ margin: 0 0 0.5rem; color: var(--muted); font-size: 0.95rem; }}
    .meta {{ margin: 0 0 0.85rem; font-size: 0.88rem; color: var(--muted); }}
    .meta a {{ color: var(--accent); text-decoration: none; }}
    .meta a:hover {{ text-decoration: underline; }}
    .actions {{ display: flex; flex-wrap: wrap; gap: 0.5rem; }}
    .btn {{
      display: inline-block;
      padding: 0.4rem 0.85rem;
      border-radius: 6px;
      border: 1px solid var(--border);
      color: var(--text);
      text-decoration: none;
      font-size: 0.9rem;
      font-weight: 500;
    }}
    .btn.primary {{
      background: var(--accent);
      border-color: var(--accent);
      color: var(--accent-text);
    }}
    .btn:hover {{ opacity: 0.9; }}
    footer {{
      margin-top: 2rem;
      padding-top: 1rem;
      border-top: 1px solid var(--border);
      font-size: 0.88rem;
      color: var(--muted);
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      gap: 0.5rem;
    }}
    footer a {{ color: var(--accent); text-decoration: none; }}
    footer a:hover {{ text-decoration: underline; }}
  </style>
</head>
<body>
  <main>
    <header>
      <h1>BearnCultureRSS</h1>
      <p class="subtitle">Flux RSS 2.0 et Atom 1.0 générés automatiquement pour les agendas culturels du Béarn.</p>
    </header>
    <section class="grid">
{cards_joined}
    </section>
    <footer>
      <span>Dernière génération : {formatted_time}</span>
      <a href="{html_lib.escape(opml_href, quote=True)}">Tout importer (feeds.opml)</a>
    </footer>
  </main>
</body>
</html>
"""

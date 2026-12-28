from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

from src.feed_builder import build_atom, build_index_html, build_opml, build_rss
from src.http_client import AntiBotBlockedError, HttpClient
from src.scrapers import SCRAPERS


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate RSS 2.0, Atom 1.0, OPML, and HTML index for BearnCultureRSS."
    )
    parser.add_argument(
        "--output",
        default="_site",
        help="Output directory for generated static files (default: _site).",
    )
    parser.add_argument(
        "--base-url",
        default="",
        help="Public base URL used for self links and OPML (e.g. https://user.github.io/BearnCultureRSS).",
    )
    parser.add_argument(
        "--site",
        action="append",
        dest="sites",
        help="Generate only the specified site slug (repeatable).",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit with non-zero status if any scraper fails.",
    )
    return parser.parse_args(argv)


def _join_url(base_url: str, rel_path: str) -> str:
    base = base_url.rstrip("/")
    rel = rel_path.lstrip("/")
    return f"{base}/{rel}" if base else rel


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    output_dir = Path(args.output)
    feeds_dir = output_dir / "feeds"
    feeds_dir.mkdir(parents=True, exist_ok=True)

    selected_slugs = args.sites or list(SCRAPERS.keys())
    unknown = [slug for slug in selected_slugs if slug not in SCRAPERS]
    if unknown:
        print(
            f"Error: unknown site slug(s): {', '.join(unknown)}. "
            f"Available: {', '.join(SCRAPERS.keys())}",
            file=sys.stderr,
        )
        return 2

    build_time = datetime.now(timezone.utc)
    client = HttpClient()

    generated: list[dict] = []
    opml_entries: list[tuple] = []
    errors: list[tuple[str, str]] = []

    for slug in selected_slugs:
        scraper_cls = SCRAPERS[slug]
        scraper = scraper_cls(client)
        cfg = scraper.config
        print(f"[{slug}] Fetching {cfg.site_url} ...")
        try:
            items = scraper.fetch_items()
        except AntiBotBlockedError as exc:
            print(f"[{slug}] BLOCKED: {exc}", file=sys.stderr)
            errors.append((slug, str(exc)))
            continue
        except Exception as exc:
            print(f"[{slug}] ERROR: {exc}", file=sys.stderr)
            errors.append((slug, str(exc)))
            continue

        if not items:
            msg = "No items extracted."
            print(f"[{slug}] WARNING: {msg}", file=sys.stderr)
            errors.append((slug, msg))
            continue

        rss_rel = f"feeds/{cfg.slug}.rss.xml"
        atom_rel = f"feeds/{cfg.slug}.atom.xml"
        rss_url = _join_url(args.base_url, rss_rel)
        atom_url = _join_url(args.base_url, atom_rel)

        (output_dir / rss_rel).write_bytes(
            build_rss(cfg, items, rss_url, build_time)
        )
        (output_dir / atom_rel).write_bytes(
            build_atom(cfg, items, atom_url, build_time)
        )

        with_image = sum(1 for it in items if it.image_url)
        with_date = sum(1 for it in items if (it.published or it.updated) is not None)
        print(
            f"[{slug}] OK: {len(items)} items "
            f"({with_image} with image, {with_date} with date) -> {rss_rel}, {atom_rel}"
        )

        generated.append(
            {
                "config": cfg,
                "item_count": len(items),
                "rss_path": rss_rel,
                "atom_path": atom_rel,
            }
        )
        opml_entries.append((cfg, rss_url))

    if generated:
        (output_dir / "feeds.opml").write_bytes(build_opml(opml_entries))
        (output_dir / "index.html").write_text(
            build_index_html(generated, build_time, args.base_url),
            encoding="utf-8",
        )
        (output_dir / ".nojekyll").write_text("", encoding="utf-8")

    print(
        f"Summary: {len(generated)} feed(s) generated, {len(errors)} error(s) "
        f"in {output_dir}"
    )

    if errors and (args.strict or not generated):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

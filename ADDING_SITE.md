# Ajouter un nouveau site

Ce guide décrit la procédure recommandée pour ajouter une nouvelle source dans `BearnCultureRSS`.

## 1. Vérifier l'accessibilité et les flux existants

Avant d'écrire un scraper, testez la page cible avec des en-têtes réalistes (`User-Agent`, `Accept`, `Accept-Language`) :

```bash
curl -sIL \
  -A "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36" \
  -H "Accept: text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8" \
  -H "Accept-Language: fr-FR,fr;q=0.9" \
  "https://exemple.fr/agenda/"
```

Points à contrôler :
- **Défi anti-bot / Cloudflare / CAPTCHA** (`cf-mitigated: challenge`, HTTP 403/503 avec page de vérification) : **ne pas ajouter de contournement**. Abandonnez le scraping de ce site et cherchez une API publique, un flux RSS/Atom/iCal officiel ou un jeu OpenData.
- **Flux natif ou API déjà présents** : vérifiez les balises `<link rel="alternate" type="application/rss+xml">`, `<link rel="alternate" type="application/atom+xml">`, `wp-json` (WordPress) ou les liens d'export iCal/OpenAgenda.
- **Attention aux faux 406** : certains hébergeurs rejettent `User-Agent: Mozilla/5.0` trop minimaliste ou l'absence d'en-tête `Accept`. `HttpClient` envoie déjà un jeu d'en-têtes complet.

## 2. Inspecter la structure HTML

Identifiez :
1. **La page de liste** : sélecteur des cartes/événements, comment ignorer les éléments masqués ou doublons, lien vers la page détail, éventuelle vignette ou date/catégorie affichée sur la carte.
2. **La page détail** :
   - URL canonique (`<link rel="canonical">` ou `og:url`).
   - Dates (`<script type="application/ld+json">` avec `datePublished`/`dateModified`, ou `<meta property="article:modified_time">`).
   - Image haute résolution (`og:image`, puis repli sur la miniature de la carte).
   - Conteneur du texte principal (`main`, `article`, `[data-elementor-type="single-page"]`, etc.).

## 3. Créer le scraper

Créez `src/scrapers/<slug>.py` en héritant de `BaseScraper` :

```python
from bs4 import BeautifulSoup

from src.models import FeedConfig, FeedItem
from src.scrapers.base import (
    BaseScraper,
    clean_html_fragment,
    extract_jsonld_dates,
    guess_image_mime,
    normalize_url,
    truncate_text,
)


class MonSiteScraper(BaseScraper):
    config = FeedConfig(
        slug="mon-site",
        title="Mon Site — Agenda",
        description="Description courte du flux.",
        site_url="https://exemple.fr/agenda/",
        language="fr",
    )

    def fetch_items(self) -> list[FeedItem]:
        html, final_url = self.client.get_html(self.config.site_url)
        soup = BeautifulSoup(html, "lxml")
        items: list[FeedItem] = []

        # 1. Extraire les liens de la page liste (avec normalize_url + déduplication).
        # 2. Récupérer chaque fiche détail via self.client.get_html(url).
        # 3. Extraire URL canonique, dates (extract_jsonld_dates), image, contenu nettoyé (clean_html_fragment).
        # 4. Construire un FeedItem par événement.
        # 5. Trier les items (plus récents en premier).

        return items
```

Helpers déjà disponibles dans `src/scrapers/base.py` :
- `normalize_url(base_url, href)` : résout les URLs relatives et corrige les chemins cassés de type `//mon-slug/`.
- `parse_iso_datetime(value)` : convertit une date ISO 8601 en `datetime` UTC.
- `extract_jsonld_dates(soup)` : extrait `(datePublished, dateModified)` depuis les scripts `application/ld+json` (y compris `@graph`).
- `guess_image_mime(url)` : déduit le type MIME d'une image.
- `truncate_text(text, max_chars=300)` : génère un résumé propre coupé sur un mot.
- `clean_html_fragment(container, base_url)` : nettoie le HTML (supprime scripts/styles/SVG/attributs inutiles, absolutise les liens et images).

## 4. Enregistrer le scraper

Ajoutez le scraper dans `src/scrapers/__init__.py` :

```python
from src.scrapers.mon_site import MonSiteScraper

SCRAPERS: dict[str, type[BaseScraper]] = {
    EspaceChambaudScraper.config.slug: EspaceChambaudScraper,
    MonSiteScraper.config.slug: MonSiteScraper,
}
```

## 5. Tester et valider en local

```bash
python -m src.main --site mon-site --output _site --base-url "https://exemple.github.io/BearnCultureRSS"
python -m pytest -v
```

Vérifiez systématiquement :
- Le XML généré (`_site/feeds/mon-site.rss.xml` et `.atom.xml`) est valide.
- Aucun élément masqué, doublon ou page de navigation n'apparaît.
- Chaque item possède un titre, un lien canonique absolu, une image valide (si le site en a), un texte complet propre (dates, lieu, tarifs, lien billetterie) et une date.
- La durée totale reste raisonnable (grâce au délai poli de `HttpClient`).

Pensez aussi à mettre à jour le tableau des flux dans `README.md`.

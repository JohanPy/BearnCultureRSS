# BearnCultureRSS

Générateur minimaliste de flux **RSS 2.0**, **Atom 1.0** et **OPML** pour des sites culturels du Béarn qui ne proposent pas de flux dédié (salles de spectacle, mairies, agendas).

Les flux sont générés deux fois par jour via **GitHub Actions** et publiés gratuitement sur **GitHub Pages**, sans polluer l'historique Git avec des commits automatiques.

## Flux disponibles

| Site | Slug | Statut |
| --- | --- | --- |
| [Concerts à Pau et alentours (Béarn & Bigorre)](https://www.zenith-pau.com/project_category/concerts/) | `concerts-pau` | Actif (`feeds/concerts-pau.rss.xml`, `feeds/concerts-pau.atom.xml`) — agrégateur sans clé API : Zénith de Pau, Ampli / La Route du Son (Billère), Espace James Chambaud (Lons), La Gespe (Tarbes / Le Pari / Lourdes) et billetteries OpenAgenda (Fnac Spectacles & Seeticket, rayon 40 km : Le Foirail, Palais Beaumont, Parc des Expositions, Semeac…). |
| [Espace James Chambaud — Saison culturelle](https://www.espace-chambaud.fr/saison-culturelle/) | `espace-chambaud` | Actif (`feeds/espace-chambaud.rss.xml`, `feeds/espace-chambaud.atom.xml`) |
| [Médiathèques Pau-Béarn-Pyrénées — Calendrier](https://mediatheques.agglo-pau.fr/agendas/calendrier) | — | **Bloqué** : protégé par un défi anti-bot Cloudflare (`HTTP 403`, `cf-mitigated: challenge`, page « Un instant, nous vérifions votre connexion \| C3RB »). Aucune tentative de contournement n'est mise en place. Piste alternative : contacter le réseau (`mediatheques@agglo-pau.fr`) pour demander un flux RSS/iCal/OpenData officiel. |

Une fois GitHub Pages activé, la page d'accueil est accessible à l'adresse `https://<utilisateur>.github.io/BearnCultureRSS/`, et tous les flux peuvent être importés d'un coup via `feeds.opml`.

## Activation de GitHub Pages

1. Poussez ce dépôt sur GitHub (public recommandé pour un usage gratuit sans limite de quota).
2. Allez dans **Settings → Pages**.
3. Sous **Build and deployment → Source**, choisissez **GitHub Actions**.
4. Lancez manuellement le workflow **Generate RSS feeds** dans l'onglet **Actions** (ou poussez sur `main`).

Le workflow tourne automatiquement à `06:17` et `18:17` UTC (minute non ronde pour éviter les pics de charge GitHub Actions).

## Utilisation en local

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Générer tous les flux dans _site/
python -m src.main --output _site --base-url "https://<utilisateur>.github.io/BearnCultureRSS"

# Tester un seul site
python -m src.main --site espace-chambaud --output _site

# Mode strict (retourne un code d'erreur si au moins un scraper échoue)
python -m src.main --strict

# Lancer les tests unitaires
python3 -m pytest -v
```

## Architecture

```text
.
├── .github/workflows/generate-feeds.yml   # Build + déploiement GitHub Pages
├── src/
│   ├── models.py                          # Dataclasses FeedConfig et FeedItem
│   ├── http_client.py                     # Session requests, retries, délai poli, détection anti-bot
│   ├── feed_builder.py                    # Génération RSS 2.0, Atom 1.0, OPML et index.html
│   ├── main.py                            # CLI d'orchestration
│   └── scrapers/
│       ├── base.py                        # Classe abstraite BaseScraper + helpers HTML/dates/URL
│       ├── espace_chambaud.py             # Scraper Espace James Chambaud
│       └── __init__.py                    # Registre SCRAPERS
├── tests/test_feed_builder.py             # Tests unitaires
├── ADDING_SITE.md                         # Guide pour ajouter un nouveau site
├── AGENTS.md                              # Contexte technique pour reprendre le projet avec un agent IA
└── requirements.txt
```

## Ajouter un site

Consultez [ADDING_SITE.md](ADDING_SITE.md).

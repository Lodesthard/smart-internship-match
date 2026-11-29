# Smart Internship Match

Système d'aide à la décision pour ma recherche de stage (TP1, Informatique
décisionnelle, ENSIM) : collecter des offres réelles, les structurer, les
comparer à mes compétences, prioriser, puis suivre les résultats.

Tableau de bord : <https://lodesthard.github.io/smart-internship-match/dashboard.html>
(aussi lisible en local en ouvrant `docs/dashboard.html`).

## Chaîne de traitement

| Étape | Script | Où | Sortie |
|---|---|---|---|
| Collecte hebdomadaire (lundi 7h UTC) | `scripts/fetch_offers_adzuna.py` | GitHub Actions | `data/offers/adzuna_offers.json` (commité) |
| Normalisation | `scripts/merge_offer_sources.py` | local | `merged_offers.json` (ignoré par git) |
| Extraction LLM (qwen3:8b via Ollama) | `scripts/extract_offers.py` | local | `structured_offers.json` (ignoré) |
| KPI de correspondance | `scripts/match_offers.py` | local | `docs/data/matches.json` |
| Brouillons de lettre (top 3) | `scripts/draft_cv.py` | local | `output/cv_drafts/` (ignoré) |
| Surveillance | `scripts/monitor.py` | Actions + local | `docs/data/monitoring.json`, `outcomes.json`, `dashboard_data.js` |

France Travail (source prévue par le sujet) a été abandonnée : l'API
« Offres d'emploi v2 » est en accès restreint depuis octobre 2026 et a refusé
les identifiants. Adzuna est une API officielle ; ses conditions imposent de
la citer comme source (« Jobs by Adzuna »).

## Relancer en local

```
python scripts/merge_offer_sources.py
python scripts/extract_offers.py      # ~35 s/offre, les offres déjà vues sont en cache
python scripts/match_offers.py
python scripts/draft_cv.py            # relire chaque brouillon avant usage
python scripts/monitor.py             # contrôles + agrégats du suivi de candidatures
```

Puis ouvrir `docs/dashboard.html`.

## Suivi des candidatures

`data/tracker/applications.csv` (local, ignoré par git) — une ligne par
candidature :

```
offer_id,company,title,date_sent,status,date_response,notes
adzuna_5975735467,3ds,STAGE - Ingénieur informatique ...,2026-11-25,envoyée,,
```

`status` ∈ `envoyée`, `relancée`, `entretien`, `refus`, `offre`. Dates au
format `AAAA-MM-JJ`. `monitor.py` n'en publie que des agrégats (nombre,
taux de réponse, relances dues, part ciblée).

Le rapport est rendu séparément, hors du dépôt.

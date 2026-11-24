# Rapport — Smart Internship Match (TP1)

*Informatique décisionnelle, ENSIM — dépôt `Lodesthard/smart-internship-match` (privé).*

## 1. Objectif et décision soutenue

Le système répond à une décision répétée chaque semaine : **à quelles offres
de stage postuler maintenant, et quelle compétence travailler ensuite ?** Il ne
décide pas à ma place (CM1) : il classe, signale ce qui manque et surveille, et
je choisis. L'IA n'intervient qu'à deux endroits où elle apporte quelque chose
(CM5) : structurer le texte libre des offres et proposer un premier jet
d'accroche de lettre. Le suivi des candidatures est un tableau CSV que je tiens
moi-même.

## 2. Acquisition (CM3)

**Source prévue abandonnée.** L'API France Travail « Offres d'emploi v2 » a
refusé les identifiants (`invalid_client`) le 3 novembre ; l'API est en accès
restreint depuis octobre 2026. Plutôt que contourner cette restriction, j'ai
remplacé la source par **Adzuna**, une API officielle et gratuite (clé
`app_id`/`app_key` stockée dans les *Secrets* GitHub, jamais dans le code). Ses
conditions d'utilisation imposent de la citer : le tableau de bord affiche
« Jobs by Adzuna ».

**Collecte automatisée.** `fetch_offers.yml` s'exécute chaque lundi : requête
`stage informatique`, 14 derniers jours, jusqu'à 4 pages de 50, puis filtre
regex sur `stage|stagiaire|internship` dans le titre ou l'extrait. Chaque
collecte est commitée, donc **l'historique git est l'historique des
collectes** : 5 instantanés réels entre le 3 et le 23 novembre (138, 138, 116,
116 et 89 offres).

**Trois limites réelles de la source, mesurées :**

| Constat | Mesure | Conséquence |
|---|---|---|
| Adzuna ne renvoie qu'un **extrait de 500 caractères** | 500 caractères pour 100 % des offres (médiane = max = 500) | l'extrait est surtout la présentation de l'entreprise ; les compétences sont rarement dedans |
| Pas de catégorie « stage » ; catégorie souvent vide | 54/89 offres en catégorie `Unknown` à la dernière collecte | stage repéré par mot-clé, pas par champ structuré |
| La requête ramène des stages hors informatique | 81 % (72/89) à la dernière collecte des titres seulement contiennent un mot-clé informatique | « magasinier », « auditeur interne », « maintenance sous-marins »… doivent être écartés par le score |

Aucune offre n'a de salaire structuré (`salary_min` vide partout) — même
constat que le sujet (≈ 6,5 % de mentions dans le texte).

## 3. Structuration par IA (CM5)

`extract_offers.py` envoie chaque extrait à **qwen3:8b** en local (Ollama,
≈ 30 s par offre). J'ai ajouté deux choses au script fourni :

- un **cache par identifiant** : les collectes se chevauchent (fenêtre de 14
  jours pour un rythme hebdomadaire), une offre déjà extraite n'est pas
  renvoyée au modèle ;
- une **capture d'erreur par offre** : un appel raté est enregistré
  (`extraction_error`) au lieu d'interrompre tout le lot, et devient un KPI de
  santé du pipeline.

**Résultat brut :** sur les 89 offres de la collecte du 23 novembre (≈ 30 s par
offre, 0 appel en erreur) : **9 extraits sur 89 (10 %)** contiennent au moins
une compétence nommée, 22 au moins une mission, 1 une exigence d'expérience,
0 une rémunération. Même ordre de grandeur le 3 novembre : 8 sur 138 (6 %).

Ce n'est pas une panne du modèle : relu à la main, l'extrait ne nomme
effectivement aucune technologie dans la grande majorité des cas. Le modèle
**ne comble pas le vide en inventant**, ce qui est le comportement voulu.

### Erreurs de l'IA relevées en relisant les sorties

J'ai comparé chaque champ extrait au texte source (collecte du 3 novembre,
toutes les offres où le modèle a renvoyé quelque chose) :

1. **Contexte de l'entreprise pris pour des exigences du poste** — offre
   SILEANE « Développement Informatique & Vision Machines Spéciales » : le
   modèle renvoie `robotique`, `vision`, `intelligence artificielle`. Ces mots
   viennent de la phrase qui décrit *ce que fait le groupe* (« conception de
   machines spéciales associant la robotique, la vision et l'intelligence
   artificielle »), pas des missions ni du profil recherché. C'est l'erreur la
   plus gênante : elle crée une « lacune » que le poste n'exige peut-être pas.
2. **Consigne non respectée : reprise du titre** — offre ArianeGroup
   « Ingénieur en Informatique et Data Science » : `required_skills` =
   `Informatique`, `Data Science`, c'est-à-dire les mots du titre, alors que le
   prompt interdit explicitement d'inclure l'intitulé. Ce sont des domaines,
   pas des outils.
3. **Reformulation au lieu de citation** — offre de magasinier : `Microsoft
   Office` alors que le texte dit « Suite Office ». Sens correct, mais ce
   n'est plus vérifiable par une simple recherche dans le texte.

Même relecture sur la collecte du 23 novembre :

4. **Même erreur que la n° 1, une deuxième fois** : offre SFR « SI/Services –
   Développement » → `IA`, `data`, `cloud`, `cybersécurité`, tirés de « des
   expertises de pointe en IA, data, cloud ou encore cybersécurité », phrase
   qui présente l'opérateur. Deux occurrences sur deux collectes : c'est un
   défaut systématique du prompt, pas un accident. **Effet mesuré sur le KPI** :
   deux de ces mots deviennent des compétences « couvertes » (IA, Data / BI)
   et deux des lacunes (« Infrastructure / Cloud », « Cybersécurité ») ; le
   score passe de 0,40 (titre seul) à 0,34, et l'offre sort des cibles. Les
   erreurs ne s'annulent pas : elles déplacent l'offre dans le classement.
5. **Systèmes cités pris pour des compétences** : offre Orange → `GitLab`,
   `Kibana`. Le texte dit que le portail *collecte des droits issus de* GitLab et
   Kibana ; rien n'indique qu'il faille les maîtriser. Kibana apparaît donc à
   tort dans les lacunes.
6. **Correction silencieuse** : offre Safran « INGENIEUR INFORMATIQUE PHYTON » →
   `Python`. Juste sur le fond, mais le modèle a corrigé la coquille au lieu de
   citer le texte. J'ai fait la même correction côté titre (`phyton` dans la
   table) pour que les deux sources de preuve restent cohérentes.

**Correction possible, non appliquée** : préciser dans le prompt « ignore la
présentation de l'entreprise, n'extrais que ce qui est demandé au candidat ».
Je ne l'ai pas fait pour garder le prompt testé du sujet et pouvoir comparer
les deux collectes ; c'est la première amélioration à faire.

Aucune hallucination de chiffre : `compensation_mentioned` et
`experience_required` sont restés `null` partout où le texte ne donnait rien.

## 4. KPI de correspondance (CM2) — la partie conçue

Un KPI est une construction qu'il faut défendre. Les données ont imposé le
premier choix : avec des compétences explicites dans moins d'une offre sur
dix, un score fondé sur `required_skills` seul classerait à 0 l'essentiel du
marché et départagerait le reste sur un ou deux mots.

**Deux sources de preuves :**

1. *compétences explicites* — celles que le LLM a extraites de l'extrait ;
2. *étiquettes de titre* — une table fixe de 15 expressions régulières sur le
   titre (Python, SQL, Data / BI, Développement logiciel, IA, Cybersécurité,
   Infrastructure / Cloud, Systèmes embarqués, Test / Qualité, …). Le titre
   est le seul champ complet de chaque offre et c'est là que l'employeur dit
   ce qu'est le poste. La table est **déterministe et auditable** : pas d'IA à
   cet endroit, on peut expliquer chaque étiquette.

**Normalisation avant comparaison** (la question posée par le sujet) : minuscules
(`casefold`), accents supprimés, ponctuation unifiée, puis table d'alias
(`PowerBI` → `power bi`, `MySQL`/`PostgreSQL` → `sql`, `GitLab` → `git`,
`API`/`RESTful` → `api rest`…). Testé sur le cas du sujet :
`["computer vision", "Computer vision"]` ne compte qu'une fois.

**Formules :**

```
coverage = nb_couvertes / nb_demandées            (0 si rien n'est demandé)
score    = Σ (niveau / 5 des couvertes) / (nb_demandées + 1)
```

- La pondération par le **niveau auto-évalué** fait qu'un Python niveau 4
  compte plus qu'une IA niveau 2 : c'est ce que je peux défendre en entretien.
- Le **+1 au dénominateur** est un a priori de rétrécissement : une offre où
  un seul mot-clé a été détecté et que je couvre plafonne à 0,5 au lieu de 1,0.
  Sans lui, le haut du classement serait occupé par les titres les plus vagues.
- Le seuil **« offre cible » = score ≥ 0,40**, choisi en regardant
  l'histogramme : il isole 8 offres sur 68, un volume
  traitable en une semaine.
- Chaque offre garde sa **base de preuve** (`explicit`, `explicit+title`,
  `title`, `none`) : le tableau de bord montre si un score repose sur le
  texte ou seulement sur le titre.

**Ce que ce KPI sacrifie, assumé :** l'étiquette générique « Informatique »
ne distingue pas un stage de développement d'un stage de support ; elle sert
surtout de filtre (elle sépare un stage informatique d'un stage de
magasinier). Et le score mesure l'adéquation déclarée, pas la probabilité
d'être pris.

**Contrôle de cohérence** (classement imprimé par `match_offers.py`) : en
tête, Safran « Développement et amélioration de projets
informatique & Power BI » (0,56), Safran « Ingénieur informatique Python »
(0,47), MBDA « Exploitation de données de flux supply chain » (0,47) ; en bas, à 0, les stages hors informatique
(magasinier, auditeur interne, maintenance de frégates). Le classement
correspond à ce que je ferais à la main.

**Profil.** `data/profile/my_skills.csv` contient mes compétences avec une
preuve pour chacune ; les preuves ajoutées pointent vers des dépôts publics
vérifiables (les 5 TD). `draft_cv.py` ne peut citer que cette colonne.

## 5. Action : brouillons de lettre (CM5)

`draft_cv.py` rédige l'accroche des 3 meilleures offres (couverture ≥ 30 %),
avec une modification : une même annonce publiée dans plusieurs villes n'est
prise qu'une fois, sinon le top 3 contenait deux fois la même offre Thales.
Les brouillons restent dans `output/cv_drafts/` (ignoré par git — vérifié avec
`git status`).

**Relecture des 3 brouillons (Safran Power BI, Safran Python, MBDA flux
supply chain) : aucun n'est utilisable tel quel.**

| Brouillon | Erreur | Type |
|---|---|---|
| MBDA | « Je suis **diplômé·e** d'un cycle ingénieur » — la preuve dit « élève ingénieur » | invention : étudiant promu diplômé |
| MBDA | « l'analyse de **séries temporelles** » — absente de la preuve « Data / BI » transmise ; le modèle l'a déduite du nom du dépôt `td-time-series` | ajout non fondé |
| Safran Power BI, Safran Python | « me permet de **maîtriser** », « ma **maîtrise** du langage Python » pour des niveaux auto-évalués de 4/5 | surenchère |
| Safran Power BI, Safran Python | « 3 dashboards délivrés » en Power BI, « trois ans d'expériences académiques en Python, dont un projet personnel de scraping » | fidèle à la preuve… mais la preuve est fausse |

La dernière ligne est la plus instructive. Le modèle a fait exactement ce qu'on
lui demandait : il cite la colonne `evidence`. Or les lignes Python, SQL,
Power BI, Git et API REST de `my_skills.csv` sont encore **le modèle d'exemple
du sujet**, jamais remplacé (« Replace with your own real skills »). Mes
dashboards de TD sont en Chart.js, pas en Power BI. Ancrer la génération dans
des preuves ne protège que si les preuves sont vraies : la relecture humaine
reste indispensable, et la vraie correction est en amont, dans le profil,
pas dans le prompt. **À faire avant d'envoyer quoi que ce soit : réécrire ces
5 lignes du profil avec mes vraies preuves, puis relancer `match_offers.py` et
`draft_cv.py`.**

## 6. Tableau de bord (CM1/CM2)

`docs/dashboard.html` (Chart.js, ouvert en local car le dépôt est privé). Trois
blocs, un par catégorie de KPI du sujet ; pour chaque vue : pour qui, quelle
décision, pourquoi cette forme. Deux règles reprises du TD5 : un **tableau de
chiffres exacts** quand la décision porte sur un élément précis (comme
`cost.html`), et un **encodage redondant à la couleur** (✓/✗, ▲/●, comme les
triangles des entrepôts) pour que le sens ne repose jamais sur la couleur
seule.

| Vue | Décision soutenue | Pourquoi cette forme |
|---|---|---|
| Tuiles : offres analysées, offres cibles, meilleur score, compétence à travailler | voir en 5 secondes si la semaine vaut la peine | un chiffre seul se lit mieux qu'un graphique à une barre |
| **Tableau classé des offres** (score, couverture, ✓ couvertes / ✗ manquantes, base de preuve, lien) avec filtres | choisir les offres à traiter | on agit sur une offre précise : il faut son nom, ses manques et le lien, ce qu'aucun graphique ne donne |
| Histogramme des scores, barres « cibles » en couleur | juger si le seuil 0,40 est trop large ou trop strict | une distribution se lit en histogramme ; une seule couleur pour la zone cible, le reste en gris |
| Barres horizontales triées : compétences manquantes | décider quoi apprendre ou prouver | comparaison de quantités entre catégories nominales ; triées, la plus longue est la réponse |
| Barres horizontales : points forts demandés (avec niveau) | quoi mettre en tête du CV | même forme que les lacunes, pour les lire ensemble |
| Tuiles santé : % d'extraits avec compétence nommée, erreurs LLM, % de titres pertinents, rémunération mentionnée | faire confiance au classement ou corriger la collecte | indicateurs de qualité des données, à lire avant le classement |
| Courbe : offres collectées / nouvelles par collecte | voir si la source s'assèche ou stagne | évolution dans le temps, même unité pour les deux séries donc un seul axe |
| Journal des contrôles | savoir ce que la surveillance a détecté | liste chronologique avec statut icône + texte, pas la couleur seule |
| Tuiles résultats : envoyées, taux de réponse, relances dues, part ciblée | relancer, changer de cible, continuer | peu de valeurs, pas de série temporelle encore |

**KPI qui n'est pas « plus de candidatures, plus vite » :** la *part de
candidatures ciblées* (envoyées à des offres de score ≥ 0,40). Elle mesure la
qualité du ciblage ; un taux faible déclenche une alerte même si le volume
augmente.

**Ce que je n'ai volontairement pas fait :** pas de graphique de salaires
(0 offre(s) sur 68 en mentionnent un) et pas de carte des
villes (la localisation ne change pas ma décision à ce stade).

## 7. Surveillance (CM4)

`monitor.py` applique « déclencheur → exécution → contrôle » à la recherche
elle-même. Il tourne dans `fetch_offers.yml` juste après chaque collecte
(contrôles sur le flux, sans donnée personnelle) et en local pour le suivi des
candidatures.

| Contrôle | Règle | Où |
|---|---|---|
| `FEED_SMALL` | moins de 30 offres collectées | Actions |
| `FEED_STALE` | aucune offre nouvelle par rapport à la collecte précédente | Actions |
| `LOW_RELEVANCE` | moins de 60 % de titres avec un mot-clé informatique | Actions |
| `NO_NEW_TARGETS` | aucune *nouvelle* offre de score titre ≥ 0,40 cette semaine | Actions |
| `FOLLOW_UP_DUE` | candidature sans réponse depuis plus de 10 jours | local |
| `OFF_TARGET` | plus de la moitié des candidatures sous le seuil cible | local |

**Exécutions réelles et ce qu'elles ont détecté :**

Les contrôles de flux ont été évalués sur les 6 collectes réelles de
l'historique : les 5 premières rejouées le 24 novembre depuis git (chaque
instantané est l'état exact du flux ce jour-là), la 6ᵉ par le workflow
lui-même sur GitHub Actions (exécution manuelle du 24 novembre, 22h22 UTC).
Les suivantes se feront automatiquement chaque lundi.

| Collecte | Offres | Nouvelles | Titres pertinents | Nouvelles cibles | Résultat |
|---|---|---|---|---|---|
| 03/11 14:10 | 138 | — | 83 % | 22 | OK |
| 03/11 14:11 | 138 | 0 | 83 % | 0 | **FEED_STALE, NO_NEW_TARGETS** |
| 09/11 16:57 | 116 | 70 | 78 % | 16 | OK |
| 16/11 16:35 | 116 | 92 | 85 % | 19 | OK |
| 23/11 18:50 | 89 | 50 | 81 % | 10 | OK |
| 24/11 22:22 (Actions) | 94 | 17 | 80 % | 4 | OK |

**Ce qu'ils ont détecté.** La seule alerte vient du 3 novembre : deux
lancements manuels du workflow à 2 minutes d'écart ont produit deux
instantanés identiques (0 offre nouvelle). Ce n'est pas une panne de la source
mais un doublon de collecte de ma part, et le contrôle l'a vu. Effet de bord
que je garde : avec `FEED_STALE`, une collecte relancée trop tôt est
signalée au lieu d'être comptée comme une semaine normale.

**Ce qu'ils montrent sans alerter.** Le volume baisse (138 → 89 offres en
trois semaines) tout en restant au-dessus du seuil de 30 ; la pertinence reste
stable autour de 80 %. Le passage de 50 offres nouvelles (23/11) à 17 (24/11)
est attendu pour un écart d'un jour, et c'est exactement pourquoi le
workflow est hebdomadaire.

**Suivi des candidatures.** `FOLLOW_UP_DUE` et `OFF_TARGET` tournent en local
sur `data/tracker/applications.csv`, vide à ce jour : 0 candidature envoyée,
donc aucune alerte. Ils ont été testés sur le tableau vide (sortie :
« 0 envoyées, 0 réponses, alertes : aucune »).

## 8. Confidentialité (CM6)

- Dépôt **privé** : mes compétences et les offres que je regarde ne sont pas
  publiques ; le tableau de bord s'ouvre en local (les données lui sont
  fournies par un fichier JS, `fetch()` étant bloqué en `file://`).
- Ignorés par git dès le départ : brouillons de lettre, fichiers
  intermédiaires, **suivi des candidatures** (`data/tracker/`). Seuls des
  agrégats du suivi (`outcomes.json`) sont commités, jamais un nom
  d'entreprise.
- Identifiants Adzuna uniquement dans les *Secrets* GitHub.

## 9. Limites et suite

- L'extrait de 500 caractères est la limite principale : la plupart des
  compétences réellement exigées ne sont pas visibles. Ce n'est pas
  mesurable ici (Adzuna ne fournit jamais le texte complet), mais le TD3 en
  donne l'ordre de grandeur : avec une troncature à 1 500 caractères, Python
  apparaissait dans le texte complet de 8 annonces sur 12 et dans le début
  tronqué d'une seule. À 500 caractères, la perte est au moins aussi forte.
  Différence avec le TD3 : là-bas, le modèle avait « deviné » Python absent du
  texte envoyé ; ici, chaque compétence extraite figure bien dans l'extrait
  (seule une reformulation, « Suite Office » → « Microsoft Office »).
  Récupérer le texte complet supposerait de scraper la page Adzuna, ce que
  ses conditions n'autorisent pas ; je ne l'ai pas fait.
- La table d'étiquettes de titre est faite main : elle rate les intitulés
  atypiques (ex. « IVVQ » ajouté après coup) et doit être revue quand une
  offre pertinente reste à 0.
- Les KPI de résultats sont vides tant que je n'ai pas envoyé de candidature :
  le suivi est en place, les alertes `FOLLOW_UP_DUE` et `OFF_TARGET` se
  déclencheront dès les premières lignes.

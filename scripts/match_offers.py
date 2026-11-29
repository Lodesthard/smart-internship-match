import csv, json, os, re, time, unicodedata

# Paths are resolved from the repo root, so the script works whatever
# directory it is launched from.
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROFILE_PATH = os.path.join(REPO_ROOT, "data", "profile", "my_skills.csv")
STRUCTURED_PATH = os.path.join(REPO_ROOT, "data", "offers", "structured_offers.json")
LOCAL_OUT_PATH = os.path.join(REPO_ROOT, "data", "offers", "matches_all_local.json")
PUBLIC_OUT_PATH = os.path.join(REPO_ROOT, "docs", "data", "matches.json")

# ---------------------------------------------------------------------------
# KPI design -- "how well does this offer fit me?"
#
# Two evidence sources, because the data forced it: Adzuna only returns a
# 500-character snippet per offer, mostly company boilerplate, so on the real
# 2026-11-03 run the LLM extraction (correctly) found no named skill at all
# in 130 of 138 snippets. A KPI built on required_skills alone would score
# 94% of offers 0 and rank the rest on one or two words.
#
#   1. explicit skills -- what the LLM extracted from the snippet (Step 12).
#   2. title tags      -- a small, fixed keyword table applied to the offer
#      title. Deterministic and auditable (no AI): the title is the one field
#      every offer has in full, and it is where the posting says what the job is.
#
# Both are normalized the same way before comparing against the profile:
# case-folded, accents stripped, punctuation unified, then mapped through an
# alias table -- the manual's "Computer vision" vs "computer vision" case,
# plus real variants such as "PowerBI"/"Power BI", "MySQL" -> SQL.
#
#   coverage = |matched| / |required|          (0 when nothing is required)
#   score    = sum(level/5 for matched) / (|required| + PRIOR)
#
# PRIOR = 1 is a shrinkage term: an offer with a single detected requirement
# that I happen to match gets 0.5 at most, not 1.0 -- one keyword is weak
# evidence, and without it the top of the ranking would be the vaguest
# titles. Weighting by self-assessed level makes "matched with level 4"
# count more than "matched with level 2", which is what decides whether I
# can actually defend the skill in an interview.
# ---------------------------------------------------------------------------

PRIOR = 1.0

ALIASES = {
    "powerbi": "power bi",
    "power bi desktop": "power bi",
    "microsoft power bi": "power bi",
    "python3": "python",
    "python 3": "python",
    "mysql": "sql",
    "postgresql": "sql",
    "postgres": "sql",
    "sql server": "sql",
    "pl sql": "sql",
    "t sql": "sql",
    "api": "api rest",
    "apis": "api rest",
    "rest": "api rest",
    "rest api": "api rest",
    "restful": "api rest",
    "api restful": "api rest",
    "apis rest": "api rest",
    "github": "git",
    "gitlab": "git",
    "js": "javascript",
    "typescript": "javascript",
    "html": "javascript",
    "css": "javascript",
    "html css": "javascript",
    "github action": "github actions",
    "ci cd": "github actions",
    "scraping": "web scraping",
    "beautifulsoup": "web scraping",
    "intelligence artificielle": "ia machine learning",
    "ia": "ia machine learning",
    "ai": "ia machine learning",
    "machine learning": "ia machine learning",
    "deep learning": "ia machine learning",
    "ia generative": "ia machine learning",
    "data science": "data bi",
    "business intelligence": "data bi",
    "bi": "data bi",
    "data": "data bi",
    "donnees": "data bi",
    "analyse de donnees": "data bi",
    "cloud": "infrastructure cloud",
    "devops": "infrastructure cloud",
    "reseaux": "infrastructure cloud",
    "reseau": "infrastructure cloud",
    "cybersecurity": "cybersecurite",
    "securite informatique": "cybersecurite",
    # C, C++ and C# stay separate: one "C / C++ / C#" row let my C# evidence
    # cover offers that explicitly require C++ (and drafts then claimed C++).
    "c sharp": "c#",
    "dotnet": "c#",
    "phyton": "python",
    "docker": "conteneurs docker",
    "kubernetes": "conteneurs docker",
    "spring": "java",
    "spring boot": "java",
    "unity 3d": "unity",
    "android": "kotlin",
    "agile": "agile scrum",
    "scrum": "agile scrum",
    "methodes agiles": "agile scrum",
    "english": "anglais",
    "ux": "ihm ux",
    "ui": "ihm ux",
    "ux ui": "ihm ux",
    "ui ux": "ihm ux",
    "ihm": "ihm ux",
}

# Title keyword table: (regex on the normalized title, canonical tag).
# Tags that are also profile skills (Python, SQL...) match directly; domain
# tags (Data / BI, Cybersécurité...) are matched against domain rows in
# my_skills.csv. An unmatched domain tag is a real gap ("I have nothing to
# show in cybersecurity"), which is exactly what top_skill_gaps should say.
TITLE_TAGS = [
    (r"\b(python|phyton)\b", "Python"),   # "PHYTON" is a real title typo in the 2026-11-23 feed
    (r"\bsql\b", "SQL"),
    (r"\bpower ?bi\b", "Power BI"),
    (r"\bjava\b(?! ?script)", "Java"),
    (r"\b(javascript|react|angular|vue ?js|node ?js|typescript)\b", "JavaScript"),
    (r"\bc\+\+", "C++"),
    (r"(\bc#|\.net\b)", "C#"),
    (r"\b(data|donnees|big data|bi|business intelligence|reporting|tableaux? de bord|dashboard)\b", "Data / BI"),
    (r"\b(developpe(ur|ment)|software|logiciel(le)?s?|full ?stack|back ?end|front ?end|web|applicati(f|on|ons))\b", "Développement logiciel"),
    (r"\b(ia|ai|intelligence artificielle|artificial intelligence|machine learning|deep learning|llm|ia generative|vision)\b", "IA / Machine learning"),
    (r"\b(cyber|cybersecurite|securite informatique|soc|pentest)\b", "Cybersécurité"),
    (r"\b(reseaux?|cloud|devops|infrastructures?|systemes? et reseaux|admin(istrateur)? systemes?|sysadmin)\b", "Infrastructure / Cloud"),
    (r"\b(embarque(e|s)?|firmware|fpga|electronique|robotique)\b", "Systèmes embarqués"),
    (r"\b(tests?|testeur|ivvq|qa|recette|validation)\b", "Test / Qualité logiciel"),
    (r"\b(ci ?cd|integration continue)\b", "GitHub Actions"),   # CI/CD -> the profile row holding that evidence
    (r"\b(docker|kubernetes|conteneurisation|conteneurs?)\b", "Conteneurs (Docker)"),
    (r"\b(ingenierie|ingenieur) (des )?systemes?\b", "Ingénierie système"),
    # CV-driven rows (IHM track, VR project, Android app, team projects):
    (r"\b(ux|ui|ihm|interfaces? (utilisateurs?|homme machine)|ergonomie|design d.information)\b", "IHM / UX"),
    (r"\b(realite virtuelle|realite augmentee|vr|xr|unity)\b", "Unity"),
    (r"\b(android|kotlin|mobile)\b", "Kotlin"),
    (r"\b(scrum|agile)\b", "Agile / Scrum"),
    (r"\b(informatiques?|it|si|systemes? d.information|numeriques?|digital(e|es)?|digitalisation)\b", "Informatique"),
]

def normalize(skill):
    s = unicodedata.normalize("NFKD", str(skill)).encode("ascii", "ignore").decode("ascii")
    s = s.casefold().strip()
    s = re.sub(r"[\-_/.,;:()']+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return ALIASES.get(s, s)

def title_tags(title):
    # Same accent/case folding as normalize(), but no alias lookup: aliases map
    # a whole skill string, while a title is free text searched with regexes.
    t = unicodedata.normalize("NFKD", str(title or "")).encode("ascii", "ignore").decode("ascii").casefold()
    t = re.sub(r"[\-_/,;:()']+", " ", t)
    return [tag for pattern, tag in TITLE_TAGS if re.search(pattern, t)]

def load_profile(path=PROFILE_PATH):
    profile = {}
    with open(path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            profile[row["skill"]] = {"level": int(row["level"]), "evidence": row["evidence"]}
    return profile

def score_offer(profile, required_skills, title=""):
    by_norm = {normalize(name): name for name in profile}
    # Gaps are shown under one canonical spelling (the title-table tag when
    # there is one), so "cybersécurité" from the LLM and "Cybersécurité" from a
    # title are counted as the same gap in top_skill_gaps.
    canonical = {normalize(tag): tag for _, tag in TITLE_TAGS}

    # required: canonical (normalized) key -> display name; explicit skills
    # first so their original spelling wins, then title tags not already there.
    required = {}
    explicit_keys, title_keys = set(), set()
    for s in required_skills or []:
        if not isinstance(s, str) or not s.strip():
            continue
        k = normalize(s)
        explicit_keys.add(k)
        required.setdefault(k, by_norm.get(k, s.strip()))
    for tag in title_tags(title):
        k = normalize(tag)
        title_keys.add(k)
        required.setdefault(k, by_norm.get(k, tag))

    matched, gaps, weighted = [], [], 0.0
    for k, display in required.items():
        if k in by_norm:
            name = by_norm[k]          # profile's own spelling, so draft_cv finds the evidence
            matched.append(name)
            weighted += profile[name]["level"] / 5
        else:
            gaps.append(canonical.get(k, display))

    n = len(required)
    if explicit_keys:
        basis = "explicit+title" if title_keys - explicit_keys else "explicit"
    elif title_keys:
        basis = "title"
    else:
        basis = "none"
    return {
        "score": round(weighted / (n + PRIOR), 4) if n else 0.0,
        "coverage": round(len(matched) / n, 4) if n else 0.0,
        "matched": matched,
        "gaps": gaps,
        "n_required": n,
        "n_explicit_skills": len(explicit_keys),
        "evidence_basis": basis,
    }

def build_output(results, profile):
    gap_counts = {}
    matched_counts = {}
    for r in results:
        for g in r["gaps"]:
            gap_counts[g] = gap_counts.get(g, 0) + 1
        for s in r["matched"]:
            matched_counts[s] = matched_counts.get(s, 0) + 1
    top_gaps = sorted(gap_counts.items(), key=lambda kv: kv[1], reverse=True)[:10]
    top_matched = sorted(matched_counts.items(), key=lambda kv: kv[1], reverse=True)[:10]
    n_with_comp = sum(1 for r in results if r.get("compensation_mentioned"))
    return {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "kpi": {"score": "sum(level/5 for matched) / (n_required + 1)",
                "coverage": "n_matched / n_required", "prior": PRIOR},
        "n_offers": len(results),
        "offers": results,
        "top_skill_gaps": [{"skill": s, "count": c} for s, c in top_gaps],
        # top_matched_skills mirrors top_skill_gaps but for what you're already
        # strong in -- ranked by how often it's actually asked for across your real
        # offers, with your own self-assessed level attached so the dashboard can
        # highlight "your most in-demand strength", not just "a skill you have".
        "top_matched_skills": [{"skill": s, "count": c, "level": profile[s]["level"]} for s, c in top_matched],
        # Set expectations, don't hide the gap: real testing (see Step 12's note)
        # found compensation stated explicitly in only ~6.5% of real postings, so
        # this is reported as a count, not built into a chart that would mostly be
        # empty space.
        "n_offers_with_compensation": n_with_comp,
        "n_extraction_errors": sum(1 for r in results if r.get("extraction_error")),
        "n_offers_with_explicit_skills": sum(1 for r in results if r.get("n_explicit_skills")),
        "n_listings": sum(1 + len(r.get("duplicate_ids", [])) for r in results),
        "n_duplicates_collapsed": sum(len(r.get("duplicate_ids", [])) for r in results),
        "attribution": "Jobs by Adzuna (https://www.adzuna.fr)",
    }

def main():
    profile = load_profile()
    with open(STRUCTURED_PATH, encoding="utf-8") as f:
        data = json.load(f)

    results = []
    for offer in data["offers"]:
        m = score_offer(profile, offer["required_skills"], offer.get("title", ""))
        results.append({**offer, **m})

    # Adzuna lists one posting once per city (MBDA's "Exploitation de données
    # de flux" appeared 4 times on 2026-11-23). Counted separately they inflate
    # "offres cibles" and crowd the top of the ranking, so collapse on
    # normalized title + company, keeping every location and id.
    squash = lambda s: re.sub(r"[^bcdfghjklmnpqrstvwxz0-9]+", "", s)

    def title_key(r):
        # normalize() already turned ":" and "()" into spaces. Strip the
        # "Stage :" prefixes and "(Stage)" suffix Adzuna adds inconsistently
        # and the gender markers ("F/H", "H/F/X"), then keep consonants only:
        # some listings arrive with accented letters deleted ("Dveloppement"
        # next to "Développement"), and vowels are where that damage lands.
        t = re.sub(r"^((offre de )?stage\s+)+", "", normalize(r["title"]))
        t = re.sub(r"\b[hfmx]( [hfmx]){1,2}\b", " ", t)
        t = re.sub(r"(\s+stage)+\s*$", "", t.strip())
        return squash(t)

    # Job boards repost employers' offers under their own name: on
    # 2026-11-29, 18 of 98 listings were "Forums Talents Handicap". Such a
    # listing can match any employer; otherwise compare the first word of the
    # company only ("Fnac Darty - Siège", "FNAC DARTY PARTICIPATIONS ET
    # SERVICES" and "Fnac Darty" are one employer; same for "THALES SA").
    AGGREGATORS = {"forums talents handicap", "direct emploi", "france travail"}

    def company_key(r):
        c = normalize(r.get("company") or "")
        return None if c in AGGREGATORS else squash(c.split(" ")[0] if c else "")

    # The THALES SA feed cuts titles at 50 characters and appends
    # " H/F (Stage)" ("... Logiciel - IA Conv H/F (Stage)" vs Thales's own
    # "... IA Conversationnelle pour analyse de données - F/H"). Only such a
    # visibly truncated title may match by prefix: a general prefix rule
    # merged "Ingénieur informatique" into "Ingénieur informatique embarqué".
    TRUNCATED = re.compile(r"^.{50} H/F \(Stage\)$")

    def same_title(a, b):
        (ka, ta), (kb, tb) = sorted((a, b), key=lambda x: len(x[0]))
        return ka == kb or (bool(TRUNCATED.match(ta)) and kb.startswith(ka))

    # The listing kept for a group is the one with the most explicit skills,
    # then the best score: a repost whose snippet names skills reveals gaps
    # that a title-only repost hides, so the higher title-only score must not
    # win (Fnac Darty "protection des données": 0.40 on the title alone, 0.20
    # once its snippet's RGPD / AI Act requirements count).
    groups = []
    for r in sorted(results, key=lambda r: (-r["n_explicit_skills"], -r["score"])):
        t, c = (title_key(r), r["title"]), company_key(r)
        for g in groups:
            if same_title(t, g["_title"]) and (c is None or g["_company"] is None or c == g["_company"]):
                g["duplicate_ids"].append(r["id"])
                if r.get("location") and r["location"] not in g["locations"]:
                    g["locations"].append(r["location"])
                if g["_company"] is None and c is not None:
                    # first non-aggregator listing: show the real employer
                    g["_company"], g["company"] = c, r["company"]
                break
        else:
            groups.append({**r, "duplicate_ids": [], "locations": [r["location"]] if r.get("location") else [],
                           "_title": t, "_company": c})
    for g in groups:
        del g["_title"], g["_company"]
    print(f"Collapsed {len(results) - len(groups)} duplicate listings ({len(results)} -> {len(groups)} offers)")
    results = groups

    results.sort(key=lambda r: r["score"], reverse=True)
    for r in results:
        print(f"  {r['score']:.3f}  {r['title']} @ {r['company']}  ({r['source']}, "
              f"coverage {r['coverage']:.0%}, basis {r['evidence_basis']}, gaps: {r['gaps']})")

    # Two outputs, not one: matches_all_local.json (every source, gitignored, for
    # your own eyes only) and docs/data/matches.json (publishable sources only,
    # committed, visible on your public Pages dashboard). With Adzuna as the only
    # source every offer is publishable and the two files are identical -- the
    # split stays so a scraped source added later can never leak by accident.
    os.makedirs(os.path.dirname(LOCAL_OUT_PATH), exist_ok=True)
    with open(LOCAL_OUT_PATH, "w", encoding="utf-8") as f:
        json.dump(build_output(results, profile), f, indent=2, ensure_ascii=False)
    print(f"Wrote {LOCAL_OUT_PATH} ({len(results)} offers) -- gitignored, local only")

    public_results = [r for r in results if r.get("publishable", False)]
    os.makedirs(os.path.dirname(PUBLIC_OUT_PATH), exist_ok=True)
    with open(PUBLIC_OUT_PATH, "w", encoding="utf-8") as f:
        json.dump(build_output(public_results, profile), f, indent=2, ensure_ascii=False)
    print(f"Wrote {PUBLIC_OUT_PATH} ({len(public_results)} of {len(results)} offers -- publishable sources only)")

if __name__ == "__main__":
    main()

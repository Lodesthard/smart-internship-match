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
}

# Title keyword table: (regex on the normalized title, canonical tag).
# Tags that are also profile skills (Python, SQL...) match directly; domain
# tags (Data / BI, Cybersécurité...) are matched against domain rows in
# my_skills.csv. An unmatched domain tag is a real gap ("I have nothing to
# show in cybersecurity"), which is exactly what top_skill_gaps should say.
TITLE_TAGS = [
    (r"\bpython\b", "Python"),
    (r"\bsql\b", "SQL"),
    (r"\bpower ?bi\b", "Power BI"),
    (r"\bjava\b(?! ?script)", "Java"),
    (r"\b(javascript|react|angular|vue ?js|node ?js|typescript)\b", "JavaScript"),
    (r"\b(c\+\+|c#|\.net)", "C / C++ / C#"),
    (r"\b(data|donnees|big data|bi|business intelligence|reporting|tableaux? de bord|dashboard)\b", "Data / BI"),
    (r"\b(developpe(ur|ment)|software|logiciel(le)?s?|full ?stack|back ?end|front ?end|web|applicati(f|on|ons))\b", "Développement logiciel"),
    (r"\b(ia|ai|intelligence artificielle|machine learning|deep learning|llm|ia generative|vision)\b", "IA / Machine learning"),
    (r"\b(cyber|cybersecurite|securite informatique|soc|pentest)\b", "Cybersécurité"),
    (r"\b(reseaux?|cloud|devops|infrastructures?|systemes? et reseaux|admin(istrateur)? systemes?|sysadmin)\b", "Infrastructure / Cloud"),
    (r"\b(embarque(e|s)?|firmware|fpga|electronique|robotique)\b", "Systèmes embarqués"),
    (r"\b(tests?|testeur|ivvq|qa|recette|validation)\b", "Test / Qualité logiciel"),
    (r"\b(ingenierie|ingenieur) (des )?systemes?\b", "Ingénierie système"),
    (r"\b(informatique|it|si|systemes? d.information|numerique|digital(e)?)\b", "Informatique"),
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
            gaps.append(display)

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

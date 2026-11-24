import json, os, re

# Step 11c -- normalize every offer source into one common schema. Adzuna is
# the only source now (France Travail was removed), but downstream scripts
# read merged_offers.json, never a source's raw file, so adding a second
# source later only means adding one more normalize_* function here.

# Paths are resolved from the repo root (this file's parent's parent), so the
# script works whatever directory it is launched from.
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ADZUNA_PATH = os.path.join(REPO_ROOT, "data", "offers", "adzuna_offers.json")
MERGED_PATH = os.path.join(REPO_ROOT, "data", "offers", "merged_offers.json")

APPRENTICESHIP_RE = re.compile(r"\b(alternance|alternant|apprenti|apprentissage)\b", re.IGNORECASE)

def normalize_adzuna(raw_offers):
    # Field names from Adzuna's documented search response: id, title,
    # description (a snippet only), redirect_url, created, company.display_name,
    # location.display_name.
    normalized = []
    for o in raw_offers:
        title = o.get("title") or ""
        description = o.get("description") or ""
        normalized.append({
            "id": f"adzuna_{o['id']}",
            "source": "adzuna",
            "title": title,
            "company": (o.get("company") or {}).get("display_name"),
            "location": (o.get("location") or {}).get("display_name"),
            "description": description,
            "url": o.get("redirect_url"),
            "date_posted": o.get("created"),
            # Adzuna has no apprenticeship or disability-access field, unlike
            # France Travail's alternance/accessibleTH -- apprenticeship is
            # inferred from the text, disability access is simply unknown.
            "is_apprenticeship": bool(APPRENTICESHIP_RE.search(f"{title} {description}")),
            "accessible_disability": False,
            # Official API -- publishable, but Adzuna's terms require crediting
            # it as the source wherever the data is published.
            "publishable": True,
            "attribution": "Jobs by Adzuna (https://www.adzuna.fr)",
        })
    return normalized

def main():
    with open(ADZUNA_PATH, encoding="utf-8") as f:
        adzuna_raw = json.load(f)
    merged = normalize_adzuna(adzuna_raw["offers"])

    # Pages are sorted by date, so a posting published mid-fetch shifts later
    # pages and can return the same offer twice -- dedupe by id.
    merged = list({o["id"]: o for o in merged}.values())
    print(f"Merged {len(merged)} Adzuna offers")

    os.makedirs(os.path.dirname(MERGED_PATH), exist_ok=True)
    with open(MERGED_PATH, "w", encoding="utf-8") as f:
        json.dump({"offers": merged}, f, indent=2, ensure_ascii=False)
    print(f"Wrote {MERGED_PATH} ({len(merged)} offers) -- gitignored, local only")

if __name__ == "__main__":
    main()

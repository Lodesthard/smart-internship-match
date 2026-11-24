import json, os, re, time
import requests

# Adzuna job search API -- an official, documented API (free tier, app_id +
# app_key from developer.adzuna.com), which replaces France Travail as this
# project's offer source. Two real limits worth knowing before Step 12:
# - Adzuna only returns a *snippet* of each description (its own docs say so),
#   not the full posting text, so skill extraction works on less text.
# - Adzuna has no "internship" contract type (contract_type is only
#   permanent/contract), so internships are found by keyword and then
#   filtered on title/snippet text below, not by a categorical field.
#
# Terms: Adzuna's API terms require acknowledging Adzuna as the source
# wherever its vacancy data is published -- the merge step carries an
# "attribution" field so the dashboard can show it.

SEARCH_URL = "https://api.adzuna.com/v1/api/jobs/fr/search/{page}"

# Resolved from the repo root, so a local run from any directory writes to the
# same file the workflow commits.
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTPUT_PATH = os.path.join(REPO_ROOT, "data", "offers", "adzuna_offers.json")

APP_ID = os.environ["ADZUNA_APP_ID"].strip()
APP_KEY = os.environ["ADZUNA_APP_KEY"].strip()

# Edit this to your own search. No "where" is set, so the search is nationwide;
# add "where": "Le Mans" (or any city/region) to restrict it.
SEARCH_PARAMS = {
    "what": "stage informatique",
    "sort_by": "date",           # most recent first
    "max_days_old": 14,          # the workflow runs weekly; 14 days gives overlap
    "results_per_page": 50,
    "content-type": "application/json",
}
MAX_PAGES = 4  # up to 200 raw results per run -- well within the free tier

# Keyword search alone also matches permanent jobs whose snippet merely
# mentions "stage" (e.g. "encadrement de stagiaires"), so keep only offers
# that look like internships in their own title or snippet.
INTERNSHIP_RE = re.compile(r"\b(stage|stagiaire|internship|intern)\b", re.IGNORECASE)

def fetch_page(page, retries=4, backoff=5):
    last_error = None
    for attempt in range(1, retries + 1):
        try:
            resp = requests.get(
                SEARCH_URL.format(page=page),
                params={"app_id": APP_ID, "app_key": APP_KEY, **SEARCH_PARAMS},
                timeout=(10, 30),
            )
            print(f"  page {page} attempt {attempt}/{retries}: HTTP {resp.status_code}")
            # Bad credentials are deterministic: retrying cannot help, so fail
            # fast with a pointer to what to fix.
            if resp.status_code in (401, 403):
                raise RuntimeError(
                    f"Adzuna rejected the credentials (HTTP {resp.status_code}): {resp.text[:300]} -- "
                    "check the ADZUNA_APP_ID / ADZUNA_APP_KEY secrets against developer.adzuna.com."
                )
            resp.raise_for_status()
            return resp.json()
        except requests.exceptions.RequestException as e:
            last_error = e
            print(f"  page {page} attempt {attempt}/{retries} failed: {e}")
            if hasattr(e, "response") and e.response is not None:
                print(f"  response body: {e.response.text[:500]}")
            if attempt < retries:
                time.sleep(backoff * attempt)
    raise RuntimeError(f"Could not fetch Adzuna page {page} after {retries} attempts") from last_error

def main():
    print(f"Searching Adzuna (fr) for '{SEARCH_PARAMS['what']}'...")
    results = []
    for page in range(1, MAX_PAGES + 1):
        data = fetch_page(page)
        batch = data.get("results", [])
        results.extend(batch)
        print(f"  page {page}: {len(batch)} results (total available: {data.get('count')})")
        if len(batch) < SEARCH_PARAMS["results_per_page"]:
            break
    print(f"Found {len(results)} raw results")

    offers = [r for r in results
              if INTERNSHIP_RE.search(r.get("title", "")) or INTERNSHIP_RE.search(r.get("description", ""))]
    print(f"{len(offers)} of those look like internships (stage/stagiaire in title or snippet)")

    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        json.dump({"fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                   "search_params": SEARCH_PARAMS, "offers": offers}, f, indent=2, ensure_ascii=False)
    print(f"Wrote {OUTPUT_PATH}")
    if offers:
        print("First offer preview:", json.dumps(offers[0], ensure_ascii=False, indent=2)[:800])

if __name__ == "__main__":
    main()

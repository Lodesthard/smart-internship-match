import json, os, time
import requests

# Paths are resolved from the repo root, so the script works whatever
# directory it is launched from.
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MERGED_PATH = os.path.join(REPO_ROOT, "data", "offers", "merged_offers.json")
STRUCTURED_PATH = os.path.join(REPO_ROOT, "data", "offers", "structured_offers.json")

OLLAMA_URL = "http://127.0.0.1:11434/api/generate"
MODEL = "qwen3:8b"

PROMPT_TEMPLATE = """Extract ONLY these things from this job/internship description text
(it may be in French or English).
Return ONLY valid JSON with keys:
- required_skills: array of concrete named tools/technologies/hard skills mentioned (e.g. "Python", "Power BI") -- do not include generic soft skills or the job title
- responsibilities: array of the actual tasks/missions described
- experience_required: a short string quoting the explicit experience requirement stated in the text (e.g. "2 years", "no experience required", "Bac+5", "enrolled in a Master's program"), or null if the text does not explicitly state one. Do NOT infer this from the job title, from words like "Senior"/"Lead" in the title, or from general seniority tone -- only from an actual requirement sentence in the text.
- compensation_mentioned: a short verbatim quote of any salary/compensation/gratification FIGURE explicitly stated in the text (e.g. "75-90k EUR package", "600 euros/mois"), or null if no concrete number is stated anywhere in the text. Read the ENTIRE text, including the end, before concluding there is none.

Do not extract title, company, or location -- those come from elsewhere and are not in this text.
No explanation, just the JSON object.

TEXT:
{text}
"""

def call_ollama(prompt, retries=3, backoff=5):
    last_error = None
    for attempt in range(1, retries + 1):
        try:
            resp = requests.post(
                OLLAMA_URL,
                proxies={"http": None, "https": None},
                json={"model": MODEL, "prompt": prompt, "format": "json", "stream": False},
                timeout=(10, 120),
            )
            resp.raise_for_status()
            return json.loads(resp.json()["response"])
        except Exception as e:
            last_error = e
            print(f"  Ollama call attempt {attempt}/{retries} failed: {e}")
            if attempt < retries:
                time.sleep(backoff)
    raise RuntimeError(f"Ollama unreachable or model not available after {retries} attempts") from last_error

def main():
    # Reads the merged, common-schema file (Step 11c), not raw_offers.json directly
    # -- this script no longer needs to know which source an offer came from, since
    # merge_offer_sources.py already normalized every source to the same field names.
    with open(MERGED_PATH, encoding="utf-8") as f:
        merged = json.load(f)

    # Cache: the weekly fetch keeps a 14-day window, so consecutive snapshots
    # overlap. An offer already extracted from the same description text is
    # reused instead of paying another ~20-30s Ollama call for an identical answer.
    cache = {}
    if os.path.exists(STRUCTURED_PATH):
        with open(STRUCTURED_PATH, encoding="utf-8") as f:
            for o in json.load(f).get("offers", []):
                if not o.get("extraction_error"):
                    cache[o["id"]] = o

    structured = []
    n_cached = n_errors = 0
    for i, offer in enumerate(merged["offers"], 1):
        description = offer.get("description", "")
        cached = cache.get(offer["id"])
        error = None
        if cached and cached.get("description_chars", len(description)) == len(description):
            extracted = cached
            n_cached += 1
            print(f"[{i}/{len(merged['offers'])}] cached   {offer['id']}: {offer['title']}")
        else:
            print(f"[{i}/{len(merged['offers'])}] extract  {offer['id']} ({offer['source']}): {offer['title']}...")
            try:
                extracted = call_ollama(PROMPT_TEMPLATE.format(text=description))
                if not isinstance(extracted, dict):
                    raise ValueError(f"model returned {type(extracted).__name__}, not a JSON object")
            except Exception as e:
                # One bad offer must not throw away the whole run: record the
                # failure so it shows up as a pipeline-health KPI instead.
                error = str(e)[:200]
                extracted = {}
                n_errors += 1
                print(f"    extraction failed: {error}")
        structured.append({
            "id": offer["id"],
            "source": offer["source"],
            "title": offer["title"],
            "company": offer.get("company"),
            "location": offer.get("location"),
            "url": offer.get("url"),
            "date_posted": offer.get("date_posted"),
            "attribution": offer.get("attribution"),
            "is_apprenticeship": offer.get("is_apprenticeship", False),
            "accessible_disability": offer.get("accessible_disability", False),
            "publishable": offer.get("publishable", False),
            "description_chars": len(description),
            "required_skills": extracted.get("required_skills") or [],
            "responsibilities": extracted.get("responsibilities") or [],
            "experience_required": extracted.get("experience_required"),
            "compensation_mentioned": extracted.get("compensation_mentioned"),
            "extraction_error": error,
        })

    os.makedirs(os.path.dirname(STRUCTURED_PATH), exist_ok=True)
    with open(STRUCTURED_PATH, "w", encoding="utf-8") as f:
        json.dump({"generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                   "model": MODEL, "n_cached": n_cached, "n_errors": n_errors,
                   "offers": structured}, f, indent=2, ensure_ascii=False)
    print(f"Wrote {STRUCTURED_PATH} ({len(structured)} offers, {n_cached} from cache, "
          f"{n_errors} extraction errors) -- gitignored, local only")

if __name__ == "__main__":
    main()
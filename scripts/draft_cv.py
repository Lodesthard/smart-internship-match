import csv, json, os, time
import requests

# Paths are resolved from the repo root, so the script works whatever
# directory it is launched from.
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROFILE_PATH = os.path.join(REPO_ROOT, "data", "profile", "my_skills.csv")
MATCHES_PATH = os.path.join(REPO_ROOT, "data", "offers", "matches_all_local.json")
DRAFTS_DIR = os.path.join(REPO_ROOT, "output", "cv_drafts")

OLLAMA_URL = "http://127.0.0.1:11434/api/generate"
MODEL = "qwen3:8b"
TOP_N = 3
MIN_COVERAGE = 0.3

PROMPT_TEMPLATE = """Tu es un(e) assistant(e) de redaction. Redige UNIQUEMENT le paragraphe
d'accroche (3-4 phrases) d'une lettre de motivation en francais, pour l'offre suivante, en
mettant en avant UNIQUEMENT les competences du candidat qui correspondent reellement a l'offre
(n'invente aucune competence ou experience non listee ci-dessous).

Offre: {title} chez {company}
Missions: {responsibilities}
Competences requises correspondantes chez le candidat: {matched_skills}
Preuves concretes du candidat: {evidence}

Ne pas halluciner d'experience professionnelle non mentionnee. Style: direct, concret, pas de
formules creuses.
"""

def load_profile(path=PROFILE_PATH):
    profile = {}
    with open(path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            profile[row["skill"]] = row["evidence"]
    return profile

def call_ollama(prompt, retries=3, backoff=5):
    last_error = None
    for attempt in range(1, retries + 1):
        try:
            resp = requests.post(
                OLLAMA_URL,
                proxies={"http": None, "https": None},
                json={"model": MODEL, "prompt": prompt, "stream": False},
                timeout=(10, 300),
            )
            resp.raise_for_status()
            return resp.json()["response"].strip()
        except Exception as e:
            last_error = e
            print(f"  Ollama call attempt {attempt}/{retries} failed: {e}")
            if attempt < retries:
                time.sleep(backoff)
    raise RuntimeError(f"Ollama unreachable after {retries} attempts") from last_error

def main():
    profile = load_profile()
    # Reads matches_all_local.json (every source), not docs/data/matches.json --
    # drafting a private cover letter is personal use; only publishing a listing
    # is restricted, and that is enforced upstream in match_offers.py.
    with open(MATCHES_PATH, encoding="utf-8") as f:
        data = json.load(f)

    # The same posting is often listed once per city (identical title and
    # company); keep the first so the top 3 are 3 different offers.
    seen, candidates = set(), []
    for o in data["offers"]:
        key = (o["title"].strip().lower(), (o.get("company") or "").strip().lower())
        if o["coverage"] >= MIN_COVERAGE and key not in seen:
            seen.add(key)
            candidates.append(o)
    candidates = candidates[:TOP_N]
    print(f"Drafting opening paragraphs for {len(candidates)} of {data['n_offers']} offers "
          f"(coverage >= {MIN_COVERAGE:.0%}, top {TOP_N})")

    os.makedirs(DRAFTS_DIR, exist_ok=True)
    for offer in candidates:
        evidence = {s: profile[s] for s in offer["matched"] if s in profile}
        prompt = PROMPT_TEMPLATE.format(
            title=offer["title"], company=offer["company"] or "cette entreprise",
            responsibilities=", ".join(offer["responsibilities"]) or "non precisees dans l'extrait",
            matched_skills=", ".join(offer["matched"]),
            evidence=json.dumps(evidence, ensure_ascii=False),
        )
        print(f"  Drafting for: {offer['title']} @ {offer['company']}...")
        paragraph = call_ollama(prompt)
        out_path = os.path.join(DRAFTS_DIR, f"offer_{offer['id']}.txt")
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(f"Offer: {offer['title']} @ {offer['company']}\n"
                    f"Score {offer['score']} / coverage {offer['coverage']} / matched {offer['matched']}\n\n"
                    f"{paragraph}\n")
        print(f"    -> {out_path}")

    print("\nReminder: output/cv_drafts/ is gitignored -- these are personal drafts, "
          "review and edit them yourself, never commit them to the (public) repo.")

if __name__ == "__main__":
    main()

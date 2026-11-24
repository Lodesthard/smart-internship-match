"""Stage 6 -- monitoring: "trigger -> run -> check" applied to my own search.

Two families of checks, split by where their data lives:

1. Feed checks (cloud-safe, run by fetch_offers.yml after every weekly fetch).
   Every committed version of data/offers/adzuna_offers.json in git history is
   one real weekly snapshot. For each one:
     - FEED_SMALL       fewer than MIN_OFFERS internship offers came back
     - FEED_STALE       no offer id that was absent from the previous snapshot
     - LOW_RELEVANCE    under MIN_RELEVANCE of offers have any IT keyword in
                        their title (the "stage informatique" query also
                        matches warehouse or audit internships)
     - NO_NEW_TARGETS   zero *new* offers at or above HIGH_MATCH on the
                        title-only score -- "nothing worth applying to this week"
   Title-only scoring is deliberate: it needs no LLM, so it runs on a GitHub
   runner, and it is the same title table match_offers.py uses.
   Output: docs/data/monitoring.json (no personal data).

2. Outcome checks (local only -- the tracker is personal and gitignored).
   data/tracker/applications.csv is a plain table I fill by hand.
     - FOLLOW_UP_DUE    sent more than FOLLOW_UP_DAYS ago, still no answer
     - OFF_TARGET       share of applications sent to offers below HIGH_MATCH
                        is over half -- applying wide instead of applying well
   Output: docs/data/outcomes.json -- aggregate counts only, never company names.
"""
import csv, json, os, subprocess, sys, time
from datetime import datetime, timezone

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "scripts"))
from match_offers import load_profile, score_offer, title_tags  # noqa: E402

FEED_PATH = "data/offers/adzuna_offers.json"
TRACKER_PATH = os.path.join(REPO_ROOT, "data", "tracker", "applications.csv")
MATCHES_PATH = os.path.join(REPO_ROOT, "docs", "data", "matches.json")
MONITORING_OUT = os.path.join(REPO_ROOT, "docs", "data", "monitoring.json")
OUTCOMES_OUT = os.path.join(REPO_ROOT, "docs", "data", "outcomes.json")

MIN_OFFERS = 30
MIN_RELEVANCE = 0.60
HIGH_MATCH = 0.40
FOLLOW_UP_DAYS = 10
ANSWERED = {"entretien", "refus", "offre", "acceptée"}

def git(*args):
    return subprocess.check_output(["git", *args], cwd=REPO_ROOT).decode("utf-8")

def feed_snapshots():
    """Every committed version of the feed, oldest first, deduplicated by fetched_at."""
    commits = git("log", "--reverse", "--format=%H", "--", FEED_PATH).split()
    seen, snaps = set(), []
    for c in commits:
        try:
            data = json.loads(git("show", f"{c}:{FEED_PATH}"))
        except (subprocess.CalledProcessError, json.JSONDecodeError):
            continue
        if data.get("fetched_at") in seen:
            continue
        seen.add(data.get("fetched_at"))
        snaps.append((c[:7], data))
    return snaps

def feed_checks(profile):
    rows, prev_ids = [], None
    for commit, snap in feed_snapshots():
        offers = snap.get("offers", [])
        ids = {str(o["id"]) for o in offers}
        new_ids = ids - prev_ids if prev_ids is not None else ids
        relevant = [o for o in offers if title_tags(o.get("title"))]
        scored = {str(o["id"]): score_offer(profile, [], o.get("title", ""))["score"] for o in offers}
        new_high = sorted((o for o in offers if str(o["id"]) in new_ids and scored[str(o["id"])] >= HIGH_MATCH),
                          key=lambda o: -scored[str(o["id"])])
        n = len(offers)
        alerts = []
        if n < MIN_OFFERS:
            alerts.append({"code": "FEED_SMALL", "msg": f"{n} offres seulement (< {MIN_OFFERS})"})
        if prev_ids is not None and not new_ids:
            alerts.append({"code": "FEED_STALE", "msg": "aucune offre nouvelle depuis la collecte précédente"})
        if n and len(relevant) / n < MIN_RELEVANCE:
            alerts.append({"code": "LOW_RELEVANCE",
                           "msg": f"{len(relevant)}/{n} titres seulement ({len(relevant)/n:.0%}) contiennent un mot-clé informatique"})
        if not new_high:
            alerts.append({"code": "NO_NEW_TARGETS", "msg": f"aucune nouvelle offre avec un score titre >= {HIGH_MATCH}"})
        rows.append({
            "commit": commit,
            "fetched_at": snap.get("fetched_at"),
            "n_offers": n,
            "n_new": len(new_ids) if prev_ids is not None else None,
            "n_it_relevant": len(relevant),
            "relevance_rate": round(len(relevant) / n, 3) if n else 0,
            "n_new_high_match": len(new_high),
            "new_high_match_titles": [o.get("title") for o in new_high[:5]],
            "alerts": alerts,
        })
        prev_ids = ids
    return rows

def parse_date(s):
    return datetime.strptime(s.strip(), "%Y-%m-%d").replace(tzinfo=timezone.utc) if s and s.strip() else None

def outcome_checks():
    if not os.path.exists(TRACKER_PATH):
        return None
    with open(TRACKER_PATH, encoding="utf-8") as f:
        apps = [r for r in csv.DictReader(f) if (r.get("date_sent") or "").strip()]
    scores = {}
    if os.path.exists(MATCHES_PATH):
        with open(MATCHES_PATH, encoding="utf-8") as f:
            scores = {o["id"]: o["score"] for o in json.load(f)["offers"]}
    now = datetime.now(timezone.utc)
    answered = [a for a in apps if (a.get("status") or "").strip().lower() in ANSWERED]
    overdue = [a for a in apps if a not in answered
               and (now - parse_date(a["date_sent"])).days > FOLLOW_UP_DAYS]
    delays = sorted((parse_date(a["date_response"]) - parse_date(a["date_sent"])).days
                    for a in answered if parse_date(a.get("date_response")))
    with_score = [a for a in apps if a.get("offer_id") in scores]
    on_target = [a for a in with_score if scores[a["offer_id"]] >= HIGH_MATCH]
    alerts = []
    if overdue:
        alerts.append({"code": "FOLLOW_UP_DUE",
                       "msg": f"{len(overdue)} candidature(s) sans réponse depuis plus de {FOLLOW_UP_DAYS} jours : relancer"})
    if with_score and len(on_target) / len(with_score) < 0.5:
        alerts.append({"code": "OFF_TARGET",
                       "msg": f"{len(with_score) - len(on_target)}/{len(with_score)} candidatures sur des offres sous le seuil {HIGH_MATCH}"})
    by_status = {}
    for a in apps:
        s = (a.get("status") or "envoyée").strip().lower()
        by_status[s] = by_status.get(s, 0) + 1
    return {
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "n_sent": len(apps),
        "n_answered": len(answered),
        "response_rate": round(len(answered) / len(apps), 3) if apps else None,
        "median_days_to_response": delays[len(delays) // 2] if delays else None,
        "n_interviews": sum(1 for a in apps if (a.get("status") or "").strip().lower() == "entretien"),
        "n_follow_up_due": len(overdue),
        "targeted_share": round(len(on_target) / len(with_score), 3) if with_score else None,
        "by_status": by_status,
        "alerts": alerts,
    }

def main():
    profile = load_profile()
    rows = feed_checks(profile)
    out = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "thresholds": {"min_offers": MIN_OFFERS, "min_relevance": MIN_RELEVANCE,
                       "high_match": HIGH_MATCH, "follow_up_days": FOLLOW_UP_DAYS},
        "snapshots": rows,
    }
    os.makedirs(os.path.dirname(MONITORING_OUT), exist_ok=True)
    with open(MONITORING_OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2, ensure_ascii=False)
    for r in rows:
        flags = ", ".join(a["code"] for a in r["alerts"]) or "OK"
        print(f"{r['fetched_at']}  {r['n_offers']:4d} offres  nouvelles={r['n_new']}  "
              f"pertinence={r['relevance_rate']:.0%}  nouvelles cibles={r['n_new_high_match']}  -> {flags}")
    print(f"Wrote {MONITORING_OUT} ({len(rows)} snapshots)")

    outcomes = outcome_checks()
    if outcomes is None:
        print(f"{TRACKER_PATH} absent -- outcome checks skipped (normal on a GitHub runner).")
    else:
        with open(OUTCOMES_OUT, "w", encoding="utf-8") as f:
            json.dump(outcomes, f, indent=2, ensure_ascii=False)
        print(f"Outcomes: {outcomes['n_sent']} envoyées, {outcomes['n_answered']} réponses, "
              f"alertes: {[a['code'] for a in outcomes['alerts']] or 'aucune'}")
        print(f"Wrote {OUTCOMES_OUT} (aggregates only)")
    write_dashboard_bundle()

def write_dashboard_bundle():
    # The repo is private (Step 5's privacy choice), so there is no Pages site:
    # the dashboard is opened from disk, where browsers block fetch() on
    # file:// URLs. A <script>-loaded JS file is not blocked, so the three JSON
    # files are also bundled into one, which dashboard.html reads first.
    bundle = {}
    for key, path in (("matches", MATCHES_PATH), ("monitoring", MONITORING_OUT), ("outcomes", OUTCOMES_OUT)):
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                bundle[key] = json.load(f)
    out = os.path.join(REPO_ROOT, "docs", "data", "dashboard_data.js")
    with open(out, "w", encoding="utf-8") as f:
        f.write("window.DASHBOARD_DATA = " + json.dumps(bundle, ensure_ascii=False) + ";\n")
    print(f"Wrote {out}")

if __name__ == "__main__":
    main()

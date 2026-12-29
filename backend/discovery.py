"""Deterministic daily shortlist, with explicit source coverage and no external writes."""
import datetime as dt
import re
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo
from .domain import score
from .security import flagged

IST = ZoneInfo("Asia/Kolkata")
PORTALS = ("Indeed", "Wellfound", "Internshala", "Naukri", "Y Combinator", "Hiretist", "LinkedIn", "Foundit")
ALIASES = {"y combinator": ("y combinator", "workatastartup", "ycombinator"), "hiretist": ("hiretist",)}
def portal_match(value, portal):
    value = str(value).casefold()
    return any(x in value for x in ALIASES.get(portal.casefold(), (portal.casefold(),)))

def day(at=None):
    return (at or dt.datetime.now(dt.timezone.utc)).astimezone(IST)

def due(s, at=None):
    t = day(at)
    return s.get("discovery_enabled") is True and t.hour >= 10 and (s.get("daily_discovery") or {}).get("day") != t.date().isoformat()

def build(s, scan=None, sync="not run", at=None):
    t = day(at)
    eligible = []
    for j in s["jobs"]:
        if j.get("status") != "Discovered" or flagged(j, ("title", "description", "company")):
            continue
        url = urlsplit(j.get("url") or "")
        if url.scheme != "https" or not url.hostname or url.username or url.password:
            continue
        deadline = j.get("deadline") or ""
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", deadline) and deadline < t.date().isoformat():
            continue
        rank = score(j, s["profile"], s.get("feedback", {}))
        if rank["score"] >= 60:
            eligible.append({"job_id": j["id"], "score": rank["score"], "reasons": rank["reasons"]})
    eligible.sort(key=lambda r: (-r["score"], r["job_id"]))
    alerts = [m for m in s["messages"] if m.get("category") == "Job lead" and not flagged(m, ("subject", "body", "from"))]
    sources = []
    for portal in PORTALS:
        matches = [m for m in alerts if portal_match(m.get("from", ""), portal)]
        imported = sum(portal_match(j.get("source", ""), portal) for j in s["jobs"])
        sources.append({"name": portal, "mode": "alert / authorized import only", "imported_records": imported,
                        "alert_ids": [m["id"] for m in matches[:20]], "live_search": False})
    result = {"day": t.date().isoformat(), "generated_at": t.isoformat(), "matches": eligible[:max(1, min(100, int(s["profile"].get("target", 10))) )],
              "total_matches": len(eligible), "coverage": sources, "boards": scan, "google_sync": sync}
    s["daily_discovery"] = result
    return result

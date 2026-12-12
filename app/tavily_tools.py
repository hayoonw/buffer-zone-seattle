"""Tavily search + extract wrappers. Failed calls never fail the request."""
import concurrent.futures as cf, re
from datetime import datetime
from urllib.parse import urlparse
from dotenv import load_dotenv
from tavily import TavilyClient

load_dotenv()
from . import schedule as sched_mod
OFFICIAL = {"soundtransit.org": "Sound Transit", "weather.gov": "National Weather Service",
            "kingcounty.gov": "King County Metro", "seattle.gov": "City of Seattle"}
MAX_CHARS = 3500
ALERTS_PAGE = "https://www.soundtransit.org/ride-with-us/service-alerts"
WX_PAGE = "https://forecast.weather.gov/MapClick.php?lat=47.6062&lon=-122.3321"


def domain(url: str) -> str:
    return urlparse(url).netloc.removeprefix("www.")


def is_official(url: str) -> bool:
    d = domain(url)
    return any(d == o or d.endswith("." + o) for o in OFFICIAL)


EVENT_LABELS = ("Seahawks / Lumen Field", "Kraken / Climate Pledge Arena", "Seattle Center", "T-Mobile Park")
KRAKEN_LIST = "https://climatepledgearena.com/events/category/seattle-kraken"
OFFICIAL.update({"lumenfield.com": "Lumen Field", "seahawks.com": "Seattle Seahawks", "climatepledgearena.com": "Climate Pledge Arena",
                 "nhl.com": "NHL / Seattle Kraken", "seattlecenter.com": "Seattle Center", "mlb.com": "MLB / Mariners"})


def date_patterns(dt) -> re.Pattern:
    mon, day = dt.strftime("%B"), dt.day
    return re.compile(rf"(?:{mon}|{mon[:3]}\.?)\s+0?{day}(?:st|nd|rd|th)?\b|\b0?{dt.month}/0?{day}\b|{dt:%Y-%m-%d}|\b0?{dt.month}-0?{day}-(?:{dt:%y}|{dt:%Y})\b", re.I)


def build_queries(arrive, stations: list[str]) -> list[dict]:
    """Event queries carry the arrive-by DATE (e.g. 'December 13, 2026'); no time_range filter."""
    st = " ".join(stations[:3])
    d = f"{arrive:%B} {arrive.day}, {arrive.year}"
    return [
        dict(label="Sound Transit alerts", query=f"Sound Transit Link light rail service alert closure delay {arrive:%A, %B} {arrive.day}, {arrive.year}",
             topic="general", time_range="month", include_domains=["soundtransit.org"]),
        dict(label="Elevator outages", query=f"elevator out of service station alert {st}",
             topic="general", time_range="month", include_domains=["soundtransit.org"]),
        dict(label="Weather", query="National Weather Service Seattle forecast alert",
             topic="general", include_domains=["weather.gov"]),
        dict(label=EVENT_LABELS[0], query=f"Seahawks Lumen Field {d}", topic="general",
             include_domains=["seahawks.com", "lumenfield.com"]),
        dict(label=EVENT_LABELS[1], query=f"Kraken Climate Pledge Arena {d}", topic="general",
             include_domains=["climatepledgearena.com", "nhl.com"]),
        dict(label=EVENT_LABELS[2], query=f"Seattle Center events {d}", topic="general",
             include_domains=["seattlecenter.com", "climatepledgearena.com"]),
        dict(label=EVENT_LABELS[3], query=f"T-Mobile Park events {d}", topic="general",
             include_domains=["mlb.com"]),
    ]


def _search(client, q):
    kw = {k: v for k, v in q.items() if k != "label"}
    try:
        r = client.search(max_results=6, search_depth="basic", **kw)
        return q["label"], q["query"], r.get("results", []), None
    except Exception as e:  # a failed search must not fail the request
        return q["label"], q["query"], [], str(e)[:120]


def gather(trip: dict, stations: list[str], emit=lambda *a, **k: None) -> dict:
    client = TavilyClient()
    arrive = datetime.fromisoformat(trip["arrive_by"])
    pat = date_patterns(arrive)
    queries = build_queries(arrive, stations)
    emit("searching", queries=[q["query"] for q in queries])
    with cf.ThreadPoolExecutor(len(queries)) as ex:
        results = list(ex.map(lambda q: _search(client, q), queries))

    seen, items, searches = set(), [], []
    for label, query, res, err in results:
        searches.append({"label": label, "query": query, "count": len(res), "error": err})
        for r in res:
            if r["url"] in seen:
                continue
            seen.add(r["url"])
            items.append({"url": r["url"], "title": r.get("title", ""), "text": r.get("content", ""),
                          "published": r.get("published_date"), "official": is_official(r["url"]),
                          "via": label, "extracted": False, "is_event": label in EVENT_LABELS,
                          "date_match": bool(pat.search(r.get("content", "") + " " + r.get("title", "")))})
    emit("searched", searches=searches, total=len(items))

    # Extract: the live alerts page, the weather page, then top official alert pages (max 3 total)
    targets = [ALERTS_PAGE, WX_PAGE]
    keys = [w.lower() for st in stations for w in st.replace("/", " ").split() if len(w) > 3] + ["elevator", "unavailable"]
    alert_pages = [i for i in items if i["official"] and "service-alerts/" in i["url"] and i["url"] not in targets]
    alert_pages.sort(key=lambda i: -sum(k in i["url"].lower() for k in keys))
    for it in alert_pages[: 3 - len(targets)]:
        targets.append(it["url"])
    def ev_score(i):
        u = i["url"]
        return 2 if ("/sport-events/" in u or "/event/" in u) else 1 if "game-day" in u else 0
    ev_pages = sorted([i for i in items if i["is_event"] and i["official"] and i["date_match"]], key=lambda i: -ev_score(i))[:2]
    targets += [i["url"] for i in ev_pages if i["url"] not in targets] + [KRAKEN_LIST]
    emit("reading", urls=targets)
    try:
        ex_res = client.extract(urls=targets, format="text", timeout=30)
        pages = {p["url"]: p["raw_content"] for p in ex_res.get("results", [])}
    except Exception:
        pages = {}
    for u in targets:
        txt = pages.get(u)
        if not txt:
            continue
        hit = next((i for i in items if i["url"] == u), None)
        if hit:
            # event pages often omit the date in their text; keep the dated search snippet with the page text
            lead = (hit["text"] + "\n---\n") if hit["is_event"] else ""
            hit.update(text=(lead + txt)[:MAX_CHARS], extracted=True)
            if hit["is_event"] and pat.search(txt):
                hit["date_match"] = True
        else:
            is_ev = u == KRAKEN_LIST
            items.insert(0, {"url": u, "title": domain(u), "text": txt[:MAX_CHARS], "published": None,
                             "official": is_official(u), "via": "extract", "extracted": True, "is_event": is_ev,
                             "date_match": is_ev and bool(pat.search(txt))})
    # 1 Line timetable page (weekday trips + frequency guide). Parsed in code, not sent to Claude.
    schedule = None
    emit("schedule", url=sched_mod.URL)
    try:
        r = client.extract(urls=[sched_mod.URL], format="markdown", timeout=60)
        if r.get("results"):
            schedule = sched_mod.parse(r["results"][0]["raw_content"])
    except Exception:
        schedule = None
    emit("scheduled", ok=bool(schedule), trips=sum(len(v) for v in (schedule or {"trips": {}})["trips"].values()))
    for i, it in enumerate(items, 1):
        it["id"] = i
        it["text"] = it["text"][:MAX_CHARS]
    return {"items": items, "searches": searches, "read_urls": [u for u in targets if u in pages], "schedule": schedule,
            "events_found": any(i["is_event"] and i["date_match"] and i["official"] for i in items)}

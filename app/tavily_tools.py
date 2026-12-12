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
        dict(label="Sound Transit alerts", category="Construction", query=f"Sound Transit Link light rail service alert closure delay {arrive:%A, %B} {arrive.day}, {arrive.year}",
             topic="general", time_range="month", include_domains=["soundtransit.org"]),
        dict(label="Elevator outages", category="Construction", query=f"elevator out of service station alert {st}",
             topic="general", time_range="month", include_domains=["soundtransit.org"]),
        dict(label="Weather", category="Weather", query="National Weather Service Seattle forecast alert",
             topic="general", include_domains=["weather.gov"]),
        dict(label=EVENT_LABELS[0], category="Event", query=f"Seahawks Lumen Field {d}", topic="general",
             include_domains=["seahawks.com", "lumenfield.com"]),
        dict(label=EVENT_LABELS[1], category="Event", query=f"Kraken Climate Pledge Arena {d}", topic="general",
             include_domains=["climatepledgearena.com", "nhl.com"]),
        dict(label=EVENT_LABELS[2], category="Event", query=f"Seattle Center events {d}", topic="general",
             include_domains=["seattlecenter.com", "climatepledgearena.com"]),
        dict(label=EVENT_LABELS[3], category="Event", query=f"T-Mobile Park events {d}", topic="general",
             include_domains=["mlb.com"]),
    ]


def _search(client, q):
    kw = {k: v for k, v in q.items() if k not in ("label", "category")}  # metadata, not Tavily params
    try:
        r = client.search(max_results=6, search_depth="basic", **kw)
        return q["label"], q["query"], r.get("results", []), None
    except Exception as e:  # a failed search must not fail the request
        return q["label"], q["query"], [], str(e)[:120]


FIXED_NAMES = {ALERTS_PAGE: "Link service alerts", WX_PAGE: "NWS Seattle forecast", KRAKEN_LIST: "Kraken home games",
               sched_mod.URL: "1 Line schedule page", sched_mod.PDF_URL: "1 Line timetable (PDF)"}


def page_name(url: str, title: str = "") -> str:
    if url in FIXED_NAMES:
        return FIXED_NAMES[url]
    t = re.split(r"\s[|\u2013\u2014-]\s", (title or "").strip())[0].strip()
    if not t or t.lower() == domain(url):
        t = url.rstrip("/").rsplit("/", 1)[-1].split("?")[0].replace("-", " ").replace("_", " ").strip().capitalize() or domain(url)
    return t[:48] + ("\u2026" if len(t) > 48 else "")


def _extract_one(client, url, fmt="text", timeout=30):
    try:
        r = client.extract(urls=[url], format=fmt, timeout=timeout)
        res = r.get("results") or []
        return url, (res[0]["raw_content"] if res else None)
    except Exception:
        return url, None


def gather(trip: dict, stations: list[str], emit=lambda *a, **k: None) -> dict:
    """Runs the Tavily steps. Every step emits real `step` events (start / item / done) as it happens."""
    def st(sid, phase, **kw):
        emit("step", id=sid, phase=phase, **kw)

    client = TavilyClient()
    arrive = datetime.fromisoformat(trip["arrive_by"])
    pat = date_patterns(arrive)
    queries = build_queries(arrive, stations)

    # 1. Search: one item per query, appended the moment that query returns
    qcat = {q["query"]: q["category"] for q in queries}
    st("search", "start", by="Tavily Search", label="Searching official sources")
    results = []
    with cf.ThreadPoolExecutor(len(queries)) as ex:
        for fut in cf.as_completed([ex.submit(_search, client, q) for q in queries]):
            label, query, res, err = fut.result()
            results.append((label, query, res, err))
            st("search", "item", item={"kind": "query", "category": qcat[query], "text": query, "count": len(res), "error": err})
    order = {q["query"]: i for i, q in enumerate(queries)}
    results.sort(key=lambda r: order[r[1]])
    seen, items, searches = set(), [], []
    for label, query, res, err in results:
        searches.append({"label": label, "query": query, "count": len(res), "error": err})
        for r in res:
            if r["url"] in seen:
                continue
            seen.add(r["url"])
            items.append({"url": r["url"], "title": r.get("title", ""), "text": r.get("content", ""),
                          "published": r.get("published_date"), "official": is_official(r["url"]),
                          "via": label, "category": qcat[query], "extracted": False, "is_event": label in EVENT_LABELS,
                          "date_match": bool(pat.search(r.get("content", "") + " " + r.get("title", "")))})
    st("search", "done", summary=f"{len(items)} unique results")

    # 2. Extract: live alerts page, weather page, top official alert pages, dated event pages (one call per page)
    targets = [ALERTS_PAGE, WX_PAGE]
    keys = [w.lower() for s_ in stations for w in s_.replace("/", " ").split() if len(w) > 3] + ["elevator", "unavailable"]
    alert_pages = [i for i in items if i["official"] and "service-alerts/" in i["url"] and i["url"] not in targets]
    alert_pages.sort(key=lambda i: -sum(k in i["url"].lower() for k in keys))
    for it in alert_pages[: 3 - len(targets)]:
        targets.append(it["url"])

    def ev_score(i):
        u = i["url"]
        return 2 if ("/sport-events/" in u or "/event/" in u) else 1 if "game-day" in u else 0
    ev_pages = sorted([i for i in items if i["is_event"] and i["official"] and i["date_match"]], key=lambda i: -ev_score(i))[:2]
    targets += [i["url"] for i in ev_pages if i["url"] not in targets] + [KRAKEN_LIST]
    st("extract", "start", by="Tavily Extract", label="Reading full text of official pages")
    titles = {i["url"]: i["title"] for i in items}
    page_cat = {ALERTS_PAGE: "Construction", WX_PAGE: "Weather", KRAKEN_LIST: "Event", **{i["url"]: i["category"] for i in items}}
    pages = {}
    with cf.ThreadPoolExecutor(len(targets)) as ex:
        for fut in cf.as_completed([ex.submit(_extract_one, client, u) for u in targets]):
            u, txt = fut.result()
            if txt:
                pages[u] = txt
            st("extract", "item", item={"kind": "page", "category": page_cat.get(u, "Etc"), "url": u, "domain": domain(u), "name": page_name(u, titles.get(u, "")),
                                        "official": is_official(u), "ok": bool(txt)})
    st("extract", "done", summary=f"read {len(pages)} of {len(targets)} pages")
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

    # 3. Timetable: route page (weekday, all stations + frequency guide) and the official PDF (Sat/Sun, key stops).
    #    Parsed in code and not sent to Claude.
    st("timetable", "start", by="Tavily Extract", label="Reading the 1 Line timetable")
    schedule = None
    with cf.ThreadPoolExecutor(2) as ex:
        f_page = ex.submit(_extract_one, client, sched_mod.URL, "markdown", 60)
        f_pdf = ex.submit(_extract_one, client, sched_mod.PDF_URL, "text", 60)
        for fut in (f_page, f_pdf):
            u, txt = fut.result()
            st("timetable", "item", item={"kind": "page", "category": "Etc", "url": u, "domain": domain(u), "name": page_name(u),
                                          "official": is_official(u), "ok": bool(txt)})
            if fut is f_page and txt:
                schedule = sched_mod.parse(txt)
            if fut is f_pdf and txt:
                pdf = sched_mod.parse_pdf(txt)
                if pdf and schedule is not None:
                    schedule["pdf"] = pdf
                elif pdf:
                    schedule = {"url": sched_mod.URL, "trips": {"southbound": [], "northbound": []},
                                "frequency": {"weekday": [], "weekend": []}, "timetable_day": "unknown", "pdf": pdf}
    day, chosen = sched_mod.pick_table(schedule, arrive)
    if chosen:
        n = sum(len(v) for v in chosen[0].values())
        msg = f"Service day for {arrive:%a, %b} {arrive.day}: {day.capitalize()}. Using the {chosen[2]}; {n} trips parsed."
    elif schedule:
        msg = f"Service day for {arrive:%a, %b} {arrive.day}: {day.capitalize()}. No {day} timetable could be read, so the train time will be an estimate (weekday trips are not used)."
    else:
        msg = "Timetable pages could not be read; the train time will be an estimate."
    st("timetable", "item", item={"kind": "text", "text": msg})
    st("timetable", "done", summary=f"{day} service day")
    for i, it in enumerate(items, 1):
        it["id"] = i
        it["text"] = it["text"][:MAX_CHARS]
    return {"items": items, "searches": searches, "read_urls": list(pages), "schedule": schedule,
            "events_found": any(i["is_event"] and i["date_match"] and i["official"] for i in items)}

import json, os, time
from datetime import datetime
from zoneinfo import ZoneInfo
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel
from . import stations, advise, entities, fixtures, monitor, tavily_tools

app = FastAPI(title="Buffer Zone")
EVIDENCE: dict[str, dict] = {}  # in-memory cache per trip key


class Trip(BaseModel):
    origin: str
    dest: str
    arrive_by: str  # local Seattle datetime, YYYY-MM-DDTHH:MM
    access: list[str] = []


def _trip(t: Trip) -> dict:
    d = t.model_dump()
    now = datetime.now(ZoneInfo("America/Los_Angeles"))
    try:
        arrive = datetime.fromisoformat(t.arrive_by)
    except ValueError:
        raise HTTPException(422, "Arrive by must be a date and time.")
    if arrive < now.replace(tzinfo=None, second=0, microsecond=0):
        raise HTTPException(422, "Arrive by is in the past. Pick a time from now on.")
    d["arrive_by"] = arrive.isoformat(timespec="minutes")
    d["date"] = arrive.strftime("%A, %B %d, %Y")
    d["today"] = now.strftime("%A, %B %d, %Y")
    d["now"] = now.strftime("%H:%M")
    return d


def sse(event: str, **data) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _finish(trip, h, ev, cached_at, emit):
    emit("judging")
    result = advise.judge(trip, ev)
    result["entities"] = entities.merge(result["entities"])
    result = advise.finalize(result, trip, ev.get("schedule"))
    result["entities"] = [e for e in result["entities"] if advise.is_relevant(e)]  # hide non-applicable risks
    result["changes_since_last"] = monitor.diff_and_save(h, result["entities"])
    result["cached_at"] = cached_at
    result["events_recorded_at"] = ev.get("events_recorded_at")
    result["sources"] = [{"id": i["id"], "url": i["url"], "official": i["official"]} for i in ev["items"]]
    return result


def _recorded_events(ev, h, day, emit):
    """Live search found no event info for this date: reuse a recording for the same trip + date, if any."""
    old = fixtures.load_exact(h, day)
    rec = [i for i in (old or {}).get("items", []) if i.get("is_event") and i.get("date_match") and i.get("official")]
    if not rec:
        return
    have = {i["url"] for i in ev["items"]}
    for i in rec:
        if i["url"] not in have:
            ev["items"].append({**i, "id": len(ev["items"]) + 1})
    ev["events_found"] = True
    ev["events_recorded_at"] = old.get("captured_at")
    emit("recorded_events", captured_at=ev["events_recorded_at"])


@app.post("/api/advise")
def advise_route(t: Trip):
    trip = _trip(t)
    h = fixtures.trip_hash(t.origin, t.dest)
    day = trip["arrive_by"][:10]

    def stream():
        events = []
        emit = lambda name, **d: events.append(sse(name, **d))
        try:
            cached_at = None
            if os.getenv("USE_FIXTURES") == "1":
                ev = fixtures.load_fixture(h, day)
                if not ev:
                    yield sse("error", message="No fixture saved yet. Run once live first.")
                    return
                cached_at = ev.get("captured_at")
                emit("cached", captured_at=cached_at)
            else:
                try:
                    ev = tavily_tools.gather(trip, [trip["origin"], trip["dest"]], emit)
                    if not ev["items"]:
                        raise RuntimeError("no results")
                    if not ev["events_found"]:
                        _recorded_events(ev, h, day, emit)
                    fixtures.save_fixture(h, day, ev)
                except Exception:
                    ev = fixtures.load_fixture(h, day)
                    if not ev:
                        yield from events
                        yield sse("error", message="Tavily is unavailable and no cached evidence exists.")
                        return
                    cached_at = ev.get("captured_at")
                    emit("cached", captured_at=cached_at)
            yield from events; events.clear()
            EVIDENCE[(h, day)] = ev
            result = _finish(trip, h, ev, cached_at, emit)
            yield from events
            yield sse("entities", found=len(result["entities"]))
            yield sse("diff", **result["changes_since_last"])
            yield sse("result", **result)
        except Exception as e:
            yield from events
            yield sse("error", message=str(e)[:200])

    return StreamingResponse(stream(), media_type="text/event-stream")


@app.post("/api/rejudge")
def rejudge(t: Trip):
    """Same evidence, new access chips/route. No Tavily calls."""
    trip = _trip(t)
    h = fixtures.trip_hash(t.origin, t.dest)
    ev = EVIDENCE.get((h, trip["arrive_by"][:10])) or fixtures.load_fixture(h, trip["arrive_by"][:10])
    if not ev:
        return {"error": "No evidence yet. Check the trip first."}
    result = advise.judge(trip, ev)
    result["entities"] = entities.merge(result["entities"])
    result = advise.finalize(result, trip, ev.get("schedule"))
    result["entities"] = [e for e in result["entities"] if advise.is_relevant(e)]
    result["changes_since_last"] = {"checked_at": None, "new": [], "resolved": [], "changed": [], "unchanged_count": 0, "first_check": True}
    result["sources"] = [{"id": i["id"], "url": i["url"], "official": i["official"]} for i in ev["items"]]
    return result


@app.get("/api/stations")
def stations_list():
    return stations.NAMES


@app.get("/")
def index():
    return FileResponse(fixtures.ROOT / "static" / "index.html")

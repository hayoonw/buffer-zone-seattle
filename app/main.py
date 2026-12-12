import json, os, queue, threading, time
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


def step(emit, sid, phase, **kw):
    emit("step", id=sid, phase=phase, **kw)


def _finish(trip, h, ev, cached_at, emit):
    """Claude judgment, then our own code (merge, rules, diff). Each is its own streamed step."""
    step(emit, "judge", "start", by="Claude", label="Judging your trip: reading the evidence and estimating minutes")
    result = advise.judge(trip, ev)
    step(emit, "judge", "done")
    raw = len(result["entities"])
    step(emit, "merge", "start", by="Our code", label="Merging duplicate alerts")
    result["entities"] = entities.merge(result["entities"])
    step(emit, "merge", "done", summary=f"merged duplicates {raw} \u2192 {len(result['entities'])}")
    step(emit, "rules", "start", by="Our code", label="Applying buffer rules and choosing your train")
    result = advise.finalize(result, trip, ev.get("schedule"), advise.weather_text(ev))
    result["entities"] = [e for e in result["entities"] if advise.is_relevant(e)]  # hide non-applicable risks
    mins = result["buffer"]["recommended_minutes"]
    step(emit, "rules", "done", summary=f"{mins} min of sourced buffer" if mins else "no sourced buffer")
    step(emit, "diff", "start", by="Our code", label="Comparing with your last check")
    result["changes_since_last"] = monitor.diff_and_save(h, result["entities"])
    c = result["changes_since_last"]
    step(emit, "diff", "done", summary="first check, saved as baseline" if c["first_check"]
         else f"{len(c['new'])} new, {len(c['resolved'])} resolved, {c['unchanged_count']} unchanged")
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
    step(emit, "recorded", "start", by="Our code", label="Live search found no event info for this date")
    step(emit, "recorded", "item", item={"kind": "text", "text": f"Using recorded event data (captured {ev['events_recorded_at']})"})
    step(emit, "recorded", "done")


@app.post("/api/advise")
def advise_route(t: Trip):
    trip = _trip(t)
    h = fixtures.trip_hash(t.origin, t.dest)
    day = trip["arrive_by"][:10]

    def stream():
        q: queue.Queue = queue.Queue()
        emit = lambda name, **d: q.put(sse(name, **d))      # events go out the moment they are emitted

        def recorded(ev, why):
            at = ev.get("captured_at")
            step(emit, "recorded", "start", by="Our code", label=why)
            step(emit, "recorded", "item", item={"kind": "text", "text": f"Using recorded data (captured {at})"})
            step(emit, "recorded", "done")
            return at

        def work():
            try:
                cached_at = None
                if os.getenv("USE_FIXTURES") == "1":
                    ev = fixtures.load_fixture(h, day)
                    if not ev:
                        emit("error", message="No fixture saved yet. Run once live first.")
                        return
                    cached_at = recorded(ev, "Fixture mode: skipping Tavily")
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
                            emit("error", message="Tavily is unavailable and no cached evidence exists.")
                            return
                        cached_at = recorded(ev, "Tavily unavailable")
                EVIDENCE[(h, day)] = ev
                emit("result", **_finish(trip, h, ev, cached_at, emit))
            except Exception as e:
                emit("error", message=str(e)[:200])
            finally:
                q.put(None)

        threading.Thread(target=work, daemon=True).start()
        while (chunk := q.get()) is not None:
            yield chunk

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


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
    result = advise.finalize(result, trip, ev.get("schedule"), advise.weather_text(ev))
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

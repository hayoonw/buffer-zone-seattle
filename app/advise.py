"""Claude reasoning layer: entity extraction, judgment. JSON only."""
import json, os, re
from datetime import datetime, timedelta
from . import schedule as sched_mod, stations as S
import anthropic
from dotenv import load_dotenv

load_dotenv()
MODEL = os.getenv("CLAUDE_MODEL", "claude-sonnet-5-5")

SYSTEM = """You are Buffer Zone, a Seattle transit arrival-risk advisor. You recommend how many extra MINUTES of buffer to add to a Link trip. Use ONLY the numbered evidence provided.
Rules:
- Every entity cites evidence_ids and source_urls copied from the evidence. Never invent route numbers, stations, phone numbers, times or URLs. Never output phone numbers.
- Never say "all clear" or "no issues". If you find no verified disruption that applies to this rider, status is "no_verified_issues", buffer.components is an EMPTY list, and the headline says no verified disruptions were found and to check live alerts. There is NO general cushion and NO padding: minutes exist only for sourced disruptions.
- Compare "In effect" dates and published dates to the trip date and current time. state: active | resolved | planned | unknown. Resolved alerts must never be presented as active.
- applies_to_trip_time: false if the alert is resolved, or planned/ended/starts outside the rider's travel window; otherwise true.
- Stay at line/station level. The rider rides the 1 Line between the stations listed under ROUTE (boarding, passing through, alighting). on_your_route: true only if the alert touches one of those stations or the 1 Line itself.
- EVENT RULE: if an event at Lumen Field, Climate Pledge Arena or T-Mobile Park starts or ends within about 2.5 hours of the rider's ride window (the time between boarding and arriving, ending at the arrive-by time), AND the route passes Stadium, Westlake or Capitol Hill (see ROUTE), add crowding minutes (event_crowding, an estimate; state the reason and use the source URL). Only use events whose evidence mentions the trip date. For an event with no published end time, set end_is_estimated true and estimate the end (football: about 3 hours after kickoff). For event_crowding entities fill event_venue, event_start and event_end as local ISO datetimes (YYYY-MM-DDTHH:MM). Do NOT add event minutes for other venues (e.g. Seattle Center festivals). If the evidence shows no event on the trip date, say so in gaps; do not assume there are none.
- WEATHER RULE: create a weather entity ONLY when the National Weather Service forecast in the evidence (a weather.gov source) shows rain with a chance of at least 60% during the RAIN WINDOW given in the trip message (the rider's walk to the station and boarding, around the Board time). Use the forecast period that covers that window and honour qualifiers such as "mainly before 2pm": rain described as falling outside the window does not count. For that entity use type "weather", key "seattle|weather", on_your_route true, rain_in_window true, rain_probability_pct (the stated chance of precipitation as an integer), forecast_period (for example "Saturday Night"), and source_urls with the weather.gov URL from the evidence. Do NOT put weather in buffer.components: code adds the minutes (about 5 min, or 10 min for Step-free, Luggage/stroller or Low vision riders) and states that it is a forecast, not an observation, and an estimate. If there is no such rain forecast, create NO weather entity and do not mention rain or weather as a cause anywhere (headline, plan, backup, entities).
- Judge per rider: access needs change the minutes.
- ELEVATOR RULE: an elevator_outage adds minutes (about 15-25 min, an estimate) ONLY if (a) the rider needs step-free access (access list contains Step-free) AND (b) the station is the rider's boarding station (From) or alighting station (To) (1 Line trips have no transfer). At an intermediate station the rider only passes through, so it adds exactly 0 minutes. Riders without step-free access get 0 for elevator outages. Set entity.station_role to boarding | alighting | intermediate | n/a, and ALWAYS state the role used in the component reason or entity buffer_reason (e.g. "Boarding station: elevator needed to reach the platform").
- buffer.components: one component per sourced risk that adds minutes, and nothing else. EVERY component MUST have minutes > 0 and set entity_id to the "key" of an entity in your entities list that has source_urls. No evidence, no minutes. Never add an unsourced or "general" component. All minutes are estimates. Plan and backup text must not mention a cushion or padding.
- usual_minutes: your best estimate of the usual Link ride time door-to-door for this From/To pair (always an estimate).
- Always list what was not verified in gaps. Backup steps: mark unsourced ones "(unverified)"; no phone numbers.
- Entity key = "<line_or_station>|<type>", lowercase, canonical: station name WITHOUT the word "station" (e.g. "u district|elevator_outage"), line as "1 line". Use the same key for the same real-world alert on every run.
Return JSON ONLY, no prose, matching exactly:
{"status":"no_verified_issues|caution|avoid","headline":"",
"buffer":{"usual_minutes":0,"frequency_minutes_estimate":10,"usual_is_estimate":true,"confidence":"high|medium|low","components":[{"label":"","minutes":15,"entity_id":"key of a cited entity","reason":""}]},
"entities":[{"key":"","type":"elevator_outage|closure|detour|schedule_change|delay|event_crowding|weather|outage|other","where":"","state":"active|resolved|planned|unknown","in_effect":null,"on_your_route":true,"applies_to_trip_time":true,"station_role":"boarding|alighting|intermediate|n/a","rain_probability_pct":null,"forecast_period":null,"rain_in_window":false,"event_venue":null,"event_start":null,"event_end":null,"end_is_estimated":false,"buffer_reason":"one line: why this adds or does not add minutes, stating the station role","impact_for_rider":"","severity":"high|medium|low","evidence_ids":[1],"source_urls":[],"as_of":null,"confidence":"high|medium|low"}],
"plan":[],"backup":[],"gaps":[]}"""


def _parse(text: str) -> dict:
    return json.loads(text[text.index("{"): text.rindex("}") + 1])


def _evidence_block(items: list[dict]) -> str:
    return "\n\n".join(
        f"[{i['id']}] {i['url']} ({'OFFICIAL' if i['official'] else 'unofficial'}; published {i.get('published') or 'n/a'})\n{i['text']}"
        for i in items)


def route_text(trip: dict) -> str:
    seg = S.segment(trip["origin"], trip["dest"])
    if not seg:
        return "ROUTE: not a single 1 Line trip; say so in gaps."
    a, b, path = seg
    mid = ", ".join(S.NAMES[i] for i in path[1:-1]) or "none"
    return f"ROUTE (1 Line): boarding = {S.NAMES[a]}; passing through = {mid}; alighting = {S.NAMES[b]}."


def rain_window(trip: dict, schedule: dict | None):
    """Walk-to-station and boarding window: 45 min before to 5 min after the latest train with no buffer."""
    p = sched_mod.plan(schedule, trip, 0, 45, None)
    if not p.get("depart_at"):
        return None
    dep = datetime.fromisoformat(p["depart_at"])
    return dep - timedelta(minutes=45), dep + timedelta(minutes=5)


def rain_window_text(trip: dict, evidence: dict) -> str:
    w = rain_window(trip, evidence.get("schedule"))
    if not w:
        return "RAIN WINDOW: unknown (no board time could be computed); do not count rain."
    a, b = w
    return f"RAIN WINDOW (walking to the station and boarding): {a:%-I:%M %p}-{b:%-I:%M %p} on {a:%A, %B} {a.day}, Seattle local time. NWS periods: day = 6 AM-6 PM, night = 6 PM-6 AM; the window is in the {'day' if 6 <= a.hour + 0.5 < 18 else 'night'} period."


def judge(trip: dict, evidence: dict) -> dict:
    client = anthropic.Anthropic()
    user = (f"Trip: from {trip['origin']} to {trip['dest']} (boarding = From, alighting = To). Current Seattle time {trip['now']} on {trip['today']}. "
            f"Arrive-by: {trip['arrive_by']} (Seattle local)\n{route_text(trip)}\n{rain_window_text(trip, evidence)}\n"
            f"Access needs: {', '.join(trip.get('access') or []) or 'none'}\n"
            f"\nEVIDENCE:\n{_evidence_block(evidence['items'])}")
    last = None
    for _ in range(2):  # retry once on bad JSON
        msg = client.messages.create(model=MODEL, max_tokens=16000, thinking={"type": "between_tools"}, system=SYSTEM,
                                     messages=[{"role": "user", "content": user}])
        if msg.stop_reason == "max_tokens":
            last = "response truncated (max_tokens)"
            continue
        try:
            data = _parse("".join(b.text for b in msg.content if b.type == "text"))
            data.setdefault("entities", [])
            return data
        except Exception as e:
            last = e
    raise ValueError(f"Claude returned invalid JSON: {last}")


PHONE = re.compile(r"\(?\b\d{3}\)?[-. ]\d{3}[-. ]\d{4}\b|\b(?:security|text|call)\b.*\b\d{3}[-. ]?\d{4}\b", re.I)


def is_relevant(e: dict) -> bool:
    """Shown to the rider: on their route, not resolved, and applicable to their travel time."""
    return bool(e.get("on_your_route")) and e.get("state") != "resolved" and e.get("applies_to_trip_time", True) is not False


def label(e: dict) -> str:
    return f"{(e.get('where') or e['key'].split('|')[0]).strip()} · {e.get('type','other').replace('_', ' ')}"


CROWD_VENUES = ("lumen field", "climate pledge arena", "t-mobile park")
CROWD_STATIONS = ("Stadium", "Westlake", "Capitol Hill")


def _event_ok(e: dict, trip: dict, usual: int) -> tuple[bool, str]:
    """Event crowding counts only for the three venues, when the route passes Stadium/Westlake/Capitol Hill,
    and when the event starts or ends within 2.5 h of the ride window."""
    venue = (e.get("event_venue") or "").lower()
    if not any(v in venue for v in CROWD_VENUES):
        return False, "Not at Lumen Field, Climate Pledge Arena or T-Mobile Park, so no crowding minutes."
    seg = S.segment(trip["origin"], trip["dest"])
    path = {S.NAMES[i] for i in seg[2]} if seg else set()
    if not path & set(CROWD_STATIONS):
        return False, "Your route does not pass Stadium, Westlake or Capitol Hill, so no crowding minutes."
    try:
        start = datetime.fromisoformat(e["event_start"])
        end = datetime.fromisoformat(e["event_end"]) if e.get("event_end") else start + timedelta(hours=3)
    except (TypeError, ValueError, KeyError):
        return False, "Event start time not confirmed in the evidence, so no crowding minutes."
    arrive = datetime.fromisoformat(trip["arrive_by"])
    w0, w1 = arrive - timedelta(minutes=(usual or 45) + 10), arrive
    pad = timedelta(hours=2.5)
    near = (w0 - pad <= start <= w1 + pad) or (w0 - pad <= end <= w1 + pad)
    if not near:
        return False, f"Event is more than about 2.5 h from your ride window ({start:%-I:%M %p}-{end:%-I:%M %p}), so no crowding minutes."
    est = "end time estimated (about 3 hours after kickoff)" if (e.get("end_is_estimated") or not e.get("event_end")) else "published end time"
    return True, f"estimate; event {start:%-I:%M %p}-{end:%-I:%M %p}, {est}"


RAINWORDS = re.compile(r"\b(rain|rainy|umbrella|wet weather|showers?)\b", re.I)
RAIN_ACCESS = ("step", "luggage", "low vision")


def weather_text(ev: dict) -> str:
    return "\n".join(i["text"] for i in ev.get("items", []) if "weather.gov" in i.get("url", ""))


def _expected_periods(win, trip) -> tuple[str, ...]:
    """NWS period names that cover the middle of the window."""
    mid = win[0] + (win[1] - win[0]) / 2
    today = mid.strftime("%A, %B %d, %Y") == trip.get("today")
    if 6 <= mid.hour < 18:
        return (mid.strftime("%A").lower(),) + (("today", "this afternoon", "this morning") if today else ())
    d = mid if mid.hour >= 18 else mid - timedelta(days=1)
    return (f"{d:%A}".lower() + " night",) + (("tonight", "overnight") if mid.strftime("%A, %B %d, %Y") == trip.get("today") or d.strftime("%A, %B %d, %Y") == trip.get("today") else ())


def _forecast_covers_window(e: dict, trip: dict, win, wtext: str) -> bool:
    """The cited period must cover the window, and 'mainly before/after' qualifiers must not exclude it."""
    period = (e.get("forecast_period") or "").strip().lower()
    def matches(x: str) -> bool:     # "sunday" must not match "sunday night"
        return period == x or (period.startswith(x + " ") and ("night" in x or "night" not in period))
    if win is None or not any(matches(x) for x in _expected_periods(win, trip)):
        return False
    night = "night" in period or period in ("tonight", "overnight")
    m = re.search(rf"{re.escape(e['forecast_period'].strip())}:\s*([^\n]*)", wtext, re.I)
    if not m:
        return True                      # period text not found: nothing to contradict the model with
    para = m.group(1)
    hr = lambda h, ap: (int(h) % 12) + (12 if ap.lower() == "pm" else 0)
    norm = lambda h: h + 24 if night and h < 6 else h
    wa, wb = norm(win[0].hour + win[0].minute / 60), norm(win[1].hour + win[1].minute / 60)
    mb = re.search(r"mainly before (\d{1,2})(?::\d{2})?\s*([ap]m)", para, re.I)
    ma = re.search(r"mainly after (\d{1,2})(?::\d{2})?\s*([ap]m)", para, re.I)
    if mb and wa >= norm(hr(*mb.groups())):
        return False                     # the rain is described as ending before the window starts
    if ma and wb <= norm(hr(*ma.groups())):
        return False                     # the rain is described as starting after the window ends
    return True


def _rain_component(entities: list[dict], trip: dict, win=None, wtext: str = "") -> dict | None:
    """Rain buffer: only from a cited weather.gov forecast of >= 60% in the walk/board window.
    +5 min, or +10 for Step-free, Luggage/stroller or Low vision riders. Always labelled a forecast and an estimate."""
    heavy = any(k in a.lower() for a in trip.get("access") or [] for k in RAIN_ACCESS)
    for e in entities:
        if e.get("type") != "weather" or not is_relevant(e) or e.get("rain_in_window") is not True:
            continue
        try:
            prob = int(e.get("rain_probability_pct"))
        except (TypeError, ValueError):
            continue
        url = next((u for u in e.get("source_urls") or [] if "weather.gov" in u), None)
        if prob < 60 or not url or not _forecast_covers_window(e, trip, win, wtext):
            continue
        mins = 10 if heavy else 5
        period = e.get("forecast_period") or "the trip window"
        text = (f"The National Weather Service forecasts rain at a {prob}% chance for {period}. This is a forecast, not an observation. "
                f"The +{mins} min is an estimate for the extra time to walk to the station and board in rain.")
        e.update(impact_for_rider=text, buffer_reason=text, key=e["key"].lower())
        return {"label": "Rain forecast", "minutes": mins, "entity_id": e["key"], "reason": text, "source_url": url}
    return None


def finalize(result: dict, trip: dict, schedule: dict | None = None, wtext: str = "") -> dict:
    """Enforce the buffer and elevator rules in code; compute totals and leave-by."""
    stepfree = any("step" in a.lower() for a in trip.get("access") or [])
    keys = {e["key"]: e for e in result["entities"]}
    for e in result["entities"]:
        r = S.role(e["key"].split("|")[0], trip["origin"], trip["dest"])
        if r == "off_route":
            e["on_your_route"] = False       # a 1 Line station the rider never touches
        if e.get("type") == "elevator_outage":
            e["station_role"] = r if r in ("boarding", "alighting", "intermediate") else "intermediate"
            if stepfree and e["station_role"] == "intermediate" and is_relevant(e) and e.get("state") != "planned":
                e["warning"] = f"Bail-out warning: the {e.get('where') or e['key'].split('|')[0]} elevator is out, so you could not leave the train there step-free. Stay on until your stop."
    b = result.get("buffer") or {}
    usual = int(b.get("usual_minutes") or 0)
    comps = []
    for c in b.get("components", []):
        mins = max(0, int(round(float(c.get("minutes") or 0))))
        eid = (c.get("entity_id") or "").strip().lower() or None
        ent = keys.get(eid)
        if ent is not None and ent.get("type") == "weather":
            continue  # weather minutes are added below from the entity, by rule
        if mins == 0 or ent is None or not ent.get("source_urls") or not is_relevant(ent):
            continue  # every component needs minutes and a cited, relevant entity (source URL)
        reason = c.get("reason", "")
        if ent.get("type") == "elevator_outage":
            if not stepfree or ent["station_role"] == "intermediate":
                continue  # elevator rule: 0 minutes unless step-free AND boarding/alighting/transfer
            mins = min(max(mins, 15), 25)
            reason = f"[{ent['station_role']} station] {reason}"
            c = {**c, "label": f"{ent.get('where') or ent['key'].split('|')[0]} elevator outage ({ent['station_role']} station)"}
        if ent.get("type") == "event_crowding":
            ok, note = _event_ok(ent, trip, usual)
            if not ok:
                ent["buffer_reason"] = note
                continue
            mins = min(mins, 30)
            reason = f"{reason} ({note}; source: {ent['source_urls'][0]})"
        comps.append({"label": c.get("label") or label(ent), "minutes": mins, "entity_id": eid,
                      "reason": reason, "source_url": ent["source_urls"][0]})
    rain = _rain_component(result["entities"], trip, rain_window(trip, schedule), wtext)
    if rain:
        comps.append(rain)
    # no weather entity survives unless it qualified (never mention rain as a cause otherwise)
    result["entities"] = [e for e in result["entities"] if e.get("type") != "weather" or (rain and e["key"] == rain["entity_id"])]
    if not rain:
        result["plan"] = [x for x in result.get("plan", []) if not RAINWORDS.search(x)]
        result["backup"] = [x for x in result.get("backup", []) if not RAINWORDS.search(x)]
    rec = sum(c["minutes"] for c in comps)
    result["buffer"] = {"recommended_minutes": rec, "usual_minutes": usual, "usual_is_estimate": True,
                        "plan_for_minutes": usual + rec, "confidence": b.get("confidence", "low"),
                        "components": comps, "all_minutes_are_estimates": True}
    result["backup"] = [x for x in result.get("backup", []) if not PHONE.search(x)]
    result["plan"] = [x for x in result.get("plan", []) if not PHONE.search(x)]
    plan = sched_mod.plan(schedule, trip, rec, usual, b.get("frequency_minutes_estimate"))
    result["train"] = plan
    result["why"] = why_sentence(comps, trip)
    return result


def why_sentence(comps: list[dict], trip: dict) -> str:
    day = datetime.fromisoformat(trip["arrive_by"]).strftime("%A, %B %d").replace(" 0", " ")
    if not comps:
        return f"No verified disruptions found for {day}, so no extra buffer is added."
    parts = [f"{c['minutes']} min for {c['label'].rstrip('.')}" for c in comps]
    return f"Adds {sum(c['minutes'] for c in comps)} min: " + "; ".join(parts) + "."

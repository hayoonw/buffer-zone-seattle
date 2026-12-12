"""Sound Transit 1 Line schedule: parse the extracted route page, compute the latest train, or fall back honestly."""
import re
from datetime import datetime, timedelta
from . import stations as S

URL = "https://www.soundtransit.org/ride-with-us/routes-schedules/1-line"
_CELL = re.compile(r"This trip arrives (.+?) at (\d{1,2}):(\d{2}) ([ap])\.m\.")
_SEG = re.compile(r"(\d{1,2}:\d{2} [ap]\.m\.)\s*(?:to|-)\s*(\d{1,2}:\d{2} [ap]\.m\.|last train)\s*-?\s*every (\d+) minutes")


def _mins(h, m, ap):
    return (int(h) % 12 + (12 if ap == "p" else 0)) * 60 + int(m)


def _clock(s):
    m = re.match(r"(\d{1,2}):(\d{2}) ([ap])", s)
    return _mins(*m.groups())


def parse(md: str) -> dict | None:
    """Weekday timetable trips (both directions) + official frequency guide. None if the page isn't usable."""
    tt = {n: i for i, n in enumerate(S.TT_NAMES)}
    trips = {"southbound": [], "northbound": []}
    for line in md.split("\n"):
        cells = _CELL.findall(line)
        if len(cells) < 2:
            continue
        row, prev = {}, None
        for name, h, m, ap in cells:
            i = tt.get(name.strip())
            if i is None:
                continue
            t = _mins(h, m, ap)
            if prev is None and t < 180:
                t += 1440          # service-day trips after midnight
            elif prev is not None and t < prev:
                t += 1440
            prev = t
            row[str(i)] = t
        idx = [int(k) for k in row]
        if len(idx) >= 2:
            trips["southbound" if idx[0] < idx[1] else "northbound"].append(row)
    if not trips["southbound"] and not trips["northbound"]:
        return None
    freq = {"weekday": [], "weekend": []}
    if "### Arrival frequencies" in md:
        sec = md[md.index("### Arrival frequencies"):]
        sec = sec[: sec.index("### [Fares]")] if "### [Fares]" in sec else sec[:3000]
        flat = re.sub(r"\s+", " ", sec.replace("*", ""))
        wk, _, we = flat.partition("Saturday & Sunday")
        for key, part in (("weekday", wk), ("weekend", we)):
            for a, b, n in _SEG.findall(part):
                freq[key].append([_clock(a), 1440 + 120 if b == "last train" else _clock(b), int(n)])
    return {"url": URL, "trips": trips, "frequency": freq}


def _freq_at(sched, daytype, minute):
    best = None
    for a, b, n in (sched or {}).get("frequency", {}).get(daytype, []):
        if a <= minute < b:
            best = n
    return best


def _fmt(dt):
    return dt.isoformat(timespec="minutes")


def plan(sched: dict | None, trip: dict, buffer_min: int, usual_estimate: int, freq_estimate: int | None) -> dict:
    """The train recommendation. Never invents timetable times."""
    arrive = datetime.fromisoformat(trip["arrive_by"])
    day0 = arrive.replace(hour=0, minute=0)
    daytype = "weekday" if arrive.weekday() < 5 else "weekend"
    day_name = arrive.strftime("%A")
    seg = S.segment(trip["origin"], trip["dest"])
    arrive_min = arrive.hour * 60 + arrive.minute
    out = {"source_url": None, "arrive_by": _fmt(arrive), "buffer_minutes": buffer_min, "day_name": day_name}
    if sched:
        out["source_url"] = sched["url"]
    ride_rows = []
    if seg and sched:
        a, b, _ = seg
        key = "southbound" if b > a else "northbound"
        ride_rows = [(r[str(a)], r[str(b)]) for r in sched["trips"][key] if str(a) in r and str(b) in r]
    # frequency: official guide if we have it, else an unverified estimate
    f_official = _freq_at(sched, daytype, arrive_min)
    out["frequency_minutes"] = f_official or freq_estimate
    out["frequency_source"] = "official guide (approximate)" if f_official else "estimate, unverified"

    if daytype == "weekday" and ride_rows:           # real timetable for this date type
        ok = [(d, ar) for d, ar in ride_rows if ar + buffer_min <= arrive_min]
        if ok:
            d, ar = max(ok)
            out.update(mode="timetable", is_estimate=False, ride_minutes=ar - d, ride_label="scheduled",
                       depart_at=_fmt(day0 + timedelta(minutes=d)), arrives_at=_fmt(day0 + timedelta(minutes=ar)))
        else:
            first = min(d for d, _ in ride_rows)
            out.update(mode="too_early", is_estimate=False, first_departure=_fmt(day0 + timedelta(minutes=first)))
        return out

    # No timetable for this date: weekend tables are not retrievable (or the page failed).
    if ride_rows:
        rides = sorted(ar - d for d, ar in ride_rows)
        ride, label = rides[len(rides) // 2], "about (weekday timetable; no timetable for " + day_name + ")"
    else:
        ride, label = usual_estimate, "estimate, unverified"
    dep = arrive - timedelta(minutes=buffer_min + ride)
    out.update(mode="estimate", is_estimate=True, ride_minutes=ride, ride_label=label,
               depart_at=_fmt(dep), arrives_at=_fmt(dep + timedelta(minutes=ride)))
    return out

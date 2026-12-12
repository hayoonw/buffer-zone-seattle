"""Sound Transit 1 Line schedule: parse the extracted route page, compute the latest train, or fall back honestly."""
import re
from datetime import datetime, timedelta
from . import stations as S

URL = "https://www.soundtransit.org/ride-with-us/routes-schedules/1-line"
PDF_URL = "https://www.soundtransit.org/sites/default/files/documents/schedule-link-1-line.pdf"  # Aug 29, 2026 - Mar 26, 2027, Weekday/Saturday/Sunday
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
    return {"url": URL, "trips": trips, "frequency": freq, "timetable_day": _table_day(md, trips)}


def _table_day(md: str, trips: dict) -> str:
    """Which service day does the page's timetable show? Compare its first Beacon Hill trip with the
    published first-trip times per day instead of assuming."""
    bh = S.TT_NAMES.index("Beacon Hill")
    first = min((r[str(bh)] for r in trips["southbound"] if str(bh) in r), default=None)
    for day, key in (("Weekday", "weekday"), ("Saturday", "saturday"), ("Sunday", "sunday")):
        m = re.search(rf"#### {day}\s+\*\*Southbound\*\*\s+First trip \(from Beacon Hill\): (\d{{1,2}}:\d{{2}} [ap]\.m\.)", md)
        if m and first is not None and _clock(m.group(1)) == first:
            return key
    return "unknown"


_DAY = {"Weekdays": "weekday", "Saturdays": "saturday", "Sundays": "sunday"}
_TOK = re.compile(r"\d{1,2}:\d{2} [ap]\.m\.|(?<!\d):(?!\d)")
_SECT = re.compile(r"(Weekdays|Saturdays|Sundays) to (Federal Way|Lynnwood) Key stops only")


def _date(txt):
    return datetime.strptime(f"{txt[0][:3]} {txt[1]} {txt[2]}", "%b %d %Y")


def parse_pdf(txt: str) -> dict | None:
    """Official 1 Line timetable PDF: key stops only, Weekday/Saturday/Sunday, both directions."""
    v = re.search(r"([A-Z][a-z]+)\.? (\d{1,2}), (20\d\d)\s*[–-]\s*([A-Z][a-z]+)\.? (\d{1,2}), (20\d\d)", txt)
    if not v:
        return None
    vf, vt = _date(v.groups()[:3]), _date(v.groups()[3:])
    variants = []
    for i, (disp, tt, al) in enumerate(S._RAW):
        for n in {disp, tt, tt.replace("Univ of", "Univ. of")}:
            variants.append((n, i))
    variants.sort(key=lambda x: -len(x[0]))
    marks = list(_SECT.finditer(txt))
    tables = {"weekday": {"southbound": [], "northbound": []}, "saturday": {"southbound": [], "northbound": []},
              "sunday": {"southbound": [], "northbound": []}}
    for k, m in enumerate(marks):
        body = txt[m.end(): marks[k + 1].start() if k + 1 < len(marks) else len(txt)]
        first_tok = _TOK.search(body)
        head = body[: first_tok.start()] if first_tok else body
        cols = []
        for n, i in variants:                       # station columns in header order
            pos = head.find(n)
            if pos >= 0 and all(abs(pos - q) > 2 for q, _ in cols):
                cols.append((pos, i))
        cols = [i for _, i in sorted(cols)]
        toks = _TOK.findall(body[first_tok.start():]) if first_tok else []
        n = len(cols)
        if n < 2:
            continue
        direction = "southbound" if m.group(2) == "Federal Way" else "northbound"
        for r in range(len(toks) // n):
            row, prev = {}, None
            for col, tok in zip(cols, toks[r * n:(r + 1) * n]):
                if tok == ":":
                    continue
                h, mi, ap = re.match(r"(\d{1,2}):(\d{2}) ([ap])", tok).groups()
                t = _mins(h, mi, ap)
                if (prev is None and t < 180) or (prev is not None and t < prev):
                    t += 1440
                prev = t
                row[str(col)] = t
            if len(row) >= 2:
                tables[_DAY[m.group(1)]][direction].append(row)
    if not any(tables[d][k] for d in tables for k in tables[d]):
        return None
    return {"url": PDF_URL, "valid_from": vf.date().isoformat(), "valid_to": vt.date().isoformat(), "tables": tables}


def _freq_at(sched, daytype, minute):
    best = None
    for a, b, n in (sched or {}).get("frequency", {}).get(daytype, []):
        if a <= minute < b:
            best = n
    return best


def _fmt(dt):
    return dt.isoformat(timespec="minutes")


def pick_table(sched: dict | None, arrive: datetime):
    """The timetable rows for the arrive-by date's service day: (rows_by_direction, source_url, label) or None.
    Weekday trips are never used for a Saturday/Sunday date."""
    day = ("weekday", "weekday", "weekday", "weekday", "weekday", "saturday", "sunday")[arrive.weekday()]
    if not sched:
        return day, None
    if sched.get("timetable_day") == day:
        return day, (sched["trips"], sched["url"], f"{day.capitalize()} timetable (all stations)")
    pdf = sched.get("pdf")
    if pdf and pdf["valid_from"] <= arrive.date().isoformat() <= pdf["valid_to"] and any(pdf["tables"][day].values()):
        return day, (pdf["tables"][day], pdf["url"], f"{day.capitalize()} timetable (official PDF, key stops, valid {pdf['valid_from']} to {pdf['valid_to']})")
    return day, None


def plan(sched: dict | None, trip: dict, buffer_min: int, usual_estimate: int, freq_estimate: int | None) -> dict:
    """The train recommendation. Never invents timetable times."""
    arrive = datetime.fromisoformat(trip["arrive_by"])
    day0 = arrive.replace(hour=0, minute=0)
    day, chosen = pick_table(sched, arrive)
    daytype = "weekday" if day == "weekday" else "weekend"
    day_name = arrive.strftime("%A")
    seg = S.segment(trip["origin"], trip["dest"])
    arrive_min = arrive.hour * 60 + arrive.minute
    out = {"source_url": sched["url"] if sched else None, "arrive_by": _fmt(arrive), "buffer_minutes": buffer_min,
           "day_name": day_name, "service_day": day, "timetable_used": None}
    ride_rows = []
    if seg and chosen:
        a, b, _ = seg
        key = "southbound" if b > a else "northbound"
        ride_rows = [(r[str(a)], r[str(b)]) for r in chosen[0][key] if str(a) in r and str(b) in r]
    f_official = _freq_at(sched, daytype, arrive_min)
    out["frequency_minutes"] = f_official or freq_estimate
    out["frequency_source"] = "official guide (approximate)" if f_official else "estimate, unverified"

    if ride_rows:                                   # a real timetable for this service day
        out["source_url"], out["timetable_used"] = chosen[1], chosen[2]
        ok = [(d, ar) for d, ar in ride_rows if ar + buffer_min <= arrive_min]
        if ok:
            d, ar = max(ok)
            out.update(mode="timetable", is_estimate=False, ride_minutes=ar - d, ride_label="scheduled",
                       depart_at=_fmt(day0 + timedelta(minutes=d)), arrives_at=_fmt(day0 + timedelta(minutes=ar)))
        else:
            first = min(d for d, _ in ride_rows)
            out.update(mode="too_early", is_estimate=False, first_departure=_fmt(day0 + timedelta(minutes=first)))
        return out

    # No timetable for this service day (or these stations are not timepoints in it): honest estimate.
    wk = (sched or {}).get("trips") if (sched or {}).get("timetable_day") == "weekday" else None
    wr = []
    if seg and wk:
        a, b, _ = seg
        wr = [(r[str(a)], r[str(b)]) for r in wk["southbound" if b > a else "northbound"] if str(a) in r and str(b) in r]
    if wr:
        rides = sorted(ar - d for d, ar in wr)
        ride, label = rides[len(rides) // 2], f"about (weekday timetable; no {day_name} timetable for these stations)"
    else:
        ride, label = usual_estimate, "estimate, unverified"
    dep = arrive - timedelta(minutes=buffer_min + ride)
    out.update(mode="estimate", is_estimate=True, ride_minutes=ride, ride_label=label,
               depart_at=_fmt(dep), arrives_at=_fmt(dep + timedelta(minutes=ride)))
    return out

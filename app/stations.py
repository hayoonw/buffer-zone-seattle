"""Internal ordered list of 1 Line stations (Lynnwood -> Federal Way), in Sound Transit timetable order.
Drives boarding / alighting / passing-through logic. Not shown as a route in the UI."""
import re

# (display name, name used in the Sound Transit timetable, extra aliases)
_RAW = [
    ("Lynnwood City Center", "Lynnwood City Center", []), ("Mountlake Terrace", "Mountlake Terrace", []),
    ("Shoreline North/185th", "Shoreline North/185th", []), ("Shoreline South/148th", "Shoreline South/148th", []),
    ("Pinehurst", "Pinehurst", []), ("Northgate", "Northgate", []), ("Roosevelt", "Roosevelt", []),
    ("U District", "U District", ["university district"]),
    ("University of Washington", "Univ of Washington", ["uw", "husky stadium"]),
    ("Capitol Hill", "Capitol Hill", []), ("Westlake", "Westlake", []), ("Symphony", "Symphony", []),
    ("Pioneer Square", "Pioneer Square", []),
    ("International District/Chinatown", "Int'l Dist/Chinatown", ["intl dist", "id/chinatown"]),
    ("Stadium", "Stadium", []), ("SODO", "SODO", []), ("Beacon Hill", "Beacon Hill", []),
    ("Mount Baker", "Mount Baker", []), ("Columbia City", "Columbia City", []), ("Othello", "Othello", []),
    ("Rainier Beach", "Rainier Beach", []),
    ("Tukwila International Blvd", "Tukwila Int'l Blvd", ["tukwila"]),
    ("SeaTac/Airport", "SeaTac/Airport", ["airport", "sea-tac airport", "airport/seatac"]),
    ("Angle Lake", "Angle Lake", []), ("Kent Des Moines", "Kent Des Moines", []), ("Star Lake", "Star Lake", []),
    ("Federal Way Downtown", "Federal Way Downtown", ["federal way"]),
]
NAMES = [r[0] for r in _RAW]
TT_NAMES = [r[1] for r in _RAW]


def norm(x: str) -> str:
    x = (x or "").lower().replace("station", "").replace("intl", "int'l")
    return re.sub(r"[^a-z0-9]", "", x)


_INDEX = {}
for i, (disp, tt, al) in enumerate(_RAW):
    for n in [disp, tt, *al]:
        _INDEX[norm(n)] = i


def find(name: str) -> int | None:
    """Index of a 1 Line station from a name or key fragment, or None if it isn't a 1 Line station."""
    n = norm(name)
    if n in _INDEX:
        return _INDEX[n]
    for k, i in _INDEX.items():
        if len(k) >= 6 and len(n) >= 6 and (k in n or n in k):
            return i
    return None


def segment(origin: str, dest: str):
    """-> (boarding_idx, alighting_idx, [idx in order]) or None if either end isn't on the 1 Line."""
    a, b = find(origin), find(dest)
    if a is None or b is None or a == b:
        return None
    step = 1 if b > a else -1
    return a, b, list(range(a, b + step, step))


def role(station_text: str, origin: str, dest: str) -> str:
    """boarding | alighting | intermediate | off_route | n/a (not a 1 Line station)."""
    i, seg = find(station_text), segment(origin, dest)
    if i is None:
        return "n/a"
    if seg is None:
        return "n/a"
    a, b, path = seg
    if i == a:
        return "boarding"
    if i == b:
        return "alighting"
    return "intermediate" if i in path else "off_route"

"""Fixture (record/replay) store. Evidence only — never secrets."""
import hashlib, json, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "fixtures"
SNAP = ROOT / "snapshots"


def trip_hash(origin: str, dest: str) -> str:
    return hashlib.sha1(f"{origin.strip().lower()}|{dest.strip().lower()}".encode()).hexdigest()[:10]


def _path(h: str, date: str) -> Path:
    return FIX / f"{h}_{date}.json"


def save_fixture(h: str, date: str, evidence: dict) -> None:
    """Record evidence for this trip + arrive-by date. A live run that found no events never
    overwrites a recording that has them."""
    FIX.mkdir(exist_ok=True)
    old = load_exact(h, date)
    if old and old.get("events_found") and not evidence.get("events_found"):
        return
    evidence = {**evidence, "captured_at": time.strftime("%H:%M"), "captured_ts": time.time()}
    _path(h, date).write_text(json.dumps(evidence, indent=2))


def load_exact(h: str, date: str) -> dict | None:
    p = _path(h, date)
    return json.loads(p.read_text()) if p.exists() else None


def load_fixture(h: str, date: str | None = None) -> dict | None:
    """Same trip + date, else the newest recording for this trip, else the newest of any."""
    if date and (ev := load_exact(h, date)):
        return ev
    for pat in (f"{h}_*.json", f"{h}.json", "*.json"):
        files = sorted(FIX.glob(pat), key=lambda f: f.stat().st_mtime, reverse=True)
        if files:
            return json.loads(files[0].read_text())
    return None

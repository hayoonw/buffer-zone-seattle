"""Snapshot + diff, computed in code (Claude only explains it)."""
import json, time
from .fixtures import SNAP


def _sig(e):
    # Only real lifecycle changes count; "unknown" is treated as active so LLM wobble is not a change.
    # Severity is excluded because it varies with the rider's access needs.
    st = e.get("state")
    return "active" if st in (None, "unknown") else st


def diff_and_save(h: str, entities: list[dict]) -> dict:
    SNAP.mkdir(exist_ok=True)
    p = SNAP / f"{h}.json"
    now = {e["key"]: {**e, "label": f"{e.get('where') or e['key'].split('|')[0]} · {e.get('type','other').replace('_',' ')}"}
           for e in entities}
    result = {"checked_at": None, "new": [], "resolved": [], "changed": [], "unchanged_count": 0, "first_check": True}
    if p.exists():
        prev = json.loads(p.read_text())
        old = prev["entities"]
        result["first_check"] = False
        result["checked_at"] = prev["checked_at"]
        for k, e in now.items():
            if k not in old:
                result["new"].append(now[k]["label"])
            elif _sig(old[k]) != _sig(e):
                result["changed"].append(e["label"])
            else:
                result["unchanged_count"] += 1
        for k, e in old.items():
            if k not in now or (now[k].get("state") == "resolved" and e.get("state") != "resolved"):
                result["resolved"].append(e.get("label", k))
    p.write_text(json.dumps({"checked_at": time.strftime("%H:%M"), "entities": now}, indent=2))
    return result

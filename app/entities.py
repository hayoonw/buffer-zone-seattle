"""Entity merge: same line_or_station|type found on several pages -> one record."""
SEV = {"high": 3, "medium": 2, "low": 1}


def merge(entities: list[dict]) -> list[dict]:
    out: dict[str, dict] = {}
    for e in entities:
        key = (e.get("key") or f"{e.get('where','?')}|{e.get('type','other')}").strip().lower()
        e["key"] = key
        if key not in out:
            out[key] = e
            continue
        m = out[key]
        m["evidence_ids"] = sorted(set(m.get("evidence_ids", []) + e.get("evidence_ids", [])))
        m["source_urls"] = list(dict.fromkeys(m.get("source_urls", []) + e.get("source_urls", [])))
        if SEV.get(e.get("severity"), 0) > SEV.get(m.get("severity"), 0):
            m["severity"] = e["severity"]
        if m.get("state") == "unknown":
            m["state"] = e.get("state", "unknown")
    return list(out.values())

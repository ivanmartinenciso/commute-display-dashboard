"""Live departures from MVG (the API behind mvg.de; unofficial, so keep requests moderate)."""
from __future__ import annotations

import json
import random
import time
import urllib.parse
import urllib.request

API = "https://www.mvg.de/api/bgw-pt/v3"


def _get(path: str, params: dict):
    url = f"{API}/{path}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "commute-board/0.1"})
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.load(resp)


def find_stations(query: str) -> list[dict]:
    return [s for s in _get("locations", {"query": query}) if s.get("type") == "STATION" and s.get("globalId")]


_station_ids: dict[str, str] = {}


def station_id(name_or_id: str) -> str:
    """Accepts "Marienplatz" or a global ID like "de:09162:2"."""
    if name_or_id.startswith("de:"):
        return name_or_id
    if name_or_id not in _station_ids:
        hits = find_stations(name_or_id)
        if not hits:
            raise ValueError(f"no station called '{name_or_id}'")
        _station_ids[name_or_id] = hits[0]["globalId"]
    return _station_ids[name_or_id]


def guess_types(lines: list[str]) -> list[str]:
    """Ask MVG only for the relevant kind of transport, so busy stations don't crowd out our line."""
    types = set()
    for line in lines:
        l = line.upper()
        if l.startswith("U") and l[1:].isdigit():
            types.add("UBAHN")
        elif l.startswith("S") and l[1:].isdigit():
            types.add("SBAHN")
        else:
            types.update(["BUS", "REGIONAL_BUS", "TRAM"])
    return sorted(types)


def departures(station: str, types: list[str] | None = None, lines: list[str] | None = None,
               directions: list[str] | None = None, want: int = 4, max_requests: int = 3) -> list[dict]:
    """Departures matching the lines/directions. MVG returns max 30 per request (~20 min at a busy
    stop), so if too few match we ask again from where the last answer ended."""
    out, seen, offset = [], set(), 0
    for _ in range(max_requests):
        params = {"globalId": station_id(station), "limit": 30, "offsetInMinutes": offset}
        if types:
            params["transportTypes"] = ",".join(types)
        raw = _get("departures", params)
        for d in raw:
            planned = d.get("plannedDepartureTime")
            key = (d.get("label"), d.get("destination"), planned)
            if planned is None or key in seen:     # MVG sometimes lists a trip twice
                continue
            seen.add(key)
            realtime = bool(d.get("realtime"))
            dep = {
                "label": str(d.get("label", "")),
                "destination": d.get("destination", ""),
                "type": d.get("transportType", ""),
                "planned": planned,
                "time": d.get("realtimeDepartureTime") or planned,
                "delay": d.get("delayInMinutes") if realtime else None,   # None = no live data
                "cancelled": bool(d.get("cancelled")),
                "platform": d.get("platform"),
            }
            if matches(dep, lines or [], directions or []):
                out.append(dep)
        if len(out) >= want or len(raw) < 30:
            break
        last = max(d["plannedDepartureTime"] for d in raw if d.get("plannedDepartureTime"))
        offset = max(offset + 1, int((last - time.time() * 1000) // 60000))
    return sorted(out, key=lambda d: d["time"])


def matches(dep: dict, lines: list[str], directions: list[str]) -> bool:
    if lines and dep["label"].upper() not in {l.upper() for l in lines}:
        return False
    if directions and not any(x.lower() in dep["destination"].lower() for x in directions):
        return False
    return True


# ---------------------------------------------------------------------------- demo data

def demo_departures(lines: list[str], directions: list[str], seed: int) -> list[dict]:
    """Plausible fake departures so the display can be tried without network."""
    now = int(time.time() * 1000)
    rng = random.Random(seed * 7919 + now // 600000)   # stable for 10 minutes
    label = lines[0] if lines else "U3"
    dest = directions[0] if directions else "Moosach"
    out, t = [], now - now % 60000
    for i in range(6):
        t += rng.choice([3, 5, 7, 10]) * 60000
        delay = rng.choice([0, 0, 0, 1, 3, None])
        out.append({"label": label, "destination": dest, "type": "", "planned": t,
                    "time": t + (delay or 0) * 60000, "delay": delay,
                    "cancelled": seed == 2 and i == 1, "platform": None})
    return out

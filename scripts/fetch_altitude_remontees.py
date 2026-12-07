#!/usr/bin/env python3
"""Altitude du village (Open-Meteo, sans clé) et remontées mécaniques à 10 km (OpenStreetMap / Overpass).
Écrit data/altitude.json et data/remontees.json. Garde les anciens fichiers en cas d'échec."""
import json
import math
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ELEV = "https://api.open-meteo.com/v1/elevation"
OVERPASS = "https://overpass-api.de/api/interpreter"
MIROIRS = [OVERPASS, "https://overpass.kumi.systems/api/interpreter", "https://overpass.private.coffee/api/interpreter"]
CACHE = ROOT / "data" / "remontees_cache.json"
UA = {"User-Agent": "MountainSummer/1.0 (contact.mountainsummer@gmail.com)"}
RAYON = 10000
BATCH_ELEV = 100
BATCH_OSM = 6


def load(p, default):  # noqa
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def km(a, b, c, d):
    p1, p2 = math.radians(a), math.radians(c)
    dp, dl = p2 - p1, math.radians(d - b)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def altitudes(stations):
    res = {}
    for i in range(0, len(stations), BATCH_ELEV):
        lot = stations[i:i + BATCH_ELEV]
        q = urllib.parse.urlencode({"latitude": ",".join(f"{la:.4f}" for _, (la, _) in lot),
                                    "longitude": ",".join(f"{lo:.4f}" for _, (_, lo) in lot)})
        for attempt in range(4):
            try:
                with urllib.request.urlopen(urllib.request.Request(f"{ELEV}?{q}", headers=UA), timeout=60) as r:
                    data = json.loads(r.read().decode("utf-8"))
                break
            except (urllib.error.URLError, urllib.error.HTTPError, ValueError) as e:
                print(f"Altitude : {e} (essai {attempt + 1})", file=sys.stderr)
                time.sleep(30 * (attempt + 1))
        else:
            raise RuntimeError("altitude indisponible")
        for (name, _), e in zip(lot, data.get("elevation", [])):
            if isinstance(e, (int, float)):
                res[name] = round(e)
        time.sleep(2)
    return res


def remontees_lot(lot):
    parts = [f'nwr(around:{RAYON},{la},{lo})["aerialway"~"^(gondola|cable_car|chair_lift|drag_lift|mixed_lift|platter|t-bar|magic_carpet|j-bar)$"];'
             for _, (la, lo) in lot]
    q = "[out:json][timeout:180];(" + "".join(parts) + ");out center tags;"
    body = urllib.parse.urlencode({"data": q}).encode()
    for attempt in range(6):
        url = MIROIRS[attempt % len(MIROIRS)]
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=body, headers=UA), timeout=240) as r:
                return json.loads(r.read().decode("utf-8")).get("elements", [])
        except (urllib.error.URLError, urllib.error.HTTPError, ValueError) as e:
            print(f"Overpass ({url}) : {e} (essai {attempt + 1})", file=sys.stderr)
            time.sleep(30 * (attempt + 1))
    raise RuntimeError("Overpass indisponible")


def remontees(stations):
    res = load(CACHE, {})  # reprise entre deux passages
    a_faire = [x for x in stations if x[0] not in res]
    t0 = time.time()  # budget de temps : arrêt propre avant la limite du job, le cache est enregistré
    for i in range(0, len(a_faire), BATCH_OSM):
        if time.time() - t0 > 130 * 60:
            print("Temps écoulé : la suite sera traitée au prochain passage.", file=sys.stderr)
            break
        lot = a_faire[i:i + BATCH_OSM]
        try:
            els = remontees_lot(lot)
        except RuntimeError as e:
            print(f"Lot ignoré (reprise au prochain passage) : {e}", file=sys.stderr)
            continue
        for name, (la, lo) in lot:
            vus, noms = set(), []
            for el in els:
                c = el.get("center") or {"lat": el.get("lat"), "lon": el.get("lon")}
                if c.get("lat") is None or km(la, lo, c["lat"], c["lon"]) > RAYON / 1000:
                    continue
                t = el.get("tags", {})
                cle = t.get("name") or str(el.get("id"))
                if cle in vus:
                    continue
                vus.add(cle)
                if t.get("name"):
                    noms.append(t["name"])
            res[name] = {"n": len(vus), "noms": noms[:8]}
        CACHE.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
        time.sleep(10)
    return res


def main() -> int:
    geo = load(ROOT / "data" / "geo.json", {})
    stations = [(n, (g["lat"], g["lon"])) for n, g in geo.items() if g.get("lat") is not None]
    try:
        alt = altitudes(stations)
        if len(alt) >= 0.8 * len(stations):
            (ROOT / "data" / "altitude.json").write_text(json.dumps(alt, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"Altitudes : {len(alt)} stations", file=sys.stderr)
        rem = remontees(stations)
        if len(rem) >= 0.8 * len(stations):
            out = {"updated": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "stations": rem}
            (ROOT / "data" / "remontees.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"Remontées : {len(rem)} stations", file=sys.stderr)
    except RuntimeError as e:
        print(f"Échec : {e}. Anciens fichiers conservés.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

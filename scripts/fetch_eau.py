#!/usr/bin/env python3
"""Points d'eau à moins de 15 km de chaque station (OpenStreetMap / Overpass).
Lacs, rivières et zones de baignade signalées. Écrit data/eau.json ; garde l'ancien fichier en cas d'échec."""
import json
import math
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
API = "https://overpass-api.de/api/interpreter"
MIROIRS = [API, "https://overpass.kumi.systems/api/interpreter", "https://overpass.private.coffee/api/interpreter"]
CACHE = ROOT / "data" / "eau_cache.json"
RAYON = 15000  # mètres
BATCH = 6
UA = {"User-Agent": "MountainSummer/1.0 (contact.mountainsummer@gmail.com)"}


def load(p, default):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def km(a, b, c, d):
    r = 6371.0
    p1, p2 = math.radians(a), math.radians(c)
    dp, dl = p2 - p1, math.radians(d - b)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def query(stations):
    parts = []
    for _, (la, lo) in stations:
        a = f"(around:{RAYON},{la},{lo})"
        parts.append(f'nwr{a}["natural"="water"]["name"];')
        parts.append(f'nwr{a}["waterway"="river"]["name"];')
        parts.append(f'nwr{a}["leisure"="swimming_area"];')
        parts.append(f'nwr{a}["bathing"];')
    q = "[out:json][timeout:180];(" + "".join(parts) + ");out center tags;"
    body = urllib.parse.urlencode({"data": q}).encode()
    for attempt in range(6):
        url = MIROIRS[attempt % len(MIROIRS)]
        try:
            req = urllib.request.Request(url, data=body, headers=UA)
            with urllib.request.urlopen(req, timeout=240) as r:
                return json.loads(r.read().decode("utf-8")).get("elements", [])
        except (urllib.error.URLError, urllib.error.HTTPError, ValueError) as e:
            print(f"Overpass ({url}) : {e} (essai {attempt + 1})", file=sys.stderr)
            time.sleep(30 * (attempt + 1))
    raise RuntimeError("Overpass indisponible")


def classer(el):
    t = el.get("tags", {})
    nom = t.get("name") or ("Zone de baignade" if t.get("leisure") == "swimming_area" else "")
    if t.get("leisure") == "swimming_area" or t.get("bathing"):
        kind = "baignade"
    elif t.get("waterway") == "river":
        kind = "rivière"
    else:
        kind = "lac"
    baig = kind == "baignade" or t.get("swimming") == "yes" or t.get("bathing") in ("yes", "designated")
    return nom, kind, baig


def main() -> int:
    geo = load(ROOT / "data" / "geo.json", {})
    old = load(ROOT / "data" / "eau.json", {"stations": {}})
    stations = [(n, (g["lat"], g["lon"])) for n, g in geo.items() if g.get("lat") is not None]
    res = load(CACHE, {})  # reprise : les stations déjà traitées (y compris lors d'un passage précédent) sont gardées
    a_faire = [x for x in stations if x[0] not in res]
    t0 = time.time()  # budget de temps : on s'arrête proprement avant la limite du job, le cache est enregistré
    for i in range(0, len(a_faire), BATCH):
        if time.time() - t0 > 90 * 60:
            print("Temps écoulé : la suite sera traitée au prochain passage.", file=sys.stderr)
            break
        lot = a_faire[i:i + BATCH]
        try:
            els = query(lot)
        except RuntimeError as e:
            print(f"Lot ignoré (reprise au prochain passage) : {e}", file=sys.stderr)
            continue
        for name, (la, lo) in lot:
            seen, items = set(), []
            for el in els:
                c = el.get("center") or {"lat": el.get("lat"), "lon": el.get("lon")}
                if c.get("lat") is None:
                    continue
                d = km(la, lo, c["lat"], c["lon"])
                if d > RAYON / 1000:
                    continue
                nom, kind, baig = classer(el)
                if not nom or nom in seen:
                    continue
                seen.add(nom)
                items.append({"nom": nom, "type": kind, "baignade": baig, "km": round(d, 1)})
            items.sort(key=lambda x: x["km"])
            res[name] = {"items": items[:8], "lacs": sum(x["type"] == "lac" for x in items),
                         "rivieres": sum(x["type"] == "rivière" for x in items),
                         "baignade": sum(x["baignade"] for x in items)}
        CACHE.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
        print(f"{len(res)}/{len(stations)}", file=sys.stderr)
        time.sleep(10)
    if len(res) < 0.8 * len(stations):
        print(f"Encore {len(res)}/{len(stations)} : fichier public non mis à jour, la reprise continuera.", file=sys.stderr)
        return 0
    out = {"updated": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "stations": res}
    (ROOT / "data" / "eau.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"OK : {len(res)} stations", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

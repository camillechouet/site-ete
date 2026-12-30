#!/usr/bin/env python3
"""Climat d'été par station (mai à octobre, moyenne 2023-2025) depuis l'archive Open-Meteo (gratuit, sans clé).

Écrit data/climat.json : {nom: {"5": [max, min, jours de pluie], ..., "10": [...]}}.
Reprise automatique : les stations déjà faites sont gardées ; en cas de quota atteint, la suite au passage suivant."""
import json, sys, time, urllib.parse, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "climat.json"
API = "https://archive-api.open-meteo.com/v1/archive"
ANNEES = (2023, 2024, 2025)
LOT = 10


def get(params):
    for essai in range(4):
        try:
            with urllib.request.urlopen(API + "?" + urllib.parse.urlencode(params), timeout=90) as r:
                return json.load(r)
        except Exception as e:
            print(f"  essai {essai + 1} : {e}", file=sys.stderr)
            time.sleep(65)
    raise RuntimeError("Open-Meteo indisponible ou quota atteint")


def main() -> int:
    geo = json.loads((ROOT / "data" / "geo.json").read_text(encoding="utf-8"))
    res = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    reste = [(n, g) for n, g in geo.items() if g.get("lat") is not None and n not in res]
    print(f"{len(res)} stations déjà faites, {len(reste)} à faire")
    for i in range(0, len(reste), LOT):
        lot = reste[i:i + LOT]
        cumul = [{} for _ in lot]
        try:
            for an in ANNEES:
                d = get({"latitude": ",".join(str(g["lat"]) for _, g in lot), "longitude": ",".join(str(g["lon"]) for _, g in lot),
                         "start_date": f"{an}-05-01", "end_date": f"{an}-10-31", "timezone": "Europe/Paris",
                         "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum"})
                d = d if isinstance(d, list) else [d]
                for k, st in enumerate(d):
                    j = st["daily"]
                    for date, hi, lo, p in zip(j["time"], j["temperature_2m_max"], j["temperature_2m_min"], j["precipitation_sum"]):
                        if None not in (hi, lo, p):
                            cumul[k].setdefault(str(int(date[5:7])), []).append((hi, lo, p))
                time.sleep(8)
        except RuntimeError as e:
            print(e, file=sys.stderr)
            break
        for (nom, _), mois in zip(lot, cumul):
            res[nom] = {m: [round(sum(x[0] for x in v) / len(v)), round(sum(x[1] for x in v) / len(v)),
                            round(sum(x[2] >= 1 for x in v) / len(ANNEES))] for m, v in mois.items()}
        OUT.write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{len(res)} stations dans climat.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())

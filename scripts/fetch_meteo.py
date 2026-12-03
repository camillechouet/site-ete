"""Récupère la météo (Open-Meteo, gratuit, sans clé) pour chaque station.

Écrit data/meteo.json : {"updated": "...", "stations": {slug: {"t": temp actuelle, "code": code météo,
"days": [{"d": "2026-12-03", "max": 12, "min": 3, "p": 40, "code": 61}, ...]}}}
En cas d'échec, l'ancien fichier est conservé.
"""
import json
import re
import sys
import unicodedata
import time
import datetime as dt
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
API = "https://api.open-meteo.com/v1/forecast"
BATCH = 25


def slugify(name):
    s = unicodedata.normalize("NFD", name.lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s or "fiche"


def load(p, default):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:
        return default


def fetch(lats, lons):
    for attempt in range(5):
        try:
            return _fetch(lats, lons)
        except urllib.error.HTTPError as e:
            if e.code != 429 or attempt == 4:
                raise
            wait = 60 * (attempt + 1)
            print(f"429 : nouvelle tentative dans {wait} s", file=sys.stderr)
            time.sleep(wait)


def _fetch(lats, lons):
    q = urllib.parse.urlencode({
        "latitude": ",".join(f"{x:.4f}" for x in lats),
        "longitude": ",".join(f"{x:.4f}" for x in lons),
        "current": "temperature_2m,weather_code",
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code",
        "timezone": "Europe/Paris",
        "forecast_days": 7,
    })
    with urllib.request.urlopen(f"{API}?{q}", timeout=60) as r:
        data = json.loads(r.read().decode("utf-8"))
    return data if isinstance(data, list) else [data]


def main() -> int:
    items = load(ROOT / "data" / "items.json", [])
    geo = load(ROOT / "data" / "geo.json", {})
    old = load(ROOT / "data" / "meteo.json", {"stations": {}})
    seen = {}
    todo = []
    for i in items:  # même logique de slug que scripts/build.py
        base = slugify(i["name"])
        n = seen.get(base, 0)
        seen[base] = n + 1
        slug = base if n == 0 else f"{base}-{n + 1}"
        if i["name"] in geo:
            todo.append((slug, geo[i["name"]]))
    out = {}
    try:
        for k in range(0, len(todo), BATCH):
            chunk = todo[k:k + BATCH]
            res = fetch([g["lat"] for _, g in chunk], [g["lon"] for _, g in chunk])
            for (slug, _), r in zip(chunk, res):
                cur = r.get("current", {})
                daily = r.get("daily", {})
                days = []
                for j, d in enumerate(daily.get("time", [])):
                    days.append({
                        "d": d,
                        "max": daily["temperature_2m_max"][j],
                        "min": daily["temperature_2m_min"][j],
                        "p": daily["precipitation_probability_max"][j],
                        "code": daily["weather_code"][j],
                    })
                out[slug] = {"t": cur.get("temperature_2m"), "code": cur.get("weather_code"), "days": days}
            time.sleep(8)
    except Exception as e:  # on garde les anciennes données
        print("Échec de la récupération, ancien fichier conservé :", e, file=sys.stderr)
        return 0
    if len(out) < len(todo) * 0.8:
        print(f"Trop peu de réponses ({len(out)}/{len(todo)}) : fichier non remplacé", file=sys.stderr)
        return 0
    payload = {"updated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), "stations": out}
    (ROOT / "data" / "meteo.json").write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Météo : {len(out)} stations")
    return 0


if __name__ == "__main__":
    sys.exit(main())

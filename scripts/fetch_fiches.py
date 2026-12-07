#!/usr/bin/env python3
"""Infos complémentaires des fiches stations, tirées de sources publiques et sourcées :
- Wikipédia (FR) : premier paragraphe du résumé de la commune, avec lien vers l'article (CC BY-SA) ;
- OpenStreetMap / Overpass : sommets nommés (altitude), refuges, activités estivales recensées
  (via ferrata, tyrolienne, luge, parapente, escalade, golf) et sentiers de randonnée balisés.
Écrit data/fiche_extra.json ; garde l'ancien fichier si la collecte échoue.
Ne rien inventer : une info absente de la source n'est pas écrite."""
import json
import math
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SORTIE = ROOT / "data" / "fiche_extra.json"
ITEMS = ROOT / "data" / "items.json"
GEO = ROOT / "data" / "geo.json"
MIROIRS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter",
           "https://overpass.private.coffee/api/interpreter"]
UA = {"User-Agent": "MountainSummer/1.0 (contact.mountainsummer@gmail.com)"}
RAYON_SOMMETS = 10000  # mètres
RAYON_ACTIVITES = 15000
BATCH = 6
PAUSE = 1.0


def load(p, default):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def get_json(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def wikipedia_resume(nom):
    """Premier paragraphe du résumé Wikipédia (FR) ; None si absent ou d'homonymie."""
    titre = urllib.parse.quote(nom.replace(" ", "_"))
    try:
        d = get_json(f"https://fr.wikipedia.org/api/rest_v1/page/summary/{titre}")
    except Exception as e:  # délai, réseau, réponse vide : on passe à la station suivante
        print(f"Wikipédia {nom} : {e}", file=sys.stderr)
        return None
    if d.get("type") == "disambiguation" or not d.get("extract"):
        return None
    texte = re.sub(r"\s+", " ", d["extract"]).strip()
    phrases = re.split(r"(?<=[.!?])\s+", texte)
    court = " ".join(phrases[:3])[:600]
    url = d.get("content_urls", {}).get("desktop", {}).get("page") or f"https://fr.wikipedia.org/wiki/{titre}"
    return {"texte": court, "source": url}


def overpass(requete):
    body = urllib.parse.urlencode({"data": requete}).encode()
    for essai in range(6):
        url = MIROIRS[essai % len(MIROIRS)]
        try:
            req = urllib.request.Request(url, data=body, headers=UA)
            with urllib.request.urlopen(req, timeout=240) as r:
                return json.loads(r.read().decode("utf-8")).get("elements", [])
        except (urllib.error.URLError, urllib.error.HTTPError, ValueError) as e:
            print(f"Overpass ({url}) : {e} (essai {essai + 1})", file=sys.stderr)
            time.sleep(30 * (essai + 1))
    raise RuntimeError("Overpass indisponible")


def requete_lot(lot):
    parts = []
    for _, la, lo in lot:
        a = f"(around:{RAYON_SOMMETS},{la},{lo})"
        b = f"(around:{RAYON_ACTIVITES},{la},{lo})"
        parts.append(f'nwr{a}["natural"="peak"]["name"]["ele"];')
        parts.append(f'nwr{a}["tourism"="alpine_hut"]["name"];')
        parts.append(f'nwr{b}["attraction"="zip_line"];')
        parts.append(f'nwr{b}["attraction"="alpine_coaster"];')
        parts.append(f'nwr{b}["via_ferrata"];')
        parts.append(f'nwr{b}["sport"="paragliding"];')
        parts.append(f'nwr{b}["sport"="climbing"];')
        parts.append(f'nwr{b}["leisure"="golf_course"];')
        parts.append(f'nwr{b}["route"="hiking"]["name"];')
    return "[out:json][timeout:240];(" + "".join(parts) + ");out center tags;"


def ranger(el, lat, lon):
    t = el.get("tags", {})
    if "center" in el:
        la, lo = el["center"]["lat"], el["center"]["lon"]
    else:
        la, lo = el.get("lat"), el.get("lon")
    return t, la, lo


def km(a, b, c, d):
    r = 6371.0
    p1, p2 = math.radians(a), math.radians(c)
    dp, dl = p2 - p1, math.radians(d - b)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def resumer(lot_elements, lat, lon):
    """Transforme les éléments Overpass d'une station en fiche d'infos (rayon et catégorie)."""
    out = {"sommets": [], "refuges": [], "activites": {}, "sentiers": 0}
    vus_sommets = set()
    for el in lot_elements:
        t, la, lo = ranger(el, lat, lon)
        if la is None:
            continue
        d = km(lat, lon, la, lo)
        nom = t.get("name")
        if t.get("natural") == "peak" and nom and d <= RAYON_SOMMETS / 1000:
            ele = re.match(r"\d+", str(t.get("ele", "")))
            if ele and nom not in vus_sommets:
                vus_sommets.add(nom)
                out["sommets"].append({"nom": nom, "alt": int(ele.group(0)), "km": round(d, 1)})
        elif t.get("tourism") == "alpine_hut" and nom and d <= RAYON_SOMMETS / 1000:
            if nom not in out["refuges"]:
                out["refuges"].append(nom)
        elif d <= RAYON_ACTIVITES / 1000:
            if t.get("attraction") == "zip_line":
                cle = "tyrolienne"
            elif t.get("attraction") == "alpine_coaster":
                cle = "luge"
            elif t.get("via_ferrata") or t.get("sport") == "via_ferrata":
                cle = "via ferrata"
            elif t.get("sport") == "paragliding":
                cle = "parapente"
            elif t.get("sport") == "climbing":
                cle = "escalade"
            elif t.get("leisure") == "golf_course":
                cle = "golf"
            elif t.get("route") == "hiking":
                out["sentiers"] += 1
                continue
            else:
                continue
            out["activites"][cle] = out["activites"].get(cle, 0) + 1
    out["sommets"].sort(key=lambda s: -s["alt"])
    out["sommets"] = out["sommets"][:5]
    out["refuges"] = out["refuges"][:8]
    return out


def main():
    items = load(ITEMS, [])
    geo = load(GEO, {})
    ancien = load(SORTIE, {})
    stations = []
    for it in items:
        g = geo.get(it["name"]) or {}
        if g.get("lat") is not None:
            stations.append((it["name"], g["lat"], g["lon"]))
    print(f"{len(stations)} stations à enrichir", file=sys.stderr)
    resultat = dict(ancien) if isinstance(ancien, dict) else {}

    for n, (nom, la, lo) in enumerate(stations):
        entree = resultat.get(nom, {})
        if "wiki" not in entree:
            entree["wiki"] = wikipedia_resume(nom)
            time.sleep(PAUSE)
        resultat[nom] = entree
        if n % 100 == 99:
            SORTIE.write_text(json.dumps(resultat, ensure_ascii=False, indent=1), encoding="utf-8")

    for i in range(0, len(stations), BATCH):
        lot = stations[i:i + BATCH]
        try:
            elements = overpass(requete_lot(lot))
        except Exception as e:
            print(f"lot ignoré : {e}", file=sys.stderr)
            continue
        for nom, la, lo in lot:
            resultat.setdefault(nom, {}).update(resumer(elements, la, lo))
        time.sleep(PAUSE)
        if i % 60 == 0:
            SORTIE.write_text(json.dumps(resultat, ensure_ascii=False, indent=1), encoding="utf-8")

    SORTIE.write_text(json.dumps(resultat, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"OK : {len(resultat)} stations dans {SORTIE.name}", file=sys.stderr)


if __name__ == "__main__":
    main()

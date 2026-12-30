#!/usr/bin/env python3
"""Reprend de SnowFinder les contenus de fiche valables en été et écrit data/snowfinder.json.

Usage (à relancer quand SnowFinder évolue) : python3 scripts/import_snowfinder.py <dossier du dépôt snowfinder>
Le code de SnowFinder n'est pas exécuté : seules ses listes de données sont lues.
Les phrases qui parlent de ski ou de neige sont retirées des présentations."""
import ast, json, math, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HIVER = re.compile(r"ski|neige|enneig|piste|snow|hiver|glisse|freerid|forfait|poudreuse|slalom|télés|remontée|luge|freestyle|damage", re.I)
OTHER_SAISON = re.compile(r"noël|raquette|patinoire|motoneige|traîneau", re.I)
COUT = ["", "Très abordable", "Abordable", "Moyen", "Élevé", "Premium"]


def phrases_ete(txt: str) -> str:
    bouts = re.split(r"(?<=[.!?])\s+(?=[A-ZÀÉÈÎÔ])", (txt or "").strip())
    return " ".join(b for b in bouts if b and not HIVER.search(b) and not OTHER_SAISON.search(b))


def main(src: Path) -> int:
    code = (src / "_scripts" / "generate_stations.py").read_text(encoding="utf-8")
    voulu = {"STATION_ANECDOTES", "STATION_ORIENTATION", "OFFICIAL_URLS", "DOMAINES"}
    d = {}
    for n in ast.parse(code).body:
        if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") in voulu:
            d[n.targets[0].id] = ast.literal_eval(n.value)
    manque = voulu - set(d)
    if manque:
        print(f"Listes introuvables : {manque}", file=sys.stderr)
        return 1
    sf = []
    for l in (src / "stations-data.js").read_text(encoding="utf-8").splitlines():
        if l.startswith("{"):
            sf.append(json.loads(l.strip().rstrip(",")))
    noms = {i["name"] for i in json.loads((ROOT / "data" / "items.json").read_text(encoding="utf-8"))}
    out = {}
    for s in sf:
        n = s["name"]
        if n not in noms:
            continue
        e = {}
        if s.get("lieu"):
            e["lieu"] = s["lieu"]
        act = [a for a in s.get("act") or [] if a in ("piscine", "thermes", "lugerail")]
        if act:
            e["act"] = act
        if s.get("budget"):
            # coût de la vie sur place (logement et repas seulement, sans le forfait ni la location de ski)
            tot = sum(s["budget"][2:])
            e["cout"] = 1 + sum(tot >= x for x in (500, 650, 800, 1000))
        if d["OFFICIAL_URLS"].get(n):
            e["url"] = d["OFFICIAL_URLS"][n]
        if d["STATION_ANECDOTES"].get(n):
            e["anecdotes"] = d["STATION_ANECDOTES"][n]
        o = d["STATION_ORIENTATION"].get(n)
        if o:
            e["expo"] = {"expo": o["expo"], "deg": o["expo_deg"], "texte": phrases_ete(o.get("village_txt", ""))}
        a = phrases_ete(s.get("desc_long", ""))
        if len(a) >= 60:
            e["apropos"] = a
        for slug, dom in d["DOMAINES"].items():
            if n in dom["stations"]:
                e["domaine"] = {"nom": dom["name"], "stations": [x for x in dom["stations"] if x in noms]}
                break
        out[n] = e
    (ROOT / "data" / "snowfinder.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    c = {}
    for e in out.values():
        for k in e:
            c[k] = c.get(k, 0) + 1
    print(f"{len(out)} stations reprises : {c}")
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))

#!/usr/bin/env python3
"""Aide au remplissage des secteurs d'été : une fiche = un fichier data/secteurs_ete/<n>.json (aucun conflit entre séances parallèles).
  python3 scripts/secteurs_lot.py next 12 [k/N]  -> prochaines stations à traiter ; k/N = séance k sur N (chaque séance a ses propres stations)
  python3 scripts/secteurs_lot.py add lot.json   -> enregistre un lot {nom: fiche} (noms vérifiés)
  python3 scripts/secteurs_lot.py etat           -> avancement
"""
import json, sys, zlib, re
from pathlib import Path
R = Path(__file__).resolve().parent.parent
D = R / "data/secteurs_ete"; D.mkdir(exist_ok=True)
items = json.load(open(R / "data/items.json", encoding="utf-8"))
def load():
    fait = {}
    old = R / "data/secteurs_ete.json"
    if old.exists(): fait.update(json.load(open(old, encoding="utf-8")))
    for f in D.glob("*.json"): fait.update(json.load(open(f, encoding="utf-8")))
    return fait
fait = load()
noms = {i["name"] for i in items}
def fname(n): return re.sub(r"[^a-z0-9]+", "-", n.lower().encode("ascii", "ignore").decode()).strip("-") or str(zlib.crc32(n.encode()))
cmd = sys.argv[1] if len(sys.argv) > 1 else "etat"
if cmd == "next":
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 12
    k, N = (map(int, sys.argv[3].split("/")) if len(sys.argv) > 3 else (0, 1))
    cand = [i for i in items if i["name"] not in fait]
    cand.sort(key=lambda i: (i.get("pays") != "France", -(i.get("alt_max") or 0), i["name"]))
    cand = [i for j, i in enumerate(cand) if j % N == k % N]
    for i in cand[:n]:
        print(f'{i["name"]} | {i.get("pays")} | {i.get("region")} | {i.get("alt_max")} m')
elif cmd == "add":
    lot = json.load(open(sys.argv[2], encoding="utf-8"))
    for k, v in lot.items():
        assert k in noms, f"nom inconnu : {k}"
        assert v.get("villages") and v.get("titre"), f"fiche incomplète : {k}"
        json.dump({k: v}, open(D / (fname(k) + ".json"), "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    print(len(lot), "enregistrées ;", len(load()), "au total sur", len(noms))
else:
    print(f"{len(fait)} / {len(noms)} stations avec secteurs ; reste {len(noms) - len(fait)}")

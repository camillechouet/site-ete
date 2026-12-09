#!/usr/bin/env python3
"""Aide au remplissage de data/secteurs_ete.json.
  python3 scripts/secteurs_lot.py next 12     -> les 12 prochaines stations à traiter (France d'abord, mieux notées d'abord)
  python3 scripts/secteurs_lot.py add lot.json -> fusionne un lot {nom: fiche} dans data/secteurs_ete.json (noms vérifiés)
  python3 scripts/secteurs_lot.py etat        -> avancement
"""
import json, sys
from pathlib import Path
R = Path(__file__).resolve().parent.parent
items = json.load(open(R / "data/items.json", encoding="utf-8"))
f = R / "data/secteurs_ete.json"
fait = json.load(open(f, encoding="utf-8")) if f.exists() else {}
noms = {i["name"] for i in items}
cmd = sys.argv[1] if len(sys.argv) > 1 else "etat"
if cmd == "next":
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 12
    cand = [i for i in items if i["name"] not in fait]
    cand.sort(key=lambda i: (i.get("pays") != "France", -(i.get("note") or i.get("score") or 0), -(i.get("alt_max") or 0)))
    for i in cand[:n]:
        print(f'{i["name"]} | {i.get("pays")} | {i.get("region")} | {i.get("alt_max")} m')
elif cmd == "add":
    lot = json.load(open(sys.argv[2], encoding="utf-8"))
    for k, v in lot.items():
        assert k in noms, f"nom inconnu : {k}"
        assert v.get("villages") and v.get("titre"), f"fiche incomplète : {k}"
        fait[k] = v
    json.dump(fait, open(f, "w", encoding="utf-8"), ensure_ascii=False, indent=0, sort_keys=True)
    print(len(lot), "ajoutées ;", len(fait), "au total sur", len(noms))
else:
    print(f"{len(fait)} / {len(noms)} stations avec secteurs ; reste {len(noms) - len(fait)}")

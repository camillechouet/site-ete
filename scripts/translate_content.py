#!/usr/bin/env python3
"""Traduit en anglais les duels et articles (data/duels.json, data/articles.json) avec l'API Claude.

- Ne traduit que les textes nouveaux : le cache est dans data/en.json (clé = empreinte du texte français).
- Clé lue dans la variable MS_ANTHROPIC_KEY (secret GitHub). Sans clé, ne fait rien et le site reste en français.
- En cas d'erreur d'API, on garde ce qui est déjà traduit : la prochaine construction reprend le reste."""
import hashlib, json, os, sys, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "en.json"
MODEL = "claude-haiku-5-5"
LOT = 30


def load(p: Path, defaut):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return defaut


def empreinte(t: str) -> str:
    return hashlib.sha1(t.encode("utf-8")).hexdigest()


def champs_duel(d: dict) -> dict:
    return {"title": d.get("title", ""), "intro": d.get("intro", ""), "paragraphs": d.get("paragraphs", [])}


def champs_article(a: dict) -> dict:
    return {"title": a.get("title", ""), "excerpt": a.get("excerpt", ""), "paragraphs": a.get("paragraphs", [])}


def textes(obj: dict) -> list:
    out = []
    for v in obj.values():
        if isinstance(v, list):
            out += [x for x in v if x]
        elif v:
            out.append(v)
    return out


def appel_claude(cle: str, items: list) -> list:
    consigne = ("Translate these French texts into natural English for a summer mountain-resort guide. "
                "Keep numbers, units (km, m) and place names unchanged. "
                "Return ONLY a JSON array of strings, same length and same order, nothing else.\n\n"
                + json.dumps(items, ensure_ascii=False))
    corps = json.dumps({"model": MODEL, "max_tokens": 8000, "messages": [{"role": "user", "content": consigne}]}).encode("utf-8")
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=corps, headers={
        "x-api-key": cle, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as r:
        rep = json.loads(r.read().decode("utf-8"))
    txt = "".join(c.get("text", "") for c in rep.get("content", []) if c.get("type") == "text")
    txt = txt[txt.find("["): txt.rfind("]") + 1]
    out = json.loads(txt)
    if not isinstance(out, list) or len(out) != len(items):
        raise ValueError("réponse de longueur inattendue")
    return out


def main() -> int:
    cle = (os.environ.get("MS_ANTHROPIC_KEY") or "").strip()
    duels = load(ROOT / "data" / "duels_ia.json", [])
    arts = load(ROOT / "data" / "articles.json", []) + load(ROOT / "data" / "articles_ia.json", [])
    donnees = load(OUT, {"cache": {}, "duels": {}, "articles": {}})
    cache = donnees.setdefault("cache", {})
    a_traduire = []
    for t in [x for d in duels for x in textes(champs_duel(d))] + [x for a in arts for x in textes(champs_article(a))]:
        if empreinte(t) not in cache and t not in a_traduire:
            a_traduire.append(t)
    print(f"{len(a_traduire)} textes à traduire")
    if a_traduire and not cle:
        print("Clé MS_ANTHROPIC_KEY absente : traduction ignorée.")
    for i in range(0, len(a_traduire) if cle else 0, LOT):
        lot = a_traduire[i:i + LOT]
        try:
            for t, en in zip(lot, appel_claude(cle, lot)):
                cache[empreinte(t)] = en
        except Exception as e:
            print(f"Traduction interrompue (on reprendra à la prochaine construction) : {e}", file=sys.stderr)
            break

    def traduit(obj: dict):
        out = {}
        for k, v in obj.items():
            if isinstance(v, list):
                vals = [cache.get(empreinte(x)) if x else x for x in v]
                if any(x is None for x in vals):
                    return None
                out[k] = vals
            elif v:
                if cache.get(empreinte(v)) is None:
                    return None
                out[k] = cache[empreinte(v)]
            else:
                out[k] = v
        return out

    donnees["duels"] = {f"{d['a']}|{d['b']}": t for d in duels if (t := traduit(champs_duel(d))) is not None}
    donnees["articles"] = {a["title"]: t for a in arts if (t := traduit(champs_article(a))) is not None}
    OUT.write_text(json.dumps(donnees, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"Anglais : {len(donnees['duels'])} duels, {len(donnees['articles'])} articles")
    return 0


if __name__ == "__main__":
    sys.exit(main())

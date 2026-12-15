#!/usr/bin/env python3
"""MountainSummer : un duel (lundi) et un article (jeudi) par semaine, rédigés par Claude
UNIQUEMENT à partir des fiches de stations (data/items.json enrichi par build.py).

Contrôles avant toute publication :
  1. structure (titre avec les deux noms, paragraphes, pas de HTML) ;
  2. chaque nombre du texte doit venir des fiches ou des calculs fournis ;
  3. relecture factuelle par une seconde passe de Claude.
Après 3 essais sans succès, RIEN n'est publié (le script s'arrête avec un code d'erreur).

Utilisation :
    python3 scripts/generate_hebdo.py duel            # choisit une paire et rédige
    python3 scripts/generate_hebdo.py article         # choisit un classement et rédige
    python3 scripts/generate_hebdo.py duel --list     # 15 meilleures paires candidates
    python3 scripts/generate_hebdo.py duel --pair "Chamonix|Les Houches"
    python3 scripts/generate_hebdo.py duel --dry-run  # n'écrit aucun fichier
    python3 scripts/generate_hebdo.py duel --mock ok|bad   # test sans clé API

Variables : MS_ANTHROPIC_KEY (secret GitHub), HEBDO_MODEL (défaut claude-opus-5-5)."""
from __future__ import annotations
import argparse, importlib.util, itertools, json, math, os, re, sys, urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DUELS_IA = ROOT / "data" / "duels_ia.json"
ARTICLES_IA = ROOT / "data" / "articles_ia.json"
MODEL = os.environ.get("HEBDO_MODEL", "claude-opus-5-5")
MAX_TRIES = 3

spec = importlib.util.spec_from_file_location("build", ROOT / "scripts" / "build.py")
b = importlib.util.module_from_spec(spec)
sys.argv_backup, sys.argv = sys.argv, ["build"]
spec.loader.exec_module(b)
sys.argv = sys.argv_backup
ITEMS = b.ITEMS

CHAMPS = ("name", "pays", "region", "alt_min", "alt_max", "rando_km", "vtt_km", "lacs_15km", "activites",
          "nautique", "hebergements", "act_parapente", "act_luge", "act_tyro", "act_via", "act_vtt",
          "act_rafting", "remontees", "score", "points")
CRITERES = {  # clé : (libellé pour le titre, unité dans les phrases)
    "rando_km": ("de sentiers de randonnée", "km"),
    "lacs_15km": ("de lacs à moins de 15 km", "lacs"),
    "vtt_km": ("de sentiers et pistes de VTT", "km"),
    "activites": ("d'activités de plein air référencées", "activités"),
    "nautique": ("d'activités nautiques sur lac", "activités nautiques"),
    "hebergements": ("d'hébergements à proximité", "hébergements"),
    "alt_max": ("d'altitude maximale", "m"),
}
PAYS_PORTEE = ["Europe", "France", "Autriche", "Suisse", "Italie"]
DEJA_EUROPE = {"rando_km", "lacs_15km", "vtt_km", "hebergements", "alt_max"}  # classements européens déjà publiés (articles automatiques)


def load_json(p: Path, defaut):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return defaut


def save_json(p: Path, data) -> None:
    p.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def fr(v) -> str:
    """Nombre au format français, comme sur le site."""
    return b._fr(v) if hasattr(b, "_fr") else str(v)


def fiche(it: dict) -> dict:
    return {k: it[k] for k in CHAMPS if it.get(k) is not None}


def utilisable(it: dict) -> bool:
    return (it.get("score") is not None and it.get("rando_km") and it.get("hebergements") is not None
            and len(it["name"]) <= 26 and " - " not in it["name"] and it.get("pays"))


# ── Appel API et contrôles ───────────────────────────────────────────────────

def appel(systeme: str, user: str, mock: str | None = None, kind: str = "") -> str:
    if mock:
        return MOCKS[(kind, mock)]()
    cle = (os.environ.get("MS_ANTHROPIC_KEY") or "").strip()
    if not cle:
        sys.exit("Clé MS_ANTHROPIC_KEY absente : rien n'est publié.")
    corps = json.dumps({"model": MODEL, "max_tokens": 4000, "system": systeme,
                        "messages": [{"role": "user", "content": user}]}).encode("utf-8")
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=corps, headers={
        "x-api-key": cle, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=240) as r:
        rep = json.loads(r.read().decode("utf-8"))
    return "".join(c.get("text", "") for c in rep.get("content", []) if c.get("type") == "text")


def json_de(txt: str):
    return json.loads(txt[txt.find("{"): txt.rfind("}") + 1])


RE_NB = re.compile(r"\d[\d\s  ]*(?:[.,]\d+)?")


def nombres(texte: str) -> set[str]:
    out = set()
    for m in RE_NB.findall(texte):
        n = re.sub(r"[\s  ]", "", m).replace(",", ".")
        n = n.rstrip(".")
        if "." in n:
            n = n.rstrip("0").rstrip(".")
        out.add(n)
    return out


def variantes(v) -> set[str]:
    out = set()
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        out |= {str(round(v)), f"{v:.1f}".rstrip("0").rstrip("."), str(v).rstrip("0").rstrip(".") if "." in str(v) else str(v)}
    return out


def autorises(fiches: list[dict], extra: list) -> set[str]:
    ok = {"1", "2", "3", "4", "5"}
    for f in fiches:
        for k, v in f.items():
            if isinstance(v, list):
                for s in v:
                    ok |= nombres(str(s))
            else:
                ok |= variantes(v)
    for e in extra:
        ok |= variantes(e)
    return ok


def controle_nombres(texte: str, ok: set[str]) -> list[str]:
    return [f"nombre « {n} » absent des fiches et des calculs" for n in sorted(nombres(texte) - ok)]


def controle_forme(textes: list[str]) -> list[str]:
    pb = []
    for t in textes:
        if re.search(r"<[a-zA-Z/]|[*_#]{2,}|^#", t, re.M):
            pb.append("HTML ou mise en forme markdown interdits")
        if re.search(r"€|euro|tarif|prix", t, re.I):
            pb.append("aucune mention de prix")
        if re.search(r"\b20[2-3]\d\b", t):
            pb.append("aucune année ni date")
    return sorted(set(pb))


SYSTEME = """Tu rédiges pour MountainSummer, un site français qui compare les stations de montagne pour l'ÉTÉ.
RÈGLES ABSOLUES :
1. Tu n'utilises QUE les informations des fiches JSON et du bloc CALCULS fournis. Aucune autre connaissance : pas de noms de sentiers, lacs, sommets, remontées, restaurants, hôtels, personnes, événements, labels ni dates qui ne figurent pas dans les fiches.
2. Chaque nombre que tu cites doit apparaître tel quel dans les fiches ou dans CALCULS (écris les nombres à la française : 3 842 m, 296,9 km).
3. Si une information manque, ne l'invente pas : choisis un autre angle appuyé sur les fiches.
4. Aucune affirmation sur la météo, la fréquentation, le prix, la qualité de l'eau, la difficulté des sentiers ni sur ce que « pensent » les visiteurs.
5. Texte en français naturel, au vouvoiement ou à la forme impersonnelle, sans emoji, sans HTML, sans markdown, sans listes à puces. Un conseil du type « si votre priorité est X, choisissez Y » est bienvenu, à condition de s'appuyer sur les chiffres des fiches.
Réponds UNIQUEMENT par un objet JSON, sans texte autour."""

SYSTEME_RELECTURE = """Tu es relecteur factuel. On te donne des fiches de stations (la seule vérité) et un texte.
Signale toute affirmation que les fiches ne permettent pas de vérifier ou qui les contredit : chiffre faux, comparaison inversée, lieu ou équipement inventé, jugement présenté comme un fait (qualité, ambiance, difficulté, météo, prix, familles/enfants), nom de station incorrect.
Réponds UNIQUEMENT par un objet JSON : {"verdict": "ok" ou "reserves", "problemes": ["..."]}. Verdict « ok » seulement s'il n'y a aucun problème."""


def relecture(fiches: list[dict], texte: str, calculs, mock, kind) -> list[str]:
    rep = appel(SYSTEME_RELECTURE,
                "FICHES :\n" + json.dumps(fiches, ensure_ascii=False) + "\n\nCALCULS :\n" + json.dumps(calculs, ensure_ascii=False)
                + "\n\nTEXTE :\n" + texte, mock, "relecture-" + kind)
    try:
        d = json_de(rep)
    except Exception:
        return ["réponse de relecture illisible"]
    return [] if d.get("verdict") == "ok" else (d.get("problemes") or ["réserves non détaillées"])


# ── Duel ─────────────────────────────────────────────────────────────────────

def departement(it: dict) -> str:
    return (it.get("region") or "").split(",")[-1].strip().lower()


def duels_connus() -> tuple[set, dict]:
    paires, usage = set(), {}
    for d in load_json(DUELS_IA, []):
        paires.add(frozenset((d["a"], d["b"])))
        for s in (d["a"], d["b"]):
            usage[s] = usage.get(s, 0) + 1
    return paires, usage


def candidats() -> list[tuple[float, dict, dict]]:
    paires, usage = duels_connus()
    out = []
    for x, y in itertools.combinations([i for i in ITEMS if utilisable(i)], 2):
        if x["pays"] != y["pays"] or frozenset((x["slug"], y["slug"])) in paires:
            continue
        r = x["rando_km"] / y["rando_km"]
        if not 0.5 <= r <= 2.0:
            continue
        if min(x["rando_km"], y["rando_km"]) < 40:
            continue
        note = (x["score"] + y["score"]) / 2
        taille = math.log10(min(x["rando_km"], y["rando_km"]))
        proche = abs(math.log(r))
        france = 2.5 if x["pays"] == "France" else 0.0
        voisines = 0.7 if departement(x) == departement(y) else 0.0
        reuse = 1.5 * (usage.get(x["slug"], 0) + usage.get(y["slug"], 0))
        out.append((note + taille + france + voisines - proche - reuse, x, y))
    out.sort(key=lambda t: (-t[0], t[1]["name"], t[2]["name"]))
    return out


def calculs_duel(x: dict, y: dict) -> dict:
    c = {}
    for k in ("rando_km", "vtt_km", "lacs_15km", "activites", "nautique", "hebergements", "alt_max", "remontees"):
        vx, vy = x.get(k), y.get(k)
        if isinstance(vx, (int, float)) and isinstance(vy, (int, float)):
            c[k] = {"écart": round(abs(vx - vy), 1), "devant": x["name"] if vx > vy else (y["name"] if vy > vx else "égalité")}
            if min(vx, vy) > 0:
                c[k]["rapport"] = round(max(vx, vy) / min(vx, vy), 1)
    return c


def extras_calculs(c: dict) -> list:
    out = []
    for v in c.values():
        out += [v.get("écart"), v.get("rapport")]
    return [e for e in out if e is not None]


def rediger_duel(x: dict, y: dict, mock) -> dict:
    fx, fy = fiche(x), fiche(y)
    calc = calculs_duel(x, y)
    ok = autorises([fx, fy], extras_calculs(calc))
    retour = ""
    for essai in range(1, MAX_TRIES + 1):
        user = (f"FICHE A :\n{json.dumps(fx, ensure_ascii=False)}\n\nFICHE B :\n{json.dumps(fy, ensure_ascii=False)}\n\n"
                f"CALCULS :\n{json.dumps(calc, ensure_ascii=False)}\n\n"
                f"Rédige le comparatif d'été « {x['name']} ou {y['name']} ». Format JSON : "
                '{"title": "... (60 à 75 caractères, contient les deux noms)", "intro": "... (110 à 160 caractères)", '
                '"paragraphs": ["4 ou 5 paragraphes de 250 à 550 caractères : profil de chaque station, ce qui les distingue '
                'le plus (avec les chiffres), puis un dernier paragraphe « laquelle choisir selon vos envies »"]}'
                + (f"\n\nProblèmes du dernier essai, à corriger : {retour}" if retour else ""))
        try:
            d = json_de(appel(SYSTEME, user, mock, "duel"))
        except Exception as e:
            retour = f"réponse illisible ({e})"
            print(f"Essai {essai} : {retour}", file=sys.stderr)
            continue
        paras = d.get("paragraphs") or []
        texte = "\n".join([d.get("title", ""), d.get("intro", "")] + paras)
        pb = controle_nombres(texte, ok) + controle_forme([texte])
        if not (x["name"] in d.get("title", "") and y["name"] in d.get("title", "")):
            pb.append("le titre doit contenir les deux noms")
        if not 4 <= len(paras) <= 5 or any(not 150 <= len(p) <= 700 for p in paras):
            pb.append("4 ou 5 paragraphes de 150 à 700 caractères")
        if not 90 <= len(d.get("intro", "")) <= 190:
            pb.append("intro de 110 à 160 caractères")
        if not pb:
            pb = relecture([fx, fy], texte, calc, mock, "duel")
        if not pb:
            return {"a": x["slug"], "b": y["slug"], "title": d["title"].strip(), "intro": d["intro"].strip(),
                    "paragraphs": [p.strip() for p in paras], "date": date.today().isoformat(), "ia": True}
        retour = " ; ".join(pb)
        print(f"Essai {essai} refusé : {retour}", file=sys.stderr)
    sys.exit("Échec après 3 essais : rien n'est publié.")


# ── Article (classement) ─────────────────────────────────────────────────────

def titre_classement(cle: str, portee: str) -> str:
    fin = "" if portee == "Europe" else f" en {portee}"
    if cle == "alt_max":
        return "Les 10 stations d'été les plus hautes" + fin
    return f"Les 10 stations avec le plus {CRITERES[cle][0]}" + fin


def sujets_disponibles() -> list[tuple[int, str, str]]:
    deja = {a.get("topic") for a in load_json(ARTICLES_IA, [])}
    titres = {a["title"] for a in load_json(ROOT / "data" / "articles.json", [])}
    out = []
    for i, cle in enumerate(CRITERES):
        for j, portee in enumerate(PAYS_PORTEE):
            if portee == "Europe" and cle in DEJA_EUROPE:
                continue
            t = titre_classement(cle, portee).lower()
            if f"{cle}|{portee}" in deja or any(x.lower().startswith(t) for x in titres):
                continue
            out.append((j * 10 + i, cle, portee))  # d'abord l'Europe et la France, critères en rotation
    out.sort()
    return out


def lieu(i: dict) -> str:
    r = i.get("region") or ""
    return r if r.endswith(i["pays"]) else f"{r}, {i['pays']}" if r else i["pays"]


def classement(cle: str, portee: str) -> list[dict]:
    pool = [i for i in ITEMS if utilisable(i) and isinstance(i.get(cle), (int, float))
            and (portee == "Europe" or i["pays"] == portee)]
    pool.sort(key=lambda i: (-i[cle], i["name"]))
    return pool[:10]


def rediger_article(cle: str, portee: str, mock) -> dict:
    top = classement(cle, portee)
    if len(top) < 10:
        sys.exit("Classement incomplet : sujet ignoré.")
    unite = CRITERES[cle][1]
    titre = titre_classement(cle, portee)
    lignes = [f"{n}. {i['name']} ({lieu(i)}) : {fr(i[cle])}{' ' + unite if unite else ''}"
              for n, i in enumerate(top, 1)]
    fiches = [fiche(i) for i in top]
    ok = autorises(fiches, [])
    retour = ""
    for essai in range(1, MAX_TRIES + 1):
        user = (f"CLASSEMENT (déjà calculé, ne le répète pas) : {titre}\n" + "\n".join(lignes)
                + f"\n\nFICHES DES 10 STATIONS :\n{json.dumps(fiches, ensure_ascii=False)}\n\n"
                "Rédige l'accompagnement du classement. Format JSON : "
                '{"excerpt": "... (110 à 160 caractères)", "intro": "un paragraphe de 250 à 450 caractères qui présente le critère et ce que le classement montre", '
                '"analyse": ["2 ou 3 paragraphes de 250 à 500 caractères qui commentent le classement : écarts, stations qui se démarquent, '
                'ce que ces chiffres signifient pour choisir ses vacances d\'été, en citant uniquement des stations du classement"]}'
                + (f"\n\nProblèmes du dernier essai, à corriger : {retour}" if retour else ""))
        try:
            d = json_de(appel(SYSTEME, user, mock, "article"))
        except Exception as e:
            retour = f"réponse illisible ({e})"
            print(f"Essai {essai} : {retour}", file=sys.stderr)
            continue
        ana = d.get("analyse") or []
        texte = "\n".join([d.get("excerpt", ""), d.get("intro", "")] + ana)
        pb = controle_nombres(texte, ok) + controle_forme([texte])
        if not 2 <= len(ana) <= 3 or any(not 150 <= len(p) <= 650 for p in ana + [d.get("intro", "")]):
            pb.append("intro puis 2 ou 3 paragraphes d'analyse de 150 à 650 caractères")
        if not 90 <= len(d.get("excerpt", "")) <= 190:
            pb.append("excerpt de 110 à 160 caractères")
        noms_top = {i["name"] for i in top}
        autres = [i["name"] for i in ITEMS if i["name"] not in noms_top and len(i["name"]) >= 6
                  and re.search(r"(?<![\w-])" + re.escape(i["name"]) + r"(?![\w-])", texte)]
        if autres:
            pb.append("stations hors classement citées : " + ", ".join(autres[:5]))
        if not pb:
            pb = relecture(fiches, texte + "\n\nCLASSEMENT :\n" + "\n".join(lignes), {}, mock, "article")
        if not pb:
            return {"title": titre, "date": date.today().isoformat(), "excerpt": d["excerpt"].strip(),
                    "paragraphs": [d["intro"].strip()] + lignes + [p.strip() for p in ana],
                    "topic": f"{cle}|{portee}", "ia": True}
        retour = " ; ".join(pb)
        print(f"Essai {essai} refusé : {retour}", file=sys.stderr)
    sys.exit("Échec après 3 essais : rien n'est publié.")


# ── Mocks (tests sans clé API) ───────────────────────────────────────────────

def _mock_duel(bon: bool):
    def f():
        a, b2 = _MOCK_PAIR
        p = ("{} et {} se distinguent d'abord par leurs sentiers : {} km autour de la première et {} km autour de la seconde. "
             "Cet écart oriente le choix vers la randonnée ou vers un séjour plus varié selon vos envies de vacances.")
        pa = p.format(a["name"], b2["name"], fr(a["rando_km"]), fr(b2["rando_km"]))
        paras = [pa] * 4 + ["Si votre priorité est la randonnée, choisissez la station qui compte le plus de kilomètres de sentiers autour d'elle ; si vous préférez varier les sorties, comparez aussi leurs activités et leurs lacs avant de réserver."]
        if not bon:
            paras[1] = paras[1] + " Elle compte aussi 9999 km de pistes cyclables."
        return json.dumps({"title": f"{a['name']} ou {b2['name']} : laquelle choisir pour l'été ?",
                           "intro": f"Randonnée, lacs, activités et hébergements : {a['name']} et {b2['name']} comparées chiffres à l'appui.",
                           "paragraphs": paras}, ensure_ascii=False)
    return f


_MOCK_PAIR: tuple = ()
_MOCK_TOP: list = []


def _mock_article(bon: bool) -> str:
    t = _MOCK_TOP
    p = (f"{t[0]['name']} arrive en tête de ce classement, devant {t[1]['name']} et {t[2]['name']}. "
         "Le critère retenu permet de repérer, d'un coup d'œil, les destinations les mieux dotées pour préparer des vacances d'été en montagne.")
    a1 = (f"En haut du classement, {t[0]['name']} fait la différence avec {fr(t[0]['rando_km'])} km de sentiers, "
          f"contre {fr(t[1]['rando_km'])} km pour {t[1]['name']}. Cet écart suffit à placer la première station nettement devant les autres.")
    if not bon:
        a1 += " Elle accueille aussi 12345 randonneurs par jour."
    a2 = (f"Plus bas, {t[9]['name']} ferme la liste des dix premières. Comparer ces stations entre elles aide à choisir selon ses envies : "
          "beaucoup de sentiers pour randonner, ou une offre plus variée autour des lacs et des activités.")
    return json.dumps({"excerpt": "Les dix stations les mieux dotées, chiffres à l'appui, pour préparer vos vacances d'été en montagne.",
                       "intro": p, "analyse": [a1, a2]}, ensure_ascii=False)
MOCKS = {("duel", "ok"): _mock_duel(True), ("duel", "bad"): _mock_duel(False),
         ("relecture-duel", "ok"): lambda: '{"verdict": "ok", "problemes": []}',
         ("relecture-duel", "bad"): lambda: '{"verdict": "ok", "problemes": []}',
         ("article", "ok"): lambda: _mock_article(True), ("article", "bad"): lambda: _mock_article(False),
         ("relecture-article", "ok"): lambda: '{"verdict": "ok", "problemes": []}',
         ("relecture-article", "bad"): lambda: '{"verdict": "ok", "problemes": []}'}


# ── Programme principal ──────────────────────────────────────────────────────

def main() -> int:
    global _MOCK_PAIR
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["duel", "article"])
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--pair")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--mock", choices=["ok", "bad"])
    a = ap.parse_args()

    if a.mode == "duel":
        if a.list:
            for sc, x, y in candidats()[:15]:
                print(f"{sc:6.2f}  {x['name']} / {y['name']}  ({x['pays']})")
            return 0
        if a.pair:
            n1, n2 = [s.strip() for s in a.pair.split("|")]
            x = next(i for i in ITEMS if i["name"] == n1)
            y = next(i for i in ITEMS if i["name"] == n2)
        else:
            c = candidats()
            if not c:
                sys.exit("Aucune paire candidate.")
            _, x, y = c[0]
        _MOCK_PAIR = (x, y)
        print(f"Paire : {x['name']} / {y['name']}")
        duel = rediger_duel(x, y, a.mock)
        print(json.dumps(duel, ensure_ascii=False, indent=1))
        if not a.dry_run:
            data = load_json(DUELS_IA, [])
            data.append(duel)
            save_json(DUELS_IA, data)
    else:
        if a.list:
            for _, cle, portee in sujets_disponibles()[:15]:
                print(titre_classement(cle, portee))
            return 0
        suj = sujets_disponibles()
        if not suj:
            sys.exit("Plus de sujet de classement disponible.")
        _, cle, portee = suj[0]
        print(f"Sujet : {titre_classement(cle, portee)}")
        _MOCK_TOP[:] = classement(cle, portee)
        art = rediger_article(cle, portee, a.mock)
        print(json.dumps(art, ensure_ascii=False, indent=1))
        if not a.dry_run:
            data = load_json(ARTICLES_IA, [])
            data.append(art)
            save_json(ARTICLES_IA, data)
    return 0


if __name__ == "__main__":
    sys.exit(main())

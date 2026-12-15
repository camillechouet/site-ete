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
        if v >= 50:  # arrondis à la dizaine / centaine, pour « près de 300 km », « plus de 3 800 m »
            out |= {str(int(round(v, -1))), str(int(math.floor(v / 10) * 10)), str(int(math.ceil(v / 10) * 10))}
        if v >= 500:
            out |= {str(int(round(v, -2))), str(int(math.floor(v / 100) * 100)), str(int(math.ceil(v / 100) * 100))}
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


TICS = ["il est important de noter", "il convient de", "en résumé", "en conclusion", "n'hésitez pas", "véritable",
        "incontournable", "paradis", "joyau", "au cœur de", "plongez", "que vous soyez", "riche offre", "offre variée",
        "dans un rayon de", "force est de constater", "se démarque", "s'impose comme", "rapport de", "écart de",
        "nous avons testé", "j'y suis", "les habitués", "idéal pour les familles", "idéal pour les enfants"]


def controle_forme(textes: list[str], max_nombres: int = 14) -> list[str]:
    pb = []
    tout = "\n".join(textes)
    for t in textes:
        if re.search(r"<[a-zA-Z/]|[*_#]{2,}|^#", t, re.M):
            pb.append("HTML ou mise en forme markdown interdits")
        if re.search(r"€|euro|tarif|prix", t, re.I):
            pb.append("aucune mention de prix")
        if re.search(r"\b20[2-3]\d\b", t):
            pb.append("aucune année ni date")
    if re.search(r"[—–]", tout):
        pb.append("pas de tiret long")
    bas = tout.lower()
    trouves = [t for t in TICS if t in bas]
    if trouves:
        pb.append("formules interdites : " + ", ".join(trouves))
    if len(nombres(tout)) > max_nombres:
        pb.append(f"trop de chiffres (maximum {max_nombres} différents) : garder les plus parlants")
    return sorted(set(pb))


SYSTEME = """Tu écris pour MountainSummer, un site français de conseils pour choisir sa station de montagne en ÉTÉ. Le texte doit se lire comme écrit à la main par un passionné de montagne qui connaît bien ses chiffres : naturel, direct, vivant, jamais scolaire.

FAITS : tu n'utilises QUE les fiches JSON et le bloc CALCULS fournis. Aucune autre connaissance : pas de noms de sentiers, lacs, sommets, remontées, restaurants, hôtels, personnes, événements ni dates qui ne figurent pas dans les fiches. N'invente AUCUN vécu : pas de « nous avons testé », « j'y suis allé », « les habitués disent », pas d'ambiance, pas de météo, pas de prix, pas de difficulté, pas de qualité de l'eau, pas de « idéal pour les familles/enfants ». Si une information manque, choisis un autre angle.
CHIFFRES : peu de chiffres, les plus parlants seulement. Tu peux arrondir (« près de 300 km », « une trentaine de lacs », « plus de 3 800 m ») ou dire « presque deux fois plus » en t'aidant de CALCULS. Jamais de « rapport de », « écart de », ni de série de chiffres alignés. Les « activités » se comptent comme des activités (jamais « sites » ni « lieux »).
STYLE : phrases de longueurs variées, certaines courtes. Va droit au but. Les paragraphes ne doivent PAS suivre le même schéma (pas de « X compte... Y compte... » répété). Tu as le droit de poser une question, de nuancer, de trancher. Vouvoiement ou tournure impersonnelle. Pas de liste, pas de HTML, pas de markdown, pas d'emoji, pas de tiret long (— ou –) ni de deux-points en série.
À ÉVITER ABSOLUMENT (tics d'IA) : « il est important de noter », « il convient de », « en résumé », « en conclusion », « n'hésitez pas », « véritable », « incontournable », « paradis », « joyau », « au cœur de », « plongez », « que vous soyez », « riche offre », « offre variée », « dans un rayon de », « force est de constater », « se démarque », « s'impose comme ».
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


def en_mots(r: float) -> str:
    if r < 1.12:
        return "quasi à égalité"
    if r < 1.3:
        return "un peu plus"
    if r < 1.45:
        return "environ un tiers de plus"
    if r < 1.7:
        return "environ une fois et demie plus"
    if r < 2.3:
        return "environ deux fois plus"
    if r < 3.3:
        return "environ trois fois plus"
    return "bien plus"


def calculs_duel(x: dict, y: dict) -> dict:
    c = {}
    for k in ("rando_km", "vtt_km", "lacs_15km", "activites", "nautique", "hebergements", "alt_max", "remontees"):
        vx, vy = x.get(k), y.get(k)
        if isinstance(vx, (int, float)) and isinstance(vy, (int, float)):
            c[k] = {"écart": round(abs(vx - vy), 1), "devant": x["name"] if vx > vy else (y["name"] if vy > vx else "égalité")}
            if min(vx, vy) > 0 and vx != vy:
                c[k]["formulation"] = en_mots(max(vx, vy) / min(vx, vy))
    return c


def extras_calculs(c: dict) -> list:
    return [v.get("écart") for v in c.values() if v.get("écart") is not None]


ANGLES_DUEL = [
    "Pars de la vraie question d'un vacancier qui hésite entre les deux, puis donne ton verdict assez tôt.",
    "Pars de la différence la plus frappante entre les deux stations, puis nuance avec ce qui les rapproche.",
    "Commence par ce qu'elles ont en commun, puis explique ce qui fait pencher la balance d'un côté ou de l'autre.",
    "Raconte la comparaison comme un conseil donné à un ami : à qui conseiller l'une, à qui conseiller l'autre.",
]


def rediger_duel(x: dict, y: dict, mock) -> dict:
    fx, fy = fiche(x), fiche(y)
    calc = calculs_duel(x, y)
    ok = autorises([fx, fy], extras_calculs(calc))
    retour = ""
    for essai in range(1, MAX_TRIES + 1):
        angle = ANGLES_DUEL[date.today().isocalendar()[1] % len(ANGLES_DUEL)]
        user = (f"FICHE A :\n{json.dumps(fx, ensure_ascii=False)}\n\nFICHE B :\n{json.dumps(fy, ensure_ascii=False)}\n\n"
                f"CALCULS :\n{json.dumps(calc, ensure_ascii=False)}\n\n"
                f"Écris le comparatif d'été « {x['name']} ou {y['name']} ». Angle : {angle} "
                "Au maximum une dizaine de chiffres différents dans tout le texte. Format JSON : "
                '{"title": "... (50 à 75 caractères, contient les deux noms, tourné comme une vraie question de vacancier)", '
                '"intro": "... (110 à 160 caractères, donne envie de lire, sans répéter le titre)", '
                '"paragraphs": ["3 à 5 paragraphes de 200 à 650 caractères, de forme différente les uns des autres. '
                'Le dernier tranche : à qui convient l\'une, à qui convient l\'autre, en s\'appuyant sur les fiches"]}'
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
        if not 3 <= len(paras) <= 5 or any(not 150 <= len(p) <= 800 for p in paras):
            pb.append("3 à 5 paragraphes de 150 à 800 caractères")
        debuts = [" ".join(p.split()[:2]).lower() for p in paras]
        if len(set(debuts)) < len(debuts):
            pb.append("deux paragraphes commencent par les mêmes mots : varier la construction")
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
                "Écris l'accompagnement du classement comme un article de blog écrit à la main : une accroche qui donne envie, puis une analyse qui raconte ce que le classement révèle (surprises, régions qui dominent, ce que cela change pour choisir ses vacances). Peu de chiffres : le classement les donne déjà. Format JSON : "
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
        pb = controle_nombres(texte, ok) + controle_forme([texte], 8)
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
        paras = [pa, f"Côté lacs, {b2['name']} compte {b2['lacs_15km']} plans d'eau à proximité, {a['name']} en compte {a['lacs_15km']} : de quoi organiser des journées baignade ou promenade selon la station retenue pour vos vacances.",
                 f"Pour les hébergements, comptez {a['hebergements']} adresses autour de {a['name']} contre {b2['hebergements']} autour de {b2['name']}, un point à regarder si vous réservez tard dans la saison.","Si votre priorité est la randonnée, choisissez la station qui compte le plus de kilomètres de sentiers autour d'elle ; si vous préférez varier les sorties, comparez aussi leurs activités et leurs lacs avant de réserver."]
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

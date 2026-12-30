#!/usr/bin/env python3
"""
build.py — moteur de site annuaire (aucune dépendance, Python 3.9+)

Lit  : config.json, data/items.json, data/duels.json (facultatif), data/articles.json (facultatif)
Écrit: dist/  (site statique prêt à publier : accueil, fiches, liste, duels, articles, sitemap, robots, 404, mentions légales)

Utilisation :
    python3 scripts/build.py            # construit dist/
    python3 scripts/build.py --check    # construit puis vérifie les liens internes
"""
from __future__ import annotations
import argparse
import html
import json
import math
import re
import shutil
import sys
import unicodedata
from datetime import date
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
TODAY = date.today().isoformat()


# ── Utilitaires ──────────────────────────────────────────────────────────────

def esc(s) -> str:
    return html.escape("" if s is None else str(s), quote=True)


def slugify(name: str) -> str:
    s = unicodedata.normalize("NFD", name.lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s or "fiche"


def load_json(path: Path, default):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def fmt_num(v) -> str:
    if v is None or v == "":
        return "–"
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    if isinstance(v, int):
        return f"{v:,}".replace(",", " ")
    return str(v)


def fmt_field(f: dict, v) -> str:
    if v is None or v == "":
        return "–"
    unit = f.get("unit", "")
    txt = fmt_num(v)
    if not unit:
        return txt
    return f"{txt} {unit}"


def write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


# ── Chargement ───────────────────────────────────────────────────────────────

CFG = load_json(ROOT / "config.json", {})
SITE = CFG["site"]
VOC = CFG["vocab"]
FIELDS = CFG.get("fields", [])
RATING = CFG.get("rating")
GROUP_KEY = CFG.get("group_key")
REGION_KEY = CFG.get("region_key")
BASE = SITE["domain"].rstrip("/")


def load_items() -> list[dict]:
    items = load_json(ROOT / "data" / "items.json", [])
    dt = load_json(ROOT / "data" / "datatourisme.json", {})
    for it in items:  # activités : maximum entre OpenStreetMap et DATAtourisme
        n = (dt.get(it["name"]) or {}).get("activites")
        if n is not None:
            it["activites"] = max(int(it.get("activites") or 0), n)
    groupes = {"act_parapente": ["parapente"], "act_luge": ["luge"], "act_tyro": ["tyrolienne", "accrobranche"],
               "act_via": ["via ferrata", "escalade"], "act_vtt": ["vtt", "bike park"], "act_rafting": ["rafting", "canyoning"]}
    for it in items:  # types d'activités comptées par DATAtourisme (data/datatourisme.json, champ « termes »)
        t = dt.get(it["name"], {}).get("termes")
        if t:
            for cle, termes in groupes.items():
                it[cle] = sum(t.get(x, 0) for x in termes)
    bp = load_json(ROOT / "data" / "bikepark.json", {})  # bike park : chiffres relevés sur les sites officiels et la presse, avec source
    for it in items:
        if it["name"] in bp:
            for cle in ("bp_km", "bp_dh_km", "bp_pistes_dh"):
                if cle in bp[it["name"]]:
                    it[cle] = bp[it["name"]][cle]
            it["bp_note"] = bp[it["name"]].get("note", "")
            it["bp_source"] = bp[it["name"]].get("source", "")
    alt = load_json(ROOT / "data" / "altitude.json", {})
    rem = load_json(ROOT / "data" / "remontees.json", {"stations": {}})["stations"]
    for it in items:  # altitude du village et remontées mécaniques (data/altitude.json, data/remontees.json)
        if it["name"] in alt:
            it["alt_min"] = alt[it["name"]]
        if it["name"] in rem:
            it["remontees"] = rem[it["name"]].get("n", 0)
    eau = load_json(ROOT / "data" / "eau.json", {"stations": {}})["stations"]
    for it in items:  # points d'eau à 15 km : rivières et zones de baignade (data/eau.json)
        e = eau.get(it["name"])
        if e:
            it["eau_riv"] = e.get("rivieres", 0)
            it["eau_baig"] = e.get("baignade", 0)
    seen: dict[str, int] = {}
    for it in items:
        base = slugify(it["name"])
        n = seen.get(base, 0)
        seen[base] = n + 1
        it["slug"] = base if n == 0 else f"{base}-{n + 1}"
    return items


def _fr(n) -> str:
    """Nombre à la française : 1 234 (espace insécable fine)."""
    return f"{int(round(n)):,}".replace(",", "\u202f")


def _quantile(vals: list, q: float) -> float:
    v = sorted(vals)
    return v[min(len(v) - 1, int(len(v) * q))] if v else 0


def add_auto_points(items: list[dict]) -> None:
    """Points forts et résumé générés à partir des chiffres mesurés (jamais inventés).
    Un critère est « fort » s'il fait partie du quart supérieur de toutes les stations."""
    if not any("rando_km" in it for it in items):
        return
    seuil = {k: _quantile([it[k] for it in items if isinstance(it.get(k), (int, float))], 0.75)
             for k in ("rando_km", "vtt_km", "lacs_15km", "nautique", "hebergements")}
    seuil["activites"] = max(3, _quantile([it["activites"] for it in items if it.get("activites")], 0.5))
    seuil["alt_max"] = _quantile([it["alt_max"] for it in items if isinstance(it.get("alt_max"), (int, float))], 0.9)
    modeles = {
        "rando_km": lambda v: f"{_fr(v)} km de sentiers de randonnée à moins de 6 km",
        "vtt_km": lambda v: f"{_fr(v)} km de sentiers et pistes VTT à proximité",
        "lacs_15km": lambda v: f"{_fr(v)} lacs dans un rayon de 15 km",
        "nautique": lambda v: f"{_fr(v)} sites de baignade et de sports nautiques à moins de 15 km",
        "activites": lambda v: f"{_fr(v)} activités de plein air référencées (tyrolienne, luge, parc d'aventure…)",
        "alt_max": lambda v: f"Haute altitude : jusqu'à {_fr(v)} m",
        "hebergements": lambda v: f"{_fr(v)} hébergements (hôtels, chalets, campings…) à moins de 8 km",
    }
    for it in items:
        if it.get("points"):
            continue
        forts = []
        for k, fn in modeles.items():
            v = it.get(k)
            if not isinstance(v, (int, float)) or v <= 0 or v < seuil[k]:
                continue
            if k in ("lacs_15km", "nautique") and v < 5:
                continue
            forts.append((v / seuil[k], k, fn(v)))
        forts.sort(reverse=True)
        it["points"] = [t for _, _, t in forts[:4]]
        if it["points"] and not it.get("summary"):
            reg = f" ({it['region']})" if it.get("region") else ""
            it["summary"] = f"{it['name']}{reg} : " + " ; ".join(t[0].lower() + t[1:] for t in it["points"][:2]) + "."


# Pondération de la note (somme = 1). Chaque critère est converti en rang (0 à 1) parmi toutes les stations.
POIDS_NOTE = {"rando_km": .25, "vtt_km": .15, "lacs_15km": .15, "activites": .15,
              "hebergements": .10, "nautique": .10, "alt_max": .10}


def _rangs(valeurs: dict) -> dict:
    """Rang en percentile (0 à 1) de chaque valeur ; les ex æquo partagent le rang moyen."""
    ordre = sorted(valeurs.values())
    n = len(ordre)
    out = {}
    for k, v in valeurs.items():
        bas = sum(1 for x in ordre if x < v)
        egal = sum(1 for x in ordre if x == v)
        out[k] = (bas + (egal - 1) / 2) / max(1, n - 1)
    return out


def add_auto_score(items: list[dict]) -> None:
    """Note sur 5 calculée à partir des mesures : moyenne pondérée des rangs, puis étalée de 2,5 à 4,9.
    Les activités sont classées séparément pour la France (DATAtourisme) et le reste (OpenStreetMap seul)."""
    if not RATING or not any("rando_km" in it for it in items):
        return
    rangs: dict[str, dict] = {}
    for k in POIDS_NOTE:
        if k == "activites":
            for groupe in (True, False):
                vals = {id(it): it[k] for it in items
                        if isinstance(it.get(k), (int, float)) and (it.get("pays") == "France") == groupe}
                rangs.setdefault(k, {}).update(_rangs(vals))
        else:
            rangs[k] = _rangs({id(it): it[k] for it in items if isinstance(it.get(k), (int, float))})
    brut = {}
    for it in items:
        tot = poids = 0.0
        for k, w in POIDS_NOTE.items():
            r = rangs[k].get(id(it))
            if r is not None:
                tot += w * r
                poids += w
        if poids >= .5:
            brut[id(it)] = tot / poids
    finaux = _rangs(brut)
    for it in items:
        if id(it) in finaux and it.get(RATING["key"]) is None:
            it[RATING["key"]] = round(2.5 + 2.4 * finaux[id(it)], 1)


ITEMS = load_items()
add_auto_points(ITEMS)
add_auto_score(ITEMS)
BY_SLUG = {it["slug"]: it for it in ITEMS}


# ── Gabarit commun ───────────────────────────────────────────────────────────

_TH_DEFAULT = {"dark": "#0b1f4d", "acc": SITE.get("color", "#1d4ed8"), "header_bg": "#ffffff", "brand": "#14213d",
               "nav": "#5b6478", "chip_bg": "#eef2ff", "chip_fg": "#1e3a8a", "bg": "#f6f7fb", "fg": "#14213d",
               "icon_bg": SITE.get("color", "#1d4ed8"), "icon_fg": "#ffffff", "hero_fg": "#ffffff", "hero_from": SITE.get("color", "#1d4ed8"),
               "fsel_bg": "rgba(255,255,255,.16)", "fsel_bd": "rgba(255,255,255,.4)", "rule": "#e4e7ef", "line": "#e4e7ef"}
TH = {**_TH_DEFAULT, **CFG.get("theme", {})}
ASSETS = ROOT / "assets"


def _brand_html() -> str:
    parts = SITE.get("name_parts")
    name = (f'<span>{esc(parts[0])}<span class="b2">{esc(parts[1])}</span></span>' if parts and len(parts) == 2
            else f'<span>{esc(SITE["name"])}</span>')
    if (ASSETS / "logo-pin.png").is_file():
        return f'<img src="/logo-pin.png" alt="" width="26" height="32">{name}'
    return name


def _icon_link() -> str:
    if (ASSETS / "favicon.png").is_file():
        return '<link rel="icon" type="image/png" href="/favicon.png">'
    return ("<link rel=\"icon\" href=\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'%3E"
            f"%3Crect width='16' height='16' rx='4' fill='%23{TH['icon_bg'].lstrip('#')}'/%3E%3C/svg%3E\">")


BRAND_HTML = _brand_html()
ICON_LINK = _icon_link()

CSS = """
:root{--c:%(color)s;--dark:%(dark)s;--acc:%(acc)s;--hbg:%(hbg)s;--brand:%(brand)s;--navc:%(navc)s;--chipbg:%(chipbg)s;--chipfg:%(chipfg)s;--herofg:%(herofg)s;--herofrom:%(herofrom)s;--fselbg:%(fselbg)s;--fselbd:%(fselbd)s;--rule:%(rule)s;--bg:%(bg)s;--fg:%(fg)s;--mut:#5b6478;--card:#fff;--line:%(line)s;--r:14px}
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%%}
body{margin:0;font:16px/1.55 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;color:var(--fg);background:var(--bg)}
a{color:var(--c)}img{max-width:100%%}
.wrap{max-width:1040px;margin:0 auto;padding:0 16px}
header.top{background:var(--hbg);border-bottom:2px solid var(--rule);position:sticky;top:0;z-index:5}
header.top .wrap{display:flex;align-items:center;justify-content:space-between;height:56px}
.brand{display:flex;align-items:center;gap:8px;font-weight:800;font-size:1.15rem;color:var(--brand);text-decoration:none}
nav a{white-space:nowrap;margin-left:16px;text-decoration:none;color:var(--navc);font-weight:600;font-size:.95rem}
nav a:hover{color:var(--acc)}
.brand .b2{color:var(--acc)}.brand img{display:block}
.hero{background:linear-gradient(135deg,var(--herofrom),var(--dark));color:var(--herofg);padding:36px 0 40px}
.hero h1{margin:0 0 8px;font-size:clamp(1.6rem,5vw,2.3rem);line-height:1.2}
.hero p{margin:0 0 20px;opacity:.92}
.search{display:flex;gap:8px;flex-wrap:wrap}
.search input,.search select{padding:12px 14px;border-radius:10px;border:0;font:inherit;min-width:0}
.search input{flex:1 1 220px}.search select{flex:0 1 auto}
.filters{display:flex;gap:8px;flex-wrap:wrap;margin:14px 0 0}
.filters select{background:var(--fselbg);color:var(--herofg);border:1px solid var(--fselbd);padding:10px 12px;border-radius:10px;font:inherit}
.filters option{color:#111}
main{padding:24px 0 48px}
h2{font-size:1.35rem;margin:28px 0 12px}
.count{color:var(--mut);margin:0 0 12px;font-size:.95rem}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:14px}
.card{background:var(--card);border:1px solid var(--line);border-radius:var(--r);padding:16px;display:block;text-decoration:none;color:inherit;transition:box-shadow .15s}
.card:hover{box-shadow:0 6px 18px rgba(20,33,61,.1)}
.card h3{margin:0 0 4px;font-size:1.05rem}
.card .thumb{display:block;width:calc(100%% + 32px);margin:-16px -16px 12px;aspect-ratio:16/9;object-fit:cover;border-radius:var(--r) var(--r) 0 0;background:var(--line)}
.card{position:relative}.illu{position:absolute;top:8px;left:8px;background:rgba(0,0,0,.55);color:#fff;font-size:11px;padding:2px 8px;border-radius:99px}.hero-wrap{position:relative}.hero-wrap .hero-photo{margin:0 0 16px}.hero-photo{display:block;width:100%%;max-height:420px;aspect-ratio:16/9;object-fit:cover;border-radius:var(--r);margin:0 0 16px;background:var(--line)}
.card .sub{color:var(--mut);font-size:.88rem;margin-bottom:10px}
.chips{display:flex;gap:6px;flex-wrap:wrap}
.chip{background:var(--chipbg);color:var(--chipfg);border-radius:999px;padding:2px 10px;font-size:.82rem;font-weight:600}
.badge{float:right;background:var(--c);color:#fff;border-radius:8px;padding:2px 8px;font-size:.85rem;font-weight:700}
.panel{background:var(--card);border:1px solid var(--line);border-radius:var(--r);padding:18px;margin:14px 0}
table.facts{width:100%%;border-collapse:collapse}
table.facts th,table.facts td{padding:9px 6px;border-bottom:1px solid var(--line);text-align:left}
table.facts th{color:var(--mut);font-weight:600;width:48%%}
table.vs td:nth-child(2),table.vs td:nth-child(3),table.vs th:nth-child(2),table.vs th:nth-child(3){text-align:center}
.win{background:#dcfce7;font-weight:700}
.btn{display:inline-block;background:var(--c);color:#fff;padding:12px 18px;border-radius:10px;text-decoration:none;font-weight:700;margin:6px 8px 6px 0}
.btn.alt{background:#fff;color:var(--c);border:1px solid var(--c)}
.crumbs{font-size:.88rem;color:var(--mut);margin:0 0 10px}
.crumbs a{color:var(--mut)}
ul.pts{padding-left:20px;margin:8px 0}
.notice{color:var(--mut);font-size:.82rem;margin-top:10px}
footer{border-top:2px solid var(--rule);background:var(--card);padding:22px 0;color:var(--mut);font-size:.9rem}
footer a{color:var(--mut);margin-right:14px}
.az a{display:inline-block;margin:0 10px 6px 0}
.cols{columns:2 240px;column-gap:24px;padding:0;list-style:none}
.cols li{break-inside:avoid;margin:0 0 6px}
@media(max-width:560px){nav a{margin-left:8px;font-size:.82rem}.brand{font-size:1rem}}
""" % {"color": SITE.get("color", "#1d4ed8"), "dark": TH["dark"], "acc": TH["acc"], "hbg": TH["header_bg"],
        "brand": TH["brand"], "navc": TH["nav"], "chipbg": TH["chip_bg"], "chipfg": TH["chip_fg"],
        "bg": TH["bg"], "fg": TH["fg"], "herofg": TH["hero_fg"], "herofrom": TH["hero_from"], "fselbg": TH["fsel_bg"],
        "fselbd": TH["fsel_bd"], "rule": TH["rule"], "line": TH["line"]}


def _with_side_ads(path: str, body: str) -> str:
    """Bons plans à gauche et à droite du contenu, sur toutes les pages (écran large), comme SnowFinder."""
    if "<main" not in body or "sideads" in body or "ads-page" in body:
        return body
    slug = path.strip("/").replace("/", "-") or "home"
    cards = _ad_cards(slug)
    gauche = f'<aside class="ad-col-l" aria-label="Bons plans">{"".join(cards[:1])}</aside>'
    droite = f'<aside class="ad-col-r" aria-label="Bons plans">{"".join(cards[1:2])}<script>(function(){{function u(){{var f=document.querySelector("footer");if(!f)return;var hide=f.getBoundingClientRect().top<window.innerHeight-130;[].slice.call(document.querySelectorAll(".ad-col-l,.ad-col-r")).forEach(function(x){{x.style.visibility=hide?"hidden":""}})}}window.addEventListener("scroll",u,{{passive:true}});window.addEventListener("resize",u);u();}})();</script></aside>'
    body = body.replace("<main>", f'<main class="ads-page">{gauche}<div class="ads-page-main">', 1)
    i = body.rfind("</main>")
    return body[:i] + f"</div>{droite}" + body[i:]


def page(title: str, body: str, path: str, desc: str = "", jsonld: str = "", extra_head: str = "", noindex: bool = False) -> str:
    body = _with_side_ads(path, body)
    navon = lambda k: ' class="on"' if path.startswith(k) else ""
    navrech = ' class="on"' if path in ("/", "/recherche/", "/tous/") or path.startswith("/recherche") else ""
    canon = f"{BASE}{path}"
    gid = SITE.get("analytics_id", "")
    ga = ""
    if gid:
        ga = (f'<script async src="https://www.googletagmanager.com/gtag/js?id={esc(gid)}"></script>'
              f"<script>window.dataLayer=window.dataLayer||[];function gtag(){{dataLayer.push(arguments)}}gtag('js',new Date());gtag('config','{esc(gid)}');</script>")
    robots = '<meta name="robots" content="noindex">' if noindex else ""
    sec = {"rech": path in ("/", "/tous/", "/recherche/"), "act": path.startswith("/articles"), "met": path.startswith("/meteo"), "heb": path.startswith("/hebergement")}
    on = {k: " on" if v else "" for k, v in sec.items()}
    bottom_nav = ('<nav class="sfbn" aria-label="Navigation principale">'
                  f'<a href="/recherche/" class="main{on["rech"]}"><span class="ic">🔍</span><span>Recherche</span></a>'
                  f'<a href="/articles/" class="{on["act"].strip()}"><span class="ic">📰</span><span>Actus</span></a>'
                  f'<a href="/meteo/" class="{on["met"].strip()}"><span class="ic">☀️</span><span>Météo</span></a>'
                  f'<a href="/hebergement/" class="{on["heb"].strip()}"><span class="ic">🛏️</span><span>Hébergement</span></a></nav>')
    return f"""<!doctype html>
<html lang="{esc(SITE.get('lang', 'fr'))}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc or SITE.get('description', ''))}">
<link rel="canonical" href="{esc(canon)}">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin><link href="https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=DM+Serif+Display&display=swap" rel="stylesheet">
<meta name="theme-color" content="{esc(TH['header_bg'] if TH['header_bg'] != '#ffffff' else SITE.get('color', '#1d4ed8'))}">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(desc or SITE.get('description', ''))}">
<meta property="og:type" content="website">
<meta property="og:url" content="{esc(canon)}">
<meta property="og:site_name" content="{esc(SITE['name'])}">
{robots}
{ICON_LINK}
<link rel="manifest" href="/manifest.webmanifest">
<link rel="apple-touch-icon" href="/icon-192.png">
<link rel="stylesheet" href="/style.css">
{extra_head}
{jsonld}
{ga}
</head>
<body>
<header class="top"><div class="hdr-in">
<a class="brand" href="/">{BRAND_HTML}</a>
<nav class="mainnav"><a href="/recherche/"{navrech}><i>🔍</i>Recherche</a><a href="/articles/"{navon('/articles')}><i>📰</i>Actus &amp; bons plans</a><a href="/hebergement/"{navon('/hebergement')}><i>🛏️</i>Hébergement</a><a href="/meteo/"{navon('/meteo')}><i>☀️</i>Météo</a></nav>
<div class="topicons"><a class="topic" href="/comparer/" aria-label="Comparer">⚖️</a><a class="topic" href="/favoris/" aria-label="Mes favoris">⭐ <span id="fav-cnt2"></span></a><button class="topic menu-btn" type="button" aria-label="Menu" aria-expanded="false">☰</button></div>
</div></header>
<div class="drawer" id="drawer"><div class="drawer-in"><button class="drawer-x" type="button" aria-label="Fermer">✕</button><h2>Menu</h2><a href="/">🏠 Accueil</a><a href="/tous/">🏔️ Toutes les {esc(VOC['items'])}</a><a href="/comparer/">⚖️ Comparateur</a><a href="/favoris/">♡ Mes favoris</a><a href="/articles/">📰 Actus &amp; bons plans</a><a href="/hebergement/">🛏️ Hébergement</a><a href="/meteo/">☀️ Météo</a><a href="/partenaires/">🤝 Partenariats</a><a href="/contact/">📧 Nous contacter</a><a href="/mentions-legales/">⚖️ Mentions légales</a></div></div>
<script>(function(){{var d=document.getElementById('drawer'),b=document.querySelector('.menu-btn');function t(o){{d.classList.toggle('open',o);b.setAttribute('aria-expanded',o)}}b.addEventListener('click',function(){{t(true)}});d.addEventListener('click',function(e){{if(e.target===d||e.target.closest('.drawer-x'))t(false)}});document.addEventListener('keydown',function(e){{if(e.key==='Escape')t(false)}})}})();</script>
{body}
<footer style="background:#1b4332;color:rgba(255,255,255,.75);padding:44px 24px 28px;margin-top:60px"><div style="max-width:900px;margin:0 auto">
<div style="display:flex;align-items:center;gap:12px;margin-bottom:24px;justify-content:center">
<div style="background:rgba(255,255,255,.14);border-radius:10px;width:40px;height:40px;display:flex;align-items:center;justify-content:center"><img src="/logo-pin.png" alt="" width="24" height="28" style="display:block"></div>
<div><div style="font-family:'DM Serif Display',serif;font-size:1.3rem;color:white">{esc(SITE['name'])}</div>
<div style="font-size:.7rem;color:rgba(255,255,255,.45);margin-top:1px">Le guide des stations de montagne en été</div></div></div>
<div style="display:flex;justify-content:center;gap:28px;flex-wrap:wrap;margin-bottom:22px;padding-bottom:20px;border-bottom:1px solid rgba(255,255,255,.1)">
<div style="text-align:center"><div style="font-family:'DM Serif Display',serif;font-size:1.5rem;color:white">{len(ITEMS)}</div><div style="font-size:.66rem;color:rgba(255,255,255,.4);text-transform:uppercase;letter-spacing:.05em">Stations</div></div>
<div style="text-align:center"><div style="font-family:'DM Serif Display',serif;font-size:1.5rem;color:white">{len({it.get('pays') for it in ITEMS if it.get('pays')})}</div><div style="font-size:.66rem;color:rgba(255,255,255,.4);text-transform:uppercase;letter-spacing:.05em">Pays</div></div>
<div style="text-align:center"><div style="font-family:'DM Serif Display',serif;font-size:1.5rem;color:white">Chaque jour</div><div style="font-size:.66rem;color:rgba(255,255,255,.4);text-transform:uppercase;letter-spacing:.05em">Météo</div></div>
<div style="text-align:center"><div style="font-family:'DM Serif Display',serif;font-size:1.5rem;color:white">100%</div><div style="font-size:.66rem;color:rgba(255,255,255,.4);text-transform:uppercase;letter-spacing:.05em">Gratuit</div></div></div>
<div style="display:flex;justify-content:center;gap:18px;flex-wrap:wrap;margin-bottom:16px;font-size:.82rem">
<a href="/" style="color:rgba(255,255,255,.55);text-decoration:none">Accueil</a><a href="/tous/" style="color:rgba(255,255,255,.55);text-decoration:none">Toutes les {esc(VOC['items'])}</a><a href="/comparer/" style="color:rgba(255,255,255,.55);text-decoration:none">Comparateur</a><a href="/meteo/" style="color:rgba(255,255,255,.55);text-decoration:none">Météo</a><a href="/hebergement/" style="color:rgba(255,255,255,.55);text-decoration:none">Hébergements</a><a href="/articles/" style="color:rgba(255,255,255,.55);text-decoration:none">Actus &amp; bons plans</a><a href="/favoris/" style="color:rgba(255,255,255,.55);text-decoration:none">Mes favoris</a><a href="/partenaires/" style="color:rgba(255,255,255,.55);text-decoration:none">Partenariats</a><a href="/contact/" style="color:rgba(255,255,255,.55);text-decoration:none">Contact</a><a href="/mentions-legales/" style="color:rgba(255,255,255,.55);text-decoration:none">Mentions légales</a></div>
<p class="notice" style="color:rgba(255,255,255,.5);text-align:center">{esc(CFG.get('legal', {}).get('affiliate_notice', ''))}</p>
<p class="notice" style="color:rgba(255,255,255,.5);text-align:center">{esc(CFG.get('legal', {}).get('data_notice', ''))}</p>
</div></footer>
{bottom_nav}
<script src="/fav.js" defer></script>
<script src="/pays.js" defer></script>
<script src="/sejour.js?v=1" defer data-season="summer" data-accent="#2d6a4f"></script>
<script>document.addEventListener("DOMContentLoaded",function(){{try{{var n=JSON.parse(localStorage.getItem("ms-fav")||"[]").length;var e=document.getElementById("fav-cnt");if(e&&n)e.textContent="("+n+")";var e2=document.getElementById("fav-cnt2");if(e2&&n)e2.textContent=n}}catch(x){{}}}});</script>
<script>if("serviceWorker"in navigator)navigator.serviceWorker.register("/sw.js")</script>
</body></html>
"""


def ld(obj: dict) -> str:
    return '<script type="application/ld+json">' + json.dumps(obj, ensure_ascii=False) + "</script>"


def breadcrumb_ld(trail: list[tuple[str, str]]) -> str:
    return ld({
        "@context": "https://schema.org", "@type": "BreadcrumbList",
        "itemListElement": [{"@type": "ListItem", "position": i + 1, "name": n, "item": f"{BASE}{p}"} for i, (n, p) in enumerate(trail)],
    })


# ── Briques ──────────────────────────────────────────────────────────────────

def item_url(it: dict) -> str:
    return f"/{it['slug']}/"


def rating_badge(it: dict) -> str:
    if not RATING or it.get(RATING["key"]) is None:
        return ""
    return f'<span class="badge" title="Note MountainSummer">⭐ {esc(it[RATING["key"]])}/5</span>'


def sub_line(it: dict) -> str:
    parts = [it.get(k) for k in (REGION_KEY,) if k and it.get(k)]
    out: list[str] = []
    for p in parts:
        if not any(p in o or o in p for o in out):
            out.append(p)
    return " · ".join(out)


def item_photo(it: dict) -> str:
    """Chemin web de la photo d'une station (assets/img/<slug>1.jpg ; les trous de numérotation sont acceptés)."""
    for n in (1, 2, 3):
        if (ASSETS / "img" / f"{it['slug']}{n}.jpg").is_file():
            return f"/img/{it['slug']}{n}.jpg"
    return ""


def item_photos(it: dict) -> list:
    """Photos du carrousel de la fiche : les photos propres de la station, sinon une photo d'illustration."""
    out = [f"/img/{it['slug']}{n}.jpg" for n in (1, 2, 3) if (ASSETS / "img" / f"{it['slug']}{n}.jpg").is_file()]
    return out or ([secours_photo(it)] if secours_photo(it) else [])


def secours_photo(it: dict) -> str:
    """Photo d'illustration (paysage d'été générique) pour une station sans photo propre ; choix stable par station."""
    d = ASSETS / "img" / "secours"
    files = sorted(f.name for f in d.glob("secours-*.jpg")) if d.is_dir() else []
    if not files:
        return ""
    k = sum(ord(c) * (i + 7) for i, c in enumerate(it["slug"])) % len(files)
    return f"/img/secours/{files[k]}"


CARTE_PRESENCE = {
    "bp_km": ("🚵", "Bike park"), "eau_baig": ("🏊", "Baignade"), "eau_riv": ("🏞️", "Rivières"),
    "act_tyro": ("🎢", "Tyrolienne"), "act_luge": ("🛷", "Luge d'été"), "act_parapente": ("🪂", "Parapente"),
    "act_via": ("🧗", "Via ferrata"), "remontees": ("🚠", "Remontées"),
}


def chip_texte(f: dict, v) -> str:
    """Puce de carte : pour les activités, seulement leur présence (émoji + nom) ; sinon la valeur formatée."""
    if f["key"] in CARTE_PRESENCE:
        ic, nom = CARTE_PRESENCE[f["key"]]
        return f"{ic} {nom}"
    return fmt_field(f, v)


BIKEPARK_DATA = load_json(ROOT / "data" / "bikepark.json", {})


def activites_flags(it: dict) -> dict:
    """Activités présentes à partir des données (DATAtourisme et bikepark.json) : seulement si recensées."""
    termes = (DT_DATA.get(it["name"]) or {}).get("termes") or {}
    return {
        "bike": bool(BIKEPARK_DATA.get(it["name"])) or termes.get("bike park", 0) > 0,
        "tyro": termes.get("tyrolienne", 0) > 0,
        "luge": termes.get("luge", 0) > 0,
    }


def card_chips(it: dict, n: int = 5) -> list[str]:
    """Puces de la vignette : km et altitude, puis bike park, tyrolienne, luge d'été, si recensés."""
    out = []
    if it.get("rando_km"):
        out.append(f"🥾 {_fr(it['rando_km'])} km")
    if it.get("alt_max"):
        out.append(f"⛰ {_fr(it['alt_max'])} m")
    f = activites_flags(it)
    if f["bike"]:
        out.append("🚵 Bike park")
    if f["tyro"]:
        out.append("🎢 Tyrolienne")
    if f["luge"]:
        out.append("🛷 Luge d'été")
    return out[:n]


ACTIVITES_FILTRES = [("luge", "🛷", "Luge d'été"), ("tyro", "🎢", "Tyrolienne / accrobranche"), ("vtt", "🚵", "Bike park / VTT"),
                     ("via", "🧗", "Via ferrata / escalade"), ("parapente", "🪂", "Parapente"), ("rafting", "🛶", "Rafting / canyoning"), ("baignade", "🏊", "Baignade à 15 km")]
SEUILS = [("Altitude", [("alt_max", "Sommet", "m", [1500, 2000, 2500, 3000]), ("alt_min", "Village", "m", [1000, 1300, 1600, 1900])]),
          ("Randonnée et VTT", [("rando_km", "Sentiers de randonnée", "km", [50, 100, 150, 250]), ("vtt_km", "Itinéraires VTT", "km", [10, 30, 60, 100])]),
          ("Lacs et rivières", [("lacs_15km", "Lacs à moins de 15 km", "", [1, 5, 10, 20]), ("eau_riv", "Rivières à moins de 15 km", "", [1, 3])]),
          ("Sur place", [("remontees", "Remontées à moins de 10 km", "", [1, 5, 15, 30]), ("hebergements", "Hébergements autour", "", [20, 50, 100, 200])])]
TRIS = [("rating", "Mieux notées"), ("alt_max", "Sommet le plus haut"), ("alt_min", "Village le plus haut"), ("rando_km", "Le plus de km de randonnée"),
        ("vtt_km", "Le plus de km de VTT"), ("lacs_15km", "Le plus de lacs autour"), ("remontees", "Le plus de remontées"),
        ("hebergements", "Le plus d'hébergements"), ("route", "Temps de route (ville choisie)"), ("photo", "Avec photo d'abord"), ("name", "A → Z")]


def activites_de(it: dict) -> list:
    """Activités réellement recensées pour la station (rien n'est supposé)."""
    f = activites_flags(it)
    cles = {"luge": f["luge"] or it.get("act_luge"), "tyro": f["tyro"] or it.get("act_tyro"), "vtt": f["bike"] or it.get("act_vtt"),
            "via": it.get("act_via"), "parapente": it.get("act_parapente"), "rafting": it.get("act_rafting"), "baignade": it.get("eau_baig")}
    return [k for k, _, _ in ACTIVITES_FILTRES if cles.get(k)]


def card_box(it: dict) -> str:
    def n(k, unite=""):
        v = it.get(k)
        return "–" if v is None else f"{_fr(v)}{unite}"
    if it.get("alt_min") is not None and it.get("alt_max") is not None:
        alt = f"<span>⛰ Village <b>{n('alt_min', ' m')}</b></span><span>Sommet <b>{n('alt_max', ' m')}</b></span>"
    else:
        alt = f"<span>⛰ Sommet <b>{n('alt_max', ' m')}</b></span>"
    acts = activites_de(it)
    ligne = "".join(f'<span class="chip">{ic} {lab.split(" / ")[0].replace(" à 15 km", "")}</span>' for k, ic, lab in ACTIVITES_FILTRES if k in acts)
    return (f'<div class="vb"><div class="vb-alt">{alt}</div><div class="vb-grid">'
            f'<div><b>{n("rando_km", " km")}</b><small>🥾 Rando</small></div><div><b>{n("vtt_km", " km")}</b><small>🚵 VTT</small></div>'
            f'<div><b>{n("lacs_15km")}</b><small>💧 Lacs 15 km</small></div><div><b>{n("remontees")}</b><small>🚠 Remontées</small></div></div></div>'
            + (f'<div class="chips">{ligne}</div>' if ligne else ""))


def chiffres_html(it: dict) -> str:
    """Tous les chiffres de la fiche, une seule fois, rangés par thème."""
    def val(k, unite=""):
        v = it.get(k)
        return None if v is None else f"{_fr(v)}{unite}"
    deniv = f"{_fr(it['alt_max'] - it['alt_min'])} m" if it.get("alt_max") is not None and it.get("alt_min") is not None else None
    presentes = activites_de(it)
    groupes = [("⛰ Altitude", [("Village", val("alt_min", " m")), ("Sommet", val("alt_max", " m")), ("Dénivelé", deniv)]),
               ("🥾 Randonnée et VTT", [("Sentiers de randonnée", val("rando_km", " km")), ("Itinéraires VTT", val("vtt_km", " km")), ("Pistes de bike park", val("bp_km", " km"))]),
               ("💧 Eau à moins de 15 km", [("Lacs et étangs", val("lacs_15km")), ("Rivières", val("eau_riv")), ("Zones de baignade", val("eau_baig"))]),
               ("🛏 Sur place", [("Remontées à moins de 10 km", val("remontees")), ("Hébergements autour", val("hebergements"))])]
    out = ""
    for titre, lignes in groupes:
        trs = "".join(f"<tr><th>{esc(a)}</th><td><b>{esc(b)}</b></td></tr>" for a, b in lignes if b is not None)
        if trs:
            out += f'<h3>{titre}</h3><table class="facts">{trs}</table>'
    if presentes:
        out += '<h3>🎯 Activités recensées</h3><div class="chips">' + "".join(f'<span class="chip">{ic} {esc(lab.replace(" à 15 km", ""))}</span>' for k, ic, lab in ACTIVITES_FILTRES if k in presentes) + "</div>"
    if not out:
        return ""
    return (f'<div class="panel"><h2>{esc(it["name"])} en chiffres</h2>{out}<p class="notice">Données OpenStreetMap et DATAtourisme. Une ligne absente signifie « non recensé ».</p>'
            '<p><a href="/hebergement/">Voir les hébergements</a> · <a href="/meteo/">Voir la météo</a></p></div>')


def card(it: dict) -> str:
    ph = item_photo(it)
    img = f'<img class="thumb" src="{ph}" alt="{esc(it["name"])} en été" width="800" height="450" loading="lazy">' if ph else ""
    if not ph and secours_photo(it):
        img = (f'<img class="thumb" src="{secours_photo(it)}" alt="Paysage de montagne en été (photo d\'illustration)" width="800" height="450" loading="lazy">'
               '<span class="illu">Photo d\'illustration</span>')
    return (f'<div class="cw"><a class="card" href="{item_url(it)}"><div class="cph">{img}{rating_badge(it)}<div class="cov"><h3>{esc(it["name"])}</h3>'
            f'<div class="sub">{esc(sub_line(it))}</div></div></div>{card_box(it)}</a>'
            f'<button class="fav-btn" type="button" data-fav="{esc(it["slug"])}" aria-label="Ajouter aux favoris">♡</button>'
            f'<a class="cmp-btn" href="/comparer/?s={esc(it["slug"])}" aria-label="Comparer">⚖</a></div>')


def cj_url(template: str, target: str, slug: str) -> str:
    return template.replace("{target}", quote(target, safe="")).replace("{slug}", slug)


def _offres(slug: str = "home", name: str = "") -> list[tuple]:
    """Offres bons plans : (lien, image, partenaire, accroche). Partagées par les encarts et la page Actus."""
    q = quote(name) if name else ""
    booking = "https://www.booking.com/searchresults.fr.html?ss=" + (q or "France")
    expedia = "https://www.expedia.fr/go/hotel/search/Destination/?CityName=" + (q or "France")
    b = cj_url("https://www.tkqlhce.com/click-101709262-15734710?sid=ms-{slug}&url={target}", booking, slug)
    e = cj_url("https://www.jdoqocy.com/click-101709262-13904689?sid=ms-{slug}&url={target}", expedia, slug)
    famille = cj_url("https://www.tkqlhce.com/click-101709262-15734710?sid=ms-{slug}&url={target}",
                     "https://www.booking.com/searchresults.fr.html?ss=" + quote((name + " famille") if name else "famille"), slug)
    vols = cj_url("https://www.jdoqocy.com/click-101709262-13904689?sid=ms-{slug}&url={target}",
                  "https://www.expedia.fr/Vols-Hotel", slug)
    return [(b, "secours-01.jpg", "Booking.com", "Hôtels et appartements au meilleur prix"),
            (e, "secours-04.jpg", "Expedia", "Séjours et hôtels à prix réduit"),
            (famille, "secours-02.jpg", "Booking.com", "Séjours en famille, avec piscine ou terrasse"),
            (vols, "secours-05.jpg", "Expedia", "Vol + hôtel réservés en un seul paiement")]


def _ad_cards(slug: str = "home", name: str = "") -> list[str]:
    """Cartes « Bon plan » façon SnowFinder : photo, badge, bouton doré. Booking et Expedia sont des liens CJ d'affiliation."""
    offres = _offres(slug, name)
    return [f'<a class="ad-card" href="{esc(u)}" rel="sponsored nofollow noopener" target="_blank" style="background-image:url(/img/secours/{img})">'
            f'<span class="ad-tag">BON PLAN</span><span class="ad-txt"><b>{esc(n)}</b><small>{esc(d)}</small>'
            f'<span class="ad-btn">Voir l\'offre →</span></span></a>' for u, img, n, d in offres]


def ad_box(slug: str = "home", name: str = "") -> str:
    """Encarts bons plans dans la colonne de filtres."""
    return (f'<div class="ad-box"><h3 class="ad-h">Où dormir</h3>{"".join(_ad_cards(slug, name))}'
            f'<p class="notice">Liens d\'affiliation : nous pouvons percevoir une commission, sans surcoût pour vous.</p></div>')


def ad_sides(slug: str, content: str) -> str:
    """Page avec encarts bons plans de chaque côté (écran large), comme le comparateur SnowFinder."""
    c = _ad_cards(slug)
    gauche = f'<aside class="ad-col" aria-label="Bons plans">{c[0]}{c[1]}</aside>'
    droite = f'<aside class="ad-col" aria-label="Bons plans">{c[2]}{c[3]}</aside>'
    return f'<main><div class="wrap sideads">{gauche}<div class="sideads-main">{content}</div>{droite}</div></main>'


def affiliate_buttons(it: dict, named: bool = False) -> str:
    out = []
    for a in CFG.get("affiliate", []):
        target = a.get("target", "").replace("{name_q}", quote(it["name"])).replace("{name}", it["name"])
        url = cj_url(a["url"], target, it["slug"]) if "{target}" in a["url"] else a["url"].replace("{name_q}", quote(it["name"])).replace("{name}", it["name"])
        out.append(f'<a class="btn" href="{esc(url)}" rel="{esc(a.get("rel", "sponsored nofollow noopener"))}" target="_blank">{esc(a["label"])}{esc(" : " + it["name"]) if named else ""}</a>')
    for extra in it.get("links", []):
        out.append(f'<a class="btn alt" href="{esc(extra["url"])}" rel="{esc(extra.get("rel", "noopener"))}" target="_blank">{esc(extra["label"])}</a>')
    return "".join(out)


def similar(it: dict, n: int = 4) -> list[dict]:
    """Fiches proches : même valeur de groupe, puis écart minimal sur les champs numériques de similar_on."""
    keys = CFG.get("similar_on", [])
    def dist(o: dict) -> float:
        d = 0.0
        for k in keys:
            a, b = it.get(k), o.get(k)
            if isinstance(a, (int, float)) and isinstance(b, (int, float)):
                d += abs(a - b) / (abs(a) + abs(b) + 1)
            else:
                d += 0 if a == b else 1
        return d
    cands = [o for o in ITEMS if o["slug"] != it["slug"]]
    cands.sort(key=lambda o: (dist(o), o["name"]))
    return cands[:n]


# ── Pages ────────────────────────────────────────────────────────────────────

EAU = load_json(ROOT / "data" / "eau.json", {"stations": {}})["stations"]
EAU_LABEL = {"lac": "Lac", "rivière": "Rivière", "baignade": "Zone de baignade"}


def bp_tile(it: dict) -> str:
    """Tuile « Bike park » : oui ou non recensé, avec le nombre approximatif de pistes quand il est connu."""
    if not it.get("bp_note"):
        return '<div class="tile"><span>Bike park</span><b>Non recensé</b></div>'
    if it.get("bp_pistes_dh"):
        detail = f"Oui, environ {it['bp_pistes_dh']} pistes de descente"
    elif it.get("bp_dh_km"):
        detail = f"Oui, environ {it['bp_dh_km']} km de descente"
    else:
        detail = "Oui"
    return f'<div class="tile"><span>Bike park</span><b>{esc(detail)}</b></div>'


def bp_html(it: dict) -> str:
    """Section « Bike park » de la fiche, avec la source de chaque chiffre."""
    if not it.get("bp_note"):
        return ""
    src = f' <a href="{esc(it["bp_source"])}" rel="nofollow noopener" target="_blank">Source</a>' if it.get("bp_source") else ""
    return f'<div class="panel"><h2>Bike park</h2><p>{esc(it["bp_note"])}{src}</p></div>'


def eau_html(it: dict) -> str:
    """Section « Eau et baignade » de la fiche : ce que c'est et si l'on peut se baigner."""
    e = EAU.get(it["name"])
    if not e or not e.get("items"):
        return ""
    if e.get("baignade"):
        verdict = "Baignade possible : au moins une zone de baignade est signalée à moins de 15 km."
    else:
        verdict = ("Baignade : aucune zone de baignade signalée à moins de 15 km. "
                   "Un lac ou une rivière peut être baignable sans être signalé : renseignez-vous sur place.")
    lignes = "".join(
        f"<li><b>{esc(x['nom'])}</b> · {esc(EAU_LABEL.get(x['type'], x['type']))} · {str(x['km']).replace('.', ',')} km"
        f"{' · baignade signalée' if x['baignade'] else ''}</li>" for x in e["items"])
    return (f'<div class="panel"><h2>Eau et baignade</h2><p>{esc(verdict)}</p>'
            f'<ul class="pts">{lignes}</ul>'
            f'<p class="notice">Source : OpenStreetMap (© contributeurs, ODbL). Lacs, rivières et zones de baignade signalés à moins de 15 km.</p></div>')


def apercu_html(it: dict) -> str:
    """« Aperçu » de la station, façon SnowFinder : pastilles colorées avec le chiffre clé de chaque activité."""
    rondes = []
    if it.get("rando_km") is not None:
        rondes.append(("#2d6a4f", f"{str(it['rando_km']).replace('.', ',')} km", "Randonnée"))
    if it.get("vtt_km") is not None:
        rondes.append(("#2a6f97", f"{str(it['vtt_km']).replace('.', ',')} km", "VTT"))
    if it.get("lacs_15km") is not None:
        rondes.append(("#1d6fa3", str(it["lacs_15km"]), "Lacs et étangs < 15 km"))
    if it.get("alt_max") is not None:
        rondes.append(("#b7791f", f"{it['alt_max']} m", "Altitude max"))
    if not rondes:
        return ""
    cercles = "".join(f'<div class="fx-rond"><span style="background:{c}"><b>{esc(v)}</b></span><small>{esc(l)}</small></div>'
                      for c, v, l in rondes)
    return f'<div class="panel fx-apercu"><h2>Aperçu des activités d\'été</h2><div class="fx-ronds">{cercles}</div></div>'


def pour_qui_html(it: dict) -> str:
    """« Pour qui ? » : profils déduits des chiffres réels de la station (pas d'avis inventé)."""
    lignes = []
    if (it.get("rando_km") or 0) >= 100:
        lignes.append(("Randonneurs", f"{str(it['rando_km']).replace('.', ',')} km de sentiers à proximité : un bon point de départ pour les marcheurs."))
    if (it.get("vtt_km") or 0) >= 20:
        lignes.append(("Vététistes", f"{str(it['vtt_km']).replace('.', ',')} km d'itinéraires VTT recensés."))
    if (it.get("lacs_15km") or 0) >= 5:
        lignes.append(("Amateurs de lacs et de baignade", f"{it['lacs_15km']} lacs recensés à moins de 15 km."))
    acts = activites_de(it)
    if "luge" in acts or "tyro" in acts:
        lignes.append(("Amateurs de sensations", "Luge d'été, tyrolienne ou accrobranche recensées sur place."))
    if "parapente" in acts or "via" in acts or "rafting" in acts:
        lignes.append(("Sportifs", "Parapente, via ferrata, escalade ou sports d'eau vive recensés sur place."))
    if (it.get("alt_min") or 0) >= 1500:
        lignes.append(("Chercheurs de fraîcheur", f"Village à {_fr(it['alt_min'])} m d'altitude."))
    if (it.get("activites") or 0) >= 1 or (it.get("hebergements") or 0) >= 1:
        lignes.append(("Familles", "Activités d'été et hébergements à proximité pour des séjours en famille."))
    if not lignes:
        lignes.append(("Tous publics", "Une station à découvrir pour une balade ou un séjour calme."))
    return "".join(f'<div class="fx-pour"><b>{esc(t)}</b><span>{esc(d)}</span></div>' for t, d in lignes)


def meteo_station_html(it: dict) -> str:
    """Onglet « Météo été » de la fiche : température du jour et prévisions à 5 jours de la station."""
    global _METEO_CACHE
    if _METEO_CACHE is None:
        _METEO_CACHE = load_json(ROOT / "data" / "meteo.json", {"stations": {}}).get("stations", {})
    m = _METEO_CACHE.get(it["slug"]) or {}
    moy = (f'<p class="mstat">Température moyenne en juillet-août : <b>{esc(str(it["temp_ete"]))} °C</b>.</p>'
           if it.get("temp_ete") is not None else "")
    if not m or m.get("t") is None:
        return (f'<div class="panel"><h2>Météo et saison</h2>{moy}'
                '<p class="notice">Les prévisions de cette station arrivent à la prochaine mise à jour automatique.</p>'
                '<p><a class="btn alt" href="/meteo/">Voir la météo de toutes les stations</a></p></div>')
    ic, lab = wmo(m.get("code"))
    days = "".join(
        f'<div class="dday dday-l"><b>{esc(d["d"][8:10])}/{esc(d["d"][5:7])}</b><span class="dday-ic">{wmo(d.get("code"))[0]}</span>'
        f'<em>{round(d["max"])}°</em> <small>{round(d["min"])}°</small></div>'
        for d in m.get("days", [])[:5] if d.get("max") is not None and d.get("min") is not None)
    return (f'<div class="panel"><h2>Météo à {esc(it["name"])}</h2>'
            f'<div class="mnow-big" title="{esc(lab)}"><span>{ic}</span><b>{round(m["t"])}°</b><small>{esc(lab)}</small></div>'
            f'<div class="mdays mdays-l">{days}</div>{moy}'
            '<p class="notice">Données Open-Meteo, mises à jour chaque jour.</p>'
            '<p><a class="btn alt" href="/meteo/">Voir la météo de toutes les stations</a></p></div>')


_METEO_CACHE = None


DT_DATA = load_json(ROOT / "data" / "datatourisme.json", {})
FICHE_EXTRA = load_json(ROOT / "data" / "fiche_extra.json", {})
REMONTEES = load_json(ROOT / "data" / "remontees_cache.json", {})


def infos_osm_html(it: dict) -> str:
    """Blocs « En savoir plus » : résumé Wikipédia, sommets, refuges et activités (sources citées)."""
    e = FICHE_EXTRA.get(it["name"]) or {}
    blocs = []
    w = e.get("wiki")
    if w and w.get("texte"):
        blocs.append(f'<div class="panel"><h2>En savoir plus</h2><p>{esc(w["texte"])}</p>'
                     f'<p class="notice">Source : <a href="{esc(w["source"])}" rel="nofollow noopener" target="_blank">Wikipédia</a> (CC BY-SA).</p></div>')
    if e.get("sommets"):
        lignes = "".join(f"<li><b>{esc(x['nom'])}</b> · {_fr(x['alt'])} m · à {str(x['km']).replace('.', ',')} km</li>" for x in e["sommets"])
        blocs.append(f'<div class="panel"><h2>Sommets à proximité</h2><ul class="pts">{lignes}</ul>'
                     '<p class="notice">Source : OpenStreetMap, sommets nommés à moins de 10 km.</p></div>')
    if e.get("refuges") or e.get("sentiers"):
        refs = "".join(f"<li>{esc(r)}</li>" for r in e.get("refuges", []))
        intro = (f"{e.get('sentiers', 0)} sentier{'s' if e.get('sentiers', 0) > 1 else ''} de randonnée balisé{'s' if e.get('sentiers', 0) > 1 else ''} recensé{'s' if e.get('sentiers', 0) > 1 else ''} à moins de 15 km." if e.get("sentiers") else "")
        blocs.append(f'<div class="panel"><h2>Refuges et sentiers</h2>' + (f"<p>{esc(intro)}</p>" if intro else "")
                     + (f'<ul class="pts">{refs}</ul>' if refs else "")
                     + '<p class="notice">Source : OpenStreetMap.</p></div>')
    acts = e.get("activites") or {}
    if acts:
        libelles = {"tyrolienne": "Tyrolienne", "luge": "Luge d'été", "via ferrata": "Via ferrata", "parapente": "Parapente", "escalade": "Escalade", "golf": "Golf"}
        tags = "".join(f'<span class="tag-ac">{esc(libelles.get(k, k))} · {v}</span>' for k, v in sorted(acts.items(), key=lambda kv: -kv[1]))
        blocs.append(f'<div class="panel"><h2>Activités recensées</h2><div class="tags-ac">{tags}</div>'
                     '<p class="notice">Source : OpenStreetMap, à moins de 15 km.</p></div>')
    return "".join(blocs)


def activites_html(it: dict) -> str:
    """« Activités d'été » : exemples recensés par DATAtourisme et types d'activités comptés."""
    d = DT_DATA.get(it["name"]) or {}
    ex = [e for e in (d.get("exemples") or []) if e][:8]
    termes = sorted(((k, v) for k, v in (d.get("termes") or {}).items() if v), key=lambda kv: -kv[1])[:6]
    if not ex and not termes:
        return ""
    tags = "".join(f'<span class="tag-ac">{esc(k)} · {v}</span>' for k, v in termes)
    liste = "".join(f"<li>{esc(e)}</li>" for e in ex)
    total = d.get("activites")
    intro = (f"{total} activités de plein air référencées sur la station (DATAtourisme)." if total else "Activités de plein air référencées (DATAtourisme).")
    return (f'<div class="panel"><h2>Activités d\'été</h2><p>{esc(intro)}</p>'
            + (f'<div class="tags-ac">{tags}</div>' if tags else "")
            + (f'<ul class="pts">{liste}</ul>' if liste else "") + "</div>")


def remontees_html(it: dict) -> str:
    """« Remontées mécaniques » : nombre et noms, tels que recensés (data/remontees_cache.json)."""
    r = REMONTEES.get(it["name"]) or {}
    if not r.get("n"):
        return ""
    noms = [n for n in (r.get("noms") or []) if n][:10]
    liste = "".join(f"<li>{esc(n)}</li>" for n in noms)
    return (f'<div class="panel"><h2>Remontées mécaniques</h2><p>{esc(str(r["n"]))} remontée{"s" if r["n"] > 1 else ""} '
            "recensée" + ("s" if r["n"] > 1 else "") + " sur le domaine.</p>"
            + (f'<ul class="pts">{liste}</ul>' if liste else "") + "</div>")


def galerie_html(it: dict) -> str:
    """Galerie des photos propres à la station ; un clic agrandit l'image."""
    photos = [f"/img/{it['slug']}{n}.jpg" for n in (1, 2, 3) if (ASSETS / "img" / f"{it['slug']}{n}.jpg").is_file()]
    if len(photos) < 2:
        return ""
    vignettes = "".join(f'<button type="button" class="gal-b" data-src="{p}" aria-label="Agrandir la photo {i + 1}"><img src="{p}" alt="{esc(it["name"])} en été, photo {i + 1}" loading="lazy" width="400" height="260"></button>'
                        for i, p in enumerate(photos))
    return (f'<div class="panel"><h2>En images</h2><div class="gal">{vignettes}</div></div>'
            '<div class="gal-box" id="galBox" hidden><button type="button" class="gal-x" aria-label="Fermer">✕</button><img id="galImg" alt=""></div>'
            "<script>(function(){var b=document.getElementById('galBox'),i=document.getElementById('galImg');if(!b)return;"
            "document.querySelectorAll('.gal-b').forEach(function(x){x.addEventListener('click',function(){i.src=x.getAttribute('data-src');b.hidden=false})});"
            "function f(){b.hidden=true}b.addEventListener('click',f);document.addEventListener('keydown',function(e){if(e.key==='Escape')f()});})();</script>")


def carte_fiche(it: dict) -> str:
    """Petite carte OpenStreetMap avec un repère sur la station (coordonnées de data/geo.json)."""
    g = GEO.get(it["name"]) or {}
    if g.get("lat") is None:
        return ""
    return ('<div class="panel carte-fiche"><h2>Où se trouve la station</h2>'
            '<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.css">'
            '<div id="fiche-map" style="height:240px;border-radius:14px;overflow:hidden"></div>'
            '<script src="https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.js"></script>'
            f'<script>(function(){{var m=L.map("fiche-map",{{scrollWheelZoom:false}}).setView([{g["lat"]},{g["lon"]}],11);'
            'L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png",{maxZoom:17,attribution:"© OpenStreetMap"}).addTo(m);'
            f'L.circleMarker([{g["lat"]},{g["lon"]}],{{radius:9,color:"#1b4332",fillColor:"#52b788",fillOpacity:.95,weight:3}}).addTo(m);}})();</script></div>')


def savoir_html(it: dict) -> str:
    """« Ce qu'il faut savoir » : lignes tirées uniquement des chiffres mesurés de la fiche."""
    lignes = []
    if it.get("alt_min") is not None and it.get("alt_max") is not None:
        lignes.append(("Dénivelé du village au sommet", f"{_fr(it['alt_max'] - it['alt_min'])} m (de {_fr(it['alt_min'])} m à {_fr(it['alt_max'])} m)"))
    if it.get("lacs_15km") is not None:
        lignes.append(("Lacs et étangs à moins de 15 km", f"{it['lacs_15km']} (source : OpenStreetMap)"))
    if it.get("rando_km") is not None:
        lignes.append(("Sentiers de randonnée", f"{_fr(it['rando_km'])} km"))
    if it.get("hebergements") is not None:
        lignes.append(("Hébergements recensés autour", f"{it['hebergements']} (hôtels, chalets, campings)"))
    if not lignes:
        return ""
    trs = "".join(f"<tr><th>{esc(a)}</th><td>{esc(b)}</td></tr>" for a, b in lignes)
    return (f'<div class="panel"><h2>Ce qu\'il faut savoir</h2><table class="facts">{trs}</table>'
            f'<p><a href="/hebergement/">Voir les hébergements</a> · <a href="/meteo/">Voir la météo</a></p></div>')


SECTEURS_ETE = load_json(ROOT / "data" / "secteurs_ete.json", {})
for _f in sorted((ROOT / "data" / "secteurs_ete").glob("*.json")):
    SECTEURS_ETE.update(load_json(_f, {}))


def secteurs_ete_html(it: dict) -> str:
    """Onglet « Les secteurs » : villages/secteurs de la station et balades, rédigés à la main (data/secteurs_ete.json)."""
    d = SECTEURS_ETE.get(it["name"])
    if not d:
        return ""
    out = [f'<div class="panel"><h2>{esc(d.get("titre") or "Les secteurs")}</h2>']
    if d.get("intro"):
        out.append(f'<p>{esc(d["intro"])}</p>')
    for v in d.get("villages", []):
        alt = f' <span class="notice">· {esc(v["alt"])}</span>' if v.get("alt") else ""
        out.append(f'<h3>{esc(v["nom"])}{alt}</h3><p>{esc(v.get("texte", ""))}</p>')
        lignes = [("Pour qui", v.get("pour")), ("Randonnées et activités", v.get("activites")), ("Lac et eau", v.get("lacs")), ("Commerces et services", v.get("commerces")), ("Vue et orientation", v.get("vue")), ("Cadre", v.get("cadre")), ("Accès", v.get("acces"))]
        lis = "".join(f"<li><b>{esc(k)}</b> : {esc(x)}</li>" for k, x in lignes if x)
        if lis:
            out.append(f'<ul class="pts">{lis}</ul>')
    if d.get("apropos"):
        out.append(f'<p class="notice">{esc(d["apropos"])}</p>')
    out.append("</div>")
    b = d.get("balades")
    if b:
        out.append('<div class="panel"><h2>Paysages et balades</h2>')
        if b.get("resume"):
            out.append(f'<p>{esc(b["resume"])}</p>')
        if b.get("paysage"):
            out.append(f'<p>{esc(b["paysage"])}</p>')
        lis = "".join(f'<li><b>{esc(x["nom"])}</b> : {esc(x["texte"])}</li>' for x in b.get("liste", []))
        if lis:
            out.append(f'<ul class="pts">{lis}</ul>')
        out.append("</div>")
    return "".join(out)


def rang_html(it: dict) -> str:
    zone = [o for o in ITEMS if o.get("pays") == it.get("pays")]
    rows = []
    for k, lab, unit in (("alt_max", "Altitude max", "m"), ("rando_km", "Sentiers de randonnée", "km"),
                         ("vtt_km", "Itinéraires VTT", "km"), ("lacs_15km", "Lacs à moins de 15 km", ""), ("score", "Note", "/ 5")):
        v = it.get(k)
        vals = sorted((o[k] for o in zone if isinstance(o.get(k), (int, float))), reverse=True)
        if not isinstance(v, (int, float)) or len(vals) < 5:
            continue
        rows.append(f'<tr><td>{lab}</td><td>{fmt_num(v)} {unit}</td><td>{vals.index(v) + 1} / {len(vals)}</td><td>{fmt_num(vals[len(vals) // 2])} {unit}</td></tr>')
    if not rows:
        return ""
    return (f'<div class="panel"><h2>Où se situe {esc(it["name"])}</h2><p class="notice">Classement parmi les stations du même pays ({esc(it.get("pays", ""))}).</p>'
            '<div style="overflow-x:auto"><table class="facts"><tr><th style="width:auto">Critère</th><th style="width:auto">Valeur</th><th style="width:auto">Rang</th><th style="width:auto">Médiane</th></tr>'
            + "".join(rows) + '</table></div></div>')


def voisines_html(it: dict) -> str:
    g = GEO.get(it["name"]) or {}
    if g.get("lat") is None:
        return ""
    prox = []
    for o in ITEMS:
        h = GEO.get(o["name"]) or {}
        if o["slug"] != it["slug"] and h.get("lat") is not None:
            d = 111 * math.hypot(g["lat"] - h["lat"], (g["lon"] - h["lon"]) * math.cos(math.radians(g["lat"])))
            if d <= 50:
                prox.append((d, o["name"], o))
    if not prox:
        return ""
    lis = "".join(f'<li><a href="{item_url(o)}">{esc(o["name"])}</a> : environ {max(1, round(d))} km à vol d\'oiseau</li>' for d, _, o in sorted(prox, key=lambda x: x[:2])[:4])
    return f'<div class="panel"><h2>📍 Stations voisines</h2><ul class="pts">{lis}</ul></div>'


def duels_fiche_html(it: dict) -> str:
    ds = [d for d in load_duels() if it["slug"] in (d.get("a"), d.get("b"))]
    if not ds:
        return ""
    lis = "".join(f'<li><a href="{duel_url(d)}">{esc(d.get("title", d["slug"]))}</a></li>' for d in ds)
    return f'<div class="panel"><h2>⚔️ Duels</h2><ul class="pts">{lis}</ul></div>'


SNOW = load_json(ROOT / "data" / "snowfinder.json", {})
CLIMAT = load_json(ROOT / "data" / "climat.json", {})
LIEUX = {"charme": "🏘️ Village de charme", "village": "🏡 Village", "ville": "🏙️ Ville", "station": "🏔️ Station d'altitude ou intégrée"}
ACT_SF = {"piscine": "🏊 Piscine", "thermes": "♨️ Spa / thermes", "lugerail": "🎢 Luge sur rail"}
COUTS = ["", "Très abordable", "Abordable", "Moyen", "Élevé", "Premium"]
MOIS = {"5": "Mai", "6": "Juin", "7": "Juil.", "8": "Août", "9": "Sept.", "10": "Oct."}


def fr_seul(html: str) -> str:
    """Bloc rédigé en français : retiré de la version anglaise."""
    return f"<!--fr-->{html}<!--/fr-->" if html else ""


def cout_html(it: dict) -> str:
    n = SNOW.get(it["name"], {}).get("cout")
    if not n:
        return ""
    euros = "".join(f'<i class="{"on" if i < n else ""}">€</i>' for i in range(5))
    return f'<div class="fx-cout" title="Logement et repas : {COUTS[n]}">Coût sur place <span>{euros}</span></div>'


def actions_html(it: dict) -> str:
    url = SNOW.get(it["name"], {}).get("url")
    officiel = f'<a class="btn alt" href="{esc(url)}" target="_blank" rel="noopener">🌐 Site officiel</a>' if url else ""
    return f'<div class="fx-actions">{officiel}<a class="btn" href="#ou-dormir">🏨 Réserver</a></div>'


def lieu_html(it: dict) -> str:
    e = SNOW.get(it["name"], {})
    lieu = LIEUX.get(e.get("lieu"))
    act = [ACT_SF[a] for a in e.get("act", [])]
    if not lieu and not act:
        return ""
    out = '<div class="panel">'
    if lieu:
        out += f'<h2>Type de lieu</h2><div class="chips"><span class="chip">{lieu}</span></div>'
    if act:
        out += ('<h2>Sur place aussi</h2><div class="chips">' + "".join(f'<span class="chip">{a}</span>' for a in act)
                + '</div><p class="notice">À confirmer auprès de l\'office de tourisme.</p>')
    return out + "</div>"


def saviez_html(it: dict) -> str:
    a = SNOW.get(it["name"], {}).get("anecdotes")
    if not a:
        return ""
    return fr_seul('<div class="panel fx-savez"><h2>💡 Le saviez-vous ?</h2>' + "".join(f"<p>{esc(t)}</p>" for t in a) + "</div>")


def bref_html(it: dict) -> str:
    n, ph = it["name"], []
    if it.get("alt_min") is not None and it.get("alt_max") is not None:
        ph.append(f"{n} s'étage de {_fr(it['alt_min'])} m à {_fr(it['alt_max'])} m.")
    if it.get("rando_km") is not None:
        ph.append(f"On y recense {_fr(it['rando_km'])} km de sentiers de randonnée" + (f" et {_fr(it['vtt_km'])} km d'itinéraires VTT." if it.get("vtt_km") else "."))
    if it.get("lacs_15km"):
        ph.append(f"Côté eau, {it['lacs_15km']} lacs et étangs se trouvent à moins de 15 km.")
    acts = [lab.replace(" à 15 km", "").lower() for k, _, lab in ACTIVITES_FILTRES if k in activites_de(it)]
    if acts:
        ph.append("Activités recensées : " + ", ".join(acts) + ".")
    return fr_seul(f'<div class="panel"><h2>📋 {esc(n)} en bref</h2><p>{esc(" ".join(ph))}</p></div>') if len(ph) >= 2 else ""


def domaine_html(it: dict) -> str:
    d = SNOW.get(it["name"], {}).get("domaine")
    if not d:
        return ""
    par_nom = {o["name"]: o for o in ITEMS}
    membres = [par_nom[n] for n in d["stations"] if n in par_nom]
    if len(membres) < 2:
        return ""
    cartes = "".join(f'<a class="mrow" href="{item_url(o)}"><div class="mhead"><span class="mname">{esc(o["name"])}{" (vous êtes ici)" if o["slug"] == it["slug"] else ""}</span><span>→</span></div>{card_box(o)}</a>' for o in membres)
    return (f'<div class="panel"><h2>🏔️ {esc(d["nom"])}</h2><p>{len(membres)} stations voisines partagent ce grand domaine l\'hiver. L\'été, comparez-les pour rayonner de l\'une à l\'autre ; '
            f'les remontées ouvertes et les liaisons sont à vérifier auprès des offices de tourisme.</p></div><div class="mlist">{cartes}</div>')


def expo_html(it: dict) -> str:
    e = SNOW.get(it["name"], {}).get("expo")
    if not e:
        return ""
    txt = fr_seul(f'<p>{esc(e["texte"])}</p>') if e.get("texte") else ""
    return (f'<div class="panel"><h2>🧭 Orientation du village</h2><div class="boussole"><span>N</span><i style="transform:rotate({int(e["deg"])}deg)"></i></div>'
            f'<p style="text-align:center"><b>Exposition {esc(e["expo"])}</b></p>{txt}</div>')


def climat_html(it: dict) -> str:
    c = CLIMAT.get(it["name"])
    if not c:
        return ""
    mois = [m for m in MOIS if m in c]
    haut = max(max(c[m][0] for m in mois), 1)
    barres = "".join(f'<div><em>{c[m][0]}°</em><i style="height:{max(4, round(90 * c[m][0] / haut))}px"></i><b>{MOIS[m]}</b><small>{c[m][1]}° mini</small><small>💧 {c[m][2]} j</small></div>' for m in mois)
    ete = [m for m in ("6", "7", "8", "9") if m in c]
    conseil = ""
    if ete:
        sec = min(ete, key=lambda m: (c[m][2], -c[m][0]))
        chaud = max(ete, key=lambda m: c[m][0])
        noms = {"6": "juin", "7": "juillet", "8": "août", "9": "septembre"}
        conseil = f'<p>Le mois le plus chaud est <b>{noms[chaud]}</b> ({c[chaud][0]} °C l\'après-midi) ; le moins pluvieux de juin à septembre est <b>{noms[sec]}</b>.</p>'
    return (f'<div class="panel"><h2>📊 Le climat mois par mois</h2><div class="clim">{barres}</div>{conseil}'
            '<p class="notice">Moyennes 2023-2025 (Open-Meteo) : température de l\'après-midi, mini de la nuit, jours de pluie.</p></div>')


def build_item(it: dict) -> None:
    path = item_url(it)
    tiles = "".join(f'<div class="tile"><span>{esc(f["label"])}</span><b>{esc(fmt_field(f, it.get(f["key"])))}</b></div>'
                    for f in FIELDS if it.get(f["key"]) is not None)
    if RATING and it.get(RATING["key"]) is not None:
        tiles = f'<div class="tile"><span>{esc(RATING["label"])}</span><b>{esc(it[RATING["key"]])} / {esc(RATING["max"])}</b></div>' + tiles
    if GROUP_KEY and it.get(GROUP_KEY):
        tiles = f'<div class="tile"><span>{esc(VOC["group_label"])}</span><b>{esc(it[GROUP_KEY])}</b></div>' + tiles
    tiles = bp_tile(it) + tiles
    pts = "".join(f"<li>{esc(p)}</li>" for p in it.get("points", []))
    pts_html = f'<div class="panel"><h2>Points forts</h2><ul class="pts">{pts}</ul></div>' if pts else ""
    sims = "".join(card(o) for o in similar(it))
    desc = it.get("description") or it.get("summary", "")
    title = f"{it['name']} : fiche, infos et avis | {SITE['name']}"
    meta = (it.get("summary") or desc)[:155]
    photo = secours_photo(it) or item_photo(it)
    fond = f"linear-gradient(180deg,rgba(18,58,42,.35),rgba(18,58,42,.9)),url({photo})" if photo else "linear-gradient(135deg,#2d6a4f,#1b4332)"
    massif = (it.get("region") or "").split(",")[0].strip()
    pastille = f'<span class="fx-badge">🏔 {esc(massif)}</span>' if massif else ""
    note = (f'<span class="fx-score">{esc(it[RATING["key"]])} ⭐</span>' if RATING and it.get(RATING["key"]) is not None else "")
    alt = (f'<span class="fx-alt">⛰ {esc(it["alt_max"])} m</span>' if it.get("alt_max") is not None else "")
    lieu = esc(it.get("region", "")) + (f', {esc(it["pays"])}' if it.get("pays") else "")
    rech = f'<a class="fx-rech" href="/tous/">Voir toutes les stations</a>'
    slides = item_photos(it)
    if len(slides) > 1:
        slides_html = "".join(f'<div class="fx-slide{" on" if i == 0 else ""}" style="background-image:linear-gradient(180deg,rgba(18,58,42,.35),rgba(18,58,42,.9)),url({p})"></div>' for i, p in enumerate(slides))
        dots = '<div class="fx-dots">' + "".join(f'<button type="button" class="{"on" if i == 0 else ""}" aria-label="Photo {i + 1}"></button>' for i in range(len(slides))) + '</div>'
        arrows = '<button type="button" class="fx-arr fx-prev" aria-label="Photo précédente">‹</button><button type="button" class="fx-arr fx-next" aria-label="Photo suivante">›</button>'
        carrousel = f'<div class="fx-slides">{slides_html}</div>{arrows}{dots}'
        hero_style = "background:#1b4332"
        slider_js = ("<script>(function(){var h=document.querySelector('.fx-car');if(!h)return;var s=[].slice.call(h.querySelectorAll('.fx-slide')),d=[].slice.call(h.querySelectorAll('.fx-dots button')),i=0;"
                     "function go(k){i=(k+s.length)%s.length;s.forEach(function(x,j){x.classList.toggle('on',j===i)});d.forEach(function(x,j){x.classList.toggle('on',j===i)})}"
                     "h.querySelector('.fx-prev').addEventListener('click',function(){go(i-1)});h.querySelector('.fx-next').addEventListener('click',function(){go(i+1)});"
                     "d.forEach(function(x,j){x.addEventListener('click',function(){go(j)})});setInterval(function(){go(i+1)},7000);})();</script>")
    else:
        carrousel = ""
        hero_style = f"background-image:{fond}"
        slider_js = ""
    desc_txt = (it.get("description") or it.get("summary", "")).strip()
    about = ""
    if desc_txt:
        long_ = len(desc_txt) > 320
        about = (f'<div class="panel fx-about"><h2>À propos de {esc(it["name"])}</h2>'
                 f'<div class="fx-about-t{" fx-clamp" if long_ else ""}" id="fxAbout"><p>{esc(desc_txt)}</p></div>'
                 + ('<button type="button" class="fx-more" id="fxMore" aria-expanded="false">Lire plus ▾</button>' if long_ else "")
                 + '</div>')
        more_js = ("<script>(function(){var b=document.getElementById('fxMore');if(!b)return;var t=document.getElementById('fxAbout');b.addEventListener('click',function(){var o=t.classList.toggle('fx-clamp')===false;b.textContent=o?'Lire moins ▴':'Lire plus ▾';b.setAttribute('aria-expanded',o)})})();</script>")
    else:
        more_js = ""
    sf = SNOW.get(it["name"], {})
    if sf.get("apropos"):
        about = fr_seul(f'<div class="panel fx-about"><h2>À propos de {esc(it["name"])}</h2><p>{esc(sf["apropos"])}</p></div>')
        more_js = ""
    dom = domaine_html(it)
    dom_btn = '<button class="fx-tab" type="button" data-tab="domaine">🔗 Grand domaine</button>' if dom else ""
    dom_tab = f'<div class="fx-tab-c" id="tab-domaine">{dom}</div>' if dom else ""
    sect = secteurs_ete_html(it)
    loger = ('<div class="panel"><h2>Où loger ? Les secteurs</h2><p>Ambiance, randonnées et commerces : comparez les villages avant de réserver.</p>'
             '<button type="button" class="btn" onclick="var b=document.querySelector(\'[data-tab=secteurs]\');b.click();b.scrollIntoView({block:\'start\'})">Comparer les secteurs →</button></div>') if sect else ""
    sect_btn = '<button class="fx-tab" type="button" data-tab="secteurs">🏘 Les secteurs</button>' if sect else ""
    sect_tab = f'<div class="fx-tab-c" id="tab-secteurs">{sect}</div>' if sect else ""
    body = f"""<section class="fx-hero{' fx-car' if carrousel else ''}" style="{hero_style}">{carrousel}
<div class="fx-top"><div class="fx-btns"><a class="fx-round" href="#votre-selection" aria-label="Ajouter aux favoris" title="Ajouter aux favoris">☆</a><a class="fx-round" href="/comparer/?s={esc(it['slug'])}" aria-label="Comparer" title="Comparer">⚖</a></div>
<div class="fx-topr">{note}<a class="fx-close" href="/tous/" aria-label="Retour" title="Retour">✕</a></div></div>
<div class="fx-content">{pastille}{alt}
<h1>{esc(it['name'])}</h1>
<div class="fx-lieu">📍 {lieu}</div>
{cout_html(it)}
{"" if (it.get("summary", "") or "").strip() == desc_txt else '<p class="fx-sum">' + esc(it.get("summary", "")) + "</p>"}
</div></section>
<div class="fx-strip"><div class="fx-strip-in"><span class="fx-strip-t">🔥 Bons plans été</span><span class="fx-strip-s">Hébergement et séjours pour {esc(it['name'])}</span><a class="fx-strip-btn" href="#ou-dormir">Voir les offres ▾</a></div></div>
<nav class="fx-tabs" id="fxTabs"><button class="fx-tab active" type="button" data-tab="infos">📖 La station</button>{sect_btn}{dom_btn}<button class="fx-tab" type="button" data-tab="carte">🗺️ Carte</button><button class="fx-tab" type="button" data-tab="pourqui">👥 Pour qui ?</button><button class="fx-tab" type="button" data-tab="meteo">🌤 Météo été</button></nav>
<main><div class="wrap layout fiche-layout">
<section class="main">
<div class="fx-tab-c active" id="tab-infos">
{actions_html(it)}
{galerie_html(it)}
{chiffres_html(it)}
{lieu_html(it)}
{loger}
{about}
{pts_html}
{saviez_html(it)}
{activites_html(it)}
{bp_html(it)}
{eau_html(it)}
{remontees_html(it)}
{bref_html(it)}
{rang_html(it)}
{duels_fiche_html(it)}
{voisines_html(it)}
</div>
{dom_tab}<div class="fx-tab-c" id="tab-carte">{carte_fiche(it)}{expo_html(it)}</div>
{sect_tab}<div class="fx-tab-c" id="tab-pourqui"><div class="panel"><h2>Pour qui ?</h2>{pour_qui_html(it)}</div></div>
<div class="fx-tab-c" id="tab-meteo">{meteo_station_html(it)}{climat_html(it)}</div>
<h2 class="sect">{esc(VOC['items'].capitalize())} similaires</h2>
<div class="grid">{sims}</div>
</section>
<aside class="side">
<div class="side-box" id="votre-selection"><h3>Votre sélection</h3>
<button class="btn alt full" type="button" data-fav="{esc(it['slug'])}">♡ Ajouter aux favoris</button>
<a class="btn alt full" href="/comparer/?s={esc(it['slug'])}">⚖ Comparer cette station</a>
<a class="btn alt full" href="/meteo/">☀️ Voir la météo</a></div>
<div class="side-box" id="ou-dormir"><h3>Où dormir</h3>{affiliate_buttons(it)}</div>
{ad_box(it["slug"], it["name"])}
</aside>
</div></main>
{slider_js}{more_js}
<script>(function(){{var t=document.querySelectorAll('.fx-tab'),c=document.querySelectorAll('.fx-tab-c');t.forEach(function(b){{b.addEventListener('click',function(){{t.forEach(function(x){{x.classList.remove('active')}});c.forEach(function(x){{x.classList.remove('active')}});b.classList.add('active');var el=document.getElementById('tab-'+b.getAttribute('data-tab'));if(el)el.classList.add('active');window.dispatchEvent(new Event('resize'));}});}});}})();</script>"""
    jl = ld({"@context": "https://schema.org", "@type": "Place", "name": it["name"], "description": meta,
             "url": f"{BASE}{path}"}) + breadcrumb_ld([("Accueil", "/"), (VOC["items"].capitalize(), "/tous/"), (it["name"], path)])
    write(DIST / it["slug"] / "index.html", page(title, body, path, meta, jl))


def sort_key_rating(it: dict):
    return -(it.get(RATING["key"]) or 0) if RATING else 0


CRIT_GROUPES = [("Altitude et randonnée", ["alt_max", "rando_km", "vtt_km"]),
                ("Lacs et eau", ["lacs_15km", "eau_riv", "eau_baig", "nautique"]),
                ("Activités et hébergement", ["activites", "hebergements"]),
                ("Climat", ["temp_ete"])]


def crit_boxes(filters: list) -> str:
    """Filtres précis : un seuil chiffré par critère, et les activités à cocher (avec le nombre de stations)."""
    nb = {k: 0 for k, _, _ in ACTIVITES_FILTRES}
    for it in ITEMS:
        for k in activites_de(it):
            nb[k] += 1
    boutons = "".join(f'<button type="button" class="tg" data-act="{k}" aria-pressed="false">{ic} {esc(lab)} <em>{nb[k]}</em></button>'
                      for k, ic, lab in ACTIVITES_FILTRES if nb[k])
    out = (f'<details class="side-box fbox" open><summary><h3>Activités</h3></summary><div class="tgs">{boutons}</div>'
           '<p class="notice fnote">Parapente, luge, via ferrata… : surtout recensés en France pour l\'instant.</p></details>')
    for titre, champs in SEUILS:
        sel = ""
        for cle, lab, unite, seuils in champs:
            if not any(it.get(cle) is not None for it in ITEMS):
                continue
            opts = "".join(f'<option value="{v}">{_fr(v)} {unite} et plus</option>' if unite else f'<option value="{v}">{v} et plus</option>' for v in seuils)
            sel += f'<label class="slab">{esc(lab)}<select data-num="{cle}"><option value="">Peu importe</option>{opts}</select></label>'
        if sel:
            out += f'<details class="side-box fbox"><summary><h3>{esc(titre)}</h3></summary>{sel}</details>'
    return out


def carte_stations() -> str:
    """Carte Leaflet de toutes les stations (coordonnées de data/geo.json), chaque point mène à sa fiche."""
    pins = []
    for it in ITEMS:
        g = GEO.get(it["name"]) or {}
        if g.get("lat") is not None:
            pins.append([it["name"], g["lat"], g["lon"], item_url(it), it.get("pays") or ""])
    return ('<div class="panel carte"><h2>Carte des stations</h2>'
            '<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.css">'
            '<div id="carte-map" style="height:420px;border-radius:18px;overflow:hidden"></div>'
            '<p class="notice">Touchez un point pour ouvrir la fiche. Fond de carte © OpenStreetMap.</p></div>'
            '<script src="https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.js"></script>'
            '<script>(function(){var P=' + json.dumps(pins, ensure_ascii=False) + ';'
            'var m=L.map("carte-map",{scrollWheelZoom:false}).setView([45.5,6.5],5);'
            'L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png",{maxZoom:12,attribution:"© OpenStreetMap"}).addTo(m);'
            'P.forEach(function(p){L.circleMarker([p[1],p[2]],{radius:7,color:"#1b4332",fillColor:"#52b788",fillOpacity:.9,weight:2})'
            '.bindTooltip(p[0]).on("click",function(){location.href=p[3]}).addTo(m)});})();</script>')


PAYS_JS = """(function(){
var K='ms-pays',M='ms-pays-manuel',C={FR:'France',AT:'Autriche',CH:'Suisse',IT:'Italie',DE:'Allemagne',ES:'Espagne',AD:'Andorre',SI:'Slovénie',LI:'Liechtenstein'};
var PAYS=['France','Autriche','Suisse','Italie','Allemagne','Espagne','Andorre','Slovénie','Liechtenstein'];
var FL=__FLAGS__;
function lire(){try{var v=localStorage.getItem(K);if(v===null)return null;if(v.charAt(0)==='[')return JSON.parse(v);return v?[v]:[]}catch(e){return null}}
function ecrire(a){try{localStorage.setItem(K,JSON.stringify(a))}catch(e){}}
function marquer(){try{localStorage.setItem(M,'1')}catch(e){}}
function estManuel(){try{return !!localStorage.getItem(M)}catch(e){return false}}
function boutons(){return [].slice.call(document.querySelectorAll('.pbtn[data-pays]'))}
function choisis(){return boutons().filter(function(b){return b.classList.contains('on')}).map(function(b){return b.getAttribute('data-pays')})}
function affiche(){
  var a=choisis();
  var ic=document.getElementById('ms-pays-ic');if(ic)ic.innerHTML=a.length?a.map(function(p){return FL[p]||''}).join(''):'<span class="ms-globe">🌍</span>';
  var s=document.getElementById('ms-pays-sel');if(s)s.value=a.length===1?a[0]:(a.length?'__m':'Tous');
  var m=document.getElementById('memo');if(m)m.hidden=!estManuel();
}
function appliquer(a){
  boutons().forEach(function(b){b.classList.toggle('on',a.indexOf(b.getAttribute('data-pays'))>=0)});
  affiche();
  document.dispatchEvent(new Event('ms-pays'));
}
function barre(){
  var c=document.getElementById('count');if(!c||document.getElementById('ms-pays-sel'))return;
  var w=document.createElement('label');w.className='pays-sel';
  w.innerHTML='<span id="ms-pays-ic"></span><select id="ms-pays-sel" aria-label="Pays"><option value="Tous">Tous les pays</option>'+PAYS.map(function(p){return '<option value="'+p+'">'+p+'</option>'}).join('')+'<option value="__m" disabled hidden>Plusieurs pays</option></select>';
  c.parentNode.insertBefore(w,c);
  document.getElementById('ms-pays-sel').addEventListener('change',function(e){
    var v=e.target.value;if(v==='__m')return;
    var a=v==='Tous'?[]:[v];ecrire(a);marquer();appliquer(a);
  });
}
function surClic(e){
  var t=e.target;if(!t||!t.closest)return;
  var b=t.closest('.pbtn[data-pays]'),r=t.closest('#reset,#reset-top');
  if(!b&&!r)return;
  setTimeout(function(){var a=r?[]:choisis();ecrire(a);marquer();affiche()},0);
}
function init(){
  barre();
  var p=lire();
  if(p===null){
    var reg=((navigator.language||'fr-FR').split('-')[1]||'FR').toUpperCase();
    p=[C[reg]||'France'];ecrire(p);
    fetch('https://api.country.is/').then(function(r){return r.json()}).then(function(d){
      var n=C[d&&d.country];
      if(n&&!estManuel()){ecrire([n]);appliquer([n])}
    }).catch(function(){});
  }
  appliquer(p);
  document.addEventListener('click',surClic);
}
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',init);else init();
})();"""


def _h3(a, b, c):
    return f'<rect width="30" height="6.67" y="0" fill="{a}"/><rect width="30" height="6.67" y="6.67" fill="{b}"/><rect width="30" height="6.67" y="13.33" fill="{c}"/>'


def _v3(a, b, c):
    return f'<rect width="10" height="20" x="0" fill="{a}"/><rect width="10" height="20" x="10" fill="{b}"/><rect width="10" height="20" x="20" fill="{c}"/>'


FLAG_RECTS = {  # drapeaux en SVG (comme SnowFinder) : affichage identique sur Windows et téléphone
    "FR": _v3("#0055A4", "#fff", "#EF4135"), "IT": _v3("#009246", "#fff", "#CE2B37"), "AD": _v3("#10069F", "#FEDD00", "#D50032"),
    "CH": '<rect width="30" height="20" fill="#DA291C"/><rect x="13" y="4" width="4" height="12" fill="#fff"/><rect x="9" y="8" width="12" height="4" fill="#fff"/>',
    "ES": '<rect width="30" height="20" fill="#AA151B"/><rect y="5" width="30" height="10" fill="#F1BF00"/>',
    "AT": _h3("#C8102E", "#fff", "#C8102E"), "DE": _h3("#000", "#DD0000", "#FFCE00"), "SI": _h3("#fff", "#005DA4", "#ED1C24"),
    "LI": '<rect width="30" height="10" fill="#002B7F"/><rect y="10" width="30" height="10" fill="#CE1126"/>',
}
PAYS_CODE = {"France": "FR", "Autriche": "AT", "Suisse": "CH", "Italie": "IT", "Allemagne": "DE", "Espagne": "ES", "Andorre": "AD", "Slovénie": "SI", "Liechtenstein": "LI"}


def flag_svg(pays: str) -> str:
    code = PAYS_CODE.get(pays, "")
    rects = FLAG_RECTS.get(code, '<rect width="30" height="20" fill="#ccc"/>')
    return f'<svg viewBox="0 0 30 20" aria-hidden="true" focusable="false">{rects}</svg>'


def pays_tiles(pc: dict, flags: dict) -> str:
    """Tuiles pays façon SnowFinder : 3 pays visibles, puis « +N Autres » qui déplie le reste."""
    items = sorted(pc.items(), key=lambda kv: -kv[1])
    out = ""
    for i, (p, _n) in enumerate(items):
        cls = "pbtn" if i < 3 else "pbtn pextra"
        out += f'<button type="button" class="{cls}" data-pays="{esc(p)}"><b>{flag_svg(p)}</b><small>{esc(p)}</small></button>'
    if len(items) > 3:
        out += f'<button type="button" class="pbtn pmore" onclick="this.parentNode.classList.toggle(\'open\');this.hidden=true"><b>+{len(items) - 3}</b><small>Autres</small></button>'
    return out


SF_TOG = "var a=document.querySelector('.side-filtres'),s=document.querySelector('.sf-scrim');a.classList.toggle('open');s.classList.toggle('open')"


def filtre_sheet(pays_btns: str, sort_opts: str, crit_html: str, ad_html: str) -> str:
    """Feuille « Filtres » façon SnowFinder : en-tête Valider / Réinitialiser, pays, tri, critères, pubs."""
    sort_opts = "".join(f'<option value="{k}">{esc(v)}</option>' for k, v in TRIS)
    return (
        f'<button class="filtre-btn" type="button" onclick="{SF_TOG}">Filtres et tri</button>'
        f'<div class="sf-scrim" onclick="{SF_TOG}"></div>'
        '<aside class="side side-filtres" aria-label="Filtres et tri">'
        '<div class="sf-head"><div class="row"><h2>Filtres</h2>'
        f'<button class="sf-x" type="button" aria-label="Fermer" onclick="{SF_TOG}">✕</button></div>'
        '<div class="sf-btns">'
        f'<button class="sf-valider" type="button" onclick="{SF_TOG}">✓ Valider</button>'
        '<button class="sf-reset" id="reset-top" type="button">✕ Réinitialiser</button></div></div>'
        '<div class="side-box"><h3>Pays <span class="memo" id="memo" hidden>choix mémorisé</span></h3>'
        f'<div class="pays-btns">{pays_btns}</div></div>'
        f'{ROUTE_BOX}'
        '<details class="side-box fbox" open><summary><h3>Trier par</h3></summary>'
        f'<select id="sort" aria-label="Trier">{sort_opts}</select></details>'
        '<select id="grp" hidden></select>'
        f'{crit_html}'
        '<button class="reset" id="reset" type="button">Réinitialiser les filtres</button>'
        f'{ad_html}</aside>'
    )


def build_home() -> None:
    top = sorted(ITEMS, key=lambda it: (sort_key_rating(it), it["name"]))[: CFG.get("home", {}).get("top_n", 12)]
    groups = sorted({it.get(GROUP_KEY) for it in ITEMS if GROUP_KEY and it.get(GROUP_KEY)})
    group_opts = "".join(f'<option value="{esc(g)}">{esc(g)}</option>' for g in groups)
    has_data = lambda f: any(it.get(f["key"]) is not None for it in ITEMS)
    num_filters = [f for f in FIELDS if f.get("filter") and has_data(f)]
    num_html = ""
    for f in num_filters:
        num_html += (f'<select data-num="{esc(f["key"])}" aria-label="{esc(f["label"])}">'
                     f'<option value="">{esc(f["label"])}</option>'
                     f'<option value="small">Faible</option><option value="mid">Moyen</option><option value="big">Élevé</option></select>')
    has_rating = bool(RATING) and any(it.get(RATING["key"]) is not None for it in ITEMS)
    sort_opts = ('<option value="rating">Mieux notées</option>' if has_rating else '') + '<option value="route">Temps de route (ville choisie)</option><option value="photo">Avec photo d&#39;abord</option><option value="name">A → Z</option>'
    for f in FIELDS:
        if f.get("filter") and has_data(f):
            sort_opts += f'<option value="{esc(f["key"])}">{esc(f["label"])} ↓</option>'
    home = CFG.get("home", {})
    FLAGS = {"France": "🇫🇷", "Autriche": "🇦🇹", "Suisse": "🇨🇭", "Italie": "🇮🇹", "Allemagne": "🇩🇪", "Espagne": "🇪🇸", "Andorre": "🇦🇩", "Slovénie": "🇸🇮"}
    pc = {}
    for it in ITEMS:
        p = it.get("pays") or ""
        if p:
            pc[p] = pc.get(p, 0) + 1
    pays_btns = pays_tiles(pc, FLAGS)
    body = f"""<section class="sf-hero" style="background-image:url(/img/hero-ete.jpg)"><div class="sf-hero-in">
<h1>{esc(home.get('title', SITE['name']))}</h1>
<div class="sf-hero-bar">
<input id="q" type="search" placeholder="{esc(VOC['search_placeholder'])}" aria-label="Rechercher" autocomplete="off">
<button class="sf-hero-btn" type="button" onclick="document.getElementById('grid').scrollIntoView({{behavior:'smooth'}})">Rechercher →</button>
</div>
<div class="sf-hq" aria-label="Trouver rapidement"><button class="qchip" type="button" data-sort="rating"><span class="em">⭐ </span>Notées</button><button class="qchip" type="button" data-sort="rando_km"><span class="em">🥾 </span>Rando</button><button class="qchip" type="button" data-sort="lacs_15km"><span class="em">🌊 </span>Lacs</button><button class="qchip" type="button" data-sort="bp_km"><span class="em">🚵 </span>Bike park</button><button class="qchip" type="button" data-sort="alt_max"><span class="em">🏔️ </span>Altitude</button></div>
</div>
<p class="sf-hero-note">{len(ITEMS)} stations à comparer · randonnée, lacs, VTT et activités en famille</p>
</div></section>
<main><div class="wrap layout">
{filtre_sheet(pays_btns, sort_opts, crit_boxes(num_filters), ad_box("home"))}
<section class="main">
<h2 class="sect">Les stations à découvrir cet été</h2>
<p class="count" id="count"></p>
<div class="grid" id="grid">{''.join(card(it) for it in top)}</div>
<p class="notice info-long">Sur chaque carte : altitude maximale, kilomètres de sentiers de randonnée et nombre de lacs à moins de 15 km. Les chiffres viennent des données OpenStreetMap et DATAtourisme ; « Photo d\'illustration » signale un paysage générique quand la station n\'a pas sa propre photo. La note sur 5 est calculée à partir des mesures (sentiers de randonnée, VTT, lacs, activités, hébergements, activités nautiques, altitude), en comparant chaque station à toutes les autres : elle va de 2,5 à 4,9 et ne reflète pas d\'avis de visiteurs.</p>
<script>document.querySelectorAll('.qchip').forEach(function(b){{b.addEventListener('click',function(){{var s=document.getElementById('sort');if(s){{s.value=b.getAttribute('data-sort');s.dispatchEvent(new Event('change'))}}document.getElementById('grid').scrollIntoView({{behavior:'smooth'}})}})}});</script>
{carte_stations()}
<noscript><p><a href="/tous/">Voir toutes les {esc(VOC['items'])}</a></p></noscript>
<p><a class="btn alt" href="/tous/">Toutes les {esc(VOC['items'])}</a></p>
</section>
</div></main>
<script src="/app.js" defer></script>"""
    jl = ld({"@context": "https://schema.org", "@type": "WebSite", "name": SITE["name"], "url": BASE + "/",
             "potentialAction": {"@type": "SearchAction", "target": f"{BASE}/?q={{q}}", "query-input": "required name=q"}})
    write(DIST / "index.html", page(f"{SITE['name']} : {SITE.get('tagline', '')}", body, "/", SITE.get("description", ""), jl))


def build_all_list() -> None:
    catalog_page(f"Toutes les {VOC['items']} ({len(ITEMS)})", "/tous/", f"Toutes les {VOC['items']} ({len(ITEMS)}) | {SITE['name']}",
                 f"Liste complète des {len(ITEMS)} {VOC['items']} : fiches détaillées et comparatifs.", "Parcourez toutes les stations, filtrées par pays et par critères.")


def duel_url(d: dict) -> str:
    return f"/duels/{d['slug']}/"


# Duels : seuls les duels rédigés par l'IA (data/duels_ia.json, un par semaine, contrôlés) sont publiés.
# Les anciens duels automatiques (data/duels.json) restent masqués : texte trop pauvre. Section affichée dès le premier duel.
_DIA = ROOT / "data" / "duels_ia.json"
DUELS_ON = _DIA.exists() and bool(json.loads(_DIA.read_text(encoding="utf-8") or "[]"))


def load_duels() -> list[dict]:
    if not DUELS_ON:
        return []
    duels = load_json(_DIA, [])
    out = []
    for d in duels:
        a, b = BY_SLUG.get(d["a"]), BY_SLUG.get(d["b"])
        if not a or not b:
            print(f"! duel ignoré (fiche introuvable) : {d.get('a')} / {d.get('b')}", file=sys.stderr)
            continue
        d["slug"] = d.get("slug") or f"{a['slug']}-vs-{b['slug']}"
        d["_a"], d["_b"] = a, b
        out.append(d)
    return out


def duel_html(d: dict, tr: dict | None = None) -> str:
    """Page d'un duel ; avec tr (traduction), les textes sont remplacés par la version anglaise."""
    a, b = d["_a"], d["_b"]
    rows, wa, wb = "", 0, 0
    for f in FIELDS:
        va, vb = a.get(f["key"]), b.get(f["key"])
        ca = cb = ""
        if isinstance(va, (int, float)) and isinstance(vb, (int, float)) and va != vb and f.get("better"):
            a_wins = (va > vb) if f["better"] == "high" else (va < vb)
            ca, cb = ("win", "") if a_wins else ("", "win")
            wa += a_wins; wb += not a_wins
        rows += f'<tr><th>{esc(f["label"])}</th><td class="{ca}">{esc(fmt_field(f, va))}</td><td class="{cb}">{esc(fmt_field(f, vb))}</td></tr>'
    if RATING:
        rows = (f'<tr><th>{esc(RATING["label"])}</th><td>{esc(a.get(RATING["key"], "–"))}</td><td>{esc(b.get(RATING["key"], "–"))}</td></tr>') + rows
    if wa == wb:
        auto = "Les deux sont au coude à coude sur les critères chiffrés."
        auto_en = "Both are neck and neck on the measured criteria."
    else:
        lead, n = (a, wa) if wa > wb else (b, wb)
        auto = f"{lead['name']} l'emporte sur {n} critère{'s' if n > 1 else ''} chiffré{'s' if n > 1 else ''}."
        auto_en = f"{lead['name']} wins on {n} measured criteri{'a' if n > 1 else 'on'}."
    title = d.get("title") or f"{a['name']} ou {b['name']} : le duel"
    intro = d.get("intro", "")
    paras = d.get("paragraphs", [])
    if tr:
        title = tr.get("title") or title
        intro = tr.get("intro") or intro
        paras = tr.get("paragraphs") or paras
        auto = auto_en
    path = duel_url(d)
    body = f"""<main><div class="wrap">
<p class="crumbs"><a href="/">Accueil</a> › <a href="/duels/">Duels</a> › {esc(a['name'])} vs {esc(b['name'])}</p>
<h1>{esc(title)}</h1>
<p>{esc(intro)}</p>
<div class="panel"><table class="facts vs"><tr><th></th><th><a href="{item_url(a)}">{esc(a['name'])}</a></th><th><a href="{item_url(b)}">{esc(b['name'])}</a></th></tr>{rows}</table>
<p class="notice">{esc(auto)} Les cases vertes indiquent le meilleur résultat sur chaque critère chiffré.</p></div>
{''.join(f'<div class="panel"><p>{esc(p)}</p></div>' for p in paras)}
<p>{affiliate_buttons(a, True)}{affiliate_buttons(b, True)}</p>
</div></main>"""
    jl = breadcrumb_ld([("Accueil", "/"), ("Duels", "/duels/"), (title, path)])
    return page(f"{title} | {SITE['name']}", body, path, intro[:155], jl)


def build_duels(duels: list[dict]) -> None:
    import build_en
    for d in duels:
        path = duel_url(d)
        write(DIST / "duels" / d["slug"] / "index.html", duel_html(d))
        tr = EN_CONTENT["duels"].get(f"{d.get('a')}|{d.get('b')}")
        if tr:
            write(DIST / "en" / path.strip("/") / "index.html", build_en.french_to_english_page(duel_html(d, tr), path))


    lis = "".join(f'<li><a href="{duel_url(d)}">{esc(d.get("title") or d["_a"]["name"] + " ou " + d["_b"]["name"])}</a></li>' for d in duels)
    empty = "" if duels else "<p>Les premiers duels arrivent bientôt.</p>"
    body = f'<main><div class="wrap"><p class="crumbs"><a href="/">Accueil</a> › Duels</p><h1>Duels de {esc(VOC["items"])}</h1>{empty}<ul class="cols">{lis}</ul></div></main>'
    h = page(f"Duels de {VOC['items']} | {SITE['name']}", body, "/duels/", f"Comparez deux {VOC['items']} face à face.", noindex=not duels)
    write(DIST / "duels" / "index.html", h)
    write(DIST / "en" / "duels" / "index.html", build_en.french_to_english_page(h, "/duels/"))


def load_articles() -> list[dict]:
    arts = load_json(ROOT / "data" / "articles.json", []) + load_json(ROOT / "data" / "articles_ia.json", [])
    for a in arts:
        a["slug"] = a.get("slug") or slugify(a["title"])
    return sorted(arts, key=lambda a: a.get("date", ""), reverse=True)


_NOMS_LIENS = sorted({it["name"] for it in ITEMS if len(it["name"]) >= 5}, key=len, reverse=True)
_RE_NOMS = re.compile(r"(?<![\w-])(" + "|".join(re.escape(n) for n in _NOMS_LIENS) + r")(?![\w-])") if _NOMS_LIENS else None
_URL_PAR_NOM = {it["name"]: item_url(it) for it in ITEMS}


def paragraphe_liens(texte: str) -> str:
    """Échappe un paragraphe et relie chaque première mention d'une station à sa fiche."""
    if not _RE_NOMS:
        return esc(texte)
    morceaux, vus, reste = [], set(), texte
    pos = 0
    for m in _RE_NOMS.finditer(texte):
        nom = m.group(1)
        if nom in vus:
            continue
        vus.add(nom)
        morceaux.append(esc(texte[pos:m.start()]))
        morceaux.append(f'<a href="{_URL_PAR_NOM[nom]}">{esc(nom)}</a>')
        pos = m.end()
    morceaux.append(esc(texte[pos:]))
    return "".join(morceaux)


def article_html(a: dict, tr: dict | None = None) -> str:
    t = tr or {}
    title = t.get("title") or a["title"]
    src = t.get("paragraphs") or a.get("paragraphs", [])
    paras = "".join(f"<p>{paragraphe_liens(p)}</p>" for p in src)
    path = f"/articles/{a['slug']}/"
    body = f"""<main><div class="wrap"><p class="crumbs"><a href="/">Accueil</a> › <a href="/articles/">Articles</a></p>
<h1>{esc(title)}</h1><p class="notice">{esc(a.get('date', ''))}</p>{paras}</div></main>"""
    jl = ld({"@context": "https://schema.org", "@type": "Article", "headline": title, "datePublished": a.get("date", TODAY),
             "mainEntityOfPage": f"{BASE}{path}"})
    return page(f"{title} | {SITE['name']}", body, path, (t.get("excerpt") or a.get("excerpt", ""))[:155], jl)


MOIS_FR = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"]


def fr_date(iso: str, court: bool = False) -> str:
    """2026-11-30 -> « 30 novembre 2026 » (ou « 30 nov. » en version courte)."""
    try:
        y, m, d = (int(x) for x in (iso or "").split("-"))
    except ValueError:
        return iso or ""
    return f"{d} {MOIS_FR[m - 1][:3]}." if court else f"{d} {MOIS_FR[m - 1]} {y}"


def minutes_lecture(a: dict) -> int:
    mots = sum(len(p.split()) for p in (a.get("paragraphs") or []))
    return max(2, round(mots / 200))


def _fond(slug: str) -> str:
    """Photo d'illustration d'été (même source que les en-têtes) ; dégradé si aucune."""
    p = secours_photo({"slug": slug})
    return f"background:url({p}) center/cover no-repeat" if p else "background:linear-gradient(135deg,#2d6a4f,#1b4332)"


def _art_hero(a: dict) -> str:
    return (f'<a class="art-hero" href="/articles/{a["slug"]}/"><span class="art-bg" style="{_fond(a["slug"])}"></span>'
            f'<span class="art-shade"></span><span class="art-tag">{esc(a.get("categorie") or "Guide")}</span>'
            f'<span class="art-hero-txt"><span class="art-hero-t">{esc(a["title"])}</span>'
            f'<span class="art-meta">{esc(fr_date(a.get("date", "")))} · {minutes_lecture(a)} min de lecture</span></span></a>')


def _art_strip(a: dict) -> str:
    return (f'<a class="art-strip" href="/articles/{a["slug"]}/"><span class="art-bg" style="{_fond(a["slug"])}"></span>'
            f'<span class="art-strip-shade"></span><span class="art-strip-in"><span class="art-strip-t">{esc(a["title"])}</span>'
            f'<span class="art-strip-d">{esc(fr_date(a.get("date", ""), court=True))}</span></span>'
            f'<span class="art-strip-go">Lire →</span></a>')


def _duel_hero(d: dict) -> str:
    return (f'<a class="art-hero" href="{duel_url(d)}"><span class="art-bg" style="{_fond(d["slug"])}"></span>'
            f'<span class="art-shade"></span><span class="art-tag art-tag-duel">Duel</span>'
            f'<span class="art-hero-txt"><span class="art-hero-t">{esc(d["title"])}</span>'
            f'<span class="art-meta">Notre comparatif détaillé</span></span></a>')


def _duel_strip(d: dict) -> str:
    return (f'<a class="art-strip" href="{duel_url(d)}"><span class="art-bg" style="{_fond(d["slug"])}"></span>'
            f'<span class="art-strip-shade"></span><span class="art-strip-in"><span class="art-strip-t">{esc(d["title"])}</span></span>'
            f'<span class="art-strip-go">Voir →</span></a>')


def _bons_plans_cards() -> str:
    """Trois offres « Bons plans du moment », façon SnowFinder (texte sur photo, bouton doré)."""
    return "".join(
        f'<a class="sfbp-card" href="{esc(u)}" rel="sponsored nofollow noopener" target="_blank">'
        f'<span class="sfbp-img" style="background:url(/img/secours/{img}) center/cover no-repeat"></span>'
        f'<span class="sfbp-shade"></span><span class="sfbp-body"><span class="sfbp-by">Proposé par {esc(n)}</span>'
        f'<span class="sfbp-h">{esc(d)}</span><span class="sfbp-cta">Voir l\'offre →</span></span></a>'
        for u, img, n, d in _offres("actus")[:3])


def _art_head(titre: str, texte: str, extra: str = "") -> str:
    return (f'<section class="art-head"><div class="art-head-in"><h1>{esc(titre)}</h1><p>{esc(texte)}</p>{extra}</div></section>')


def build_articles(arts: list[dict], duels: list[dict]) -> None:
    import build_en
    for a in arts:
        path = f"/articles/{a['slug']}/"
        write(DIST / "articles" / a["slug"] / "index.html", article_html(a))
        tr = EN_CONTENT["articles"].get(a["title"])
        if tr:
            write(DIST / "en" / path.strip("/") / "index.html", build_en.french_to_english_page(article_html(a, tr), path))

    # Page Actus : en-tête avec bons plans, à la une (dernier article en grand, 2 anciens en bandeau), duels
    bp = f'<h2 class="sfbp-hero-t">🔥 Bons plans du moment</h2><div class="sfbp-grid">{_bons_plans_cards()}</div>'
    entete = _art_head("Actus & bons plans", "Les bons plans hébergement et nos derniers articles.", bp)
    une = '<div class="art-divider"><span></span><b>À la une</b><span></span></div>'
    if arts:
        derniers = (f'<div class="art-sec-head"><h2>Nos derniers articles</h2><a href="/articles/tous/">Voir tous les articles →</a></div>'
                    + _art_hero(arts[0]) + (f'<div class="art-strips">{"".join(_art_strip(a) for a in arts[1:3])}</div>' if len(arts) > 1 else ""))
    else:
        derniers = '<div class="art-sec-head"><h2>Nos derniers articles</h2></div><p>Les premiers articles arrivent bientôt.</p>'
    if duels:
        duel_bloc = (f'<div class="art-sec-head"><h2>Duel de stations</h2><a href="/duels/">Voir tous les duels →</a></div>'
                     + _duel_hero(duels[0]) + f'<div class="art-strips">{"".join(_duel_strip(d) for d in duels[1:3])}</div>')
    else:
        duel_bloc = ""
    body = (entete + f'<main><div class="wrap art-wrap">{une}{derniers}{duel_bloc}<div class="sfo-stay"></div></div></main>')
    h = page(f"Actus & bons plans | {SITE['name']}", body, "/articles/", f"Guides et actualités sur les {VOC['items']}.", noindex=not arts)
    write(DIST / "articles" / "index.html", h)
    write(DIST / "en" / "articles" / "index.html", build_en.french_to_english_page(h, "/articles/"))

    # Page « Tous les articles » : même en-tête, liste complète (mise à jour automatiquement)
    cartes = "".join(
        f'<a class="art-card2" href="/articles/{a["slug"]}/"><span class="art-card2-img" style="{_fond(a["slug"])}"></span>'
        f'<span class="art-card2-body"><span class="art-card2-d">{esc(fr_date(a.get("date", "")))}</span>'
        f'<span class="art-card2-t">{esc(a["title"])}</span><span class="art-card2-x">{esc((a.get("excerpt") or "")[:160])}</span></span></a>'
        for a in arts)
    body2 = (_art_head("Tous les articles", "Tous nos guides et bons plans, du plus récent au plus ancien.")
             + f'<main><div class="wrap art-wrap"><p class="crumbs"><a href="/">Accueil</a> › <a href="/articles/">Actus &amp; bons plans</a> › Tous les articles</p>'
             + (f'<div class="art-grid">{cartes}</div>' if arts else "<p>Les premiers articles arrivent bientôt.</p>") + "</div></main>")
    h2 = page(f"Tous les articles | {SITE['name']}", body2, "/articles/tous/", f"Tous les guides et actualités sur les {VOC['items']}.", noindex=not arts)
    write(DIST / "articles" / "tous" / "index.html", h2)
    write(DIST / "en" / "articles" / "tous" / "index.html", build_en.french_to_english_page(h2, "/articles/tous/"))


def build_legal() -> None:
    L = CFG.get("legal", {})
    body = f"""<main><div class="wrap"><h1>Mentions légales</h1>
<div class="panel"><p><strong>Éditeur :</strong> {esc(L.get('publisher', ''))} — SIRET {esc(L.get('siret', ''))}<br>
{('<strong>Adresse :</strong> ' + esc(L['address']) + '<br>') if L.get('address') else ''}{('<strong>Directeur de la publication :</strong> ' + esc(L['director']) + '<br>') if L.get('director') else ''}
<strong>Contact :</strong> <a href="/contact/">formulaire de contact</a>{(' · ' + esc(SITE['contact_email'])) if SITE.get('contact_email') else ''}<br>
<strong>Hébergeur :</strong> {esc(L.get('host', ''))}</p>
<p>{esc(L.get('affiliate_notice', ''))}</p>
<p>{esc(L.get('data_notice', ''))}</p>
<p>Les informations de ce site sont données à titre indicatif ; vérifiez-les auprès des sites officiels avant de réserver.</p></div></div></main>"""
    write(DIST / "mentions-legales" / "index.html", page(f"Mentions légales | {SITE['name']}", body, "/mentions-legales/", noindex=True))


def build_contact() -> None:
    endpoint = SITE.get("contact_endpoint", "")
    css = (".ct-card{max-width:520px;margin:24px auto;background:#fff;border-radius:16px;padding:28px;box-shadow:0 10px 30px rgba(0,0,0,.08)}"
           ".ct-card h1{font-size:26px;margin:0 0 6px;color:#1b4332}"
           ".ct-sub{color:#6b7f74;font-size:14px;margin:0 0 20px}"
           ".ct-card label{display:block;font-size:13px;font-weight:600;color:#1b4332;margin:14px 0 6px}"
           ".ct-card input,.ct-card select,.ct-card textarea{width:100%;box-sizing:border-box;padding:11px 12px;border:1px solid #cfe3d7;border-radius:10px;background:#f6faf7;font:inherit;font-size:15px}"
           ".ct-card textarea{min-height:130px;resize:vertical}"
           ".ct-actions{display:flex;justify-content:flex-end;gap:10px;margin-top:20px}"
           ".ct-btn{padding:11px 20px;border-radius:10px;border:1px solid #cfe3d7;background:#fff;color:#1b4332;font:inherit;font-weight:600;cursor:pointer;text-decoration:none}"
           ".ct-send{background:#2d6a4f;color:#fff;border-color:#2d6a4f}")
    if endpoint:
        form = (f'<form method="POST" action="{esc(endpoint)}">'
                '<input type="hidden" name="_subject" value="Contact MountainSummer">'
                '<label for="ct-sujet">Sujet</label>'
                '<select id="ct-sujet" name="sujet">'
                '<option>Question générale</option>'
                '<option>Signaler une erreur sur une station</option>'
                '<option>Suggérer une station</option>'
                '<option>Autre</option></select>'
                '<label for="ct-email">Votre email</label>'
                '<input id="ct-email" type="email" name="email" placeholder="votre@email.fr" required>'
                '<label for="ct-msg">Message</label>'
                '<textarea id="ct-msg" name="message" placeholder="Votre message..." required></textarea>'
                '<input type="text" name="_gotcha" style="display:none" tabindex="-1" autocomplete="off">'
                '<div class="ct-actions"><a class="ct-btn" href="/">Annuler</a>'
                '<button class="ct-btn ct-send" type="submit">Envoyer</button></div></form>')
    else:
        form = '<p>Le formulaire sera bientôt disponible.</p>'
    body = ('<main><div class="ct-card"><h1>Nous contacter</h1>'
            '<p class="ct-sub">Une question, une suggestion, une erreur à signaler ? On vous répond rapidement !</p>'
            f'{form}</div></main><style>{css}</style>')
    write(DIST / "contact" / "index.html", page(f"Contact | {SITE['name']}", body, "/contact/", "Contactez MountainSummer."))


def hb_links(it: dict) -> str:
    return affiliate_buttons(it).replace('class="btn"', 'class="btn alt"')


HB_TAGS = [("famille", "👨‍👩‍👧 En famille", lambda i: (i.get("activites") or 0) >= 1),
           ("rando", "🥾 Randonnée", lambda i: (i.get("rando_km") or 0) >= 100),
           ("vtt", "🚵 VTT", lambda i: (i.get("vtt_km") or 0) >= 20),
           ("lacs", "🏊 Lacs et baignade", lambda i: (i.get("lacs_15km") or 0) >= 5),
           ("haute", "⛰ Haute altitude", lambda i: (i.get("alt_max") or 0) >= 2000)]


def _nrm(s: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")


def build_hebergement() -> None:
    rows = "".join(
        f'<li data-pays="{esc(it.get("pays") or "")}" data-tags="{" ".join(k for k, _, f in HB_TAGS if f(it))}" data-nom="{esc(_nrm(it["name"]))}">'
        f'<a href="{item_url(it)}">{esc(it["name"])}</a> · {hb_links(it)}</li>'
        for it in sorted(ITEMS, key=lambda i: i["name"]))
    flags = {"France": "🇫🇷", "Autriche": "🇦🇹", "Suisse": "🇨🇭", "Italie": "🇮🇹", "Allemagne": "🇩🇪", "Espagne": "🇪🇸", "Andorre": "🇦🇩", "Slovénie": "🇸🇮"}
    pc = {}
    for it in ITEMS:
        if it.get("pays"):
            pc[it["pays"]] = pc.get(it["pays"], 0) + 1
    pays_btns = pays_tiles(pc, flags)
    chips = "".join(f'<button type="button" class="hb-chip" data-tag="{k}">{esc(lib)}</button>' for k, lib, _ in HB_TAGS)
    datalist = "".join(f'<option value="{esc(it["name"])}">' for it in sorted(ITEMS, key=lambda i: i["name"]))
    raccourcis = [("Début juillet", "2027-07-01", "2027-07-08"), ("Mi-juillet", "2027-07-10", "2027-07-17"),
                  ("Fin juillet", "2027-07-24", "2027-07-31"), ("Août", "2027-08-07", "2027-08-14"), ("15 août", "2027-08-14", "2027-08-17")]
    raccs = "".join(f'<button type="button" class="hb-chip hb-date" data-a="{a}" data-d="{d}">{esc(l)}</button>' for l, a, d in raccourcis)
    top = sorted(ITEMS, key=lambda i: -(i.get("rando_km") or 0))[:8]
    strip = "".join(
        f'<a class="hb-st" href="{item_url(it)}"><span class="hb-st-img" style="{_fond(it["slug"])}"></span>'
        f'<span class="hb-st-t"><b>{esc(it["name"])}</b><small>{str(it.get("rando_km") or 0).replace(".", ",")} km de sentiers</small></span></a>'
        for it in top)
    carte = f"""<div class="hb-card">
<div class="hb-modes"><button type="button" class="hb-mode active" data-mode="seul">🛏 Logement seul</button><button type="button" class="hb-mode" data-mode="vol">✈️ Logement + vol</button></div>
<div class="hb-labels"><span>📍 Destination / station</span><span>📅 Dates</span></div>
<div class="hb-row"><input id="hbDest" class="hb-dest" list="hbStations" placeholder="Ex : Chamonix, Abondance…" autocomplete="off"><datalist id="hbStations">{datalist}</datalist>
<button type="button" class="hb-chip hb-date" data-a="2027-07-10" data-d="2027-07-17" id="hbDefault">Une semaine à mi-juillet</button></div>
<div class="hb-raccs"><span class="hb-small">Raccourcis dates :</span>{raccs}</div>
<div class="hb-small hb-lab">Style de séjour</div>
<div class="hb-chips">{chips}</div>
<button type="button" class="hb-cta" id="hbGo">🔍 Voir les hébergements</button>
<p class="hb-foot" id="hbFoot"></p>
</div>"""
    body = (_art_head("Trouvez votre hébergement pour l'été", "Une recherche d'hébergement pour chaque station de montagne, avec les dates de votre séjour.")
            + f'<main><div class="wrap hb-wrap">{carte}'
            f'<div class="pays-btns">{pays_btns}</div><p class="count" id="count"></p>'
            '<p class="notice">Une recherche d\'hébergement pour chaque station. Certains liens sont des liens d\'affiliation : nous pouvons percevoir une commission, sans surcoût pour vous.</p>'
            f'<ul class="heb-list">{rows}</ul>'
            f'<div class="sfo-stay"></div>'
            f'<div class="hb-strip-t"><b>Les stations avec le plus de sentiers</b></div><div class="hb-strip">{strip}</div></div></main>')
    js = ("<script>(function(){"
          "var li=[].slice.call(document.querySelectorAll('.heb-list li'));var tags={},dest='',pays=[];"
          "function f(){var n=0;li.forEach(function(x){var ok=true;"
          "if(pays.length)ok=ok&&pays.indexOf(x.getAttribute('data-pays'))>=0;"
          "var t=Object.keys(tags);if(t.length)ok=ok&&t.every(function(k){return (' '+x.getAttribute('data-tags')+' ').indexOf(' '+k+' ')>=0});"
          "if(dest)ok=ok&&x.getAttribute('data-nom').indexOf(dest)>=0;"
          "x.hidden=!ok;if(ok)n++});"
          "var c=document.getElementById('count');if(c)c.textContent=n+' station'+(n>1?'s':'');"
          "var ft=document.getElementById('hbFoot');if(ft)ft.textContent=n?'':'Aucune station ne correspond : retirez un critère.';}"
          "document.querySelectorAll('.hb-chip[data-tag]').forEach(function(b){b.addEventListener('click',function(){var k=b.getAttribute('data-tag');if(tags[k]){delete tags[k];b.classList.remove('on')}else{tags[k]=1;b.classList.add('on')}f()})});"
          "document.querySelectorAll('.hb-date').forEach(function(b){b.addEventListener('click',function(){var a=document.getElementById('sej-a'),d=document.getElementById('sej-d');if(a&&d){a.value=b.getAttribute('data-a');d.value=b.getAttribute('data-d');a.dispatchEvent(new Event('change'))}document.querySelectorAll('.hb-date').forEach(function(x){x.classList.remove('on')});b.classList.add('on')})});"
          "var d=document.getElementById('hbDest');if(d)d.addEventListener('input',function(){dest=d.value.toLowerCase().normalize('NFD').replace(/[\\u0300-\\u036f]/g,'').replace(/[^a-z0-9]+/g,' ').trim();f()});"
          "document.querySelectorAll('.hb-mode').forEach(function(b){b.addEventListener('click',function(){document.querySelectorAll('.hb-mode').forEach(function(x){x.classList.remove('active')});b.classList.add('active')})});"
          "var g=document.getElementById('hbGo');if(g)g.addEventListener('click',function(){f();document.querySelector('.heb-list').scrollIntoView({behavior:'smooth'})});"
          "document.addEventListener('ms-pays',function(){pays=[].slice.call(document.querySelectorAll('.pbtn[data-pays].on')).map(function(b){return b.getAttribute('data-pays')});f()});"
          "document.addEventListener('click',function(e){if(e.target.closest&&e.target.closest('.pbtn[data-pays]'))setTimeout(function(){pays=[].slice.call(document.querySelectorAll('.pbtn[data-pays].on')).map(function(b){return b.getAttribute('data-pays')});f()},0)});"
          "f();})();</script>")
    write(DIST / "hebergement" / "index.html", page(f"Hébergement | {SITE['name']}", body + js, "/hebergement/", "Trouvez où dormir dans chaque station de montagne en été."))


WMO_ICON = [(0, "☀️", "Ciel dégagé"), (3, "⛅", "Peu nuageux"), (48, "🌫️", "Brouillard"), (67, "🌧️", "Pluie"),
            (77, "❄️", "Neige"), (82, "🌦️", "Averses"), (99, "⛈️", "Orage")]


def wmo(code) -> tuple[str, str]:
    if code is None:
        return "·", ""
    for lim, ic, lab in WMO_ICON:
        if code <= lim:
            return ic, lab
    return "⛈️", "Orage"


def build_meteo() -> None:
    data = load_json(ROOT / "data" / "meteo.json", {"stations": {}})
    st = data.get("stations", {})
    FLAGS = {"France": "🇫🇷", "Autriche": "🇦🇹", "Suisse": "🇨🇭", "Italie": "🇮🇹", "Allemagne": "🇩🇪", "Espagne": "🇪🇸", "Andorre": "🇦🇩", "Slovénie": "🇸🇮"}
    pc = {}
    for it in ITEMS:
        if it.get("pays"):
            pc[it["pays"]] = pc.get(it["pays"], 0) + 1
    pays_btns = pays_tiles(pc, FLAGS)
    rows = []
    for it in sorted(ITEMS, key=lambda i: i["name"]):
        m = st.get(it["slug"]) or {}
        ic, lab = wmo(m.get("code")) if m else ("", "")
        t = "" if m.get("t") is None else f"{round(m['t'])}°"
        days = "".join(
            f'<span class="dday"><b>{esc(d["d"][8:10])}/{esc(d["d"][5:7])}</b>{wmo(d.get("code"))[0]}'
            f'<em>{round(d["max"])}°</em> <small>{round(d["min"])}°</small></span>'
            for d in m.get("days", [])[:5] if d.get("max") is not None and d.get("min") is not None)
        rows.append(f'<a class="mrow" data-slug="{esc(it["slug"])}" data-pays="{esc(it.get("pays", ""))}" data-name="{esc(_nrm(it["name"]))}" href="{item_url(it)}">'
                    f'<div class="mhead"><span class="mname">{esc(it["name"])}</span><span class="mnow" title="{esc(lab)}">{ic} <b>{t or "—"}</b></span></div>'
                    f'<div class="mregion">{esc(it.get("region") or it.get("pays") or "")}</div>'
                    f'<div class="mdays">{days}</div></a>')
    updated = esc(data.get("updated", ""))
    if any(st.values()):
        notice = f'<p class="notice">Données Open-Meteo, mises à jour chaque jour. Dernière mise à jour : {updated}.</p>'
    else:
        notice = '<p class="notice">Les prévisions arrivent bientôt : la première mise à jour automatique est en cours.</p>'
    chips = '<button type="button" class="hb-chip" id="mfav">♡ Mes favoris</button>'
    body = (f'<section class="hero hero-img hero-ete" style="background-image:linear-gradient(180deg,rgba(18,58,42,.12),rgba(18,58,42,.42)),url(/img/hero-ete.jpg)"><div class="wrap">'
            '<h1>La météo des stations d\'été</h1><p>La température du jour et les 5 prochains jours, pour chaque station.</p>'
            '<div class="search"><input id="q" type="search" placeholder="Rechercher une station…" aria-label="Rechercher" autocomplete="off"></div>'
            '</div></section>'
            '<main><div class="wrap layout"><aside class="side">'
            f'<div class="side-box"><h3>Pays</h3><div class="pays-btns">{pays_btns}</div></div>'
            '<div class="side-box"><h3>Filtres rapides</h3><div class="mchips">' + chips + '</div></div>'
            '<button class="reset" id="reset" type="button">Réinitialiser les filtres</button>'
            '</aside><section class="main"><h2 class="sect">Prévisions par station</h2>'
            f'<p class="count" id="count"></p>{notice}<div class="panel" id="vide" hidden><p>Aucune station en favori. Touchez ♡ sur une fiche pour la retrouver ici.</p><p><a class="btn alt" href="/tous/">Voir les stations</a></p></div><div class="mlist" id="mlist">{"".join(rows)}</div></section></div></main>'
            '<script>(function(){var q=document.getElementById("q"),rows=[].slice.call(document.querySelectorAll(".mrow")),btns=[].slice.call(document.querySelectorAll(".pbtn[data-pays]")),c=document.getElementById("count"),vide=document.getElementById("vide"),fav=document.getElementById("mfav"),on=false;'
            'var favs=[];try{favs=JSON.parse(localStorage.getItem("ms-fav")||"[]")}catch(e){}'
            'function norm(s){return (s||"").toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g,"")}'
            'function ps(){return btns.filter(function(x){return x.classList.contains("on")}).map(function(x){return x.getAttribute("data-pays")})}'
            
            'function go(){var s=norm(q.value),p=ps(),n=0;rows.forEach(function(r){var ok=true;'
            'if(on)ok=ok&&favs.indexOf(r.getAttribute("data-slug"))>=0;'
            'if(p.length)ok=ok&&p.indexOf(r.getAttribute("data-pays"))>=0;'
            
            'if(s)ok=ok&&r.getAttribute("data-name").indexOf(s)>=0;'
            'r.style.display=ok?"":"none";if(ok)n++});'
            'vide.hidden=!(on&&n===0);c.textContent=n?n+" station"+(n>1?"s":""):"Aucune station ne correspond";}'
            'fav.addEventListener("click",function(){on=!on;fav.classList.toggle("on",on);go()});'
            
            'btns.forEach(function(b){b.addEventListener("click",function(){b.classList.toggle("on");go()})});'
            'document.getElementById("reset").addEventListener("click",function(){q.value="";on=false;fav.classList.remove("on");btns.forEach(function(x){x.classList.remove("on")});go()});'
            'q.addEventListener("input",go);document.addEventListener("ms-pays",go);go()})();</script>')
    write(DIST / "meteo" / "index.html", page(f"Météo des stations | {SITE['name']}", body, "/meteo/", "Météo et prévisions à 5 jours pour chaque station de montagne en été."))


def build_partenaires() -> None:
    body = (hero_block("Partenariats", "Faites connaître votre station aux personnes qui préparent leur été en montagne.")
            + '<main><div class="wrap" style="max-width:760px;margin:0 auto">'
            '<div class="panel"><h2>Devenir partenaire</h2>'
            '<p>MountainSummer référence les stations de montagne pour l\'été : randonnée, lacs, activités et hébergements. '
            'Une station partenaire voit sa fiche relue avec son office de tourisme : chiffres, activités, photos et liens d\'hébergement à jour.</p>'
            '<ul class="pts"><li>Un badge « Partenaire » sur votre fiche et votre vignette</li>'
            '<li>Une fiche relue avec vous avant publication</li>'
            '<li>Votre station présentée sur cette page</li></ul>'
            '<p><a class="btn" href="/contact/">Nous écrire</a></p></div>'
            '<div class="panel"><h2>Nos stations partenaires</h2>'
            '<p class="notice">Pas encore de station partenaire : la première fiche relue apparaîtra ici.</p></div>'
            '</div></main>')
    write(DIST / "partenaires" / "index.html", page(f"Partenariats | {SITE['name']}", body, "/partenaires/", "Devenir station partenaire de MountainSummer."))


def build_404() -> None:
    body = '<main><div class="wrap"><h1>Page introuvable</h1><p><a href="/">Retour à l\'accueil</a> ou <a href="/tous/">toutes les fiches</a>.</p></div></main>'
    write(DIST / "404.html", page(f"Page introuvable | {SITE['name']}", body, "/404.html", noindex=True))


APP_JS = r"""(function(){
var grid=document.getElementById('grid'),q=document.getElementById('q'),grp=document.getElementById('grp'),sort=document.getElementById('sort'),count=document.getElementById('count');
if(!grid)return;
var data=null,nums=[].slice.call(document.querySelectorAll('select[data-num]'));
var ini=new URLSearchParams(location.search).get('q');if(ini)q.value=ini;
function norm(s){return (s||'').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g,'')}
function esc(s){return String(s==null?'':s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]})}
function load(cb){if(data)return cb();fetch('/items.json').then(function(r){return r.json()}).then(function(d){data=d;cb()})}
function tercile(key){var v=data.map(function(i){return i.n[key]}).filter(function(x){return x!=null}).sort(function(a,b){return a-b});return [v[Math.floor(v.length/3)],v[Math.floor(2*v.length/3)]]}
var cuts={};
var CITIES=__CITIES__,from=document.getElementById('from'),tmax=document.getElementById('tmax');
function km(a,b,c,d){var R=6371,r=Math.PI/180,x=(c-a)*r,y=(d-b)*r,h=Math.sin(x/2)*Math.sin(x/2)+Math.cos(a*r)*Math.cos(c*r)*Math.sin(y/2)*Math.sin(y/2);return 2*R*Math.asin(Math.sqrt(h))}
function minutes(i){if(!from||!from.value||i.la==null)return null;var ct=CITIES.filter(function(x){return x[0]===from.value})[0];if(!ct)return null;return Math.round(km(ct[1],ct[2],i.la,i.lo)*1.3/85*60)}
var pbtns=[].slice.call(document.querySelectorAll('.pbtn[data-pays]')),resets=[].slice.call(document.querySelectorAll('#reset,#reset-top'));
function paysSel(){return pbtns.filter(function(x){return x.classList.contains('on')}).map(function(x){return x.getAttribute('data-pays')})}
pbtns.forEach(function(b){b.addEventListener('click',function(){b.classList.toggle('on');go()})});
resets.forEach(function(r){r.addEventListener('click',function(){pbtns.forEach(function(x){x.classList.remove('on')});q.value='';grp.value='';sort.value='rating';nums.forEach(function(n){n.value=''});go()})});
var tgs=[].slice.call(document.querySelectorAll('.tg')),fb=document.querySelector('.filtre-btn');
function actSel(){return tgs.filter(function(x){return x.getAttribute('aria-pressed')==='true'}).map(function(x){return x.getAttribute('data-act')})}
tgs.forEach(function(b){b.addEventListener('click',function(){b.setAttribute('aria-pressed',b.getAttribute('aria-pressed')==='true'?'false':'true');go()})});
resets.forEach(function(r){r.addEventListener('click',function(){tgs.forEach(function(x){x.setAttribute('aria-pressed','false')});if(tmax)tmax.value='';go()})});
function render(){
 if(fb){var nf=actSel().length+nums.filter(function(n){return n.value}).length;fb.textContent='Filtres et tri'+(nf?' ('+nf+')':'')}
 var t=norm(q.value),g=grp.value,s=sort.value;
 var list=data.filter(function(i){
  if(t&&norm(i.name+' '+i.sub).indexOf(t)<0)return false;
  if(g&&i.g!==g)return false;
  var pl=paysSel();if(pl.length&&pl.indexOf(i.pa)<0)return false;
  if(tmax&&tmax.value){var mt=minutes(i);if(mt==null||mt>+tmax.value)return false}
  for(var k=0;k<nums.length;k++){var key=nums[k].getAttribute('data-num'),m=nums[k].value;if(!m)continue;var v=i.n[key];if(v==null)return false;
   if(!(v>=+m))return false}
  var ac=actSel();for(var j=0;j<ac.length;j++){if((i.a||[]).indexOf(ac[j])<0)return false}
  return true});
 list.sort(function(a,b){if(s==='route'){var ma=minutes(a),mb=minutes(b);return (ma==null?1e9:ma)-(mb==null?1e9:mb)}if(s==='photo')return ((a.p&&!a.i)?0:1)-((b.p&&!b.i)?0:1)||a.name.localeCompare(b.name,'fr');if(s==='name')return a.name.localeCompare(b.name,'fr');if(s==='rating')return (b.r||0)-(a.r||0)||a.name.localeCompare(b.name,'fr');var va=a.n[s],vb=b.n[s];return (vb==null?-1:vb)-(va==null?-1:va)||a.name.localeCompare(b.name,'fr')});
 count.textContent=list.length+' résultat'+(list.length>1?'s':'');
 grid.innerHTML=list.slice(0,60).map(function(i){return '<div class="cw"><a class="card" href="/'+i.s+'/"><div class="cph">'+(i.p?'<img class="thumb" src="'+i.p+'" alt="'+esc(i.name)+' en été" width="800" height="450" loading="lazy">'+(i.i?'<span class="illu">Photo d\'illustration</span>':''):'')+(i.r!=null?'<span class="badge" title="Note MountainSummer">⭐ '+esc(i.r)+'/5</span>':'')+'<div class="cov"><h3>'+esc(i.name)+'</h3><div class="sub">'+esc(i.sub)+'</div></div></div>'+i.box+'</a><button class="fav-btn" type="button" data-fav="'+i.s+'" aria-label="Ajouter aux favoris">♡</button><a class="cmp-btn" href="/comparer/?s='+i.s+'" aria-label="Comparer">⚖</a></div>'}).join('')+(list.length>60?'<p class="count">… et '+(list.length-60)+' autres : affinez la recherche.</p>':'')
}
function go(){load(render)}
document.addEventListener('ms-pays',function(){go()});
var timer;q.addEventListener('input',function(){clearTimeout(timer);timer=setTimeout(go,120)});
[grp,sort,from,tmax].concat(nums).forEach(function(e){if(e)e.addEventListener('change',go)});
q.addEventListener('focus',function(){load(function(){})},{once:true});
if(ini||grid.getAttribute('data-all')||document.querySelector('.pbtn.on'))go();
})();"""


EXTRA_CSS = """
.hero-img h1,.hero-img h1 *,.hero-img p,.hero-img .hero-stats{color:#fff !important;text-shadow:0 2px 12px rgba(0,0,0,.45)}
.topicons{margin-left:auto}
@media (max-width:900px){.info-long{display:none}.hero-ete p{display:none}.hero-img h1{font-size:1.6rem}.qchip .em{display:none}.qchips{flex-wrap:nowrap;gap:5px;overflow-x:auto;scrollbar-width:none}.qchips::-webkit-scrollbar{display:none}.qchip{flex:1 1 0;min-width:0;white-space:nowrap;font-size:.7rem;padding:7px 4px;text-align:center}.hero-stats,.hero-img p+p{display:none}.hero-img{padding:26px 0 22px}}
@media (max-width:900px){header.top .mainnav{display:none}header.top .wrap{padding:0 14px}}
.sideads{display:block}
.sideads-main{min-width:0}
.ad-col{display:none}
@media(min-width:901px){
.sideads{display:grid;grid-template-columns:200px minmax(0,1fr) 200px;gap:22px;align-items:start}
.ad-col{display:flex;flex-direction:column;gap:14px;position:sticky;top:84px;margin-top:20px}
.ad-col .ad-card{min-height:200px}
}
.qchips{display:flex;gap:8px;flex-wrap:wrap;margin-top:14px}
.qchip{font:inherit;font-size:.88rem;font-weight:600;color:#fff;background:rgba(255,255,255,.16);border:1px solid rgba(255,255,255,.35);border-radius:99px;padding:8px 14px;cursor:pointer;backdrop-filter:blur(4px)}
.qchip:hover{background:rgba(255,255,255,.28)}
.ad-box{display:flex;flex-direction:column;gap:12px;margin-top:16px}
.ad-h{margin:0;color:#1b4332}
.ad-card{position:relative;display:block;min-height:150px;border-radius:18px;overflow:hidden;text-decoration:none;background:#2d6a4f center/cover;color:#fff;box-shadow:0 8px 22px rgba(18,58,42,.18)}
.ad-card::before{content:"";position:absolute;inset:0;background:linear-gradient(180deg,rgba(18,58,42,.05) 20%,rgba(18,58,42,.88) 100%)}
.ad-tag{position:absolute;top:10px;left:10px;z-index:1;background:#f2c94c;color:#1b4332;font-size:.66rem;font-weight:800;letter-spacing:.06em;border-radius:99px;padding:4px 9px}
.ad-txt{position:absolute;left:12px;right:12px;bottom:12px;z-index:1;display:flex;flex-direction:column;gap:3px}
.ad-txt b{font-family:"DM Serif Display",Georgia,serif;font-weight:400;font-size:1.15rem;line-height:1.15}
.ad-txt small{font-size:.8rem;opacity:.92}
.ad-btn{align-self:flex-start;margin-top:6px;background:#f2c94c;color:#1b4332;font-weight:700;font-size:.82rem;border-radius:99px;padding:7px 14px}
.topicons{display:flex;gap:8px;align-items:center}
.topic{font-size:1.1rem;text-decoration:none;background:#eef7f1;border:1px solid #cfe5d6;border-radius:99px;padding:4px 12px;color:#1b4332;font-weight:700}
.heberg-partner{display:flex;align-items:center;gap:10px;padding:10px;border:1px solid #cfe5d6;border-radius:14px;margin-bottom:8px;text-decoration:none;background:#fff;color:#1b4332}
.heberg-partner:hover{background:#f4faf6}
.hp-logo{font-size:1.3rem;width:40px;height:40px;background:#eef7f1;border-radius:10px;display:flex;align-items:center;justify-content:center;flex:0 0 40px}
.hp-txt b{display:block;font-size:.95rem}.hp-txt small{display:block;color:#5c6f63;font-size:.8rem}
body{background:linear-gradient(rgba(238,247,241,.93),rgba(238,247,241,.97)),url(/img/hero-ete.jpg) center top/cover fixed}
.panel,.side-box,.card,.tile,.fbox,.carte{background:#fff;border:1px solid #cfe5d6;box-shadow:0 6px 20px rgba(18,58,42,.10)}
.sect{border-left:4px solid #52b788;padding-left:12px}
@media (min-width:901px){.layout{grid-template-columns:230px minmax(0,1fr)}}
.sfbn{display:none}
@media (max-width:900px){
.sfbn{display:flex;position:fixed;left:0;right:0;bottom:0;height:58px;background:#fff;border-top:2px solid #cfe5d6;z-index:45;box-shadow:0 -4px 14px rgba(18,58,42,.08)}
.sfbn a{flex:1;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:2px;color:#1b4332;text-decoration:none;font-weight:600;font-size:.66rem;line-height:1.1;text-align:center;min-width:0}
.sfbn a .ic{font-size:1.05rem;line-height:1}
.sfbn a:first-child{color:#fff;background:#2d6a4f;margin:5px 6px;border-radius:14px;font-size:.66rem}
body{padding-bottom:70px}
.filtre-btn{bottom:72px}
}
.fbox summary{background:#eef7f1;border-bottom:1px solid #d9eadf}
.fbox summary h3{font-family:"DM Serif Display",Georgia,serif;font-weight:400;font-size:.98rem}
@media (max-width:600px){
.grid{grid-template-columns:1fr;gap:14px}}@media (min-width:1000px){.grid{grid-template-columns:repeat(3,minmax(0,1fr));gap:14px}.wrap.layout{max-width:1240px}}@media (max-width:600px){
.card .cov h3{font-size:.92rem}
.card{border-radius:16px}
}
html,body{max-width:100%;overflow-x:clip}header.top{position:sticky;top:0;z-index:60}
img{max-width:100%;height:auto}
@media (max-width:600px){
header .wrap,.nav-wrap{flex-wrap:wrap;gap:8px}
nav a{font-size:.85rem}
.hero-img{padding:36px 0 30px}
.hero-img h1{font-size:1.85rem;line-height:1.15}
.hero-img p{font-size:.98rem}
.hero-stats{font-size:.9rem}
.card{padding:12px}
.card .thumb,.cph .thumb{aspect-ratio:16/10}.card .chips{gap:5px}.card .chip{font-size:.7rem;padding:2px 7px;white-space:nowrap}
.cov{padding:36px 12px 10px}
.cov h3{font-size:1rem}
.cov .sub{font-size:.82rem}
.chips{gap:6px}
.chip{font-size:.75rem}
.card .badge,.cph .badge{top:8px;left:8px;right:auto;bottom:auto;z-index:4;background:#fff;color:#1b4332;font-weight:700;padding:3px 9px;border-radius:99px;box-shadow:0 2px 8px rgba(0,0,0,.18)}
.illu{top:40px;left:8px}
.fav-btn,.cmp-btn{top:8px;width:30px;height:30px;font-size:14px}
.fav-btn{right:8px}.cmp-btn{right:44px}
.tiles{grid-template-columns:1fr 1fr;gap:8px}
.tile b{font-size:1.05rem}
.panel{padding:16px}
#carte-map{height:300px!important}
.pays-row .pbtn{font-size:.85rem;padding:8px 12px}
.btn{padding:12px 16px}
.fiche-layout .side{margin-top:8px}
}
.filtre-btn,.filtre-close{display:none}
.pays-row{display:flex;gap:8px;overflow-x:auto;padding:4px 0 14px;scrollbar-width:none}
.pays-row::-webkit-scrollbar{display:none}.pays-row .pbtn{flex:0 0 auto;white-space:nowrap}
@media (max-width:900px){
.filtre-btn{display:block;position:fixed;left:50%;transform:translateX(-50%);bottom:92px;z-index:46;background:#1b4332;color:#fff;border:0;border-radius:99px;padding:12px 22px;font-weight:700;box-shadow:0 8px 24px rgba(0,0,0,.25);cursor:pointer}
.side-filtres{display:none;position:fixed;left:0;right:0;bottom:0;top:auto;max-height:82vh;overflow:auto;background:#f4faf6;z-index:50;border-radius:18px 18px 0 0;padding:14px;box-shadow:0 -10px 30px rgba(0,0,0,.25)}
.side-filtres.open{display:block}
.filtre-close{display:block;width:100%;margin-bottom:12px;background:#1b4332;color:#fff;border:0;border-radius:99px;padding:12px;font-weight:700;cursor:pointer}
}
.fbox{padding:0}.fbox summary{list-style:none;cursor:pointer;display:flex;justify-content:space-between;align-items:center;padding:14px 16px}
.fbox summary::-webkit-details-marker{display:none}.fbox summary h3{margin:0}
.fbox select{margin:0 16px 12px;width:calc(100% - 32px)}
.fcount{background:#e6f2ea;color:#1b4332;border-radius:99px;padding:2px 9px;font-size:12px;font-weight:600}
.carte{margin-top:24px}
.cph{position:relative;margin:-16px -16px 12px;min-height:130px;border-radius:var(--r) var(--r) 0 0;overflow:hidden;background:linear-gradient(135deg,#2d6a4f,#95d5b2)}
.cph .thumb{margin:0;width:100%;border-radius:0}
.cph .badge{z-index:2}
.cov{position:absolute;left:0;right:0;bottom:0;padding:56px 14px 12px;background:linear-gradient(transparent,rgba(12,36,26,.92) 60%);color:#fff;text-shadow:0 1px 6px rgba(0,0,0,.5)}
.cov h3{color:#fff;margin:0;padding:0;font-size:1.05rem}
.cov .sub{color:#e5f3ea;padding:0}

/* ===== Habillage MountainSummer (inspiré de SnowFinder) ===== */
body{font-family:"DM Sans",system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:#f4faf6;color:#1b2a22}
h1,h2,h3{font-family:"DM Serif Display",Georgia,serif;font-weight:400;color:#1b4332;letter-spacing:-.2px}
h1{font-weight:800}
header.top{background:#fff;box-shadow:0 2px 14px rgba(18,58,42,.08);border-bottom:none}
header.top nav a{font-weight:600;color:#1b4332}
header.top nav a:hover{color:#2d6a4f}
footer{background:#1b4332;color:#cfe8d8;border-top:none;padding:30px 0}
footer a{color:#fff;opacity:.9}footer a:hover{opacity:1}
.card{background:#fff;border:1px solid #d9eadf;border-radius:20px;padding:0 0 14px;overflow:hidden;box-shadow:0 4px 20px rgba(18,58,42,.12)}
.card .thumb{display:block;width:100%;aspect-ratio:4/3;object-fit:cover;margin:0 0 12px}
.card h3{padding:0 14px;font-size:1.2rem;margin:0 0 2px}
.card .sub{padding:0 14px;color:#6b7f74;font-size:14px}
.card .chips{padding:0 14px}
.card .badge{top:10px;left:10px;right:auto}
.chip{background:#eaf5ee;color:#1b4332;border:1px solid #d3eadb}
.btn{border-radius:999px;padding:11px 22px;font-weight:600;box-shadow:0 4px 12px rgba(45,106,79,.18)}
.btn:hover{box-shadow:0 8px 18px rgba(45,106,79,.28)}
.side-box{border-radius:20px;box-shadow:0 4px 20px rgba(18,58,42,.10)}
.hero-img{background-color:#1b4332}
.hero-img h1{font-family:"DM Serif Display",Georgia,serif;font-weight:400}
.hero-img .search input{border-radius:999px;padding:14px 20px}
.sect{font-family:"DM Serif Display",Georgia,serif}
.tile{border-radius:18px}.panel{border-radius:18px}
.pbtn{border-radius:16px}.reset{border-radius:999px}
.mrow{border-radius:18px}
.mlist{display:grid;gap:12px}.mrow{display:block;background:#fff;border:1px solid #d9eadf;border-radius:14px;padding:14px 16px;color:inherit;text-decoration:none;box-shadow:0 4px 14px rgba(18,58,42,.07)}
.mrow:hover{box-shadow:0 10px 22px rgba(18,58,42,.14)}
.mhead{display:flex;justify-content:space-between;align-items:center;gap:10px}.mname{font-weight:700;color:#1b4332}
.mnow{font-size:18px}.mnow b{font-size:20px;color:#1b4332;margin-left:4px}
.mdays{display:flex;flex-wrap:wrap;gap:6px;margin-top:10px}
.dday{display:flex;flex-direction:column;align-items:center;min-width:62px;padding:6px 4px;border-radius:10px;background:#f1f8f3;font-size:12px;color:#1b4332}
.dday b{font-size:11px;color:#6b7f74}.dday em{font-style:normal;font-weight:700}.dday small{color:#6b7f74}
.layout{display:grid;grid-template-columns:270px 1fr;gap:24px;align-items:start;padding-top:22px}
.side{position:sticky;top:70px}
.side-box{background:#fff;border:1px solid #d9eadf;border-radius:14px;padding:14px;margin-bottom:12px}
.side-box h3{margin:0 0 10px;font-size:15px;color:#1b4332}
.side-box select{width:100%;padding:10px;border:1px solid #cfe3d7;border-radius:10px;background:#f6faf7;font:inherit}
.side-box select+select,.side-box .filters select{margin-top:8px}
.pays-btns{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:6px}.pays-btns .pextra{display:none}.pays-btns.open .pextra{display:flex}.pays-btns.open .pmore{display:none}
.pbtn{display:flex;flex-direction:column;align-items:center;gap:2px;padding:10px 6px;border:1px solid #cfe3d7;border-radius:12px;background:#f6faf7;font:inherit;font-size:13px;cursor:pointer;color:#1b4332}
.pbtn b{font-size:18px;line-height:1}.pbtn small{font-size:10.5px;color:#4a6357;max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.pbtn span{display:none}.pbtn.on{background:#2d6a4f;color:#fff;border-color:#2d6a4f}.pbtn.on span{color:#dff3e6}
.reset{width:100%;padding:11px;border:1px solid #e0a58f;border-radius:12px;background:#fff5f2;color:#b5452a;font:inherit;font-weight:600;cursor:pointer}
.cw{position:relative}
.fav-btn,.cmp-btn{position:absolute;top:10px;width:34px;height:34px;border-radius:50%;border:none;background:rgba(255,255,255,.92);color:#1b4332;display:flex;align-items:center;justify-content:center;font-size:17px;text-decoration:none;box-shadow:0 2px 8px rgba(0,0,0,.2);cursor:pointer;z-index:2}
.fav-btn{right:10px}.cmp-btn{right:52px}
.fav-btn[aria-pressed=true]{background:#2d6a4f;color:#fff}
@media(max-width:860px){.layout{grid-template-columns:1fr}.side{position:static}.pays-btns{grid-template-columns:repeat(4,1fr)}}
.hero-stats{font-size:.95rem;opacity:.85;margin:0 0 22px}.sect{font-size:1.4rem;margin:8px 0 12px;color:#1b4332}
.cnt{font-size:.85em;opacity:.8}.heb-list{list-style:none;padding:0}.heb-list li{padding:9px 0;border-bottom:1px solid var(--line)}
.hero-ete{position:relative}.hero-ete::after{content:"Photo : Jacquesverlaeken · CC BY-SA 3.0";position:absolute;right:10px;bottom:6px;font-size:10px;color:#fff;opacity:.5;pointer-events:none;z-index:1}
.hero-img{background-size:cover;background-position:center 15%;padding:64px 0 56px;box-shadow:inset 0 -1px 0 rgba(255,255,255,.15)}
.hero-img h1{font-size:clamp(2rem,6vw,3.1rem);letter-spacing:-.5px;text-shadow:0 2px 14px rgba(0,0,0,.35)}
.hero-img p{font-size:1.08rem;max-width:620px}
.hero-img .search{box-shadow:0 14px 36px rgba(0,0,0,.25)}
.grid .card{box-shadow:0 6px 18px rgba(18,58,42,.10);transition:transform .2s,box-shadow .2s}
.grid .card:hover{transform:translateY(-3px);box-shadow:0 12px 26px rgba(18,58,42,.18)}

.fav[aria-pressed=true]{background:var(--c);color:#fff}
.cmp-sel{display:flex;gap:10px;flex-wrap:wrap;margin:14px 0}.art-card h3{margin:0 0 6px}.art-ex{font-size:14px;color:#4a5a52;margin:8px 0 0}.cmp-box{background:#fff;border:1px solid #d9eadf;border-radius:14px;padding:16px;margin:18px 0}
.ads-page-main{min-width:0}.cmp-f{flex:1 1 220px;min-width:0}.cmp-f input{width:100%;padding:12px 14px;border:1px solid #cfe3d7;border-radius:12px;font:inherit;background:#f6faf7}
.cmp-sug button{display:block;width:100%;text-align:left;padding:10px 14px;border:0;border-bottom:1px solid #e5ece6;background:#fff;font:inherit;color:#1b4332;cursor:pointer}
.menu-btn{font:inherit;cursor:pointer}.drawer{display:none;position:fixed;inset:0;z-index:80;background:rgba(18,40,30,.45)}.drawer.open{display:block}
.drawer-in{position:absolute;top:0;right:0;bottom:0;width:min(82vw,320px);background:#fff;overflow-y:auto;padding:14px 18px 40px}.drawer-in a{display:block;padding:13px 0;border-bottom:1px solid #e5ece6;text-decoration:none;color:#1b4332;font-weight:600}.drawer-x{float:right;border:0;background:none;font-size:1.4rem;cursor:pointer}
.vb{margin:10px 12px 8px;border:1px solid #d3eadb;border-radius:14px;background:#f4faf6;padding:9px 10px;font-size:.8rem}
.vb-alt{display:flex;justify-content:space-between;gap:6px;margin-bottom:7px;padding-bottom:7px;border-bottom:1px solid #d3eadb}
.vb-grid{display:grid;grid-template-columns:repeat(4,1fr);text-align:center}.vb-grid b{display:block;font-size:.9rem;color:#1b4332}.vb-grid small{color:#5c6f63;font-size:.68rem}
.tgs{display:flex;flex-wrap:wrap;gap:7px;padding:0 14px 8px}.tg{font:inherit;font-size:.82rem;font-weight:600;border:1px solid #cfe3d7;background:#f6faf7;color:#1b4332;border-radius:99px;padding:8px 12px;cursor:pointer}.tg[aria-pressed=true]{background:#2d6a4f;color:#fff}.tg em{font-style:normal;opacity:.6;font-size:.72rem}
.slab{display:block;font-size:.8rem;font-weight:600;color:#1b4332;padding:0 16px}.slab select{width:100%;margin:4px 0 12px}.fbox .slab select{margin-left:0;margin-right:0}.fnote{padding:0 16px 10px;margin:0}
.fx-cout{margin-top:8px;font-size:.85rem;font-weight:700}.fx-cout i{font-style:normal;opacity:.35}.fx-cout i.on{opacity:1;color:#f2c94c}
.fx-actions{display:grid;grid-auto-flow:column;grid-auto-columns:1fr;gap:10px;margin:12px 0}.fx-actions .btn{margin:0;text-align:center}
.fx-savez{background:#fffaf0;border-color:#ecd9a0}
.clim{display:grid;grid-template-columns:repeat(6,1fr);gap:4px;text-align:center;align-items:end}.clim div{display:flex;flex-direction:column;align-items:center;gap:2px}.clim em{font-style:normal;font-weight:700;font-size:.8rem}.clim i{display:block;width:60%;background:#52b788;border-radius:6px 6px 0 0}.clim b{font-size:.75rem}.clim small{font-size:.66rem;color:#5c6f63}
.boussole{position:relative;width:110px;height:110px;margin:0 auto 8px;border:3px solid #2d6a4f;border-radius:50%}.boussole span{position:absolute;top:4px;left:0;right:0;text-align:center;font-weight:700}.boussole i{position:absolute;left:53px;top:22px;width:4px;height:33px;background:#b5452a;transform-origin:2px 33px;border-radius:2px}
.cmp-sel select{flex:1 1 220px;padding:10px 12px;border:1px solid #ccc;border-radius:10px;font:inherit;background:#fff}
.cmp-table{width:100%;border-collapse:collapse;background:#fff;border-radius:12px;overflow:hidden}
.cmp-table th,.cmp-table td{padding:10px 12px;border-bottom:1px solid #e5ece6;text-align:left;vertical-align:top}
.cmp-table thead th{background:#eef6ef}
.cmp-table td.lab{color:#555;width:32%}
.ad-box{border-color:#e6cf8a;background:linear-gradient(180deg,#fffbeb,#fff)}.ad-tag{display:inline-block;background:#f0c24b;color:#5a4300;font-size:11px;font-weight:700;padding:2px 9px;border-radius:99px;margin-bottom:8px}.ad-btn{display:block;text-align:center;margin:8px 0;background:#f0c24b;color:#3d2e00;border-color:#f0c24b}.ad-btn.alt{background:#fff;color:#3d2e00}
.lbl{display:block;font-size:12px;color:#6b7f74;margin:10px 0 4px}.hero-fiche{padding:48px 0 44px}.crumbs-h{color:rgba(255,255,255,.85);font-size:14px;margin:0 0 12px}.crumbs-h a{color:#fff}
.tiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px;margin:18px 0}
.tile{background:#fff;border:1px solid #d9eadf;border-radius:14px;padding:12px 14px;box-shadow:0 4px 12px rgba(18,58,42,.06)}.tile span{display:block;font-size:12px;color:#6b7f74}.tile b{font-size:16px;color:#1b4332}
.fiche-layout .main{min-width:0}.btn.full{display:block;text-align:center;margin:8px 0}
.panel{background:#fff;border:1px solid #d9eadf;border-radius:14px;padding:18px;margin:16px 0}
@media (max-width:900px){.sfbn{display:flex;position:fixed;left:0;right:0;bottom:0;height:auto;padding:8px 6px max(8px,env(safe-area-inset-bottom));background:#fff;border-top:1px solid #d9eadf;z-index:45;box-shadow:0 -6px 18px rgba(18,58,42,.10);align-items:flex-end;justify-content:space-around}.sfbn a{flex:1;display:flex;flex-direction:column;align-items:center;gap:3px;padding:6px 2px;border-radius:14px;color:#2f4a3c;text-decoration:none;font-size:.72rem;font-weight:600;line-height:1.1;margin:0 2px;background:none}.sfbn a .ic{font-size:1.35rem;line-height:1}.sfbn a.on{background:#2d6a4f;color:#fff}.sfbn a.main{padding:0;margin:0 2px}.sfbn a.main{gap:4px;color:#fff;background:#2d6a4f;border-radius:16px;padding:0 0 6px}.sfbn a.main span:not(.ic){color:#fff;margin-top:6px}.sfbn a.main .ic{width:50px;height:50px;margin-top:-24px;border-radius:50%;background:#2d6a4f;color:#fff;display:flex;align-items:center;justify-content:center;font-size:1.6rem;margin-top:-26px;box-shadow:0 6px 16px rgba(18,58,42,.35);border:4px solid #fff;box-sizing:border-box}.sfbn a.main span:last-child{color:#fff;margin-top:2px}.sfbn a.main.on span:last-child{color:#1b4332}.sfbn a.main.on .ic{background:#1b4332}}
.mdays{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:4px}.dday{font-size:.72rem;text-align:center;min-width:0}.dday b,.dday small{display:block}.dday em{font-style:normal;font-weight:700;display:block}@media (max-width:600px){.dday{font-size:.66rem}.dday em{font-size:.78rem}}
.pays-sel{display:inline-flex;align-items:center;gap:6px;background:#fff;border:1px solid #cfe5d6;border-radius:99px;padding:4px 10px;font-weight:600;color:#1b4332;margin-left:8px}.pays-sel select{border:0;background:transparent;font:inherit;color:#1b4332;cursor:pointer}
.sf-head,.sf-scrim{display:none}@media (max-width:900px){aside.side.side-filtres{display:block;position:fixed;top:0;left:0;bottom:0;right:auto;width:min(88vw,400px);height:100vh;max-height:none;overflow-y:auto;-webkit-overflow-scrolling:touch;margin:0;padding:0 16px 40px;background:#fff;z-index:60;border-radius:0 18px 18px 0;box-shadow:8px 0 30px rgba(0,0,0,.25);transform:translateX(-106%);transition:transform .25s ease}aside.side.side-filtres.open{transform:none}.sf-scrim{display:block;position:fixed;inset:0;background:rgba(18,40,30,.45);z-index:55;opacity:0;pointer-events:none;transition:opacity .2s}.sf-scrim.open{opacity:1;pointer-events:auto}.sf-head{display:block;position:sticky;top:0;z-index:2;background:#fff;margin:0 -16px 14px;padding:16px 16px 12px;border-bottom:1px solid #dcebe1}.sf-head .row{display:flex;justify-content:space-between;align-items:center;margin-bottom:12px}.sf-head h2{margin:0;font-family:"DM Serif Display",Georgia,serif;font-weight:400;font-size:1.6rem;color:#1b4332}.sf-x{border:0;background:none;font-size:1.5rem;color:#4a6357;cursor:pointer;padding:4px 8px}.sf-btns{display:grid;grid-template-columns:1fr 1fr;gap:10px}.sf-btns button{border:0;border-radius:99px;padding:12px 8px;font-weight:700;font-size:.95rem;cursor:pointer}.sf-valider{background:#2d6a4f;color:#fff}.sf-reset{background:#fdecea;color:#b3261e}.side-filtres .side-box,.side-filtres details.fbox{border:1px solid #d9eadf;border-radius:14px;padding:14px;margin:0 0 10px;background:#f6faf7}.side-filtres details.fbox summary{list-style:none;display:flex;justify-content:space-between;align-items:center;cursor:pointer;margin:-14px -14px 0;padding:14px}.side-filtres details.fbox summary::-webkit-details-marker{display:none}.side-filtres details.fbox summary::after{content:"▸";color:#2d6a4f}.side-filtres details.fbox[open] summary::after{content:"▾"}.side-filtres details.fbox[open] summary{margin-bottom:10px}.side-filtres .reset{display:none}.memo{font-size:.78rem;font-weight:400;color:#6b8577;margin-left:8px}}
"""

FAV_JS = r"""(function(){
var K='ms-fav';
function get(){try{return JSON.parse(localStorage.getItem(K)||'[]')}catch(e){return []}}
function put(a){try{localStorage.setItem(K,JSON.stringify(a))}catch(e){}}
function paint(){document.querySelectorAll('[data-fav]').forEach(function(b){var on=get().indexOf(b.getAttribute('data-fav'))>=0;if(b.classList.contains('fav-btn')){b.textContent=on?'♥':'♡';b.setAttribute('aria-pressed',on?'true':'false');return}b.textContent=on?'♥ Dans mes favoris':'♡ Ajouter aux favoris';b.setAttribute('aria-pressed',on?'true':'false')})}
document.addEventListener('click',function(e){var b=e.target.closest&&e.target.closest('[data-fav]');if(!b)return;e.preventDefault();e.stopPropagation();var s=b.getAttribute('data-fav'),a=get(),i=a.indexOf(s);if(i>=0)a.splice(i,1);else a.push(s);put(a);paint()});
paint();
var fl=document.getElementById('favlist');
if(fl){fetch('/items.json').then(function(r){return r.json()}).then(function(d){var f=get();var list=d.filter(function(i){return f.indexOf(i.s)>=0});
 fl.innerHTML=list.length?list.map(function(i){return '<a class="card" href="/'+i.s+'/">'+(i.p?'<img class="thumb" src="'+i.p+'" alt="" width="800" height="450" loading="lazy">':'')+'<h3>'+i.name.replace(/[&<>"]/g,'')+'</h3><div class="sub">'+i.sub.replace(/[&<>"]/g,'')+'</div></a>'}).join(''):'<p>Aucun favori pour l\'instant. Ouvrez une fiche et cliquez sur « Ajouter aux favoris ».</p>'})}
})();"""

CMP_JS = r"""(function(){
var d=null,sel=[].slice.call(document.querySelectorAll('input.cmp')),out=document.getElementById('cmpout');
function esc(s){return String(s==null?'':s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]})}
function draw(){
 var items=sel.map(function(s){return s.dataset.v||''}).filter(Boolean).map(function(v){return d.filter(function(i){return i.s===v})[0]}).filter(Boolean);
 if(items.length<2){out.innerHTML='<p>Choisissez au moins 2 stations pour les comparer.</p>';return}
 var keys=[];Object.keys(LBL).forEach(function(k){if(items.some(function(x){return x.f[k]!=null}))keys.push(k)});
  var head='<tr><th></th>'+items.map(function(i){return '<th><a href="/'+i.s+'/">'+esc(i.name)+'</a></th>'}).join('')+'</tr>';
 var rows='<tr><td class="lab">Sous-titre</td>'+items.map(function(i){return '<td>'+esc(i.sub)+'</td>'}).join('')+'</tr>';
 if(items.some(function(i){return i.r!=null})) rows+='<tr><td class="lab">Note</td>'+items.map(function(i){return '<td>'+(i.r!=null?esc(i.r):'–')+'</td>'}).join('')+'</tr>';
 keys.forEach(function(k){var lab=LBL[k]||k;rows+='<tr><td class="lab">'+esc(lab)+'</td>'+items.map(function(i){return '<td>'+(i.f[k]!=null?esc(i.f[k]):'–')+'</td>'}).join('')+'</tr>'});
 out.innerHTML='<div style="overflow-x:auto"><table class="cmp-table"><thead>'+head+'</thead><tbody>'+rows+'</tbody></table></div>';
}
fetch('/items.json').then(function(r){return r.json()}).then(function(x){d=x;
 function norm(t){return (t||'').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g,'')}
 sel.forEach(function(s){var box=s.nextElementSibling;
  function hide(){box.innerHTML=''}
  function pick(i){s.value=i.name;s.dataset.v=i.s;hide();draw()}
  function sug(){var t=norm(s.value);hide();if(t.length<2)return;x.filter(function(i){return norm(i.name).indexOf(t)>=0}).slice(0,6).forEach(function(i){var b=document.createElement('button');b.type='button';b.textContent=i.name;b.addEventListener('click',function(){pick(i)});box.appendChild(b)})}
  s.addEventListener('input',function(){s.dataset.v='';sug();draw()});
  s.addEventListener('blur',function(){setTimeout(hide,200)});
 });
 var p=new URLSearchParams(location.search).get('s');if(p){p.split(',').forEach(function(v,k){var i=x.filter(function(o){return o.s===v})[0];if(sel[k]&&i){sel[k].value=i.name;sel[k].dataset.v=i.s}})}
 draw();
});
})();"""


PHOTOS_PAGES = ["hero-ete.jpg", "cimone1.jpg"]  # photos de fond des en-têtes de page (en alternance)


def hero_block(h1: str, text: str) -> str:
    photo = PHOTOS_PAGES[sum(map(ord, h1)) % len(PHOTOS_PAGES)]
    return (f'<section class="hero hero-img hero-ete" style="background-image:linear-gradient(180deg,rgba(18,58,42,.12),rgba(18,58,42,.42)),url(/img/{photo})"><div class="wrap">'
            f'<h1>{esc(h1)}</h1><p>{esc(text)}</p></div></section>')


def build_compare() -> None:
    contenu = ('<div class="wrap">'
               '<div class="cmp-box"><div class="cmp-sel">' + "".join(f'<div class="cmp-f"><input class="cmp" type="search" autocomplete="off" placeholder="Station {n} : tapez un nom" aria-label="Station {n}"><div class="cmp-sug"></div></div>' for n in (1, 2, 3)) + '</div></div>'
               '<div id="cmpout"></div></div>')
    body = (hero_block('Comparer des ' + VOC['items'], 'Choisissez 2 ou 3 ' + VOC['items'] + ' pour voir leurs chiffres côte à côte.')
            + ad_sides("comparer", contenu)
            + '\n<script>var LBL=' + json.dumps({f["key"]: f["label"] for f in FIELDS}, ensure_ascii=False) + '</script>'
            + '\n<script src="/compare.js" defer></script>')
    write(DIST / "compare.js", CMP_JS)
    write(DIST / "comparer" / "index.html", page(f"Comparer des {VOC['items']} | {SITE['name']}", body, "/comparer/",
                                                f"Comparez côte à côte jusqu'à 3 {VOC['items']} : altitude, randonnée, lacs, VTT, hébergements."))


def build_favs() -> None:
    contenu = '<div class="wrap"><div class="grid" id="favlist"></div></div>'
    body = hero_block("Mes favoris", "Vos favoris sont gardés sur cet appareil uniquement.") + ad_sides("favoris", contenu)
    write(DIST / "favoris" / "index.html", page(f"Mes favoris | {SITE['name']}", body, "/favoris/", "Vos stations favorites, gardées sur votre appareil."))



CITIES = [("Paris", 48.8566, 2.3522), ("Lyon", 45.7640, 4.8357), ("Marseille", 43.2965, 5.3698), ("Lille", 50.6292, 3.0573), ("Bordeaux", 44.8378, -0.5792), ("Toulouse", 43.6047, 1.4442), ("Nantes", 47.2184, -1.5536), ("Strasbourg", 48.5734, 7.7521), ("Montpellier", 43.6108, 3.8767), ("Rennes", 48.1173, -1.6778), ("Genève", 46.2044, 6.1432), ("Bruxelles", 50.8503, 4.3517)]
GEO = load_json(ROOT / "data" / "geo.json", {})
EN_CONTENT = load_json(ROOT / "data" / "en.json", {"duels": {}, "articles": {}})
ROUTE_BOX = ('<div class="side-box"><h3>Temps de route</h3>'
             '<label class="lbl">Je pars de</label><select id="from"><option value="">— choisir une ville —</option>'
             + "".join(f'<option value="{n}">{n}</option>' for n, _, _ in CITIES) + '</select>'
             '<label class="lbl">Temps max</label><select id="tmax"><option value="">Pas de limite</option>'
             '<option value="120">2 h</option><option value="180">3 h</option><option value="240">4 h</option><option value="360">6 h</option></select></div>')
CITIES_JS = json.dumps([[n, la, lo] for n, la, lo in CITIES], ensure_ascii=False)


def catalog_page(h1: str, path: str, title: str, desc: str, hero: str) -> None:
    has_data = lambda f: any(it.get(f["key"]) is not None for it in ITEMS)
    groups = sorted({it.get(GROUP_KEY) for it in ITEMS if GROUP_KEY and it.get(GROUP_KEY)})
    group_opts = "".join(f'<option value="{esc(g)}">{esc(g)}</option>' for g in groups)
    num_html = "".join(f'<select data-num="{esc(f["key"])}" aria-label="{esc(f["label"])}"><option value="">{esc(f["label"])}</option>'
                       f'<option value="small">Faible</option><option value="mid">Moyen</option><option value="big">Élevé</option></select>'
                       for f in [f for f in FIELDS if f.get("filter") and has_data(f)])
    sort_opts = ('<option value="rating">Mieux notées</option>' if RATING else '') + '<option value="route">Temps de route (ville choisie)</option><option value="photo">Avec photo d&#39;abord</option><option value="name">A → Z</option>'
    for f in FIELDS:
        if f.get("filter") and has_data(f):
            sort_opts += f'<option value="{esc(f["key"])}">{esc(f["label"])} ↓</option>'
    FLAGS = {"France": "🇫🇷", "Autriche": "🇦🇹", "Suisse": "🇨🇭", "Italie": "🇮🇹", "Allemagne": "🇩🇪", "Espagne": "🇪🇸", "Andorre": "🇦🇩", "Slovénie": "🇸🇮"}
    pc = {}
    for it in ITEMS:
        if it.get("pays"):
            pc[it["pays"]] = pc.get(it["pays"], 0) + 1
    pays_btns = pays_tiles(pc, FLAGS)
    ad_slug = path.strip("/").replace("/", "-") or "home"
    body = f"""<section class="hero hero-img hero-ete" style="background-image:linear-gradient(180deg,rgba(18,58,42,.12),rgba(18,58,42,.42)),url(/img/hero-ete.jpg)"><div class="wrap">
<h1>{esc(h1)}</h1><p>{esc(hero)}</p>
<div class="search"><input id="q" type="search" placeholder="{esc(VOC['search_placeholder'])}" aria-label="Rechercher" autocomplete="off"></div>
</div></section>
<main><div class="wrap layout">
{filtre_sheet(pays_btns, sort_opts, crit_boxes([f for f in FIELDS if f.get("filter") and any(it.get(f["key"]) is not None for it in ITEMS)]), ad_box(ad_slug))}
<section class="main">
<p class="count" id="count"></p>
<div class="grid" id="grid" data-all="1"></div>
<p class="notice info-long">Sur chaque carte : altitude maximale, kilomètres de sentiers de randonnée et nombre de lacs à moins de 15 km. Les chiffres viennent des données OpenStreetMap et DATAtourisme ; « Photo d\'illustration » signale un paysage générique quand la station n\'a pas sa propre photo. La note sur 5 est calculée à partir des mesures (sentiers de randonnée, VTT, lacs, activités, hébergements, activités nautiques, altitude), en comparant chaque station à toutes les autres : elle va de 2,5 à 4,9 et ne reflète pas d\'avis de visiteurs.</p>
</section>
</div></main>
<script src="/app.js" defer></script>"""
    write(DIST / path.strip("/") / "index.html", page(title, body, path, desc))


def build_search() -> None:
    """La recherche est la page d'accueil : /recherche/ redirige vers /."""
    write(DIST / "recherche" / "index.html",
          '<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8"><meta name="robots" content="noindex">'
          '<link rel="canonical" href="/"><meta http-equiv="refresh" content="0;url=/">'
          '<script>location.replace("/")</script><title>MountainSummer</title></head>'
          '<body><a href="/">Recherche</a></body></html>')




SF_HERO_CSS = """
.cph .badge{background:#e8b64f;color:#3a2a00;font-weight:800;border-radius:999px;padding:4px 10px;font-size:.78rem;box-shadow:0 2px 8px rgba(0,0,0,.25)}
.side .side-box,.side details.fbox{background:#fff;border:1px solid #d9eadf;border-radius:16px;margin:0 0 12px;box-shadow:0 1px 3px rgba(20,60,40,.06);overflow:hidden;padding:0}
.side .side-box h3{margin:0;padding:14px 16px;font-family:"DM Serif Display",Georgia,serif;font-weight:400;font-size:1rem;line-height:1.2}
.side details.fbox>summary{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:14px 16px;background:#eef7f1;list-style:none;cursor:pointer;border:0}
.side details.fbox>summary::-webkit-details-marker{display:none}
.side details.fbox>summary h3{margin:0;padding:0;flex:1;min-width:0;font-size:1rem;line-height:1.25}
.side details.fbox>summary::after{content:"▸";color:#2d6a4f;font-size:.85rem;flex-shrink:0}
.side details.fbox[open]>summary::after{content:"▾"}
.side details.fbox>summary .fcount{flex-shrink:0;white-space:nowrap;background:#d8efe0;color:#1b4332;border-radius:999px;padding:3px 10px;font-size:.72rem;font-weight:700}
.side details.fbox>select{display:block;box-sizing:border-box;width:calc(100% - 32px);margin:12px 16px 14px;padding:10px 12px;border:1px solid #cfe3d6;border-radius:12px;background:#fff;font:inherit;font-size:.92rem;color:#1b4332}
.side details.fbox>select:focus{outline:2px solid #2d6a4f;outline-offset:1px}
.side details.fbox[open]>select:first-of-type{margin-top:14px}
.side details.fbox>.side-box-body{padding:12px 16px}
.pbtn b svg{width:30px;height:20px;border-radius:3px;box-shadow:0 0 0 1px rgba(0,0,0,.12);display:block;margin:0 auto 2px}
#ms-pays-ic svg{width:20px;height:14px;border-radius:2px;box-shadow:0 0 0 1px rgba(0,0,0,.12);vertical-align:middle;margin-right:2px}
#ms-pays-ic{display:inline-flex;align-items:center}
.sf-hero{position:relative;padding:72px 16px 64px;text-align:center;background-size:cover;background-position:center 40%;color:#fff}
.sf-hero::before{content:"";position:absolute;inset:0;background:linear-gradient(180deg,rgba(18,58,42,.35),rgba(18,58,42,.62))}
.sf-hero-in{position:relative;max-width:700px;margin:0 auto}
.sf-hero h1{color:#fff;font-family:"DM Serif Display",Georgia,serif;font-weight:400;font-size:clamp(1.8rem,4.2vw,2.8rem);margin:0 0 22px;text-shadow:0 2px 12px rgba(0,0,0,.45)}
.sf-hero-bar{display:flex;gap:10px;background:#fff;border-radius:999px;padding:6px;box-shadow:0 10px 30px rgba(0,0,0,.18)}
.sf-hero-bar input{flex:1;min-width:0;border:0;outline:0;font:inherit;font-size:1rem;padding:12px 18px;border-radius:999px;background:transparent;color:#1b4332}
.sf-hero-btn{border:0;border-radius:999px;background:#2d6a4f;color:#fff;font-weight:700;padding:12px 22px;cursor:pointer;white-space:nowrap}
.sf-hq{display:flex;flex-wrap:wrap;gap:8px;justify-content:center;margin-top:16px}
.sf-hq a,.sf-hq .qchip{background:rgba(255,255,255,.16);color:#fff;border:1px solid rgba(255,255,255,.4);border-radius:999px;padding:8px 14px;font:inherit;font-size:.88rem;cursor:pointer;backdrop-filter:blur(4px)}
.sf-hq .qchip:hover{background:rgba(255,255,255,.3)}
.sf-hero-note{margin:18px 0 0;font-size:.9rem;color:rgba(255,255,255,.9);text-shadow:0 1px 6px rgba(0,0,0,.4)}
@media (max-width:900px){.sf-hero{padding:44px 14px 40px}.sf-hero-bar{flex-direction:column;border-radius:18px;padding:8px}.sf-hero-btn{width:100%}.sf-hq .qchip{font-size:.8rem;padding:7px 11px}.sf-hero-note{display:none}}
"""


# Mention « Photo d'illustration » : tout petite, un peu transparente, en bas à droite de chaque en-tête.
ILLU_CSS = """
.ad-col-l,.ad-col-r{display:none}
@media (min-width:1280px){
.side .ad-box{display:none}
.ads-page{display:grid;grid-template-columns:165px minmax(0,1fr) 165px;gap:18px;max-width:1480px;margin:0 auto;align-items:stretch}
.ads-page-main{min-width:0;grid-column:2}
.ad-col-l,.ad-col-r{display:flex;flex-direction:column;gap:14px;position:fixed;top:80px;width:165px;height:calc(100vh - 215px);max-height:880px;min-height:460px;z-index:20}
.ad-col-l{left:14px}.ad-col-r{right:14px}
.ad-col-l .ad-card,.ad-col-r .ad-card{flex:1;min-height:0;height:auto}
.ad-col-l .ad-txt b,.ad-col-r .ad-txt b{font-size:1.3rem;line-height:1.15}
.ads-page .wrap.layout{padding-top:0}
}
.hero-img::after,.sf-hero::after{content:"Photo d'illustration";position:absolute;right:10px;bottom:6px;font-size:10px;line-height:1;color:#fff;opacity:.55;pointer-events:none;z-index:1;text-shadow:0 1px 3px rgba(0,0,0,.6)}
.hero-img,.sf-hero{position:relative}
.hero-ete::after{content:"Photo d'illustration · Jacquesverlaeken CC BY-SA 3.0"}
"""

ART_CSS = """
.art-head{position:relative;overflow:hidden;text-align:center;padding:64px 24px 56px;color:#fff;background:linear-gradient(165deg,rgba(18,58,42,.93) 0%,rgba(45,106,79,.86) 55%,rgba(82,183,136,.88) 100%),url('/img/hero-ete.jpg') center/cover no-repeat}
.art-head::before{content:"";position:absolute;inset:0;background:url("data:image/svg+xml,%3Csvg width='60' height='60' viewBox='0 0 60 60' xmlns='http://www.w3.org/2000/svg'%3E%3Cg fill='none' fill-rule='evenodd'%3E%3Cg fill='%23ffffff' fill-opacity='0.04'%3E%3Cpath d='M36 34v-4h-2v4h-4v2h4v4h2v-4h4v-2h-4zm0-30V0h-2v4h-4v2h4v4h2V6h4V4h-4zM6 34v-4H4v4H0v2h4v4h2v-4h4v-2H6zM6 4V0H4v4H0v2h4v4h2V6h4V4H6z'/%3E%3C/g%3E%3C/g%3E%3C/svg%3E");opacity:.5;pointer-events:none}
.art-head-in{position:relative;max-width:900px;margin:0 auto}
.art-head h1,.art-head .art-head-in>p{color:#fff}
.art-head h1{font-family:"DM Serif Display",Georgia,serif;font-weight:400;font-size:clamp(2rem,4.8vw,3.1rem);line-height:1.15;margin:0 0 12px;text-shadow:0 3px 18px rgba(0,0,0,.5)}
.art-head h1::after{content:"";display:block;width:70px;height:3px;border-radius:3px;margin:16px auto 0;background:linear-gradient(90deg,#F0D78C,#C9982F)}
.art-head>.art-head-in>p{margin:16px 0 0;font-size:1.02rem;color:rgba(255,255,255,.94);text-shadow:0 1px 8px rgba(0,0,0,.45)}
.sfbp-hero-t{font-family:"DM Serif Display",Georgia,serif;font-weight:400;font-size:1.3rem;color:#fff;margin:30px 0 14px;text-align:left;text-shadow:0 2px 10px rgba(0,0,0,.5)}
.sfbp-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:14px}
.sfbp-card{position:relative;display:block;min-height:230px;border-radius:18px;overflow:hidden;text-decoration:none;background:linear-gradient(160deg,#1b4332,#2d6a4f);box-shadow:0 8px 24px rgba(18,58,42,.18);text-align:left;color:#fff}
.sfbp-img{position:absolute;inset:0;transition:transform .6s}
.sfbp-card:hover .sfbp-img{transform:scale(1.05)}
.sfbp-shade{position:absolute;inset:0;background:linear-gradient(180deg,rgba(18,58,42,.05) 0%,rgba(18,58,42,.2) 28%,rgba(10,36,26,.9) 62%,rgba(10,36,26,.97) 100%)}
.sfbp-body{position:absolute;left:0;right:0;bottom:0;padding:0 18px 18px}
.sfbp-by{display:block;font-size:.72rem;font-weight:700;letter-spacing:.05em;text-transform:uppercase;color:#F0D78C;margin-bottom:5px;text-shadow:0 1px 6px rgba(0,0,0,.6)}
.sfbp-h{display:block;font-family:"DM Serif Display",Georgia,serif;font-size:1.3rem;line-height:1.15;color:#fff;margin-bottom:12px;text-shadow:0 2px 10px rgba(0,0,0,.6)}
.sfbp-cta{display:inline-block;background:linear-gradient(135deg,#F0D78C,#C9982F);color:#1b4332;font-weight:800;font-size:.8rem;padding:8px 16px;border-radius:20px}
.art-wrap{padding-top:4px}
.art-divider{display:flex;align-items:center;gap:12px;margin:28px 0 16px}
.art-divider span{flex:1;height:1.5px;background:#d9eadf}
.art-divider b{font-family:"DM Serif Display",Georgia,serif;font-weight:400;font-size:1rem;color:#6b7f74;white-space:nowrap;letter-spacing:.02em}
.art-sec-head{display:flex;align-items:baseline;justify-content:space-between;flex-wrap:wrap;gap:8px;margin:30px 0 20px}
.art-sec-head h2{font-family:"DM Serif Display",Georgia,serif;font-weight:400;font-size:1.8rem;margin:0;color:#1b4332}
.art-sec-head a{font-size:.85rem;color:#2d6a4f;font-weight:600;text-decoration:none}
.art-sec-head a:hover{text-decoration:underline}
.art-hero{position:relative;display:block;height:260px;border-radius:16px;overflow:hidden;box-shadow:0 6px 24px rgba(18,58,42,.18);margin-bottom:8px;text-decoration:none;color:#fff}
.art-bg{position:absolute;inset:0;display:block}
.art-shade{position:absolute;inset:0;background:linear-gradient(180deg,rgba(8,30,20,.05) 0%,rgba(8,30,20,.25) 45%,rgba(8,30,20,.88) 100%)}
.art-tag{position:absolute;top:14px;left:14px;z-index:1;background:rgba(45,106,79,.85);border:1px solid rgba(255,255,255,.25);border-radius:20px;padding:5px 12px;font-size:.68rem;font-weight:700;color:#fff;text-transform:uppercase;letter-spacing:.06em}
.art-tag-duel{background:rgba(168,120,64,.85)}
.art-hero-txt{position:absolute;bottom:0;left:0;right:0;padding:18px 20px 20px;z-index:1}
.art-hero-t{display:block;font-family:"DM Serif Display",Georgia,serif;font-style:italic;font-size:1.5rem;line-height:1.15;margin-bottom:6px}
.art-meta{display:block;font-size:.78rem;color:rgba(255,255,255,.7)}
.art-strips{display:flex;flex-direction:column;gap:8px}
.art-strip{position:relative;display:flex;align-items:center;gap:10px;height:64px;border-radius:12px;overflow:hidden;text-decoration:none;box-shadow:0 2px 10px rgba(0,0,0,.22);padding:0 14px;color:#fff}
.art-strip-shade{position:absolute;inset:0;background:linear-gradient(90deg,rgba(8,30,20,.88) 0%,rgba(8,30,20,.62) 55%,rgba(8,30,20,.3) 100%)}
.art-strip-in{position:relative;z-index:1;display:flex;align-items:baseline;gap:8px;min-width:0;flex:1}
.art-strip-t{font-family:"DM Serif Display",Georgia,serif;font-style:italic;font-size:1.05rem;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.art-strip-d{font-size:.68rem;color:rgba(255,255,255,.65);white-space:nowrap}
.art-strip-go{position:relative;z-index:1;font-size:.7rem;color:#ffd97a;font-weight:700;white-space:nowrap}
.art-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:16px;margin-top:10px}
.art-card2{background:#fff;border-radius:16px;overflow:hidden;box-shadow:0 6px 18px rgba(18,58,42,.10);text-decoration:none;color:#1b4332;display:flex;flex-direction:column}
.art-card2-img{position:relative;display:block;height:150px}
.art-card2-body{padding:14px;display:flex;flex-direction:column;gap:6px}
.art-card2-d{font-size:.72rem;color:#6b7f74}
.art-card2-t{font-family:"DM Serif Display",Georgia,serif;font-size:1.05rem;line-height:1.3}
.art-card2-x{font-size:.82rem;color:#4a5a52;line-height:1.5}
@media (max-width:700px){.art-head{padding:48px 16px 44px}.art-hero-t{font-size:1.25rem}}
"""

FX_CSS = """
.fx-hero{position:relative;min-height:440px;display:flex;flex-direction:column;justify-content:space-between;padding:18px 20px 30px;color:#fff;background-size:cover;background-position:center}
.fx-hero::after{content:"Photo d'illustration";position:absolute;right:10px;bottom:6px;font-size:10px;line-height:1;color:#fff;opacity:.55;pointer-events:none;text-shadow:0 1px 3px rgba(0,0,0,.6)}
.fx-top{display:flex;justify-content:space-between;align-items:flex-start;gap:10px}
.fx-btns,.fx-topr{display:flex;gap:8px;align-items:center}
.fx-round{width:44px;height:44px;border-radius:50%;border:2px solid #fff;background:rgba(0,0,0,.25);color:#fff;font-size:1.1rem;display:flex;align-items:center;justify-content:center;cursor:pointer;text-decoration:none;font-family:inherit}
.fx-round.on{background:#f0c24b;color:#1b4332;border-color:#f0c24b}
.fx-score{background:#c9982f;color:#fff;border-radius:20px;padding:7px 14px;font-weight:700;font-size:.9rem}
.fx-close{width:40px;height:40px;border-radius:50%;background:rgba(0,0,0,.45);color:#fff;display:flex;align-items:center;justify-content:center;text-decoration:none;font-size:1rem}
.fx-content{max-width:760px;margin-top:auto}
.fx-badge,.fx-alt{display:inline-block;background:rgba(255,255,255,.18);border:1px solid rgba(255,255,255,.35);border-radius:20px;padding:4px 12px;font-size:.78rem;font-weight:600;margin:0 6px 10px 0}
.fx-content h1{font-family:"DM Serif Display",Georgia,serif;font-weight:400;font-size:clamp(2.2rem,6vw,3.4rem);line-height:1.05;margin:4px 0 8px;color:#fff;text-shadow:0 2px 14px rgba(0,0,0,.45)}
.fx-lieu{font-size:.98rem;opacity:.95}
.fx-sum{margin:12px 0 0;font-size:.95rem;line-height:1.5;opacity:.92;max-width:640px}
.fx-strip{background:linear-gradient(90deg,#c9982f,#f0c24b);color:#1b4332}
.fx-strip-in{max-width:1240px;margin:0 auto;padding:12px 18px;display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.fx-strip-t{font-weight:800;font-size:1rem}
.fx-strip-s{flex:1;font-size:.88rem;opacity:.9}
.fx-strip-btn{background:#fff;color:#1b4332;border-radius:20px;padding:8px 16px;font-weight:700;font-size:.85rem;text-decoration:none}
.fx-tabs{display:flex;gap:4px;max-width:1240px;margin:0 auto;padding:0 14px;overflow-x:auto;border-bottom:2px solid #d9eadf;background:#fff;position:sticky;top:64px;z-index:20;scrollbar-width:none}
.fx-tab{flex:0 0 auto;border:0;background:transparent;padding:14px 16px 12px;font:inherit;font-weight:600;color:#4a5a52;cursor:pointer;border-bottom:3px solid transparent;margin-bottom:-2px;white-space:nowrap}
.fx-tab.active{color:#1b4332;border-bottom-color:#2d6a4f}
.fx-tab-c{display:none}
.fx-tab-c.active{display:block}
.fx-apercu .fx-ronds{display:flex;justify-content:space-around;flex-wrap:wrap;gap:14px;margin-top:8px}
.fx-rond{display:flex;flex-direction:column;align-items:center;gap:6px;min-width:90px}
.fx-rond span{width:78px;height:78px;border-radius:50%;display:flex;align-items:center;justify-content:center;color:#fff;box-shadow:0 4px 12px rgba(0,0,0,.15)}
.fx-rond b{font-size:.85rem;text-align:center;line-height:1.1;padding:4px}
.fx-rond small{font-size:.78rem;color:#6b7f74;text-align:center}
.fx-pour{display:flex;flex-direction:column;gap:2px;padding:10px 0;border-bottom:1px solid #e8f1eb}
.fx-pour:last-child{border-bottom:0}
.fx-pour span{color:#4a5a52;font-size:.92rem}
@media (max-width:700px){.fx-hero{min-height:380px}.fx-content h1{font-size:2.1rem}.fx-strip-s{display:none}}
"""

HB_CSS = """
.hb-wrap{max-width:1000px;margin:0 auto}
.hb-card{background:#fff;border-radius:18px;box-shadow:0 14px 36px rgba(18,58,42,.18);padding:18px;margin:-46px auto 22px;position:relative;z-index:2;max-width:900px}
.hb-modes{display:flex;gap:8px;margin-bottom:12px}
.hb-mode{flex:1;border:1.5px solid #cfe3d6;background:#fff;border-radius:999px;padding:10px;font:inherit;font-weight:700;color:#2d6a4f;cursor:pointer}
.hb-mode.active{background:#1b4332;color:#fff;border-color:#1b4332}
.hb-labels,.hb-row{display:grid;grid-template-columns:1.4fr 1fr;gap:8px}
.hb-labels span{font-size:.7rem;font-weight:700;color:#2d6a4f;text-transform:uppercase;letter-spacing:.04em}
.hb-dest{border:1px solid #cfe3d6;border-radius:12px;padding:11px 12px;font:inherit;background:#f6faf7;min-width:0}
.hb-row .hb-chip{align-self:stretch}
.hb-raccs{display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin:12px 0 6px}
.hb-small{font-size:.74rem;color:#4a5a52;font-weight:600}
.hb-lab{margin:10px 0 6px}
.hb-chip{border:1px solid #cfe3d6;background:#fff;border-radius:999px;padding:7px 12px;font:inherit;font-size:.8rem;font-weight:600;color:#1b4332;cursor:pointer}
.hb-chip.on,.hb-date.on{background:#1b4332;color:#fff;border-color:#1b4332}
.hb-chips{display:flex;gap:6px;flex-wrap:wrap}
.hb-cta{display:block;width:100%;margin-top:14px;border:0;border-radius:14px;padding:14px;font:inherit;font-weight:800;font-size:1rem;color:#1b4332;background:linear-gradient(135deg,#f0c24b,#c9982f);cursor:pointer}
.hb-foot{font-size:.8rem;color:#8a5a00;margin:6px 0 0;min-height:1em}
.heb-list li[hidden]{display:none}
.hb-strip-t{margin:26px 0 10px;font-family:"DM Serif Display",Georgia,serif;font-size:1.3rem;color:#1b4332}
.hb-strip{display:flex;gap:12px;overflow-x:auto;padding-bottom:8px;scrollbar-width:thin}
.hb-st{position:relative;flex:0 0 210px;height:170px;border-radius:16px;overflow:hidden;color:#fff;text-decoration:none;box-shadow:0 6px 18px rgba(18,58,42,.2)}
.hb-st-img{position:absolute;inset:0;display:block}
.hb-st-t{position:absolute;left:0;right:0;bottom:0;padding:40px 14px 12px;background:linear-gradient(180deg,transparent,rgba(8,30,20,.9));display:flex;flex-direction:column;gap:2px}
.hb-st-t b{font-family:"DM Serif Display",Georgia,serif;font-weight:400;font-size:1.1rem}
.hb-st-t small{font-size:.76rem;opacity:.85}
@media (max-width:700px){.hb-labels,.hb-row{grid-template-columns:1fr}.hb-card{margin-top:-30px}}
"""

METEO_CSS = """
.mlist{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}
@media (max-width:900px){.mlist{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media (max-width:560px){.mlist{grid-template-columns:1fr}}
.mrow{display:block;background:#fff;border:1px solid #d7e9dd;border-radius:16px;padding:14px;color:inherit;text-decoration:none;box-shadow:0 4px 14px rgba(18,58,42,.07)}
.mrow[style*="none"]{display:none}
.mhead{display:flex;justify-content:space-between;align-items:center;gap:8px}
.mname{font-family:"DM Serif Display",Georgia,serif;font-size:1.08rem;color:#1b4332}
.mnow b{font-size:1.1rem;color:#1b4332}
.mregion{font-size:.74rem;color:#4a5a52;margin:2px 0 8px}
.mdays{display:flex;gap:6px;flex-wrap:wrap}
.dday{font-size:.72rem;display:flex;flex-direction:column;align-items:center;background:#f2f9f4;border-radius:10px;padding:5px 6px;min-width:44px}
.dday em{font-style:normal;font-weight:700;color:#1b4332}
.mchips{display:flex;gap:6px;flex-wrap:wrap}
.mchips .hb-chip.on{background:#1b4332;color:#fff;border-color:#1b4332}
"""

FIX_CSS = """
.fx-car{position:relative;overflow:hidden}
.fx-slides{position:absolute;inset:0;z-index:0}
.fx-slide{position:absolute;inset:0;background-size:cover;background-position:center;opacity:0;transition:opacity .7s ease}
.fx-slide.on{opacity:1}
.fx-arr{position:absolute;top:50%;transform:translateY(-50%);z-index:3;width:42px;height:42px;border-radius:50%;border:0;background:rgba(255,255,255,.85);color:#1b4332;font-size:1.6rem;line-height:1;cursor:pointer;box-shadow:0 4px 12px rgba(0,0,0,.2)}
.fx-prev{left:14px}.fx-next{right:14px}
.fx-dots{position:absolute;left:50%;bottom:14px;transform:translateX(-50%);z-index:3;display:flex;gap:6px}
.fx-dots button{width:9px;height:9px;border-radius:50%;border:0;padding:0;background:rgba(255,255,255,.5);cursor:pointer}
.fx-dots button.on{background:#fff}
.fx-car .fx-top,.fx-car .fx-content{position:relative;z-index:2}
.fx-about{margin-bottom:16px}
.fx-about-t p{margin:0;line-height:1.65}
.fx-clamp{max-height:7.2em;overflow:hidden;position:relative}
.fx-clamp:after{content:"";position:absolute;left:0;right:0;bottom:0;height:2.2em;background:linear-gradient(transparent,#fff)}
@media (max-width:600px){.fx-tabs{overflow-x:auto;white-space:nowrap;justify-content:flex-start}}
@media (min-width:1280px){.fx-top,.fx-content,.fx-strip-in{padding-left:200px!important;padding-right:200px!important}.fx-tabs{max-width:calc(100% - 400px);margin-left:auto;margin-right:auto}}
.tags-ac{display:flex;flex-wrap:wrap;gap:6px;margin:8px 0 12px}.tag-ac{background:#eef7f1;border:1px solid #cfe5d6;border-radius:999px;padding:4px 10px;font-size:.8rem;color:#1b4332;font-weight:600}
.gal{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}.gal-b{border:0;padding:0;border-radius:12px;overflow:hidden;cursor:zoom-in;background:#eef7f1}.gal-b img{display:block;width:100%;height:120px;object-fit:cover}
.gal-box{position:fixed;inset:0;background:rgba(10,25,18,.92);z-index:100;display:flex;align-items:center;justify-content:center;padding:20px}.gal-box[hidden]{display:none}.gal-box img{max-width:100%;max-height:100%;border-radius:12px}.gal-x{position:absolute;top:14px;right:14px;width:40px;height:40px;border-radius:50%;border:0;background:#fff;font-size:1.1rem;cursor:pointer}
.fx-more{display:block;margin:8px auto 0;border:0;background:none;color:#2d6a4f;font:inherit;font-weight:700;cursor:pointer}
@media (min-width:901px){.wrap.layout.fiche-layout{grid-template-columns:minmax(0,1fr) 300px;gap:22px}.fiche-layout .side{position:sticky;top:84px}}
"""

METEO_FX_CSS = """
.mnow-big{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin:4px 0 12px}
.mnow-big span{font-size:2.2rem}.mnow-big b{font-size:2.4rem;color:#1b4332;font-family:"DM Serif Display",Georgia,serif}
.mnow-big small{color:#4a5a52}
.mdays-l{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:8px}
.dday-l{align-items:center;text-align:center;padding:8px 4px}
.dday-ic{font-size:1.2rem;margin:2px 0}
.mstat{margin:12px 0 0;color:#2d3d36}
.cph .badge,.card .badge{position:absolute;top:14px;left:14px;right:auto;bottom:auto;float:none;z-index:5;background:#fff;color:#1b4332;font-weight:700;font-size:.78rem;padding:3px 9px;border-radius:99px;box-shadow:0 2px 8px rgba(0,0,0,.2)}
@media (max-width:600px){.mdays-l{grid-template-columns:repeat(3,minmax(0,1fr))}}
"""

HEADER_CSS = """
header.top{background:#fff;border-bottom:1px solid #e3ece5;box-shadow:none;position:sticky;top:0;z-index:60}
header.top .hdr-in{max-width:1400px;margin:0 auto;padding:0 24px;height:64px;display:flex;align-items:center;gap:34px}
header.top .brand{display:flex;align-items:center;gap:10px;text-decoration:none;flex-shrink:0}
.brand-txt{display:flex;flex-direction:column;line-height:1}
.brand-name{font-family:"DM Serif Display",Georgia,serif;font-size:1.45rem;color:#1b4332;letter-spacing:-.01em;white-space:nowrap}
.brand-name .b2{color:#2d6a4f;font-style:italic}
.brand-tag{font-size:.56rem;font-weight:700;letter-spacing:.14em;color:#6b8577;margin-top:4px;text-transform:uppercase;white-space:nowrap}
header.top .hdr-in{flex-wrap:nowrap}
header.top .mainnav{display:flex;flex-wrap:nowrap;align-items:center;gap:22px;height:100%;margin:0}
header.top .mainnav a{margin:0;white-space:nowrap;line-height:1}
header.top .brand{margin:0}
@media (max-width:1180px){header.top .hdr-in{gap:20px}header.top .mainnav{gap:14px}header.top .brand-tag{display:none}}
header.top .mainnav a{display:flex;align-items:center;gap:7px;font-size:.95rem;font-weight:500;color:#2f4a3c;text-decoration:none;height:64px;box-sizing:border-box;border-bottom:2px solid transparent}
header.top .mainnav a i{font-style:normal;font-size:1rem}
header.top .mainnav a.on,header.top .mainnav a:hover{color:#1b4332;border-bottom-color:#2d6a4f;font-weight:600}
header.top .topicons{margin-left:auto;display:flex;gap:14px;align-items:center}
header.top .topic{background:none;border:0;padding:0;font-size:1rem;color:#1b4332;font-weight:600;display:flex;align-items:center;gap:5px}
@media (max-width:900px){header.top .hdr-in{padding:0 14px;height:56px;gap:12px}header.top .brand-tag{display:none}header.top .mainnav{display:none}}
"""


def build_assets() -> None:
    write(DIST / "style.css", CSS + EXTRA_CSS + SF_HERO_CSS + HEADER_CSS + ILLU_CSS + ART_CSS + FX_CSS + HB_CSS + METEO_CSS + FIX_CSS + METEO_FX_CSS)
    write(DIST / "fav.js", FAV_JS)
    write(DIST / "pays.js", PAYS_JS.replace("__FLAGS__", json.dumps({p: flag_svg(p) for p in PAYS_CODE}, ensure_ascii=False)))
    write(DIST / "app.js", APP_JS.replace("__CITIES__", CITIES_JS))
    compact = []
    for it in ITEMS:
        compact.append({
            "s": it["slug"], "box": card_box(it), "a": activites_de(it), "name": it["name"], "sub": sub_line(it), "g": it.get(GROUP_KEY, "") if GROUP_KEY else "", "pa": it.get("pays", ""), "la": GEO.get(it["name"], {}).get("lat"), "lo": GEO.get(it["name"], {}).get("lon"),
            "r": it.get(RATING["key"]) if RATING else None, "p": item_photo(it) or secours_photo(it), "i": 0 if item_photo(it) else 1,
            "n": {f["key"]: it.get(f["key"]) for f in FIELDS if isinstance(it.get(f["key"]), (int, float))},
            "f": {f["key"]: fmt_field(f, it.get(f["key"])) for f in FIELDS if it.get(f["key"]) is not None},
        })
    write(DIST / "items.json", json.dumps(compact, ensure_ascii=False, separators=(",", ":")))
    if ASSETS.is_dir():
        shutil.copytree(ASSETS, DIST, dirs_exist_ok=True)
    build_pwa()
    write(DIST / "robots.txt", f"User-agent: *\nAllow: /\n\nSitemap: {BASE}/sitemap.xml\n")


def build_pwa() -> None:
    """Rend le site installable sur l'écran d'accueil (PWA) : manifeste, icônes, service worker minimal."""
    color = TH["icon_bg"]
    manifest = {"name": SITE["name"], "short_name": SITE["name"][:12], "start_url": "/", "display": "standalone",
                "background_color": "#ffffff", "theme_color": TH["header_bg"] if TH["header_bg"] != "#ffffff" else color, "lang": SITE.get("lang", "fr"),
                "icons": [{"src": "/icon-192.png", "sizes": "192x192", "type": "image/png"},
                          {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png"}]}
    write(DIST / "manifest.webmanifest", json.dumps(manifest, ensure_ascii=False))
    write(DIST / "sw.js", "self.addEventListener('install',()=>self.skipWaiting());\n"
          "self.addEventListener('activate',e=>e.waitUntil(self.clients.claim()));\n"
          "self.addEventListener('fetch',e=>{});\n")
    if (DIST / "icon-192.png").is_file():
        return
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        return
    for size in (192, 512):
        img = Image.new("RGB", (size, size), color)
        d = ImageDraw.Draw(img)
        try:
            font = ImageFont.truetype("DejaVuSans-Bold.ttf", int(size * 0.55))
        except OSError:
            font = ImageFont.load_default()
        d.text((size / 2, size / 2), SITE["name"][:1].upper(), fill=TH["icon_fg"], font=font, anchor="mm")
        img.save(DIST / f"icon-{size}.png")


def build_sitemap(duels: list[dict], arts: list[dict]) -> int:
    urls = ["/", "/tous/", "/duels/", "/articles/", "/articles/tous/", "/comparer/", "/favoris/", "/hebergement/", "/meteo/", "/contact/", "/partenaires/"] + [item_url(i) for i in ITEMS] + [duel_url(d) for d in duels] + [f"/articles/{a['slug']}/" for a in arts]
    xml = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
    xml += "".join(f"<url><loc>{esc(BASE + u)}</loc><lastmod>{TODAY}</lastmod></url>\n" for u in urls)
    xml += "</urlset>\n"
    write(DIST / "sitemap.xml", xml)
    return len(urls)


def check_links() -> int:
    """Vérifie que chaque lien interne pointe vers un fichier existant dans dist/."""
    bad = 0
    pat = re.compile(r'(?:href|src)="(/[^"#?]*)')
    for f in DIST.rglob("*.html"):
        for m in pat.finditer(f.read_text(encoding="utf-8")):
            target = m.group(1)
            p = DIST / target.lstrip("/")
            ok = p.is_file() or (p / "index.html").is_file()
            if not ok:
                bad += 1
                if bad <= 20:
                    print(f"  lien cassé dans {f.relative_to(DIST)} : {target}", file=sys.stderr)
    return bad


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    if not ITEMS:
        print("data/items.json est vide : rien à construire.", file=sys.stderr)
        return 1
    if DIST.exists():
        shutil.rmtree(DIST)
    duels, arts = load_duels(), load_articles()
    build_assets()
    for it in ITEMS:
        build_item(it)
    build_home(); build_all_list(); (build_duels(duels) if DUELS_ON else None); build_articles(arts, duels); build_legal(); build_contact(); build_hebergement(); build_meteo(); build_partenaires(); build_404()
    build_compare(); build_favs(); build_search()
    n = build_sitemap(duels, arts)
    import build_en
    build_en.run(DIST)
    print(f"OK : {len(ITEMS)} fiches, {len(duels)} duels, {len(arts)} articles, {n} URL dans le sitemap.")
    if args.check:
        bad = check_links()
        print("Liens internes : OK" if bad == 0 else f"Liens internes cassés : {bad}")
        return 1 if bad else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())

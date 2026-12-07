#!/usr/bin/env python3
"""Photos d'illustration : belles photos d'été de montagne (verdure, alpages, lacs, sentiers de randonnée,
sommets avec un peu de neige). Ce ne sont PAS des photos des stations : elles servent de fond aux
« heroes » (en-têtes) du site, avec la mention « Photo d'illustration » en bas à droite.
Écrit directement dans assets/img/secours/ (secours-01.jpg … ) avec le crédit gravé quand la licence l'exige.
Si moins de MIN_OK photos sont trouvées, les anciennes sont conservées."""
import os, re, sys, io, time, json, urllib.parse, importlib.util
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("fp", os.path.join(ROOT, "scripts", "find_photos.py"))
fp = importlib.util.module_from_spec(spec); spec.loader.exec_module(fp)
from PIL import Image
fp.MIN_W, fp.MIN_H = 1600, 1000      # ce sont des illustrations : on accepte un peu moins de définition

OUT = os.path.join(ROOT, "assets", "img", "secours")
WANT = int(os.environ.get("WANT", "60"))
MIN_OK = 12                          # en dessous, on garde les anciennes photos

QUERIES = [
    # belles montagnes d'été, verdure, alpages
    "mountain landscape green meadow summer", "alpine meadow wildflowers mountain panorama", "green alpine pasture mountain peaks summer",
    "belle montagne verdure été paysage", "alpage fleuri montagne été", "prairie fleurie montagne sommets",
    "Alps green meadow snowy peak summer", "mountain peak little snow summer green valley", "summer mountain panorama lush green valley",
    # randonnées et sentiers
    "hiking trail mountain summer panorama", "randonnée sentier montagne été panorama", "mountain path hikers green summer landscape",
    "sentier de randonnée alpes été", "trail through alpine meadow summer", "mountain pass trail summer green",
    # lacs de montagne
    "mountain lake summer reflection peaks", "alpine lake turquoise summer mountains", "lac de montagne été sommets",
    "lac alpin été reflet montagne", "mountain lake green shore summer alps",
    # régions (variété)
    "Alps summer valley green panorama", "Pyrenees summer mountain landscape", "Dolomites summer meadow panorama",
    "Swiss Alps summer pasture mountains", "Austrian Alps summer mountain landscape", "Vanoise summer landscape",
    "Écrins summer mountain landscape", "Mont Blanc massif summer panorama", "Oisans summer mountain landscape",
    "Queyras summer landscape", "Mercantour summer landscape", "Vosges summer landscape", "Jura summer landscape green",
    "Hohe Tauern summer landscape", "Zillertal summer mountain", "Stubai summer mountain", "Graubünden summer mountain lake",
    "Matterhorn summer landscape", "Lake Bled Bohinj summer", "Gran Paradiso summer landscape", "Seiser Alm summer",
    "Karwendel summer landscape", "Berchtesgaden summer lake", "Montafon summer lake", "Rila mountains summer lake",
    "Picos de Europa summer landscape", "Ordesa Pyrenees summer landscape", "High Tatras summer lake",
    "Allgäu Alps summer meadow", "Engadin summer mountain lake", "Tyrol summer mountain panorama", "Julian Alps summer lake",
    "Bernese Oberland summer panorama", "Valais summer mountain landscape", "Salzburg Alps summer lake", "Trentino summer mountains lake",
]

# Hors sujet : villes, villages, personnes, remontées, routes, voitures, nuit, texte…
EXTRA_BAD = re.compile(r"\b(village|villages|town|city|ville|dorf|resort|stadt|houses?|chalets?|hut|refuge|people|personnes|hikers?|"
                       r"climbers?|cyclists?|bikers?|tent|camp|highway|road|route|cable|gondola|lift|telecabine|télécabine|dam|barrage|"
                       r"paraglid\w*|parapente|flag|drapeau|sunset|sunrise|coucher|lever|night|nuit|panneau|sign|cars?|auto|"
                       r"church|chapel|chapelle|eglise|église|cross|croix|statue|monument|map|carte|logo)\b", re.I)
# Vues aériennes / drone / satellite : refusées (on veut des paysages, pas des cartes postales vues d'en haut)
AERIAL = re.compile(r"aerial|aérienne?|drone|bird'?s[- ]eye|from above|from the air|satellite|vue d'en haut|vue aérienne|"
                    r"helicopter|hélicoptère|overhead|top view|vue de dessus", re.I)
# Hiver : ski, pistes, neige épaisse. Un peu de neige en haut d'un sommet reste accepté (filtre image).
WINTER_HARD = re.compile(r"\b(ski|skiing|skier|skieurs?|piste|pistes|winter|hiver|snowboard\w*|snowshoe\w*|raquette\w*|"
                         r"sled\w*|luge|tobogan|christmas|noël|noel|blizzard|avalanche)\b", re.I)
# Il faut que ce soit bien de la montagne
MOUNTAIN = re.compile(r"mountain|montagne|alp|peak|sommet|massif|berg|gipfel|hike|hiking|trail|randonn|sentier|"
                      r"col\b|pic\b|lake|lac\b|meadow|prairie|alpage|pasture|pré\b|pyren|dolomit|tatra|vanoise|mont blanc|"
                      r"écrins|ecrins|oisans|queyras|mercantour|vosges|jura|allgäu|tyrol|tirol|bohinj|bled|rila", re.I)
# Ce qui rend une photo belle et d'été
BEAUTY = re.compile(r"meadow|prairie|alpage|pasture|wildflower|flower|fleur|hiking|trail|randonn|sentier|lake|lac\b|"
                    r"panorama|green|verdure|summer|été|ete\b|valley|vallée|reflection|reflet|turquoise|peak|sommet", re.I)
EUROPE = re.compile(r"alp|pyren|dolomit|tatra|carpath|switzerland|schweiz|suisse|austria|österreich|tirol|tyrol|france|savoie|italy|italia|slovenia|julian|bavaria|bayern|vanoise|mont blanc|ecrins|écrins|andorra|vosges|jura|auvergne|bohinj|triglav|svizzera|vorarlberg|salzburg|allgäu|allgau|engadin|wallis|valais|bernese|berner|bulgaria|rila|pirin|spain|españa|picos|ordesa|aneto|slovakia|poland|ticino|tessin|graub|gran paradiso|aosta|königssee|konigssee|berchtesgaden|karwendel|zillertal|ötztal|stubai|tauern|silvretta|montafon|annecy|bourget|oisans|queyras|mercantour|cantal|puy mary|matterhorn|grindelwald|jungfrau|bled|hohe|seiser|tatra", re.I)


def tri(c):
    """Garde-fou : la photo doit être une belle photo de montagne d'été, sans hiver ni aérien ni ville."""
    blob = c["title"] + " " + fp.meta(c["info"], "ImageDescription") + " " + fp.meta(c["info"], "Categories")
    if not MOUNTAIN.search(blob) or not EUROPE.search(blob): return False
    if EXTRA_BAD.search(c["title"]) or AERIAL.search(blob) or WINTER_HARD.search(blob): return False
    return True


def main():
    pool = {}
    for q in QUERIES:
        pages = []
        for off in (0, 40):
            try:
                params = {"action": "query", "format": "json", "generator": "search", "gsrsearch": q + " filetype:bitmap",
                          "gsrnamespace": "6", "gsrlimit": "40", "gsroffset": str(off), "prop": "imageinfo",
                          "iiprop": "url|size|mime|extmetadata", "iiurlwidth": str(fp.MAX_W)}
                data = json.loads(fp.http_get(fp.API + "?" + urllib.parse.urlencode(params)))
                pages += list((data.get("query") or {}).get("pages", {}).values())
            except Exception as e:
                print("recherche en échec:", q, off, e, file=sys.stderr); break
            time.sleep(1)
        for p in pages:
            c = fp.score_candidate(p, {"name": ""}, from_article=True)
            if not c or not tri(c): continue
            blob = c["title"] + " " + fp.meta(c["info"], "ImageDescription") + " " + fp.meta(c["info"], "Categories")
            c["score"] -= 7.5                                  # bonus « article » sans objet ici
            c["score"] += min(len(BEAUTY.findall(blob)), 6) * 1.0   # verdure, sentiers, lacs, fleurs…
            if re.search(r"quality images|featured pictures|valued images|picture of the day", blob, re.I):
                c["score"] += 2
            pool[c["page_url"]] = c
        time.sleep(1.5)
    cands = sorted(pool.values(), key=lambda c: -c["score"])
    print(f"{len(cands)} candidats", file=sys.stderr)
    seen, authors, kept = [], {}, []
    for c in cands:
        if len(kept) >= WANT: break
        if authors.get(c["artist"], 0) >= 2: continue
        try:
            raw = fp.http_get(c["info"].get("thumburl") or c["info"]["url"], binary=True)
            img = Image.open(io.BytesIO(raw)).convert("RGB")
        except Exception as e:
            print("téléchargement en échec:", c["title"], e, file=sys.stderr); continue
        if fp.image_problem(img, min_green=0.05):           # verdure visible, peu de neige en bas, lumière de jour, net
            continue
        h = fp.dhash(img)
        if any(sum(x != y for x, y in zip(h, g)) <= 14 for g in seen): continue
        seen.append(h); authors[c["artist"]] = authors.get(c["artist"], 0) + 1
        if img.width > fp.MAX_W:
            img = img.resize((fp.MAX_W, int(img.height * fp.MAX_W / img.width)), Image.LANCZOS)
        if c["kind"] == "by":
            img = fp.burn_credit(img, fp.credit_text(c))
        kept.append((img, c))
    print(f"{len(kept)} photos retenues", file=sys.stderr)
    if len(kept) < MIN_OK:
        print("Trop peu de photos : les anciennes sont conservées.", file=sys.stderr)
        return 0
    os.makedirs(OUT, exist_ok=True)
    for old in os.listdir(OUT):
        if old.startswith("secours-") and old.endswith(".jpg"):
            os.remove(os.path.join(OUT, old))
    for i, (img, c) in enumerate(kept, 1):
        img.save(os.path.join(OUT, f"secours-{i:02d}.jpg"), "JPEG", quality=80, optimize=True, progressive=True)
        print(i, c["title"], file=sys.stderr)
    print(f"{len(kept)} photos d'illustration écrites dans assets/img/secours/")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())

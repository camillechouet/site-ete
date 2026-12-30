#!/usr/bin/env python3
"""Version anglaise (/en/) générée automatiquement à partir du site français construit dans dist/.

- Pages : même structure, liens réécrits vers /en/, balises lang/hreflang/canonical.
- Textes : dictionnaire FR -> EN (PHRASES) et motifs (REGEX) pour les phrases générées
  (points forts, résumés, légende). Les noms de stations et de régions restent dans leur langue d'origine.
- Scripts : app.js, fav.js, compare.js ont une copie EN (*-en.js) qui lit items-en.json.
- Les duels et articles restent en français pour l'instant (texte rédigé par le générateur).
Lancé automatiquement par scripts/build.py à chaque construction."""
import json, re
from pathlib import Path

SKIP_DIRS = ("duels", "articles", "en", "404.html")
ASSET_MAP = {"/app.js": "/app-en.js", "/fav.js": "/fav-en.js", "/compare.js": "/compare-en.js", "/items.json": "/items-en.json"}
KEEP_FR = ("/duels", "/articles")
DOMAIN = "https://mountainsummer.fr"

PHRASES = [
    ("Duels de stations", "Station duels"),
    ('Coût sur place', 'Cost of staying'),
    ('Site officiel', 'Official website'),
    ('🏨 Réserver', '🏨 Book'),
    ('Type de lieu', 'Type of place'),
    ('Sur place aussi', 'Also on site'),
    ('Village de charme', 'Charming village'),
    ("Station d'altitude ou intégrée", 'High-altitude or purpose-built resort'),
    ("À confirmer auprès de l'office de tourisme.", 'Check with the tourist office.'),
    ('Où loger ? Les secteurs', 'Where to stay? The areas'),
    ('Ambiance, randonnées et commerces : comparez les villages avant de réserver.', 'Atmosphere, hikes and shops: compare villages before booking.'),
    ('Comparer les secteurs', 'Compare areas'),
    ('Grand domaine', 'Linked resorts'),
    ('🗺️ Carte', '🗺️ Map'),
    (' (vous êtes ici)', ' (you are here)'),
    ('Orientation du village', 'Village orientation'),
    ('Le climat mois par mois', 'Climate month by month'),
    ("Parapente, luge, via ferrata… : surtout recensés en France pour l\\'instant.", 'Paragliding, luge, via ferrata…: mostly listed in France for now.'),
    ('Données OpenStreetMap et DATAtourisme. Une ligne absente signifie « non recensé ».', 'OpenStreetMap and DATAtourisme data. A missing line means « not listed ».'),
    ('Le plus de km de randonnée', 'Most hiking km'),
    ('Le plus de km de VTT', 'Most MTB km'),
    ('Le plus de lacs autour', 'Most lakes nearby'),
    ('Le plus de remontées', 'Most lifts'),
    ("Le plus d'hébergements", 'Most accommodation'),
    ('Sommet le plus haut', 'Highest summit'),
    ('Village le plus haut', 'Highest village'),
    ('Remontées à moins de 10 km', 'Lifts within 10 km'),
    ('Lacs à moins de 15 km', 'Lakes within 15 km'),
    ('Rivières à moins de 15 km', 'Rivers within 15 km'),
    ('Eau à moins de 15 km', 'Water within 15 km'),
    ('Lacs et étangs', 'Lakes and ponds'),
    ('Zones de baignade', 'Swimming spots'),
    ('Pistes de bike park', 'Bike park trails'),
    ('Activités recensées', 'Listed activities'),
    ('Randonnée et VTT', 'Hiking and MTB'),
    ('Lacs et rivières', 'Lakes and rivers'),
    ('Hébergements autour', 'Accommodation nearby'),
    ('Tyrolienne / accrobranche', 'Zip line / treetop course'),
    ('Bike park / VTT', 'Bike park / MTB'),
    ('Via ferrata / escalade', 'Via ferrata / climbing'),
    ('Rafting / canyoning', 'Rafting / canyoning'),
    ('Baignade à 15 km', 'Swimming within 15 km'),
    ('Baignade', 'Swimming'),
    ('Tyrolienne', 'Zip line'),
    (' et plus', ' or more'),
    ('Peu importe', 'Any'),
    ('Sur place', 'On site'),
    (' en chiffres', ' in figures'),
    ('Dénivelé', 'Vertical drop'),
    ('Sommet', 'Summit'),
    ('Village', 'Village'),
    ('Remontées', 'Lifts'),
    ('Rivières', 'Rivers'),
    ('Lacs 15 km', 'Lakes 15 km'),
    ('Rando', 'Hiking'),
    ('Activités', 'Activities'),
    ('Filtres et tri', 'Filters and sort'),
    ("📧 Nous contacter", "📧 Contact us"),
    ("aria-label=\"Fermer\"", "aria-label=\"Close\""),
    (" : tapez un nom", ": type a name"),
    ("Classement parmi les stations du même pays", "Ranking among resorts in the same country"),
    ("Où se situe", "Where does it rank:"),
    ("Critère", "Criterion"),
    ("Valeur", "Value"),
    ("Rang", "Rank"),
    ("Médiane", "Median"),
    ("Sentiers de randonnée", "Hiking trails"),
    ("Itinéraires VTT", "MTB routes"),
    ("Lacs à moins de 15 km", "Lakes within 15 km"),
    ("Stations voisines", "Nearby resorts"),
    (" km à vol d'oiseau", " km as the crow flies"),
    (": environ ", ": about "),
    ("Duels", "Duels"),
    ("Comparez deux stations face à face.", "Compare two stations head to head."),
    ("Les premiers duels arrivent bientôt.", "The first duels are coming soon."),
    ("Les premiers articles arrivent bientôt.", "The first articles are coming soon."),
    ("Guides et actualités sur les stations.", "Guides and news about the stations."),
    ("Guides, actualités et bons plans pour préparer votre été en montagne.", "Guides, news and deals to plan your summer in the mountains."),
    ("Actus &amp; bons plans", "News &amp; deals"),
    ("Actus & bons plans", "News & deals"),
    ("Actu et bons plans", "News & deals"),
    ("Mieux notées", "Best rated"),
    ("Randonnée", "Hiking"),
    ("Lacs & baignade", "Lakes & swimming"),
    ("Haute altitude", "High altitude"),
    ("Voir l'offre", "View deal"),
    ("Où dormir", "Where to stay"),
    ("Hôtels & appartements", "Hotels & apartments"),
    ("Séjours & hôtels", "Stays & hotels"),
    ("Chalets & logements", "Chalets & rentals"),
    ("Séjours tout compris", "All-inclusive stays"),
    ("Navigation principale", "Main navigation"),
    ("Accueil", "Home"),
    ("Stations", "Resorts"),
    ("Le guide des stations de montagne en été", "The summer mountain resort guide"),
    ("Chaque jour", "Daily"),
    ("Gratuit", "Free"),
    ("Stations", "Resorts"),
    ("Pays", "Countries"),
    ("Comparateur", "Comparison"),
    ("Météo", "Weather"),
    ("Km de pistes bike park", "Bike park trail km"),
    ("Km de descente VTT", "Downhill MTB km"),
    ("Pistes de descente VTT", "Downhill MTB trails"),
    ("Bike park", "Bike park"),
    ("Source", "Source"),
    ("Parapente", "Paragliding"),
    ("Luge d'été", "Summer luge"),
    ("Tyrolienne et accrobranche", "Zip line and treetop course"),
    ("Via ferrata et escalade", "Via ferrata and climbing"),
    ("VTT et bike park", "MTB and bike park"),
    ("Rafting et canyoning", "Rafting and canyoning"),
    ("Altitude du village (minimum)", "Village altitude (minimum)"),
    ("Remontées mécaniques à 10 km", "Ski lifts within 10 km"),
    ("Filtres et tri", "Filters and sort"),
    ("Voir les stations", "See resorts"),
    ("Carte des stations", "Resort map"),
    ("Touchez un point pour ouvrir la fiche. Fond de carte © OpenStreetMap.", "Tap a dot to open the page. Map background © OpenStreetMap."),
    ("Altitude et randonnée", "Altitude and hiking"),
    ("Lacs et eau", "Lakes and water"),
    ("Activités et hébergement", "Activities and accommodation"),
    ("Climat", "Climate"),
    ("Autres critères", "Other criteria"),
    ("Rivières à moins de 15 km", "Rivers within 15 km"),
    ("Zones de baignade à moins de 15 km", "Swimming areas within 15 km"),
    ("Eau et baignade", "Water and swimming"),
    ("Baignade possible : au moins une zone de baignade est signalée à moins de 15 km.", "Swimming possible: at least one swimming area is listed within 15 km."),
    ("Baignade : aucune zone de baignade signalée à moins de 15 km. ", "Swimming: no swimming area listed within 15 km. "),
    ("Un lac ou une rivière peut être baignable sans être signalé : renseignez-vous sur place.", "A lake or river may be swimmable without being listed: check on site."),
    ("baignade signalée", "swimming area listed"),
    ("Zone de baignade", "Swimming area"),
    ("Rivière", "River"),
    ("Source : OpenStreetMap (© contributeurs, ODbL). Lacs, rivières et zones de baignade signalés à moins de 15 km.", "Source: OpenStreetMap (© contributors, ODbL). Lakes, rivers and swimming areas listed within 15 km."),
    # navigation et libellés
    ("Accueil", "Home"), ("Toutes les stations", "All resorts"), ("Stations", "Resorts"),
    ("Mentions légales", "Legal notice"), ("Temps de route", "Travel time"), ("Je pars de", "I leave from"), ("Temps max", "Max time"), ("Pas de limite", "No limit"), ("Critères", "Criteria"), ("— choisir une ville —", "— choose a city —"), ("Temps de route (ville choisie)", "Travel time (chosen city)"),  ("Votre sélection", "Your selection"), ("Comparer cette station", "Compare this resort"), ("Voir la météo", "See the weather"), ("Où dormir", "Where to stay"), ("Points forts", "Highlights"), ("Présentation", "Overview"),  ("Météo des stations cet été", "Resort weather this summer"), ("La température du jour et les 7 prochains jours, station par station.", "Today's temperature and the next 7 days, resort by resort."), ("Rechercher une station…", "Search a resort…"), ("Prévisions par station", "Forecast by resort"), ("Données Open-Meteo, mises à jour chaque jour. Dernière mise à jour :", "Open-Meteo data, updated daily. Last update:"), ("Les prévisions arrivent bientôt : la première mise à jour automatique est en cours.", "Forecasts are coming soon: the first automatic update is in progress."), ("Météo", "Weather"), ("Mes favoris", "My favourites"), ("Vos favoris sont gardés sur cet appareil uniquement.", "Your favourites are kept on this device only."), ("Trouvez la station qui vous correspond : pays, altitude, randonnée, lacs.", "Find the resort that suits you: country, altitude, hiking, lakes."), ("Parcourez toutes les stations, filtrées par pays et par critères.", "Browse all resorts, filtered by country and criteria."),  ("Pays", "Countries"), ("Trier par", "Sort by"), ("Domaine", "Area"), ("Filtres", "Filters"), ("Réinitialiser les filtres", "Reset filters"),  ("Actus &amp; bons plans", "News &amp; deals"), ("Actus & bons plans", "News & deals"), ("Hébergement", "Accommodation"), ("Une recherche d'hébergement pour chaque station. Certains liens sont des liens d'affiliation : nous pouvons percevoir une commission, sans surcoût pour vous.", "A accommodation search for each resort. Some links are affiliate links: we may earn a commission, at no extra cost to you."), ("voir les hébergements", "see accommodation"), ("Trouvez où dormir dans chaque station de montagne en été.", "Find where to stay in each mountain resort in summer."), ("Nous contacter", "Contact us"), ("Une question, une suggestion, une erreur à signaler ? On vous répond rapidement !", "A question, a suggestion, an error to report? We reply quickly!"), ("Sujet", "Subject"), ("Question générale", "General question"), ("Signaler une erreur sur une station", "Report an error on a resort"), ("Suggérer une station", "Suggest a resort"), ("Autre", "Other"), ("Votre message...", "Your message..."), ("Annuler", "Cancel"),  ("Une question, une station à ajouter, une erreur à signaler ? Écrivez-nous.", "A question, a resort to add, an error to report? Write to us."), ("Le formulaire sera bientôt disponible.", "The form will be available soon."), ("Votre nom", "Your name"), ("Votre email", "Your email"), ("Votre message", "Your message"), ("Envoyer", "Send"), ("formulaire de contact", "contact form"), ("Contactez MountainSummer.", "Contact MountainSummer."), ("Recherche", "Search"), ("Comparer cette station", "Compare this resort"),
    ("Comparer des stations", "Compare resorts"), ("Comparer", "Compare"), ("Favoris", "Favourites"),
    ("Mes favoris", "My favourites"), ("Duels", "Duels"), ("Articles", "Articles"),
    ("Voir toutes les stations", "See all resorts"), ("Voir les duels", "See the duels"),
    ("Voir les hébergements", "See accommodation"), ("Présentation", "About"), ("Stations similaires", "Similar resorts"),
    ("Pays : tous", "Country: all"), ("Pays", "Country"), ("Mieux notées", "Top rated"),
    ("Avec photo d&#39;abord", "With photo first"), ("Avec photo d&#x27;abord", "With photo first"),
    ("Rechercher une station…", "Search a resort…"), ("Rechercher une station", "Search a resort"),
    ("Trier", "Sort"), ("Note", "Rating"), ("Sous-titre", "Subtitle"), ("Choisissez", "Choose"),
    ("— station ", "— resort "), ("résultat", "result"),
    ("♡ Ajouter aux favoris", "♡ Add to favourites"), ("♥ Dans mes favoris", "♥ In my favourites"),
    ("Aucun favori pour l'instant. Ouvrez une fiche et cliquez sur « Ajouter aux favoris ».",
     "No favourites yet. Open a resort and click « Add to favourites »."),
    ("Aucun favori pour l&#x27;instant. Ouvrez une fiche et cliquez sur « Ajouter aux favoris ».",
     "No favourites yet. Open a resort and click « Add to favourites »."),
    ("Vos favoris sont gardés sur cet appareil uniquement.", "Your favourites are saved on this device only."),
    ("Vos stations favorites, gardées sur votre appareil.", "Your favourite resorts, saved on your device."),
    ("Choisissez 2 ou 3 stations pour voir leurs chiffres côte à côte.",
     "Choose 2 or 3 resorts to see their figures side by side."),
    ("Choisissez au moins 2 stations pour les comparer.", "Choose at least 2 resorts to compare them."),
    ("Comparez côte à côte jusqu'à 3 stations", "Compare up to 3 resorts side by side"),
    ("Recherchez et filtrez les", "Search and filter the"),
    ("Liste complète des", "Full list of"), ("fiches détaillées et comparatifs.", "detailed resort pages and comparisons."),
    ("Page introuvable", "Page not found"), ("Retour à l'accueil", "Back to home"), ("toutes les fiches", "all resorts"),
    ("Retour à l&#x27;accueil", "Back to home"),
    # accueil
    ("Quelle station pour vos vacances d&#x27;été ?", "Which resort for your summer holiday?"),
    ("Quelle station pour vos vacances d'été ?", "Which resort for your summer holiday?"),
    ("Rando, VTT, lacs, activités : comparez en deux clics.", "Hiking, MTB, lakes, activities: compare in two clicks."),
    ("Trouvez la station de montagne idéale pour l&#x27;été", "Find the ideal mountain resort for summer"),
    ("Trouvez la station de montagne idéale pour l'été", "Find the ideal mountain resort for summer"),
    ("Randonnée, VTT, lacs, activités en famille : comparez les stations de montagne pour vos vacances d&#x27;été.",
     "Hiking, MTB, lakes and family activities: compare mountain resorts for your summer holiday."),
    ("Randonnée, VTT, lacs, activités en famille : comparez les stations de montagne pour vos vacances d'été.",
     "Hiking, MTB, lakes and family activities: compare mountain resorts for your summer holiday."),
    # colonnes et filtres
    ("Altitude max", "Max altitude"), ("Sentiers de randonnée", "Hiking trails"),
    ("Lacs à moins de 15 km", "Lakes within 15 km"), ("VTT (itinéraires et bike park)", "MTB (trails and bike park)"),
    ("Activités (tyrolienne, luge d&#x27;été, parc aventure)", "Activities (zipline, summer toboggan, adventure park)"),
    ("Activités (tyrolienne, luge d'été, parc aventure)", "Activities (zipline, summer toboggan, adventure park)"),
    ("Activités nautiques sur lac", "Lake water sports"), ("Hébergements autour", "Nearby accommodation"),
    ("Température moyenne juillet-août", "Average temperature July–August"),
    ("Faible", "Low"), ("Moyen", "Medium"), ("Élevé", "High"),
    ("Altitude max ↓", "Max altitude ↓"), ("Sentiers de randonnée ↓", "Hiking trails ↓"),
    ("Lacs à moins de 15 km ↓", "Lakes within 15 km ↓"), ("VTT (itinéraires et bike park) ↓", "MTB (trails and bike park) ↓"),
    ("Photo d&#x27;illustration", "Illustration photo"), ("Photo d'illustration", "Illustration photo"),
    ("Paysage de montagne en été", "Mountain landscape in summer"),
    ("Sur chaque carte : altitude maximale, kilomètres de sentiers de randonnée et nombre de lacs à moins de 15 km.",
     "On each card: maximum altitude, km of hiking trails and number of lakes within 15 km."),
    ("Les chiffres viennent des données OpenStreetMap et DATAtourisme ;",
     "The figures come from OpenStreetMap and DATAtourisme data;"),
    ("« Photo d'illustration » signale un paysage générique quand la station n'a pas sa propre photo.",
     "« Illustration photo » marks a generic landscape when the resort has no photo of its own."),
    ("Les chiffres sont mesurés automatiquement à partir des cartes OpenStreetMap et de DATAtourisme, autour du centre de chaque station. Ils donnent un ordre de grandeur",
     "Figures are measured automatically from OpenStreetMap maps and DATAtourisme around the centre of each resort. They give an order of magnitude"),
    # pied de page
    ("Certains liens sont des liens d&#x27;affiliation : nous pouvons percevoir une commission, sans surcoût pour vous.",
     "Some links are affiliate links: we may earn a commission, at no extra cost to you."),
    ("Certains liens sont des liens d'affiliation : nous pouvons percevoir une commission, sans surcoût pour vous.",
     "Some links are affiliate links: we may earn a commission, at no extra cost to you."),
    ("Données de randonnée, lacs et activités : © contributeurs OpenStreetMap (licence ODbL) et DATAtourisme (Licence Ouverte 2.0).",
     "Hiking, lake and activity data: © OpenStreetMap contributors (ODbL licence) and DATAtourisme (Licence Ouverte 2.0)."),
    ("Les informations de ce site sont données à titre indicatif ; vérifiez-les auprès des sites officiels avant de réserver.",
     "The information on this site is indicative only; check it with official sources before booking."),
    # pays (dans les sous-titres)
    ("Italie", "Italy"), ("Autriche", "Austria"), ("Suisse", "Switzerland"), ("Allemagne", "Germany"),
    ("Espagne", "Spain"), ("Slovénie", "Slovenia"), ("Andorre", "Andorra"),
    ("Bavière", "Bavaria"), ("Trentin", "Trentino"), ("Piémont", "Piedmont"), ("Vénétie", "Veneto"),
    ("Lombardie", "Lombardy"), ("Tessin", "Ticino"), ("Grisons", "Graubünden"), ("Valais", "Valais"),
    ("Salzbourg", "Salzburg"), ("Styrie", "Styria"), ("Carinthie", "Carinthia"), ("Vorarlberg", "Vorarlberg"),
    ("Catalogne", "Catalonia"), ("Saint-Gall", "St. Gallen"), ("Basse-Autriche", "Lower Austria"),
    ("Haute-Autriche", "Upper Austria"), ("Haut-Adige", "South Tyrol"), ("Vallée d&#x27;Aoste", "Aosta Valley"),
    ("Vallée d'Aoste", "Aosta Valley"), ("Frioul", "Friuli"), ("Émilie-Romagne", "Emilia-Romagna"),
    ("Abruzzes", "Abruzzo"), ("Marches", "Marche"), ("Aragon", "Aragon"),
    ("Toscane", "Tuscany"), ("Berne", "Bern"),
    # fiche : textes du générateur
    ("Haute altitude : jusqu'à", "High altitude: up to"),
    ("activités de plein air référencées", "outdoor activities listed"),
    ("lacs dans un rayon de 15 km", "lakes within 15 km"),
    ("sites de baignade et de sports nautiques à moins de 15 km", "bathing and water-sport sites within 15 km"),
    ("de sentiers de randonnée à moins de 6 km", "of hiking trails within 6 km"),
    ("de sentiers et pistes VTT à proximité", "of MTB trails nearby"),
    ("hébergements (hôtels, chalets, campings…) à moins de 8 km", "accommodation (hotels, chalets, campsites…) within 8 km"),
    ("sentiers de randonnée à moins de 6 km", "hiking trails within 6 km"),
    ("sentiers de randonnée", "hiking trails"), ("sentiers et pistes VTT à proximité", "MTB trails nearby"),
    ("à proximité", "nearby"), ("à moins de", "within"), ("dans un rayon de", "within"),
    ("(tyrolienne, luge, parc d'aventure…)", "(zipline, toboggan, adventure park…)"),
    ("(tyrolienne, luge, parc d&#x27;aventure…)", "(zipline, toboggan, adventure park…)"),
    ("(tyrolienne, luge, parc d&#39;aventure…)", "(zipline, toboggan, adventure park…)"),
    ("Voir les hébergements :", "See accommodation:"),
    ("Rechercher", "Search"),
    ("Rechercher une stations", "Search resorts"),
    ("jusqu&#x27;à", "up to"), ("jusqu'à", "up to"),
    ("Éditeur", "Publisher"), ("Adresse", "Address"), ("Directeur de la publication", "Publication director"),
    ("Contact", "Contact"), ("Hébergeur", "Host"), ("entrepreneur individuel (EI)", "sole trader (EI)"),
    ("nom commercial", "trade name"), ("États-Unis", "United States"),
    ("Photo d&#39;illustration", "Illustration photo"),
    (" : fiche, infos et avis", ": resort details"),
    ("Photo d\\'illustration", "Illustration photo"),
    ("Aucun favori pour l\\'instant. Ouvrez une fiche et cliquez sur « Ajouter aux favoris ».",
     "No favourites yet. Open a resort and click « Add to favourites »."),
]

# motifs (expressions régulières) appliqués après les phrases
REGEX = [
    (r"(\d[\d\s  ]*) km de sentiers de randonnée à moins de 6 km", r"\1 km of hiking trails within 6 km"),
    (r"(\d[\d\s  ]*) km de sentiers et pistes VTT à proximité", r"\1 km of MTB trails nearby"),
    (r"(\d[\d\s  ]*) lacs dans un rayon de 15 km", r"\1 lakes within 15 km"),
    (r"(\d[\d\s  ]*) activités de plein air référencées", r"\1 outdoor activities listed"),
    (r"(\d[\d\s  ]*) sites de baignade et de sports nautiques à moins de 15 km", r"\1 bathing and water-sport sites within 15 km"),
    (r"(\d[\d\s  ]*) hébergements \(hôtels, chalets, campings…\) à moins de 8 km", r"\1 accommodation (hotels, chalets, campsites…) within 8 km"),
    (r"Haute altitude : jusqu&#x27;à", "High altitude: up to"),
    (r"Haute altitude : jusqu'à", "High altitude: up to"),
    (r"(\d)\.(\d)", r"\1.\2"),
    (r"(\d),(\d)", r"\1.\2"),
    (r"(\d) (\d{3})", r"\1,\2"),
]

def translate(text: str, numbers: bool = True) -> str:
    for fr, en in sorted(PHRASES, key=lambda p: -len(p[0])):
        text = text.replace(fr, en)
    text = text.replace(" : ", ": ").replace(" ;", ";")
    if numbers:
        # les nombres ne sont reformatés ni dans les scripts ni dans les styles (cela cassait la carte et les fonds)
        parts = re.split(r'(<script[\s\S]*?</script>|<style[\s\S]*?</style>|style="[^"]*")', text)
        for i in range(0, len(parts), 2):
            for pat, rep in REGEX:
                parts[i] = re.sub(pat, rep, parts[i])
        text = "".join(parts)
    return text

def en_path(path: str) -> str:
    return "/en" + (path if path != "/" else "/")

def en_url(u: str) -> str:
    base, sep, q = u.partition("?")
    suffix = sep + q
    if base in ASSET_MAP:
        return ASSET_MAP[base] + suffix
    if base.startswith(KEEP_FR) or base.startswith(("/img/", "/style", "/fav", "/compare", "/app", "/items", "/sw.js", "/manifest", "/logo", "/robots", "/sitemap", "/favicon")):
        return u
    last = base.rsplit("/", 1)[-1]
    if base.endswith("/") or base == "" or "." not in last or last.endswith(".html"):
        return en_path(base) + suffix
    return u

def fr_to_en_abs(s: str) -> str:
    def rep(m):
        p = m.group(1)
        if p.startswith(("duels", "articles", "img/", "style", "app", "fav", "compare", "items", "sitemap", "robots", "sw.js", "manifest", "logo")):
            return m.group(0)
        return f"{DOMAIN}/en/{p}"
    s = re.sub(r"https://mountainsummer\.fr/(?=)([^\"'\s<>]*)", rep, s)
    return s.replace(f"{DOMAIN}/en/\"", f"{DOMAIN}/en/\"")

def add_hreflang(html: str, fr_url: str, en_url_: str) -> str:
    block = (f'<link rel="alternate" hreflang="fr" href="{fr_url}">'
             f'<link rel="alternate" hreflang="en" href="{en_url_}">')
    return re.sub(r'(<link rel="canonical"[^>]*>)', lambda m: m.group(1) + block, html, count=1)

def french_to_english_page(html: str, path: str) -> str:
    html = re.sub(r"<!--fr-->[\s\S]*?<!--/fr-->", "", html)
    html = html.replace('<html lang="fr"', '<html lang="en"', 1)
    html = html.replace('content="fr_FR"', 'content="en_US"')
    html = re.sub(r'(href|src)="(/[^"]*)"', lambda m: f'{m.group(1)}="{en_url(m.group(2))}"', html)
    html = fr_to_en_abs(html)
    html = translate(html)
    html = html.replace("</nav>", '<a class="lang" href="' + path + '">FR</a></nav>', 1)
    canon = re.search(r'<link rel="canonical" href="([^"]+)"', html)
    if canon:
        en_c = canon.group(1)
        fr_c = en_c.replace(f"{DOMAIN}/en/", f"{DOMAIN}/", 1)
        html = add_hreflang(html, fr_c, en_c)
    return html

def french_page_with_switch(html: str, path: str) -> str:
    html = html.replace("</nav>", f'<a class="lang" href="{en_path(path)}">EN</a></nav>', 1)
    canon = re.search(r'<link rel="canonical" href="([^"]+)"', html)
    if canon:
        fr_c = canon.group(1)
        html = add_hreflang(html, fr_c, fr_to_en_abs(fr_c))
    return html

def run(dist: Path) -> int:
    n = 0
    # 1. pages : FR (avec sélecteur de langue) et EN, à partir de la même source
    pages = []
    for f in sorted(dist.rglob("index.html")):
        rel = f.parent.relative_to(dist).as_posix()
        if rel == "." or rel.split("/")[0] not in ("en", "duels", "articles"):
            pages.append((f, "/" if rel == "." else "/" + rel + "/"))
    for f, path in pages:
        if path.startswith(("/en/", "/duels", "/articles")):
            continue
        src = f.read_text(encoding="utf-8")
        en_html = french_to_english_page(src, path)
        out = dist / "en" / path.strip("/") / "index.html" if path != "/" else dist / "en" / "index.html"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(en_html, encoding="utf-8")
        f.write_text(french_page_with_switch(src, path), encoding="utf-8")
        n += 1
    # 3. scripts anglais
    for name in ("app", "fav", "compare"):
        src = dist / f"{name}.js"
        if src.is_file():
            js = src.read_text(encoding="utf-8").replace("'/items.json'", "'/items-en.json'")
            (dist / f"{name}-en.js").write_text(translate(js, numbers=False), encoding="utf-8")
    # 4. données anglaises (sous-titres et groupes)
    items = json.loads((dist / "items.json").read_text(encoding="utf-8"))
    for it in items:
        it["sub"] = translate(it.get("sub", ""))
        it["box"] = translate(it.get("box", ""), numbers=False)
        it["g"] = translate(it.get("g", ""))
    (dist / "items-en.json").write_text(json.dumps(items, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    # 5. plan du site : ajoute les URL anglaises
    sm = dist / "sitemap.xml"
    if sm.is_file():
        xml = sm.read_text(encoding="utf-8")
        extra = ""
        for loc in re.findall(r"<loc>([^<]+)</loc>", xml):
            p = loc.replace(DOMAIN, "", 1)
            if p.startswith(("/duels", "/articles")) or p.startswith("/en"):
                continue
            extra += f"<url><loc>{DOMAIN}{en_path(p)}</loc><lastmod>{re.search(r'<lastmod>([^<]+)</lastmod>', xml).group(1)}</lastmod></url>\n"
        xml = xml.replace("</urlset>", extra + "</urlset>")
        sm.write_text(xml, encoding="utf-8")
    print(f"Version anglaise : {n} pages dans /en/")
    return n

if __name__ == "__main__":
    import sys
    run(Path(sys.argv[1] if len(sys.argv) > 1 else "dist"))

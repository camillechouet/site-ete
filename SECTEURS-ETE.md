# Secteurs et balades en été — mode d'emploi (pour Claude, séance automatique)

Objectif : remplir `data/secteurs_ete/` (un fichier par station) pour les 718 stations (onglet « 🏘 Les secteurs » de chaque fiche, déjà géré par `scripts/build.py`).
Camille ne code pas et travaille depuis son téléphone : tout est poussé directement sur `main`, sans lui demander.

## Un lot = 10 à 12 stations
1. `python3 scripts/secteurs_lot.py next 12 K/4` (K = ton numéro de séance, 0 à 3, donné par la consigne) → stations à traiter (France d'abord, plus hautes d'abord). Quatre séances tournent en parallèle, chacune sur ses propres stations.
2. Base de départ : la fiche hiver de SnowFinder, si elle existe (villages, altitudes, accès) :
   `gh api repos/camillechouet/snowfinder/contents/secteurs.json -H "Accept: application/vnd.github.raw" > /tmp/hiver.json`
   (le ski est à REFORMULER pour l'été ; ne rien copier de « pistes » ou « ski aux pieds »).
3. Rechercher sur le web (WebSearch mode « extended », sites officiels des offices de tourisme en priorité) : villages/secteurs, altitudes, ambiance, accès, puis pour l'été : randonnées, VTT/bike park, lacs et baignade, sorties famille, remontées ouvertes l'été, pour ceux qui ne pratiquent pas le sport.
4. Écrire `/tmp/lot.json` : `{"Nom exact de la station": {"titre", "intro", "villages":[{"nom","alt","texte","pour","activites","lacs","commerces","vue","cadre","acces"}], "apropos", "balades":{"resume","paysage","liste":[{"nom","texte"}]}}}`.
   - Station sans vrais secteurs distincts : un seul village et un titre du genre « Vivre à X en été », mais toujours des balades.
5. `python3 scripts/secteurs_lot.py add /tmp/lot.json`, puis `python3 scripts/build.py --check` (doit rester OK).
6. `git add -A && git commit && git pull --rebase origin main && git push origin main`.

## Ce que Camille veut savoir (été uniquement, JAMAIS de ski ni de « ski aux pieds »)
Pour chaque village/secteur, quand une source le dit : randonnées au départ (niveaux, durées), proximité d'un lac ou d'une baignade (`lacs`), proximité des commerces, marché, restaurants, navettes (`commerces`), vues et panoramas, orientation du secteur (soleil du soir, plein sud, face aux sommets) (`vue`), calme ou animation, accès aux remontées ouvertes l'été, hébergements proches des sentiers ou du lac. L'objectif est d'aider à choisir où réserver son logement et d'aider ceux qui ne font pas de sport.

## Règles de fond
- Uniquement des faits trouvés dans une source. Pas de chiffre inventé. En cas de doute, ne pas écrire.
- Ton valorisant pour le secteur : surtout du positif, un négatif très léger tout au plus. Jamais « trop loin », « balades nulles », etc.
- Précautions pour les crêtes et la haute montagne (météo, équipement, neige résiduelle en début d'été) en une phrase calme.
- Aucun bouton Booking dans l'onglet, aucune mention d'une source privée, aucun nom de personne privée.
- Ne pas toucher aux autres fichiers de données.
- Rien d'une fiche déjà remplie ne doit être écrasé sans raison.

## Suivi
`python3 scripts/secteurs_lot.py etat`. Quand le reste est à 0 : arrêter la tâche planifiée et prévenir Camille.

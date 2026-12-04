#!/usr/bin/env python3
"""Contrôle du site en ligne (mountainsummer.fr) : pages clés, échantillon de fiches, version anglaise.
Échoue (code 1) si une page ne répond pas en 200 ou est anormalement vide."""
import random
import re
import sys
import urllib.error
import urllib.request

BASE = "https://mountainsummer.fr"
CLES = ["/", "/tous/", "/meteo/", "/comparer/", "/favoris/", "/hebergement/", "/articles/",
        "/duels/", "/recherche/", "/mentions-legales/", "/contact/", "/en/", "/en/tous/"]
UA = {"User-Agent": "MountainSummer-controle/1.0"}


def get(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.status, r.read()


def main() -> int:
    problemes = []
    try:
        _, xml = get(f"{BASE}/sitemap.xml")
        urls = [u.decode() for u in re.findall(rb"<loc>([^<]+)</loc>", xml)]
    except (urllib.error.URLError, OSError) as e:
        print(f"Sitemap inaccessible : {e}")
        return 1
    fiches = [u for u in urls if u.count("/") == 4 and "/en/" not in u]
    echantillon = [BASE + p for p in CLES] + random.sample(fiches, min(25, len(fiches)))
    for url in echantillon:
        try:
            status, body = get(url)
            if status != 200 or len(body) < 2000:
                problemes.append(f"{url} : statut {status}, taille {len(body)} octets")
        except urllib.error.HTTPError as e:
            problemes.append(f"{url} : erreur {e.code}")
        except (urllib.error.URLError, OSError) as e:
            problemes.append(f"{url} : {e}")
    print(f"{len(echantillon)} pages contrôlées, {len(problemes)} problème(s)")
    for p in problemes:
        print("- " + p)
    return 1 if problemes else 0


if __name__ == "__main__":
    sys.exit(main())

"""Sons de la carte, taillés dans des enregistrements CC0 trouvés sur Openverse.
À lancer dans Blender 4.5 LTS :
blender --background --factory-startup --python infra/preparer_sons.py"""

import json
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import aud
import numpy as np

RACINE = Path(__file__).resolve().parents[1]
SORTIE = RACINE / "reporting" / "sons"
# Originaux gardés hors du dépôt : une seconde taille ne les retélécharge pas
CACHE = RACINE / "build" / "sons"
API = "https://api.openverse.org/v1/audio/"
HOTE = "https://cdn.freesound.org/previews/"
CADENCE = 44100

# Identifiant Openverse, début et durée en secondes, coupe-bas en hertz (grondements)
SONS = {
    "vent": ("ff509fc6-ca6f-489e-9ec3-b16872aa7702", 24, 4.5, 60),
    "montagne": ("cddff1eb-d45f-4c0d-b656-c4261b8035b3", 15, 4.5, 90),
    "bourdonnement": ("5117c6e9-cb35-4d68-bc17-762136285019", 21, 3.5, 60),
    "eau": ("05d0aeb1-fab6-4f22-810b-d6d9aa2fe8ad", 4, 4, 80),
    "ressac": ("8fd4f2cc-1583-4eb7-a0ba-221c1a215c7b", 10, 5.5, 70),
    "port": ("9309c140-4494-4016-80d6-6a5f2d330075", 0, 5.8, 40),
    "avion": ("4683c9f2-d4b4-4419-a297-7fd1284c51e5", 8, 5, 60),
    "train": ("fa0e5a8c-0fd1-4566-a214-cc17c0bcc550", 5, 5, 60),
    "oiseaux": ("4a3822b4-2eb1-4ed0-8dfd-31bc31389537", 2.2, 5, 400),
}
# Ambiance de chaque conclusion : identifiant Openverse, début en secondes, coupe-bas en hertz.
# BOUCLE vaut autant dans carte.html ; la fin se fond dans le début, puis MARGE se répète
MUSIQUES = {
    "serein": ("0d1c0350-b572-4e32-9af0-378316c667f8", 8, 60),
    "attente": ("240ba5e2-82b8-4a1f-8482-4a758f858815", 32, 60),
    "grave": ("5be71d9a-ae46-400a-85e1-3679eddd1773", 16, 40),
}
BOUCLE, FONDU, MARGE = 32, 4, 1
# Niveau moyen commun, crête bornée : aucun son ne surprend après un autre
NIVEAU, CRETE = 10 ** (-21 / 20), 0.8


def lire(url):
    requete = urllib.request.Request(url, headers={"User-Agent": "generic-client"})
    with urllib.request.urlopen(requete, timeout=60) as reponse:
        return reponse.read()


def fiche(identifiant):
    path = CACHE / f"{identifiant}.json"
    if not path.exists():
        path.write_bytes(lire(f"{API}{identifiant}/"))
    f = json.loads(path.read_text(encoding="utf-8"))
    if f["license"] != "cc0" or not f["url"].startswith(HOTE):
        raise ValueError(f"{f['title']} : licence ou hôte inattendu")
    son = CACHE / f"{identifiant}.mp3"
    if not son.exists():
        son.write_bytes(lire(f["url"]))
    return f, son


def lire_son(son, debut, duree, coupe):
    s = aud.Sound.file(str(son)).rechannel(1).resample(CADENCE).highpass(coupe)
    s = s.limit(debut, debut + duree)
    donnees = s.data()
    return donnees * min(NIVEAU / np.sqrt((donnees**2).mean()), CRETE / np.abs(donnees).max())


def en_son(donnees):
    return aud.Sound.buffer(donnees.astype(np.float32), CADENCE)


def tailler(son, debut, duree, coupe):
    s = en_son(lire_son(son, debut, duree, coupe))
    return s.fadein(0, 0.12).fadeout(duree - 0.9, 0.9)


def boucler(son, debut, coupe):
    donnees, n, m = lire_son(son, debut, BOUCLE + FONDU, coupe), BOUCLE * CADENCE, FONDU * CADENCE
    u = np.linspace(0, np.pi / 2, m)[:, None]
    boucle = donnees[:n].copy()
    boucle[:m] = donnees[:m] * np.sin(u) + donnees[n : n + m] * np.cos(u)
    return en_son(np.concatenate([boucle, boucle[: MARGE * CADENCE]]))


def main():
    CACHE.mkdir(parents=True, exist_ok=True)
    SORTIE.mkdir(exist_ok=True)
    sources = {}
    with ThreadPoolExecutor(3) as executeur:
        choix = SONS | MUSIQUES
        fiches = list(executeur.map(fiche, [reglages[0] for reglages in choix.values()]))
    for (nom, (_, *reglages)), (f, son) in zip(choix.items(), fiches, strict=True):
        s = (boucler if nom in MUSIQUES else tailler)(son, *reglages)
        path = SORTIE / f"{nom}.mp3"
        s.write(
            str(path),
            CADENCE,
            aud.CHANNELS_MONO,
            aud.FORMAT_S16,
            aud.CONTAINER_MP3,
            aud.CODEC_MP3,
            64000,
        )
        sources[nom] = {
            "titre": f["title"],
            "auteur": f["creator"],
            "page": f["foreign_landing_url"],
            "licence": "CC0 1.0",
        }
        x = s.data()
        print(nom, path.stat().st_size, "octets, crête", round(float(np.abs(x).max()), 2))
    texte = json.dumps(sources, ensure_ascii=False, indent=2) + "\n"
    (SORTIE / "sources.json").write_text(texte, encoding="utf-8", newline="\n")


main()

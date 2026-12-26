"""Vingt adresses dont la conclusion attendue est écrite d'avance ; warehouse et réseau requis."""

from __future__ import annotations

import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ingestion.config import get_settings
from ingestion.diagnostic import completer_essentiel, lire_diagnostic, phrase_verdict, verdict
from ingestion.geocode import GeocodingError, geocode

OBSTACLE, LEVER, POURSUIVRE = "Obstacle relevé", "À lever d'abord", "Poursuivre l'étude"

# (adresse, MW, début de la conclusion, critères qu'elle doit citer, critères à ne pas citer)
CAS = [
    ("Avenue Gustave Eiffel 28630 Gellainville", 12, POURSUIVRE, (), ("terrain", "risques")),
    ("Rue Nicolas Appert 59260 Lezennes", 12, LEVER, ("risques",), ("terrain",)),
    ("Rue Lavoisier 38800 Le Pont-de-Claix", 12, LEVER, ("risques",), ("terrain",)),
    ("Boulevard de l'Europe 13127 Vitrolles", 12, LEVER, ("risques",), ("terrain",)),
    ("Rue de Bourgogne 69800 Saint-Priest", 12, None, (), ("terrain",)),
    ("Route de Vannes 44700 Orvault", 2, POURSUIVRE, (), ("terrain",)),
    ("1 Route de Saint-Cyr 78000 Versailles", 12, OBSTACLE, ("terrain",), ()),
    ("Rue de la Vanne 92120 Montrouge", 12, LEVER, ("risques",), ("terrain",)),
    ("Avenue de la Gare 62110 Hénin-Beaumont", 45, LEVER, ("raccordement",), ("terrain",)),
    ("Quai Gambetta 71100 Chalon-sur-Saône", 5, LEVER, ("risques",), ("terrain",)),
    ("1 Avenue de la Gare 48000 Mende", 2, LEVER, ("risques",), ("terrain",)),
    ("Avenue du Commandant Lisiack 17440 Aytré", 2, LEVER, ("risques",), ()),
    ("Rue de Rivoli 75004 Paris", 2, LEVER, ("risques",), ("terrain",)),
    ("Place de la Cathédrale 67000 Strasbourg", 2, LEVER, ("risques",), ()),
    # Aucun zonage publié à ce point : la sortie doit le dire, pas conclure sur le terrain
    ("Route de Fiélouse 13200 Arles", 12, LEVER, ("risques",), ("terrain",)),
    ("Route des Crêtes 13260 Cassis", 12, LEVER, ("risques",), ()),
    ("1 Route de la Pyramide 75012 Paris", 12, OBSTACLE, ("terrain",), ()),
    ("Cours Napoléon 20000 Ajaccio", 5, LEVER, ("carbone", "risques"), ("terrain",)),
    ("Avenue Georges Pompidou 20137 Porto-Vecchio", 2, LEVER, ("carbone",), ()),
    ("Avenue Leconte de Lisle 97490 Saint-Denis", 5, LEVER, ("carbone", "risques"), ()),
]


def jouer(cas: tuple) -> tuple[bool, str]:
    adresse, mw, debut, cites, absents = cas
    reglages = get_settings()
    try:
        territoire = geocode(adresse, settings=reglages)
    except GeocodingError as error:
        return False, f"adresse refusée : {error}"
    d = completer_essentiel(
        lire_diagnostic(territoire, puissance_mw=mw, settings=reglages), settings=reglages
    )
    criteres = verdict(d)
    phrase = phrase_verdict(criteres)
    # « non évalué » dit un manque, pas un point relevé
    releve = phrase.split(" (non évalué")[0]
    conforme = (
        (debut is None or phrase.startswith(debut))
        and all(c in releve for c in cites)
        and not any(c in releve for c in absents)
    )
    detail = " | ".join(f"{c.nom} : {c.valeur}" for c in criteres[1:3])
    return conforme, f"{territoire.adresse} -> {phrase} [{detail}]"


def main() -> int:
    # Trois adresses de front : assez pour aller vite sans presser les services publics
    with ThreadPoolExecutor(3) as executeur:
        resultats = list(executeur.map(jouer, CAS))
    for (adresse, *_), (conforme, texte) in zip(CAS, resultats, strict=True):
        print(f"{'conforme' if conforme else 'ÉCART   '} {adresse}\n         {texte}")
    ecarts = sum(not conforme for conforme, _ in resultats)
    print(f"{len(CAS) - ecarts} adresses conformes sur {len(CAS)}")
    return 1 if ecarts else 0


if __name__ == "__main__":
    raise SystemExit(main())

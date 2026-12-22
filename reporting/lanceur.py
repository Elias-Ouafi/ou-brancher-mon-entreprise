from __future__ import annotations

import argparse
import contextlib
import importlib
import os
import socket
import sys
import threading
import webbrowser
from http.server import ThreadingHTTPServer
from pathlib import Path

from ingestion.config import Settings
from reporting.app import HOTE, PORT, creer_serveur, page, url


# Sous Windows, deux serveurs peuvent ouvrir le même port sans erreur : on teste avant
def port_libre(port: int) -> int:
    with socket.socket() as essai:
        essai.settimeout(0.5)
        return 0 if essai.connect_ex((HOTE, port)) == 0 else port


# Le premier rapport attendrait une quinzaine de secondes l'inventaire des polices par matplotlib :
# il se fait en arrière-plan, et reste dans le dossier d'une fois sur l'autre
def preparer_pdf(racine: Path) -> None:
    os.environ["MPLCONFIGDIR"] = str(racine / "data" / "matplotlib")
    threading.Thread(target=importlib.import_module, args=("matplotlib.pyplot",)).start()


# Ni `.env` ni identifiants : l'application empaquetée n'en a pas besoin
def preparer(racine: Path, port: int = PORT) -> ThreadingHTTPServer:
    settings = Settings(
        _env_file=None,
        bronze_dir=racine / "data/bronze",
        duckdb_path=racine / "data/warehouse/eco2mix.duckdb",
        reports_dir=racine / "data/reports",
    )
    if not settings.duckdb_path.exists():
        raise FileNotFoundError(
            f"données introuvables dans {settings.duckdb_path.parent} :"
            " extraire tout le .zip avant de lancer l'application"
        )
    # La carte est écrite avant l'ouverture du navigateur, qui n'attend pas une page vide
    page(settings)
    return creer_serveur(settings, port=port_libre(port))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Où brancher mon entreprise")
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--sans-ouvrir", action="store_true", help="n'ouvre pas le navigateur")
    args = parser.parse_args(argv)
    racine = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
    if not getattr(sys, "frozen", False):
        racine = racine.parent
    print("Où brancher mon entreprise : préparation de la carte…", flush=True)
    try:
        # Certaines sources à la demande relisent les chemins par défaut, relatifs au dossier
        os.chdir(racine)
        serveur = preparer(racine, args.port)
        preparer_pdf(racine)
    except Exception as error:
        print(f"L'application n'a pas pu démarrer : {error}", file=sys.stderr)
        # Lancée d'un double-clic, la fenêtre se fermerait avant qu'on lise l'erreur
        if sys.stdin and sys.stdin.isatty():
            input("Entrée pour fermer.")
        return 1
    print(
        f"Application ouverte sur {url(serveur)}\nFermer cette fenêtre pour l'arrêter.", flush=True
    )
    if not args.sans_ouvrir:
        webbrowser.open(url(serveur))
    with serveur, contextlib.suppress(KeyboardInterrupt):
        serveur.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Construit dist/ou-brancher-windows-<date des données>.zip depuis le warehouse local."""

import re
import shutil
import subprocess
import sys
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path

import duckdb

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE))

from ingestion.config import Settings  # noqa: E402
from ingestion.diagnostic.chargements import lire_chargements  # noqa: E402
from ingestion.export_app import exporter_base, exporter_fonds  # noqa: E402

NOM = "Ou brancher"
TRAVAIL = RACINE / "build" / "windows"
DIST = RACINE / "dist"
MODELES = RACINE / "infra" / "windows"
# Chargement des données et tests : absents de l'application
EXCLUS = ("pyspark", "dbt", "pandas", "sklearn", "pytest", "tkinter", "IPython", "ingestion.tests")
BIBLIOTHEQUES = (
    "httpx",
    "tenacity",
    "pyarrow",
    "duckdb",
    "pytz",
    "tzdata",
    "pydantic-settings",
    "matplotlib",
    "reportlab",
    "pyinstaller",
)


def compiler() -> Path:
    options = ["--noconfirm", "--clean", "--console", "--name", NOM]
    # DuckDB importe pytz lui-même : PyInstaller ne le voit pas
    options += ["--hidden-import", "pytz"]
    options += ["--paths", str(RACINE), "--distpath", str(TRAVAIL), "--specpath", str(TRAVAIL)]
    options += ["--workpath", str(TRAVAIL / "travail")]
    for module in EXCLUS:
        options += ["--exclude-module", module]
    for ressource in ("carte.html", "page_carte", "vendor", "polices", "modeles", "sons"):
        source = RACINE / "reporting" / ressource
        cible = f"reporting/{ressource}" if source.is_dir() else "reporting"
        options += ["--add-data", f"{source}:{cible}"]
    lanceur = RACINE / "reporting" / "lanceur.py"
    subprocess.run([sys.executable, "-m", "PyInstaller", *options, str(lanceur)], check=True)
    return TRAVAIL / NOM


def copier_licences(destination: Path) -> None:
    destination.mkdir()
    shutil.copy2(RACINE / "LICENSE", destination)
    shutil.copy2(RACINE / "reporting/vendor/LICENSE-three.txt", destination)
    for police in ("Inter", "Spectral"):
        shutil.copy2(RACINE / f"reporting/polices/OFL-{police}.txt", destination)
    shutil.copy2(Path(sys.base_prefix) / "LICENSE.txt", destination / "Python.txt")
    a_voir, vues = list(BIBLIOTHEQUES), set()
    while a_voir:
        nom = a_voir.pop().lower().replace("_", "-")
        if nom in vues:
            continue
        vues.add(nom)
        try:
            paquet = distribution(nom)
        except PackageNotFoundError:
            continue
        a_voir += [
            re.split(r"[^\w.-]", dependance, maxsplit=1)[0]
            for dependance in paquet.requires or []
            if "extra ==" not in dependance
        ]
        for fichier in paquet.files or []:
            if re.match(r"(licen[cs]e|copying|notice)", fichier.name, re.IGNORECASE):
                source = Path(paquet.locate_file(fichier))
                if source.is_file() and source.suffix not in (".py", ".pyc"):
                    cible = destination / nom / fichier.as_posix().replace("/", "_")
                    cible.parent.mkdir(exist_ok=True)
                    shutil.copyfile(source, cible)


def main() -> int:
    settings = Settings(
        _env_file=None,
        bronze_dir=RACINE / "data/bronze",
        duckdb_path=RACINE / "data/warehouse/eco2mix.duckdb",
    )
    if not settings.duckdb_path.exists():
        print("Warehouse absent : lancer d'abord python -m ingestion.cli refresh --months 180")
        return 1
    dossier = compiler()
    base = dossier / "data/warehouse/eco2mix.duckdb"
    exporter_base(settings.duckdb_path, base)
    exporter_fonds(settings, dossier / "data/bronze")
    with duckdb.connect(str(base), read_only=True) as connection:
        date_donnees = max(lire_chargements(connection).values())
    # BOM : le Bloc-notes et les vieux éditeurs lisent alors les accents
    for modele in MODELES.glob("*.txt"):
        texte = modele.read_text(encoding="utf-8").replace("{date}", f"{date_donnees:%d/%m/%Y}")
        (dossier / modele.name).write_text(texte, encoding="utf-8-sig")
    copier_licences(dossier / "licences")
    archive = shutil.make_archive(
        str(DIST / f"ou-brancher-windows-{date_donnees}"), "zip", TRAVAIL, NOM
    )
    print(f"{archive} ({Path(archive).stat().st_size / 1e6:.0f} Mo)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

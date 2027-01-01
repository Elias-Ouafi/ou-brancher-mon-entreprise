from __future__ import annotations

import argparse
import contextlib
import json
import logging
import sys
from datetime import UTC, date, datetime
from pathlib import Path

from ingestion.config import Settings, get_settings
from ingestion.courbe import Courbe, CourbeError, lire_courbe
from ingestion.datasets import NATIONAL_CONS_DEF, NATIONAL_TR, SPECS, get_spec
from ingestion.diagnostic import (
    ACTIVITES,
    Diagnostic,
    DiagnosticIndisponibleError,
    DonneesAbsentesError,
    avec_risques_locaux,
    completer_en_ligne,
    completer_essentiel,
    completer_solaire_courbe,
    essentiel_en_dict,
    formater_diagnostic,
    formater_essentiel,
    incoherence_projet,
    lire_diagnostic,
    lire_montee,
)
from ingestion.extract_odre import ExtractionWindow
from ingestion.geocode import (
    AdresseAmbigueError,
    AdresseIntrouvableError,
    GeocodingError,
    geocode,
)

logger = logging.getLogger("ingestion")

# Commandes qui répondent à une question : seule la réponse s'affiche, sans journal technique
QUESTIONS = frozenset(
    {
        *("app", "essentiel", "diagnose", "compare", "sites", "carte", "demo", "vitrine"),
        *("europe", "geocode"),
    }
)

COMMANDE_REFRESH = "python -m ingestion.cli refresh --months 180"


def _donnees_absentes(error: DonneesAbsentesError) -> int:
    logger.error(
        "Aucune donnée utilisable (%s). Lancez d'abord, une seule fois (une demi-heure"
        " environ) :\n    %s\npuis reposez la question.",
        error,
        COMMANDE_REFRESH,
    )
    return 1


# Fichier produit par une commande : annoncé après la réponse, même quand le journal est masqué
def _signaler(message: str) -> None:
    sys.stdout.flush()
    print(message, file=sys.stderr)


def _parse_instant(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def _window_from(args: argparse.Namespace) -> ExtractionWindow | None:
    if args.start or args.end:
        if not (args.start and args.end):
            raise SystemExit("--start et --end vont par paire")
        return ExtractionWindow(start=args.start, end=args.end)
    if args.hours:
        return ExtractionWindow.last_hours(args.hours)
    return None


def _parse_month(value: str) -> date:
    try:
        return datetime.strptime(value, "%Y-%m").date()
    except ValueError:
        raise argparse.ArgumentTypeError(f"mois invalide : {value!r} (AAAA-MM)") from None


# Nombre saisi à la française (« 1 500,5 ») ; `strict` refuse zéro
def _positif(nom: str, unite: str, *, strict: bool = True):
    def lire(value: str) -> float:
        try:
            nombre = float(value.replace(",", ".").replace(" ", ""))
        except ValueError:
            raise argparse.ArgumentTypeError(f"{nom} invalide : {value!r} ({unite})") from None
        if nombre < 0 or (strict and nombre == 0):
            raise argparse.ArgumentTypeError(f"{nom} : nombre positif attendu ({unite})")
        return nombre

    return lire


_parse_puissance = _positif("puissance", "MW", strict=False)
_parse_conso = _positif("consommation", "MWh/an")
_parse_euros = _positif("montant", "€")


def _parse_postes(value: str) -> int:
    nombre = _positif("postes", "nombre entier")(value)
    if not nombre.is_integer():
        raise argparse.ArgumentTypeError("postes : nombre entier attendu")
    return int(nombre)


def _parse_montee(value: str) -> list[tuple[int, float]]:
    try:
        return lire_montee(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from None


def _add_projet_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--puissance", type=_parse_puissance, help="puissance du projet en MW : qui raccorde"
    )
    parser.add_argument(
        "--montee",
        type=_parse_montee,
        help="montée en charge, MW par année (ex. 2027:5,2028:12) : remplace --puissance",
    )
    parser.add_argument(
        "--conso",
        type=_parse_conso,
        help="consommation annuelle en MWh (défaut : tranche des petites entreprises)",
    )
    parser.add_argument(
        "--ca", type=_parse_euros, help="chiffre d'affaires annuel en euros : part de la facture"
    )
    parser.add_argument(
        "--va",
        type=_parse_euros,
        help="valeur ajoutée annuelle en euros : électro-intensité fiscale",
    )
    parser.add_argument(
        "--surface",
        type=_positif("surface", "m²"),
        help="surface des locaux cherchés en m² : coût d'achat d'après les ventes DVF",
    )
    parser.add_argument(
        "--activite",
        choices=sorted(ACTIVITES),
        help="activité du projet : profil de charge, régime et tarif réduit d'accise",
    )
    parser.add_argument(
        "--courbe",
        help="export CSV de la courbe de charge Enedis : vraie consommation, pointe et carbone",
    )


# Absentes d'`essentiel`, qui ne donne ni la zone à 45 min ni les délais
def _add_implantation_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--postes",
        type=_parse_postes,
        help="postes à pourvoir : diplômés à 45 min rapportés à ce nombre (réseau requis)",
    )
    parser.add_argument(
        "--marge-mensuelle",
        type=_parse_euros,
        help="marge attendue du site par mois, en euros : coût d'un retard de mise en service",
    )


def _add_solaire_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--solaire-kwc",
        type=_positif("solaire", "kWc"),
        help="avec --courbe : puissance solaire envisagée, déduite de la courbe (réseau requis)",
    )


def _add_carte_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--sans-carte",
        action="store_true",
        help="ne place pas l'adresse (ou les adresses) sur la carte (data/reports/carte.html)",
    )


def _lire_courbe(chemin: str | None) -> Courbe | None:
    return None if chemin is None else lire_courbe(Path(chemin).read_bytes())


def _diagnostiquer(adresse: str, args: argparse.Namespace, settings: Settings) -> Diagnostic:
    courbe = _lire_courbe(args.courbe)
    diagnostic = lire_diagnostic(
        geocode(adresse, settings=settings),
        puissance_mw=args.puissance,
        conso_mwh=args.conso,
        ca_eur=args.ca,
        va_eur=args.va,
        surface_m2=args.surface,
        postes=getattr(args, "postes", None),
        marge_mensuelle_eur=getattr(args, "marge_mensuelle", None),
        activite=args.activite,
        courbe=courbe,
        montee=args.montee,
        settings=settings,
    )
    if args.solaire_kwc is None:
        return diagnostic
    return completer_solaire_courbe(diagnostic, courbe, args.solaire_kwc, settings=settings)


def _echec(error: Exception) -> int:
    match error:
        case DonneesAbsentesError():
            return _donnees_absentes(error)
        case AdresseIntrouvableError():
            logger.error(
                "adresse introuvable : %s. Preciser le numero, la rue et la commune"
                " (adresse en France uniquement).",
                error,
            )
        case AdresseAmbigueError():
            logger.error("adresse ambigue : %s. Preciser le code postal ou la commune.", error)
        case GeocodingError():
            logger.error("geocodage impossible : %s", error)
        case DiagnosticIndisponibleError():
            logger.error("donnees indisponibles : %s", error)
        case _:
            logger.error("courbe de charge illisible : %s", error)
    return 1


ECHECS_PREVUS = (GeocodingError, DiagnosticIndisponibleError, CourbeError, OSError)


# La carte montre le verdict de chaque adresse ; son échec ne fait pas échouer la commande
def _placer_sur_carte(diagnostics: list[Diagnostic], settings: Settings) -> None:
    import duckdb
    import httpx

    from ingestion.extract_odre import RetryableStatusError
    from reporting.carte import mettre_a_jour_carte, verdict_carte

    try:
        epingles = [(d.territoire, verdict_carte(d)) for d in diagnostics]
        path = mettre_a_jour_carte(
            settings=settings,
            territoire=epingles[0][0],
            verdict_adresse=epingles[0][1],
            autres=epingles[1:],
        )
    except (
        DiagnosticIndisponibleError,
        httpx.HTTPError,
        RetryableStatusError,
        duckdb.Error,
        OSError,
        ValueError,
    ) as error:
        logger.warning("carte non mise a jour : %s", error)
        return
    _signaler(f"Carte : {path}")


def _commande(argv: list[str] | None) -> str:
    arguments = sys.argv[1:] if argv is None else argv
    cites = [f'"{a}"' if not a or " " in a else a for a in arguments]
    return " ".join(["python -m ingestion.cli", *cites])


def _add_dataset_option(parser: argparse.ArgumentParser, default: str) -> None:
    parser.add_argument("--dataset", choices=sorted(SPECS), default=default, help="dataset ODRÉ")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="eco2mix",
        description=__doc__,
        # Sans cela, argparse recompacte les exemples de la docstring en un pavé
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--verbose", action="store_true", help="passe les logs en DEBUG")
    subparsers = parser.add_subparsers(dest="command", required=True)

    for name, help_text in (
        ("extract", "extrait une fenêtre vers un Parquet, sans charger"),
        ("ingest", "extrait puis charge dans le warehouse"),
    ):
        sub = subparsers.add_parser(name, help=help_text)
        sub.add_argument("--hours", type=int, help="profondeur de la fenêtre glissante")
        sub.add_argument("--start", type=_parse_instant, help="borne de début (UTC, incluse)")
        sub.add_argument("--end", type=_parse_instant, help="borne de fin (UTC, exclue)")
        sub.add_argument("--run-id", default="manual", help="suffixe du fichier Parquet produit")
        _add_dataset_option(sub, NATIONAL_TR.dataset_id)

    consolidate = subparsers.add_parser(
        "consolidate", help="relit les N derniers mois du dataset consolidé/définitif"
    )
    consolidate.add_argument("--months", type=int, help="profondeur en mois civils")
    consolidate.add_argument("--run-id", default="manual", help="suffixe du fichier Parquet")
    _add_dataset_option(consolidate, NATIONAL_CONS_DEF.dataset_id)

    refresh = subparsers.add_parser(
        "refresh", help="rafraîchit toutes les sources du diagnostic, puis lance dbt build"
    )
    refresh.add_argument(
        "--months", type=int, help="profondeur relue dans l'éCO2mix consolidé (180 : depuis 2012)"
    )

    subparsers.add_parser(
        "compacter", help="réécrit le warehouse sans ses lignes mortes (fait par refresh)"
    )

    load = subparsers.add_parser("load", help="charge un Parquet déjà extrait")
    load.add_argument("parquet_path", help="chemin du fichier Parquet")
    _add_dataset_option(load, NATIONAL_TR.dataset_id)

    freshness = subparsers.add_parser(
        "freshness", help="contrôle le retard de la donnée la plus récente"
    )
    _add_dataset_option(freshness, NATIONAL_TR.dataset_id)

    geocode_cmd = subparsers.add_parser(
        "geocode", help="résout une adresse en territoire administratif"
    )
    geocode_cmd.add_argument(
        "--adresse", required=True, help="adresse à résoudre, entre guillemets"
    )

    essentiel = subparsers.add_parser(
        "essentiel", help="prix moyen de l'électricité et verdict carbone d'une adresse"
    )
    essentiel.add_argument("--adresse", required=True, help="adresse, entre guillemets")
    _add_projet_options(essentiel)
    _add_solaire_option(essentiel)
    essentiel.add_argument(
        "--format", choices=["texte", "json"], default="texte", help="texte ou json"
    )
    _add_carte_option(essentiel)

    diagnose = subparsers.add_parser(
        "diagnose", help="diagnostic d'implantation électrique d'une adresse"
    )
    diagnose.add_argument("--adresse", required=True, help="adresse à diagnostiquer")
    _add_projet_options(diagnose)
    _add_implantation_options(diagnose)
    _add_solaire_option(diagnose)
    diagnose.add_argument(
        "--format",
        choices=["texte", "md", "pdf", "json"],
        default="texte",
        help="texte (terminal), rapport md ou pdf, ou json (sortie standard sans --output)",
    )
    diagnose.add_argument("--output", help="chemin du fichier (défaut : data/reports/)")
    diagnose.add_argument(
        "--sans-risques",
        action="store_true",
        help="ne consulte en ligne que l'urbanisme : ni Géorisques, ni l'eau, ni la BD TOPO",
    )
    diagnose.add_argument(
        "--sans-graphiques",
        action="store_true",
        help="Markdown uniquement : texte seul, sans images PNG",
    )
    _add_carte_option(diagnose)

    compare = subparsers.add_parser(
        "compare", help="compare plusieurs adresses côte à côte, sans classement"
    )
    compare.add_argument(
        "--adresse",
        action="append",
        required=True,
        help="adresse à comparer (répéter l'option : 2 à 6 adresses)",
    )
    _add_projet_options(compare)
    _add_implantation_options(compare)
    _add_solaire_option(compare)
    compare.add_argument(
        "--format",
        choices=["texte", "md", "csv", "json"],
        default="texte",
        help="tableau en texte (terminal), Markdown, CSV (tableur) ou JSON",
    )
    compare.add_argument("--output", help="fichier de sortie (défaut : sortie standard)")
    compare.add_argument(
        "--sans-risques",
        action="store_true",
        help="ne consulte en ligne que l'urbanisme : ni Géorisques, ni VigiEau",
    )
    _add_carte_option(compare)

    sites = subparsers.add_parser(
        "sites", help="friches et sites clés en main d'un département compatibles avec le projet"
    )
    sites.add_argument("--departement", required=True, help="code du département (ex. 59, 2A)")
    sites.add_argument(
        "--surface",
        type=_positif("surface", "m²"),
        help="surface minimale en m² (défaut : 1 ha)",
    )
    sites.add_argument(
        "--puissance", type=_parse_puissance, help="puissance du projet en MW : qui raccorde"
    )
    sites.add_argument("--format", choices=["texte", "csv", "json"], default="texte")
    sites.add_argument("--output", help="fichier de sortie (défaut : sortie standard)")

    carte = subparsers.add_parser("carte", help="carte 3D : décider et territoire")
    carte.add_argument("--adresse", help="adresse à épingler sur la carte, entre guillemets")
    carte.add_argument(
        "--puissance", type=_parse_puissance, help="puissance du projet en MW : qui raccorde"
    )
    carte.add_argument("--output", help="chemin du fichier (défaut : data/reports/carte.html)")
    carte.add_argument(
        "--sans-ouvrir", action="store_true", help="écrit la page sans ouvrir le navigateur"
    )
    carte.add_argument(
        "--reconstruire",
        action="store_true",
        help="refait toute la carte, même si ses données n'ont pas changé",
    )

    app = subparsers.add_parser(
        "app", help="application locale dans le navigateur : adresse, verdict, diagnostic, PDF"
    )
    app.add_argument("--port", type=int, default=8770, help="port local (défaut : 8770)")
    app.add_argument(
        "--sans-ouvrir", action="store_true", help="lance le serveur sans ouvrir le navigateur"
    )

    demo = subparsers.add_parser(
        "demo", help="démonstration sans refresh : essentiel et carte sur une base synthétique"
    )
    demo.add_argument(
        "--sans-ouvrir", action="store_true", help="écrit la carte sans ouvrir le navigateur"
    )

    vitrine = subparsers.add_parser(
        "vitrine", help="démo en ligne : dossier statique à publier, cinq adresses d'exemple"
    )
    vitrine.add_argument("--output", help="dossier écrit (défaut : data/vitrine)")
    vitrine.add_argument(
        "--brouillon",
        action="store_true",
        help="écrit un aperçu marqué « brouillon » même si une source ne répond pas",
    )

    europe = subparsers.add_parser(
        "europe",
        help="prix et carbone moyens d'un pays (UE, Royaume-Uni, Suisse) ; survie à 3 ans,"
        " diplômés et locaux à l'adresse dans onze pays",
    )
    europe.add_argument(
        "--adresse", required=True, help="adresse hors de France, entre guillemets (ex. Milano)"
    )
    europe.add_argument(
        "--conso",
        type=_parse_conso,
        help="consommation annuelle en MWh (défaut : tranche des petites entreprises)",
    )
    europe.add_argument(
        "--activite", choices=sorted(ACTIVITES), help="activité du projet : secteur de la survie"
    )

    coverage = subparsers.add_parser(
        "coverage", help="contrôle la complétude du dernier mois révolu"
    )
    _add_dataset_option(coverage, NATIONAL_CONS_DEF.dataset_id)

    tempo = subparsers.add_parser("tempo", help="charge le calendrier Tempo (API RTE)")
    tempo.add_argument("--month", type=_parse_month, help="mois AAAA-MM (veille du 1er comprise)")
    tempo.add_argument("--start", type=date.fromisoformat, help="premier jour (inclus)")
    tempo.add_argument("--end", type=date.fromisoformat, help="dernier jour (exclu)")
    tempo.add_argument("--run-id", default="manual", help="suffixe du fichier Parquet")
    ecowatt = subparsers.add_parser(
        "ecowatt", help="relève le signal Ecowatt du jour à J+3 (API RTE, sans historique)"
    )
    ecowatt.add_argument("--run-id", default="manual", help="suffixe du fichier Parquet")

    prix = subparsers.add_parser(
        "prix", help="charge les prix de l'electricite des entreprises (Eurostat)"
    )
    prix.add_argument("--run-id", default="manual", help="suffixe du fichier Parquet")

    report = subparsers.add_parser("report", help="génère le rapport d'un mois (PDF ou Markdown)")
    report.add_argument("--month", type=_parse_month, required=True, help="mois AAAA-MM")
    report.add_argument("--format", choices=["pdf", "md"], default="pdf", help="format du rapport")
    report.add_argument("--output", help="chemin du fichier (défaut : data/reports/)")
    report.add_argument(
        "--sans-graphiques",
        action="store_true",
        help="Markdown uniquement : texte et tableaux, sans images PNG",
    )
    # Aussi après la commande ; SUPPRESS pour ne pas écraser `--verbose` placé avant elle
    for sub in subparsers.choices.values():
        sub.add_argument(
            "--verbose",
            action="store_true",
            default=argparse.SUPPRESS,
            help="affiche le journal technique (DEBUG)",
        )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    for option in ("ca", "va"):
        if getattr(args, option, None) is not None and args.conso is None and not args.courbe:
            parser.error(
                f"--{option} demande --conso ou --courbe : le calcul part de la consommation"
                " annuelle"
            )
    if getattr(args, "solaire_kwc", None) is not None and not args.courbe:
        parser.error("--solaire-kwc demande --courbe : la production se compare heure par heure")
    puissance, conso = getattr(args, "puissance", None), getattr(args, "conso", None)
    if montee := getattr(args, "montee", None):
        if puissance is not None:
            parser.error("--montee remplace --puissance : n'en donner qu'un")
        puissance = max(mw for _, mw in montee)
    if message := incoherence_projet(puissance, conso):
        parser.error(message)
    # Sortie redirigée sous Windows : cp1252 ne connaît ni « → » ni « ≤ ». « replace » : sous
    # pytest, le même flux relit la sortie des processus enfants, écrite dans la page de la console
    for flux in (sys.stdout, sys.stderr):
        if hasattr(flux, "reconfigure"):
            flux.reconfigure(encoding="utf-8", errors="replace")
    if args.verbose:
        logging.basicConfig(
            level=logging.DEBUG, format="%(asctime)s %(levelname)-8s %(name)s %(message)s"
        )
    elif args.command in QUESTIONS:
        logging.basicConfig(level=logging.WARNING, format="%(message)s")
    else:
        logging.basicConfig(
            level=logging.INFO, format="%(asctime)s %(levelname)-8s %(name)s %(message)s"
        )
    settings = get_settings()
    spec = get_spec(args.dataset) if hasattr(args, "dataset") else None

    # PySpark et openpyxl ne servent qu'au chargement : une question n'attend pas leur import
    if args.command not in QUESTIONS:
        from ingestion import extract_rte, pipeline

    match args.command:
        case "extract":
            outcome = pipeline.extract_to_parquet(
                settings=settings, spec=spec, window=_window_from(args), run_id=args.run_id
            )
            logger.info("extraction terminee %s", outcome)
        case "ingest":
            outcome, result = pipeline.run_ingestion(
                settings=settings, spec=spec, window=_window_from(args), run_id=args.run_id
            )
            logger.info("ingestion terminee %s %s", outcome, result.as_dict())
        case "consolidate":
            outcome, result = pipeline.run_consolidation(
                settings=settings, spec=spec, months=args.months, run_id=args.run_id
            )
            logger.info("consolidation terminee %s %s", outcome, result.as_dict())
        case "refresh":
            from ingestion.refresh import run_refresh

            bilan = run_refresh(settings=settings, months=args.months)
            echecs = [etape for etape in bilan if not etape.reussie]
            logger.info(
                "refresh : %d etape(s) sur %d reussie(s)", len(bilan) - len(echecs), len(bilan)
            )
            if echecs:
                logger.error("refresh incomplet : %s", ", ".join(e.nom for e in echecs))
                return 1
        case "compacter":
            from ingestion.compactage import compacter

            compacter(Path(settings.duckdb_path))
        case "load":
            result = pipeline.load_to_warehouse(args.parquet_path, settings=settings, spec=spec)
            logger.info("chargement %s", result)
        case "freshness":
            try:
                pipeline.check_freshness(settings=settings, spec=spec)
            except pipeline.StaleDataError as error:
                logger.error("donnee obsolete : %s", error)
                return 1
        case "coverage":
            try:
                pipeline.check_month_coverage(settings=settings, spec=spec)
            except pipeline.IncompleteMonthError as error:
                logger.error("mois incomplet : %s", error)
                return 1
        case "geocode":
            try:
                territoire = geocode(args.adresse, settings=settings)
            except GeocodingError as error:
                return _echec(error)
            lignes = [
                f"adresse           : {territoire.adresse}",
                f"commune           : {territoire.commune} ({territoire.code_insee_commune})",
                f"departement       : {territoire.departement} ({territoire.code_departement})",
                f"region            : {territoire.region}"
                f" ({territoire.code_insee_region or 'code inconnu'})",
                f"coordonnees       : {territoire.latitude:.5f}, {territoire.longitude:.5f}",
                f"precision / score : {territoire.precision} / {territoire.score:.2f}",
            ]
            print("\n".join(lignes))
        case "essentiel":
            try:
                diagnostic = _diagnostiquer(args.adresse, args, settings)
            except ECHECS_PREVUS as error:
                return _echec(error)
            diagnostic = completer_essentiel(diagnostic, settings=settings)
            if args.format == "json":
                print(
                    json.dumps(
                        essentiel_en_dict(diagnostic), ensure_ascii=False, indent=2, default=str
                    )
                )
            else:
                print(formater_essentiel(diagnostic))
            if not args.sans_carte:
                _placer_sur_carte([diagnostic], settings)
        case "diagnose":
            try:
                diagnostic = _diagnostiquer(args.adresse, args, settings)
            except ECHECS_PREVUS as error:
                return _echec(error)
            completer = completer_essentiel if args.sans_risques else completer_en_ligne
            diagnostic = completer(diagnostic, settings=settings)
            if args.format == "texte":
                print(formater_diagnostic(diagnostic))
            elif args.format == "json" and not args.output:
                from reporting.implantation import en_json

                print(en_json(diagnostic))
            else:
                from reporting.implantation import generer_rapport_implantation

                path = generer_rapport_implantation(
                    diagnostic,
                    format=args.format,
                    settings=settings,
                    output=Path(args.output) if args.output else None,
                    graphiques=not args.sans_graphiques,
                    commande=_commande(argv),
                )
                _signaler(f"Rapport : {path}")
            if not args.sans_carte:
                _placer_sur_carte([diagnostic], settings)
        case "compare":
            from ingestion import comparaison

            if not comparaison.NB_ADRESSES_MIN <= len(args.adresse) <= comparaison.NB_ADRESSES_MAX:
                logger.error(
                    "comparer de %d a %d adresses (%d donnees)",
                    comparaison.NB_ADRESSES_MIN,
                    comparaison.NB_ADRESSES_MAX,
                    len(args.adresse),
                )
                return 1
            diagnostics = []
            for adresse in args.adresse:
                try:
                    diagnostic = _diagnostiquer(adresse, args, settings)
                except ECHECS_PREVUS as error:
                    logger.error("comparaison impossible pour %r", adresse)
                    return _echec(error)
                completer = completer_essentiel if args.sans_risques else completer_en_ligne
                diagnostics.append(completer(diagnostic, settings=settings))
            rendus = {
                "texte": comparaison.formater_comparaison,
                "md": comparaison.comparaison_en_markdown,
                "csv": comparaison.comparaison_en_csv,
                "json": comparaison.comparaison_en_json,
            }
            sortie = rendus[args.format](diagnostics)
            if args.output:
                chemin = Path(args.output)
                chemin.parent.mkdir(parents=True, exist_ok=True)
                # BOM pour le CSV : Excel le lit alors en UTF-8 sans casser les accents
                encodage = "utf-8-sig" if args.format == "csv" else "utf-8"
                chemin.write_text(sortie, encoding=encodage)
                _signaler(f"Comparaison : {chemin}")
            else:
                print(sortie)
            if not args.sans_carte:
                _placer_sur_carte(diagnostics, settings)
        case "sites":
            from ingestion import sites

            try:
                recherche = sites.chercher_sites(
                    settings.duckdb_path,
                    args.departement,
                    surface_m2=args.surface,
                    puissance_mw=args.puissance,
                )
            except DiagnosticIndisponibleError as error:
                return _echec(error)
            except ValueError as error:
                logger.error("%s", error)
                return 1
            rendus = {
                "texte": sites.formater_sites,
                "csv": sites.sites_en_csv,
                "json": sites.sites_en_json,
            }
            sortie = rendus[args.format](recherche)
            if args.output:
                chemin = Path(args.output)
                chemin.parent.mkdir(parents=True, exist_ok=True)
                encodage = "utf-8-sig" if args.format == "csv" else "utf-8"
                chemin.write_text(sortie, encoding=encodage)
                _signaler(f"Sites : {chemin}")
            else:
                print(sortie)
        case "carte":
            import webbrowser

            from reporting.carte import generer_carte, mettre_a_jour_carte, verdict_carte

            try:
                territoire = geocode(args.adresse, settings=settings) if args.adresse else None
                verdict_adresse = None
                if territoire is not None:
                    diagnostic = lire_diagnostic(
                        territoire, puissance_mw=args.puissance, settings=settings
                    )
                    verdict_adresse = verdict_carte(
                        completer_essentiel(diagnostic, settings=settings)
                    )
                path = (generer_carte if args.reconstruire else mettre_a_jour_carte)(
                    settings=settings,
                    territoire=territoire,
                    verdict_adresse=verdict_adresse,
                    output=Path(args.output) if args.output else None,
                )
            except ECHECS_PREVUS as error:
                return _echec(error)
            _signaler(f"Carte : {path}")
            if not args.sans_ouvrir:
                webbrowser.open(path.resolve().as_uri())
        case "app":
            import webbrowser

            from reporting.app import creer_serveur, url

            try:
                serveur = creer_serveur(settings, port=args.port)
            except OSError as error:
                logger.error("port %d indisponible : %s (choisir --port)", args.port, error)
                return 1
            _signaler(f"Application : {url(serveur)} (Ctrl+C pour l'arrêter)")
            if not args.sans_ouvrir:
                webbrowser.open(url(serveur))
            with serveur, contextlib.suppress(KeyboardInterrupt):
                serveur.serve_forever()
        case "demo":
            import webbrowser

            from ingestion import demo

            if not demo.base_a_jour(demo.settings_demo()):
                _signaler("Préparation de la base de démonstration (2 min environ)")
            try:
                settings_demo = demo.preparer_base()
                diagnostic = lire_diagnostic(demo.TERRITOIRE, **demo.PROJET, settings=settings_demo)
            except ECHECS_PREVUS as error:
                return _echec(error)
            # Hors ligne : la base est synthétique, un zonage réel n'y répondrait pas
            diagnostic = avec_risques_locaux(diagnostic, settings=settings_demo)
            print(demo.AVERTISSEMENT, end="\n\n")
            print(formater_essentiel(diagnostic))
            _placer_sur_carte([diagnostic], settings_demo)
            carte_demo = settings_demo.reports_dir / "carte.html"
            if carte_demo.exists() and not args.sans_ouvrir:
                webbrowser.open(carte_demo.resolve().as_uri())
        case "vitrine":
            from reporting.vitrine import construire, resumer

            _signaler("Cinq adresses à analyser, sources publiques comprises (2 min environ)")
            try:
                dossier, analyses = construire(
                    settings,
                    Path(args.output) if args.output else None,
                    brouillon=args.brouillon,
                )
            except ECHECS_PREVUS as error:
                return _echec(error)
            print(resumer(dossier, analyses))
        case "europe":
            from ingestion.europe import (
                formater_europe,
                lignes_locales,
                lire_pays,
                localiser,
            )

            try:
                localisation = localiser(args.adresse, settings=settings)
                pays, france = lire_pays(
                    localisation.code_pays, conso_mwh=args.conso, settings=settings
                )
                locales = lignes_locales(
                    localisation, pays, activite=args.activite, settings=settings
                )
            except AdresseIntrouvableError as error:
                logger.error("adresse introuvable : %s. Preciser la ville et le pays.", error)
                return 1
            except ECHECS_PREVUS as error:
                return _echec(error)
            print(formater_europe(localisation, pays, france, locales))
        case "tempo":
            if args.month:
                days = pipeline.tempo_days_for_month(args.month)
            elif args.start and args.end:
                days = extract_rte.DayRange(args.start, args.end)
            else:
                raise SystemExit("--month, ou --start et --end")
            try:
                outcome, result = pipeline.run_tempo_ingestion(
                    days, settings=settings, run_id=args.run_id
                )
            except extract_rte.RteCredentialsMissingError as error:
                logger.error("%s", error)
                return 1
            logger.info("tempo charge %s %s", outcome, result.as_dict())
        case "ecowatt":
            try:
                outcome, result = pipeline.run_ecowatt_ingestion(
                    settings=settings, run_id=args.run_id
                )
            except extract_rte.RteCredentialsMissingError as error:
                logger.error("%s", error)
                return 1
            logger.info("ecowatt charge %s %s", outcome, result.as_dict())
        case "prix":
            outcome, result = pipeline.run_prix_entreprises_ingestion(
                settings=settings, run_id=args.run_id
            )
            logger.info("prix entreprises charges %s %s", outcome, result.as_dict())
        case "report":
            from reporting.monthly import generate_monthly_report

            output = Path(args.output) if args.output else None
            path = generate_monthly_report(
                args.month,
                settings=settings,
                output=output,
                format=args.format,
                graphiques=not args.sans_graphiques,
            )
            logger.info("rapport ecrit %s", path)
    return 0


if __name__ == "__main__":  # pragma: no cover - point d'entrée
    sys.exit(main())

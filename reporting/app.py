from __future__ import annotations

import base64
import binascii
import json
import logging
import re
import time
from collections import deque
from dataclasses import dataclass, replace
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from typing import Any

from ingestion import comparaison
from ingestion.config import Settings, get_settings
from ingestion.courbe import Courbe, lire_courbe
from ingestion.diagnostic import (
    ACTIVITES,
    Diagnostic,
    DiagnosticIndisponibleError,
    DonneesAbsentesError,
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
from ingestion.geocode import AdresseAmbigueError, AdresseIntrouvableError, GeocodingError, geocode
from reporting import carte

logger = logging.getLogger(__name__)

# Boucle locale seulement : l'application ne s'expose jamais au réseau
HOTE = "127.0.0.1"
PORT = 8770
MARQUEUR_APP = "/*__APP__*/false"
# Deux adresses au plus dans l'application : la fiche les met côte à côte ; `compare` en ligne de
# commande en accepte jusqu'à six
NB_ADRESSES_APP = 2
COMMANDE_REFRESH = "python -m ingestion.cli refresh --months 180"
# Seuls les rapports de l'application se lisent par une adresse : jamais un autre fichier du poste
# Le nom téléchargé est le même pour tous ; le nom du dossier garde l'adresse, pour ne rien écraser
NOM_TELECHARGE = "ou-brancher-son-entreprise.pdf"
CHEMIN_RAPPORT = re.compile(rf"/rapports/(implantation_[\w-]+)/{re.escape(NOM_TELECHARGE)}")
TAILLE_MAX_TUILE = 8_000_000
# Le PDF et la comparaison reprennent l'analyse affichée : les sources à la demande peuvent prendre
# plus d'une minute, et une seconde lecture pourrait contredire l'écran
DUREE_ANALYSE_S = 3600
_analyses: deque[tuple[Projet, Settings, float, Diagnostic]] = deque(maxlen=4)


class ProjetInvalideError(ValueError):
    pass


@dataclass(frozen=True)
class Projet:
    adresse: str
    puissance_mw: float | None = None
    montee: list[tuple[int, float]] | None = None
    conso_mwh: float | None = None
    activite: str | None = None
    surface_m2: float | None = None
    ca_eur: float | None = None
    va_eur: float | None = None
    complet: bool = False
    courbe: Courbe | None = None
    courbe_nom: str | None = None
    solaire_kwc: float | None = None
    # Ordres de grandeur laissés tels que proposés : le rapport ne les dit pas saisis
    proposes: tuple[str, ...] = ()


CHAMPS_PROPOSES = ("puissance_mw", "conso_mwh", "surface_m2")


def _nombre(corps: dict[str, Any], cle: str, libelle: str) -> float | None:
    valeur = corps.get(cle)
    if valeur in (None, ""):
        return None
    try:
        nombre = float(str(valeur).replace(",", ".").replace(" ", ""))
    except ValueError:
        raise ProjetInvalideError(f"{libelle} : nombre attendu, pas {valeur!r}") from None
    if nombre <= 0:
        raise ProjetInvalideError(f"{libelle} : valeur positive attendue")
    return nombre


def lire_projet(corps: dict[str, Any]) -> Projet:
    adresse = str(corps.get("adresse") or "").strip()
    if not adresse:
        raise ProjetInvalideError("adresse manquante")
    activite = corps.get("activite") or None
    if activite is not None and activite not in ACTIVITES:
        raise ProjetInvalideError(f"activité inconnue : {activite}")
    # Le navigateur envoie le texte du fichier : seules les métadonnées peuvent y perdre un accent
    csv = corps.get("courbe_csv")
    try:
        courbe = lire_courbe(str(csv).encode("utf-8")) if csv else None
    except ValueError as error:
        raise ProjetInvalideError(f"courbe de charge illisible : {error}") from None
    try:
        texte = str(corps.get("montee") or "").strip()
        montee = lire_montee(texte) if texte else None
    except ValueError as error:
        raise ProjetInvalideError(str(error)) from None
    projet = Projet(
        adresse=adresse,
        montee=montee,
        puissance_mw=_nombre(corps, "puissance_mw", "puissance"),
        conso_mwh=_nombre(corps, "conso_mwh", "consommation"),
        activite=activite,
        surface_m2=_nombre(corps, "surface_m2", "surface"),
        ca_eur=_nombre(corps, "ca_eur", "chiffre d'affaires"),
        va_eur=_nombre(corps, "va_eur", "valeur ajoutée"),
        complet=bool(corps.get("complet")),
        courbe=courbe,
        courbe_nom=str(corps.get("courbe_nom") or "courbe.csv") if courbe else None,
        solaire_kwc=_nombre(corps, "solaire_kwc", "solaire"),
        proposes=tuple(c for c in CHAMPS_PROPOSES if c in (corps.get("proposes") or ())),
    )
    if projet.solaire_kwc is not None and courbe is None:
        raise ProjetInvalideError("le solaire se compare à la courbe de charge : la joindre")
    # Même règle que la ligne de commande : les parts se calculent sur la consommation
    if (projet.ca_eur or projet.va_eur) and projet.conso_mwh is None and courbe is None:
        raise ProjetInvalideError(
            "chiffre d'affaires et valeur ajoutée demandent la consommation annuelle"
            " ou la courbe de charge"
        )
    if montee and projet.puissance_mw is not None:
        raise ProjetInvalideError("la montée en charge remplace la puissance : n'en donner qu'une")
    pic = max(mw for _, mw in montee) if montee else projet.puissance_mw
    if message := incoherence_projet(pic, projet.conso_mwh):
        raise ProjetInvalideError(message)
    return projet


def lire_autres(corps: dict[str, Any]) -> list[str]:
    autres = corps.get("autres") or []
    if not isinstance(autres, list):
        raise ProjetInvalideError("autres adresses : liste attendue")
    autres = [a for a in (str(a).strip() for a in autres) if a]
    if len(autres) + 1 > NB_ADRESSES_APP:
        raise ProjetInvalideError(
            f"{NB_ADRESSES_APP} adresses au plus dans l'application ({len(autres) + 1} données) ;"
            " au-delà : python -m ingestion.cli compare"
        )
    return autres


def commande(projet: Projet, format: str) -> str:
    morceaux = ["python -m ingestion.cli diagnose", f'--adresse "{projet.adresse}"']
    for option, valeur in (
        ("--puissance", projet.puissance_mw),
        ("--conso", projet.conso_mwh),
        ("--activite", projet.activite),
        ("--surface", projet.surface_m2),
        ("--ca", projet.ca_eur),
        ("--va", projet.va_eur),
    ):
        if valeur is not None:
            texte = f"{valeur:g}" if isinstance(valeur, float) else valeur
            morceaux.append(f"{option} {texte}")
    if projet.montee:
        paliers = ",".join(f"{annee}:{mw:g}" for annee, mw in projet.montee)
        morceaux.append(f"--montee {paliers}")
    if projet.courbe_nom:
        morceaux.append(f'--courbe "{projet.courbe_nom}"')
    if projet.solaire_kwc is not None:
        morceaux.append(f"--solaire-kwc {projet.solaire_kwc:g}")
    if not projet.complet:
        morceaux.append("--sans-risques")
    morceaux.append(f"--format {format}")
    return " ".join(morceaux)


def analyse_recente(projet: Projet, settings: Settings) -> Diagnostic:
    for connu, reglages, instant, diagnostic in _analyses:
        if (
            connu == projet
            and reglages == settings
            and time.monotonic() - instant < DUREE_ANALYSE_S
        ):
            return diagnostic
    return diagnostiquer(projet, settings)


def diagnostiquer(projet: Projet, settings: Settings) -> Diagnostic:
    diagnostic = lire_diagnostic(
        geocode(projet.adresse, settings=settings),
        puissance_mw=projet.puissance_mw,
        conso_mwh=projet.conso_mwh,
        ca_eur=projet.ca_eur,
        va_eur=projet.va_eur,
        surface_m2=projet.surface_m2,
        activite=projet.activite,
        courbe=projet.courbe,
        montee=projet.montee,
        settings=settings,
    )
    diagnostic = replace(diagnostic, proposes=projet.proposes)
    if projet.solaire_kwc is not None:
        diagnostic = completer_solaire_courbe(
            diagnostic, projet.courbe, projet.solaire_kwc, settings=settings
        )
    completer = completer_en_ligne if projet.complet else completer_essentiel
    diagnostic = completer(diagnostic, settings=settings)
    _analyses.appendleft((projet, settings, time.monotonic(), diagnostic))
    return diagnostic


@dataclass(frozen=True)
class Reponse:
    statut: HTTPStatus
    type: str
    corps: bytes
    fichier: str | None = None


def _json(statut: HTTPStatus, valeur: Any) -> Reponse:
    corps = json.dumps(valeur, ensure_ascii=False, default=str).encode("utf-8")
    return Reponse(statut, "application/json; charset=utf-8", corps)


def _erreur(error: Exception) -> Reponse:
    match error:
        case ProjetInvalideError():
            return _json(HTTPStatus.BAD_REQUEST, {"erreur": str(error)})
        case AdresseAmbigueError():
            return _json(
                HTTPStatus.CONFLICT,
                {"erreur": "Adresse ambiguë : choisir la commune.", "candidats": error.candidats},
            )
        case AdresseIntrouvableError():
            return _json(
                HTTPStatus.NOT_FOUND,
                {"erreur": f"Adresse introuvable ({error}). Préciser la rue et la commune."},
            )
        case DonneesAbsentesError():
            return _json(
                HTTPStatus.SERVICE_UNAVAILABLE,
                {"erreur": f"{error}. Charger les données : {COMMANDE_REFRESH}"},
            )
        case _:
            return _json(HTTPStatus.SERVICE_UNAVAILABLE, {"erreur": str(error)})


ECHECS_PREVUS = (ProjetInvalideError, GeocodingError, DiagnosticIndisponibleError, OSError)


# L'épingle de la dernière analyse reste : la carte n'est refaite que si ses données ont changé
def page(settings: Settings) -> Reponse:
    chemin = carte.chemin(settings, None)
    if not carte.carte_a_jour(chemin, settings):
        ancienne = chemin.read_text(encoding="utf-8") if chemin.exists() else ""
        carte.generer_carte(settings=settings, output=chemin)
        refaite = carte.reprendre_adresse(ancienne, chemin.read_text(encoding="utf-8"))
        chemin.write_text(refaite, encoding="utf-8")
    html = chemin.read_text(encoding="utf-8").replace(MARQUEUR_APP, "true", 1)
    return Reponse(HTTPStatus.OK, "text/html; charset=utf-8", html.encode("utf-8"))


def analyser(corps: dict[str, Any], settings: Settings) -> Reponse:
    try:
        projet = lire_projet(corps)
        projets = [projet, *(replace(projet, adresse=a) for a in lire_autres(corps))]
        diagnostics = []
        for rang, p in enumerate(projets):
            try:
                diagnostics.append(diagnostiquer(p, settings))
            except AdresseAmbigueError as error:
                return _json(
                    HTTPStatus.CONFLICT,
                    {
                        "erreur": f"« {p.adresse} » est ambiguë : choisir la commune.",
                        "candidats": error.candidats,
                        "rang": rang,
                    },
                )
            except AdresseIntrouvableError as error:
                raise ProjetInvalideError(
                    f"« {p.adresse} » est introuvable ({error}). Préciser la rue et la commune."
                ) from None
        epingles = [(d.territoire, carte.verdict_carte(d)) for d in diagnostics]
        carte.mettre_a_jour_carte(
            settings=settings,
            territoire=epingles[0][0],
            verdict_adresse=epingles[0][1],
            autres=epingles[1:],
        )
    except ECHECS_PREVUS as error:
        return _erreur(error)
    formater = formater_diagnostic if projet.complet else formater_essentiel
    return _json(
        HTTPStatus.OK,
        {
            "adresses": [
                {
                    "adresse": d.territoire.adresse,
                    "saisie": p.adresse,
                    "texte": formater(d),
                    "essentiel": essentiel_en_dict(d),
                }
                for p, d in zip(projets, diagnostics, strict=True)
            ]
        },
    )


# La tuile 3D telle que la page l'affiche ; illisible ou absente, le rapport garde son dessin
def lire_tuile_3d(corps: dict[str, Any]) -> bytes | None:
    entete, _, donnees = str(corps.get("tuile_png") or "").partition(",")
    if entete != "data:image/png;base64" or len(donnees) > TAILLE_MAX_TUILE:
        return None
    from PIL import Image

    try:
        png = base64.b64decode(donnees, validate=True)
        with Image.open(BytesIO(png), formats=["PNG"]) as image:
            # Sans les marges transparentes du canevas, la tuile occupe toute sa place
            recadree = image.convert("RGBA")
            cadre = recadree.getchannel("A").getbbox()
            if cadre is None:
                return None
            recadree = recadree.crop(cadre)
            sortie = BytesIO()
            recadree.save(sortie, "PNG")
    except (binascii.Error, OSError, ValueError, SyntaxError) as error:
        logger.warning("tuile 3D illisible : %s", error)
        return None
    return sortie.getvalue()


def rapport(corps: dict[str, Any], settings: Settings) -> Reponse:
    from reporting.implantation import generer_rapport_implantation

    try:
        projet = lire_projet(corps)
        chemin = generer_rapport_implantation(
            analyse_recente(projet, settings),
            format="pdf",
            settings=settings,
            commande=commande(projet, "pdf"),
            tuile_3d=lire_tuile_3d(corps),
        )
    except ECHECS_PREVUS as error:
        return _erreur(error)
    return _json(
        HTTPStatus.OK,
        {"fichier": NOM_TELECHARGE, "url": f"/rapports/{chemin.stem}/{NOM_TELECHARGE}"},
    )


def lire_rapport(nom: str, settings: Settings) -> Reponse:
    fichier = settings.reports_dir / f"{nom}.pdf"
    if not fichier.is_file():
        return _json(HTTPStatus.NOT_FOUND, {"erreur": f"{nom} n'existe pas ou plus"})
    return Reponse(HTTPStatus.OK, "application/pdf", fichier.read_bytes(), fichier=NOM_TELECHARGE)


# Les diagnostics ne sont calculés qu'une fois : la page reçoit le tableau et son export
def comparer(corps: dict[str, Any], settings: Settings) -> Reponse:
    try:
        projet = lire_projet(corps)
        autres = lire_autres(corps)
        if not autres:
            raise ProjetInvalideError("comparer demande une seconde adresse")
        diagnostics = []
        for adresse in (projet.adresse, *autres):
            try:
                diagnostics.append(analyse_recente(replace(projet, adresse=adresse), settings))
            except AdresseAmbigueError as error:
                raise ProjetInvalideError(
                    f"« {adresse} » est ambiguë, préciser la commune :"
                    f" {' ; '.join(error.candidats)}"
                ) from None
            except AdresseIntrouvableError as error:
                raise ProjetInvalideError(f"« {adresse} » est introuvable ({error})") from None
    except ECHECS_PREVUS as error:
        return _erreur(error)
    return _json(
        HTTPStatus.OK,
        {
            "comparaison": json.loads(comparaison.comparaison_en_json(diagnostics)),
            "csv": comparaison.comparaison_en_csv(diagnostics),
        },
    )


ROUTES = {"/api/analyse": analyser, "/api/rapport": rapport, "/api/compare": comparer}


def traiter(methode: str, chemin: str, corps: bytes, settings: Settings) -> Reponse:
    if methode == "GET" and chemin in ("/", "/index.html"):
        return page(settings)
    if methode == "GET" and (rapport_demande := CHEMIN_RAPPORT.fullmatch(chemin)):
        return lire_rapport(rapport_demande[1], settings)
    if methode == "POST" and chemin in ROUTES:
        try:
            donnees = json.loads(corps or b"{}")
        except json.JSONDecodeError:
            return _json(HTTPStatus.BAD_REQUEST, {"erreur": "corps JSON illisible"})
        if not isinstance(donnees, dict):
            return _json(HTTPStatus.BAD_REQUEST, {"erreur": "objet JSON attendu"})
        return ROUTES[chemin](donnees, settings)
    return _json(HTTPStatus.NOT_FOUND, {"erreur": f"{methode} {chemin} inconnu"})


def creer_serveur(settings: Settings | None = None, *, port: int = PORT) -> ThreadingHTTPServer:
    settings = settings or get_settings()

    class Gestionnaire(BaseHTTPRequestHandler):
        def _repondre(self, methode: str) -> None:
            longueur = int(self.headers.get("Content-Length") or 0)
            corps = self.rfile.read(longueur) if longueur else b""
            reponse = traiter(methode, self.path.split("?", 1)[0], corps, settings)
            self.send_response(reponse.statut)
            self.send_header("Content-Type", reponse.type)
            self.send_header("Content-Length", str(len(reponse.corps)))
            self.send_header("Cache-Control", "no-store")
            if reponse.fichier:
                self.send_header("Content-Disposition", f'inline; filename="{reponse.fichier}"')
            self.end_headers()
            self.wfile.write(reponse.corps)

        def do_GET(self) -> None:
            self._repondre("GET")

        def do_POST(self) -> None:
            self._repondre("POST")

        def log_message(self, format: str, *args: Any) -> None:
            logger.debug("%s %s", self.address_string(), format % args)

    return ThreadingHTTPServer((HOTE, port), Gestionnaire)


def url(serveur: ThreadingHTTPServer) -> str:
    return f"http://{HOTE}:{serveur.server_address[1]}/"

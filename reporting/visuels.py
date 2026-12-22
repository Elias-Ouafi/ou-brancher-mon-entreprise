from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from datetime import date
from io import BytesIO

from PIL import Image
from reportlab.graphics.shapes import Circle, Drawing, Line, Polygon, PolyLine, Rect, String
from reportlab.lib import colors
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import Flowable

from reporting import charte
from reporting.carte import _nombre
from reporting.pdf import ACCENT, ALERTE, DISCRET, ENCRE, FILET, FOND, TEXTE, TEXTE_GRAS

# Visuels vectoriels du PDF : ce qu'un critère dit se lit sur un dessin avant de se lire en phrase
SOLEIL = colors.HexColor(charte.SOLEIL)
ROUGE = colors.HexColor("#A8321F")
BLANC = colors.HexColor(charte.PAPIER)
GRIS = colors.HexColor(charte.GRIS)
VOILE = colors.linearlyInterpolatedColor(colors.white, ALERTE, 0, 1, 0.2)


def _mot(
    dessin: Drawing,
    x: float,
    y: float,
    texte: str,
    *,
    taille: float = 7.5,
    teinte: colors.Color = DISCRET,
    gras: bool = False,
    ancre: str = "start",
) -> None:
    dessin.add(
        String(
            x,
            y,
            texte,
            fontName=TEXTE_GRAS if gras else TEXTE,
            fontSize=taille,
            fillColor=teinte,
            textAnchor=ancre,
        )
    )


def _repere(dessin: Drawing, x: float, y: float, texte: str) -> None:
    dessin.add(Polygon([x - 4, y + 7, x + 4, y + 7, x, y], fillColor=ENCRE, strokeColor=None))
    # Près d'un bord, le texte se décale pour rester dans le cadre
    demi = stringWidth(texte, TEXTE_GRAS, 8.5) / 2
    milieu = min(max(x, demi), dessin.width - demi)
    _mot(dessin, milieu, y + 10, texte, taille=8.5, teinte=ENCRE, gras=True, ancre="middle")


def _puissance(mw: float) -> str:
    return f"{_nombre(mw * 1000)} kVA" if mw < 1 else f"{_nombre(mw)} MW"


# Les domaines de tension du seed, à largeur égale : le projet s'y place selon sa puissance.
# Vert : distribution ; doré : Enedis ou RTE ; orange : RTE et ses délais
def echelle_raccordement(
    seuils: Sequence[tuple[str, float, float | None, str]],
    puissance_mw: float | None,
    largeur: float,
) -> Drawing:
    dessin = Drawing(largeur, 66)
    pas = largeur / len(seuils)
    for k, (domaine, mini, maxi, gestionnaire) in enumerate(seuils):
        teinte = ALERTE if gestionnaire == "RTE" else SOLEIL if "RTE" in gestionnaire else ACCENT
        x = k * pas
        dessin.add(Rect(x, 26, pas - 2, 18, fillColor=teinte, strokeColor=None, rx=3, ry=3))
        _mot(dessin, x + pas / 2 - 1, 32, domaine, teinte=BLANC, gras=True, ancre="middle")
        _mot(dessin, x + pas / 2 - 1, 14, gestionnaire, ancre="middle")
        if k:
            dessin.add(Line(x - 1, 11, x - 1, 24, strokeColor=FILET, strokeWidth=0.8))
            _mot(dessin, x - 1, 3, _puissance(mini), taille=7, ancre="middle")
        if puissance_mw is not None and mini <= puissance_mw < (maxi or math.inf):
            # Dans le dernier domaine, sans borne haute, le repère reste au quart
            part = 0.25 if maxi is None else (puissance_mw - mini) / (maxi - mini)
            _repere(dessin, x + part * (pas - 2), 46, _puissance(puissance_mw))
    return dessin


# Même lecture que la jauge de la carte : le seuil au milieu, vert en dessous, orange puis rouge
def jauge_carbone(valeur: float, seuil: float, maximum: float, largeur: float) -> Drawing:
    dessin = Drawing(largeur, 46)
    maximum = max(maximum, valeur, seuil * 2)
    pas = largeur / 60
    for k in range(60):
        part = k / 59
        teinte = (
            ACCENT if part < 0.5 else colors.linearlyInterpolatedColor(ALERTE, ROUGE, 0.5, 1, part)
        )
        dessin.add(Rect(k * pas, 14, pas + 0.5, 8, fillColor=teinte, strokeColor=None))
    position = (
        valeur / seuil * 0.5
        if valeur <= seuil
        else 0.5 + (valeur - seuil) / (maximum - seuil) * 0.5
    )
    _repere(dessin, position * largeur, 24, f"{_nombre(valeur, 1)} gCO₂e/kWh")
    dessin.add(Line(largeur / 2, 10, largeur / 2, 26, strokeColor=ENCRE, strokeWidth=0.8))
    _mot(dessin, 0, 2, "0")
    _mot(dessin, largeur / 2, 2, f"seuil {_nombre(seuil)}", ancre="middle")
    _mot(dessin, largeur, 2, _nombre(maximum), ancre="end")
    return dessin


def barre_parts(
    parts: Sequence[tuple[str, float, colors.Color]],
    largeur: float,
    montant_en_texte: Callable[[float], str],
) -> Drawing:
    dessin = Drawing(largeur, 22 + 11 * len(parts))
    total = sum(montant for _, montant, _ in parts) or 1.0
    haut = 11 * len(parts) + 6
    x = 0.0
    for rang, (libelle, montant, teinte) in enumerate(parts):
        longueur = montant / total * largeur
        dessin.add(Rect(x, haut, max(longueur - 1, 0.5), 14, fillColor=teinte, strokeColor=None))
        x += longueur
        y = haut - 12 - 11 * rang
        dessin.add(Rect(0, y, 7, 7, fillColor=teinte, strokeColor=None))
        _mot(dessin, 11, y + 0.5, libelle, teinte=ENCRE)
        _mot(
            dessin,
            largeur,
            y + 0.5,
            f"{montant_en_texte(montant)} · {_nombre(montant / total * 100)} %",
            teinte=ENCRE,
            gras=True,
            ancre="end",
        )
    return dessin


def barres(
    lignes: Sequence[tuple[str, float, str, colors.Color]], largeur: float, marge: float = 150
) -> Drawing:
    dessin = Drawing(largeur, 15 * len(lignes) + 2)
    maximum = max((valeur for _, valeur, _, _ in lignes), default=0) or 1.0
    piste = largeur - marge - 90
    for rang, (libelle, valeur, texte, teinte) in enumerate(lignes):
        y = 15 * (len(lignes) - 1 - rang) + 3
        _mot(dessin, 0, y + 1.5, libelle, teinte=ENCRE)
        dessin.add(Rect(marge, y, piste, 9, fillColor=FOND, strokeColor=None, rx=2, ry=2))
        longueur = max(valeur / maximum * piste, 2)
        dessin.add(Rect(marge, y, longueur, 9, fillColor=teinte, strokeColor=None, rx=2, ry=2))
        _mot(dessin, marge + piste + 6, y + 1.5, texte, teinte=ENCRE, gras=True)
    return dessin


# Premier quartile, médiane et troisième quartile d'un prix : la médiane seule cacherait l'écart
def fourchette(q1: float, mediane: float, q3: float, largeur: float, unite: str) -> Drawing:
    dessin = Drawing(largeur, 40)
    debut, fin = q1 * 0.6, q3 * 1.25
    x = lambda v: (v - debut) / (fin - debut) * largeur  # noqa: E731
    dessin.add(Line(0, 18, largeur, 18, strokeColor=FILET, strokeWidth=1))
    dessin.add(Rect(x(q1), 13, x(q3) - x(q1), 10, fillColor=SOLEIL, strokeColor=None, rx=3, ry=3))
    dessin.add(Circle(x(mediane), 18, 4.5, fillColor=ENCRE, strokeColor=BLANC, strokeWidth=1))
    _mot(dessin, x(mediane), 29, f"médiane {_nombre(mediane)} {unite}", taille=8.5, teinte=ENCRE,
         gras=True, ancre="middle")  # fmt: skip
    _mot(dessin, x(q1), 2, f"un quart sous {_nombre(q1)}", ancre="middle")
    _mot(dessin, x(q3), 2, f"un quart au-dessus de {_nombre(q3)}", ancre="middle")
    return dessin


# Carbone heure par heure (Corse et outre-mer) : les heures sous la moyenne en vert
def profil_carbone(profil: Sequence[tuple[int, float]], largeur: float) -> Drawing:
    dessin = Drawing(largeur, 58)
    maximum = max(g for _, g in profil)
    moyenne = sum(g for _, g in profil) / len(profil)
    pas = largeur / 24
    for heure, g in profil:
        teinte = ACCENT if g <= moyenne else ALERTE
        dessin.add(
            Rect(heure * pas + 1, 12, pas - 2, g / maximum * 38, fillColor=teinte, strokeColor=None)
        )
    for heure in (0, 6, 12, 18):
        _mot(dessin, heure * pas + 1, 2, f"{heure} h")
    plus_bas = min(profil, key=lambda p: p[1])
    _mot(dessin, largeur, 2, f"plus bas vers {plus_bas[0]} h : {_nombre(plus_bas[1])} g",
         teinte=ENCRE, gras=True, ancre="end")  # fmt: skip
    return dessin


# Territoires face à face : celui de l'adresse en vert, les autres en gris. `repere` : une valeur
# qui sépare deux situations (100 % : la région produit ce qu'elle consomme)
def barres_territoire(
    lignes: Sequence[tuple[str, float, bool]],
    largeur: float,
    unite: str,
    repere: tuple[float, str] | None = None,
) -> Drawing:
    pas, marge, valeurs = 10, 116, 36
    bas = 14 if repere else 2
    dessin = Drawing(largeur, pas * len(lignes) + bas)
    maximum = max((valeur for _, valeur, _ in lignes), default=0) or 1.0
    piste = largeur - marge - valeurs
    for rang, (libelle, valeur, ici) in enumerate(lignes):
        y = bas + pas * (len(lignes) - 1 - rang) + 2
        _mot(dessin, marge - 5, y + 1.5, libelle, taille=7, teinte=ENCRE if ici else DISCRET,
             gras=ici, ancre="end")  # fmt: skip
        longueur = max(valeur / maximum * piste, 1)
        dessin.add(
            Rect(marge, y, longueur, 7, fillColor=ACCENT if ici else GRIS, strokeColor=None,
                 rx=min(2, longueur / 2), ry=2)
        )  # fmt: skip
        _mot(dessin, largeur, y + 1.5, f"{_nombre(valeur)} {unite}".strip(), taille=7,
             teinte=ENCRE if ici else DISCRET, gras=ici, ancre="end")  # fmt: skip
    if repere:
        x = marge + repere[0] / maximum * piste
        dessin.add(
            Line(x, bas - 2, x, dessin.height, strokeColor=ENCRE, strokeWidth=0.7,
                 strokeDashArray=[2, 2])
        )  # fmt: skip
        _mot(dessin, x, 3, repere[1], taille=7, teinte=ENCRE, ancre="middle")
    return dessin


# Prix semestriels constatés, puis les scénarios : un éventail part de la moyenne des douze
# derniers mois, pas du dernier semestre seul
def courbe_prix(
    historique: Sequence[tuple[date, float]],
    scenarios: Sequence[tuple[int, float, float, float]],
    reference: float,
    largeur: float,
    note_scenarios: str,
) -> Drawing:
    hauteur, gauche, bas, haut = 134, 30, 16, 26
    dessin = Drawing(largeur, hauteur)
    an = lambda d: d.year + (d.month - 1) / 12  # noqa: E731
    debut, depart = an(historique[0][0]), an(historique[-1][0])
    fin = depart + max((h for h, *_ in scenarios), default=0)
    plafond = max([v for _, v in historique] + [h for *_, h in scenarios])
    pas = next((p for p in (0.01, 0.02, 0.05, 0.1, 0.2) if plafond / p <= 5), 0.5)
    sommet = math.ceil(plafond / pas) * pas
    droite = largeur - 34
    x = lambda t: gauche + (t - debut) / (fin - debut or 1) * (droite - gauche)  # noqa: E731
    y = lambda v: bas + v / sommet * (hauteur - bas - haut)  # noqa: E731

    for k in range(round(sommet / pas) + 1):
        dessin.add(Line(gauche, y(k * pas), droite, y(k * pas), strokeColor=FILET, strokeWidth=0.5))
        _mot(dessin, gauche - 5, y(k * pas) - 2.5, _nombre(k * pas, 2), taille=7, ancre="end")
    ecart = 4 if fin - debut > 12 else 2
    for annee in range(math.ceil(debut), math.floor(fin) + 1):
        if annee % ecart == 0:
            _mot(dessin, x(annee), 4, str(annee), taille=7, ancre="middle")

    if scenarios:
        temps = [x(depart)] + [x(depart + h) for h, *_ in scenarios]
        lignes = [[y(reference)] + [y(s[k]) for s in scenarios] for k in (1, 2, 3)]
        contour = list(zip(temps, lignes[0], strict=True))
        contour += list(zip(temps, lignes[2], strict=True))[::-1]
        dessin.add(Polygon([v for p in contour for v in p], fillColor=VOILE, strokeColor=None))
        centre = [v for p in zip(temps, lignes[1], strict=True) for v in p]
        dessin.add(PolyLine(centre, strokeColor=ALERTE, strokeWidth=1.4, strokeDashArray=[4, 2]))
        for k, nom in ((3, "haut"), (2, "central"), (1, "bas")):
            _mot(dessin, droite + 4, y(scenarios[-1][k]) - 2.5, nom, taille=7, teinte=ALERTE)
    trace = [v for d, prix in historique for v in (x(an(d)), y(prix))]
    dessin.add(PolyLine(trace, strokeColor=ENCRE, strokeWidth=1.6, strokeLineJoin=1))
    if scenarios:
        dessin.add(
            Circle(x(depart), y(reference), 3.2, fillColor=ALERTE, strokeColor=BLANC, strokeWidth=1)
        )
    jour, pic = max(historique, key=lambda p: p[1])
    dessin.add(Circle(x(an(jour)), y(pic), 2.6, fillColor=ENCRE, strokeColor=BLANC, strokeWidth=1))
    _mot(dessin, x(an(jour)) - 6, y(pic) + 1, f"plus haut : {_nombre(pic, 3)}", taille=7.5,
         teinte=ENCRE, gras=True, ancre="end")  # fmt: skip

    ligne = hauteur - 8
    dessin.add(Line(0, ligne + 2.5, 12, ligne + 2.5, strokeColor=ENCRE, strokeWidth=1.6))
    _mot(dessin, 16, ligne, "prix constaté, €/kWh HTVA (Eurostat)", teinte=ENCRE)
    if scenarios:
        dessin.add(Rect(178, ligne - 1, 12, 7, fillColor=VOILE, strokeColor=None))
        _mot(dessin, 194, ligne, note_scenarios, teinte=ENCRE)
    return dessin


# Vue aérienne en bandeau, à sa résolution d'origine : l'adresse au centre, l'échelle et le nord
class VueAerienne(Flowable):
    def __init__(self, jpeg: bytes, cote_m: int, largeur: float, hauteur: float) -> None:
        super().__init__()
        self.width, self.height = largeur, hauteur
        self.points_par_m = largeur / cote_m
        with Image.open(BytesIO(jpeg)) as image:
            bande = image.width * hauteur / largeur
            marge = max(0.0, (image.height - bande) / 2)
            recadree = image.convert("RGB").crop(
                (0, round(marge), image.width, max(round(marge) + 1, round(image.height - marge)))
            )
        sortie = BytesIO()
        recadree.save(sortie, "JPEG", quality=90)
        self.image = ImageReader(sortie)

    def draw(self) -> None:
        c = self.canv
        c.saveState()
        cadre = c.beginPath()
        cadre.roundRect(0, 0, self.width, self.height, 8)
        c.clipPath(cadre, stroke=0)
        c.drawImage(self.image, 0, 0, self.width, self.height)
        c.restoreState()

        c.saveState()
        x, y = self.width / 2, self.height / 2
        c.setStrokeColor(BLANC)
        c.setLineWidth(4)
        c.circle(x, y, 9, stroke=1, fill=0)
        c.setStrokeColor(ALERTE)
        c.setLineWidth(2)
        c.circle(x, y, 9, stroke=1, fill=0)
        c.setFillColor(ALERTE)
        c.circle(x, y, 1.8, stroke=0, fill=1)

        barre = 50 * self.points_par_m
        c.setFillColor(BLANC)
        c.roundRect(8, 8, barre + 36, 17, 4, stroke=0, fill=1)
        c.setFillColor(ENCRE)
        c.rect(15, 15, barre, 2.5, stroke=0, fill=1)
        c.setFont(TEXTE_GRAS, 7.5)
        c.drawString(20 + barre, 13.5, "50 m")
        nord = self.width - 20
        c.setFillColor(BLANC)
        c.circle(nord, self.height - 20, 12, stroke=0, fill=1)
        c.setFillColor(ENCRE)
        c.drawCentredString(nord, self.height - 28, "N")
        fleche = c.beginPath()
        fleche.moveTo(nord, self.height - 10)
        fleche.lineTo(nord - 4, self.height - 19)
        fleche.lineTo(nord + 4, self.height - 19)
        fleche.close()
        c.drawPath(fleche, stroke=0, fill=1)
        c.restoreState()

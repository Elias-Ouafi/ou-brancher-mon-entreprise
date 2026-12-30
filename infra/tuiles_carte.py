"""Tuiles de la carte, trois niveaux par type, assemblées des modèles de `modeliser_carte.py`.
Esprit : quartiers d'Anno, coques d'Anno 2205, jardins solarpunk, tuiles de Humankind."""

import math
from contextlib import contextmanager
from itertools import pairwise

from mathutils import Matrix

TAU = math.tau
# Hauteur du parvis au-dessus du bas du socle, et hauteur d'un gradin
SOL, GRADIN = 0.046, 0.075
COQUE = "#f3f4f0"
HERBE, PRE, PAVE, DALLE, QUAI = "#7da84d", "#8fb85a", "#e6e0d0", "#d3cdbd", "#b7bab4"
LUEUR, AMBRE = "*#35d3ee", "*#ff9d3a"
VERTS = ("#4f8a37", "#5f9a3c", "#3f7a35", "#7ba33d", "#8fae3f")
VIFS = ("#e06a3a", "#2f8fb8", "#f0b23c", "#4aa36a", "#f3f4f0", "#59727e")
# `bord` prend sur la carte la couleur du type, `socle` celle de l'avis : vert, rouge ou noir
BORD, SOCLE = "bord", "socle"


def alea(a, b=0.0):
    s = math.sin(a * 127.1 + b * 311.7) * 43758.5453
    return s - math.floor(s)


def dans_hexagone(x, z, r):
    return max(abs(x), abs(x * 0.5 + z * 0.866), abs(x * 0.5 - z * 0.866)) < r * 0.866


# Berge des trois niveaux de crue : une rivière endiguée, une plaine à demi prise, tout le parvis
RIVES = (0.17, -0.04, -0.47)
# Hauteur du terrain resté hors d'eau, et de l'eau au plus fort de la crue
TERRASSES, CRUES = (0.055, 0.06, 0.0), (0.035, 0.066, 0.135)


# Moitié d'hexagone de part et d'autre de la berge : l'eau devant, la terrasse derrière
def cote_rive(niveau, eau, r=0.466):
    z, loin = RIVES[niveau - 1], 0.5 if eau else -0.5
    return rogner([(-0.5, z), (0.5, z), (0.5, loin), (-0.5, loin)], r)


# Contour convexe ou non, rogné au parvis : rien ne dépasse du socle
def rogner(contour, r=0.466):
    for k in range(6):
        nx, nz = math.sin((k + 0.5) * TAU / 6), math.cos((k + 0.5) * TAU / 6)
        reste = []
        for a, b in pairwise([*contour, contour[0]] if contour else []):
            da, db = (r * 0.866 - p[0] * nx - p[1] * nz for p in (a, b))
            if da >= 0:
                reste.append(a)
            if (da >= 0) != (db >= 0):
                u = da / (da - db)
                reste.append((a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u))
        contour = reste
    return contour


# Courbe qui passe par tous les points (Catmull-Rom)
def courbe(points, n=6):
    p = [points[0], *points, points[-1]]
    sortie = []
    for k in range(1, len(p) - 2):
        for j in range(n):
            u = j / n
            sortie.append(
                tuple(
                    0.5
                    * (
                        2 * p[k][i]
                        + (p[k + 1][i] - p[k - 1][i]) * u
                        + (2 * p[k - 1][i] - 5 * p[k][i] + 4 * p[k + 1][i] - p[k + 2][i]) * u * u
                        + (3 * p[k][i] - p[k - 1][i] - 3 * p[k + 1][i] + p[k + 2][i]) * u**3
                    )
                    for i in (0, 1)
                )
            )
    return [*sortie, points[-1]]


def rangee(n, pas):
    return [(k - (n - 1) / 2) * pas for k in range(n)]


class Tuile:
    """Repère de la carte : y vers le haut, z vers le regard ; tout tient dans un rayon de 0,44."""

    def __init__(self, nom, niveau):
        self.nom, self.niv = f"{nom}_{niveau}", niveau
        # Sols peints : (teinte, contour, hauteur) ; eaux : une surface à part, animée par la carte
        self.sols, self.eaux = [], []
        # (modèle, matrice, accent), et par pièce mobile (mouvement, réglages, matrice, pièces)
        self.pieces, self.mobiles, self.pris = [], [], []
        self.ici, self.vers = Matrix.Identity(4), self.pieces
        self.brut("socle", Matrix.Identity(4), SOCLE)
        for k in range(1, niveau):
            self.brut("socle_gradin", Matrix.Translation((0, -k * GRADIN, 0)), SOCLE)
        for k in range(0, 6, 1 if niveau == 3 else 2) if niveau > 1 else ():
            a, s = k * TAU / 6, 1.5 if niveau == 3 else 1
            place = Matrix.Translation((0.445 * math.sin(a), SOL, 0.445 * math.cos(a)))
            self.brut("balise", place @ Matrix.Scale(s, 4), SOCLE)
        self.ici = Matrix.Translation((0, SOL, 0))

    def selon(self, *valeurs):
        return valeurs[self.niv - 1]

    def brut(self, nom, matrice, accent):
        self.vers.append((nom, matrice, accent))

    def pose(self, nom, x, z, s=1.0, ry=0.0, accent=COQUE, y=0.0, sy=None, sz=None, r=0.0):
        echelle = Matrix.Diagonal((s, s if sy is None else sy, s if sz is None else sz, 1))
        m = self.ici @ Matrix.Translation((x, y, z)) @ Matrix.Rotation(ry, 4, "Y") @ echelle
        self.brut(nom, m, accent)
        self.occupe(x, z, r)

    # Place prise au sol : les arbres et les buissons s'en écartent
    def occupe(self, x, z, r):
        if r and self.vers is self.pieces:
            p = self.ici @ Matrix.Translation((x, 0, z))
            self.pris.append((p.translation.x, p.translation.z, r))

    @contextmanager
    def repere(self, x=0.0, z=0.0, ry=0.0, s=1.0, y=0.0):
        avant = self.ici
        self.ici = avant @ Matrix.Translation((x, y, z)) @ Matrix.Rotation(ry, 4, "Y")
        self.ici = self.ici @ Matrix.Scale(s, 4)
        yield
        self.ici = avant

    # Pièce animée par la carte : `mouvement` y nomme une fonction du temps, `p` ses réglages
    @contextmanager
    def mobile(self, mouvement, p, x=0.0, y=0.0, z=0.0):
        avant, pieces = self.ici, []
        self.mobiles.append((mouvement, p, avant @ Matrix.Translation((x, y, z)), pieces))
        self.ici, self.vers = Matrix.Identity(4), pieces
        yield
        self.ici, self.vers = avant, self.pieces

    # --- Sols ---

    def fond(self, teinte):
        self.plat(
            teinte,
            [(math.sin(k * TAU / 6) * 0.466, math.cos(k * TAU / 6) * 0.466) for k in range(6)],
        )

    def plat(self, teinte, contour, y=0.0):
        contour = rogner(contour)
        if len(contour) > 2:
            self.sols.append((teinte, contour, y))

    def disque(self, teinte, x, z, r, y=0.002, ez=1.0, n=22):
        tour = [
            (x + math.sin(k * TAU / n) * r, z + math.cos(k * TAU / n) * r * ez) for k in range(n)
        ]
        self.plat(teinte, tour, y)

    # Aire dallée, hexagonale et tournée comme le socle
    def parvis(self, teinte, r, x=0.0, z=0.0):
        self.disque(teinte, x, z, r, n=6)

    def ruban(self, teinte, points, large, y=0.003):
        for k in range(len(points) - 1):
            (ax, az), (bx, bz) = points[k], points[k + 1]
            d = [
                points[max(0, k - 1)],
                points[k + 1],
                points[k],
                points[min(len(points) - 1, k + 2)],
            ]
            bords = []
            for (px, pz), (qx, qz), (cx, cz) in ((d[0], d[1], (ax, az)), (d[2], d[3], (bx, bz))):
                n = math.hypot(qx - px, qz - pz) or 1
                bords.append((cx, cz, (qz - pz) / n * large / 2, -(qx - px) / n * large / 2))
            (x0, z0, u0, v0), (x1, z1, u1, v1) = bords
            coins = [(x0 - u0, z0 - v0), (x0 + u0, z0 + v0), (x1 + u1, z1 + v1), (x1 - u1, z1 - v1)]
            self.plat(teinte, coins, y)

    def allee(self, points, large=0.03, teinte=PAVE):
        ligne = courbe(points, 5)
        self.ruban(teinte, ligne, large)
        self.pris += [(x, z, large / 2) for x, z in ligne]

    def route(self, points, large=0.046):
        ligne = points if len(points) == 2 else courbe(points, 6)
        self.ruban("#ece7da", ligne, large + 0.014, 0.004)
        self.ruban("#4d565c", ligne, large, 0.0055)
        self.ruban(LUEUR, ligne, 0.003, 0.007)
        for (ax, az), (bx, bz) in pairwise(ligne):
            n = max(1, round(math.hypot(bx - ax, bz - az) / 0.05))
            self.pris += [
                (ax + (bx - ax) * k / n, az + (bz - az) * k / n, large * 0.75) for k in range(n + 1)
            ]

    def champ(self, x, z, long, large, ry=0.0, teintes=("#d9c468", "#c9b04f"), rangs=5):
        c, s = math.cos(ry), math.sin(ry)
        for k in range(rangs):
            z0, z1 = ((k + e) / rangs * large - large / 2 for e in (0, 1))
            coins = [(-long / 2, z0), (long / 2, z0), (long / 2, z1), (-long / 2, z1)]
            tourne = [(x + a * c + b * s, z - a * s + b * c) for a, b in coins]
            self.plat(teintes[k % len(teintes)], tourne, 0.002)
        self.pris.append((x, z, min(long, large) / 2))

    def eau(self, points, genre="~lac", y=0.004):
        self.eaux.append((genre, rogner(points), y))

    def etang(self, x, z, r, genre="~bassin"):
        self.disque("#e4dfd0", x, z, r * 1.12, 0.003)
        n = 24
        self.eau(
            [(x + math.sin(k * TAU / n) * r, z + math.cos(k * TAU / n) * r) for k in range(n)],
            genre,
            0.005,
        )
        self.pris.append((x, z, r * 1.15))

    # --- Bâtiments : des modules étirés à la pose ---

    def halle(self, x, z, long, h, large, ry=0.0, accent=BORD, forme="voute"):
        n = max(2, round(long / 0.07))
        pas = long / n
        with self.repere(x, z, ry):
            for q in rangee(n, pas):
                self.pose("halle_mur", q, 0, pas, sy=h, sz=large)
                toit = large if forme == "voute" else 0.042
                self.pose("halle_" + forme, q, 0, pas, y=h, sy=toit, sz=large)
            for c in (-1, 1):
                a = 0 if c > 0 else math.pi
                self.pose("halle_pignon", c * long / 2, 0, large, a, accent, sy=h)
                if forme == "voute":
                    self.pose("halle_tympan", c * long / 2, 0, large, a, y=h)
        self.occupe(x, z, max(long, large) * 0.55)

    # Étages ovales qui s'affinent et tournent, un sur trois planté
    def tour(self, x, z, long, etages, large=None, ry=0.0):
        large, pas = large or long * 0.85, 0.027
        with self.repere(x, z, ry):
            for k in range(etages):
                e = 1 - 0.34 * (k / etages) ** 2
                nom = "etage_rez" if k == 0 else "etage_plante" if k % 3 == 1 else "etage"
                self.pose(nom, 0, 0, long * e, k * 0.09, y=k * pas, sy=pas, sz=large * e)
            self.pose("immeuble_toit", 0, 0, long, y=etages * pas, sz=large)
        self.occupe(x, z, long * 0.62)

    def immeuble(self, x, z, long, etages, large, pas=0.045):
        for k in range(etages):
            nom = "bureaux_etage" if k else "bureaux_rez"
            self.pose(nom, x, z, long, y=k * pas, sy=pas, sz=large)
        self.pose("bureaux_toit", x, z, long, y=etages * pas, sy=pas, sz=large)
        self.pris += [(x + q, z, large * 0.62) for q in rangee(3, long / 3)]

    def cheminee(self, x, z, h, d, fumee="#eef1f2", n=5):
        self.pose("cheminee", x, z, d, sy=h, r=d * 0.6)
        self.fumee(x, h * 1.02, z, d * 1.1, fumee, n)

    def fumee(self, x, y, z, s, teinte="#f4f7f8", n=5):
        for k in range(n):
            with self.mobile("fumee", [s, k, n], x, y, z):
                self.pose("volute", 0, 0, 1, 0, teinte)
                self.pose("volute", 0.34, 0.12, 0.6, 0, teinte, y=-0.1)
                self.pose("volute", -0.3, -0.16, 0.66, 0, teinte, y=-0.06)

    def cuve(self, x, z, d, h, accent=COQUE):
        self.pose("cuve_corps", x, z, d, x * 9, accent, sy=h, r=d * 0.6)
        self.pose("cuve_toit", x, z, d, x * 9, accent, y=h)

    def navette(self, z, x0, x1, duree, depart, accent, nom="camion", s=0.8):
        with self.mobile("navette", [x0, x1, duree, depart], 0, 0.006, z):
            self.pose(nom, 0, 0, s, 0, accent)

    def garees(self, x, z, n, ry=0.0):
        with self.repere(x, z, ry):
            for k, q in enumerate(rangee(n, 0.027)):
                self.pose("voiture", q, 0, 1, 0, VIFS[int(alea(k + x * 9, z * 7) * 6)])
        self.occupe(x, z, n * 0.014)

    def pile(self, x, z, nx, ny, nz, graine):
        for i in range(nx):
            for k in range(nz):
                for j in range(1 + int(alea(i + graine, k * 3 + graine) * ny)):
                    c = VIFS[int(alea(i * 7 + graine, j * 5 + k) * 6)]
                    self.pose("conteneur", x + i * 0.066, z + k * 0.031, 1, 0, c, y=j * 0.024)
        self.occupe(x + nx * 0.033, z + nz * 0.015, nx * 0.036)

    def foule(self, x, z, dx, dz, n):
        for k in range(n):
            u, v = alea(k, x * 31 + 7) - 0.5, alea(k, z * 17 + 8) - 0.5
            c = VIFS[int(alea(k, 9) * 6)]
            self.pose("passant", x + u * dx, z + v * dz, 1.3, k, c)

    def enseigne(self, nom, x, z):
        self.pose("enseigne_" + nom, x, z, self.selon(0.78, 0.84, 0.9), 0, BORD, r=0.06)

    # Hameau de maisons de bois au toit planté
    def hameau(self, *places, s=1.0):
        for x, z, ry in places:
            self.pose("ecolodge", x, z, s, ry, r=0.055 * s)

    # --- Végétation : partout où rien n'est posé ; aucun arbre devant le sujet, qu'il cacherait ---

    def verdure(self, n, rayon=0.43, conifere=False, buissons=None):
        faits = 0
        for k in range(n * 16):
            a, d = k * 2.39996, 0.46 * math.sqrt(alea(k * 1.3, n + 0.7))
            x, z = math.sin(a) * d, math.cos(a) * d
            libre = all(math.hypot(x - u, z - v) > r + 0.024 for u, v, r in self.pris)
            devant = z > 0.02 and abs(x) < 0.31
            if faits >= n or devant or not dans_hexagone(x, z, rayon) or not libre:
                continue
            faits += 1
            h = alea(x * 91, z * 57)
            nom = "conifere" if conifere or h > 0.86 else "feuillu"
            teinte = "#38703d" if nom == "conifere" else VERTS[int(h * 5.8) % 5]
            self.pose(nom, x, z, 0.095 * (0.6 + 0.5 * alea(k * 3.7, 3)), h * 6, teinte, r=0.012)
        for k in range(n if buissons is None else buissons):
            a = k * 1.7 + n
            d = 0.42 * math.sqrt(alea(k, n))
            x, z = math.sin(a) * d, math.cos(a) * d
            if dans_hexagone(x, z, 0.44) and all(
                math.hypot(x - u, z - v) > r + 0.012 for u, v, r in self.pris
            ):
                teinte = ("#6f9f3f", "#e58fb0", "#f0c94a", "#5d8f3a")[k % 4]
                self.pose("buisson", x, z, 0.75 + 0.6 * alea(k, 5), k, teinte)

    # Place gardée libre de toute végétation, pour que le sujet se voie
    def degage(self, x, z, long, large):
        n, m = max(2, round(long / 0.08)), max(2, round(large / 0.08))
        self.pris += [
            (x + u, z + v, 0.05)
            for u in rangee(n, long / (n - 1))
            for v in rangee(m, large / (m - 1))
        ]

    # Fil de `a` à `b`, points (x, y, z) dans le repère courant
    def fil(self, a, b):
        dx, dy, dz = (q - p for p, q in zip(a, b, strict=True))
        plat = math.hypot(dx, dz)
        m = self.ici @ Matrix.Translation(a) @ Matrix.Rotation(math.atan2(-dz, dx), 4, "Y")
        m = m @ Matrix.Rotation(math.atan2(dy, plat), 4, "Z")
        self.brut("cable", m @ Matrix.Diagonal((math.hypot(plat, dy), 1, 1, 1)), COQUE)

    # Pylônes alignés et leurs quatre fils : les bras se tournent en travers de la ligne
    def ligne(self, places, e):
        (x0, z0), (x1, z1) = places[0], places[-1]
        a = math.atan2(x1 - x0, z1 - z0)
        bras = [(s * u, y) for s in (-1, 1) for u, y in ((0.048, 0.1085), (0.062, 0.148))]
        attaches = [
            [(x + math.cos(a) * u * e, y * e, z - math.sin(a) * u * e) for u, y in bras]
            for x, z in places
        ]
        for x, z in places:
            self.pose("pylone", x, z, e, a, r=0.03)
        for ici, la in pairwise(attaches):
            for p, q in zip(ici, la, strict=True):
                self.fil(p, q)


# --- Production --------------------------------------------------------------------------------


def nucleaire(t):
    n = t.selon(1, 2, 4)
    t.fond(HERBE)
    t.parvis(DALLE, t.selon(0.28, 0.35, 0.42))
    e = t.selon(1.0, 0.92, 0.72)
    for x in rangee(n, t.selon(0, 0.27, 0.19)):
        t.pose("tour_refrigerante", x, -0.2, e, sy=t.selon(0.72, 0.9, 1.0), r=0.11 * e)
        t.fumee(x, 0.36 * t.selon(0.72, 0.9, 1.0), -0.2, 0.13 * e, n=6)
        t.pose("reacteur", x * 0.92, 0.02, t.selon(1.05, 1, 0.95), r=0.08)
    t.halle(0, 0.15, t.selon(0.22, 0.4, 0.6), 0.075, 0.1)
    t.route([(-0.36, 0.25), (0.36, 0.25)])
    t.navette(0.25, -0.3, 0.3, 16, 0.2, "#f0b23c", "voiture")
    t.pose("poste", -0.16, 0.31, 0.9, r=0.1)
    for x, z in ((0.1, 0.33), (0.24, 0.31), (0.36, 0.13))[: t.niv]:
        t.pose("pylone", x, z, 1.25, 0.4, r=0.03)
    t.verdure(20)


def hydraulique(t):
    h = t.selon(0.5, 0.75, 1.0)
    t.fond("#6f9a45")
    arc = [
        (0.385 * math.sin(a), 0.2 - 0.385 * math.cos(a))
        for a in [0.72 - k * 0.09 for k in range(17)]
    ]
    lac = [*arc, (-0.27, -0.3), (-0.06, -0.43), (0.06, -0.43), (0.27, -0.3)]
    t.eau(lac, "~lac", 0.21 * h)
    t.degage(0, -0.3, 0.6, 0.3)
    t.pose("barrage", 0, 0, 1, sy=h)
    # Une chute par niveau, chacune sous sa vanne et dans son écume
    chutes = t.selon((0,), (-0.18, 0.18), (-0.27, 0, 0.27))
    for i, a in enumerate(chutes):
        x, z = math.sin(a) * 0.356, 0.2 - math.cos(a) * 0.356
        t.pose("vanne", x, z, 1, -a, sy=h)
        t.pose("bloc", x, z, 0.062, -a, "~chute", sy=0.232 * h, sz=0.016)
        for k in range(3):
            avant = 0.021 + 0.014 * (k % 2)
            with t.mobile("ecume", [k + 3 * i], x + (k - 1) * 0.024, 0.008, z + avant):
                t.pose("volute", 0, 0, 0.042, 0, "#f1fafb", sy=0.03)
    for c in (-1, 1):
        for x, z, e, haut in (
            (0.325, -0.1, 0.19, 0.34),
            (0.3, -0.21, 0.15, 0.27),
            (0.33, 0.02, 0.17, 0.24),
            (0.25, 0.05, 0.13, 0.13),
            (0.35, 0.11, 0.12, 0.12),
        ):
            t.pose(
                "piton", c * x, z, e, x * 20 + c, y=-0.01, sy=haut * (0.45 + 0.55 * h), r=e * 0.42
            )
        for x, z, y in ((0.34, -0.16, 0.17), (0.32, -0.04, 0.18), (0.31, -0.24, 0.12)):
            t.pose("conifere", c * x, z, 0.1, x * 40, "#38703d", y=y * (0.45 + 0.55 * h))
    riviere = [(-0.09, -0.14), (0.1, -0.14), (0.07, 0.02), (0.11, 0.16), (0.04, 0.3), (0.06, 0.42)]
    riviere += [(-0.08, 0.43), (-0.1, 0.28), (-0.04, 0.15), (-0.1, 0.02)]
    t.eau([(x * t.selon(0.6, 0.95, 1.2), z) for x, z in riviere], "~riviere")
    t.pris += [(0.0, z / 20, 0.12) for z in range(-3, 9)]
    t.halle(0.19, 0.15, 0.15, 0.06, 0.08)
    t.hameau((0.2, 0.28, 0.4), (-0.27, 0.24, -0.3))
    if t.niv > 1:
        t.pose("poste", -0.2, 0.15, 0.8, 0.3, r=0.09)
        t.pose("pylone", -0.3, 0.12, 1.1, 0.4, r=0.03)
        t.halle(-0.17, 0.33, 0.12, 0.05, 0.07, 0.3)
    t.verdure(16, conifere=True)


def thermique(t):
    t.fond("#9a9484")
    t.parvis("#c3bdae", 0.42)
    t.pose("thermique", 0, 0, 1, sy=t.selon(0.7, 0.85, 1.0), r=0.16)
    h = t.selon(0.3, 0.42, 0.54)
    for x, z, e in ((0.13, -0.16, 1), (0.23, -0.14, 0.85), (0.3, -0.05, 0.7))[: t.niv]:
        t.cheminee(x, z, h * e, 0.065, "#a4a7a8")
    t.halle(0.13, 0.05, 0.3, 0.08, 0.12, forme="dent")
    for x, z, d in ((0.12, 0.23, 0.1), (0.23, 0.2, 0.09), (0.02, 0.25, 0.08))[: t.niv]:
        t.cuve(x, z, d, 0.07, "#e8843a" if x < 0.1 else COQUE)
    t.route([(-0.36, 0.145), (0.36, 0.145)])
    t.navette(0.145, -0.3, 0.3, 15, 0, "#e8843a")
    if t.niv > 1:
        t.navette(0.145, -0.3, 0.3, 15, 0.55, "#59727e")
        t.pose("pylone", 0.08, 0.34, 1.1, r=0.03)
    t.pose("poste", -0.07, 0.33, 0.8, r=0.09)
    t.verdure(14)


def eolien(t):
    t.fond(PRE)
    for x, z, ry, c in (
        (-0.22, 0.05, 0.4, ("#d9c468", "#c9b04f")),
        (0.17, -0.18, 0.5, ("#86a845", "#7a9c3e")),
        (0.12, 0.2, 0.3, ("#b7c86a", "#a9bb5c")),
        (-0.12, -0.25, 0.4, ("#a9814f", "#9a7443")),
    ):
        t.champ(x, z, 0.2, 0.16, ry, c, 7)
    mats = (
        (-0.12, 0.05, 0.58),
        (0.16, -0.2, 0.52),
        (-0.27, -0.13, 0.5),
        (0.27, 0.05, 0.48),
        (0.1, 0.22, 0.44),
    )
    for k, (x, z, h) in enumerate(mats[: t.selon(2, 3, 5)]):
        t.pose("eolienne", x, z, h / 0.5, r=0.03)
        with t.mobile("rotor", [1.6, k], x, h + 0.004, z + 0.028):
            t.pose("rotor", 0, 0, h / 0.5)
    t.allee([(-0.36, 0.2), (-0.1, 0.14), (0.05, 0.04), (0.36, -0.06)])
    t.hameau((0.02, 0.1, 0.3), (0.08, -0.02, -0.5))
    t.verdure(16)


def solaire(t):
    t.fond(PRE)
    r = t.selon(0.22, 0.31, 0.39)
    for i in range(-4, 5):
        for j in range(-3, 4):
            x, z = i * 0.088, j * 0.1
            if dans_hexagone(x, z, r) and not (x > 0.15 and z > 0.15):
                t.pose("panneau", x, z, r=0.045)
    t.pose("poste", 0.24, 0.24, 0.8, -0.3, r=0.08)
    t.pose("pylone", 0.1, 0.38, 0.95, r=0.03)
    t.verdure(16)


def bioenergies(t):
    t.fond(PRE)
    t.parvis(DALLE, 0.3, 0.12)
    t.champ(-0.26, -0.02, 0.2, 0.3, 0.2, rangs=9)
    for x, z, d in ((0.1, -0.14, 0.22), (0.27, 0.01, 0.17), (-0.1, -0.24, 0.16))[: t.niv]:
        t.pose("digesteur", x, z, d, x * 9, "#5fae55", sy=0.1 + d / 2, r=d * 0.6)
    t.halle(0.06, 0.13, 0.24, 0.07, 0.11, 0.1)
    t.pose("biomasse", 0, 0, 1, r=0.05)
    if t.niv > 1:
        t.cheminee(0.23, 0.16, t.selon(0, 0.26, 0.34), 0.04, "#d9dcdc", 4)
    t.cuve(0.34, -0.12, 0.05, 0.14, "#b9c0c2")
    t.route([(-0.34, 0.25), (0.34, 0.25)])
    t.navette(0.25, -0.26, 0.26, 13, 0, "#5fae55")
    t.hameau((-0.2, 0.34, 0.4))
    t.verdure(16)


def marine(t):
    t.eau(
        [(math.sin(k * TAU / 6) * 0.466, math.cos(k * TAU / 6) * 0.466) for k in range(6)],
        "~bassin",
        0.001,
    )
    t.pose("maree", 0, 0, 1, sy=t.selon(0.75, 0.9, 1.1), r=0.1)
    for k in range(-6, 6):
        t.pose("bloc", k * 0.064 + 0.03, 0.05, 0.034, 0, "~riviere", sy=0.012, sz=0.05)
    if t.niv > 1:
        with t.repere(0.14, -0.002, y=0.075 * t.selon(1, 0.9, 1.1)):
            t.halle(0, 0, 0.2, 0.045, 0.07)
    for x in (-0.36, 0.36):
        t.pose("rocher", x, 0.03, 0.09, x * 30, "#8b8271")
        t.pose("rocher", x * 0.95, -0.07, 0.08, x * 20, "#8b8271")
        t.pose("feuillu", x * 1.03, 0.0, 0.07, 0, VERTS[0], y=0.03)
    # Hydroliennes sur pieu : deux rotors à demi immergés, qui tournent avec le courant
    for x, z in t.selon(
        ((0, 0.23),), ((-0.17, 0.2), (0.17, 0.2)), ((0, 0.3), (-0.2, 0.17), (0.2, 0.17))
    ):
        t.pose("hydrolienne", x, z)
        for c in (-1, 1):
            with t.mobile("rotor", [0.9 * c, x * 9], x + c * 0.085, 0.062, z + 0.014):
                t.pose("rotor", 0, 0, 0.36)


def autre(t):
    t.fond(PRE)
    t.parvis(DALLE, 0.36)
    t.halle(0, 0, t.selon(0.22, 0.3, 0.38), 0.09, 0.17)
    t.cuve(-0.27, -0.1, 0.1, 0.09)
    for x in (0.25, 0.17, 0.09)[: t.niv]:
        t.cheminee(x, -0.17, t.selon(0.22, 0.3, 0.38), 0.045)
    # L'éclair devant l'usine dit une centrale, quelle qu'en soit l'énergie ; ni poste ni pylône,
    # qui diraient un raccordement
    t.pose("enseigne_reseau", -0.17, 0.17, t.selon(1.05, 1.15, 1.25), 0, BORD, r=0.1)
    t.verdure(18)


# --- Accès -------------------------------------------------------------------------------------


# Grue de quai et son conteneur : la boîte, la pince et le câble suivent le même cycle
def levage(t, x, z_mer, y_mer, z_quai, duree, depart, teinte, escale):
    for role in ("boite", "pince", "cable"):
        with t.mobile(
            "levage_" + role, [z_mer, y_mer, z_quai, duree, depart, int(escale)], x, 0, 0
        ):
            if role == "boite":
                t.pose("conteneur", 0, 0, 1, 0, teinte)
            elif role == "pince":
                t.pose("bloc", 0, 0, 0.05, 0, "#59646a", sy=0.007, sz=0.022)
                t.pose("bloc", 0, 0, 0.02, 0, AMBRE, y=0.006, sy=0.004)
            else:
                for c in (-0.014, 0.014):
                    t.pose("bloc", c, 0, 0.002, 0, "#59646a", sy=1)


def port(t):
    t.fond(QUAI)
    bassin = [(-0.392, 0.115), (0.392, 0.115), (0.392, 0.235), (0, 0.46), (-0.392, 0.235)]
    t.eau(bassin, "~bassin", 0.002)
    t.pose("bloc", 0, 0.108, 0.76, 0, "#6d6a62", sy=0.012, sz=0.014)
    t.pris += [(x / 20, 0.27, 0.16) for x in range(-8, 9)]
    s = t.selon(0.72, 1, 1)
    with t.mobile("navire", [], 0, 0.002, 0.19), t.repere(s=s):
        t.pose("porte_conteneurs", 0, 0)
        for i in range(5):
            for k in range(3):
                for j in range(1 + int(alea(i, k) * t.niv)):
                    c = VIFS[int(alea(i + j * 3, k + 5) * 6)]
                    ici = (-0.115 + i * 0.06, (k - 1) * 0.026)
                    t.pose("conteneur", *ici, 0.92, 0, c, y=0.048 + j * 0.022)
    for x, z, rx, rz, duree, dep, c in (
        (-0.12, 0.3, 0.13, 0.034, 17, 0, "#e06a3a"),
        (-0.02, 0.345, 0.07, 0.035, 11, 0.5, "#2f8fb8"),
    ):
        with t.mobile("ronde", [rx, rz, duree, dep], x, 0.002, z):
            t.pose("remorqueur", 0, 0, 1, 0, c)
    for k, x in enumerate(t.selon([0], [-0.15, 0.15], [-0.17, 0, 0.17])):
        t.pose("portique", x, 0.045, r=0.06)
        if t.niv > 1:
            levage(t, x, 0.19, 0.075, -0.035, 9 + k * 1.7, k * 0.37, VIFS[k], True)
    t.pile(-0.32, -0.12, 4, t.niv + 1, 2, 1)
    if t.niv > 1:
        t.pile(0.04, -0.12, 4, t.niv + 1, 2, 4)
    t.route([(-0.37, -0.17), (0.37, -0.17)])
    for k, c in enumerate(VIFS[: t.niv + 1]):
        t.navette(-0.17, -0.32, 0.32, 17, k * 0.27, c)
    t.halle(-0.14, -0.27, 0.2, 0.05, 0.09)
    if t.niv > 1:
        t.halle(0.12, -0.27, 0.2, 0.05, 0.09, forme="dent")
    t.pose("phare", 0.1, 0.38, t.selon(0.8, 1, 1.2))
    t.verdure(8)


def aeroport(t):
    t.fond(PRE)
    t.plat(DALLE, [(-0.5, -0.3), (0.5, -0.3), (0.5, 0.05), (-0.5, 0.05)], 0.002)
    t.degage(0, -0.1, 0.5, 0.16)
    piste = [(-0.38, 0.2), (0.38, 0.2)]
    t.ruban("#ece7da", piste, 0.092, 0.003)
    t.ruban("#44474c", piste, 0.078, 0.0045)
    for k in range(-5, 6):
        t.ruban("#f1efe6", [(k * 0.055 - 0.015, 0.2), (k * 0.055 + 0.015, 0.2)], 0.006, 0.006)
    t.pris += [(x / 20, 0.2, 0.07) for x in range(-8, 9)]
    for c in (-1, 1):
        t.ruban("#6a6f74", [(c * 0.24, 0.17), (c * 0.17, -0.02)], 0.026, 0.004)
    n = t.selon(1, 2, 4)
    for k in range(-n, n + 1):
        a = k * 0.13
        t.pose("aerogare", math.sin(a) * 0.5, 0.22 - math.cos(a) * 0.5, 1, -a, r=0.05)
    for x, ry, c in ((0, -1.57, "#b23a2e"), (-0.17, -1.2, "#2f6fa8"), (0.17, -1.9, "#3b7f4a"))[
        : t.niv
    ]:
        t.pose("avion", x, -0.09, 1, ry, c, r=0.07)
    with t.mobile("decollage", [], 0, 0.006, 0.2):
        t.pose("avion", 0, 0, 1.1, 0, "#f0b23c")
    t.pose("tour_controle", 0.3, -0.14, t.selon(0.75, 1, 1.25), r=0.04)
    t.halle(-0.31, -0.08, 0.13, 0.05, 0.09, 1.57)
    t.garees(-0.02, -0.38, t.selon(4, 7, 9))
    t.verdure(16)


def rail(t):
    t.fond("#b0a793")
    t.plat(HERBE, [(-0.5, 0.31), (0.5, 0.31), (0.5, 0.5), (-0.5, 0.5)], 0.002)
    voies = (-0.1, -0.04, 0.02, 0.08)[: t.selon(2, 3, 4)]
    for z in voies:
        t.pose("voie", 0, z)
    t.pris += [(x / 20, -0.01, 0.13) for x in range(-8, 9)]

    def wagon(x, z, plein=True):
        t.pose("wagon", x, z)
        for d in (-0.031, 0.031) if plein else ():
            t.pose("conteneur", x + d, z, 0.95, 0, VIFS[int(alea(x * 9 + d, z * 9) * 6)], y=0.024)

    trains = (
        (-0.1, 34, 0, 0.055, 0.24, -0.135, "#e06a3a"),
        (0.02, 41, 0.3, 0.06, -0.23, 0.135, "#2f8fb8"),
    )
    for z, duree, dep, course, tete, pas, c in trains if t.niv > 1 else trains[:1]:
        with t.mobile("convoi", [course, duree, dep], 0, 0.004, z):
            t.pose("motrice", tete, 0, 1, 0, c)
            for k in range(3):
                wagon(tete + (k + 1) * pas, 0)
    if t.niv > 2:
        for x in (0.25, 0.11, -0.2):
            wagon(x, 0.08, x < 0.2)
    for k, x in enumerate((-0.13, 0.13) if t.niv > 1 else (0,)):
        t.pose("portique_rail", x, 0.035, 1, r=0.05)
        levage(t, x, -0.1 if k else -0.04, 0.055, 0.19, 11 + k * 2, k * 0.45, VIFS[k + 1], False)
    t.pile(-0.29, 0.15, 3, t.niv + 1, 2, 2)
    if t.niv > 1:
        t.pile(0.18, 0.15, 3, t.niv + 1, 2, 9)
    t.route([(-0.34, 0.27), (0.34, 0.27)])
    for k, c in enumerate(VIFS[: t.niv]):
        t.navette(0.27, -0.27, 0.27, 14, k * 0.31, c)
    t.halle(-0.1, -0.24, t.selon(0.18, 0.26, 0.32), 0.06, 0.1, forme="dent")
    t.verdure(14)


def autoroute(t):
    t.fond(PRE)
    for z in (-0.1, 0) if t.niv > 1 else (0,):
        t.route([(-0.39, z), (0.39, z)], 0.07)
        for k in range(t.niv + 1):
            nom, c = ("camion", "voiture")[k % 2], VIFS[k + int(z < 0)]
            t.navette(z, -0.34, 0.34, 8 + k + z * 9, k * 0.29 - z * 4, c, nom)
    t.route([(-0.3, 0.0), (-0.2, 0.12), (-0.06, 0.24), (0.34, 0.24)], 0.05)
    if t.niv > 1:
        t.pose("autoroute", 0, 0, r=0.1)
    t.pose("panneau_route", -0.3 if t.niv > 1 else 0.2, 0.09, 1.1, r=0.03)
    t.hameau((0.19, 0.34, 0.3), (0.05, 0.34, -0.2))
    if t.niv > 2:
        for x in rangee(3, 0.07):
            t.pose("borne", -0.24 + x, 0.3, 0.6, 0, "#3b7f4a", r=0.02)
        t.halle(-0.05, -0.25, 0.2, 0.05, 0.09)
    t.verdure(18)


# --- Territoire --------------------------------------------------------------------------------


# Une faculté classique au fond de son jardin clos : le bâtiment domine, le jardin s'étoffe
def formation(t):
    t.fond(HERBE)
    s, z = t.selon(0.85, 1.02, 1.2), t.selon(-0.05, -0.06, -0.08)
    t.pose("faculte", 0, z, s, r=0.3)
    seuil = z + 0.19 * s
    t.plat(
        PAVE, [(-0.36, seuil), (0.36, seuil), (0.36, seuil + 0.05), (-0.36, seuil + 0.05)], 0.002
    )
    t.ruban(PAVE, [(0, seuil), (0, 0.45)], 0.09, 0.003)
    if t.niv > 1:
        t.disque(PAVE, 0, 0.32, 0.09, 0.004, n=6)
        t.etang(0, 0.32, 0.05)
        t.pose("vase", 0, 0.32, 0.055)
    # Haie le long du socle, ouverte devant l'allée
    for k in range(6):
        a = (k + 0.5) * TAU / 6
        for c in (-1, 1):
            if (k, c) in ((0, -1), (5, 1)):
                long, u = 0.15, 0.075
            else:
                long, u = 0.205, 0.1025
            x = math.sin(a) * 0.372 + math.cos(a) * u * c
            t.pose("haie", x, math.cos(a) * 0.372 - math.sin(a) * u * c, long, a, sy=0.026, sz=0.02)
    for c in (-1, 1):
        for x, zz, h in ((0.33, 0.06, 0.1), (0.2, 0.245, 0.085), (0.3, 0.2, 0.09))[: t.niv]:
            t.pose("if_cone", c * x, zz, h)
        t.pose("vase", c * 0.065, 0.39, 0.055)
        t.pose("vase", c * 0.15 * s, seuil + 0.025, 0.06)
        t.pose("if_boule", c * 0.11, seuil + 0.075, 0.06)
        if t.niv > 1:
            t.pose("if_cone", c * 0.345, -0.05, 0.1)
            t.pose("if_boule", c * 0.12, 0.35, 0.05)
        if t.niv > 2:
            t.pose("if_cone", c * 0.34, -0.15, 0.1)
            t.pose("if_boule", c * 0.255, 0.235, 0.055)
    t.pose("toque", -0.17, 0.28, t.selon(0.3, 0.32, 0.34), 0.3)
    t.foule(0.0, seuil + 0.05, 0.3, 0.05, 6 * t.niv)


# Lots nus et viabilisés, puis halle en place, puis site complet ; toujours le drapeau doré
def site(t):
    t.fond(HERBE)
    lots = [(0.02, 0.28), (0.24, 0.2)]
    t.route([(-0.37, 0.1), (0.1, 0.1), (0.38, 0.06)])
    t.navette(0.1, -0.32, 0.02, 14, 0, "#4aa36a")
    if t.niv > 1:
        t.parvis(DALLE, 0.27, -0.09, -0.07)
        t.degage(-0.08, 0.02, 0.4, 0.1)
        t.halle(-0.1, -0.11, t.selon(0, 0.3, 0.42), 0.1, 0.19)
        for x in (-0.22, -0.1, 0.02):
            t.pose("camion", x, 0.04, 1, 0, VIFS[int(x * 10) % 6])
    else:
        lots += [(-0.24, -0.13), (-0.06, -0.13), (-0.24, 0.0), (-0.06, 0.0), (0.12, -0.17)]
    for x, z in lots:
        t.pose("lot", x, z, 1.1, r=0.1)
    if t.niv > 2:
        t.immeuble(0.25, -0.14, 0.13, 4, 0.11)
        t.garees(-0.25, 0.18, 7)
    t.pose("poste", -0.19, 0.29, 0.8, r=0.09)
    t.pose("drapeau", 0.15, -0.02, t.selon(1.2, 1.35, 1.5), 0, "#f1b32a", r=0.05)
    t.verdure(12)


# La nature reprend l'usine : plus la friche est grande, plus elle aligne de ruines
def friches(t):
    t.fond("#9a8f5e")
    t.parvis("#b3a27c", t.selon(0.28, 0.35, 0.42))
    if t.niv < 3:
        t.pose("friche", 0.02, 0, t.selon(0.75, 1.05), r=t.selon(0.24, 0.32))
    else:
        t.pose("friche", -0.03, -0.14, 0.95, r=0.26)
        t.pose("friche", 0.05, 0.2, 0.78, 0.2, r=0.22)
        t.pose("friche", -0.29, 0.12, 0.42, 1.2, r=0.1)
    t.verdure(t.selon(20, 14, 10), buissons=26)


# Entrepôts et ateliers alignés le long d'une rue de desserte, le panneau à l'entrée
def zones(t):
    t.fond(PRE)
    t.parvis(DALLE, 0.41)
    t.route([(-0.38, 0.03), (0.38, 0.03)])
    t.navette(0.03, -0.32, 0.32, 16, 0.1, "#e06a3a")
    t.halle(-0.19, -0.14, 0.24, 0.07, 0.14, accent="#e06a3a")
    t.halle(0.15, -0.14, 0.26, 0.06, 0.13, forme="dent", accent="#2f8fb8")
    for x, c in ((-0.24, "#b23a2e"), (-0.15, "#2f8fb8"), (0.14, "#f0b23c")):
        t.pose("camion", x, -0.035, 1, 0, c)
    t.garees(0.13, 0.115, 6)
    t.degage(0, 0.1, 0.5, 0.1)
    if t.niv > 1:
        t.navette(0.03, -0.32, 0.32, 16, 0.6, "#2f8fb8")
        t.halle(0.17, 0.21, 0.24, 0.07, 0.12, accent="#4aa36a")
        t.pile(-0.05, 0.16, 2, 2, 2, 3)
    if t.niv > 2:
        t.halle(-0.05, -0.31, 0.3, 0.07, 0.11, accent="#f0b23c")
        t.immeuble(0.06, 0.33, 0.12, 4, 0.09)
        t.cheminee(0.32, -0.13, 0.24, 0.035)
    t.enseigne("zone", -0.24, 0.17)
    t.verdure(14)


# Bacs, puis sphères de gaz et colonnes, puis torchère
def seveso(t):
    t.fond("#a39d8f")
    t.parvis("#b9b3a5", 0.42)
    if t.niv > 1:
        t.pose("seveso", 0, 0, r=0.2)
    else:
        t.cuve(-0.12, 0.0, 0.2, 0.1)
        t.cuve(-0.2, -0.2, 0.14, 0.09, "#cdbb9a")
        t.pose("cheminee", 0.05, -0.2, 0.04, sy=0.24, r=0.03)
    for x, z, d in ((0.17, 0.12, 0.15), (0.1, 0.27, 0.12), (0.29, 0.2, 0.1), (-0.27, -0.16, 0.13))[
        : t.niv + 1
    ]:
        t.cuve(x, z, d, 0.075, "#cdbb9a" if x < 0 else COQUE)
    if t.niv > 2:
        t.pose("cheminee", 0.27, -0.12, 0.035, sy=0.42, r=0.03)
        with t.mobile("flamme", [], 0.27, 0.42, -0.12):
            t.pose("flamme", 0, 0, 1.2)
    t.enseigne("danger", -0.28, 0.2)
    t.degage(0, 0.05, 0.6, 0.45)
    t.verdure(9, buissons=6)


# --- Critères de l'adresse ---------------------------------------------------------------------


# La ligne arrive au poste, le poste alimente le bâtiment ; les lignes gagnent en hauteur
def reseau(t):
    t.fond(HERBE)
    t.parvis(DALLE, t.selon(0.24, 0.32, 0.38))
    e = t.selon(1.5, 2.0, 2.3)
    pylones = ((0.0, -0.15), (-0.35, -0.11), (0.35, -0.11))
    t.ligne([pylones[1], pylones[0], pylones[2]], e)
    if t.niv > 2:
        t.ligne([(-0.17, -0.32), (0.17, -0.32)], 1.5)
    postes = ((0.02, 0.04), (-0.21, 0.02), (0.25, 0.04))[: t.niv]
    for x, z in postes:
        t.pose("poste", x, z, 1.1, r=0.13)
    # Descentes de la ligne vers chaque poste, puis départ vers le bâtiment
    for (x, z), (px, pz) in zip(postes, pylones, strict=False):
        for c in (-1, 0, 1):
            t.fil((px + c * 0.012, 0.108 * e, pz + 0.048 * e), (x + c * 0.068, 0.086, z - 0.04))
    t.halle(0.2, 0.22, 0.2, 0.075, 0.13, accent="#e8a33a")
    # La fiche géante entre dans la prise du bâtiment : un raccordement, pas une centrale
    e = t.selon(1.0, 1.12, 1.24)
    t.pose("prise", 0.1, 0.24, e, r=0.1)
    x = 0.1 - 0.235 * e
    t.pris.append((x, 0.24, 0.05))
    with t.repere(postes[0][0], postes[0][1]):
        t.fil((-0.068, 0.086, 0.0), (x - postes[0][0], 0.02, 0.24 - postes[0][1]))
    t.degage(0.03, 0.2, 0.5, 0.2)
    t.verdure(13)


# La crue monte sur la tuile : contenue par la digue, puis dans la plaine, puis par-dessus maisons
# et usine. L'eau est un volume transparent, qui laisse voir ce qu'elle engloutit
def risques(t):
    t.fond(HERBE)
    bord, haut = RIVES[t.niv - 1], TERRASSES[t.niv - 1]
    if haut:
        t.pose(f"terrasse_{t.niv}", 0, 0)
    # Lit de la rivière, toujours en eau
    lit = max(0.29, bord + 0.02)
    t.plat(
        "#d8c79a", rogner([(-0.5, lit - 0.03), (0.5, lit - 0.03), (0.5, 0.5), (-0.5, 0.5)]), 0.002
    )
    t.eau([(-0.5, lit), (0.5, lit), (0.5, 0.5), (-0.5, 0.5)], "~riviere", 0.004)
    # Digue de pierre au premier niveau
    for x in rangee(9, 0.088) if t.niv == 1 else ():
        t.pose("bloc", x, bord, 0.086, 0, "#c9c3b2", sy=0.075, sz=0.022)

    def au_sec(z):
        return haut if z < bord else 0

    for x, z, ry in (
        (-0.27, -0.2, 0.3),
        (-0.1, -0.3, -0.2),
        (-0.3, 0.0, 0.1),
        (-0.08, 0.09, -0.3),
        (0.13, 0.08, 0.2),
        (0.31, 0.06, -0.4),
    ):
        t.pose("maison", x, z, 1.5, ry, y=au_sec(z), r=0.075)
    # Usine : sa cheminée dépasse encore quand son toit est sous l'eau
    x, z = 0.17, -0.14
    with t.repere(y=au_sec(z)):
        t.halle(x, z, 0.24, 0.055, 0.11, forme="dent", accent="#e06a3a")
        t.pose("cheminee", x + 0.15, z - 0.02, 0.04, sy=0.22, r=0.03)
    with t.mobile("crue", [CRUES[t.niv - 1]]):
        t.pose(f"crue_{t.niv}", 0, 0, 1, 0, "~crue")
    if t.niv == 3:
        t.verdure(8, buissons=0)
        return
    # Les arbres restent au sec, sur la terrasse
    for x, z, s in ((-0.2, -0.08, 1), (0.02, -0.16, 0.9), (0.06, -0.36, 1.1), (0.22, -0.3, 0.9)):
        t.pose("feuillu", x, z, 0.1 * s, x * 40, VERTS[int(z * -10)], y=haut)


# Recruter des diplômés : une loupe cerne le visage d'une diplômée ; un technicien puis une
# chercheuse la rejoignent. Trois personnages au plus, grands, pour que visages et métiers se lisent
def competences(t):
    t.fond(HERBE)
    t.parvis(PAVE, 0.4)
    s = t.selon(2.1, 1.9, 1.85)
    x = t.selon(0, 0.09, 0)
    t.disque("#f6f1e1", x, 0.12, 0.13, 0.004, n=6)
    t.pose("diplomee", x, 0.12, s, 0, "#2f6fa8", r=0.13)
    t.pose("loupe", x, 0.21, s * 0.5, 0, y=0.166 * s, r=0.05)
    if t.niv > 1:
        t.pose("salarie", t.selon(0, -0.17, -0.235), 0.06, s, 0.2, "#e8843a", r=0.12)
    if t.niv > 2:
        t.pose("salarie_labo", 0.235, 0.06, s, -0.2, "#3b7f4a", r=0.12)
    t.degage(0, 0.18, 0.6, 0.3)
    t.halle(-0.14, -0.25, 0.24, 0.07, 0.12, forme="dent")
    if t.niv > 1:
        t.tour(0.13, -0.25, 0.11, t.selon(0, 7, 10))
    if t.niv > 2:
        t.tour(0.28, -0.18, 0.1, 14)
    t.verdure(14)


# Bureaux et entrepôt à vendre : un petit bâtiment, puis un immeuble, puis un quartier d'affaires.
# La clé et son immeuble miniature disent le sujet ; un immeuble neuf monte à côté, sous sa grue
def locaux(t):
    t.fond(HERBE)
    t.parvis(PAVE, 0.41)
    long, etages = t.selon(0.33, 0.35, 0.33), t.selon(3, 5, 7)
    x, z = t.selon(0.1, 0.1, 0.06), t.selon(-0.04, -0.06, -0.06)
    t.immeuble(x, z, long, etages, 0.17)
    s = t.selon(0.95, 1.05, 1.05)
    haut = t.selon(0.035, 0.09, 0.15)
    t.pose("banderole", x, z + 0.093, s, 0, BORD, y=haut)
    # Rien ne pousse devant la banderole ; une autre à l'arrière, la carte se regarde de partout
    t.pris += [(x + q, z + c * 0.17, 0.09) for q in rangee(3, 0.13) for c in (-1, 1)]
    if t.niv > 2:
        t.immeuble(0.31, -0.08, 0.13, 10, 0.15)
        t.immeuble(0.06, -0.29, 0.26, 9, 0.12)
        t.pose("banderole", 0.06, -0.358, 0.8, math.pi, BORD, y=0.28)
    else:
        t.pose("banderole", x, z - 0.093, s, math.pi, BORD, y=haut)
    t.halle(0.29, 0.17, 0.16, 0.045, 0.1)
    if t.niv > 1:
        t.pose("camion", 0.29, 0.25, 0.9, TAU / 4, VIFS[2], r=0.03)
    chantier(t, -0.26, -0.07, t.selon(2, 4, 6))
    t.allee([(0.1, 0.07), (0.1, 0.18), (0.04, 0.3), (0, 0.44)], 0.05, "#f6f1e1")
    t.garees(-0.28, 0.17, t.selon(3, 4, 5))
    t.foule(0.1, 0.13, 0.08, 0.06, 2 * t.niv)
    t.pose("cle_locaux", -0.07, 0.24, t.selon(0.85, 0.95, 1.05), 0.2, r=0.1)
    t.degage(-0.02, 0.2, 0.3, 0.2)
    t.verdure(15)


# Structure apparente sous sa grue : la flèche balaie l'immeuble sans sortir du socle
def chantier(t, x, z, etages):
    pas = 0.045
    terre = [(x - 0.12, z - 0.12), (x + 0.15, z - 0.12), (x + 0.15, z + 0.12), (x - 0.12, z + 0.12)]
    t.plat("#b8996b", terre, 0.0025)
    for k in range(etages):
        t.pose("chantier_etage", x, z, 0.18, y=k * pas, sy=pas, sz=0.15)
    t.pose("chantier_toit", x, z, 0.18, y=etages * pas, sy=pas, sz=0.15)
    t.pris += [(x + q, z + w, 0.07) for q in (-0.06, 0.06) for w in (-0.05, 0.06)]
    troncons = math.ceil((etages * pas + 0.13) / 0.06)
    mat = x + 0.125
    for k in range(troncons):
        t.pose("grue_mat", mat, z - 0.02, y=k * 0.06)
    t.pose("bloc", mat, z - 0.02, 0.04, 0, "#a29e93", sy=0.012, r=0.03)
    with t.mobile("grue", [0.3, 26], mat, troncons * 0.06, z - 0.02):
        t.pose("grue_fleche", 0, 0, 1, math.pi + 0.3)
    for q in (-0.075, 0, 0.075):
        t.pose("barriere", x + q, z + 0.108)


# Une allée commerçante : poissonnier, boucher, primeur et banque alignés, puis un marché en face,
# puis la ville derrière. Le camion ravitaille ; un billet s'envole d'un étal, une vente
def tissu(t):
    t.fond(PRE)
    t.parvis(PAVE, 0.42)
    t.plat("#f6f1e1", [(-0.5, -0.02), (0.5, -0.02), (0.5, 0.1), (-0.5, 0.1)], 0.003)
    commerces = ("poissonnerie", "boucherie", "primeur", "banque")
    for nom, x in zip(commerces, rangee(4, 0.194), strict=True):
        t.pose(nom, x, -0.08, 1.08, r=0.1)
        t.pris.append((x, 0.04, 0.09))
    ventes = [(x + 0.055, 0.16, 0.05) for x in rangee(4, 0.194)]
    t.route([(-0.4, 0.15), (0.4, 0.15)], 0.075)
    # Au départ, seul instant d'une carte sans animation, les camions sont entre deux étals
    departs = t.selon((0.25,), (0.25,), (0.195, 0.695))
    for depart, teinte in zip(departs, ("#2f8fb8", "#e06a3a"), strict=False):
        t.navette(0.15, -0.33, 0.33, 15, depart, teinte, "camion_marche", 1.35)
    etals = t.selon((), (-0.13, 0.13), (-0.21, 0, 0.21))
    for k, x in enumerate(etals):
        t.pose("etal", x, 0.29, 1.15, 0, ("#e06a3a", "#2f8fb8", "#d9a733")[k], r=0.09)
        ventes.append((x + 0.04, 0.14, 0.31))
    for k, (x, y, z) in enumerate(ventes):
        with t.mobile("billet", [k], x, y, z):
            t.pose("billet", 0, 0, 1.15)
    if t.niv > 1:
        t.immeuble(-0.16, -0.23, 0.2, t.selon(0, 5, 7), 0.11)
        t.immeuble(0.14, -0.23, 0.2, t.selon(0, 4, 6), 0.11)
    if t.niv > 2:
        t.tour(0, -0.35, 0.11, 15)
    t.foule(0, 0.075, 0.68, 0.03, 6 * t.niv)
    t.foule(0, 0.23, 0.6, 0.03, 4 * t.niv)
    t.degage(0, 0.22, 0.6, 0.2)
    t.verdure(13)


# Files de voitures sous un feu : une voie, puis deux, puis trois, de plus en plus denses
def trafic(t):
    t.fond(PRE)
    for k, z in enumerate(t.selon((0.08,), (0.12, -0.05), (0.15, -0.02, -0.19))):
        long = (0.38, 0.4, 0.36)[k]
        t.route([(-long, z), (long, z)], 0.125)
        # Files à l'arrêt aux bords, circulation au milieu
        for c in (-1, 1):
            pas = t.selon(0.16, 0.095, 0.07)
            for j, x in enumerate(rangee(int(2 * long / pas), pas)):
                nom = "camion" if alea(j + k * 5, c + 2) > 0.8 else "voiture"
                teinte = VIFS[int(alea(j * 3 + k, c * 7 + 9) * 6)]
                t.pose(
                    nom,
                    x,
                    z + c * 0.045,
                    1.5 if nom == "voiture" else 0.95,
                    c * TAU / 4,
                    teinte,
                    y=0.006,
                )
        for j in range(t.niv + 1):
            nom = ("voiture", "camion")[j % 2]
            t.navette(
                z, -long + 0.08, long - 0.08, 9 + k * 2, j / (t.niv + 1) + k * 0.13, VIFS[j], nom
            )
        t.degage(0, z, 2 * long, 0.13)
    t.pose("feu_tricolore", -0.2, 0.24, t.selon(1, 1.1, 1.2), 0.2, r=0.06)
    t.verdure(14)


# Le bassin se vide et la terre jaunit à mesure que l'arrêté se durcit
def eau(t):
    t.fond(t.selon("#a7b45a", "#c2b25e", "#c9ad72"))
    t.disque(t.selon("#98a84f", "#b3a252", "#b8975a"), -0.1, -0.1, 0.25, n=6)
    t.disque("#8c7a58", 0.08, 0.12, 0.25, 0.003, n=6)
    t.disque("#a08d68", 0.08, 0.12, 0.2, 0.004, n=6)

    # Vase craquelée du fond découvert : fentes en zigzag vers la rive, reliées de proche en proche
    def fond(tour, d):
        return 0.08 + math.sin(tour) * d * 0.87, 0.12 + math.cos(tour) * d * 0.87

    n = t.selon(0, 13, 13)
    anneaux = t.selon((), (0.15, 0.19, 0.23), (0.08, 0.13, 0.18, 0.23))
    noeuds = [
        [fond((k + 0.7 * alea(k, i)) * TAU / n, d + 0.025 * alea(i, k) - 0.02) for d in anneaux]
        for k in range(n)
        for i in [len(anneaux)]
    ]
    for k, fente in enumerate(noeuds):
        t.ruban("#6b5a3e", fente, 0.005, 0.005)
        for i in range(k % 2, len(fente), 2):
            t.ruban("#6b5a3e", [fente[i], noeuds[(k + 1) % n][i]], 0.004, 0.005)
    r = t.selon(0.2, 0.13, 0.06)
    t.eau(
        [(0.08 + math.sin(k * TAU / 6) * r, 0.12 + math.cos(k * TAU / 6) * r) for k in range(6)],
        "~bassin",
        0.006,
    )
    t.pris.append((0.08, 0.12, 0.25))
    t.pose("chateau_eau", -0.17, -0.12, t.selon(1, 1.2, 1.4), 0, "#2380a6", r=0.11)
    # En vigilance, aucun usage n'est encore limité : la goutte n'est barrée qu'à partir de l'alerte
    t.enseigne("eau" if t.niv == 1 else "eau_limitee", 0.2, -0.16)
    for x, z in ((-0.33, -0.04), (0.33, -0.02), (0.05, -0.3), (-0.05, 0.38))[: t.selon(0, 2, 4)]:
        t.pose("arbre_sec", x, z, 0.12, x * 20, r=0.03)
    t.hameau((-0.28, 0.1, 0.4))
    t.champ(
        -0.2,
        0.26,
        0.16,
        0.1,
        0.3,
        t.selon(("#86a845", "#7a9c3e"), ("#c9b04f", "#b89f45"), ("#c2a068", "#ab8a55")),
    )
    t.verdure(t.selon(14, 8, 3), buissons=t.selon(12, 6, 0))


TYPES = {
    "nucleaire": nucleaire,
    "hydraulique": hydraulique,
    "thermique": thermique,
    "eolien": eolien,
    "solaire": solaire,
    "bioenergies": bioenergies,
    "marine": marine,
    "autre": autre,
    "port": port,
    "aeroport": aeroport,
    "rail": rail,
    "autoroute": autoroute,
    "formation": formation,
    "site": site,
    "friches": friches,
    "zones": zones,
    "seveso": seveso,
    "reseau": reseau,
    "risques": risques,
    "competences": competences,
    "locaux": locaux,
    "tissu": tissu,
    "trafic": trafic,
    "eau": eau,
}


def composer():
    for nom, faire in TYPES.items():
        for niveau in (1, 2, 3):
            t = Tuile(nom, niveau)
            faire(t)
            yield t

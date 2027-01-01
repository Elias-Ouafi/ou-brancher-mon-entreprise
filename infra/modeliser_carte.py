"""Modèles 3D de la carte. À lancer dans Blender 4.5 LTS :
blender --background --factory-startup --python infra/modeliser_carte.py [-- fichier.blend]"""

import math
import sys
from itertools import pairwise
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix, Vector, noise
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).parent))
from matieres_carte import etalonner, habiller, planche
from tuiles_carte import DALLE, PAVE, QUAI, SOL, TERRASSES, composer, cote_rive

SORTIE = Path(__file__).resolve().parents[1] / "reporting" / "modeles" / "carte.glb"

# Le nom d'une matière est la teinte que lit `peint` dans `tuiles.js` : « * » lueur, « % » verre.
# `accent` y prend la couleur demandée à la pose. « @roche » à la fin nomme la texture
COQUE, OMBRE, GRIS, SOMBRE = "#f3f4f0", "#8b989e", "#d4dbdc", "#2b3338"
VERRE, LUEUR, AMBRE, ACCENT = "%#1f6484", "*#35d3ee", "*#ff9d3a", "accent"
# La carte lui donne la couleur de la décision, du vert au rouge
SIGNAL = "signal"
# Matière blanche : la couleur vient des sommets
PEINT = "#ffffff"
TAU = math.tau


def lineaire(teinte):
    canaux = [int(teinte[k : k + 2], 16) / 255 for k in (1, 3, 5)]
    return Vector([c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in canaux])


def pose(x=0.0, y=0.0, z=0.0, rx=0.0, ry=0.0, rz=0.0):
    tours = Matrix.Rotation(ry, 4, "Y") @ Matrix.Rotation(rz, 4, "Z") @ Matrix.Rotation(rx, 4, "X")
    return Matrix.Translation((x, y, z)) @ tours


class Forme:
    """Repère de la carte : y vers le haut ; un camion avance vers z, le reste vers x."""

    def __init__(self, loin):
        self.loin, self.sommets, self.faces, self.teintes = loin, [], [], []
        self.peinture = None

    def ajouter(self, sommets, faces, teinte, ou=None):
        depart = len(self.sommets)
        self.sommets += [(ou @ Vector(s)) if ou else Vector(s) for s in sommets]
        self.faces += [[depart + k for k in f] for f in faces]
        self.teintes += [teinte] * len(faces)

    def boite(self, teinte, x, y, z, sx, sy, sz, biseau=0.0, **tours):
        bm = bmesh.new()
        bmesh.ops.create_cube(bm, size=1)
        for s in bm.verts:
            s.co = Vector((s.co.x * sx, (s.co.y + 0.5) * sy, s.co.z * sz))
        if biseau and not self.loin:
            bmesh.ops.bevel(
                bm, geom=bm.edges[:], offset=biseau, segments=1, affect="EDGES", profile=0.5
            )
        bm.verts.index_update()
        faces = [[s.index for s in f.verts] for f in bm.faces]
        self.ajouter([s.co.copy() for s in bm.verts], faces, teinte, pose(x, y, z, **tours))
        bm.free()

    # Peau tendue entre des contours de même nombre de points, fermée aux deux bouts
    def peau(self, teinte, contours, ou=None, bouts=True):
        n = len(contours[0])
        sommets = [p for c in contours for p in c]
        faces = [
            [i * n + k, i * n + (k + 1) % n, (i + 1) * n + (k + 1) % n, (i + 1) * n + k]
            for i in range(len(contours) - 1)
            for k in range(n)
        ]
        if bouts:
            faces += [list(range(n)), list(range(len(sommets) - n, len(sommets)))]
        self.ajouter(sommets, faces, teinte, ou)

    # Profil [rayon, y] tourné autour de y ; `ferme` relie la fin au début (paroi creuse)
    def tour(self, teinte, profil, x=0.0, y=0.0, z=0.0, n=16, ferme=False, ex=1.0, ez=1.0, **tours):
        n = max(5, round(n * 0.45)) if self.loin else n
        profil = [(max(r, 1e-4), h) for r, h in profil]
        contours = [
            [(math.sin(k * TAU / n) * r * ex, h, math.cos(k * TAU / n) * r * ez) for k in range(n)]
            for r, h in (profil + profil[:1] if ferme else profil)
        ]
        self.peau(teinte, contours, pose(x, y, z, **tours), bouts=not ferme)

    def barre(self, teinte, a, b, r, n=6):
        a, b = Vector(a), Vector(b)
        axe = Vector((0, 1, 0)).rotation_difference(b - a).to_matrix().to_4x4()
        n = 3 if self.loin else n
        cercle = [(math.sin(k * TAU / n) * r, math.cos(k * TAU / n) * r) for k in range(n)]
        longueur = (b - a).length
        self.peau(
            teinte,
            [[(u, h, v) for u, v in cercle] for h in (0, longueur)],
            Matrix.Translation(a) @ axe,
        )

    # Boule taillée : icosaèdre bosselé, la graine change la silhouette
    def boule(self, teinte, x, y, z, rx, ry, rz, graine, finesse=1, bosses=0.22):
        bm = bmesh.new()
        bmesh.ops.create_icosphere(bm, subdivisions=1 if self.loin else finesse, radius=1)
        for s in bm.verts:
            s.co *= 1 + bosses * noise.noise(s.co * 1.7 + Vector((graine * 3.1, graine, 0)))
        bm.verts.index_update()
        faces = [[s.index for s in f.verts] for f in bm.faces]
        echelle = Matrix.Diagonal((rx, ry, rz, 1))
        self.ajouter(
            [s.co.copy() for s in bm.verts], faces, teinte, pose(x, y, z, ry=graine) @ echelle
        )
        bm.free()

    # Vu de loin, un tronc n'est plus qu'une pointe à trois faces
    def tronc(self, teinte, r, haut):
        if self.loin:
            pied = [(math.sin(k * TAU / 3) * r, 0, math.cos(k * TAU / 3) * r) for k in range(3)]
            self.ajouter(
                [*pied, (0, haut * 1.5, 0)], [[k, (k + 1) % 3, 3] for k in range(3)], teinte
            )
        else:
            self.tour(teinte, [(r, 0), (r * 0.62, haut)], n=6)

    def roue(self, x, y, z, r, large, axe="x"):
        tours = {"rz": math.pi / 2} if axe == "x" else {"rx": math.pi / 2}
        profil = [(r, -large / 2), (r, large / 2)]
        self.tour(SOMBRE, profil, x, y, z, n=10, **tours)


# --- Tuile et nature ---------------------------------------------------------------------------


def feuillu(f):
    f.tronc("#8a6a48", 0.075, 0.62)
    if f.loin:
        f.boule(ACCENT, 0, 0.86, 0, 0.42, 0.42, 0.42, 1)
        f.boule(ACCENT, -0.16, 1.1, 0.1, 0.27, 0.26, 0.27, 2)
        return
    f.boule(ACCENT, 0, 0.86, 0, 0.4, 0.37, 0.4, 1, finesse=2, bosses=0.24)
    f.boule(ACCENT, 0.27, 0.74, 0.14, 0.24, 0.21, 0.24, 2)
    f.boule(ACCENT, -0.1, 1.13, 0.04, 0.27, 0.23, 0.27, 3)


# Jupes en étoile qui retombent : la silhouette se découpe au lieu d'un cône lisse
def conifere(f):
    f.tronc("#8a6a48", 0.07, 0.45)
    etages = [(0.22, 0.42, 0.62), (0.62, 0.33, 0.6), (1.05, 0.23, 0.62)]
    if not f.loin:
        etages = [(0.2, 0.43, 0.55), (0.5, 0.36, 0.54), (0.82, 0.28, 0.5), (1.14, 0.19, 0.56)]
    n = 6 if f.loin else 12
    for etage, (y, r, h) in enumerate(etages):
        bord = []
        for k in range(n):
            pointe = k % 2 == 0
            a, e = k * TAU / n + etage * 0.55, r * (1 if pointe or f.loin else 0.68)
            creux = 0 if pointe else 0.05
            bord.append((math.sin(a) * e, y + creux, math.cos(a) * e))
        faces = [[k, (k + 1) % n, n] for k in range(n)]
        if not f.loin:
            faces += [[(k + 1) % n, k, n + 1] for k in range(n)]
        f.ajouter([*bord, (0, y + h, 0), (0, y + 0.12, 0)][: n + 2 - f.loin], faces, ACCENT)


# Tronc fourchu, houppier bas et large
def olivier(f):
    if f.loin:
        f.tronc("#7d6a52", 0.07, 0.5)
    else:
        f.barre("#7d6a52", (0, 0, 0), (-0.1, 0.5, 0.03), 0.06, 5)
        f.barre("#7d6a52", (0, 0.12, 0), (0.17, 0.52, -0.05), 0.045, 5)
        f.boule(ACCENT, 0.05, 0.92, 0.16, 0.26, 0.17, 0.24, 6)
    f.boule(ACCENT, -0.17, 0.68, 0.03, 0.35, 0.24, 0.33, 4)
    f.boule(ACCENT, 0.24, 0.7, -0.07, 0.31, 0.22, 0.3, 5)


def rocher(f):
    f.boule(ACCENT, 0, 0.16, 0, 0.5, 0.4, 0.44, 7, finesse=2, bosses=0.75)
    f.boule(ACCENT, 0.36, 0.07, 0.24, 0.25, 0.2, 0.22, 8, bosses=0.6)


ROCHES = [lineaire(c) for c in ("#87796a", "#9b958d")]
NEIGE, PRE, ALPAGE = lineaire("#f7fafc"), lineaire("#6f7a4c"), lineaire("#8d877b")


# Disque de rayon 1, sommet vers y = 1. Le pied passe sous le sol, qui le découpe
def massif(graine, neige):
    def modeler(f):
        anneaux, tranches = 34, 84
        tourne = Matrix.Rotation(graine * 1.9, 2)
        pics = [(0, 0, 1, 0.98), (0.42, 0.2, 0.68, 0.55), (-0.36, 0.3, 0.58, 0.55)]
        pics.append((0.05, -0.45, 0.62, 0.5))
        pics = [(tourne @ Vector((x, z)), h, r) for x, z, h, r in pics]

        def point(n, k):
            e, a = n / anneaux, k * TAU / tranches
            p = Vector((math.sin(a) * e, math.cos(a) * e))
            pli = noise.noise_vector(Vector((p.x * 1.6, p.y * 1.6, graine * 5))) * 0.16
            q = Vector((p.x + pli.x, p.y + pli.y))
            # Contreforts : le pied avance ou recule selon la direction, au lieu d'un rond
            eperon = noise.noise(Vector((math.sin(a) * 2.4, math.cos(a) * 2.4, graine * 9)))
            eperon += 0.6 * abs(math.sin(a * 3.5 + graine * 2)) - 0.3
            portee = 0.84 + 0.3 * eperon * min(1, e * 2)
            masse = max(h * max(0, 1 - (q - c).length / (r * portee)) ** 1.1 for c, h, r in pics)
            aretes = noise.ridged_multi_fractal(
                Vector((q.x * 2.1, q.y * 2.1, graine * 3.7)), 0.9, 2.1, 4, 1.0, 2.0
            )
            grain = noise.noise(Vector((p.x * 9, p.y * 9, graine))) * 0.05
            return (p.x, masse * (0.45 + 0.36 * min(aretes, 2.2)) + grain * min(1, masse * 5), p.y)

        sommets = [point(0, 0)]
        sommets += [point(n, k) for n in range(1, anneaux + 1) for k in range(tranches)]
        haut = max(y for _, y, _ in sommets)
        sommets = [(x, y / haut * 1.17 - 0.17, z) for x, y, z in sommets]
        rang = [[0] * tranches]
        rang += [[1 + n * tranches + k for k in range(tranches)] for n in range(anneaux)]
        faces = [[0, rang[1][k], rang[1][(k + 1) % tranches]] for k in range(tranches)]
        for n in range(1, anneaux):
            for k in range(tranches):
                j = (k + 1) % tranches
                a, b, c, d = rang[n][k], rang[n + 1][k], rang[n + 1][j], rang[n][j]
                faces += [[a, b, c], [a, c, d]]
        f.ajouter(sommets, faces, PEINT)

        # La neige tient sur les replats, la roche perce dans les pentes raides
        def peinture(centre, normale):
            h, b = centre.y, noise.noise(centre * 6 + Vector((graine, 0, 0)))
            c = (ALPAGE if neige else PRE).lerp(ROCHES[0], min(1, max(0, h * 3.4 + b * 0.4)))
            c = c.lerp(ROCHES[1], min(1, max(0, h * 1.6 - 0.4 + b * 0.3)))
            c = c * (1 + 0.14 * noise.noise(Vector((b, h * 16, graine))))
            if neige and h + b * 0.2 > 0.23 and normale.y > 0.4 - 0.3 * h:
                c = c.lerp(NEIGE, 0.94)
            return c

        f.peinture = peinture

    return modeler


STRATES = [(0.0, "#5e4a31"), (0.16, "#7a5b3a"), (0.36, "#94714a"), (0.5, "#b3a288")]
STRATES += [(0.62, "#8f8172"), (0.85, "#7f776c"), (1.4, "#5f5a53")]


# Dessous de la tuile soulevée : dessus à y = 0 sur l'hexagone exact, pointe à y = -1.3
def ilot(f):
    cote = 10
    n = 6 * cote

    def rive(k):
        k %= n
        a = (k // cote) * TAU / 6
        u = k % cote / cote
        debut, fin = (math.sin(a), math.cos(a)), (math.sin(a + TAU / 6), math.cos(a + TAU / 6))
        return Vector([d * (1 - u) + e * u for d, e in zip(debut, fin, strict=True)])

    profil = [(0, 0.985), (0.1, 0.985), (0.2, 0.975), (0.33, 0.93), (0.45, 0.86), (0.56, 0.8)]
    profil += [(0.68, 0.66), (0.82, 0.5), (0.97, 0.34), (1.12, 0.17), (1.3, 0.02)]
    contours = []
    for rang, (bas, e) in enumerate(profil):
        contour = []
        for k in range(n):
            r = rive(k)
            place = Vector((r.x * 2.6, bas * 2.2, r.y * 2.6))
            jeu = noise.noise(place) + 0.5 * noise.noise(place * 2.7)
            force = min(1, max(0, rang - 1) / 3) * 0.2
            large = e * (1 + jeu * force)
            contour.append((r.x * large, -bas + jeu * 0.09 * (0 < rang < 10), r.y * large))
        contours.append(contour)
    f.peau(PEINT, contours, bouts=False)
    f.ajouter(contours[-1], [list(range(n))], PEINT)
    # Aiguilles de roche accrochées sous l'îlot
    for k, (r, haut, long, gros) in enumerate(
        [
            (0.55, 0.5, 0.42, 0.17),
            (0.5, 0.52, 0.34, 0.14),
            (0.62, 0.42, 0.36, 0.15),
            (0.36, 0.7, 0.44, 0.13),
            (0.58, 0.46, 0.3, 0.13),
            (0.4, 0.66, 0.36, 0.12),
        ]
    ):
        a = k * 2.39996
        etages = []
        for u, e in ((0, 1), (0.35, 0.86), (0.7, 0.45), (1, 0.03)):
            etages.append(
                [
                    (
                        math.sin(a) * r + math.sin(j * TAU / 7 + k) * gros * e,
                        -haut - long * u,
                        math.cos(a) * r
                        + math.cos(j * TAU / 7 + k) * gros * e * (0.8 + 0.3 * math.sin(j * 5 + k)),
                    )
                    for j in range(7)
                ]
            )
        f.peau(PEINT, etages)
    # Frange d'herbe qui déborde, au bas irrégulier
    haut = [(rive(k).x, 0, rive(k).y) for k in range(n)]
    bas = []
    for k in range(n):
        r = rive(k) * 1.018
        bas.append((r.x, -0.055 - 0.075 * abs(noise.noise(Vector((k * 0.83, 2, 0)))) * 1.6, r.y))
    f.peau(ACCENT, [haut, bas], bouts=False)

    def peinture(centre, _):
        b = noise.noise(centre * 3.3)
        bas = -centre.y + b * 0.09
        for (d0, c0), (d1, c1) in pairwise(STRATES):
            if bas < d1:
                u = max(0, (bas - d0) / (d1 - d0))
                return lineaire(c0).lerp(lineaire(c1), u) * (1 + 0.2 * noise.noise(centre * 11))
        return lineaire(STRATES[-1][1])

    f.peinture = peinture


# --- Pièces animées : l'origine est le pivot de leur mouvement --------------------------------


# Mât de 0,5 ; le moyeu du rotor se place en (0 ; 0,504 ; 0,028)
def eolienne(f):
    f.tour("#b4b2a9", [(0.03, 0), (0.03, 0.006), (0.022, 0.011)], n=16)
    f.tour("#eef0ee", [(0.0165, 0.008), (0.0125, 0.25), (0.0095, 0.492)], n=16)
    f.tour("#b8432f", [(0.0158, 0.076), (0.0155, 0.09)], n=16)
    f.boite("#7e858a", 0, 0.012, 0.0145, 0.008, 0.02, 0.005)
    coupe = [(-0.011, -0.009), (0.011, -0.009), (0.013, 0), (0.01, 0.012), (-0.01, 0.012)]
    coupe += [(-0.013, 0)]
    f.peau(
        "#dfe3e3",
        [
            [(x * e, 0.504 + y * e, z) for x, y in coupe]
            for z, e in ((-0.044, 0.62), (-0.036, 0.92), (0.008, 1), (0.018, 0.84))
        ],
    )
    f.boite(OMBRE, 0, 0.515, -0.03, 0.012, 0.004, 0.014)
    f.boite(AMBRE, 0, 0.516, -0.012, 0.005, 0.005, 0.005)


# Tourne autour de z. Pale profilée : corde large près du moyeu, vrillée puis effilée
def rotor(f):
    f.tour(
        "#cfd4d4", [(0.0115, -0.009), (0.012, 0.002), (0.008, 0.011), (0, 0.015)], n=14, rx=TAU / 4
    )
    rayons = [(0.006, 0.007, 0.007, 0.5), (0.03, 0.0085, 0.006, 0.45), (0.058, 0.021, 0.0045, 0.34)]
    rayons += [(0.13, 0.015, 0.003, 0.16), (0.2, 0.009, 0.002, 0.06), (0.232, 0.003, 0.001, 0)]
    if f.loin:
        rayons = [rayons[0], rayons[2], rayons[5]]
    for pale in range(3):
        contours = []
        for r, corde, epais, vrille in rayons:
            profil = [(-0.32, 0), (-0.1, 0.5), (0.25, 0.36), (0.68, 0), (0.25, -0.3), (-0.1, -0.4)]
            if f.loin:
                profil = [(-0.32, 0), (0, 0.5), (0.68, 0), (0, -0.4)]
            contour = []
            for u, v in profil:
                x, z = u * corde, v * epais
                contour.append(
                    (
                        x * math.cos(vrille) - z * math.sin(vrille),
                        r,
                        x * math.sin(vrille) + z * math.cos(vrille),
                    )
                )
            contours.append(contour)
        f.peau("#f4f6f4", contours, pose(rz=pale * TAU / 3))


# Avant vers z, posé sur la route
def cabine(f):
    f.boite(SOMBRE, 0, 0.0055, -0.002, 0.02, 0.005, 0.08)
    cote = [(0.022, 0.0065), (0.044, 0.0065), (0.0455, 0.018), (0.04, 0.034), (0.034, 0.039)]
    cote += [(0.022, 0.039)]
    f.peau(COQUE, [[(x, y, z) for z, y in cote] for x in (-0.013, 0.013)])
    f.boite(VERRE, 0, 0.0192, 0.0449, 0.0225, 0.0135, 0.0015, rx=-0.33)
    for s in (-1, 1):
        f.boite(VERRE, s * 0.0131, 0.021, 0.0345, 0.001, 0.0105, 0.009)
        f.boite(LUEUR, s * 0.009, 0.0105, 0.0452, 0.0045, 0.0022, 0.0015)
        f.boite(AMBRE, s * 0.0095, 0.0085, -0.0445, 0.005, 0.0022, 0.002)
        for z in (0.034, -0.017, -0.031):
            f.roue(s * 0.0108, 0.0058, z, 0.0058, 0.0042)


def camion(f):
    cabine(f)
    f.boite(ACCENT, 0, 0.0115, -0.012, 0.027, 0.033, 0.064, 0.0016)
    f.boite(COQUE, 0, 0.0435, -0.012, 0.02, 0.002, 0.056)
    f.boite(GRIS, 0, 0.0135, -0.0445, 0.022, 0.028, 0.0015)
    if not f.loin:
        for k in range(6):
            for s in (-1, 1):
                f.boite(ACCENT, s * 0.0137, 0.0145, -0.038 + k * 0.0104, 0.0012, 0.026, 0.0024)


# Plateau découvert : ce sont les cageots qui disent le ravitaillement
def camion_marche(f):
    cabine(f)
    f.boite("#c9a06a", 0, 0.0115, -0.012, 0.028, 0.003, 0.066)
    for c in (-1, 1):
        f.boite(ACCENT, c * 0.0137, 0.0125, -0.012, 0.0014, 0.011, 0.066)
    f.boite(ACCENT, 0, 0.0125, -0.0445, 0.028, 0.011, 0.0014)
    teintes = (
        "#d8392b",
        "#6fae3c",
        "#f0982c",
        "#7fa9c4",
        "#f2cf3a",
        "#6fae3c",
        "#d8392b",
        "#f0982c",
    )
    for k, teinte in enumerate(teintes):
        x, z = (k % 2 - 0.5) * 0.0125, -0.0355 + k // 2 * 0.0157
        etage = 0.0145 + (0.013 if k in (2, 3, 4) else 0)
        if etage > 0.02:
            f.boite("#c9a06a", x, 0.0145, z, 0.0118, 0.012, 0.0148)
        cageot(f, teinte, x, etage, z, 0.0118, 0.0148, 0.009)


# Avant vers x, roues au sol
def avion(f):
    n = 8 if f.loin else 14
    fuseau = [(-0.106, 0.002, 0.031), (-0.085, 0.0065, 0.0285), (-0.055, 0.0115, 0.025)]
    fuseau += [(-0.02, 0.013, 0.0235), (0.06, 0.013, 0.0235), (0.08, 0.0112, 0.0228)]
    fuseau += [(0.093, 0.0072, 0.0214), (0.1, 0.0015, 0.0204)]
    f.peau(
        COQUE,
        [
            [(x, y + math.cos(k * TAU / n) * r, math.sin(k * TAU / n) * r) for k in range(n)]
            for x, r, y in fuseau
        ],
    )
    f.boite(VERRE, 0.0862, 0.0245, 0, 0.007, 0.004, 0.0145, rz=-0.5)
    for s in (-1, 1):
        f.boite(VERRE, 0.008, 0.0252, s * 0.0127, 0.118, 0.0022, 0.0008)
        f.boite(ACCENT, 0.004, 0.0215, s * 0.0128, 0.13, 0.0022, 0.0008)

        def aile(teinte, plan, epais, s=s):
            contours = [
                [
                    (avant, y, z * s),
                    (milieu, y + epais * e, z * s),
                    (arriere, y, z * s),
                    (milieu, y - epais * e * 0.6, z * s),
                ]
                for z, avant, arriere, y, e in plan
                for milieu in [avant * 0.62 + arriere * 0.38]
            ]
            f.peau(teinte, contours)

        voilure = [(0.006, 0.026, -0.03, 0.0175, 1), (0.042, 0.001, -0.026, 0.0195, 0.7)]
        aile(GRIS, [*voilure, (0.092, -0.03, -0.041, 0.0235, 0.3)], 0.0032)
        aile(
            ACCENT,
            [(0.092, -0.03, -0.041, 0.0235, 0.5), (0.095, -0.037, -0.045, 0.033, 0.2)],
            0.0018,
        )
        aile(GRIS, [(0.002, -0.08, -0.101, 0.032, 1), (0.036, -0.098, -0.108, 0.0345, 0.4)], 0.0016)
        nacelle = [(0.0042, -0.013), (0.0062, -0.002), (0.0066, 0.008), (0.0056, 0.0125)]
        f.tour(COQUE, nacelle, 0.012, 0.0105, s * 0.04, n=12, rz=-TAU / 4)
        f.tour(
            SOMBRE, [(0.0046, 0.0126), (0.0046, 0.0132)], 0.012, 0.0105, s * 0.04, n=12, rz=-TAU / 4
        )
        f.barre(OMBRE, (-0.012, 0.004, s * 0.013), (-0.012, 0.015, s * 0.011), 0.0011, 4)
        f.roue(-0.012, 0.0036, s * 0.013, 0.0036, 0.004, "z")
    derive = [((-0.076, 0.033), (-0.102, 0.034), 0.0016), ((-0.1, 0.066), (-0.111, 0.066), 0.0007)]
    f.peau(
        ACCENT,
        [
            [
                (a[0], a[1], 0),
                (sum(q[0] for q in (a, b)) / 2, a[1], e),
                (b[0], b[1], 0),
                (sum(q[0] for q in (a, b)) / 2, a[1], -e),
            ]
            for a, b, e in derive
        ],
    )
    f.barre(OMBRE, (0.07, 0.004, 0), (0.07, 0.014, 0), 0.0011, 4)
    f.roue(0.07, 0.003, 0, 0.003, 0.004, "z")


# Coque en sections : étrave élancée et évasée, tableau droit
def coque(f, teinte, couples, pont, etages, ou=None):
    contours = []
    for x, large, avance in couples:
        contour = [(x + avance * y / pont, y, large * e) for y, e in etages]
        contours.append(contour + [(px, y, -z) for px, y, z in reversed(contour)])
    f.peau(teinte, contours, ou)


# Étrave vers x, flottaison à y = 0. Le pont, à 0,045, reçoit les conteneurs posés par la carte
def porte_conteneurs(f):
    couples = [(-0.25, 0.038, -0.004), (-0.235, 0.044, 0), (0.12, 0.045, 0), (0.175, 0.038, 0.003)]
    couples += [(0.215, 0.022, 0.012), (0.238, 0.004, 0.026)]
    fond = [(x, large * 1.012, 0) for x, large, _ in couples]
    coque(f, "#e06a3a", fond, 0.045, [(0, 0.9), (0.013, 0.95)])
    coque(f, "#eef1ef", couples, 0.045, [(0.012, 0.94), (0.03, 0.98), (0.0445, 1)])
    coque(
        f,
        LUEUR,
        [(x, w * 1.012, a) for x, w, a in couples],
        0.045,
        [(0.0315, 0.98), (0.0345, 0.99)],
    )
    coque(f, OMBRE, [(x, w * 0.95, a) for x, w, a in couples], 0.045, [(0.044, 1), (0.0462, 1)])
    # Gaillard d'avant et son mât
    proue = [(0.178, 0.0365, 0.003), (0.215, 0.022, 0.012), (0.238, 0.004, 0.026)]
    coque(f, "#eef1ef", proue, 0.045, [(0.044, 1), (0.055, 1.06)])
    f.barre(COQUE, (0.215, 0.055, 0), (0.215, 0.085, 0), 0.0017)
    f.boite(AMBRE, 0.215, 0.085, 0, 0.004, 0.004, 0.004)
    # Château en gradins, passerelle débordante, cheminée
    f.boite(COQUE, -0.203, 0.046, 0, 0.046, 0.022, 0.078, 0.002)
    f.boite(COQUE, -0.205, 0.068, 0, 0.038, 0.034, 0.066, 0.002)
    for y in (0.052, 0.074, 0.088):
        f.boite(
            VERRE, -0.2045 + 0.002 * (y < 0.06), y, 0, 0.0475 if y < 0.06 else 0.0385, 0.006, 0.058
        )
    f.boite(COQUE, -0.2, 0.102, 0, 0.034, 0.004, 0.092, 0.001)
    f.boite(VERRE, -0.2, 0.106, 0, 0.03, 0.01, 0.078)
    f.boite(COQUE, -0.2, 0.116, 0, 0.034, 0.003, 0.084, 0.001)
    f.barre(GRIS, (-0.2, 0.118, 0), (-0.2, 0.142, 0), 0.0015)
    f.boite(GRIS, -0.2, 0.134, 0, 0.003, 0.0025, 0.022)
    f.tour("#e06a3a", [(0.0085, 0.046), (0.007, 0.112)], -0.237, 0, 0, n=12, ez=1.5)
    f.tour(SOMBRE, [(0.0074, 0.112), (0.0066, 0.121)], -0.237, 0, 0, n=12, ez=1.5)
    f.boite(AMBRE, -0.2, 0.142, 0, 0.005, 0.005, 0.005)


def remorqueur(f):
    couples = [(-0.024, 0.0085, -0.001), (-0.012, 0.0105, 0), (0.01, 0.0105, 0.001)]
    couples += [(0.02, 0.007, 0.003), (0.026, 0.0012, 0.005)]
    coque(f, ACCENT, couples, 0.012, [(0, 0.86), (0.006, 0.95), (0.012, 1)])
    coque(f, SOMBRE, [(x, w * 1.06, a) for x, w, a in couples], 0.012, [(0.0085, 1), (0.0105, 1)])
    coque(
        f, "#c9a86a", [(x, w * 0.88, a) for x, w, a in couples], 0.012, [(0.0115, 1), (0.0125, 1)]
    )
    f.boite(COQUE, 0.002, 0.012, 0, 0.022, 0.0075, 0.013, 0.001)
    f.boite(VERRE, 0.0045, 0.0195, 0, 0.0125, 0.0055, 0.0112)
    f.boite(COQUE, 0.0045, 0.025, 0, 0.0145, 0.0018, 0.0132, 0.0006)
    f.tour(ACCENT, [(0.0026, 0.0195), (0.0022, 0.0285)], -0.0055, 0, 0, n=8)
    f.barre(GRIS, (0.004, 0.0265, 0), (0.004, 0.036, 0), 0.0007, 4)
    f.boite(AMBRE, 0.004, 0.036, 0, 0.0024, 0.0024, 0.0024)


# Rame symétrique, axe x, roues sur le rail
def motrice(f):
    demi = [(0.0, 1, 1), (0.042, 1, 1), (0.056, 0.94, 0.9), (0.067, 0.76, 0.62), (0.074, 0.5, 0.3)]
    demi = [demi[0], demi[2], demi[4]] if f.loin else demi

    def corps(teinte, section):
        rives = [(-x, w, h) for x, w, h in reversed(demi[1:])] + demi
        f.peau(
            teinte,
            [[(x, 0.013 + (y - 0.013) * h, z * w) for z, y in section] for x, w, h in rives],
        )

    corps(
        COQUE,
        [
            (-0.0159, 0.035),
            (-0.013, 0.047),
            (-0.007, 0.0525),
            (0.007, 0.0525),
            (0.013, 0.047),
            (0.0159, 0.035),
        ],
    )
    corps(ACCENT, [(-0.0155, 0.0135), (-0.0162, 0.034), (0.0162, 0.034), (0.0155, 0.0135)])
    corps(LUEUR, [(-0.0164, 0.0335), (-0.0164, 0.036), (0.0164, 0.036), (0.0164, 0.0335)])
    for s in (-1, 1):
        f.boite(VERRE, 0, 0.038, s * 0.0153, 0.082, 0.0065, 0.0012, rx=-s * 0.24)
        f.boite(VERRE, s * 0.0615, 0.0335, 0, 0.0125, 0.007, 0.0205, rz=-s * 0.95)
        f.boite(AMBRE, s * 0.0738, 0.0165, 0, 0.0015, 0.0022, 0.013)
        f.boite(SOMBRE, s * 0.035, 0.01, 0, 0.032, 0.005, 0.026)
        for x in (-0.009, 0.009):
            for z in (-0.012, 0.012):
                f.roue(s * 0.035 + x, 0.0125, z, 0.0045, 0.003, "z")
    f.boite(OMBRE, 0, 0.052, 0, 0.05, 0.003, 0.012, 0.0008)


# Plateau à conteneurs, axe x
def wagon(f):
    f.boite("#3a3d42", 0, 0.0165, 0, 0.125, 0.0055, 0.006)
    for s in (-1, 1):
        f.boite("#3a3d42", 0, 0.0185, s * 0.0135, 0.125, 0.0045, 0.0035)
        f.boite("#3a3d42", s * 0.0605, 0.0165, 0, 0.004, 0.0068, 0.031)
        f.boite(SOMBRE, s * 0.043, 0.0105, 0, 0.026, 0.0055, 0.018)
        for x in (-0.0085, 0.0085):
            for z in (-0.012, 0.012):
                f.roue(s * 0.043 + x, 0.0125, z, 0.0045, 0.003, "z")


# --- Pièces fixes ------------------------------------------------------------------------------


# Diamètre 0,22 et hauteur 0,35 : coque hyperbolique sur ses poteaux en X, bassin dessous
def tour_refrigerante(f):
    col, bas, haut = 0.0655, 0.03, 0.35
    niveaux = [bas + (haut - bas) * k / 9 for k in range(10)]
    if f.loin:
        niveaux = niveaux[::3]

    def rayon(y):
        return col * math.sqrt(1 + ((y - 0.265) / (0.215 if y < 0.265 else 0.2)) ** 2)

    dehors = [(rayon(y), y) for y in niveaux]
    dedans = [(rayon(y) - 0.0045, y) for y in reversed(niveaux)]
    f.tour("#eef0ec", dehors + dedans, n=28, ferme=True)
    f.tour(OMBRE, [(0.122, 0), (0.122, 0.009), (0.113, 0.009), (0.113, 0)], n=28, ferme=True)
    f.tour("#2380a6", [(0.114, 0), (0.114, 0.006)], n=28)
    bouche = [(rayon(haut) + d, y) for d, y in ((0.002, 0.342), (0.002, 0.351), (-0.0055, 0.351))]
    f.tour(LUEUR, bouche, n=28, ferme=True)
    f.tour("#7f8b90", [(rayon(0.3) - 0.003, 0.3), (rayon(0.3) - 0.003, 0.304)], n=24)
    poteaux, r0, r1 = (6 if f.loin else 14), 0.108, rayon(bas) - 0.002
    for k in range(poteaux):
        a = k * TAU / poteaux
        for s in (-1, 1):
            b = a + s * TAU / poteaux / 2
            f.barre(
                "#c3ccd0",
                (math.sin(a) * r0, 0.004, math.cos(a) * r0),
                (math.sin(b) * r1, bas + 0.002, math.cos(b) * r1),
                0.0026,
                4,
            )


# Enceinte de diamètre 0,115 : dôme surbaissé, contreforts, sas et cheminée de ventilation
def reacteur(f):
    f.tour(OMBRE, [(0.069, 0), (0.069, 0.01), (0.063, 0.014)], n=24)
    dome = [
        (0.0575 * math.cos(a), 0.122 + 0.05 * math.sin(a)) for a in (0, 0.25, 0.55, 0.85, 1.15, 1.4)
    ]
    f.tour(COQUE, [(0.0575, 0.012), (0.0575, 0.122), *dome[1:], (0, 0.172)], n=24)
    f.tour(VERRE, [(0.0585, 0.052), (0.0585, 0.07)], n=24)
    f.tour(LUEUR, [(0.0598, 0.117), (0.0598, 0.122)], n=24)
    for k in range(8):
        a = (k + 0.5) * TAU / 8
        x, z = math.sin(a) * 0.0585, math.cos(a) * 0.0585
        f.boite(GRIS, x, 0.008, z, 0.009, 0.116, 0.008, 0.0015, ry=a)
    f.boite(COQUE, 0, 0, 0.066, 0.032, 0.034, 0.024, 0.002)
    f.boite(VERRE, 0, 0.006, 0.0785, 0.018, 0.016, 0.001)
    f.tour(COQUE, [(0.008, 0), (0.0055, 0.03), (0.0045, 0.172)], 0.066, 0, 0.04, n=12)
    f.tour(AMBRE, [(0.0052, 0.158), (0.0052, 0.163)], 0.066, 0, 0.04, n=12)
    f.tour(GRIS, [(0.004, 0.168), (0.004, 0.178)], n=8)


# Portique de quai : la flèche, vers z, passe entre y = 0,215 et 0,24 au-dessus du chariot animé
def portique(f):
    for x in (-0.034, 0.034):
        for z in (-0.05, 0.05):
            f.boite(COQUE, x, 0.008, z, 0.012, 0.215, 0.015, 0.0015)
            f.boite(SOMBRE, x, 0, z, 0.014, 0.009, 0.028)
        f.boite(COQUE, x, 0.1, 0, 0.009, 0.012, 0.1)
        f.boite(AMBRE, x + math.copysign(0.005, x), 0.104, 0, 0.0014, 0.0035, 0.09)
        f.barre(GRIS, (x, 0.108, -0.046), (x, 0.212, 0.046), 0.0026, 5)
        f.boite(COQUE, x, 0.212, 0, 0.009, 0.01, 0.112)
    for z in (-0.05, 0.05):
        f.boite(COQUE, 0, 0.212, z, 0.074, 0.01, 0.01)
        f.barre(COQUE, (-0.03, 0.22, z), (0, 0.285, 0.045), 0.0028, 5)
        f.barre(COQUE, (0.03, 0.22, z), (0, 0.285, 0.045), 0.0028, 5)
    for x in (-0.018, 0.018):
        f.boite(COQUE, x, 0.218, 0.082, 0.007, 0.007, 0.29)
        f.boite(COQUE, x, 0.236, 0.082, 0.0045, 0.0045, 0.29)
        if not f.loin:
            for k in range(12):
                z = -0.06 + k * 0.0238
                sens = k % 2 * 0.0238
                f.barre(GRIS, (x, 0.223, z + sens), (x, 0.236, z + 0.0238 - sens), 0.001, 3)
        f.barre(OMBRE, (0, 0.285, 0.045), (x, 0.236, 0.215), 0.001, 4)
        f.barre(OMBRE, (0, 0.285, 0.045), (x, 0.236, 0.13), 0.001, 4)
    for z in (-0.058, 0.08, 0.15, 0.225):
        f.boite(GRIS, 0, 0.236, z, 0.036, 0.003, 0.004)
    f.boite(COQUE, 0, 0.224, -0.04, 0.03, 0.024, 0.036, 0.002)
    f.boite(VERRE, 0.026, 0.2, 0.062, 0.013, 0.014, 0.014, 0.001)
    f.boite(AMBRE, 0, 0.239, 0.226, 0.03, 0.004, 0.004)


# Mât unique de 0,17, bras en V, isolateurs lumineux
def pylone(f):
    f.tour(OMBRE, [(0.014, 0), (0.014, 0.004)], n=12)
    f.tour(COQUE, [(0.0105, 0.003), (0.0062, 0.05), (0.0042, 0.13), (0.002, 0.172)], n=12)
    for y, large in ((0.108, 0.048), (0.143, 0.062)):
        for s in (-1, 1):
            bout = (s * large, y + large * 0.33, 0)
            f.barre(GRIS, (0, y, 0), bout, 0.0026, 5)
            f.barre(GRIS, (0, y + 0.02, 0), bout, 0.0014, 4)
            f.barre(OMBRE, bout, (bout[0], bout[1] - 0.014, 0), 0.0012, 4)
            for k in range(2):
                f.tour(
                    LUEUR,
                    [(0.0042, 0), (0.0042, 0.0028)],
                    bout[0],
                    bout[1] - 0.007 - k * 0.0055,
                    0,
                    n=8,
                )


# --- Bâtiments communs : modules étirés à la pose, travée par travée et étage par étage --------


# Une travée d'entrepôt dans un cube unité : quai vers z, bandeau vitré des deux côtés
def halle_mur(f):
    f.boite(OMBRE, 0, 0, 0, 1, 0.13, 1.05)
    f.boite(COQUE, 0, 0.12, 0, 1, 0.88, 1)
    f.boite(VERRE, 0, 0.6, 0, 0.8, 0.24, 1.012)
    f.boite(LUEUR, 0, 0.9, 0, 1, 0.045, 1.03)
    f.boite("#59646a", 0, 0.12, 0.5, 0.52, 0.37, 0.03)
    if f.loin:
        return
    for x in (-0.47, 0.47):
        f.boite(GRIS, x, 0.1, 0, 0.06, 0.87, 1.05)
    for x in (-0.14, 0.14):
        f.boite(COQUE, x, 0.6, 0, 0.025, 0.24, 1.026)
    # Quai : seuil, tampons et auvent
    f.boite(OMBRE, 0, 0, 0.54, 0.6, 0.12, 0.09)
    for y in (0.2, 0.29, 0.38):
        f.boite("#6f7b82", 0, y, 0.514, 0.5, 0.018, 0.012)
    for x in (-0.3, 0.3):
        f.boite(SOMBRE, x, 0.08, 0.52, 0.06, 0.44, 0.05)
    f.boite(GRIS, 0, 0.51, 0.55, 0.74, 0.045, 0.13)


# Bout de halle, façade vers x : portail coloré et porte
def halle_pignon(f):
    f.boite(ACCENT, 0, 0.0, 0, 0.03, 0.82, 0.54)
    f.boite("#59646a", 0.006, 0.02, 0, 0.03, 0.6, 0.38)
    if f.loin:
        return
    f.boite(VERRE, 0.006, 0.66, 0, 0.03, 0.1, 0.38)
    for y in (0.14, 0.26, 0.38, 0.5):
        f.boite("#6f7b82", 0.009, y, 0, 0.03, 0.02, 0.36)
    for z in (-0.4, 0.4):
        f.boite(VERRE, 0, 0.3, z, 0.02, 0.3, 0.12)


# Demi-ellipse de la voûte, entre deux angles, dans le plan (y, z)
def arche(jeu, debut, fin, n):
    angles = [debut + (fin - debut) * k / n for k in range(n + 1)]
    return [(math.sin(a) * (0.31 + jeu), -math.cos(a) * (0.507 + jeu)) for a in angles]


# Peau épaisse posée sur la voûte de x0 à x1
def bande(f, teinte, x0, x1, dessous, dessus, debut, fin, n):
    coupe = arche(dessus, debut, fin, n) + arche(dessous, debut, fin, n)[::-1]
    f.peau(teinte, [[(x, y, z) for y, z in coupe] for x in (x0, x1)])


def halle_voute(f):
    n = 6 if f.loin else 14
    f.peau(COQUE, [[(x, y, z) for y, z in arche(0, 0, math.pi, n)] for x in (-0.5, 0.5)])
    for debut in (0.9, 1.74):
        m = 1 if f.loin else 3
        bande(f, VERRE, -0.32, 0.32, -0.02, 0.007, debut, debut + 0.5, m)
    if f.loin:
        return
    bande(f, GRIS, -0.5, -0.42, -0.02, 0.014, 0.02, math.pi - 0.02, n)
    f.boite(GRIS, 0, 0.3, 0, 1, 0.024, 0.07)
    f.boite(VERRE, 0, 0.322, 0, 0.8, 0.012, 0.05)


def halle_tympan(f):
    n = 5 if f.loin else 10
    for teinte, jeu, x in ((GRIS, -0.05, 0.008), (VERRE, -0.075, 0.014)):
        coupe = [(max(y, 0.03), z) for y, z in arche(jeu, 0, math.pi, n)]
        f.peau(teinte, [[(u, y, z) for y, z in coupe] for u in (-0.01, x)])
    if not f.loin:
        for z in (-0.2, 0, 0.2):
            f.boite(COQUE, 0.014, 0.03, z, 0.01, 0.23 - abs(z) * 0.25, 0.018)


# Toit en dent de scie : verrière droite d'un côté, pente courbe de l'autre
def halle_dent(f):
    coupe = [(0.5, 0), (0.5, 0.1), (0.24, 0.5), (-0.08, 0.84), (-0.4, 1), (-0.5, 1), (-0.5, 0)]
    f.peau(COQUE, [[(x, y, z) for x, y in coupe] for z in (-0.507, 0.507)])
    f.boite(VERRE, -0.5, 0.14, 0, 0.05, 0.72, 0.94)
    if f.loin:
        return
    for k in range(7):
        f.boite(COQUE, -0.525, 0.12, (k / 6 - 0.5) * 0.94, 0.03, 0.76, 0.014)
    f.boite(GRIS, 0.47, 0.06, 0, 0.08, 0.1, 1.03)
    for z in (-0.25, 0.25):
        f.boite(VERRE, 0.08, 0.56, z, 0.34, 0.06, 0.2, rz=-0.86)


# Étage de tour ovale : verre en retrait, dalle débordante, montants
def etage(f, plante=False):
    f.tour(VERRE, [(0.48, 0), (0.48, 0.76)], n=16)
    f.tour(COQUE, [(0.5, 0.7), (0.57, 0.76), (0.57, 0.94), (0.54, 1)], n=16)
    if plante:
        f.tour("#6faa48", [(0.585, 0.86), (0.6, 1.08), (0.56, 1.24), (0.46, 1.2)], n=16)
    if f.loin:
        return
    for k in range(8):
        s, c = math.sin((k + 0.5) * TAU / 8), math.cos((k + 0.5) * TAU / 8)
        f.barre(COQUE, (s * 0.485, 0, c * 0.485), (s * 0.485, 0.74, c * 0.485), 0.02, 3)
        if plante and k % 2:
            f.boule("#5f9a3c", s * 0.56, 1.2, c * 0.56, 0.1, 0.24, 0.1, k)


def etage_plante(f):
    etage(f, plante=True)


# Rez-de-chaussée : hall vitré derrière des poteaux
def etage_rez(f):
    f.tour(OMBRE, [(0.64, 0), (0.64, 0.08)], n=16)
    f.tour(VERRE, [(0.42, 0.06), (0.42, 0.78)], n=16)
    f.tour(COQUE, [(0.5, 0.72), (0.6, 0.78), (0.6, 0.94), (0.54, 1)], n=16)
    if f.loin:
        return
    for k in range(8):
        s, c = math.sin(k * TAU / 8), math.cos(k * TAU / 8)
        f.barre(COQUE, (s * 0.53, 0.06, c * 0.53), (s * 0.53, 0.78, c * 0.53), 0.026, 4)
    f.boite(AMBRE, 0, 0.06, 0.42, 0.2, 0.5, 0.03)
    f.boite(GRIS, 0, 0.6, 0.56, 0.36, 0.1, 0.32)


# Toit de la tour : couronne lumineuse, édicule et antenne
def immeuble_toit(f):
    f.tour(LUEUR, [(0.33, 0), (0.33, 0.05)], n=16)
    f.tour(COQUE, [(0.3, 0.04), (0.29, 0.15), (0.25, 0.18)], n=16)
    f.barre(GRIS, (0.1, 0.17, 0), (0.1, 0.68, 0), 0.022, 5)
    f.boule(AMBRE, 0.1, 0.7, 0, 0.04, 0.04, 0.04, 1, bosses=0)
    if f.loin:
        return
    f.boite(GRIS, -0.08, 0.17, 0.05, 0.16, 0.09, 0.14)
    f.boite(OMBRE, -0.08, 0.25, 0.05, 0.12, 0.02, 0.1)
    f.barre(GRIS, (0.1, 0.5, -0.05), (0.1, 0.5, 0.05), 0.012, 3)


# Immeuble de bureaux à angles droits, dans un cube unité : la trame de fenêtres le distingue des
# tours ovales, décor commun à toutes les tuiles
def bureaux_etage(f):
    f.boite(VERRE, 0, 0, 0, 0.97, 1, 0.95)
    f.boite(COQUE, 0, 0, 0, 1, 0.3, 1)
    if f.loin:
        return
    for k in range(9):
        x = (k / 8 - 0.5) * 0.97
        for z in (-0.485, 0.485):
            f.boite(COQUE, x, 0.3, z, 0.028, 0.7, 0.03)
    for k in range(5):
        z = (k / 4 - 0.5) * 0.95
        for x in (-0.49, 0.49):
            f.boite(COQUE, x, 0.3, z, 0.02, 0.7, 0.045)


# Hall vitré en retrait, porte et auvent à la couleur de la tuile
def bureaux_rez(f):
    f.boite(OMBRE, 0, 0, 0, 1.04, 0.07, 1.08)
    f.boite(VERRE, 0, 0.07, -0.02, 0.92, 0.93, 0.88)
    f.boite(ACCENT, 0, 0.72, 0.53, 0.34, 0.1, 0.3)
    f.boite(AMBRE, 0, 0.07, 0.425, 0.16, 0.6, 0.02)
    if f.loin:
        return
    for k in range(5):
        for z in (-0.46, 0.46):
            f.boite(COQUE, (k / 4 - 0.5) * 0.94, 0.07, z, 0.035, 0.93, 0.05)


# Acrotère et machines de toit
def bureaux_toit(f):
    f.boite(COQUE, 0, 0, 0, 1.02, 0.3, 1.03)
    f.boite(OMBRE, 0, 0.3, 0, 0.95, 0.02, 0.92)
    if f.loin:
        return
    for x, z, sx, sz in ((-0.26, 0.02, 0.24, 0.4), (0.2, -0.14, 0.16, 0.3)):
        f.boite(GRIS, x, 0.3, z, sx, 0.55, sz)


# Clé dessinée à plat, face à z, anneau à gauche et panneton à droite : longue de 0,2
def cle(f, teinte, x, y, z, ep):
    anneau = [(0.036, -ep), (0.036, ep), (0.019, ep), (0.019, -ep)]
    f.tour(teinte, anneau, x - 0.064, y, z, n=22, ferme=True, rx=TAU / 4)
    tige = [(-0.031, -0.008), (0.1, -0.008), (0.1, 0.008), (-0.031, 0.008)]
    for contour in (tige, PANNETON):
        f.peau(teinte, [[(x + u, y + v, z + w) for u, v in contour] for w in (-ep, ep)])


# D'un seul tenant : deux dents écartées feraient lire une lettre
PANNETON = [(0.05, -0.007), (0.05, -0.03), (0.06, -0.036), (0.069, -0.036), (0.069, -0.027)]
PANNETON += [(0.081, -0.027), (0.081, -0.036), (0.09, -0.036), (0.098, -0.03), (0.098, -0.007)]


# Toile tendue en façade, face à z : la clé dit des locaux à acquérir, sans lettre ni monnaie
def banderole(f):
    f.boite(ACCENT, 0, 0, 0, 0.3, 0.135, 0.006)
    etiquette_prix(f, 0, 0.0675, 0.78, 0.004, couchee=True)


# Étiquette à code-barres, œillet compris : un prix, sans chiffre ni monnaie
def etiquette_prix(f, x, y, e, ep, couchee=False):
    def place(u, v):
        return (x + v * e, y - u * e) if couchee else (x + u * e, y + v * e)

    def plaque(teinte, u, v, large, haut, d):
        coins = [
            (u + a * large / 2, v + b * haut / 2) for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))
        ]
        f.peau(teinte, [[(*place(p, q), w) for p, q in coins] for w in (-d, d)])

    carton = [
        (-0.07, -0.09),
        (0.07, -0.09),
        (0.07, 0.055),
        (0.03, 0.1),
        (-0.03, 0.1),
        (-0.07, 0.055),
    ]
    f.peau("#f08a24", [[(*place(u, v), w) for u, v in carton] for w in (-ep, ep)])
    plaque("#ffffff", 0, -0.02, 0.118, 0.115, ep + 0.0012)
    barres = ((-0.045, 0.01), (-0.028, 0.015), (-0.007, 0.007), (0.011, 0.017), (0.037, 0.012))
    for u, large in barres[:: 2 if f.loin else 1]:
        plaque(SOMBRE, u, -0.02, large, 0.092, ep + 0.0024)
    if f.loin:
        return
    cx, cy = place(0, 0.074)
    r = 0.012 * e
    f.tour(SOMBRE, [(r, -ep - 0.001), (r, ep + 0.001)], cx, cy, 0, n=10, rx=TAU / 4)


# Clé géante debout devant les locaux ; à son anneau pendent un immeuble miniature et une étiquette
# à code-barres : des locaux et leur prix, sans lettre ni monnaie
def cle_locaux(f):
    or_, x = "#e2a52a", 0.0
    f.tour("#dcdccf", [(0.06, 0), (0.06, 0.012), (0.046, 0.018), (0.046, 0.03)], n=20)
    f.tour(or_, [(0.013, 0.028), (0.013, 0.19)], x, 0, 0, n=12)
    for y in (0.172, 0.182):
        f.tour(or_, [(0.019, y), (0.019, y + 0.006)], x, 0, 0, n=12)
    for y, long, h in ((0.044, 0.05, 0.022), (0.064, 0.038, 0.014), (0.076, 0.05, 0.022)):
        f.boite(or_, x + long / 2, y, 0, long, h, 0.018)
    anneau = [(0.056, -0.011), (0.056, 0.011), (0.03, 0.011), (0.03, -0.011)]
    f.tour(or_, anneau, x, 0.24, 0, n=28, ferme=True, rx=TAU / 4)
    # Anneau du porte-clés, chaînette et immeuble miniature
    boucle = [(0.022, -0.003), (0.022, 0.003), (0.016, 0.003), (0.016, -0.003)]
    f.tour(GRIS, boucle, x + 0.052, 0.226, 0, n=18, ferme=True, rx=TAU / 4, ry=0.5)
    f.barre(GRIS, (x + 0.066, 0.212, 0), (x + 0.082, 0.178, 0), 0.0035, 6)
    f.boite(COQUE, x + 0.084, 0.082, 0, 0.066, 0.094, 0.026, 0.002)
    f.boite(OMBRE, x + 0.084, 0.176, 0, 0.07, 0.005, 0.03, 0.001)
    for k in range(3):
        for c in (-1, 0, 1):
            if k or c:
                f.boite(VERRE, x + 0.084 + c * 0.02, 0.09 + k * 0.028, 0, 0.013, 0.018, 0.0285)
    f.boite("#5b4632", x + 0.084, 0.083, 0, 0.013, 0.024, 0.0285)
    f.barre(GRIS, (-0.05, 0.226, 0), (-0.092, 0.196, 0), 0.0035, 6)
    etiquette_prix(f, -0.092, 0.122, 1, 0.005)


# Fût de hauteur 1 et de diamètre 1 au pied : la fumée sort en y = 1
def cheminee(f):
    f.tour(OMBRE, [(0.75, 0), (0.75, 0.025), (0.62, 0.04)], n=16)
    fut = [(0.5, 0.02), (0.42, 0.18), (0.36, 0.45), (0.32, 0.75), (0.31, 0.97), (0.34, 1)]
    f.tour(COQUE, [*fut, (0.25, 1), (0.24, 0.93)], n=16)
    f.tour(SOMBRE, [(0.235, 0.92), (0.235, 0.94)], n=12)
    for y, r in ((0.3, 0.41), (0.62, 0.352), (0.92, 0.33)):
        f.tour(AMBRE, [(r, y), (r, y + 0.018)], n=16)
    if f.loin:
        return
    for k in range(4):
        socle = [(-0.07, 0.3), (0.07, 0.3), (0.07, 0.62), (-0.07, 0.62)]
        tete = [(-0.04, 0.28), (0.04, 0.28), (0.04, 0.38), (-0.04, 0.38)]
        etages = [[(x, y, z) for x, z in c] for y, c in ((0.02, socle), (0.34, tete))]
        f.peau(OMBRE, etages, pose(ry=k * TAU / 4 + TAU / 8))
    # Passerelle de contrôle et échelle
    f.tour(GRIS, [(0.33, 0.69), (0.5, 0.695), (0.5, 0.705), (0.33, 0.705)], n=16)
    for k in range(8):
        s, c = math.sin(k * TAU / 8) * 0.49, math.cos(k * TAU / 8) * 0.49
        f.barre(GRIS, (s, 0.7, c), (s, 0.73, c), 0.012, 3)
    f.tour(GRIS, [(0.5, 0.728), (0.5, 0.734), (0.475, 0.734), (0.475, 0.728)], n=16, ferme=True)
    for x in (-0.05, 0.05):
        for (r, y), (r2, y2) in pairwise(fut[:4]):
            f.barre(OMBRE, (x, y, r + 0.03), (x, y2, r2 + 0.03), 0.012, 3)


# Virole de hauteur 1 ; le toit garde ses proportions, il se pose à part
def cuve_corps(f):
    f.tour(OMBRE, [(0.57, 0), (0.57, 0.08), (0.53, 0.11)], n=20)
    f.tour(ACCENT, [(0.5, 0.05), (0.5, 1)], n=20)
    f.tour(LUEUR, [(0.512, 0.7), (0.512, 0.74)], n=20)
    if f.loin:
        return
    for y in (0.36, 0.96):
        f.tour(ACCENT, [(0.515, y), (0.515, y + 0.03)], n=20)
    # Escalier enroulé autour de la virole
    marches = 11
    for k in range(marches):
        a, y = 0.4 + k * 0.21, 0.1 + 0.86 * k / (marches - 1)
        s, c = math.sin(a), math.cos(a)
        f.boite(OMBRE, s * 0.55, y, c * 0.55, 0.13, 0.03, 0.09, ry=a)
        if k:
            b, bas = a - 0.21, y - 0.086
            depart = (math.sin(b) * 0.59, bas + 0.13, math.cos(b) * 0.59)
            f.barre(GRIS, depart, (s * 0.59, y + 0.13, c * 0.59), 0.009, 3)


def cuve_toit(f):
    n = 3 if f.loin else 5
    arc = [(0.5 * math.cos(k * TAU / 4 / n), 0.21 * math.sin(k * TAU / 4 / n)) for k in range(n)]
    f.tour(ACCENT, [(0.5, -0.02), *arc, (0.04, 0.21)], n=20)
    if f.loin:
        return
    f.tour(GRIS, [(0.08, 0.2), (0.08, 0.235), (0.06, 0.245)], n=10)
    f.tour(OMBRE, [(0.05, 0.1), (0.05, 0.19)], 0.26, 0, 0.12, n=8)
    f.barre(OMBRE, (-0.2, 0.15, 0), (-0.2, 0.26, 0), 0.018, 5)
    f.tour(GRIS, [(0.49, 0.075), (0.49, 0.09), (0.475, 0.09), (0.475, 0.075)], n=20, ferme=True)
    for k in range(10):
        s, c = math.sin(k * TAU / 10) * 0.483, math.cos(k * TAU / 10) * 0.483
        f.barre(GRIS, (s, 0, c), (s, 0.085, c), 0.007, 3)


# Trois transformateurs, leur portique et ses jeux de barres
def poste(f):
    f.boite("#c3ccd0", 0, 0, 0, 0.21, 0.006, 0.13)
    for k in range(3):
        q = -0.062 + k * 0.062
        f.boite(COQUE, q, 0.006, 0.022, 0.034, 0.028, 0.03, 0.003)
        f.boite(LUEUR, q, 0.027, 0.022, 0.0355, 0.003, 0.0315)
        f.barre(GRIS, (q, 0.006, -0.036), (q, 0.074, -0.036), 0.0035, 5)
        f.boule(LUEUR, q, 0.079, -0.036, 0.006, 0.006, 0.006, 1, bosses=0)
        if f.loin:
            continue
        f.boite(OMBRE, q, 0.034, 0.022, 0.037, 0.003, 0.033)
        for c in (-1, 1):
            for j in range(4):
                f.boite(OMBRE, q + (j - 1.5) * 0.0075, 0.01, 0.022 + c * 0.018, 0.0035, 0.02, 0.008)
        f.tour(GRIS, [(0.0055, -0.013), (0.0055, 0.013)], q, 0.046, 0.032, n=8, rz=TAU / 4)
        for j in (-1, 0, 1):
            x = q + j * 0.0095
            f.barre("#8f4f3c", (x, 0.036, 0.014), (x, 0.05, 0.012), 0.0022, 5)
            f.barre(SOMBRE, (x, 0.05, 0.012), (x, 0.063, -0.036), 0.0007, 3)
    if f.loin:
        return
    for y in (0.0635, 0.071):
        f.boite(GRIS, 0, y, -0.036, 0.132, 0.0022, 0.0022)
    for k in range(9):
        x = (k - 4) * 0.0155
        f.barre(GRIS, (x - 0.0077, 0.065, -0.036), (x + 0.0077, 0.072, -0.036), 0.0009, 3)
    # Sectionneurs au pied du portique, clôture autour
    for x in (-0.093, 0.093):
        f.boite(COQUE, x, 0.006, -0.035, 0.014, 0.02, 0.018, 0.002)
    coins = [(-0.102, -0.062), (0.102, -0.062), (0.102, 0.062), (-0.102, 0.062)]
    for k, (a, b) in enumerate(pairwise([*coins, coins[0]])):
        for y in (0.013, 0.02):
            f.barre(GRIS, (a[0], y, a[1]), (b[0], y, b[1]), 0.0009, 3)
        n = 6 if k % 2 == 0 else 4
        for j in range(n):
            x, z = (a[i] + (b[i] - a[i]) * j / n for i in (0, 1))
            f.barre(OMBRE, (x, 0.004, z), (x, 0.021, z), 0.0013, 3)


# Plateau hexagonal : liseré et margelle à la couleur demandée, assez larges pour se lire de haut
def socle(f):
    f.tour(ACCENT, [(0.5, 0), (0.5, 0.026), (0.493, 0.033), (0.484, 0.035)], n=6)
    margelle = [(0.478, 0.03), (0.478, 0.043), (0.465, 0.043), (0.465, 0.03)]
    f.tour(ACCENT, margelle, n=6, ferme=True)


# Roche sous le socle, de y = 0 à -1, étirée jusqu'au point le plus bas du sol
def assise(f):
    cote = 1 if f.loin else 4
    n = 6 * cote
    niveaux = [(0, 1), (1, 0.92)] if f.loin else [(0, 1), (0.14, 0.985), (0.3, 0.97)]
    if not f.loin:
        niveaux += [(0.55, 0.95), (0.8, 0.93), (1, 0.91)]
    contours = []
    for rang, (bas, e) in enumerate(niveaux):
        contour = []
        for k in range(n):
            u, a = k % cote / cote, (k // cote) * TAU / 6
            x = math.sin(a) * (1 - u) + math.sin(a + TAU / 6) * u
            z = math.cos(a) * (1 - u) + math.cos(a + TAU / 6) * u
            jeu = 0 if rang == 0 or f.loin else noise.noise(Vector((x * 4, bas * 5, z * 4)))
            r = 0.5 * e * (1 - 0.07 * abs(jeu) - 0.03 * (k % 2) * (jeu != 0))
            contour.append((x * r, -bas, z * r))
        contours.append(contour)
    f.peau(PEINT, contours)

    def peinture(centre, _):
        clair, sombre = lineaire("#a3957a"), lineaire("#75694f")
        u = min(1, max(0, -centre.y + 0.25 * noise.noise(centre * 7)))
        return clair.lerp(sombre, u) * (1 + 0.14 * noise.noise(centre * 13))

    f.peinture = peinture


# --- Sites : une maquette entière par modèle, dans le repère du socle --------------------------


# Barre à section rectangulaire entre deux points, large de `l` à plat et haute de `h`
def poutre(f, teinte, a, b, large, h):
    a, b = Vector(a), Vector(b)
    axe = (b - a).normalized()
    cote = axe.cross(Vector((0, 1, 0))).normalized() * large / 2
    haut = cote.cross(axe).normalized() * h / 2
    coins = (cote + haut, haut - cote, -cote - haut, cote - haut)
    f.peau(teinte, [[p + c for c in coins] for p in (a, b)])


# Cône de roche ou de vrac au contour irrégulier, de diamètre `e`
def cime(f, teinte, x, y, z, e, h, graine, relief=0.5):
    n = 6 if f.loin else 10
    etages = (0, 0.45) if f.loin else (0, 0.2, 0.45, 0.72)
    contours = []
    for u in etages:
        contour = []
        for k in range(n):
            a = k * TAU / n + u * 0.5
            jeu = noise.noise(Vector((math.sin(a) * 1.6, u * 3, math.cos(a) * 1.6 + graine * 4)))
            r = e / 2 * (1 - u) ** 0.8 * (0.95 + relief * jeu)
            haut = y + h * u * (1 + 0.15 * jeu)
            contour.append((x + math.sin(a) * r, haut, z + math.cos(a) * r))
        contours.append(contour)
    faces = [[k, (k + 1) % n, n] for k in range(n)]
    f.peau(teinte, contours, bouts=False)
    f.ajouter([*contours[-1], (x, y + h, z)], faces, teinte)


def roche(centre, _):
    b = noise.noise(centre * 5)
    c = lineaire("#7b8a4c").lerp(ROCHES[0], min(1, max(0, centre.y * 4 + b * 0.8)))
    return c.lerp(ROCHES[1], min(1, max(0, centre.y - 0.4 + b * 0.5)))


# Versant rocheux du barrage, dans un cube unité
def piton(f):
    cime(f, PEINT, 0, 0, 0, 1, 1, 3)
    f.peinture = roche


# Barrage-voûte de centre (0 ; 0,2). L'eau est posée par la carte : c'est elle qui l'anime
def barrage(f):
    ouvre, haut, cz = 0.72, 0.25, 0.2
    n = 8 if f.loin else 24
    angles = [ouvre * (2 * k / n - 1) for k in range(n + 1)]

    def voile(teinte, coupe):
        contours = [[(math.sin(a) * r, y, cz - math.cos(a) * r) for r, y in coupe] for a in angles]
        f.peau(teinte, contours)

    def anneau(teinte, r0, r1, y0, y1):
        voile(teinte, [(r0, y0), (r1, y0), (r1, y1), (r0, y1)])

    def sur(a, r):
        return math.sin(a) * r, cz - math.cos(a) * r

    # Parement aminci vers le haut, couronnement routier, parapets
    aval = [(0.358, 0), (0.363, 0.08), (0.37, 0.17), (0.374, haut)]
    voile("#e6e9e5", [*aval, (0.418, haut), (0.425, 0.12), (0.425, 0)])
    anneau(OMBRE, 0.367, 0.435, haut, haut + 0.01)
    anneau(LUEUR, 0.433, 0.438, haut + 0.006, haut + 0.014)
    anneau(LUEUR, 0.364, 0.3685, haut - 0.018, haut - 0.013)
    rive = [(-0.27, -0.3), (-0.06, -0.43), (0.06, -0.43), (0.27, -0.3)]
    contour = [sur(a, 0.385) for a in reversed(angles)] + rive
    f.peau(PEINT, [[(x, y, z) for x, z in contour] for y in (0, haut * 0.82)])
    f.peinture = roche
    if f.loin:
        return
    anneau(COQUE, 0.367, 0.3705, haut + 0.009, haut + 0.02)
    for k in range(-6, 7):
        a = k * 0.1
        if abs(k) > 3:
            x, z = sur(a, 0.366)
            h = haut * (0.86 - 0.02 * abs(k))
            pied = [(-0.007, -0.01), (0.007, -0.01), (0.007, 0.028), (-0.007, 0.028)]
            tete = [(-0.005, -0.01), (0.005, -0.01), (0.005, 0.004), (-0.005, 0.004)]
            contrefort = [[(u, y, v) for u, v in c] for y, c in ((0, pied), (h, tete))]
            f.peau("#c3ccd0", contrefort, pose(x, 0, z, ry=-a))
        if k % 2 == 0:
            x, z = sur(a, 0.427)
            f.barre(GRIS, (x, haut, z), (x, haut + 0.036, z), 0.0016, 4)
            f.boule(AMBRE, x, haut + 0.038, z, 0.0035, 0.0035, 0.0035, 1, bosses=0)
    # Tour de prise d'eau dans la retenue
    x, z = sur(0.42, 0.475)
    f.tour(COQUE, [(0.017, 0.19), (0.015, 0.285)], x, 0, z, n=12)
    f.tour(VERRE, [(0.0165, 0.285), (0.0165, 0.3)], x, 0, z, n=12)
    f.tour(OMBRE, [(0.021, 0.3), (0.019, 0.305), (0.004, 0.314)], x, 0, z, n=12)
    x2, z2 = sur(0.42, 0.43)
    poutre(f, GRIS, (x, 0.262, z), (x2, 0.262, z2), 0.01, 0.005)


# Évacuateur de crue et son treuil : le barrage en a autant que de chutes
def vanne(f):
    haut = 0.25
    for c in (-1, 1):
        f.boite(GRIS, c * 0.036, 0, 0, 0.009, haut * 0.97, 0.03)
        f.boite(COQUE, c * 0.03, haut, -0.006, 0.008, 0.036, 0.012)
    f.boite(OMBRE, 0, haut * 0.94, 0, 0.084, 0.022, 0.026)
    f.boite("#f0b23c", 0, haut + 0.034, -0.006, 0.074, 0.009, 0.016, 0.001)


def vanne_zoom(f):
    f.tour("#59646a", [(0.005, -0.008), (0.005, 0.008)], 0, 0.297, -0.004, n=8, rz=TAU / 4)


# Prisme de contour [x, z], de y = 0 à y = h
def prisme(f, teinte, contour, h):
    f.peau(teinte, [[(x, y, z) for x, z in contour] for y in (0, h)])


# Terrain que la crue n'atteint pas, au ras du parvis hexagonal
def terrasse(niveau):
    def modeler(f):
        prisme(f, "#8fae5c", cote_rive(niveau, False), TERRASSES[niveau - 1])

    return modeler


# Eau de la crue, haute de 1 : la carte l'étire à mesure qu'elle monte. Un rien plus étroite que le
# parvis, sans quoi ses flancs et la margelle se confondraient
def crue(niveau):
    def modeler(f):
        prisme(f, ACCENT, cote_rive(niveau, True, 0.464), 1)

    return modeler


# Fiche géante branchée dans une prise murale. Le mur est à droite, le câble sort à gauche
def prise(f):
    y, orange = 0.085, "#f08a24"
    f.boite(COQUE, 0.0, 0, 0, 0.022, 0.17, 0.15, 0.006)
    f.tour(OMBRE, [(0.052, -0.013), (0.052, -0.009)], 0, y, 0, n=24, rz=TAU / 4)
    corps = [
        (0.012, 0.21),
        (0.017, 0.2),
        (0.02, 0.165),
        (0.043, 0.135),
        (0.047, 0.07),
        (0.047, 0.062),
    ]
    f.tour(orange, corps, 0, y, 0, n=20, rz=TAU / 4)
    for c in (-1, 1):
        f.barre("#c9b06a", (-0.066, y, c * 0.022), (-0.008, y, c * 0.022), 0.008, 10)
    # Câble souple, jusqu'au sol
    n = 4 if f.loin else 12
    points = []
    for k in range(n + 1):
        u = k / n
        points.append((-0.2 - 0.035 * math.sin(u * math.pi / 2), y * (1 - u) ** 1.6 + 0.008, 0))
    for a, b in pairwise(points):
        f.barre(SOMBRE, a, b, 0.009, 8)


# Chaufferie, dépoussiéreur, parc à charbon et convoyeur
def thermique(f):
    x, z = -0.1, -0.08
    f.boite(OMBRE, x, 0, z, 0.19, 0.014, 0.19)
    f.boite(COQUE, x, 0.014, z, 0.17, 0.25, 0.17, 0.003)
    for y in (0.05, 0.11, 0.17):
        f.boite(VERRE, x, y, z, 0.174, 0.032, 0.15)
        f.boite(AMBRE, x, y + 0.04, z, 0.175, 0.004, 0.175)
    n = 5 if f.loin else 12
    arc = [
        (-math.cos(k * math.pi / n) * 0.088, math.sin(k * math.pi / n) * 0.045)
        for k in range(n + 1)
    ]
    f.peau(COQUE, [[(u, 0.264 + h, z + v) for v, h in arc] for u in (x - 0.09, x + 0.09)])
    f.boite("#59727e", 0.035, 0.1, -0.1, 0.11, 0.06, 0.07, 0.002)
    f.boite(OMBRE, 0.035, 0, -0.1, 0.07, 0.07, 0.05)
    for k, (cx, cz, e) in enumerate([(-0.29, 0.1, 0.15), (-0.23, 0.19, 0.13), (-0.33, 0.02, 0.1)]):
        cime(f, "#2b2a2a", cx, 0, cz, e * 1.15, e * 0.5, k, relief=0.2)
    pied, tete = (-0.267, 0.052, 0.137), (-0.132, 0.178, -0.017)
    poutre(f, COQUE, pied, tete, 0.022, 0.022)
    for u, large in ((0.35, 0.008), (0.75, 0.008)):
        cx, cy, cz = (a + (b - a) * u for a, b in zip(pied, tete, strict=True))
        f.boite("#7e858a", cx, 0, cz, large, cy, large)
    if f.loin:
        return
    poutre(f, VERRE, pied, tete, 0.0235, 0.007)
    f.tour(
        "#7e858a",
        [(0.008, 0), (0.008, 0.02), (0.024, 0.045), (0.024, 0.052)],
        pied[0],
        0,
        pied[2],
        n=4,
    )
    # Nervures du bardage, tours d'escalier, extracteurs
    for k in range(8):
        u = (k / 7 - 0.5) * 0.15
        for c in (-1, 1):
            f.boite(GRIS, x + u, 0.014, z + c * 0.0865, 0.004, 0.246, 0.004)
    for c in (-1, 1):
        for d in (-0.045, 0.045):
            f.boite(GRIS, x + c * 0.092, 0, z + d, 0.012, 0.285, 0.008)
        for k in range(6):
            f.boite("#7e858a", x + c * 0.092, 0.03 + k * 0.048, z, 0.014, 0.004, 0.092)
            bas, haut = 0.034 + k * 0.048, 0.078 + k * 0.048
            sens = 0.04 if k % 2 else -0.04
            if k < 5:
                f.barre(
                    OMBRE,
                    (x + c * 0.096, bas, z - sens),
                    (x + c * 0.096, haut, z + sens),
                    0.0018,
                    3,
                )
    for k in range(4):
        f.tour(GRIS, [(0.009, 0.3), (0.009, 0.318), (0.012, 0.321)], x - 0.06 + k * 0.04, 0, z, n=8)
    # Trémies et conduites vers les cheminées
    for k in range(3):
        u = 0.035 + (k - 1) * 0.034
        coins = [(-1, -1), (1, -1), (1, 1), (-1, 1)]
        etages = [
            [(u + a * e, y, -0.1 + b * e * 1.7) for a, b in coins]
            for y, e in ((0.074, 0.005), (0.101, 0.016))
        ]
        f.peau(GRIS, etages)
        f.boite("#7f98a5", u, 0.159, -0.1, 0.024, 0.008, 0.05, 0.001)
    f.barre(GRIS, (0.085, 0.13, -0.11), (0.13, 0.13, -0.16), 0.016, 8)
    f.barre(GRIS, (0.085, 0.13, -0.095), (0.23, 0.13, -0.14), 0.013, 8)


# Table photovoltaïque de 0,08 sur 0,06, inclinée vers z
def panneau(f):
    def plan(teinte, x, dessus, z, sx, sy, sz):
        c, s = math.cos(0.5), math.sin(0.5)
        f.boite(teinte, x, 0.034 + dessus * c - z * s, dessus * s + z * c, sx, sy, sz, rx=0.5)

    plan("#234f7d", 0, 0, 0, 0.08, 0.004, 0.06)
    for x in (-0.028, 0.028):
        f.boite("#7e858a", x, 0, 0, 0.005, 0.034, 0.005)
    if f.loin:
        return
    plan(GRIS, 0, -0.002, 0, 0.083, 0.0045, 0.063)
    for k in range(1, 4):
        plan("#8fb0c9", (k - 2) * 0.02, 0.0038, 0, 0.0014, 0.0006, 0.058)
    plan("#8fb0c9", 0, 0.0038, 0, 0.078, 0.0006, 0.0014)
    f.barre("#7e858a", (-0.036, 0.03, 0), (0.036, 0.03, 0), 0.0025, 5)
    for x in (-0.028, 0.028):
        f.barre("#7e858a", (x, 0.012, 0), (x, 0.043, -0.02), 0.0015, 3)


# Digesteur de diamètre 1 : cuve basse sous une membrane tendue par des sangles
def digesteur(f):
    f.tour(OMBRE, [(0.53, 0), (0.53, 0.03)], n=24)
    f.tour(COQUE, [(0.5, 0.02), (0.5, 0.3)], n=24)
    f.tour(LUEUR, [(0.512, 0.255), (0.512, 0.28)], n=24)
    m = 3 if f.loin else 6
    arc = [
        (0.49 * math.cos(k * TAU / 4 / m), 0.3 + 0.31 * math.sin(k * TAU / 4 / m)) for k in range(m)
    ]
    f.tour(ACCENT, [*arc, (0.03, 0.61)], n=24)
    if f.loin:
        return
    f.tour(GRIS, [(0.515, 0.29), (0.515, 0.315), (0.48, 0.315), (0.48, 0.29)], n=24, ferme=True)
    for k in range(12):
        s, c = math.sin(k * TAU / 12), math.cos(k * TAU / 12)
        f.boite(GRIS, s * 0.502, 0.02, c * 0.502, 0.025, 0.24, 0.02, ry=k * TAU / 12)
        if k % 2 == 0:
            for (r, y), (r2, y2) in pairwise([*arc, (0.03, 0.61)]):
                bas, haut = (
                    (s * r * 1.01, y + 0.004, c * r * 1.01),
                    (s * r2 * 1.01, y2 + 0.004, c * r2 * 1.01),
                )
                f.barre("#dfe7d6", bas, haut, 0.007, 3)
    f.tour(GRIS, [(0.05, 0.6), (0.05, 0.63), (0.03, 0.645)], n=10)
    for a in (0.4, 2.3, 4.4):
        s, c = math.sin(a), math.cos(a)
        f.boite("#59727e", s * 0.53, 0.12, c * 0.53, 0.09, 0.09, 0.07, 0.008, ry=a)


# Balles de paille, bois et conduites de gaz
def biomasse(f):
    for k in range(9):
        x, y = -0.27 + k % 3 * 0.055, k // 6 * 0.03
        z = 0.06 + k // 3 % 2 * 0.05
        f.tour(
            "#d9b84f",
            [(0.021, y), (0.0232, y + 0.005), (0.0232, y + 0.025), (0.021, y + 0.03)],
            x,
            0,
            z,
            n=12,
        )
        if not f.loin:
            f.tour("#b8953a", [(0.0238, y + 0.013), (0.0238, y + 0.017)], x, 0, z, n=12)
            f.tour("#e6cb6e", [(0.013, y + 0.0295), (0.013, y + 0.0306)], x, 0, z, n=8)
    for rang in range(4):
        for k in range(4 - rang):
            y, z = 0.009 + rang * 0.0155, -0.08 + (k - (3 - rang) / 2) * 0.018
            f.barre("#6b4a2a", (-0.265, y, z), (-0.135, y, z), 0.009, 7)
            if not f.loin:
                f.barre("#c9a06a", (-0.2662, y, z), (-0.1338, y, z), 0.0065, 7)
    trajet = [(0.1, 0.012, -0.02), (0.1, 0.012, 0.035), (0.2, 0.012, 0.035), (0.2, 0.012, 0.11)]
    for a, b in pairwise(trajet):
        f.barre("#f0b23c", a, b, 0.0045, 6)
    if f.loin:
        return
    for x, _, z in trajet:
        f.boule("#f0b23c", x, 0.012, z, 0.0058, 0.0058, 0.0058, 1, bosses=0)
    f.boite(COQUE, 0.15, 0, 0.035, 0.03, 0.026, 0.022, 0.002)
    f.boite(LUEUR, 0.15, 0.018, 0.035, 0.031, 0.003, 0.023)


# Usine marémotrice : digue, pertuis entre piles profilées, portique de levage
def maree(f):
    coupe = [(-0.044, 0), (0.034, 0), (0.03, 0.07), (-0.03, 0.07)]
    f.peau(COQUE, [[(x, y, z) for z, y in coupe] for x in (-0.37, 0.37)])
    f.boite("#6d6a62", 0, 0.069, 0, 0.74, 0.005, 0.044)
    for c in (-1, 1):
        f.boite(GRIS, 0, 0.069, c * 0.0275, 0.74, 0.012, 0.004)
    for k in range(-6, 6):
        x = k * 0.064 + 0.03
        f.boite("#2f5f7a", x, 0, 0.032, 0.036, 0.046, 0.008)
    for k in range(-5, 6):
        pile = [(-0.007, 0.02), (0.007, 0.02), (0.007, 0.052), (0, 0.062), (-0.007, 0.052)]
        f.peau(GRIS, [[(k * 0.064 + x, y, z) for x, z in pile] for y in (0, 0.058)])
        if not f.loin:
            f.boite(COQUE, k * 0.064, 0.058, 0.04, 0.018, 0.006, 0.044, 0.001)
    if f.loin:
        return
    for k in range(-6, 6):
        x = k * 0.064 + 0.03
        for y in (0.014, 0.026, 0.038):
            f.boite("#4d8099", x, y, 0.0365, 0.034, 0.003, 0.003)
        f.boite(LUEUR, x, 0.05, 0.0335, 0.03, 0.003, 0.004)
    for k in range(9):
        f.boite("#e8eeee", (k - 4) * 0.08, 0.0738, 0, 0.03, 0.0006, 0.002)
    # Portique de levage au-dessus des vannes
    for x in (-0.2, -0.15):
        for z in (-0.026, 0.05):
            f.boite("#f0b23c", x, 0.06, z, 0.006, 0.075, 0.006)
        f.boite("#f0b23c", x, 0.132, 0.012, 0.007, 0.008, 0.088)
    f.boite("#f0b23c", -0.175, 0.138, 0.036, 0.06, 0.007, 0.012)
    f.boite(COQUE, -0.175, 0.145, 0.036, 0.024, 0.014, 0.018, 0.002)
    f.barre(SOMBRE, (-0.175, 0.085, 0.036), (-0.175, 0.14, 0.036), 0.0012, 3)
    for x in (-0.3, -0.08, 0.3):
        f.barre(GRIS, (x, 0.07, -0.026), (x, 0.112, -0.026), 0.0018, 4)
        f.boule(AMBRE, x, 0.114, -0.026, 0.004, 0.004, 0.004, 1, bosses=0)
    for x, z in ((-0.2, 0.2), (0.02, 0.26), (0.22, 0.19)):
        f.tour(
            "#c2571a", [(0.009, 0), (0.011, 0.006), (0.004, 0.012), (0.002, 0.028)], x, 0, z, n=8
        )
        f.boule(AMBRE, x, 0.031, z, 0.003, 0.003, 0.003, 1, bosses=0)


# Amphithéâtre sous sa verrière, bibliothèque en terrasses, bassin et mât
def passant(f):
    f.tour(ACCENT, [(0.0028, 0), (0.0048, 0.007), (0.0042, 0.015), (0.0018, 0.018)], n=7)
    if not f.loin:
        f.boule("#d9b48f", 0, 0.0215, 0, 0.0042, 0.0045, 0.0042, 1, bosses=0)


BRIQUE, BRIQUE_SOMBRE = "#9a5a44", "#7d4736"


# Pan de mur en ruine : une hauteur par tronçon, les tronçons de `baies` sont percés
def ruine(f, a, b, hauteurs, baies=()):
    (x0, z0), (x1, z1) = a, b
    n, long = len(hauteurs), math.hypot(x1 - x0, z1 - z0)
    angle = -math.atan2(z1 - z0, x1 - x0)
    for k, h in enumerate(hauteurs):
        u = (k + 0.5) / n
        x, z, pas = x0 + (x1 - x0) * u, z0 + (z1 - z0) * u, long / n + 0.0005
        if k in baies:
            f.boite(BRIQUE, x, 0, z, pas, 0.03, 0.012, ry=angle)
            f.boite(BRIQUE, x, 0.078, z, pas, h - 0.078, 0.012, ry=angle)
            if not f.loin:
                f.boite("#c9b79a", x, 0.029, z, pas, 0.004, 0.016, ry=angle)
                f.boite(SOMBRE, x, 0.033, z, 0.002, 0.045, 0.003, ry=angle)
        else:
            f.boite(BRIQUE, x, 0, z, pas, h, 0.012, ry=angle)
            if not f.loin:
                f.boite(BRIQUE_SOMBRE, x, 0, z, pas, 0.012, 0.016, ry=angle)


# Usine à l'abandon : murs éventrés, toiture à demi tombée, gravats
def friche(f):
    ruine(
        f,
        (-0.29, -0.13),
        (0.05, -0.13),
        [0.11, 0.11, 0.11, 0.112, 0.11, 0.1, 0.11, 0.09, 0.112, 0.13],
        (1, 3, 6, 8),
    )
    ruine(f, (-0.285, -0.13), (-0.285, 0.07), [0.1, 0.1, 0.1, 0.09, 0.074, 0.05], (1, 3))
    ruine(f, (0.045, -0.13), (0.045, 0.012), [0.13, 0.124, 0.1, 0.07, 0.03])
    ruine(f, (-0.28, 0.07), (-0.14, 0.07), [0.07, 0.062, 0.03, 0.048, 0.02])
    ruine(f, (-0.06, 0.07), (0.045, 0.07), [0.03, 0.1, 0.1, 0.06, 0.066], (2,))

    def scie(z0, z1, ou=None):
        coupe = [(-0.04, 0), (-0.04, 0.045), (-0.034, 0.045), (0.04, 0.004), (0.04, 0)]
        f.peau("#6b5f58", [[(x, y, z) for x, y in coupe] for z in (z0, z1)], ou)

    scie(-0.095, 0.095, pose(-0.24, 0.1, -0.05))
    scie(-0.095, 0.0, pose(-0.16, 0.1, -0.05))
    scie(-0.045, 0.045, pose(-0.15, 0.022, 0.0, rx=0.12, rz=-0.5))
    fut = [(0.034, 0), (0.034, 0.02), (0.029, 0.024), (0.021, 0.27), (0.025, 0.275), (0.025, 0.287)]
    f.tour("#8f4f3c", fut, 0.2, 0, -0.14, n=12)
    abri = pose(0.2, 0, 0.1, ry=0.5)
    murs = [(-0.08, -0.05), (0.08, -0.05), (0.08, 0.05), (-0.08, 0.05)]
    f.peau("#a3917a", [[(x, y, z) for x, z in murs] for y in (0, 0.06)], abri)
    toit = [(-0.06, 0.058), (0.06, 0.058), (0.06, 0.062), (0, 0.092), (-0.06, 0.062)]
    f.peau("#7a4a3a", [[(x, y, z) for z, y in toit] for x in (-0.09, 0.09)], abri)
    for k in range(6 if f.loin else 22):
        u, v = (k * 0.618) % 1, (k * 0.414 + 0.2) % 1
        teinte = (BRIQUE, "#8b8271", "#77695a")[k % 3]
        r = 0.009 + 0.008 * ((k * 0.73) % 1)
        f.boule(
            teinte, -0.3 + u * 0.4, r * 0.4, 0.09 + v * 0.13, r, r * 0.75, r * 0.9, k, bosses=0.6
        )
    if f.loin:
        return
    # Verrières brisées, fermes et poteaux restés debout
    for k in range(6):
        f.boite("#8b7d74", -0.281, 0.104, -0.135 + k * 0.034, 0.003, 0.038, 0.003)
    for x in (-0.12, -0.06, 0):
        f.boite("#5e4338", x, 0.1, -0.05, 0.006, 0.007, 0.16 if x else 0.09)
        f.boite("#5e4338", x, 0, -0.03, 0.007, 0.1, 0.007)
    f.barre("#5e4338", (-0.06, 0.1, 0.03), (0.0, 0.004, 0.05), 0.003, 4)
    f.barre("#5e4338", (0.0, 0.1, -0.02), (0.03, 0.01, 0.03), 0.003, 4)
    for y in (0.09, 0.17, 0.24):
        r = 0.0295 - y * 0.031
        f.tour("#6b3f32", [(r + 0.002, y), (r + 0.002, y + 0.007)], 0.2, 0, -0.14, n=12)
    f.tour(SOMBRE, [(0.019, 0.286), (0.019, 0.2885)], 0.2, 0, -0.14, n=10)
    for a, h in ((0.3, 0.008), (1.4, 0.014), (2.2, 0.006), (3.9, 0.011)):
        f.boite(
            "#8f4f3c",
            0.2 + math.sin(a) * 0.021,
            0.286,
            -0.14 + math.cos(a) * 0.021,
            0.012,
            h,
            0.007,
            ry=a,
        )

    # Abri : porte arrachée, planches clouées
    def contre(teinte, x, y, sx, sy, **tours):
        p = abri @ Vector((x, y, 0.0515))
        f.boite(teinte, p.x, p.y, p.z, sx, sy, 0.004, ry=0.5, **tours)

    contre(SOMBRE, -0.035, 0, 0.028, 0.042)
    contre(SOMBRE, 0.035, 0.022, 0.034, 0.022)
    for y, a in ((0.024, 0.12), (0.034, -0.1)):
        p = abri @ Vector((0.035, y, 0.054))
        f.boite("#b08a5a", p.x, p.y, p.z, 0.042, 0.006, 0.002, ry=0.5, rz=a)
    # Fûts et broussailles
    for x, z in ((0.1, 0.17), (0.122, 0.178), (0.108, 0.193)):
        f.tour("#8f5a35", [(0.009, 0), (0.009, 0.024)], x, 0, z, n=10)
        f.tour("#6d4327", [(0.0096, 0.011), (0.0096, 0.0135)], x, 0, z, n=10)
    for k in range(12):
        u, v = (k * 0.618 + 0.3) % 1, (k * 0.37) % 1
        e = 0.011 + 0.008 * v
        f.boule(
            "#7d8a45", -0.27 + u * 0.3, e * 0.4, -0.1 + v * 0.15, e, e * 0.8, e, k + 3, bosses=0.5
        )


# Site Seveso : sphères de gaz, colonnes, tuyauteries. La flamme de la torchère est à part
def seveso(f):
    m = 5 if f.loin else 10
    for x, z in ((-0.24, 0.1), (-0.1, 0.15), (-0.23, 0.25)):
        boule = [
            (0.06 * math.sin(k * math.pi / m), 0.075 - 0.06 * math.cos(k * math.pi / m))
            for k in range(m + 1)
        ]
        f.tour(COQUE, boule, x, 0, z, n=18)
        f.tour(AMBRE, [(0.0615, 0.0725), (0.0615, 0.0775)], x, 0, z, n=18)
        jambes = 4 if f.loin else 8
        for k in range(jambes):
            s, c = math.sin(k * TAU / jambes) * 0.053, math.cos(k * TAU / jambes) * 0.053
            f.barre("#7e858a", (x + s, 0, z + c), (x + s, 0.07, z + c), 0.0032, 5)
            if not f.loin:
                s2, c2 = math.sin((k + 1) * TAU / 8) * 0.053, math.cos((k + 1) * TAU / 8) * 0.053
                bas, haut = (0.006, 0.05) if k % 2 else (0.05, 0.006)
                f.barre("#7e858a", (x + s, bas, z + c), (x + s2, haut, z + c2), 0.0011, 3)
        if not f.loin:
            f.tour(GRIS, [(0.012, 0.133), (0.012, 0.142), (0.006, 0.147)], x, 0, z, n=8)
            f.barre(GRIS, (x, 0.143, z), (x + 0.03, 0.143, z), 0.0018, 4)
            f.barre(GRIS, (x + 0.03, 0.143, z), (x + 0.066, 0.0, z), 0.0018, 4)
    for x, z, d, h in (
        (-0.02, -0.17, 0.045, 0.32),
        (0.06, -0.2, 0.035, 0.26),
        (0.12, -0.15, 0.05, 0.22),
        (-0.09, -0.2, 0.035, 0.2),
    ):
        r = d / 2
        f.tour(OMBRE, [(r * 1.3, 0), (r * 1.3, 0.008), (r * 1.05, 0.02)], x, 0, z, n=14)
        f.tour(
            COQUE,
            [(r, 0.01), (r, h), (r * 0.8, h + r * 0.35), (r * 0.3, h + r * 0.5)],
            x,
            0,
            z,
            n=14,
        )
        for k in range(1, math.ceil(h / 0.06)):
            y = k * 0.06
            f.tour("#c2571a", [(d * 0.7, y), (d * 0.7, y + 0.004)], x, 0, z, n=14)
            if not f.loin:
                lisse = [
                    (d * 0.7, y + 0.014),
                    (d * 0.7, y + 0.016),
                    (d * 0.66, y + 0.016),
                    (d * 0.66, y + 0.014),
                ]
                f.tour("#c2571a", lisse, x, 0, z, n=14, ferme=True)
                for j in range(5):
                    s, c = math.sin(j * TAU / 5) * d * 0.68, math.cos(j * TAU / 5) * d * 0.68
                    f.barre("#c2571a", (x + s, y, z + c), (x + s, y + 0.015, z + c), 0.0008, 3)
        if not f.loin:
            f.barre(GRIS, (x + r * 1.12, 0.01, z), (x + r * 1.12, h + 0.012, z), 0.0024, 5)
            f.barre(GRIS, (x + r * 1.12, h + 0.012, z), (x, h + 0.012, z), 0.0024, 5)
            f.barre(GRIS, (x, 0.03, z + r), (x, 0.055, -0.05), 0.0028, 5)
    # Rack : portiques et six conduites
    for y in (0.056, 0.081):
        for z in (-0.05, -0.03, -0.01):
            f.barre("#c2571a" if y > 0.06 else "#9fa8ab", (-0.3, y, z), (0.3, y, z), 0.0048, 7)
    for k in range(-4, 5):
        for z in (-0.06, 0):
            f.boite("#6d6a62", k * 0.07, 0, z, 0.006, 0.088, 0.006)
        if not f.loin:
            for y in (0.046, 0.071):
                f.boite("#6d6a62", k * 0.07, y, -0.03, 0.006, 0.005, 0.064)
    if f.loin:
        return
    for x, z in ((-0.24, 0.045), (-0.1, 0.095), (0.17, 0.05), (0.1, 0.205)):
        f.barre("#9fa8ab", (x, 0.056, -0.01), (x, 0.056, 0.02), 0.0036, 6)
        f.barre("#9fa8ab", (x, 0.056, 0.02), (x, 0.012, 0.02), 0.0036, 6)
        f.barre("#9fa8ab", (x, 0.012, 0.02), (x, 0.012, z), 0.0036, 6)
        f.tour("#c2571a", [(0.007, 0.026), (0.007, 0.029)], x, 0, 0.02, n=8)


# Langue de feu, pied à l'origine : la carte la fait vaciller et tourner
def flamme(f):
    def langue(teinte, r, h, tors, cotes):
        n = 5 if f.loin else 8
        contours = []
        for u, e in ((0, 0.45), (0.16, 1), (0.38, 0.86), (0.62, 0.5), (0.84, 0.2), (1, 0.02)):
            tour = [k * TAU / n + u * tors for k in range(n)]
            rayons = [r * e * (1 + cotes * (k % 2)) for k in range(n)]
            contours.append(
                [
                    (math.sin(a) * q, h * u, math.cos(a) * q)
                    for a, q in zip(tour, rayons, strict=True)
                ]
            )
        f.peau(teinte, contours)

    langue("*#ff8a24", 0.0145, 0.074, 2.2, 0.0 if f.loin else 0.3)
    langue("*#ffd257", 0.0168, 0.03, -1.4, 0.0)


# Entrée d'autoroute : glissières, portiques de signalisation et péage.
# Les chaussées viennent de la carte
def autoroute(f):
    muret = [
        (-0.007, 0),
        (0.007, 0),
        (0.0045, 0.008),
        (0.0025, 0.021),
        (-0.0025, 0.021),
        (-0.0045, 0.008),
    ]
    f.peau(GRIS, [[(x, y + 0.004, z - 0.05) for z, y in muret] for x in (-0.38, 0.38)])
    for x in (-0.28, 0.28):
        for z in (-0.17, 0.07):
            f.tour(COQUE, [(0.0075, 0), (0.005, 0.01), (0.004, 0.155)], x, 0, z, n=8)
        f.boite("#2f6fa8", x, 0.112, -0.1, 0.006, 0.044, 0.075)
        f.boite("#2f6fa8", x, 0.112, 0.0, 0.006, 0.044, 0.075)
        for y in (0.13, 0.15):
            f.boite(COQUE, x, y, -0.05, 0.004, 0.004, 0.24)
    # Péage : îlots, cabines, auvent
    for x in (0, 0.07, 0.14, 0.21):
        f.boite("#c3ccd0", x, 0, 0.24, 0.016, 0.009, 0.12)
        f.boite(COQUE, x, 0.009, 0.24, 0.013, 0.03, 0.03, 0.001)
        f.boite(AMBRE, x + 0.024, 0.022, 0.2, 0.036, 0.0035, 0.0035)
        f.boite(OMBRE, x, 0.009, 0.2, 0.008, 0.018, 0.008)
        for z in (0.195, 0.285):
            f.barre(COQUE, (x, 0.009, z), (x, 0.076, z), 0.0032, 6)
    n = 4 if f.loin else 10
    dessus = [
        (0.24 - 0.068 * math.cos(k * math.pi / n), 0.076 + 0.015 * math.sin(k * math.pi / n))
        for k in range(n + 1)
    ]
    f.peau(
        COQUE,
        [[(x, y, z) for z, y in [*dessus, (0.308, 0.07), (0.172, 0.07)]] for x in (-0.042, 0.252)],
    )
    f.boite(LUEUR, 0.105, 0.0705, 0.24, 0.296, 0.004, 0.138)
    if f.loin:
        return
    for k in range(5):
        x = -0.035 + k * 0.07
        f.peau(
            GRIS,
            [
                [
                    (u, y + 0.0015, z)
                    for z, y in [*dessus, *reversed([(a, b - 0.003) for a, b in dessus])]
                ]
                for u in (x - 0.002, x + 0.002)
            ],
        )
    for k, x in enumerate((0.035, 0.105, 0.175)):
        f.boite(SOMBRE, x, 0.058, 0.172, 0.018, 0.011, 0.003)
        f.boite(LUEUR if k % 2 == 0 else AMBRE, x, 0.0605, 0.17, 0.008, 0.006, 0.002)
    for x in (0, 0.07, 0.14, 0.21):
        f.boite(VERRE, x, 0.021, 0.24, 0.0138, 0.012, 0.024)
        f.boite("#f0b23c", x, 0, 0.183, 0.012, 0.014, 0.008, 0.001)
    # Panneaux : cadre, flèches de direction et treillis
    fleche = [(-0.003, 0.118), (0.003, 0.118), (0.003, 0.136), (0.009, 0.136), (0, 0.149)]
    fleche += [(-0.009, 0.136), (-0.003, 0.136)]
    for x in (-0.28, 0.28):
        for z in (-0.1, 0):
            f.boite(COQUE, x, 0.1105, z, 0.0045, 0.047, 0.078)
            for dz in (-0.019, 0.019):
                f.peau(
                    COQUE,
                    [[(u, y, z + dz + w) for w, y in fleche] for u in (x - 0.0038, x + 0.0038)],
                )
        for k in range(8):
            a, b = -0.165 + k * 0.029, -0.165 + (k + 1) * 0.029
            y, y2 = (0.132, 0.152) if k % 2 else (0.152, 0.132)
            f.barre(COQUE, (x, y, a), (x, y2, b), 0.0013, 3)
    # Glissières, interrompues devant la bretelle, et candélabres du terre-plein
    for z, x0, x1 in ((-0.142, -0.37, 0.37), (0.042, -0.37, -0.15), (0.042, 0.0, 0.37)):
        f.boite(GRIS, (x0 + x1) / 2, 0.01, z, x1 - x0, 0.007, 0.002)
        n = round((x1 - x0) / 0.045)
        for k in range(n + 1):
            f.boite(OMBRE, x0 + (x1 - x0) * k / n, 0, z, 0.0025, 0.015, 0.0025)
    for x in (-0.18, -0.02, 0.14):
        f.barre(GRIS, (x, 0.02, -0.05), (x, 0.1, -0.05), 0.0018, 5)
        for c in (-1, 1):
            f.barre(GRIS, (x, 0.099, -0.05), (x, 0.104, -0.05 + c * 0.026), 0.0013, 3)
            f.boite(AMBRE, x, 0.102, -0.05 + c * 0.03, 0.006, 0.0025, 0.013)


# --- Entreprise du visiteur ---------------------------------------------------------------------

BLANC, FACADE, SERRE, JARDIN = "#f6f3ea", "%#2f6f8f", "%#bfe6f2", "#5f9a3c"
TOUR = (-0.13, -0.1)
PIED, ETAGE, ETAGES = 0.047, 0.082, 13


# Hexagone aux angles abattus, élargi à mi-hauteur et tourné de 5° par étage
def plan_de_tour(niveau, y, marge=0.0):
    r = (0.27 + 0.07 * math.sin(math.pi * min(1, niveau / (ETAGES - 1)))) / 2 + marge
    points = []
    for k in range(6):
        for biais in (-0.13, 0.13):
            a = k * TAU / 6 + biais + niveau * 0.087
            points.append((TOUR[0] + math.sin(a) * r, y, TOUR[1] + math.cos(a) * r))
    return points


def arbre_rond(f, x, y, z, e, graine):
    f.barre("#6b4f2a", (x, y, z), (x, y + 0.07 * e, z), 0.007 * e, 5)
    f.boule("#3f8a3f", x, y + 0.095 * e, z, 0.046 * e, 0.043 * e, 0.046 * e, graine)
    f.boule("#4f9a45", x + 0.026 * e, y + 0.08 * e, z + 0.016 * e, 0.03 * e, 0.027 * e, 0.03 * e, 3)


# y = 0 sous le socle ; le halo se place à part, sur l'axe de la tour
def entreprise(f):
    f.tour(ACCENT, [(0.5, 0), (0.5, 0.029), (0.488, 0.035)], n=6)
    # Des anneaux dans le parvis : sans eux, l'ombre du bord s'étale jusqu'au centre
    parvis = [(0.47, 0.034), *((r, 0.047) for r in (0.47, 0.44, 0.34, 0.22, 0.1))]
    f.tour("#e6e1d2", parvis, n=6)
    f.tour(BLANC, [(0.484, 0.034), (0.484, 0.056), (0.466, 0.056), (0.466, 0.034)], n=6, ferme=True)
    for r in (0.4, 0.3):
        f.tour(
            "#cfc8b4",
            [(r, 0.047), (r, 0.0485), (r - 0.006, 0.0485), (r - 0.006, 0.047)],
            n=6,
            ferme=True,
        )

    # Façade continue d'un étage à l'autre, dalles débordantes, montants qui suivent la vrille
    x0, z0 = TOUR
    for k in range(ETAGES):
        y = PIED + k * ETAGE
        f.peau(FACADE, [plan_de_tour(k, y), plan_de_tour(k + 1, y + ETAGE - 0.014)])
        terrasse = k % 4 == 3
        marge = 0.03 if terrasse else 0.018
        haut = y + ETAGE
        f.peau(
            BLANC,
            [
                plan_de_tour(k + 1, haut - 0.015, marge - 0.006),
                plan_de_tour(k + 1, haut - 0.01, marge),
                plan_de_tour(k + 1, haut - 0.002, marge),
            ],
        )
        if terrasse:
            niveaux = ((haut - 0.003, 0.003), (haut + 0.006, 0.005))
            f.peau(JARDIN, [plan_de_tour(k + 1, v, marge - m) for v, m in niveaux])
            for j in range(6):
                a = j * TAU / 6 + (k + 1) * 0.087 + 0.52
                r = 0.158
                f.boule(
                    JARDIN,
                    x0 + math.sin(a) * r,
                    haut + 0.01,
                    z0 + math.cos(a) * r,
                    0.017,
                    0.016,
                    0.017,
                    j + k,
                )
        bas, dessus = plan_de_tour(k, y, 0.003), plan_de_tour(k + 1, haut - 0.014, 0.003)
        for j in range(0, 12, 2):
            for a, b in ((bas[j], dessus[j]), (bas[j + 1], dessus[j + 1])):
                f.barre(BLANC, a, b, 0.0034, 3)
    # Entrée : auvent et portes vers le bassin
    f.boite(BLANC, x0, 0.047, z0 + 0.135, 0.085, 0.052, 0.045, 0.004)
    f.boite(FACADE, x0, 0.05, z0 + 0.158, 0.062, 0.04, 0.002)
    f.boite(ACCENT, x0, 0.098, z0 + 0.15, 0.105, 0.007, 0.075, 0.002)

    # Couronne, puis cercle et antenne à la couleur de la décision, lisibles de loin
    toit = PIED + ETAGES * ETAGE
    f.tour(
        ACCENT,
        [(0.1, toit - 0.002), (0.1, toit + 0.018), (0.09, toit + 0.022)],
        x0,
        0,
        z0,
        n=6,
        ry=1.13,
    )
    f.tour(
        BLANC,
        [(0.06, toit + 0.02), (0.052, toit + 0.06), (0.03, toit + 0.07)],
        x0,
        0,
        z0,
        n=6,
        ry=1.13,
    )
    cercle = [(0.112, 0.04), (0.112, 0.058), (0.097, 0.058), (0.097, 0.04)]
    f.tour(SIGNAL, [(r, toit + y) for r, y in cercle], x0, 0, z0, n=30, ferme=True)
    for k in range(6):
        a = k * TAU / 6 + 1.13
        s, c = math.sin(a), math.cos(a)
        f.barre(
            BLANC,
            (x0 + s * 0.09, toit + 0.018, z0 + c * 0.09),
            (x0 + s * 0.102, toit + 0.046, z0 + c * 0.102),
            0.003,
            4,
        )
    fleche = [(0.027, toit + 0.066), (0.016, toit + 0.17), (0.008, toit + 0.36)]
    f.tour(SIGNAL, fleche, x0, 0, z0, n=12)
    for y, r in ((0.13, 0.034), (0.2, 0.027), (0.27, 0.021)):
        f.tour(SIGNAL, [(r, toit + y), (r, toit + y + 0.011)], x0, 0, z0, n=16)
    f.boule(SIGNAL, x0, toit + 0.375, z0, 0.031, 0.031, 0.031, 1, finesse=2, bosses=0)

    # Serre : verrière sur nervures, jardin dedans
    x1, z1 = 0.22, 0.14
    f.tour(BLANC, [(0.2, 0.046), (0.2, 0.07), (0.194, 0.077)], x1, 0, z1, n=36)
    f.tour(JARDIN, [(0.18, 0.076), (0.18, 0.083)], x1, 0, z1, n=30)
    couronne = [(0.202, 0.074), (0.202, 0.085), (0.187, 0.085), (0.187, 0.074)]
    f.tour(ACCENT, couronne, x1, 0, z1, n=36, ferme=True)
    arc = [
        (0.19 * math.cos(a), 0.078 + 0.17 * math.sin(a)) for a in (k * TAU / 20 for k in range(6))
    ]
    f.tour(SERRE, arc, x1, 0, z1, n=28)
    for k in range(8):
        s, c = math.sin(k * TAU / 8), math.cos(k * TAU / 8)
        for (r, y), (r2, y2) in pairwise(arc):
            f.barre(BLANC, (x1 + s * r, y, z1 + c * r), (x1 + s * r2, y2, z1 + c * r2), 0.0028, 3)
    f.tour(ACCENT, [(0.022, 0.244), (0.022, 0.25), (0.012, 0.256)], x1, 0, z1, n=12)
    for x, z, e, graine in (
        (-0.05, 0.02, 1.1, 2),
        (0.06, -0.04, 0.85, 4),
        (0.03, 0.07, 0.7, 6),
        (-0.04, -0.09, 0.6, 8),
    ):
        arbre_rond(f, x1 + x, 0.082, z1 + z, e, graine)

    # Passerelle vitrée entre la tour et la serre
    dx, dz = x1 - x0, z1 - z0
    angle, milieu, long = (
        -math.atan2(dz, dx),
        ((x0 + x1) / 2, (z0 + z1) / 2),
        math.hypot(dx, dz) - 0.2,
    )
    f.boite(FACADE, milieu[0], 0.212, milieu[1], long, 0.026, 0.031, ry=angle)
    for y in (0.205, 0.237):
        f.boite(BLANC, milieu[0], y, milieu[1], long + 0.004, 0.007, 0.04, 0.0015, ry=angle)
    for k in range(6):
        u = (k / 5 - 0.5) * long
        f.boite(
            BLANC,
            milieu[0] + u * math.cos(angle),
            0.211,
            milieu[1] - u * math.sin(angle),
            0.004,
            0.027,
            0.034,
            ry=angle,
        )

    # Aire de drones et son drone posé
    x, z = -0.33, 0.14
    f.tour(BLANC, [(0.02, 0.046), (0.009, 0.075), (0.009, 0.21), (0.03, 0.245)], x, 0, z, n=12)
    f.tour(BLANC, [(0.07, 0.243), (0.076, 0.257), (0.064, 0.257), (0.03, 0.257)], x, 0, z, n=6)
    bord = [(0.078, 0.25), (0.078, 0.263), (0.07, 0.263), (0.07, 0.25)]
    f.tour(ACCENT, bord, x, 0, z, n=6, ferme=True)
    f.tour(
        ACCENT,
        [(0.04, 0.256), (0.04, 0.2585), (0.035, 0.2585), (0.035, 0.256)],
        x,
        0,
        z,
        n=20,
        ferme=True,
    )
    f.boite(BLANC, x, 0.265, z, 0.026, 0.011, 0.016, 0.003)
    for sx in (-1, 1):
        for sz in (-1, 1):
            f.barre(OMBRE, (x, 0.272, z), (x + sx * 0.024, 0.274, z + sz * 0.02), 0.0016, 4)
            f.tour(
                SOMBRE, [(0.0115, 0.2745), (0.0115, 0.2765)], x + sx * 0.024, 0, z + sz * 0.02, n=10
            )

    # Bassin, bancs et arbres du parvis
    f.tour(
        "#2c86b4",
        [(0.098, 0.046), *((r, 0.054) for r in (0.098, 0.088, 0.04))],
        -0.12,
        0,
        0.29,
        n=6,
    )
    margelle = [(0.108, 0.046), (0.108, 0.061), (0.096, 0.061), (0.096, 0.046)]
    f.tour(BLANC, margelle, -0.12, 0, 0.29, n=6, ferme=True)
    for k in range(4):
        a = -0.6 + k * 0.4
        f.boite(
            "#c9a86a",
            0.03 + math.sin(a) * 0.05,
            0.047,
            0.27 + math.cos(a) * 0.05 - 0.03 * k,
            0.03,
            0.009,
            0.01,
            0.0015,
            ry=a,
        )
    for x, z, e, graine in (
        (-0.26, 0.24, 0.9, 2),
        (0.05, 0.38, 0.85, 4),
        (-0.36, -0.14, 0.9, 6),
        (0.36, -0.12, 0.85, 8),
        (0.12, -0.33, 0.9, 10),
    ):
        f.tour("#cfc8b4", [(0.022 * e, 0.046), (0.022 * e, 0.053)], x, 0, z, n=10)
        arbre_rond(f, x, 0.05, z, e, graine)


# Tourne autour de z, comme le rotor. Trois nacelles rendent la rotation lisible
def entreprise_halo(f):
    incline = Matrix.Rotation(0.2, 4, "X")
    n = 48
    coupe = [(0.249, -0.0065), (0.267, -0.0065), (0.271, 0), (0.267, 0.0065), (0.249, 0.0065)]
    contours = [
        [(math.cos(k * TAU / n) * r, math.sin(k * TAU / n) * r, z) for r, z in coupe]
        for k in range(n + 1)
    ]
    f.peau(SIGNAL, contours, incline, bouts=False)
    for k in range(3):
        nacelle = incline @ Matrix.Rotation(k * TAU / 3, 4, "Z") @ Matrix.Translation((0.26, 0, 0))
        etapes = [(-0.034, 0.005), (-0.024, 0.0125), (0.024, 0.0125), (0.034, 0.005)]
        for teinte, e in ((BLANC, 1.0), (FACADE, 1.04)):
            choix = etapes if teinte == BLANC else [(-0.018, 0.0125), (0.018, 0.0125)]
            f.peau(
                teinte,
                [
                    [
                        (math.cos(j * TAU / 8) * r * e, y, math.sin(j * TAU / 8) * r * e)
                        for j in range(8)
                    ]
                    for y, r in choix
                ],
                nacelle,
            )


# --- Hiérarchie et enseignes : ce qui dit le niveau d'une tuile et son sujet -------------------


# Gradin glissé sous le socle : un par niveau au-dessus du premier
def socle_gradin(f):
    f.tour("#8f8a78", [(0.474, 0), (0.474, 0.02)], n=6)
    f.tour(ACCENT, [(0.5, 0.018), (0.5, 0.068), (0.49, 0.075)], n=6)


def balise(f):
    f.tour(COQUE, [(0.013, 0), (0.007, 0.012), (0.005, 0.085)], n=10)
    f.tour(ACCENT, [(0.009, 0.05), (0.009, 0.066)], n=10)
    f.boule(AMBRE, 0, 0.095, 0, 0.012, 0.012, 0.012, 1, finesse=2, bosses=0)


# Silhouette [x, y] découpée dans une plaque, face à z
def decoupe(f, teinte, points, ep, y=0.0):
    f.peau(teinte, [[(a, b + y, z) for a, b in points] for z in (-ep, ep)])


HAUT_ENSEIGNE = 0.33


# Médaillon sur son mât, au liseré de la tuile : chaque enseigne y découpe son signe
def medaillon(f, fond=COQUE):
    f.tour(OMBRE, [(0.03, 0), (0.03, 0.008), (0.009, 0.016), (0.008, HAUT_ENSEIGNE - 0.12)], n=14)
    tours = {"y": HAUT_ENSEIGNE, "rx": TAU / 4}
    f.tour(fond, [(0.126, -0.012), (0.126, 0.012)], n=36, **tours)
    bord = [(0.142, -0.017), (0.142, 0.017), (0.124, 0.017), (0.124, -0.017)]
    f.tour(ACCENT, bord, n=36, ferme=True, **tours)


def enseigne_reseau(f):
    medaillon(f, "#26323b")
    eclair = [(0.03, 0.1), (-0.055, -0.012), (-0.006, -0.012), (-0.03, -0.1), (0.055, 0.02)]
    decoupe(f, "*#ffc93a", [*eclair, (0.006, 0.02)], 0.022, HAUT_ENSEIGNE)


# Usine à toit en dents de scie et sa cheminée : le panneau d'entrée d'une zone d'activité
def enseigne_zone(f):
    medaillon(f, "#ffffff")
    usine = [(-0.085, -0.05), (0.085, -0.05), (0.085, 0.0), (0.04, 0.036), (0.04, 0.0)]
    usine += [(-0.002, 0.036), (-0.002, 0.0), (-0.04, 0.036), (-0.046, 0.075), (-0.068, 0.075)]
    decoupe(f, "#3f5b78", [*usine, (-0.075, 0.0), (-0.085, 0.0)], 0.02, HAUT_ENSEIGNE)
    for x in (-0.045, 0, 0.045):
        f.boite("#ffffff", x, HAUT_ENSEIGNE - 0.034, 0, 0.022, 0.018, 0.043)


def triangle(f):
    f.tour(OMBRE, [(0.03, 0), (0.03, 0.008), (0.009, 0.016), (0.008, 0.2)], n=14)
    for teinte, r, ep in ((SOMBRE, 0.17, 0.012), ("#ffc93a", 0.142, 0.017)):
        # Coins arrondis de près seulement
        points = []
        for k in range(3):
            a = k * TAU / 3
            for da in (0,) if f.loin else (-0.12, -0.04, 0.04, 0.12):
                points.append((math.sin(a + da) * r, math.cos(a + da) * r))
        decoupe(f, teinte, points, ep, 0.28)


def enseigne_danger(f):
    triangle(f)
    feu = [(-0.01, 0.075), (0.012, 0.045), (0.02, 0.018), (0.032, 0.03), (0.046, -0.01)]
    feu += [(0.038, -0.045), (0.016, -0.06), (-0.018, -0.06), (-0.042, -0.042), (-0.046, -0.008)]
    feu += [(-0.03, 0.022), (-0.02, 0.01), (-0.012, 0.035)]
    decoupe(f, SOMBRE, feu, 0.022, 0.28)
    coeur = [(0, 0.004), (0.016, -0.022), (0.012, -0.046), (-0.012, -0.046), (-0.017, -0.024)]
    decoupe(f, "#e2491f", coeur, 0.025, 0.28)


def enseigne_eau(f):
    medaillon(f, "#ffffff")
    n = 8 if f.loin else 22
    goutte = [(0, 0.092)]
    for k in range(n + 1):
        a = TAU * 0.13 + k * TAU * 0.74 / n
        goutte.append((math.sin(a) * 0.056, math.cos(a) * 0.056 - 0.024))
    decoupe(f, "#2380a6", goutte, 0.021, HAUT_ENSEIGNE)


# Goutte barrée : l'usage de l'eau est limité
def enseigne_eau_limitee(f):
    enseigne_eau(f)
    barre = [(-0.088, 0.074), (-0.074, 0.088), (0.088, -0.074), (0.074, -0.088)]
    decoupe(f, "#d2321e", barre, 0.026, HAUT_ENSEIGNE)


PIERRE, PIERRE_CLAIRE, ZINC = "#e4dac4", "#f7f2e6", "#7fb5a2"
# Axe du dôme, en arrière du portique
DOME = -0.03


# Fût galbé entre une base et un chapiteau carré
def colonne(f, x, y, z, h, r, n=12):
    fut = [(r * 1.35, 0), (r * 1.35, h * 0.04), (r, h * 0.07), (r * 0.82, h * 0.9)]
    f.tour(PIERRE_CLAIRE, [*fut, (r * 1.25, h * 0.96)], x, y, z, n=n)
    if not f.loin:
        f.boite(PIERRE_CLAIRE, x, y + h * 0.955, z, r * 2.9, h * 0.045, r * 2.9)


def arc_du_dome(n):
    return [
        (0.083 * math.cos(k * TAU / 4 / n), 0.318 + 0.098 * math.sin(k * TAU / 4 / n))
        for k in range(n)
    ]


# Baies de la faculté : (x, y, z, tour) du milieu de l'appui, façade, flancs et arrière
BAIES = [(c * x, y, 0.0965, 0) for c in (-1, 1) for x in (0.182, 0.218) for y in (0.05, 0.118)]
BAIES += [
    (c * 0.23, y, DOME - 0.082 + k * 0.041, c * TAU / 4)
    for c in (-1, 1)
    for k in range(5)
    for y in (0.05, 0.118)
]
BAIES += [((k - 4) * 0.05, y, -0.14, TAU / 2) for k in range(9) for y in (0.05, 0.118)]


# Édifice classique : corps à deux niveaux et corniches, portique, dôme nervuré sur sa colonnade
def faculte(f):
    f.boite(PIERRE_CLAIRE, 0, 0, DOME, 0.53, 0.016, 0.29)
    f.boite(PIERRE, 0, 0.016, DOME, 0.505, 0.014, 0.265)
    f.boite(PIERRE, 0, 0.03, DOME, 0.46, 0.15, 0.22)
    for c in (-1, 1):
        f.boite(PIERRE, c * 0.2, 0.03, 0.05, 0.084, 0.15, 0.093)
    # Soubassement, bandeau d'étage et corniche filent aussi autour des avant-corps
    for y, h, saillie in ((0.03, 0.014, 0.005), (0.102, 0.006, 0.004), (0.174, 0.008, 0.006)):
        f.boite(PIERRE_CLAIRE, 0, y, DOME, 0.46 + saillie * 2, h, 0.22 + saillie * 2)
        for c in (-1, 1):
            f.boite(PIERRE_CLAIRE, c * 0.2, y, 0.05, 0.084 + saillie * 2, h, 0.093 + saillie * 2)
    f.boite(PIERRE_CLAIRE, 0, 0.182, DOME, 0.488, 0.007, 0.248)
    for c in (-1, 1):
        f.boite(PIERRE_CLAIRE, c * 0.2, 0.182, 0.05, 0.112, 0.007, 0.121)
    f.boite(PIERRE, 0, 0.189, DOME, 0.42, 0.034, 0.18)
    f.boite(PIERRE_CLAIRE, 0, 0.223, DOME, 0.436, 0.007, 0.196)

    # Perron, portique et fronton
    for k in range(5):
        f.boite(PIERRE_CLAIRE, 0, 0, 0.138 + k * 0.0045, 0.256, 0.03 - k * 0.006, 0.076 + k * 0.009)
    n = 4 if f.loin else 6
    for k in range(n):
        colonne(f, (k / (n - 1) - 0.5) * 0.212, 0.03, 0.152, 0.142, 0.0088)
    f.boite(PIERRE_CLAIRE, 0, 0.172, 0.12, 0.248, 0.02, 0.088)
    f.boite(PIERRE_CLAIRE, 0, 0.192, 0.12, 0.266, 0.006, 0.106)
    fronton = [(-0.136, 0.198), (0.136, 0.198), (0.136, 0.202), (0, 0.258), (-0.136, 0.202)]
    f.peau(ZINC, [[(x, y, z) for x, y in fronton] for z in (0.03, 0.174)])
    tympan = [(-0.1, 0.203), (0.1, 0.203), (0, 0.245)]
    f.peau(PIERRE_CLAIRE, [[(x, y, z) for x, y in tympan] for z in (0.17, 0.1755)])
    f.boite("#5b4632", 0, 0.03, 0.0825, 0.038, 0.09, 0.005)

    # Tambour et sa colonnade
    f.tour(PIERRE, [(0.108, 0.228), (0.108, 0.24), (0.1, 0.243)], 0, 0, DOME, n=32)
    f.tour(PIERRE, [(0.07, 0.24), (0.07, 0.3)], 0, 0, DOME, n=32)
    m = 6 if f.loin else 18
    for k in range(m):
        a = k * TAU / m
        colonne(f, math.sin(a) * 0.087, 0.242, math.cos(a) * 0.087 + DOME, 0.056, 0.0046, 6)
    couronne = [(0.096, 0.298), (0.099, 0.304), (0.099, 0.308), (0.087, 0.311), (0.087, 0.319)]
    f.tour(PIERRE_CLAIRE, couronne, 0, 0, DOME, n=32)

    # Dôme, nervures et lanternon
    arc = [*arc_du_dome(4 if f.loin else 7), (0.02, 0.4155)]
    f.tour(ZINC, arc, 0, 0, DOME, n=36)
    f.tour(PIERRE_CLAIRE, [(0.024, 0.409), (0.024, 0.417), (0.02, 0.419)], 0, 0, DOME, n=16)
    f.tour(PIERRE_CLAIRE, [(0.01, 0.417), (0.01, 0.442)], 0, 0, DOME, n=10)
    toiture = [(0.02, 0.442), (0.02, 0.446), (0.013, 0.455), (0.004, 0.464), (0.002, 0.49)]
    f.tour(ZINC, toiture, 0, 0, DOME, n=16)
    if f.loin:
        return
    for k in range(18):
        s, c = math.sin(k * TAU / 18), math.cos(k * TAU / 18)
        for (r, y), (r2, y2) in pairwise(arc):
            bas, haut = (s * r, y + 0.0005, c * r + DOME), (s * r2, y2 + 0.0005, c * r2 + DOME)
            f.barre(PIERRE_CLAIRE, bas, haut, 0.0029, 3)
    for k in range(8):
        s, c = math.sin(k * TAU / 8) * 0.0165, math.cos(k * TAU / 8) * 0.0165
        f.barre(PIERRE_CLAIRE, (s, 0.417, c + DOME), (s, 0.443, c + DOME), 0.0023, 5)
    f.boule("#e2a52a", 0, 0.49, DOME, 0.005, 0.005, 0.005, 1, finesse=2, bosses=0)
    for x, y, z, a in BAIES:
        f.boite(VERRE, x, y, z, 0.017, 0.04, 0.003, ry=a)
    for x in (-0.075, 0.075):
        f.boite(VERRE, x, 0.045, 0.0805, 0.022, 0.055, 0.003)
        f.boite(VERRE, x, 0.122, 0.0805, 0.022, 0.034, 0.003)
    # Pilastres entre les baies
    for c in (-1, 1):
        for k in range(6):
            z = DOME - 0.1025 + k * 0.041
            f.boite(PIERRE_CLAIRE, c * 0.2305, 0.044, z, 0.006, 0.13, 0.01)
        for x in (0.162, 0.2, 0.238):
            f.boite(PIERRE_CLAIRE, c * x, 0.044, 0.0965, 0.009, 0.13, 0.006)
    for k in range(10):
        f.boite(PIERRE_CLAIRE, (k - 4.5) * 0.05, 0.044, -0.1405, 0.01, 0.13, 0.006)


# If taillé en cône, ou en boule sur son pied
def if_cone(f):
    f.tour("#3f8a3f", [(0.3, 0.02), (0.33, 0.12), (0.2, 0.75), (0.09, 1.2), (0.01, 1.4)], n=10)


def if_boule(f):
    f.tour("#6b4f2a", [(0.05, 0), (0.05, 0.3)], n=6)
    f.boule("#3f8a3f", 0, 0.52, 0, 0.34, 0.34, 0.34, 2, finesse=2, bosses=0.06)


# Haie à l'unité, étirée à la pose
def haie(f):
    f.boite("#3f8a3f", 0, 0, 0, 1, 1, 1)


# Vase de pierre fleuri sur son piédestal, de hauteur 1
def vase(f):
    f.boite(PIERRE_CLAIRE, 0, 0, 0, 0.44, 0.08, 0.44)
    f.boite(PIERRE_CLAIRE, 0, 0.08, 0, 0.34, 0.3, 0.34)
    f.boite(PIERRE_CLAIRE, 0, 0.38, 0, 0.42, 0.06, 0.42)
    galbe = [(0.1, 0.44), (0.05, 0.52), (0.17, 0.66), (0.2, 0.8), (0.24, 0.84), (0.2, 0.86)]
    f.tour(PIERRE_CLAIRE, galbe, n=14)
    f.boule("#e58fb0", 0, 0.88, 0, 0.17, 0.12, 0.17, 3)


# Livres de travers coiffés d'une toque de diplômé, sur un piédestal : la statue du jardin
def toque(f):
    f.boite("#dcdccf", 0, 0, 0, 0.32, 0.02, 0.26, 0.003)
    f.boite("#dcdccf", 0, 0.02, 0, 0.28, 0.1, 0.22, 0.003)
    y = 0.12
    for teinte, a, large in (("#b23a2e", 0.2, 0.25), ("#2f6fa8", -0.15, 0.23)):
        f.boite(teinte, 0, y, 0, large, 0.008, large * 0.72, 0.002, ry=a)
        f.boite("#f6f1e1", 0.006, y + 0.008, 0, large * 0.94, 0.03, large * 0.66, 0.002, ry=a)
        f.boite(teinte, 0, y + 0.038, 0, large, 0.008, large * 0.72, 0.002, ry=a)
        dos = pose(0, y, 0, ry=a) @ Vector((-large / 2, 0, 0))
        f.boite(teinte, dos.x, dos.y, dos.z, 0.008, 0.046, large * 0.72, 0.002, ry=a)
        y += 0.046
    nuit = "#1d2b45"
    f.tour(nuit, [(0.066, y), (0.074, y + 0.05)], n=24)
    f.boite(nuit, 0, y + 0.05, 0, 0.225, 0.012, 0.225, 0.003, ry=TAU / 8)
    f.tour(AMBRE, [(0.011, y + 0.061), (0.008, y + 0.07)], n=12)
    bout = Vector((0.1, y + 0.066, 0.045))
    f.barre(AMBRE, (0, y + 0.066, 0), bout, 0.0045, 6)
    f.barre(AMBRE, bout, bout - Vector((0, 0.06, 0)), 0.0045, 6)
    f.tour(AMBRE, [(0.013, -0.05), (0.006, 0)], bout.x, bout.y - 0.055, bout.z, n=10)


PEAU = "#d9b48f"


# Personnage debout, face à z : teintes de la veste et du pantalon, place de chaque main. La tête,
# un peu grosse, porte un visage qui se lit à la distance de la carte
def silhouette(f, haut, bas, mains):
    for c in (-1, 1):
        f.barre(bas, (c * 0.013, 0.008, 0), (c * 0.014, 0.066, 0), 0.0125, 8)
        f.boite(SOMBRE, c * 0.013, 0, 0.005, 0.019, 0.011, 0.034, 0.003)
        epaule, coude = (c * 0.033, 0.114, 0), (c * 0.043, 0.088, 0.006)
        f.barre(haut, epaule, coude, 0.0095, 7)
        f.barre(haut, coude, mains[c], 0.0082, 7)
        f.boule(PEAU, *mains[c], 0.0095, 0.0095, 0.0095, 1, bosses=0)
    f.tour(
        haut, [(0.025, 0.058), (0.029, 0.075), (0.036, 0.108), (0.03, 0.12), (0.01, 0.127)], n=16
    )
    f.barre(PEAU, (0, 0.122, 0), (0, 0.136, 0), 0.01, 8)
    f.boule(PEAU, 0, TETE, 0, 0.032, 0.034, 0.031, 0, finesse=3, bosses=0)
    if f.loin:
        return
    for c in (-1, 1):
        f.boule("#ffffff", c * 0.0115, TETE + 0.004, 0.0262, 0.0068, 0.0078, 0.004, 0, 2, 0)
        f.boule("#1d2b45", c * 0.0112, TETE + 0.0035, 0.0292, 0.0038, 0.005, 0.0028, 0, 2, 0)
        f.barre(
            "#4a3220", (c * 0.006, TETE + 0.0145, 0.029), (c * 0.017, TETE + 0.0145, 0.0258), 0.0014
        )
        f.boule(PEAU, c * 0.032, TETE, 0, 0.005, 0.008, 0.006, 0, 2, 0)
    f.boule("#c99a72", 0, TETE - 0.004, 0.0315, 0.004, 0.0045, 0.0045, 0, 2, 0)
    sourire = [(0.0125 * u, TETE - 0.0165 + 0.005 * u * u, 0.0272 - 0.003 * u * u) for u in ARC]
    for a, b in pairwise(sourire):
        f.barre("#8c2f2a", a, b, 0.0019, 5)


TETE, ARC = 0.162, (-1, -0.5, 0, 0.5, 1)


# Technicien : casque de chantier, gilet à bandes claires, clé plate levée
def salarie(f):
    main = {-1: (-0.036, 0.066, 0.022), 1: (0.06, 0.118, 0.024)}
    silhouette(f, ACCENT, "#2f3f55", main)
    for y, r in ((0.078, 0.0305), (0.094, 0.0342)):
        f.tour("#f4ec9a", [(r, y), (r, y + 0.006)], n=16)
    y0 = TETE + 0.018
    casque = [(0.037, 0), (0.037, 0.004), (0.033, 0.006), (0.029, 0.02), (0.015, 0.031)]
    f.tour("#f0b23c", [(r, y0 + h) for r, h in casque], n=18)
    f.boite("#f0b23c", 0, y0, 0.036, 0.04, 0.004, 0.022, 0.001)
    f.boite("#f0b23c", 0, y0 + 0.02, 0, 0.009, 0.014, 0.04, 0.002)
    x, y, z = main[1]
    f.boite("#8b989e", x, y - 0.014, z + 0.004, 0.008, 0.06, 0.005)
    machoire = [(-0.007, 0), (0.007, 0), (0.014, 0.012), (0.012, 0.026), (0.005, 0.026)]
    machoire += [(0.005, 0.014), (-0.005, 0.014), (-0.005, 0.026), (-0.012, 0.026), (-0.014, 0.012)]
    f.peau(
        "#8b989e", [[(x + a, y + 0.044 + b, z + c) for a, b in machoire] for c in (0.0005, 0.0075)]
    )


# Chevelure : une calotte en arrière du visage
def cheveux(f, teinte):
    f.boule(teinte, 0, TETE + 0.01, -0.0075, 0.0345, 0.032, 0.031, 1, finesse=2, bosses=0.06)


# Diplômée : toque à pompon, écharpe claire et diplôme roulé au ruban rouge, levé
def diplomee(f):
    main = {-1: (-0.036, 0.066, 0.022), 1: (0.058, 0.124, 0.026)}
    silhouette(f, ACCENT, "#2f3f55", main)
    cheveux(f, "#4a3220")
    nuit, y = "#1d2b45", TETE + 0.024
    f.tour(nuit, [(0.031, y - 0.004), (0.031, y + 0.014)], n=20)
    f.boite(nuit, 0, y + 0.014, 0, 0.076, 0.005, 0.076, 0.001, ry=TAU / 8)
    f.barre(AMBRE, (0, y + 0.02, 0), (0.042, y + 0.02, 0.018), 0.0018, 6)
    f.barre(AMBRE, (0.042, y + 0.02, 0.018), (0.043, y - 0.012, 0.019), 0.0018, 6)
    f.tour(AMBRE, [(0.0055, 0), (0.0025, 0.012)], 0.043, y - 0.022, 0.019, n=8)
    for c in (-1, 1):
        f.barre("#f6f1e1", (c * 0.012, 0.122, 0.02), (c * 0.014, 0.08, 0.033), 0.0045, 6)
    x, y, z = main[1]
    f.barre(
        "#f6f1e1", (x - 0.03, y + 0.004, z + 0.006), (x + 0.036, y + 0.03, z + 0.006), 0.0105, 14
    )
    f.barre(
        "#b23a2e", (x - 0.002, y + 0.015, z + 0.006), (x + 0.008, y + 0.019, z + 0.006), 0.0116, 14
    )


# Chercheuse : blouse blanche, chignon et fiole
def salarie_labo(f):
    silhouette(f, "#ffffff", ACCENT, {-1: (-0.036, 0.066, 0.02), 1: (0.05, 0.1, 0.036)})
    f.tour("#ffffff", [(0.031, 0.036), (0.029, 0.062)], n=16)
    cheveux(f, "#7a4a2a")
    f.boule("#7a4a2a", 0, TETE + 0.042, -0.014, 0.014, 0.013, 0.014, 3, bosses=0)
    fiole = [(0.022, 0), (0.022, 0.004), (0.008, 0.03), (0.008, 0.044), (0.0105, 0.047)]
    f.tour("*#4fd68a", fiole, 0.052, 0.108, 0.044, n=12)


# Loupe de recruteur, face à z : la monture entoure un visage, le manche descend vers la droite
def loupe(f):
    monture = [(0.118, -0.012), (0.118, 0.012), (0.098, 0.012), (0.098, -0.012)]
    f.tour("#e2a52a", monture, 0, 0, 0, n=40, ferme=True, rx=TAU / 4)
    a = math.radians(38)
    s, c = math.sin(a), -math.cos(a)
    f.barre("#e2a52a", (0.112 * s, 0.112 * c, 0), (0.15 * s, 0.15 * c, 0), 0.011, 12)
    f.barre("#1d2b45", (0.146 * s, 0.146 * c, 0), (0.29 * s, 0.29 * c, 0), 0.0185, 14)


# Petit commerce : vitrine, store rayé, enseigne à la couleur demandée
# Corps effilé le long de x : sections (x, demi-hauteur, demi-épaisseur)
def fuseau(f, teinte, sections, ou, n=10):
    n = 5 if f.loin else n
    contours = [
        [(x, math.cos(k * TAU / n) * h, math.sin(k * TAU / n) * w) for k in range(n)]
        for x, h, w in sections
    ]
    f.peau(teinte, contours, ou)


# Pastille ronde face à z
def pastille(f, teinte, x, y, r, ep, ou, n=10):
    tour = [(x + math.cos(k * TAU / n) * r, y + math.sin(k * TAU / n) * r) for k in range(n)]
    f.peau(teinte, [[(u, v, z) for u, v in tour] for z in (-ep, ep)], ou)


# Poisson long de 0,125, tête vers x
def poisson(f, teinte, ou, n=10):
    corps = [(-0.046, 0.005, 0.003), (-0.03, 0.013, 0.008), (-0.005, 0.024, 0.013)]
    corps += [(0.018, 0.025, 0.014), (0.036, 0.018, 0.011), (0.05, 0.004, 0.003)]
    fuseau(f, teinte, corps, ou, n)
    queue = [(-0.042, 0), (-0.074, 0.027), (-0.064, 0), (-0.074, -0.027)]
    f.peau(teinte, [[(x, y, z) for x, y in queue] for z in (-0.003, 0.003)], ou)


def cageot(f, teinte, x, y, z, long, large, h, rx=0.0, graine=1):
    f.boite("#c9a06a", x, y, z, long, h, large, rx=rx)
    if f.loin:
        f.boite(teinte, x, y + h * 0.9, z, long * 0.84, h * 0.45, large * 0.84, rx=rx)
        return
    r = long * 0.2
    ou = pose(x, y, z, rx=rx)
    n = max(2, round(large / long * 2))
    for i in range(2):
        for k in range(n):
            c = ou @ Vector(
                ((i - 0.5) * long * 0.42, h + r * 0.35, ((k + 0.5) / n - 0.5) * large * 0.86)
            )
            f.boule(teinte, *c, r, r, r, graine + i + k, bosses=0)


# Échoppe large de 0,17, façade vers z : sa marchandise géante se dresse sur le toit
def echoppe(f, mur, store):
    f.boite(mur, 0, 0, 0, 0.17, 0.105, 0.1, 0.003)
    f.boite(COQUE, 0, 0.105, 0, 0.178, 0.01, 0.108, 0.002)
    f.boite(VERRE, -0.024, 0.014, 0.0505, 0.1, 0.048, 0.003)
    f.boite("#5b4632", 0.058, 0, 0.0505, 0.028, 0.062, 0.003)
    n = 3 if f.loin else 9
    for k in range(n):
        x, large = ((k + 0.5) / n - 0.5) * 0.17, 0.17 / n
        f.boite("#ffffff" if k % 2 else store, x, 0.068, 0.07, large, 0.005, 0.05, rx=0.38)


# Étal de glace et ses poissons
def poissonnerie(f):
    echoppe(f, "#d3e6ee", "#1f6fb5")
    f.boite("#2f7fb8", 0, 0, 0.112, 0.15, 0.03, 0.044)
    f.boite("#f4fbff", 0, 0.028, 0.112, 0.154, 0.008, 0.048, rx=0.2)
    for k in range(3 if f.loin else 5):
        teinte = ("#7fa9c4", "#ee8262", "#5f8fae")[k % 3]
        x = (k - (1 if f.loin else 2)) * (0.05 if f.loin else 0.029)
        ou = pose(x, 0.041, 0.112, ry=TAU / 4 + 0.25, rz=-0.1) @ Matrix.Scale(0.33, 4)
        poisson(f, teinte, ou, 6)
    for x in (-0.028, 0.028):
        f.barre(OMBRE, (x, 0.112, 0.02), (x, 0.15, 0.02), 0.0035, 6)
    ou = pose(0.008, 0.166, 0.02) @ Matrix.Scale(1.3, 4)
    poisson(f, "#3f8fc4", ou, 14)
    nageoire = [(-0.02, 0.018), (0.02, 0.021), (-0.002, 0.04), (-0.024, 0.036)]
    f.peau("#1f5f94", [[(x, y, z) for x, y in nageoire] for z in (-0.0025, 0.0025)], ou)
    pastille(f, "#ffffff", 0.033, 0.006, 0.0062, 0.0125, ou)
    pastille(f, SOMBRE, 0.034, 0.006, 0.0034, 0.0135, ou)
    if not f.loin:
        for x in (-0.016, -0.002, 0.012):
            for c in (-1, 1):
                f.boite("#1f5f94", 0.008 + x * 1.3, 0.152, 0.02 + c * 0.0175, 0.003, 0.026, 0.002)


def jambon(f, ou, n=12):
    chair = [(-0.05, 0.02, 0.018), (-0.044, 0.03, 0.026), (-0.02, 0.036, 0.031)]
    chair += [(0.008, 0.029, 0.025), (0.03, 0.014, 0.013), (0.042, 0.01, 0.009)]
    fuseau(f, "#c2523f", chair, ou, n)
    fuseau(f, "#fbf3e2", [(0.036, 0.006, 0.006), (0.066, 0.0055, 0.0055)], ou, 8)
    for c in (-1, 1):
        bout = [(-0.008, 0.004, 0.004), (-0.004, 0.0085, 0.0085), (0.004, 0.0085, 0.0085)]
        bout.append((0.008, 0.004, 0.004))
        fuseau(f, "#fbf3e2", bout, ou @ Matrix.Translation((0.07, c * 0.0065, 0)), 8)


# Tranche de viande bordée de gras, posée à plat
def cotelette(f, x, y, z, e, ry):
    ou = pose(x, y, z, rx=-TAU / 4 + 0.2, ry=ry) @ Matrix.Scale(e, 4)
    contour = [(-0.5, -0.1), (-0.3, -0.42), (0.15, -0.4), (0.5, -0.05), (0.42, 0.3), (0, 0.4)]
    contour.append((-0.4, 0.28))
    for teinte, r, ep in (("#fbeede", 1, 0.09), ("#c22f2a", 0.82, 0.13)):
        f.peau(teinte, [[(u * r, v * r, w) for u, v in contour] for w in (-ep, ep)], ou)
    pastille(f, "#fbeede", 0.12, 0.04, 0.11, 0.17, ou, 7)


# Côtelettes et saucisses en vitrine réfrigérée, jambon géant sur le toit
def boucherie(f):
    echoppe(f, "#f3e2da", "#b3261e")
    f.boite("#8f1f1a", 0, 0, 0.112, 0.15, 0.03, 0.044)
    f.boite("#ffffff", 0, 0.028, 0.112, 0.154, 0.006, 0.048, rx=0.2)
    for k in range(2 if f.loin else 3):
        cotelette(f, -0.054 + k * 0.034, 0.038, 0.112, 0.034, 0.3 * k)
    for k in range(2 if f.loin else 4):
        ou = pose(0.044 + k % 2 * 0.004, 0.041, 0.096 + k * 0.0105, rz=0.05) @ Matrix.Scale(0.4, 4)
        saucisse = [(-0.05, 0.003, 0.003), (-0.04, 0.012, 0.012), (0.04, 0.012, 0.012)]
        fuseau(f, "#a8402e", [*saucisse, (0.05, 0.003, 0.003)], ou, 6)
    for x in (-0.03, 0.02):
        f.barre(OMBRE, (x, 0.112, 0.02), (x, 0.145, 0.02), 0.0035, 6)
    jambon(f, pose(-0.012, 0.17, 0.02, rz=0.35) @ Matrix.Scale(1.25, 4), 14)


# Cageots en gradins, une couleur par produit ; pomme et carotte géantes sur le toit
def primeur(f):
    echoppe(f, "#eef0d8", "#3b8f3f")
    produits = ("#d8392b", "#f0982c", "#6fae3c", "#f2cf3a", "#7a3f8a")
    for rang, (y, z) in enumerate(((0.022, 0.104), (0.008, 0.132))):
        f.boite("#8a6a48", 0, 0, z, 0.154, y, 0.024)
        for k in range(5):
            teinte = produits[(k + rang * 2) % 5]
            cageot(f, teinte, (k - 2) * 0.031, y, z, 0.029, 0.027, 0.009, 0.3, k)
    x, y, z = -0.034, 0.15, 0.015
    f.boule("#d8392b", x, y, z, 0.04, 0.037, 0.038, 1, finesse=3, bosses=0)
    f.barre("#5b4632", (x, y + 0.03, z), (x + 0.006, y + 0.052, z), 0.0032, 6)
    feuille = [(0.004, 0.04), (0.018, 0.053), (0.038, 0.052), (0.024, 0.04)]
    f.peau("#4f9a45", [[(x + u, y + v, z + w) for u, v in feuille] for w in (-0.003, 0.003)])
    ou = pose(0.044, 0.156, 0.02, rz=1.35)
    racine = [(-0.045, 0.002, 0.002), (-0.02, 0.0105, 0.0105), (0.012, 0.0165, 0.0165)]
    fuseau(f, "#f0812c", [*racine, (0.028, 0.014, 0.014), (0.032, 0.005, 0.005)], ou, 12)
    for a in (-0.45, 0, 0.45):
        fane = [(0.026, 0.002, 0.002), (0.045, 0.006, 0.005), (0.064, 0.002, 0.002)]
        tourne = Matrix.Translation((0.026, 0, 0)) @ Matrix.Rotation(a, 4, "Z")
        fuseau(f, "#4f9a45", fane, ou @ tourne @ Matrix.Translation((-0.026, 0, 0)), 6)


# Petit temple à fronton et porte de coffre-fort : pas de dôme, qui dirait l'université
def banque(f):
    pierre = "#e9e2cf"
    f.boite(pierre, 0, 0, 0, 0.17, 0.125, 0.09, 0.002)
    for k in range(3):
        f.boite(PIERRE_CLAIRE, 0, k * 0.005, 0.062, 0.172, 0.005, 0.062 - k * 0.012)
    for x in (-0.074, -0.05, 0.05, 0.074):
        colonne(f, x, 0.015, 0.072, 0.098, 0.0075)
    f.boite(PIERRE_CLAIRE, 0, 0.113, 0.034, 0.18, 0.014, 0.1, 0.002)
    for r, h, long, teinte in (
        (0.09, 0.042, 0.049, PIERRE_CLAIRE),
        (0.07, 0.028, 0.0505, "#2f6b4f"),
    ):
        bas = 0.127 if r > 0.08 else 0.132
        fronton = [(-r, bas), (r, bas), (0, bas + h)]
        f.peau(teinte, [[(x, y, 0.034 + z) for x, y in fronton] for z in (-long, long)])
    # Porte ronde du coffre : acier, verrous et volant doré
    n, y, z = 28, 0.062, 0.045
    acier = "#a9b4ba"
    f.tour("#59646a", [(0.041, 0), (0.041, 0.008)], 0, y, z, n=n, rx=TAU / 4)
    f.tour(acier, [(0.035, 0), (0.035, 0.013), (0.03, 0.016)], 0, y, z, n=n, rx=TAU / 4)
    if not f.loin:
        for k in range(8):
            a = (k + 0.5) * TAU / 8
            x, v = math.sin(a) * 0.0285, y + math.cos(a) * 0.0285
            f.tour(SOMBRE, [(0.0026, 0), (0.0026, 0.0185)], x, v, z, n=6, rx=TAU / 4)
    volant = [(0.0185, 0.018), (0.0185, 0.022), (0.0145, 0.022), (0.0145, 0.018)]
    f.tour("#e2a52a", volant, 0, y, z, n=20, ferme=True, rx=TAU / 4)
    for k in range(3):
        f.boite("#e2a52a", 0, y, z + 0.02, 0.005, 0.0185, 0.004, rz=k * TAU / 3)
    f.tour("#e2a52a", [(0.006, 0.012), (0.006, 0.025)], 0, y, z, n=10, rx=TAU / 4)
    # Distributeur : l'étal de la banque, un billet à demi sorti
    x, z = -0.062, 0.118
    f.boite("#2f6b4f", x, 0, z, 0.034, 0.052, 0.024, 0.002)
    f.boite(LUEUR, x, 0.031, z + 0.0125, 0.022, 0.014, 0.002)
    f.boite(SOMBRE, x, 0.017, z + 0.0125, 0.026, 0.005, 0.002)
    f.boite("#8fcf8a", x, 0.0185, z + 0.019, 0.02, 0.0015, 0.014, rx=0.25)
    # Lingots empilés
    for u, v in ((-0.012, 0), (0.012, 0), (0, 0.0105)):
        lingot = [(-0.0105, 0), (0.0105, 0), (0.0075, 0.0095), (-0.0075, 0.0095)]
        ou = pose(0.06 + u, v, 0.118)
        f.peau("#f0b52c", [[(a, b, w) for a, b in lingot] for w in (-0.018, 0.018)], ou)


# Étal de marché sous sa toile, ouvert vers z
def etal(f):
    for x in (-0.05, 0.05):
        f.barre("#8a6a48", (x, 0, -0.024), (x, 0.088, -0.024), 0.0022, 5)
        f.barre("#8a6a48", (x, 0, 0.018), (x, 0.07, 0.018), 0.0022, 5)
    n = 3 if f.loin else 7
    for k in range(n):
        x, large = ((k + 0.5) / n - 0.5) * 0.116, 0.116 / n
        f.boite("#ffffff" if k % 2 else ACCENT, x, 0.077, -0.003, large, 0.004, 0.058, rx=0.36)
    f.boite("#a87c4c", 0, 0, 0.024, 0.104, 0.024, 0.04)
    for k, teinte in enumerate(("#6fae3c", "#e8c987", "#d8392b", "#f0982c")):
        cageot(f, teinte, (k - 1.5) * 0.0255, 0.0235, 0.03, 0.024, 0.032, 0.008, 0.25, k)


# Billet cintré au portrait muet : ni chiffre, ni lettre, ni symbole monétaire. Origine au centre
def billet(f):
    def feuille(teinte, contour, ep):
        f.peau(teinte, [[(x, y, w - 9 * x * x) for x, y in contour] for w in (-ep, ep)])

    def bande_pleine(demi, h, n=2 if f.loin else 8):
        haut = [((2 * k / n - 1) * demi, h) for k in range(n + 1)]
        return haut + [(x, -h) for x, _ in reversed(haut)]

    def ovale(x, y, a, b, n=8 if f.loin else 18):
        return [(x + math.sin(k * TAU / n) * a, y + math.cos(k * TAU / n) * b) for k in range(n)]

    vert, clair = "#2f8a4c", "#d9f0cf"
    feuille(clair, bande_pleine(0.04, 0.0205), 0.001)
    feuille(vert, bande_pleine(0.0365, 0.017), 0.0016)
    feuille(clair, bande_pleine(0.034, 0.0145), 0.0022)
    feuille(vert, ovale(0, 0, 0.0125, 0.0135), 0.0028)
    feuille(clair, ovale(0, 0.004, 0.0042, 0.005), 0.0036)
    feuille(
        clair, [(-0.0075, -0.009), (0.0075, -0.009), (0.0048, -0.002), (-0.0048, -0.002)], 0.0036
    )
    for c in (-1, 1):
        feuille(vert, ovale(c * 0.025, 0, 0.0042, 0.0055), 0.0028)


BETON, BETON_SOMBRE = "#c3bfb4", "#a29e93"


# Étage en chantier dans un cube unité : dalle, poteaux et noyau, aucune façade
def chantier_etage(f):
    f.boite(BETON, 0, 0, 0, 1, 0.17, 1)
    f.boite(BETON_SOMBRE, 0.12, 0.17, -0.2, 0.24, 0.83, 0.34)
    for i in range(4):
        for k in (0, 2) if f.loin else range(3):
            f.boite(BETON, (i / 3 - 0.5) * 0.9, 0.17, (k / 2 - 0.5) * 0.88, 0.055, 0.83, 0.07)
    if f.loin:
        return
    # Garde-corps de chantier
    for z in (-0.495, 0.495):
        f.boite("#f07a24", 0, 0.42, z, 1, 0.06, 0.012)
    for x in (-0.495, 0.495):
        f.boite("#f07a24", x, 0.42, 0, 0.01, 0.06, 1)


# Dernière dalle : fers en attente, un poteau coulé, un coffrage
def chantier_toit(f):
    f.boite(BETON, 0, 0, 0, 1, 0.17, 1)
    f.boite(BETON_SOMBRE, 0.12, 0.17, -0.2, 0.24, 0.55, 0.34)
    f.boite("#e8b23a", -0.3, 0.17, 0.44, 0.3, 0.6, 0.03)
    for i in range(4):
        for k in range(3):
            x, z = (i / 3 - 0.5) * 0.9, (k / 2 - 0.5) * 0.88
            if f.loin:
                f.boite("#9a4a2e", x, 0.17, z, 0.03, 0.6, 0.035)
                continue
            f.boite(BETON, x, 0.17, z, 0.055, 0.12, 0.07)
            for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                f.boite("#9a4a2e", x + a * 0.018, 0.29, z + b * 0.023, 0.009, 0.6, 0.011)


JAUNE = "#f5b81f"


# Tronçon de mât haut de 0,06, à empiler
def grue_mat(f):
    e, h = 0.0095, 0.06
    if f.loin:
        f.boite(JAUNE, 0, 0, 0, 0.017, h, 0.017)
        return
    coins = [(-e, -e), (e, -e), (e, e), (-e, e)]
    for x, z in coins:
        f.boite(JAUNE, x, 0, z, 0.0042, h, 0.0042)
    for (x0, z0), (x1, z1) in pairwise([*coins, coins[0]]):
        for y in (0, h / 2):
            f.barre(JAUNE, (x0, y, z0), (x1, y + h / 2, z1), 0.0013, 4)
        f.barre(JAUNE, (x0, 0.001, z0), (x1, 0.001, z1), 0.0013, 4)


# Flèche vers x, contre-flèche lestée et charge au crochet ; l'origine est l'axe du mât
def grue_fleche(f):
    f.tour(SOMBRE, [(0.014, 0), (0.014, 0.008)], n=14)
    f.boite(JAUNE, 0, 0.008, 0, 0.022, 0.03, 0.022)
    f.boite(COQUE, 0.006, 0.006, 0.021, 0.026, 0.03, 0.02, 0.002)
    f.boite(VERRE, 0.0195, 0.013, 0.021, 0.002, 0.018, 0.016)
    pointe, bout = (0, 0.085, 0), 0.25
    for x, z in ((-0.009, -0.009), (0.009, -0.009), (0.009, 0.009), (-0.009, 0.009)):
        f.barre(JAUNE, (x, 0.036, z), pointe, 0.002, 4)
    for z in (-0.008, 0.008):
        f.boite(JAUNE, (bout - 0.09) / 2, 0.036, z, bout + 0.09, 0.0042, 0.0036)
    f.boite(JAUNE, bout / 2, 0.054, 0, bout, 0.0042, 0.0036)
    if not f.loin:
        n = 12
        for k in range(n):
            u, v = k * bout / n, (k + 1) * bout / n
            for z in (-0.008, 0.008):
                f.barre(JAUNE, (u, 0.038, z), ((u + v) / 2, 0.056, 0), 0.0011, 3)
                f.barre(JAUNE, ((u + v) / 2, 0.056, 0), (v, 0.038, z), 0.0011, 3)
    f.barre(SOMBRE, pointe, (bout * 0.72, 0.057, 0), 0.0011, 4)
    f.barre(SOMBRE, pointe, (-0.08, 0.04, 0), 0.0011, 4)
    f.boite(BETON_SOMBRE, -0.076, 0.014, 0, 0.026, 0.026, 0.026, 0.002)
    # Chariot, câble et panneau de coffrage suspendu
    x = 0.17
    f.boite(SOMBRE, x, 0.03, 0, 0.018, 0.006, 0.02)
    f.barre(SOMBRE, (x, -0.022, 0), (x, 0.031, 0), 0.0012, 4)
    for c in (-1, 1):
        f.barre(SOMBRE, (x, -0.022, 0), (x + c * 0.026, -0.042, 0), 0.001, 4)
    f.boite("#d2622a", x, -0.05, 0, 0.062, 0.008, 0.016)


# Barrière de chantier rouge et blanche, longue de 0,06
def barriere(f):
    for x in (0,) if f.loin else (-0.022, 0.022):
        f.boite(OMBRE, x, 0, 0, 0.004, 0.02, 0.012)
    n = 3 if f.loin else 7
    for k in range(n):
        x = ((k + 0.5) / n - 0.5) * 0.06
        f.boite("#ffffff" if k % 2 else "#d8321f", x, 0.013, 0, 0.06 / n, 0.011, 0.004)


# Maison de village au toit de tuiles : même noyée, son toit dit une habitation
def maison(f):
    mur, tuile = "#f1e6cf", "#c4553a"
    f.boite("#cfc6b2", 0, 0, 0, 0.076, 0.004, 0.06)
    f.boite(mur, 0, 0.004, 0, 0.068, 0.036, 0.05)
    f.peau(mur, [[(x, 0.04, -0.025), (x, 0.04, 0.025), (x, 0.062, 0)] for x in (-0.034, 0.034)])
    for c in (-1, 1):
        pan = [(c * 0.031, 0.036), (0, 0.0635), (0, 0.069), (c * 0.031, 0.041)]
        f.peau(tuile, [[(x, y, z) for z, y in pan] for x in (-0.039, 0.039)])
    f.boite("#9a5a44", 0.02, 0.05, -0.01, 0.01, 0.03, 0.01)
    f.boite("#5b4632", 0, 0.004, 0.0255, 0.012, 0.024, 0.002)
    if f.loin:
        return
    for x in (-0.021, 0.021):
        f.boite(VERRE, x, 0.016, 0.0255, 0.012, 0.013, 0.002)
        f.boite(VERRE, x, 0.016, -0.0255, 0.012, 0.013, 0.002)


def chateau_eau(f):
    f.tour(COQUE, [(0.05, 0), (0.03, 0.03), (0.024, 0.2), (0.09, 0.27), (0.1, 0.285)], n=24)
    f.tour(ACCENT, [(0.1, 0.285), (0.1, 0.315)], n=24)
    f.tour(COQUE, [(0.1, 0.315), (0.092, 0.345), (0.05, 0.362), (0.01, 0.366)], n=24)


# Borne de recharge rapide et son câble
def borne(f):
    f.boite(OMBRE, 0, 0, 0, 0.07, 0.008, 0.06, 0.002)
    f.boite(COQUE, 0, 0.008, 0, 0.052, 0.15, 0.04, 0.005)
    f.boite(ACCENT, 0, 0.146, 0, 0.056, 0.022, 0.044, 0.004)
    f.boite(LUEUR, 0, 0.098, 0.0205, 0.036, 0.034, 0.003)
    if f.loin:
        return
    points = [(0.027, 0.1, 0), (0.05, 0.08, 0.01), (0.054, 0.04, 0.016), (0.036, 0.03, 0.02)]
    for a, b in pairwise([*points, (0.027, 0.06, 0.018)]):
        f.barre(SOMBRE, a, b, 0.0035, 6)


# --- Vocabulaire des tuiles : bois et toits plantés, coques blanches, verre et solaire ----------


# Cubes et boules à l'unité : jets d'eau, câbles, fumées
def bloc(f):
    f.boite(ACCENT, 0, 0, 0, 1, 1, 1)


def volute(f):
    f.boule(ACCENT, 0, 0, 0, 0.5, 0.5, 0.5, 1, bosses=0)


def buisson(f):
    f.boule(ACCENT, 0, 0.007, 0, 0.013, 0.011, 0.013, 1)
    if not f.loin:
        f.boule("#5d8f3a", 0.011, 0.005, 0.005, 0.009, 0.008, 0.009, 2)
        f.boule("#6f9f3f", -0.009, 0.005, 0.007, 0.008, 0.007, 0.008, 3)


# Avant vers z
def voiture(f):
    f.boite(ACCENT, 0, 0.003, 0, 0.016, 0.007, 0.034, 0.003)
    f.boite(VERRE, 0, 0.009, -0.001, 0.0135, 0.006, 0.02, 0.0025)


def conteneur(f):
    f.boite(ACCENT, 0, 0, 0, 0.062, 0.023, 0.027)
    if not f.loin:
        for k in range(7):
            f.boite(ACCENT, (k - 3) * 0.0085, 0.002, 0, 0.004, 0.019, 0.0285)


# Maison de bois à deux pans plantés, l'un plus haut que l'autre, terrasse et panneau solaire
def ecolodge(f):
    bois, clair = "#b98a55", "#d8b27c"
    f.boite("#cfc6b2", 0, 0, 0.004, 0.088, 0.005, 0.082, 0.001)
    f.boite(bois, 0, 0.005, 0, 0.066, 0.03, 0.05)
    f.peau(
        bois, [[(x, 0.035, -0.025), (x, 0.035, 0.025), (x, 0.058, -0.004)] for x in (-0.033, 0.033)]
    )
    for z0, y0, z1, y1 in ((0.034, 0.029, -0.008, 0.064), (-0.034, 0.029, 0.0, 0.056)):
        coupe = [(z0, y0), (z1, y1), (z1, y1 + 0.007), (z0, y0 + 0.007)]
        f.peau("#6faa48", [[(x, y, z) for z, y in coupe] for x in (-0.04, 0.04)])
    f.boite(VERRE, -0.006, 0.009, 0.0255, 0.036, 0.02, 0.002)
    if f.loin:
        return
    for k in range(6):
        f.boite(clair, -0.03 + k * 0.012, 0.005, 0.0255, 0.0018, 0.03, 0.0025)
    f.boite("#5b4632", 0.023, 0.005, 0.0262, 0.012, 0.022, 0.002)
    f.boite("#1d4f86", 0.012, 0.0535, 0.012, 0.034, 0.0016, 0.022, rx=0.7)
    for x in (-0.036, 0.036):
        f.barre(clair, (x, 0.005, 0.04), (x, 0.028, 0.034), 0.0018, 5)
    f.tour(COQUE, [(0.0045, 0.045), (0.0045, 0.074)], -0.018, 0, -0.01, n=8)
    for k in range(4):
        f.boule(
            "#e58fb0" if k % 2 else "#6f9f3f",
            -0.034 + k * 0.022,
            0.009,
            0.043,
            0.006,
            0.006,
            0.005,
            k,
        )


def feu_tricolore(f):
    f.tour(OMBRE, [(0.026, 0), (0.026, 0.008), (0.008, 0.016), (0.0075, 0.19)], n=12)
    f.boite(SOMBRE, 0, 0.18, 0, 0.068, 0.178, 0.046, 0.007)
    for c in (-1, 1):
        for y, teinte in ((0.322, "*#ff4433"), (0.269, AMBRE), (0.216, "*#35d36a")):
            f.tour(teinte, [(0.02, 0), (0.017, 0.006)], 0, y, c * 0.022, n=16, rx=c * TAU / 4)
            if not f.loin:
                visiere = pose(0, y + 0.021, c * 0.034)
                f.peau(
                    SOMBRE,
                    [
                        [(x, -(x * x) * 26 + e, z) for x, e in ((-0.022, 0), (0, 0), (0.022, 0))]
                        + [(x, -(x * x) * 26 + 0.003, z) for x in (0.022, 0, -0.022)]
                        for z in (-0.013, 0.013)
                    ],
                    visiere,
                )


# Câble de longueur 1 vers x : la flèche se creuse au milieu
def cable(f):
    n = 3 if f.loin else 8
    points = [(k / n, -0.1 * (k / n) * (1 - k / n), 0) for k in range(n + 1)]
    f.peau(
        SOMBRE,
        [
            [
                (x, y + math.cos(j * TAU / 3) * 0.0016, math.sin(j * TAU / 3) * 0.0016)
                for j in range(3)
            ]
            for x, y, _ in points
        ],
    )


# Arbre mort de sécheresse
def arbre_sec(f):
    bois = "#7d6a52"
    f.tour(bois, [(0.07, 0), (0.045, 0.3), (0.035, 0.62)], n=6)
    for k, (y, long, haut) in enumerate(
        ((0.4, 0.3, 0.3), (0.5, 0.26, 0.4), (0.58, 0.22, 0.45), (0.6, 0.1, 0.55))
    ):
        a = k * 2.2
        bout = Vector((math.sin(a) * long, y + haut, math.cos(a) * long))
        f.barre(bois, (0, y, 0), bout, 0.02, 4)
        if not f.loin:
            milieu = Vector((0, y, 0)).lerp(bout, 0.55)
            for d in (-0.9, 0.8):
                pousse = Vector((math.sin(a + d) * 0.13, 0.13, math.cos(a + d) * 0.13))
                f.barre(bois, milieu, milieu + pousse, 0.011, 3)


# Pieu jaune et sa traverse au ras de l'eau : les deux rotors, animés, se posent aux bouts
def hydrolienne(f):
    f.tour("#f0b23c", [(0.013, 0), (0.013, 0.115), (0.017, 0.118), (0.017, 0.126)], n=14)
    f.tour(OMBRE, [(0.0135, 0.02), (0.0135, 0.03)], n=14)
    f.boite("#f0b23c", 0, 0.056, 0, 0.18, 0.012, 0.018, 0.002)
    for c in (-1, 1):
        nacelle = [(0.005, -0.03), (0.011, -0.02), (0.011, 0.006), (0.008, 0.012)]
        f.tour(COQUE, nacelle, c * 0.085, 0.062, 0, n=12, rx=TAU / 4)
    f.boule(AMBRE, 0, 0.132, 0, 0.007, 0.007, 0.007, 1, finesse=2, bosses=0)


def phare(f):
    f.tour("#8b8271", [(0.05, 0), (0.042, 0.014)], n=10)
    for k in range(4):
        r0, r1 = 0.02 - k * 0.0022, 0.0178 - k * 0.0022
        f.tour(
            "#b8432f" if k % 2 else COQUE, [(r0, 0.014 + k * 0.03), (r1, 0.044 + k * 0.03)], n=18
        )
    f.tour(COQUE, [(0.017, 0.134), (0.017, 0.138)], n=18)
    f.tour(AMBRE, [(0.009, 0.138), (0.009, 0.156)], n=14)
    f.tour("#b8432f", [(0.013, 0.156), (0.008, 0.164), (0.001, 0.174)], n=16)


# Un module d'aérogare : voûte blanche sur façade de verre, passerelle d'un côté
def aerogare(f):
    f.boite(VERRE, 0, 0, 0, 0.066, 0.046, 0.072)
    n = 5 if f.loin else 12
    dos = [
        (math.cos(k * math.pi / n) * 0.054, 0.04 + math.sin(k * math.pi / n) * 0.034)
        for k in range(n + 1)
    ]
    f.peau(COQUE, [[(x, y, z) for z, y in dos] for x in (-0.034, 0.034)])
    f.boite(LUEUR, 0, 0.041, 0, 0.0685, 0.003, 0.1095)
    f.boite("#6faa48", 0, 0.0745, 0, 0.05, 0.002, 0.02)
    if f.loin:
        return
    for x in (-0.031, 0, 0.031):
        f.boite(COQUE, x, 0, 0.0365, 0.003, 0.046, 0.003)
    f.boite(COQUE, 0.02, 0.016, 0.062, 0.012, 0.012, 0.055, 0.002)
    f.boite(OMBRE, 0.02, 0, 0.084, 0.005, 0.017, 0.005)


def tour_controle(f):
    f.tour(COQUE, [(0.026, 0), (0.014, 0.05), (0.011, 0.16), (0.03, 0.19)], n=20)
    f.tour(LUEUR, [(0.031, 0.19), (0.031, 0.194)], n=20)
    f.tour(VERRE, [(0.03, 0.194), (0.037, 0.222)], n=20)
    f.tour(COQUE, [(0.04, 0.222), (0.036, 0.232), (0.012, 0.24)], n=20)
    f.tour("#b8432f", [(0.002, 0.24), (0.001, 0.29)], n=6)


# Une voie de 0,76, traverses et rails
def voie(f):
    f.boite("#8b8070", 0, 0, 0, 0.76, 0.004, 0.05)
    for k in range(0 if f.loin else 29):
        f.boite("#4b3a2c", (k - 14) * 0.026, 0.004, 0, 0.008, 0.003, 0.042)
    for z in (-0.012, 0.012):
        f.boite("#b9bcbe", 0, 0.006, z, 0.76, 0.004, 0.003)


# Portique à cheval sur les voies et la cour, le long de z
def portique_rail(f):
    for z in (-0.185, 0.185):
        for x in (-0.03, 0.03):
            f.barre(COQUE, (x * 1.3, 0, z), (x * 0.6, 0.2, z), 0.006, 8)
        f.boite(LUEUR, 0, 0.1, z, 0.055, 0.004, 0.005)
        f.boite(SOMBRE, 0, 0, z, 0.09, 0.009, 0.014)
    for x in (-0.018, 0.018):
        f.boite(COQUE, x, 0.198, 0, 0.009, 0.016, 0.42, 0.002)
    f.boite(AMBRE, 0, 0.2, 0, 0.05, 0.004, 0.4)
    f.boite(COQUE, 0, 0.214, 0.05, 0.05, 0.02, 0.04, 0.004)


# Panneau bleu d'autoroute, deux voies et un pont stylisés
def panneau_route(f):
    for x in (-0.05, 0.05):
        f.barre(GRIS, (x, 0, 0), (x, 0.13, 0), 0.004, 8)
    f.boite("#ffffff", 0, 0.105, 0, 0.17, 0.115, 0.008, 0.002)
    f.boite("#1f5fa8", 0, 0.11, 0, 0.16, 0.105, 0.0095, 0.002)
    for c in (-1, 1):
        bande = [(c * 0.034, 0.118), (c * 0.014, 0.118), (c * 0.006, 0.206), (c * 0.013, 0.206)]
        f.peau("#ffffff", [[(x, y, z) for x, y in bande] for z in (-0.0065, 0.0065)])
    f.boite("#ffffff", 0, 0.168, 0, 0.105, 0.01, 0.013)


# Lot viabilisé : terre-plein piqueté, coffret de branchement
def lot(f):
    f.boite("#d8c7a0", 0, 0, 0, 0.14, 0.004, 0.1)
    coins = [(-0.066, -0.046), (0.066, -0.046), (0.066, 0.046), (-0.066, 0.046)]
    for (x, z), (x2, z2) in pairwise([*coins, coins[0]]):
        f.tour("#c9702b", [(0.0028, 0), (0.0028, 0.026)], x, 0, z, n=8)
        f.boite("#f0b23c", x + 0.005, 0.019, z, 0.01, 0.007, 0.0014)
        f.barre("#ffffff", (x, 0.02, z), (x2, 0.02, z2), 0.0011, 3)
        # Emprise du futur bâtiment tracée au sol
        trait = (x * 0.68, z * 0.68), (x2 * 0.68, z2 * 0.68)
        long = abs(trait[1][0] - trait[0][0]), abs(trait[1][1] - trait[0][1])
        f.boite(
            "#ffffff",
            (trait[0][0] + trait[1][0]) / 2,
            0.003,
            (trait[0][1] + trait[1][1]) / 2,
            long[0] + 0.003,
            0.0018,
            long[1] + 0.003,
        )
    f.boite(COQUE, 0.055, 0.004, -0.038, 0.012, 0.022, 0.009, 0.002)
    f.boite(LUEUR, 0.055, 0.02, -0.0332, 0.007, 0.003, 0.001)


# La coche dit le site prêt à recevoir un projet ; elle suit le pli de l'étoffe, des deux côtés
def drapeau(f):
    f.tour(COQUE, [(0.016, 0), (0.007, 0.012), (0.004, 0.36)], n=12)
    f.boule(ACCENT, 0, 0.368, 0, 0.01, 0.01, 0.01, 1, finesse=2, bosses=0)
    n = 2 if f.loin else 8

    def pli(u):
        return math.sin(u * 5) * 0.012 * u

    f.peau(
        ACCENT,
        [
            [
                (0.004 + k / n * 0.15, y - 0.012 * k / n, pli(k / n) + e)
                for y, e in ((0.248, -0.001), (0.248, 0.001), (0.352, 0.001), (0.352, -0.001))
            ]
            for k in range(n + 1)
        ],
    )
    coche = [(0.25, 0.308), (0.42, 0.276), (0.55, 0.2965), (0.68, 0.317), (0.82, 0.339)]
    for (u, y), (u2, y2) in pairwise(coche):
        a, b = (Vector((0.004 + v * 0.15, w - 0.012 * v, pli(v))) for v, w in ((u, y), (u2, y2)))
        poutre(f, "#ffffff", a, b, 0.011, 0.013)


# --- Détails de zoom : `<nom>_zoom` s'ajoute à `<nom>` vu de près, dans le même repère. Rien n'y
# affleure une face de la pièce de base : deux faces confondues scintilleraient -------------------


# Main courante et poteaux le long d'un trajet, à hauteur constante au-dessus de lui. Un poteau est
# une pointe à trois faces : moitié moins de triangles, pour une épaisseur qui ne se voit pas
def garde_corps(f, trajet, h, r, teinte=GRIS):
    haut = Vector((0, h, 0))
    points = [Vector(p) for p in trajet]
    for p in points:
        pied = [
            p + Vector((math.sin(a), 0, math.cos(a))) * r * 1.3 for a in (0, TAU / 3, TAU / 1.5)
        ]
        f.ajouter([*pied, p + haut * 1.05], [[0, 1, 2], [0, 1, 3], [1, 2, 3], [2, 0, 3]], teinte)
    for a, b in pairwise(points):
        f.barre(teinte, a + haut, b + haut, r * 0.8, 3)


def cercle(r, y, n, x=0.0, z=0.0):
    tour = [k * TAU / n for k in range(n + 1)]
    return [(x + math.sin(a) * r, y, z + math.cos(a) * r) for a in tour]


# Points à pas régulier entre deux bouts
def trajet(a, b, n):
    return [Vector(a).lerp(Vector(b), k / n) for k in range(n + 1)]


# Échelle droite ; `cote` est la demi-largeur, orientée
def echelle(f, bas, haut, cote, r, n, teinte=GRIS):
    bas, haut, cote = Vector(bas), Vector(haut), Vector(cote)
    for c in (-1, 1):
        f.barre(teinte, bas + cote * c, haut + cote * c, r, 3)
    for k in range(1, n):
        p = bas.lerp(haut, k / n)
        f.barre(teinte, p - cote, p + cote, r * 0.8, 3)


def lampadaire(f, x, y, z, h, vers=(0.0, 0.0)):
    r = h * 0.03
    f.barre(SOMBRE, (x, y, z), (x, y + h, z), r, 5)
    bout = (x + vers[0], y + h * 1.04, z + vers[1])
    if any(vers):
        f.barre(SOMBRE, (x, y + h, z), bout, r * 0.8, 4)
    f.boule(AMBRE, *bout, h * 0.07, h * 0.055, h * 0.07, 1, bosses=0)


# Banc à lattes, dos vers -z
def banc(f, x, y, z, long, ry=0.0):
    place = pose(x, y, z, ry=ry)

    def lame(teinte, u, v, w, sx, sy, sz):
        p = place @ Vector((u, v, w))
        f.boite(teinte, p.x, p.y, p.z, sx, sy, sz, ry=ry)

    e = long / 6
    for w in (-0.3, 0.3):
        lame("#c9a06a", 0, e, w * e, long, e * 0.25, e * 0.45)
    lame("#c9a06a", 0, e * 1.7, -e * 0.7, long, e * 0.7, e * 0.2)
    for c in (-1, 1):
        lame(SOMBRE, c * long * 0.38, 0, 0, e * 0.25, e, e * 1.2)


# Caisson de toiture : socle, grille et ventilateur
def extracteur(f, x, y, z, e):
    f.boite(GRIS, x, y, z, e, e * 0.6, e)
    f.tour(SOMBRE, [(e * 0.4, 0), (e * 0.4, e * 0.08)], x, y + e * 0.6, z, n=10)
    for a in (0.4, 0.4 + TAU / 4):
        f.boite("#8b989e", x, y + e * 0.68, z, e * 0.74, e * 0.05, e * 0.12, ry=a)


# Encadrement saillant d'une baie, tournée de `a` autour de y ; x, y, z au milieu de l'appui
def cadre(f, teinte, x, y, z, a, large, haut, trait, saillie, petits_bois=True):
    place = pose(x, y, z, ry=a)

    def piece(u, v, sx, sy, sz):
        p = place @ Vector((u, v, 0))
        f.boite(teinte, p.x, p.y, p.z, sx, sy, sz, ry=a)

    piece(0, -trait * 1.2, large + trait * 3.5, trait * 1.2, saillie * 2.6)
    piece(0, haut, large + trait * 2, trait, saillie * 2)
    for c in (-1, 1):
        piece(c * (large + trait) / 2, 0, trait, haut, saillie * 2)
    if petits_bois:
        piece(0, 0, trait * 0.5, haut, saillie * 1.4)
        piece(0, haut * 0.6, large, trait * 0.5, saillie * 1.4)


# Balustrade : un socle, une main courante et ses balustres
def balustrade(f, teinte, a, b, h, n):
    a, b = Vector(a), Vector(b)
    poutre(f, teinte, a + Vector((0, h, 0)), b + Vector((0, h, 0)), h * 0.42, h * 0.2)
    for k in range(n + 1):
        p = a.lerp(b, k / n)
        f.barre(teinte, p, p + Vector((0, h * 0.95, 0)), h * (0.2 if k in (0, n) else 0.12), 3)


def faculte_zoom(f):
    for x, y, z, a in BAIES:
        cadre(f, PIERRE_CLAIRE, x, y, z, a, 0.017, 0.04, 0.0022, 0.0028, a == 0)
        # Fronton au-dessus des baies du rez-de-chaussée
        if y < 0.1:
            pointe = [(-0.0125, 0.0425), (0.0125, 0.0425), (0, 0.0495)]
            f.peau(
                PIERRE_CLAIRE,
                [[(u, v, w) for u, v in pointe] for w in (-0.002, 0.0045)],
                pose(x, y, z, ry=a),
            )
    for x in (-0.075, 0.075):
        cadre(f, PIERRE_CLAIRE, x, 0.045, 0.081, 0, 0.022, 0.055, 0.0025, 0.0024)
        cadre(f, PIERRE_CLAIRE, x, 0.122, 0.081, 0, 0.022, 0.034, 0.0025, 0.0024)
    # Grande porte : chambranle, panneaux et poignées
    cadre(f, PIERRE_CLAIRE, 0, 0.032, 0.084, 0, 0.04, 0.09, 0.0035, 0.004, petits_bois=False)
    for c in (-1, 1):
        for k in range(3):
            f.boite("#7d5a3a", c * 0.0095, 0.036 + k * 0.028, 0.0855, 0.013, 0.023, 0.002)
        f.boule("#e2a52a", c * 0.002, 0.076, 0.0865, 0.0013, 0.0013, 0.0013, 1, bosses=0)
    # Balustrades sur les corniches, acrotères du fronton, rosace du tympan
    y = 0.189
    for c in (-1, 1):
        balustrade(f, PIERRE_CLAIRE, (c * 0.238, y, -0.148), (c * 0.238, y, 0.088), 0.013, 20)
        balustrade(f, PIERRE_CLAIRE, (c * 0.238, y, 0.104), (c * 0.15, y, 0.104), 0.013, 8)
        f.boule(PIERRE_CLAIRE, c * 0.128, 0.212, 0.166, 0.006, 0.009, 0.006, 1, bosses=0)
        f.barre(PIERRE_CLAIRE, (c * 0.1, 0.2045, 0.176), (0, 0.2465, 0.176), 0.0018, 4)
        for k in range(1, 4):
            r = 0.0085 - k * 0.0015
            f.boule(PIERRE, c * k * 0.02, 0.2095, 0.1758, r, r * 1.1, 0.003, k, bosses=0.2)
    balustrade(f, PIERRE_CLAIRE, (-0.238, y, -0.148), (0.238, y, -0.148), 0.013, 36)
    f.boule(PIERRE_CLAIRE, 0, 0.264, 0.166, 0.007, 0.011, 0.007, 1, bosses=0)
    f.tour(
        PIERRE, [(0.0115, 0), (0.0115, 0.002), (0.004, 0.0035)], 0, 0.219, 0.1752, n=16, rx=TAU / 4
    )
    # Denticules sous la corniche
    for k in range(34):
        x = (k - 16.5) * 0.0072
        f.boite(PIERRE, x, 0.187, 0.1665, 0.0036, 0.005, 0.004)
    # Baies du tambour, balustrade de sa terrasse et oculi du dôme
    for k in range(18):
        a = (k + 0.5) * TAU / 18
        s, c = math.sin(a), math.cos(a)
        f.boite(VERRE, s * 0.0695, 0.254, c * 0.0695 + DOME, 0.011, 0.032, 0.003, ry=a)
        cadre(
            f,
            PIERRE_CLAIRE,
            s * 0.0697,
            0.254,
            c * 0.0697 + DOME,
            a,
            0.011,
            0.032,
            0.0014,
            0.0022,
            False,
        )
        if k % 2:
            f.tour(
                PIERRE_CLAIRE,
                [(0.0066, 0), (0.0066, 0.004)],
                s * 0.0765,
                0.349,
                c * 0.0765 + DOME,
                n=12,
                ry=a,
                rx=1.2,
            )
            f.tour(
                VERRE,
                [(0.0046, 0), (0.0046, 0.0048)],
                s * 0.0765,
                0.349,
                c * 0.0765 + DOME,
                n=12,
                ry=a,
                rx=1.2,
            )
    terrasse = cercle(0.102, 0.243, 24, z=DOME)
    garde_corps(f, terrasse, 0.009, 0.0011, PIERRE_CLAIRE)
    garde_corps(f, cercle(0.0225, 0.4185, 12, z=DOME), 0.006, 0.0006, "#e2a52a")
    # Rampes et lanternes du perron
    for c in (-1, 1):
        f.barre("#e2a52a", (c * 0.05, 0.044, 0.176), (c * 0.05, 0.02, 0.196), 0.0012, 5)
        for y, z in ((0.03, 0.176), (0.006, 0.196)):
            f.barre("#e2a52a", (c * 0.05, y, z), (c * 0.05, y + 0.014, z), 0.001, 4)
        lampadaire(f, c * 0.136, 0, 0.19, 0.05)
        f.barre(SOMBRE, (c * 0.0355, 0.1, 0.084), (c * 0.0355, 0.1, 0.092), 0.0008, 3)
        f.boite(AMBRE, c * 0.0355, 0.092, 0.092, 0.004, 0.008, 0.004)


# Étirés à la pose : la hauteur d'un étage y vaut le quart de sa largeur, les poteaux sont donc
# larges de peu et hauts de beaucoup
def etage_zoom(f, plante=False):
    for k in range(8):
        s, c = math.sin(k * TAU / 8), math.cos(k * TAU / 8)
        f.barre("#59646a", (s * 0.482, 0.02, c * 0.482), (s * 0.482, 0.72, c * 0.482), 0.007, 3)
        s, c = math.sin((k + 0.25) * TAU / 8), math.cos((k + 0.25) * TAU / 8)
        f.boite(AMBRE, s * 0.515, 0.665, c * 0.515, 0.035, 0.05, 0.02, ry=(k + 0.25) * TAU / 8)
    allege = [(0.484, 0.2), (0.484, 0.25), (0.476, 0.25), (0.476, 0.2)]
    f.tour(COQUE, allege, n=16, ferme=True)
    if plante:
        for k in range(12):
            a = k * TAU / 12 + 0.2
            teinte = ("#e58fb0", "#f0c94a", "#ffffff")[k % 3]
            f.boule(teinte, math.sin(a) * 0.55, 1.26, math.cos(a) * 0.55, 0.025, 0.09, 0.025, k)
        return
    for k in range(16):
        s, c = math.sin(k * TAU / 16) * 0.55, math.cos(k * TAU / 16) * 0.55
        f.barre(GRIS, (s, 0.97, c), (s, 1.32, c), 0.005, 3)
    main = [(0.556, 1.3), (0.556, 1.36), (0.542, 1.36), (0.542, 1.3)]
    f.tour(GRIS, main, n=16, ferme=True)


def etage_plante_zoom(f):
    etage_zoom(f, plante=True)


def etage_rez_zoom(f):
    for k in range(16):
        s, c = math.sin(k * TAU / 16) * 0.423, math.cos(k * TAU / 16) * 0.423
        f.barre("#59646a", (s, 0.08, c), (s, 0.72, c), 0.007, 3)
    f.tour(COQUE, [(0.426, 0.5), (0.426, 0.54), (0.416, 0.54), (0.416, 0.5)], n=16, ferme=True)
    # Portes, seuil et potelets de l'auvent
    for x in (-0.05, 0.05):
        f.boite(VERRE, x, 0.09, 0.437, 0.075, 0.42, 0.01)
        f.boite(SOMBRE, x * 0.3, 0.25, 0.445, 0.008, 0.16, 0.012)
    f.boite("#59646a", 0, 0.081, 0.53, 0.2, 0.02, 0.12)
    for x in (-0.16, 0.16):
        f.barre(COQUE, (x, 0.08, 0.68), (x, 0.61, 0.68), 0.008, 5)
        f.boite("#cfc8b4", x * 2, 0.081, 0.49, 0.1, 0.16, 0.05)
        f.boule("#5f9a3c", x * 2, 0.3, 0.49, 0.05, 0.14, 0.03, 2)
    for x in (-0.1, 0.1):
        f.boite(AMBRE, x, 0.575, 0.6, 0.04, 0.03, 0.04)


def immeuble_toit_zoom(f):
    garde_corps(f, cercle(0.27, 0.175, 12), 0.09, 0.005)
    extracteur(f, -0.02, 0.178, -0.15, 0.09)
    extracteur(f, -0.13, 0.178, -0.1, 0.07)
    # Parabole, haubans et échelons de l'antenne
    f.tour(
        COQUE,
        [(0.005, 0), (0.035, 0.012), (0.05, 0.034), (0.046, 0.034)],
        0.13,
        0.38,
        0,
        n=10,
        rz=-1.1,
    )
    for a in (0.5, 2.6, 4.7):
        f.barre(
            OMBRE, (0.1, 0.55, 0), (0.1 + math.sin(a) * 0.13, 0.178, math.cos(a) * 0.13), 0.004, 3
        )
    for k in range(6):
        y = 0.24 + k * 0.05
        f.barre(OMBRE, (0.1, y, -0.035), (0.1, y, 0.035), 0.005, 3)


# Bureaux dans un cube unité : stores, appuis et traverses entre les montants de la trame
def bureaux_etage_zoom(f):
    for k in range(8):
        x = ((k + 0.5) / 8 - 0.5) * 0.97
        for c in (-1, 1):
            f.boite(GRIS, x, 0.3, c * 0.502, 0.088, 0.035, 0.03)
            f.boite("#59646a", x, 0.74, c * 0.478, 0.093, 0.03, 0.016)
            f.boite("#59646a", x, 0.33, c * 0.478, 0.006, 0.67, 0.012)
            h = (0.0, 0.24, 0.12, 0.38, 0.0, 0.18)[(k * 5 + (c > 0) * 2) % 6]
            if h:
                f.boite("#e9e2d0", x + 0.0235, 1 - h, c * 0.4765, 0.036, h, 0.008)
    for k in range(4):
        z = ((k + 0.5) / 4 - 0.5) * 0.95
        for c in (-1, 1):
            f.boite(GRIS, c * 0.502, 0.3, z, 0.016, 0.035, 0.18)
            f.boite("#59646a", c * 0.4865, 0.74, z, 0.008, 0.03, 0.185)
            f.boite("#59646a", c * 0.4865, 0.33, z, 0.008, 0.67, 0.012)


def bureaux_rez_zoom(f):
    for c in (-1, 1):
        f.boite(VERRE, c * 0.038, 0.09, 0.437, 0.064, 0.52, 0.01)
        f.boite(SOMBRE, c * 0.01, 0.28, 0.446, 0.006, 0.2, 0.014)
        f.boite(COQUE, c * 0.155, 0.07, 0.66, 0.014, 0.66, 0.02)
        f.boite(AMBRE, c * 0.08, 0.7, 0.54, 0.04, 0.025, 0.05)
        # Jardinières le long de la vitrine
        for u in (0.25, 0.38):
            f.boite("#cfc8b4", c * u, 0.071, 0.5, 0.1, 0.13, 0.045)
            f.boule("#5f9a3c", c * u, 0.24, 0.5, 0.045, 0.12, 0.022, 4)
    f.boite("#59646a", 0, 0.071, 0.49, 0.18, 0.012, 0.08)
    for c in (-1, 1):
        f.boite("#59646a", 0, 0.62, c * 0.44 - 0.02, 0.9, 0.03, 0.02)
    for k in range(3):
        f.boite(COQUE, 0.462, 0.07, (k - 1) * 0.28 - 0.02, 0.012, 0.92, 0.02)
        f.boite(COQUE, -0.462, 0.07, (k - 1) * 0.28 - 0.02, 0.012, 0.92, 0.02)


def bureaux_toit_zoom(f):
    coins = [(-0.49, 0.3, -0.49), (0.49, 0.3, -0.49), (0.49, 0.3, 0.49), (-0.49, 0.3, 0.49)]
    for a, b in pairwise([*coins, coins[0]]):
        garde_corps(f, trajet(a, b, 6), 0.32, 0.004)
    # Hélices des groupes froids, gaine, lanterneaux et mât
    for x, z in ((-0.26, -0.08), (-0.26, 0.12), (0.2, -0.14)):
        f.tour(SOMBRE, [(0.075, 0.85), (0.075, 0.9)], x, 0, z, n=12)
        for a in (0.3, 0.3 + TAU / 4):
            f.boite("#8b989e", x, 0.9, z, 0.13, 0.03, 0.022, ry=a)
    f.boite("#b9bcbe", -0.02, 0.42, -0.1, 0.27, 0.16, 0.07)
    for k in range(4):
        x = 0.06 + k * 0.1
        f.boite(GRIS, x, 0.321, 0.25, 0.075, 0.1, 0.16)
        f.boite(VERRE, x, 0.42, 0.25, 0.06, 0.03, 0.13)
    f.barre(GRIS, (0.4, 0.3, -0.36), (0.4, 1.15, -0.36), 0.006, 5)
    for y in (0.85, 1.0):
        f.barre(GRIS, (0.4, y, -0.42), (0.4, y, -0.3), 0.004, 3)
    f.boite(AMBRE, 0.4, 1.15, -0.36, 0.02, 0.06, 0.02)


# Travée d'entrepôt : gouttière et descente, hublot du quai, feu, butoirs, grille d'aération
def halle_mur_zoom(f):
    for c in (-1, 1):
        f.boite("#8b989e", 0, 0.955, c * 0.53, 1, 0.035, 0.035)
        f.boite("#8b989e", 0.4, 0.13, c * 0.512, 0.035, 0.83, 0.02)
        for x in (-0.27, 0.0, 0.27):
            f.boite("#59646a", x, 0.6, c * 0.509, 0.012, 0.24, 0.012)
        f.boite("#59646a", 0, 0.715, c * 0.509, 0.79, 0.014, 0.012)
    for x in (-0.13, 0.13):
        f.boite(VERRE, x, 0.4, 0.519, 0.12, 0.05, 0.012)
    f.boite(SOMBRE, 0, 0.135, 0.523, 0.12, 0.02, 0.02)
    for x in (-0.36, 0.36):
        f.boite("#f0b23c", x, 0, 0.63, 0.045, 0.2, 0.03)
        f.boite(SOMBRE, x, 0.09, 0.63, 0.047, 0.04, 0.032)
    f.boite(AMBRE, -0.38, 0.47, 0.515, 0.05, 0.06, 0.02)
    f.boite(SOMBRE, 0, 0.55, 0.62, 0.06, 0.02, 0.02)
    f.boite("#59646a", 0, 0.24, -0.505, 0.34, 0.2, 0.02)
    for k in range(4):
        f.boite(GRIS, 0, 0.255 + k * 0.045, -0.517, 0.32, 0.02, 0.012)


def halle_pignon_zoom(f):
    for z in (-0.4, 0.4):
        cadre(f, COQUE, 0.011, 0.3, z, TAU / 4, 0.12, 0.3, 0.014, 0.004)
    # Porte de service, son auvent et sa lampe
    f.boite("#5b4632", 0.008, 0.01, 0.315, 0.026, 0.42, 0.055)
    f.boite(GRIS, 0.026, 0.38, 0.315, 0.006, 0.02, 0.014)
    for c in (-1, 1):
        f.boite("#f0b23c", 0.055, 0, c * 0.215, 0.014, 0.2, 0.014)
        f.boite(SOMBRE, 0.055, 0.08, c * 0.215, 0.0155, 0.04, 0.0155)
        f.boite(AMBRE, 0.028, 0.76, c * 0.16, 0.026, 0.03, 0.05)
    for k in range(5):
        f.boite(SOMBRE, 0.022, 0.66, (k - 2) * 0.076, 0.004, 0.1, 0.006)
    f.boite("#8b989e", 0.026, 0.12, 0, 0.004, 0.014, 0.05)


def halle_voute_zoom(f):
    # Nervures du bac, chemin de faîtage, lanterneaux bordés, extracteur
    for x in (-0.24, 0.0, 0.24):
        bande(f, GRIS, x - 0.008, x + 0.008, -0.01, 0.017, 0.05, math.pi - 0.05, 10)
    for debut in (0.9, 1.74):
        for a in (debut, debut + 0.25, debut + 0.5):
            bande(f, "#59646a", -0.33, 0.33, -0.01, 0.0125, a - 0.012, a + 0.012, 1)
    f.tour(GRIS, [(0.07, 0.33), (0.07, 0.345), (0.05, 0.36)], 0.42, 0, 0, n=8)
    for c in (-1, 1):
        for x in (-0.4, 0.0, 0.4):
            f.boite(OMBRE, x, 0.32, c * 0.045, 0.012, 0.05, 0.004)
        f.boite(OMBRE, 0, 0.366, c * 0.045, 0.99, 0.005, 0.005)


def halle_dent_zoom(f):
    for y in (0.36, 0.6):
        f.boite("#59646a", -0.529, y, 0, 0.018, 0.02, 0.94)
    f.boite(OMBRE, -0.53, 1.0, 0, 0.1, 0.04, 1.0)
    for z in (-0.25, 0.25):
        for c in (-1, 1):
            f.boite("#59646a", 0.095, 0.565, z + c * 0.105, 0.36, 0.07, 0.012, rz=-0.86)
    for z in (-0.42, 0.0, 0.42):
        # Raidisseurs du bac le long de la pente
        for (x, y), (x2, y2) in pairwise([(0.44, 0.2), (0.24, 0.5), (-0.08, 0.84), (-0.38, 0.985)]):
            f.barre(GRIS, (x, y + 0.004, z), (x2, y2 + 0.004, z), 0.012, 3)
    f.tour(GRIS, [(0.05, 0.98), (0.05, 1.08), (0.075, 1.1), (0.075, 1.14)], -0.35, 0, 0.18, n=8)


def cheminee_zoom(f):
    fut = [(0.5, 0.02), (0.42, 0.18), (0.36, 0.45), (0.32, 0.75), (0.31, 0.97)]
    for k in range(14):
        y = 0.1 + k * 0.048
        r = next(
            r + (r2 - r) * (y - a) / (b - a) for (r, a), (r2, b) in pairwise(fut) if a <= y <= b
        )
        f.barre(OMBRE, (-0.05, y, r + 0.03), (0.05, y, r + 0.03), 0.008, 3)
    for k in range(6):
        a = k * TAU / 6 + 0.3
        s, c = math.sin(a), math.cos(a)
        f.boite("*#ff4433", s * 0.505, 0.708, c * 0.505, 0.05, 0.012, 0.05, ry=a)
        f.barre(OMBRE, (s * 0.35, 0.655, c * 0.35), (s * 0.48, 0.69, c * 0.48), 0.014, 3)
    f.boite("#59646a", 0, 0.03, 0.5, 0.16, 0.05, 0.06)


def cuve_corps_zoom(f):
    # Viroles soudées, vanne, trou d'homme et tuyauterie de pied
    for y in (0.2, 0.52, 0.84):
        f.tour(GRIS, [(0.506, y), (0.506, y + 0.01), (0.49, y + 0.01), (0.49, y)], n=20, ferme=True)
    a = 3.6
    s, c = math.sin(a), math.cos(a)
    f.tour(
        GRIS,
        [(0.075, 0), (0.075, 0.03), (0.06, 0.04)],
        s * 0.49,
        0.2,
        c * 0.49,
        n=12,
        ry=a,
        rx=TAU / 4,
    )
    a = 5.0
    s, c = math.sin(a), math.cos(a)
    f.barre("#59727e", (s * 0.48, 0.16, c * 0.48), (s * 0.66, 0.16, c * 0.66), 0.035, 8)
    f.barre("#59727e", (s * 0.66, 0.16, c * 0.66), (s * 0.66, 0.0, c * 0.66), 0.035, 8)
    f.tour("#c2571a", [(0.055, 0.24), (0.055, 0.26)], s * 0.6, 0, c * 0.6, n=10)
    f.barre("#c2571a", (s * 0.6, 0.16, c * 0.6), (s * 0.6, 0.25, c * 0.6), 0.01, 4)


def cuve_toit_zoom(f):
    for k in range(10):
        a = (k + 0.5) * TAU / 10
        s, c = math.sin(a), math.cos(a)
        f.barre(GRIS, (s * 0.46, 0.085, c * 0.46), (s * 0.09, 0.21, c * 0.09), 0.006, 3)
    f.tour(GRIS, [(0.488, 0.045), (0.488, 0.052), (0.478, 0.052), (0.478, 0.045)], n=20, ferme=True)
    f.tour(SOMBRE, [(0.03, 0.24), (0.03, 0.27), (0.045, 0.28)], n=10)
    f.boite(AMBRE, -0.2, 0.26, 0, 0.03, 0.03, 0.03)
    f.tour("#59727e", [(0.03, 0.12), (0.03, 0.2), (0.04, 0.21)], 0.05, 0, -0.28, n=8)


def poste_zoom(f):
    # Chaînes d'isolateurs, radiateurs, coffrets et câbles au sol
    for k in range(3):
        q = -0.062 + k * 0.062
        for j in range(3):
            f.tour(
                "#8f4f3c",
                [(0.0036, 0.052 + j * 0.0035), (0.0036, 0.0535 + j * 0.0035)],
                q,
                0,
                -0.0305,
                n=8,
            )
            x = q + (j - 1) * 0.0095
            for u in (0.25, 0.5, 0.75):
                f.tour(
                    "#8f4f3c",
                    [(0.0036, 0), (0.0036, 0.0012)],
                    x,
                    0.036 + 0.014 * u,
                    0.014 - 0.002 * u,
                    n=8,
                )
        f.boite("#59646a", q, 0.011, 0.0385, 0.014, 0.016, 0.004)
        f.boite("#f0b23c", q, 0.021, 0.0409, 0.006, 0.005, 0.0006)
        f.tour(SOMBRE, [(0.0042, 0), (0.0042, 0.0016)], q - 0.0174, 0.02, 0.022, n=8, rz=TAU / 4)
        f.boite("#8b8070", q, 0.0055, -0.008, 0.012, 0.0018, 0.05)
        for c in (-1, 1):
            f.barre(GRIS, (q + c * 0.013, 0.006, -0.036), (q, 0.03, -0.036), 0.0012, 3)
    f.boite("#8b8070", 0, 0.0056, -0.034, 0.17, 0.0018, 0.008)
    # Portail et projecteurs
    for c in (-1, 1):
        f.boite(SOMBRE, 0.028 + c * 0.0075, 0.007, 0.0632, 0.014, 0.014, 0.0012)
        lampadaire(f, c * 0.097, 0.005, 0.056, 0.055, (-c * 0.008, -0.006))
    for x in (-0.093, 0.093):
        f.boite("#59646a", x, 0.011, -0.0252, 0.009, 0.011, 0.0014)
        f.boite(LUEUR, x, 0.019, -0.0243, 0.003, 0.002, 0.0008)


def reacteur_zoom(f):
    # Galerie au pied du dôme, crinoline, portes du sas et tuyauteries
    galerie = [(0.0575, 0.1235), (0.0655, 0.1235), (0.0655, 0.1255), (0.0575, 0.1255)]
    f.tour(GRIS, galerie, n=24, ferme=True)
    garde_corps(f, cercle(0.0645, 0.1255, 24), 0.008, 0.0006)
    a = 3.6
    s, c = math.sin(a), math.cos(a)
    echelle(
        f,
        (s * 0.061, 0.014, c * 0.061),
        (s * 0.061, 0.124, c * 0.061),
        (c * 0.004, 0, -s * 0.004),
        0.0006,
        22,
    )
    for y, r in ((0.134, 0.0565), (0.15, 0.0485)):
        f.tour(
            GRIS,
            [(r, y), (r, y + 0.0012), (r - 0.003, y + 0.0012), (r - 0.003, y)],
            n=24,
            ferme=True,
        )
    f.boite("#59646a", 0, 0.006, 0.0792, 0.0012, 0.016, 0.0008)
    f.boite(GRIS, 0, 0.0235, 0.0815, 0.024, 0.0018, 0.007)
    f.boite(AMBRE, 0, 0.0262, 0.0785, 0.006, 0.002, 0.002)
    for x in (-0.0125, 0.0125):
        f.boite("#f0b23c", x, 0, 0.086, 0.002, 0.008, 0.002)
    garde_corps(
        f,
        [
            (-0.0145, 0.034, 0.0565),
            (-0.0145, 0.034, 0.0765),
            (0.0145, 0.034, 0.0765),
            (0.0145, 0.034, 0.0565),
        ],
        0.006,
        0.0005,
    )
    for y in (0.018, 0.026):
        f.barre("#59727e", (-0.052, y, -0.03), (-0.078, y, -0.045), 0.003, 6)
        f.barre("#59727e", (-0.078, y, -0.045), (-0.078, 0, -0.045), 0.003, 6)
    for k in range(4):
        y = 0.04 + k * 0.034
        f.tour(GRIS, [(0.0062, y), (0.0062, y + 0.0015)], 0.066, 0, 0.04, n=10)
        f.barre(GRIS, (0.066, y, 0.04), (0.05, y, 0.03), 0.0008, 3)


def tour_refrigerante_zoom(f):
    # Escalier et passerelle de crête, tuyaux d'amenée, garde-corps du bassin
    r_haut = 0.0655 * math.sqrt(1 + (0.085 / 0.2) ** 2)
    garde_corps(f, cercle(r_haut - 0.002, 0.351, 20), 0.007, 0.0006)
    garde_corps(f, cercle(0.12, 0.009, 24), 0.008, 0.0006)

    def rayon(y):
        return 0.0655 * math.sqrt(1 + ((y - 0.265) / (0.215 if y < 0.265 else 0.2)) ** 2)

    for k in range(12):
        y, y2 = 0.034 + k * 0.0258, 0.034 + (k + 1) * 0.0258
        echelle(f, (0, y, rayon(y) + 0.003), (0, y2, rayon(y2) + 0.003), (0.004, 0, 0), 0.0006, 3)
    for a in (2.4, 3.9):
        s, c = math.sin(a), math.cos(a)
        f.barre("#59727e", (s * 0.09, 0.018, c * 0.09), (s * 0.135, 0.018, c * 0.135), 0.006, 8)
        f.barre("#59727e", (s * 0.135, 0.018, c * 0.135), (s * 0.135, 0, c * 0.135), 0.006, 8)
    for k in range(4):
        a = k * TAU / 4
        f.boite("*#ff4433", math.sin(a) * r_haut, 0.358, math.cos(a) * r_haut, 0.004, 0.004, 0.004)


def devanture_zoom(f):
    cadre(f, COQUE, -0.024, 0.014, 0.0515, 0, 0.1, 0.048, 0.0026, 0.0018, petits_bois=False)
    for x in (-0.049, -0.024, 0.001):
        f.boite(COQUE, x, 0.0145, 0.0518, 0.0014, 0.047, 0.0024)
    f.boite(VERRE, 0.058, 0.022, 0.0522, 0.019, 0.034, 0.0012)
    f.boite("#e2a52a", 0.0685, 0.028, 0.053, 0.0015, 0.007, 0.0015)
    f.boite(AMBRE, 0.0785, 0.05, 0.0535, 0.004, 0.008, 0.005)
    for x in (-0.08, 0.08):
        f.barre(SOMBRE, (x, 0.05, 0.051), (x, 0.062, 0.09), 0.0009, 3)
    extracteur(f, 0.05, 0.115, -0.025, 0.02)
    f.boite("#59646a", 0, 0, -0.0508, 0.022, 0.055, 0.002)


def maison_zoom(f):
    for x in (-0.021, 0.021):
        for c in (-1, 1):
            a = 0 if c > 0 else TAU / 2
            cadre(f, "#ffffff", x, 0.016, c * 0.0262, a, 0.012, 0.013, 0.001, 0.0012)
            for d in (-1, 1):
                f.boite("#3b6f8f", x + d * 0.0098, 0.0155, c * 0.0257, 0.0055, 0.014, 0.002)
    f.boule("#e2a52a", 0.0038, 0.015, 0.0272, 0.0008, 0.0008, 0.0008, 1, bosses=0)
    f.boite("#cfc6b2", 0, 0.004, 0.0305, 0.018, 0.0022, 0.008)
    f.boite("#c4553a", 0, 0.0305, 0.029, 0.02, 0.0018, 0.009, rx=0.35)
    f.boite("#dcdccf", 0.02, 0.08, -0.01, 0.0125, 0.002, 0.0125)
    for c in (-1, 1):
        f.barre(GRIS, (-0.039, 0.0365, c * 0.0325), (0.039, 0.0365, c * 0.0325), 0.0012, 5)
        f.barre(GRIS, (0.0352, 0.004, c * 0.026), (0.0352, 0.037, c * 0.026), 0.0009, 4)
        # Rangs de tuiles
        for k in range(1, 5):
            u = k / 5
            f.boite(
                "#a8432c", 0, 0.041 + 0.028 * u + 0.0002, c * 0.031 * (1 - u), 0.077, 0.0012, 0.0022
            )
    f.barre("#a8432c", (-0.0392, 0.0694, 0), (0.0392, 0.0694, 0), 0.0018, 6)


def ecolodge_zoom(f):
    clair = "#d8b27c"
    # Rambarde de la terrasse, porte, bancs, volets et souche
    garde_corps(f, trajet((-0.042, 0.005, 0.043), (0.01, 0.005, 0.043), 5), 0.009, 0.0007, clair)
    for c in (-1, 1):
        garde_corps(
            f, trajet((c * 0.042, 0.005, 0.043), (c * 0.042, 0.005, 0.022), 3), 0.009, 0.0007, clair
        )
    f.boule("#e2a52a", 0.027, 0.016, 0.0275, 0.0008, 0.0008, 0.0008, 1, bosses=0)
    f.boite("#cfc6b2", 0.023, 0, 0.049, 0.016, 0.0028, 0.008)
    banc(f, -0.022, 0.005, 0.0325, 0.018)
    for x in (-0.018, 0.018):
        f.boite(VERRE, x, 0.013, -0.0255, 0.012, 0.012, 0.002)
        cadre(f, clair, x, 0.013, -0.026, TAU / 2, 0.012, 0.012, 0.001, 0.0012)
    for k in range(3):
        f.boite("#6b4a2a", 0, 0.012 + k * 0.007, 0, 0.0668, 0.0007, 0.0508)
    f.tour(SOMBRE, [(0.0055, 0.074), (0.0055, 0.0755)], -0.018, 0, -0.01, n=8)
    f.boite(AMBRE, 0.033, 0.024, 0.0268, 0.002, 0.0035, 0.002)
    for k in range(7):
        f.boule(
            ("#f0c94a", "#e58fb0")[k % 2],
            -0.032 + k * 0.0105,
            0.0525 + 0.0115 * (k % 2),
            -0.012 + k % 2 * 0.004,
            0.0022,
            0.002,
            0.0022,
            k,
        )


def aerogare_zoom(f):
    for x in (-0.0205, -0.0105, 0.0105, 0.0205):
        f.boite("#59646a", x, 0, 0.0362, 0.0012, 0.04, 0.0016)
    for y in (0.014, 0.027):
        f.boite("#59646a", 0, y, 0.0362, 0.065, 0.0012, 0.0016)
        f.boite("#59646a", 0, y, -0.0362, 0.065, 0.0012, 0.0016)
    # Passerelle : hublots, soufflet, roues ; engins de piste au pied
    for k in range(5):
        for c in (-1, 1):
            f.boite(VERRE, 0.02 + c * 0.0061, 0.0205, 0.044 + k * 0.009, 0.0008, 0.004, 0.006)
    f.boite(SOMBRE, 0.02, 0.0152, 0.0905, 0.0135, 0.0136, 0.003)
    for x in (0.0165, 0.0235):
        f.roue(x, 0.002, 0.084, 0.002, 0.002)
    f.boite("#f0b23c", -0.012, 0.0012, 0.052, 0.007, 0.005, 0.012, 0.001)
    f.boite(VERRE, -0.012, 0.0062, 0.0545, 0.006, 0.0032, 0.005)
    for k in range(2):
        f.boite(GRIS, -0.012, 0.0012, 0.0635 + k * 0.0095, 0.006, 0.0042, 0.0075)
        f.boite(("#c4553a", "#2f8fb8")[k], -0.012, 0.0054, 0.0635 + k * 0.0095, 0.005, 0.003, 0.005)
    # Voûte : nervures et verrières
    n = 10
    for x in (-0.022, 0.022):
        dos = [
            (math.cos(k * math.pi / n) * 0.0548, 0.0405 + math.sin(k * math.pi / n) * 0.0345)
            for k in range(n + 1)
        ]
        for (z, y), (z2, y2) in pairwise(dos):
            f.barre(GRIS, (x, y, z), (x, y2, z2), 0.0009, 3)
    for c in (-1, 1):
        f.boite(VERRE, 0, 0.0662, c * 0.0287, 0.03, 0.0028, 0.012, rx=c * 0.42)
        f.boite(AMBRE, 0, 0.0385, c * 0.048, 0.05, 0.0012, 0.003)


def tour_controle_zoom(f):
    for k in range(12):
        a = k * TAU / 12
        s, c = math.sin(a), math.cos(a)
        f.barre(COQUE, (s * 0.0305, 0.194, c * 0.0305), (s * 0.0375, 0.222, c * 0.0375), 0.0009, 4)
    galerie = [(0.03, 0.1885), (0.039, 0.1885), (0.039, 0.1905), (0.03, 0.1905)]
    f.tour(GRIS, galerie, n=20, ferme=True)
    garde_corps(f, cercle(0.038, 0.1905, 16), 0.0075, 0.0005)
    # Radar, mâts, porte et baies du fût
    f.barre(GRIS, (0.018, 0.236, 0), (0.018, 0.252, 0), 0.0012, 5)
    f.boite("#c2571a", 0.018, 0.252, 0, 0.022, 0.006, 0.002, ry=0.6)
    for a in (2.2, 3.8):
        x, z = math.sin(a) * 0.024, math.cos(a) * 0.024
        f.barre(GRIS, (x, 0.234, z), (x, 0.262, z), 0.0006, 3)
    f.boite(AMBRE, 0, 0.29, 0, 0.004, 0.004, 0.004)
    for k in range(5):
        y = 0.062 + k * 0.021
        f.boite(VERRE, 0, y, 0.0138 - k * 0.0006, 0.005, 0.009, 0.002)
    f.boite("#59646a", 0, 0, 0.0245, 0.011, 0.016, 0.006)
    f.boite(COQUE, 0, 0.0165, 0.0275, 0.017, 0.0018, 0.013)


def autoroute_zoom(f):
    # Caméras et feux des portiques, chasse-neige des musoirs, cabines et haubans d'auvent
    for x in (-0.28, 0.28):
        for z in (-0.12, -0.05, 0.02):
            f.boite(SOMBRE, x, 0.156, z, 0.012, 0.005, 0.006)
            f.boite(AMBRE, x + 0.0055, 0.1105 - 0.006, z, 0.008, 0.0025, 0.012)
        for z in (-0.17, 0.07):
            f.tour(GRIS, [(0.012, 0), (0.012, 0.004)], x, 0, z, n=8)
            echelle(f, (x + 0.0075, 0.012, z), (x + 0.0062, 0.15, z), (0, 0, 0.003), 0.0005, 12)
    for x in (0, 0.07, 0.14, 0.21):
        for k in range(3):
            f.boite(SOMBRE, x, 0.0035 + k * 0.0042, 0.1785, 0.0125, 0.0018, 0.0015)
        f.boite(OMBRE, x, 0.0392, 0.24, 0.017, 0.0022, 0.034)
        f.boite("#59646a", x, 0.0095, 0.2555, 0.0075, 0.024, 0.0014)
        f.boite(LUEUR, x + 0.0045, 0.0205, 0.2, 0.0012, 0.005, 0.005)
        for z in (0.21, 0.27):
            f.boite("#f0b23c", x, 0.009, z, 0.0032, 0.009, 0.0032)
        for k in range(3):
            f.boite("#d2321e", x + 0.014 + k * 0.011, 0.0216, 0.2, 0.0045, 0.0043, 0.0043)
        for z in (0.195, 0.285):
            f.barre(GRIS, (x, 0.055, z), (x, 0.072, z + (0.012 if z < 0.24 else -0.012)), 0.0012, 3)
    for k in range(6):
        f.boite(AMBRE, -0.02 + k * 0.05, 0.0675, 0.24, 0.02, 0.003, 0.006)
    # Bornes d'appel et balises du terre-plein
    for k in range(13):
        f.boite("#f0b23c", -0.36 + k * 0.06, 0.0248, -0.05, 0.003, 0.004, 0.002)
    for x in (-0.33, 0.33):
        f.boite("#e06a3a", x, 0, -0.156, 0.006, 0.018, 0.006)
        f.boite(COQUE, x, 0.018, -0.156, 0.0075, 0.0015, 0.0075)


def thermique_zoom(f):
    x, z = -0.1, -0.08
    # Portes, auvents et gaines de la chaufferie
    for u in (-0.045, 0.045):
        f.boite("#59646a", x + u, 0.014, z + 0.0862, 0.03, 0.03, 0.002)
        for k in range(4):
            f.boite("#8b989e", x + u, 0.018 + k * 0.007, z + 0.0876, 0.028, 0.0012, 0.0016)
        f.boite(GRIS, x + u, 0.0455, z + 0.0905, 0.036, 0.002, 0.012)
        f.boite(AMBRE, x + u, 0.0425, z + 0.0885, 0.006, 0.002, 0.004)
    for y in (0.066, 0.126, 0.186):
        for c in (-1, 1):
            f.boite("#59646a", x, y, z + c * 0.0862, 0.0018, 0.032, 0.0018)
    for c in (-1, 1):
        f.boite("#8b989e", x, 0.257, z + c * 0.0915, 0.176, 0.006, 0.007)
        for k in range(6):
            garde_corps(
                f,
                trajet(
                    (x + c * 0.0985, 0.034 + k * 0.048, z - 0.044),
                    (x + c * 0.0985, 0.034 + k * 0.048, z + 0.044),
                    4,
                ),
                0.011,
                0.0006,
            )
    for k in range(3):
        f.barre(
            "#59727e", (0.004 + k * 0.028, 0.168, -0.1), (0.004 + k * 0.028, 0.19, -0.1), 0.0045, 7
        )
        f.barre(
            "#59727e",
            (0.004 + k * 0.028, 0.19, -0.1),
            (x + 0.084, 0.19 + k * 0.012, -0.1),
            0.0035,
            6,
        )
    for a in trajet((-0.015, 0.1605, -0.066), (0.085, 0.1605, -0.066), 6):
        f.barre(GRIS, a, a + Vector((0, 0.01, 0)), 0.0006, 3)
    f.barre(GRIS, (-0.015, 0.1705, -0.066), (0.085, 0.1705, -0.066), 0.0006, 3)
    # Convoyeur : lisses et rouleaux
    pied, tete = Vector((-0.267, 0.052, 0.137)), Vector((-0.132, 0.178, -0.017))
    cote = (tete - pied).cross(Vector((0, 1, 0))).normalized() * 0.0125
    for c in (-1, 1):
        haut = Vector((0, 0.013, 0))
        garde_corps(f, trajet(pied + cote * c + haut, tete + cote * c + haut, 10), 0.009, 0.0006)
    # Chargeuse au pied du tas
    f.boite("#f0b23c", -0.2, 0.005, 0.09, 0.024, 0.01, 0.014, 0.001)
    f.boite(VERRE, -0.196, 0.015, 0.09, 0.01, 0.009, 0.011)
    f.boite("#f0b23c", -0.196, 0.024, 0.09, 0.012, 0.0015, 0.013)
    for u in (-0.008, 0.008):
        for c in (-1, 1):
            f.roue(-0.2 + u, 0.005, 0.09 + c * 0.0075, 0.005, 0.003, "z")
    f.boite("#59646a", -0.219, 0.002, 0.09, 0.008, 0.008, 0.018, rz=0.3)
    for u in (-0.03, 0.08):
        lampadaire(f, u, 0, 0.03, 0.06, (0, 0.012))


def digesteur_zoom(f):
    # Agitateurs, passerelle et tuyau de gaz ; la cuve s'étire en hauteur
    garde_corps(f, cercle(0.51, 0.316, 16), 0.05, 0.004)
    for a in (1.2, 3.1, 5.2):
        s, c = math.sin(a), math.cos(a)
        f.barre("#59646a", (s * 0.5, 0.2, c * 0.5), (s * 0.6, 0.24, c * 0.6), 0.02, 6)
        f.boite("#f0b23c", s * 0.61, 0.215, c * 0.61, 0.05, 0.05, 0.06, ry=a)
    a = 0.4
    s, c = math.sin(a), math.cos(a)
    f.barre("#f0b23c", (s * 0.56, 0.0, c * 0.56), (s * 0.56, 0.35, c * 0.56), 0.016, 6)
    f.barre("#f0b23c", (s * 0.56, 0.35, c * 0.56), (s * 0.45, 0.42, c * 0.45), 0.016, 6)
    a = 1.75
    s, c = math.sin(a), math.cos(a)
    echelle(
        f,
        (s * 0.545, 0, c * 0.545),
        (s * 0.53, 0.36, c * 0.53),
        (c * 0.035, 0, -s * 0.035),
        0.005,
        9,
    )
    for k in range(12):
        a = (k + 0.5) * TAU / 12
        f.tour(
            GRIS,
            [(0.012, 0), (0.012, 0.012)],
            math.sin(a) * 0.5,
            0.12,
            math.cos(a) * 0.5,
            n=6,
            ry=a,
            rx=TAU / 4,
        )
    f.barre(AMBRE, (0, 0.64, 0), (0, 0.68, 0), 0.01, 5)


def friche_zoom(f):
    # Tôles tombées, cornières rouillées, palettes, pneus et clôture couchée
    rouille, sale = "#8f4f3c", "#6b5f58"
    for k in range(9):
        u, v = (k * 0.618 + 0.1) % 1, (k * 0.37 + 0.3) % 1
        f.boite(
            sale if k % 2 else rouille,
            -0.25 + u * 0.27,
            0.003,
            -0.1 + v * 0.15,
            0.03,
            0.0014,
            0.014,
            ry=k * 1.3,
            rz=0.12,
        )
    for k in range(7):
        x = -0.27 + k * 0.045
        f.barre(rouille, (x, 0.004, -0.06 + 0.02 * (k % 3)), (x + 0.03, 0.012, -0.03), 0.0014, 4)
    for x, z, a in ((0.15, 0.03, 0.3), (0.156, 0.034, 0.5)):
        y = 0.0 if a < 0.4 else 0.008
        for k in range(4):
            f.boite("#b08a5a", x, y + 0.005, z + (k - 1.5) * 0.008, 0.032, 0.0018, 0.0055, ry=0)
        for c in (-1, 0, 1):
            f.boite("#b08a5a", x + c * 0.013, y, z, 0.0025, 0.005, 0.03)
    for x, y, z in ((0.075, 0, 0.15), (0.075, 0.005, 0.151), (0.088, 0, 0.163)):
        f.tour(
            SOMBRE,
            [
                (0.008, y),
                (0.0085, y + 0.0025),
                (0.008, y + 0.005),
                (0.0045, y + 0.005),
                (0.0045, y),
            ],
            x,
            0,
            z,
            n=12,
            ferme=True,
        )
    for k in range(8):
        x = -0.28 + k * 0.034
        f.barre(
            "#7e858a",
            (x, 0, 0.225),
            (x + 0.004 * (k % 3), 0.026 - 0.006 * (k % 3), 0.225 + 0.004 * (k % 2)),
            0.001,
            3,
        )
        if k % 3:
            f.barre("#7e858a", (x - 0.034, 0.018, 0.225), (x, 0.02, 0.226), 0.0006, 3)
    # Fissures de la cheminée, échelons et lierre des murs
    for k in range(14):
        y = 0.04 + k * 0.016
        f.barre(sale, (0.196, y, -0.108 - y * 0.03), (0.204, y, -0.108 - y * 0.03), 0.0007, 3)
    for k in range(16):
        u, v = (k * 0.618) % 1, (k * 0.41) % 1
        f.boule(
            "#5f9a3c", -0.28 + u * 0.16, 0.01 + v * 0.07, -0.122, 0.008, 0.007, 0.004, k, bosses=0.5
        )
    for k in range(5):
        f.boite(rouille, -0.29, 0.034 + k * 0.003, -0.1 + k * 0.03, 0.004, 0.03, 0.0014)


def seveso_zoom(f):
    # Sphères : escalier et passerelle de tête ; colonnes : échelles à crinoline ; rack : vannes
    for x, z in ((-0.24, 0.1), (-0.1, 0.15), (-0.23, 0.25)):
        garde_corps(f, cercle(0.019, 0.1325, 10, x, z), 0.009, 0.0006)
        marches = [
            (x + math.sin(a) * 0.066, 0.004 + k * 0.0066, z + math.cos(a) * 0.066)
            for k in range(12)
            for a in [1.0 + k * 0.22]
        ]
        for k, (u, y, w) in enumerate(marches):
            f.boite(GRIS, u, y, w, 0.009, 0.0012, 0.006, ry=1.0 + k * 0.22)
        garde_corps(f, marches, 0.009, 0.0005)
        for y in (0.045, 0.105):
            r = 0.0607 * math.sqrt(1 - ((y - 0.075) / 0.06) ** 2)
            f.tour(
                GRIS,
                [(r, y), (r, y + 0.0012), (r - 0.003, y + 0.0012), (r - 0.003, y)],
                x,
                0,
                z,
                n=18,
                ferme=True,
            )
    for x, z, d, h in (
        (-0.02, -0.17, 0.045, 0.32),
        (0.06, -0.2, 0.035, 0.26),
        (0.12, -0.15, 0.05, 0.22),
        (-0.09, -0.2, 0.035, 0.2),
    ):
        r = d / 2
        echelle(
            f,
            (x, 0.02, z + r * 1.12),
            (x, h, z + r * 1.12),
            (0.0035, 0, 0),
            0.0006,
            round(h / 0.013),
        )
        f.tour(
            "#59646a",
            [(0.005, 0), (0.005, 0.003)],
            x - r * 0.7,
            0.03,
            z + r * 0.72,
            n=10,
            ry=-0.78,
            rx=TAU / 4,
        )
        f.boite("*#ff4433", x, h + r * 0.5, z, 0.004, 0.005, 0.004)
    for k in range(-4, 4):
        x = k * 0.07 + 0.035
        z = (-0.05, -0.03, -0.01)[k % 3]
        f.tour("#59646a", [(0.0066, 0), (0.0066, 0.005)], x, 0.081, z, n=10, rz=TAU / 4)
        f.barre("#59646a", (x - 0.0025, 0.085, z), (x - 0.0025, 0.096, z), 0.0009, 4)
        f.tour("#d2321e", [(0.005, 0.096), (0.005, 0.0975)], x - 0.0025, 0, z, n=10)
    garde_corps(f, trajet((-0.29, 0.089, -0.063), (0.29, 0.089, -0.063), 16), 0.011, 0.0007)
    for x, z in ((0.0, 0.03), (0.22, 0.03), (-0.17, 0.03)):
        lampadaire(f, x, 0, z, 0.07, (0, 0.012))
    for x in (-0.05, 0.05):
        f.tour("#d2321e", [(0.0035, 0), (0.0035, 0.012), (0.002, 0.015)], x, 0, 0.055, n=8)


def portique_zoom(f):
    # Nez de flèche, passerelle le long du tablier, échelles des pieds et cabine
    for c in (-1, 1):
        garde_corps(
            f, trajet((c * 0.0235, 0.2405, -0.06), (c * 0.0235, 0.2405, 0.22), 16), 0.008, 0.0006
        )
        echelle(f, (c * 0.0415, 0.01, -0.05), (c * 0.0415, 0.21, -0.05), (0, 0, 0.0035), 0.0006, 15)
        for z in (-0.05, 0.05):
            for d in (-0.008, 0.008):
                f.roue(c * 0.034, 0.0028, z + d, 0.0028, 0.0145)
            f.boite("#f0b23c", c * 0.034, 0.012, z, 0.0127, 0.01, 0.0157)
        f.boite(AMBRE, c * 0.018, 0.2145, 0.12, 0.005, 0.003, 0.008)
    f.boite(COQUE, 0.026, 0.2145, 0.062, 0.015, 0.0025, 0.016)
    for z in (-0.052, -0.04, -0.028):
        f.boite("#59646a", 0, 0.23, z, 0.0306, 0.01, 0.006)
    f.boite("*#ff4433", 0, 0.287, 0.045, 0.004, 0.005, 0.004)


def portique_rail_zoom(f):
    for c in (-1, 1):
        garde_corps(
            f, trajet((c * 0.0245, 0.206, -0.2), (c * 0.0245, 0.206, 0.2), 14), 0.013, 0.0007
        )
        z = c * 0.185
        echelle(f, (0.0425, 0.008, z), (0.0215, 0.196, z), (0, 0, 0.004), 0.0007, 15)
        for x in (-0.034, 0.034):
            f.roue(x, 0.003, z, 0.0042, 0.0165, "z")
        f.boite("*#ff4433", 0, 0.2142, c * 0.2, 0.005, 0.005, 0.005)
    f.boite(VERRE, 0, 0.183, 0.085, 0.016, 0.014, 0.016)
    f.boite(COQUE, 0, 0.197, 0.085, 0.018, 0.002, 0.018)
    for z in (0.04, 0.06):
        f.tour("#59646a", [(0.007, 0.234), (0.007, 0.236)], 0, 0, z, n=10)


def phare_zoom(f):
    garde_corps(f, cercle(0.0162, 0.138, 12), 0.008, 0.0005)
    for k in range(8):
        s, c = math.sin(k * TAU / 8) * 0.0093, math.cos(k * TAU / 8) * 0.0093
        f.barre(SOMBRE, (s, 0.138, c), (s, 0.156, c), 0.0005, 3)
    f.boite("#5b4632", 0, 0.014, 0.0195, 0.007, 0.013, 0.002)
    for k in range(3):
        f.boite(VERRE, 0, 0.046 + k * 0.029, 0.0183 - k * 0.0021, 0.0035, 0.007, 0.0015)
    for k in range(4):
        f.boite("#cfc6b2", 0, 0.0105 - k * 0.0035, 0.032 + k * 0.004, 0.012, 0.004, 0.005)
    f.boule(GRIS, 0, 0.176, 0, 0.0018, 0.0025, 0.0018, 1, bosses=0)


def chateau_eau_zoom(f):
    garde_corps(f, cercle(0.089, 0.346, 20), 0.012, 0.0009)
    f.tour(GRIS, [(0.012, 0.364), (0.012, 0.372), (0.004, 0.378)], n=10)
    f.boite("#59646a", 0, 0.004, 0.0385, 0.018, 0.028, 0.012)
    for k in range(5):
        f.boite(VERRE, 0, 0.06 + k * 0.028, 0.0292 - k * 0.0011, 0.007, 0.011, 0.002)
    for k in range(12):
        a = k * TAU / 12
        s, c = math.sin(a), math.cos(a)
        f.barre(GRIS, (s * 0.026, 0.202, c * 0.026), (s * 0.0905, 0.27, c * 0.0905), 0.0012, 3)
    f.barre("#59727e", (0.03, 0, -0.03), (0.021, 0.2, -0.021), 0.004, 6)


def borne_zoom(f):
    # Écran cerclé, voyant de charge, pistolet et butée de roue
    cadre(f, SOMBRE, 0, 0.098, 0.022, 0, 0.036, 0.034, 0.002, 0.0012, petits_bois=False)
    decoupe_eclair = [
        (0.004, 0.014),
        (-0.008, -0.002),
        (-0.001, -0.002),
        (-0.004, -0.014),
        (0.008, 0.003),
    ]
    f.peau(
        "#ffffff",
        [
            [(x, 0.068 + y, z) for x, y in [*decoupe_eclair, (0.001, 0.003)]]
            for z in (0.0195, 0.0215)
        ],
    )
    f.boite(SOMBRE, 0.03, 0.052, 0.018, 0.008, 0.022, 0.009, 0.001)
    f.boite("*#35d36a", 0, 0.1695, 0, 0.03, 0.002, 0.03)
    for k in range(5):
        f.boite("#59646a", 0, 0.02 + k * 0.005, -0.0205, 0.032, 0.002, 0.0015)
    for x in (-0.03, 0.03):
        f.tour("#f0b23c", [(0.0035, 0.008), (0.0035, 0.032)], x, 0, 0.025, n=8)


def barrage_zoom(f):
    # Garde-corps du couronnement, joints de plots, échelles, projecteurs
    def sur(a, r):
        return math.sin(a) * r, 0.2 - math.cos(a) * r

    for r in (0.3695, 0.4325):
        crete = [
            (x, 0.26 if r > 0.4 else 0.27, z)
            for k in range(-12, 13)
            for x, z in [sur(k * 0.0575, r)]
        ]
        garde_corps(f, crete, 0.009, 0.0007)
    for k in range(-6, 6):
        a = (k + 0.5) * 0.1
        if abs(a) > 0.26:
            (x, z), (x2, z2) = sur(a, 0.3575), sur(a, 0.3735)
            f.barre("#aeb6b6", (x, 0.004, z), (x2, 0.246, z2), 0.0011, 3)
    for a in (-0.42, 0.42):
        (x, z), (x2, z2) = sur(a, 0.3555), sur(a, 0.3715)
        echelle(
            f,
            (x, 0.01, z),
            (x2, 0.25, z2),
            (math.cos(a) * 0.0035, 0, math.sin(a) * 0.0035),
            0.0006,
            15,
        )
    for k in range(-6, 7, 2):
        x, z = sur(k * 0.1 + 0.05, 0.4)
        f.boite("#f1efe6", x, 0.2602, z, 0.014, 0.0008, 0.002, ry=-(k * 0.1 + 0.05))


def maree_zoom(f):
    for c in (-1, 1):
        garde_corps(
            f,
            trajet((-0.36, 0.081, c * 0.0275), (0.36, 0.081, c * 0.0275), 20),
            0.008,
            0.0006,
        )
    for k in range(-6, 6):
        x = k * 0.064 + 0.03
        for c in (-1, 1):
            f.barre(SOMBRE, (x + c * 0.01, 0.046, 0.034), (x + c * 0.01, 0.066, 0.034), 0.0008, 3)
        f.boite("#f0b23c", x, 0.0665, 0.033, 0.026, 0.0035, 0.005)
    for x in (-0.2, -0.15):
        echelle(f, (x - 0.004, 0.075, -0.026), (x - 0.004, 0.135, -0.026), (0, 0, 0.003), 0.0005, 9)
    f.boite(VERRE, -0.175, 0.149, 0.0455, 0.018, 0.006, 0.0012)
    for k in range(-5, 6):
        f.tour(SOMBRE, [(0.0022, 0.064), (0.003, 0.068)], k * 0.064, 0, 0.055, n=8)


def eolienne_zoom(f):
    # Porte et son escalier, passerelle de nacelle, anémomètre
    for k in range(4):
        f.boite("#8b989e", 0, 0.0025 * k, 0.0275 - k * 0.0025, 0.01, 0.0026, 0.0026)
    for x in (-0.005, 0.005):
        f.barre(GRIS, (x, 0.002, 0.028), (x, 0.014, 0.0275), 0.0003, 3)
        f.barre(GRIS, (x, 0.014, 0.0275), (x, 0.021, 0.0195), 0.0003, 3)
    f.boite(AMBRE, 0, 0.034, 0.017, 0.002, 0.0015, 0.002)
    garde_corps(
        f,
        [
            (-0.009, 0.516, -0.026),
            (-0.009, 0.516, -0.002),
            (0.009, 0.516, -0.002),
            (0.009, 0.516, -0.026),
        ],
        0.004,
        0.0003,
    )
    f.barre(GRIS, (0, 0.519, -0.034), (0, 0.529, -0.034), 0.0004, 3)
    f.boite(GRIS, 0, 0.529, -0.034, 0.007, 0.0008, 0.0008)
    for y in (0.17, 0.33):
        r = 0.0172 - 0.0158 * y
        f.tour("#cfd4d4", [(r, y), (r, y + 0.0012)], n=16)


def pylone_zoom(f):
    # Échelons, collerettes et plaque de pied : le mât passe de 0,0105 à 0,002 de rayon
    for k in range(26):
        y = 0.02 + k * 0.0045
        r = 0.0095 - 0.047 * y
        f.barre(OMBRE, (-0.0035, y, r + 0.0012), (0.0035, y, r + 0.0012), 0.0004, 3)
    for y, r in ((0.05, 0.0072), (0.13, 0.0052)):
        f.tour(OMBRE, [(r, y), (r, y + 0.002)], n=12)
    for k in range(6):
        a = k * TAU / 6
        f.tour(
            SOMBRE,
            [(0.0011, 0.004), (0.0011, 0.0056)],
            math.sin(a) * 0.0122,
            0,
            math.cos(a) * 0.0122,
            n=6,
        )
    f.boite("#ffc93a", 0, 0.03, 0.0085, 0.006, 0.006, 0.0015)
    f.boite("*#ff4433", 0, 0.172, 0, 0.003, 0.003, 0.003)


def panneau_zoom(f):
    # Onduleur, câbles et pieux ; deux traverses de rive
    f.boite(GRIS, 0.028, 0.008, -0.006, 0.01, 0.012, 0.005)
    f.boite(LUEUR, 0.028, 0.015, -0.0088, 0.004, 0.0015, 0.0008)
    f.barre(SOMBRE, (0.028, 0.009, -0.006), (-0.028, 0.007, -0.004), 0.0008, 3)
    for x in (-0.028, 0.028):
        f.tour("#8b8070", [(0.006, 0), (0.005, 0.0025)], x, 0, 0, n=8)
        f.barre("#7e858a", (x, 0.0165, 0.024), (x, 0.045, -0.023), 0.0013, 3)


def biomasse_zoom(f):
    # Ficelles des balles, cales des grumes, vannes du gaz, fourche
    for k in range(9):
        x, y = -0.27 + k % 3 * 0.055, k // 6 * 0.03
        z = 0.06 + k // 3 % 2 * 0.05
        for h in (0.008, 0.021):
            f.tour("#8a6a2c", [(0.0237, y + h), (0.0237, y + h + 0.0009)], x, 0, z, n=12)
    for z in (-0.122, -0.038):
        for x in (-0.25, -0.15):
            f.boite("#5b4632", x, 0, z, 0.006, 0.03, 0.005)
    for x, z, a in ((0.1, 0.008, 0), (0.2, 0.075, 0)):
        f.tour("#59646a", [(0.0065, -0.002), (0.0065, 0.002)], x, 0.012, z, n=10, rx=TAU / 4, ry=a)
        f.barre("#59646a", (x, 0.012, z), (x, 0.024, z), 0.0008, 3)
        f.tour("#d2321e", [(0.0045, 0.024), (0.0045, 0.0253)], x, 0, z, n=10)
    for k in range(4):
        f.boite("#59646a", 0.15, 0.004 + k * 0.004, 0.0463, 0.02, 0.0018, 0.0012)


def entreprise_zoom(f):
    x0, z0 = TOUR
    # Garde-corps des dalles, traverse des façades, luminaires en sous-face
    for k in range(ETAGES):
        haut = PIED + (k + 1) * ETAGE
        marge = 0.026 if k % 4 == 3 else 0.0145
        bord = plan_de_tour(k + 1, haut - 0.002, marge)
        garde_corps(f, [*bord, bord[0]], 0.0125, 0.0007, "#c3ccd0")
        y = PIED + k * ETAGE + 0.034
        contour = plan_de_tour(k + 0.45, y, 0.0024)
        for j in range(1, 12, 2):
            f.barre("#59646a", contour[j], contour[(j + 1) % 12], 0.0009, 3)
        dessous = plan_de_tour(k + 1, haut - 0.0168, 0.008)
        for j in range(0, 12, 2):
            p = Vector(dessous[j]).lerp(Vector(dessous[j + 1]), 0.5)
            f.boite(AMBRE, p.x, p.y, p.z, 0.007, 0.0014, 0.007)
    # Portes, paillasson et bornes de l'entrée
    for c in (-1, 1):
        f.boite(COQUE, x0 + c * 0.0305, 0.0475, z0 + 0.1595, 0.002, 0.042, 0.002)
        f.boite(SOMBRE, x0 + c * 0.004, 0.062, z0 + 0.1605, 0.0012, 0.014, 0.002)
        f.barre(
            COQUE, (x0 + c * 0.045, 0.047, z0 + 0.18), (x0 + c * 0.045, 0.098, z0 + 0.18), 0.0018, 6
        )
    f.boite(COQUE, x0, 0.0475, z0 + 0.1595, 0.0014, 0.042, 0.002)
    f.boite("#59646a", x0, 0.0472, z0 + 0.174, 0.045, 0.0018, 0.018)
    # Couronne : machines et échelle
    toit = PIED + ETAGES * ETAGE
    for k in range(3):
        a = k * TAU / 3 + 0.4
        extracteur(f, x0 + math.sin(a) * 0.074, toit + 0.0215, z0 + math.cos(a) * 0.074, 0.016)
    # Serre : lisses, porte et bancs
    x1, z1 = 0.22, 0.14
    for a in (0.3, 0.75, 1.15):
        r, y = 0.1915 * math.cos(a), 0.078 + 0.1715 * math.sin(a)
        f.tour(
            BLANC,
            [(r, y), (r, y + 0.0025), (r - 0.004, y + 0.0025), (r - 0.004, y)],
            x1,
            0,
            z1,
            n=28,
            ferme=True,
        )
    f.boite(BLANC, x1 - 0.02, 0.047, z1 + 0.193, 0.042, 0.056, 0.022, 0.002)
    f.boite(FACADE, x1 - 0.02, 0.05, z1 + 0.205, 0.032, 0.046, 0.002)
    f.boite(SOMBRE, x1 - 0.02, 0.05, z1 + 0.2064, 0.0012, 0.046, 0.001)
    # Passerelle : main courante ; aire de drones : garde-corps et feux
    x, z = -0.33, 0.14
    garde_corps(f, cercle(0.0745, 0.262, 6, x, z), 0.011, 0.0007, "#c3ccd0")
    echelle(f, (x + 0.0125, 0.075, z), (x + 0.0125, 0.235, z), (0, 0, 0.004), 0.0007, 18)
    for k in range(6):
        a = k * TAU / 6
        f.boite(AMBRE, x + math.sin(a) * 0.056, 0.257, z + math.cos(a) * 0.056, 0.004, 0.003, 0.004)
    # Parvis : lampadaires, fontaine du bassin, jardinières et arceaux à vélos
    for k in range(6):
        a = k * TAU / 6
        lampadaire(f, math.sin(a) * 0.425, 0.047, math.cos(a) * 0.425, 0.062)
    vasque = [(0.014, 0.054), (0.007, 0.064), (0.007, 0.078), (0.03, 0.086), (0.03, 0.09)]
    f.tour(BLANC, vasque, -0.12, 0, 0.29, n=14)
    f.tour("*#bfe6f2", [(0.0035, 0.09), (0.002, 0.108), (0.006, 0.116)], -0.12, 0, 0.29, n=7)
    for k in range(5):
        u = -0.09 + k * 0.013
        for d in (-0.009, 0.009):
            f.barre("#8b989e", (u, 0.047, -0.36 + d), (u, 0.06, -0.36 + d), 0.0009, 4)
        f.barre("#8b989e", (u, 0.06, -0.369), (u, 0.06, -0.351), 0.0009, 4)
    for u, v, a in ((-0.24, 0.24, 0.8), (-0.02, 0.2, -0.4), (0.17, -0.2, 2.4)):
        banc(f, u, 0.0485, v, 0.042, a)


# Nom, forme, angle sous lequel une arête s'adoucit (0 : facettes), triangles après simplification
MODELES = [
    ("feuillu", feuillu, 0, None),
    ("conifere", conifere, 0, None),
    ("olivier", olivier, 0, None),
    ("rocher", rocher, 0, None),
    *((f"massif_{k}", massif(k, False), 0, 1250) for k in (1, 2, 3)),
    *((f"massif_neige_{k}", massif(k, True), 0, 1250) for k in (1, 2, 3)),
    ("ilot", ilot, 0, None),
    ("assise", assise, 0, None),
    ("piton", piton, 0, None),
    *((f"terrasse_{k}", terrasse(k), 0, None) for k in (1, 2)),
    *((f"crue_{k}", crue(k), 0, None) for k in (1, 2, 3)),
    ("entreprise", entreprise, 38, None),
    ("entreprise_halo", entreprise_halo, 38, None),
    *(
        (forme.__name__, forme, 38, None)
        for forme in (
            eolienne,
            rotor,
            camion,
            avion,
            porte_conteneurs,
            remorqueur,
            motrice,
            wagon,
            tour_refrigerante,
            reacteur,
            portique,
            pylone,
            halle_mur,
            halle_pignon,
            halle_voute,
            halle_tympan,
            halle_dent,
            etage,
            etage_plante,
            etage_rez,
            immeuble_toit,
            cheminee,
            cuve_corps,
            cuve_toit,
            poste,
            socle,
            barrage,
            vanne,
            prise,
            thermique,
            panneau,
            digesteur,
            biomasse,
            maree,
            passant,
            friche,
            seveso,
            flamme,
            autoroute,
            socle_gradin,
            balise,
            enseigne_reseau,
            bureaux_rez,
            bureaux_etage,
            bureaux_toit,
            banderole,
            cle_locaux,
            enseigne_zone,
            enseigne_danger,
            enseigne_eau,
            enseigne_eau_limitee,
            faculte,
            if_cone,
            if_boule,
            haie,
            vase,
            toque,
            salarie,
            diplomee,
            salarie_labo,
            loupe,
            poissonnerie,
            boucherie,
            primeur,
            banque,
            etal,
            billet,
            camion_marche,
            chantier_etage,
            chantier_toit,
            grue_mat,
            grue_fleche,
            barriere,
            maison,
            chateau_eau,
            borne,
            bloc,
            volute,
            buisson,
            voiture,
            conteneur,
            ecolodge,
            feu_tricolore,
            cable,
            arbre_sec,
            hydrolienne,
            phare,
            aerogare,
            tour_controle,
            voie,
            portique_rail,
            panneau_route,
            lot,
            drapeau,
            faculte_zoom,
            etage_zoom,
            etage_plante_zoom,
            etage_rez_zoom,
            immeuble_toit_zoom,
            bureaux_etage_zoom,
            bureaux_rez_zoom,
            bureaux_toit_zoom,
            halle_mur_zoom,
            halle_pignon_zoom,
            halle_voute_zoom,
            halle_dent_zoom,
            cheminee_zoom,
            cuve_corps_zoom,
            cuve_toit_zoom,
            poste_zoom,
            reacteur_zoom,
            tour_refrigerante_zoom,
            maison_zoom,
            ecolodge_zoom,
            aerogare_zoom,
            tour_controle_zoom,
            autoroute_zoom,
            thermique_zoom,
            digesteur_zoom,
            friche_zoom,
            seveso_zoom,
            portique_zoom,
            portique_rail_zoom,
            phare_zoom,
            chateau_eau_zoom,
            borne_zoom,
            barrage_zoom,
            vanne_zoom,
            maree_zoom,
            eolienne_zoom,
            pylone_zoom,
            panneau_zoom,
            biomasse_zoom,
            entreprise_zoom,
        )
    ),
    # Les trois échoppes ont la même devanture
    *(
        (f"{nom}_zoom", devanture_zoom, 38, None)
        for nom in ("poissonnerie", "boucherie", "primeur")
    ),
]
SANS_LOIN = ("massif", "ilot", "entreprise", "socle", "bloc", "volute", "haie", "terrasse", "crue")

# Rayons de l'ombre portée des creux, répartis sur la demi-sphère
RAYONS = [(math.sqrt(1 - ((k + 0.5) / 40) ** 2), (k + 0.5) / 40, k * 2.39996) for k in range(40)]


# Part du ciel que voit un coin de face : les creux et les dessous s'assombrissent
def ciel(arbre, point, normale, portee):
    cote = normale.orthogonal().normalized()
    autre = normale.cross(cote)
    depart, bouche = point + normale * portee * 0.004, 0.0
    for r, h, a in RAYONS:
        sens = cote * (r * math.cos(a)) + autre * (r * math.sin(a)) + normale * h
        distance = arbre.ray_cast(depart, sens, portee)[3]
        if distance is not None:
            bouche += h * (1 - distance / portee)
    return 1 - 0.6 * bouche / sum(h for _, h, _ in RAYONS)


VEGETAUX = ("feuillu", "conifere", "olivier", "buisson", "if_", "haie")
ROCHES_NUES = ("rocher", "massif", "ilot", "assise", "piton")
METALLIQUES = ("conteneur", "camion", "wagon", "motrice", "avion", "voiture", "cuve", "portique")
METALLIQUES += ("pylone", "porte_conteneurs", "remorqueur", "halle_voute", "halle_dent", "drapeau")
METALLIQUES += ("eolienne", "rotor", "seveso", "hydrolienne", "maree", "balise", "grue")
SANS_TEXTURE = (
    "volute",
    "flamme",
    "passant",
    "salarie",
    "diplomee",
    "loupe",
    "panneau",
    "enseigne",
    "toque",
)
SANS_TEXTURE += ("billet", "banderole", "cle_locaux", "feu_tricolore", "cable", "crue", "prise")
BOIS = ("#8a6a48", "#7d6a52", "#5b4632", "#c9a86a", "#6b4a2a", "#5e4338", "#b08a5a", "#6b4f2a")
BOIS += ("#c9a06a", "#b98a55", "#4b3a2c")
VERDURE = ("#6faa48", "#5f9a3c", "#3f8a3f", "#4f9a45", "#5d8f3a", "#6f9f3f", "#3b7f4a", "#7d8a45")
MACONNERIE = ("#9a5a44", "#7d4736", "#77695a", "#8b8271")


# Texture d'une face : ce qu'est la pièce d'abord, sa couleur ensuite, un enduit sinon
def texture(nom, teinte):
    if teinte[0] in "*%" or teinte == SIGNAL or nom.startswith(SANS_TEXTURE):
        return None
    if teinte in BOIS:
        return "bois"
    if teinte in VERDURE:
        return "feuillage"
    if nom.startswith(VEGETAUX):
        return "feuillage"
    if nom.startswith("terrasse"):
        return "herbe"
    if nom.startswith(ROCHES_NUES):
        return "herbe" if (nom, teinte) == ("ilot", ACCENT) else "roche"
    if nom.startswith(METALLIQUES):
        return "tole"
    return "pave" if teinte in MACONNERIE else "enduit"


def matiere(teinte, tissu=None):
    nom = f"{teinte}@{tissu}" if tissu else teinte
    if nom in bpy.data.materials:
        return bpy.data.materials[nom]
    m = bpy.data.materials.new(nom)
    couleur = lineaire(teinte[-7:] if "#" in teinte else "#e8843a")
    m.diffuse_color = (*couleur, 1)
    if tissu:
        habiller(m, tissu, couleur)
    return m


def construire(nom, modeler, lissage, triangles, loin=False):
    f = Forme(loin)
    modeler(f)
    maille = bpy.data.meshes.new(nom + ("_loin" if loin else ""))
    maille.from_pydata(f.sommets, [], f.faces)
    teintes = list(dict.fromkeys(f.teintes))
    for teinte in teintes:
        maille.materials.append(matiere(teinte, texture(nom, teinte)))
    maille.polygons.foreach_set("material_index", [teintes.index(t) for t in f.teintes])
    bm = bmesh.new()
    bm.from_mesh(maille)
    # Un massif est une nappe ouverte, déjà orientée vers le haut
    if not nom.startswith("massif"):
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bmesh.ops.triangulate(bm, faces=bm.faces)
    bm.to_mesh(maille)
    bm.free()
    objet = bpy.data.objects.new(maille.name, maille)
    bpy.context.collection.objects.link(objet)
    if triangles:
        reduction = objet.modifiers.new("Simplifier", "DECIMATE")
        reduction.ratio = triangles / len(maille.polygons)
        with bpy.context.temp_override(object=objet, active_object=objet):
            bpy.ops.object.modifier_apply(modifier=reduction.name)
        maille = objet.data

    maille.polygons.foreach_set("use_smooth", [lissage > 0] * len(maille.polygons))
    if lissage:
        maille.set_sharp_from_angle(angle=math.radians(lissage))
    arbre = BVHTree.FromPolygons(
        [s.co for s in maille.vertices], [p.vertices[:] for p in maille.polygons]
    )
    couleurs = maille.color_attributes.new("Color", "BYTE_COLOR", "CORNER")
    normales = [n.vector.copy() for n in maille.corner_normals]
    portee = max(objet.dimensions) * 0.3 or 1
    for p in maille.polygons:
        teinte = maille.materials[p.material_index].name.split("@")[0]
        fond = (
            f.peinture(p.center, p.normal) if teinte == PEINT and f.peinture else Vector((1, 1, 1))
        )
        for coin in p.loop_indices:
            point = maille.vertices[maille.loops[coin].vertex_index].co
            vu = 1 if teinte[0] in "*%" else ciel(arbre, point, normales[coin], portee)
            couleurs.data[coin].color = (*(min(1, max(0, c * vu)) for c in fond), 1)
    maille.color_attributes.active_color = couleurs
    # Blender a z vers le haut ; l'export remet y vers le haut
    maille.transform(Matrix.Rotation(math.pi / 2, 4, "X"))
    # Coordonnées au 1/65 536 : même forme à l'œil, fichier bien mieux compressé
    for s in maille.vertices:
        s.co = [round(c * 65536) / 65536 for c in s.co]
    return objet


# Blender a z vers le haut, la carte y : le passage de l'un à l'autre
VERS_BLENDER = Matrix.Rotation(math.pi / 2, 4, "X")


def poser_objet(nom, donnees, matrice, parent, **reglages):
    objet = bpy.data.objects.new(nom, donnees)
    bpy.context.collection.objects.link(objet)
    objet.parent = parent
    objet.matrix_local = VERS_BLENDER @ matrice @ VERS_BLENDER.inverted()
    for cle, valeur in reglages.items():
        objet[cle] = valeur
    return objet


# Un sol peint est un pré ou un champ, sauf ces teintes de dalles, de quais et de chaussées
SOLS = dict.fromkeys((PAVE, DALLE, "#e4dfd0", "#f6f1e1"), "pave")
SOLS |= dict.fromkeys((QUAI, "#ece7da", "#4d565c"), "enduit")


# Sol d'une tuile ou plan d'eau : des contours à plat, tournés vers le ciel, sans épaisseur
def surface(nom, contours):
    sommets, faces, teintes = [], [], []
    for teinte, contour, y in contours:
        aire = sum(a[1] * b[0] - a[0] * b[1] for a, b in pairwise([*contour, contour[0]]))
        depart = len(sommets)
        sommets += [(x, y, z) for x, z in contour]
        rangs = list(range(depart, depart + len(contour)))
        faces.append(rangs if aire > 0 else rangs[::-1])
        teintes.append(teinte)
    maille = bpy.data.meshes.new(nom)
    maille.from_pydata(sommets, [], faces)
    matieres = [(t if t[0] in "a*%" else PEINT, SOLS.get(t, "herbe")) for t in teintes]
    noms = list(dict.fromkeys(matieres))
    for teinte, tissu in noms:
        maille.materials.append(matiere(teinte, tissu if teinte == PEINT else None))
    maille.polygons.foreach_set("material_index", [noms.index(m) for m in matieres])
    couleurs = maille.color_attributes.new("Color", "BYTE_COLOR", "CORNER")
    for p, teinte in zip(maille.polygons, teintes, strict=True):
        fond = lineaire(teinte) if teinte[0] == "#" else (1, 1, 1)
        for coin in p.loop_indices:
            couleurs.data[coin].color = (*fond, 1)
    maille.color_attributes.active_color = couleurs
    maille.transform(VERS_BLENDER)
    return maille


# L'export écrit en instances (EXT_mesh_gpu_instancing) les pièces d'un même parent qui partagent un
# maillage, et perd leurs propriétés : l'accent est donc porté par un parent, un par couleur
def poser_pieces(pieces, parent):
    groupes = {}
    for nom, matrice, accent in pieces:
        if accent not in groupes:
            groupes[accent] = poser_objet("accent", None, Matrix(), parent, accent=accent)
        poser_objet(nom, bpy.data.meshes[nom], matrice, groupes[accent])


# Une tuile est un objet vide et ses pièces, qui partagent les maillages des modèles : le fichier
# reste léger et la tuile s'ouvre telle quelle dans Blender
def assembler(tuile, place):
    racine = bpy.data.objects.new("tuile_" + tuile.nom, None)
    bpy.context.collection.objects.link(racine)
    racine.location = place
    sol = Matrix.Translation((0, SOL, 0))
    if tuile.sols:
        poser_objet("sol", surface("sol_" + tuile.nom, tuile.sols), sol, racine, accent=COQUE)
    for k, (genre, contour, y) in enumerate(tuile.eaux):
        maille = surface(f"eau_{tuile.nom}_{k}", [(ACCENT, contour, y)])
        poser_objet("eau", maille, sol, racine, accent=genre)
    poser_pieces(tuile.pieces, racine)
    for mouvement, reglages, matrice, pieces in tuile.mobiles:
        pivot = poser_objet(
            "mobile", None, matrice, racine, mouvement=mouvement, p=[float(v) for v in reglages]
        )
        poser_pieces(pieces, pivot)


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    for rang, (nom, modeler, lissage, triangles) in enumerate(MODELES):
        paire = [construire(nom, modeler, lissage, triangles)]
        if not nom.startswith(SANS_LOIN) and not nom.endswith("_zoom"):
            paire.append(construire(nom, modeler, lissage, None, loin=True))
        # Rangés en planche dans le .blend ; la carte ne lit que les maillages, pas ces places
        taille = max(max(o.dimensions) for o in paire) or 1
        for ligne, objet in enumerate(paire):
            objet.scale = (1 / taille,) * 3
            objet.location = (rang % 8 * 1.4, -(rang // 8) * 3 - ligne * 1.4, 0)
        print(nom, [len(o.data.polygons) for o in paire], "triangles")
    for rang, tuile in enumerate(composer()):
        assembler(tuile, (rang % 3 * 1.3 + 13, -(rang // 3) * 1.3, 0))
    planche((13, 3))
    etalonner(bpy.context.scene)
    if "--" in sys.argv:
        bpy.ops.wm.save_as_mainfile(
            filepath=str(Path(sys.argv[sys.argv.index("--") + 1]).resolve())
        )
    SORTIE.parent.mkdir(exist_ok=True)
    bpy.ops.export_scene.gltf(
        filepath=str(SORTIE),
        export_format="GLB",
        export_texcoords=False,
        export_vertex_color="ACTIVE",
        export_animations=False,
        export_extras=True,
        export_gpu_instances=True,
        export_image_format="WEBP",
        export_image_quality=90,
        export_yup=True,
    )
    print(SORTIE, SORTIE.stat().st_size, "octets")


main()

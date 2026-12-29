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
from tuiles_carte import DALLE, PAVE, QUAI, SOL, composer

SORTIE = Path(__file__).resolve().parents[1] / "reporting" / "modeles" / "carte.glb"

# Le nom d'une matière est la teinte que lit `peint` dans carte.html : « * » lueur, « % » verre.
# `accent` y prend la couleur demandée à la pose. « @roche » à la fin nomme la texture
COQUE, OMBRE, GRIS, SOMBRE = "#f3f4f0", "#8b989e", "#d4dbdc", "#2b3338"
VERRE, LUEUR, AMBRE, ACCENT = "%#1f6484", "*#35d3ee", "*#ff9d3a", "accent"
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
def camion(f):
    f.boite(SOMBRE, 0, 0.0055, -0.002, 0.02, 0.005, 0.08)
    f.boite(ACCENT, 0, 0.0115, -0.012, 0.027, 0.033, 0.064, 0.0016)
    f.boite(COQUE, 0, 0.0435, -0.012, 0.02, 0.002, 0.056)
    f.boite(GRIS, 0, 0.0135, -0.0445, 0.022, 0.028, 0.0015)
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
    if not f.loin:
        for k in range(6):
            for s in (-1, 1):
                f.boite(ACCENT, s * 0.0137, 0.0145, -0.038 + k * 0.0104, 0.0012, 0.026, 0.0024)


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


# Traits de chaque lettre dans une case de 0,7 sur 1
LETTRES = {
    "À": [
        ((0, 0), (0.35, 1)),
        ((0.35, 1), (0.7, 0)),
        ((0.14, 0.34), (0.56, 0.34)),
        ((0.2, 1.3), (0.4, 1.14)),
    ],
    "V": [
        ((0, 1), (0.35, 0)),
        ((0.35, 0), (0.7, 1)),
    ],
    "E": [
        ((0, 0), (0, 1)),
        ((0, 1), (0.6, 1)),
        ((0, 0.5), (0.5, 0.5)),
        ((0, 0), (0.6, 0)),
    ],
    "N": [
        ((0, 0), (0, 1)),
        ((0, 1), (0.65, 0)),
        ((0.65, 0), (0.65, 1)),
    ],
    "D": [
        ((0, 0), (0, 1)),
        ((0, 1), (0.4, 1)),
        ((0.4, 1), (0.68, 0.7)),
        ((0.68, 0.7), (0.68, 0.3)),
        ((0.68, 0.3), (0.4, 0)),
        ((0.4, 0), (0, 0)),
    ],
    "R": [
        ((0, 0), (0, 1)),
        ((0, 1), (0.6, 1)),
        ((0.6, 1), (0.6, 0.5)),
        ((0.6, 0.5), (0, 0.5)),
        ((0.25, 0.5), (0.65, 0)),
    ],
}


# Banderole « À VENDRE » tendue en façade, face à z : le prix vient des ventes, jamais des loyers
def banderole(f):
    f.boite(ACCENT, 0, 0, 0, 0.3, 0.135, 0.006)
    h, encre = 0.046, "#2b2412"
    for mot, y in (("À", 0.074), ("VENDRE", 0.013)):
        x = -(len(mot) * 0.96 - 0.26) * h / 2
        for lettre in mot:
            for (ax, ay), (bx, by) in LETTRES[lettre]:
                long = math.hypot(bx - ax, by - ay) * h + 0.007
                centre = (x + (ax + bx) / 2 * h, y + (ay + by) / 2 * h, 0.0035)
                tourne = pose(*centre, rz=math.atan2(by - ay, bx - ax))
                coins = [(-long / 2, -0.0042), (long / 2, -0.0042), (long / 2, 0.0042)]
                coins.append((-long / 2, 0.0042))
                if f.loin:
                    # Le dos d'un trait, caché dans la toile, se réduit à une pointe
                    sommets = [*((u, v, 0.002) for u, v in coins), (0, 0, -0.002)]
                    faces = [[0, 1, 2, 3], *([(k + 1) % 4, k, 4] for k in range(4))]
                    f.ajouter(sommets, faces, encre, tourne)
                    continue
                f.peau(encre, [[(u, v, z) for u, v in coins] for z in (-0.002, 0.002)], tourne)
            x += 0.96 * h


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


# Plateau hexagonal : liseré à la couleur demandée, bordure de pierre autour du parvis
def socle(f):
    f.tour(ACCENT, [(0.5, 0), (0.5, 0.026), (0.493, 0.033), (0.484, 0.035)], n=6)
    margelle = [(0.478, 0.03), (0.478, 0.043), (0.465, 0.043), (0.465, 0.03)]
    f.tour("#dcdccf", margelle, n=6, ferme=True)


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
    rive = [(-0.3, -0.36), (-0.1, -0.425), (0.1, -0.425), (0.3, -0.36)]
    contour = [sur(a, 0.385) for a in reversed(angles)] + rive
    f.peau(PEINT, [[(x, y, z) for x, z in contour] for y in (0, haut * 0.82)])
    f.peinture = roche
    for a in (-0.17, 0, 0.17):
        x, z = sur(a, 0.356)
        for c in (-1, 1):
            f.boite(GRIS, x + c * 0.036, 0, z, 0.009, haut * 0.97, 0.03, ry=-a)
        f.boite(OMBRE, x, haut * 0.94, z, 0.084, 0.022, 0.026, ry=-a)
    if f.loin:
        return
    anneau(COQUE, 0.367, 0.3705, haut + 0.009, haut + 0.02)
    for k in range(-6, 7):
        a = k * 0.1
        if abs(k) > 2:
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
    # Vannes : treuil au-dessus de chaque évacuateur
    for a in (-0.17, 0, 0.17):
        x, z = sur(a, 0.362)
        for c in (-1, 1):
            f.boite(COQUE, x + c * 0.03, haut, z, 0.008, 0.036, 0.012, ry=-a)
        f.boite("#f0b23c", x, haut + 0.034, z, 0.074, 0.009, 0.016, 0.001, ry=-a)
    # Tour de prise d'eau dans la retenue
    x, z = sur(0.42, 0.475)
    f.tour(COQUE, [(0.017, 0.19), (0.015, 0.285)], x, 0, z, n=12)
    f.tour(VERRE, [(0.0165, 0.285), (0.0165, 0.3)], x, 0, z, n=12)
    f.tour(OMBRE, [(0.021, 0.3), (0.019, 0.305), (0.004, 0.314)], x, 0, z, n=12)
    x2, z2 = sur(0.42, 0.43)
    poutre(f, GRIS, (x, 0.262, z), (x2, 0.262, z2), 0.01, 0.005)
    for c in (-1, 1):
        poutre(f, GRIS, (c * 0.105, 0.008, -0.14), (c * 0.086, 0.008, -0.05), 0.01, 0.022)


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
    # Panneaux : cadre, lignes de texte et treillis
    for x in (-0.28, 0.28):
        for z in (-0.1, 0):
            f.boite(COQUE, x, 0.1105, z, 0.0045, 0.047, 0.078)
            for c in (-1, 1):
                for y, long in ((0.142, 0.05), (0.131, 0.036), (0.12, 0.044)):
                    f.boite(COQUE, x + c * 0.0032, y, z, 0.0008, 0.0045, long)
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
    # Des anneaux dans le disque : sans eux, l'ombre du bord s'étale jusqu'au centre
    parvis = [(0.45, 0.034), *((r, 0.047) for r in (0.45, 0.43, 0.34, 0.22, 0.1))]
    f.tour("#e6e1d2", parvis, n=36)
    f.tour(
        BLANC, [(0.464, 0.034), (0.464, 0.056), (0.446, 0.056), (0.446, 0.034)], n=36, ferme=True
    )
    for r in (0.34, 0.25):
        f.tour(
            "#cfc8b4",
            [(r, 0.047), (r, 0.0485), (r - 0.006, 0.0485), (r - 0.006, 0.047)],
            n=36,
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

    # Couronne, flèche et feu de sommet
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
    cercle = [(0.107, 0.043), (0.107, 0.055), (0.098, 0.055), (0.098, 0.043)]
    f.tour(ACCENT, [(r, toit + y) for r, y in cercle], x0, 0, z0, n=30, ferme=True)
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
    f.tour(
        BLANC, [(0.022, toit + 0.068), (0.009, toit + 0.17), (0.002, toit + 0.36)], x0, 0, z0, n=10
    )
    f.tour(ACCENT, [(0.0145, toit + 0.15), (0.0145, toit + 0.158)], x0, 0, z0, n=12)
    f.boule(ACCENT, x0, toit + 0.37, z0, 0.018, 0.018, 0.018, 1, finesse=2, bosses=0)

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

    # Arbres solaires : corolles tournées chacune vers son côté
    for x, z, h in ((0.3, -0.24, 0.3), (0.13, -0.34, 0.22)):
        f.tour(BLANC, [(0.016, 0.046), (0.008, 0.075), (0.006, 0.047 + h)], x, 0, z, n=10)
        for k in range(3):
            a = k * TAU / 3 + x * 9
            c, s, y = math.cos(a), math.sin(a), 0.047 + h - k * 0.03
            penche = pose(x + c * 0.045, y, z + s * 0.045, ry=-a) @ Matrix.Rotation(-0.35, 4, "Z")
            for teinte, r, bas, haut in (
                (BLANC, 0.057, -0.004, 0.002),
                ("#2f5f8f", 0.052, 0.001, 0.004),
            ):
                f.peau(
                    teinte,
                    [
                        [
                            (math.sin(j * TAU / 8) * r, v, math.cos(j * TAU / 8) * r)
                            for j in range(8)
                        ]
                        for v in (bas, haut)
                    ],
                    penche,
                )
            f.barre(BLANC, (x, y - 0.035, z), (x + c * 0.045, y - 0.003, z + s * 0.045), 0.0035, 4)

    # Aire de drones et son drone posé
    x, z = -0.35, 0.16
    f.tour(BLANC, [(0.02, 0.046), (0.009, 0.075), (0.009, 0.21), (0.03, 0.245)], x, 0, z, n=12)
    f.tour(BLANC, [(0.07, 0.243), (0.076, 0.257), (0.064, 0.257), (0.03, 0.257)], x, 0, z, n=28)
    bord = [(0.078, 0.25), (0.078, 0.263), (0.07, 0.263), (0.07, 0.25)]
    f.tour(ACCENT, bord, x, 0, z, n=28, ferme=True)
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
        0.32,
        n=28,
    )
    margelle = [(0.108, 0.046), (0.108, 0.061), (0.096, 0.061), (0.096, 0.046)]
    f.tour(BLANC, margelle, -0.12, 0, 0.32, n=28, ferme=True)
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
        (-0.3, 0.3, 1.05, 2),
        (0.05, 0.38, 0.85, 4),
        (-0.4, -0.12, 0.95, 6),
        (0.41, -0.05, 0.85, 8),
        (-0.3, -0.3, 0.9, 10),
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
    f.peau(ACCENT, contours, incline, bouts=False)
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


def enseigne_metier(f):
    medaillon(f, "#ffffff")
    n = 8 if f.loin else 20
    dents = 8 if f.loin else 10
    roue = []
    for k in range(dents):
        for u, r in ((-0.36, 0.068), (-0.2, 0.094), (0.2, 0.094), (0.36, 0.068)):
            a = (k + u) * TAU / dents
            roue.append((math.sin(a) * r, math.cos(a) * r))
    decoupe(f, "#4a5a64", roue, 0.02, HAUT_ENSEIGNE)
    f.tour(AMBRE, [(0.032, -0.025), (0.032, 0.025)], y=HAUT_ENSEIGNE, n=n, rx=TAU / 4)


def enseigne_risque(f):
    f.tour(OMBRE, [(0.03, 0), (0.03, 0.008), (0.009, 0.016), (0.008, 0.2)], n=14)
    for teinte, r, ep in ((SOMBRE, 0.17, 0.012), ("#ffc93a", 0.132, 0.017)):
        # Coins arrondis de près seulement
        points = []
        for k in range(3):
            a = k * TAU / 3
            for da in (0,) if f.loin else (-0.12, -0.04, 0.04, 0.12):
                points.append((math.sin(a + da) * r, math.cos(a + da) * r))
        decoupe(f, teinte, points, ep, 0.28)
    decoupe(
        f, SOMBRE, [(-0.013, 0.07), (0.013, 0.07), (0.007, -0.02), (-0.007, -0.02)], 0.022, 0.28
    )
    f.tour(SOMBRE, [(0.012, -0.022), (0.012, 0.022)], y=0.24, n=14, rx=TAU / 4)


def enseigne_eau(f):
    medaillon(f, "#ffffff")
    n = 8 if f.loin else 22
    goutte = [(0, 0.092)]
    for k in range(n + 1):
        a = TAU * 0.13 + k * TAU * 0.74 / n
        goutte.append((math.sin(a) * 0.056, math.cos(a) * 0.056 - 0.024))
    decoupe(f, "#2380a6", goutte, 0.021, HAUT_ENSEIGNE)


# Façade à colonnes, fronton, perron et dôme : l'université telle qu'on la dessine
def faculte(f):
    pierre, clair = "#e9dfc4", "#f6f1e1"
    for k in range(3):
        f.boite(clair, 0, k * 0.01, 0.02 - k * 0.006, 0.5 - k * 0.02, 0.01, 0.29 - k * 0.02)
    f.boite(pierre, 0, 0.03, -0.03, 0.42, 0.15, 0.16)
    f.boite(clair, 0, 0.18, -0.03, 0.44, 0.012, 0.18)
    n = 4 if f.loin else 6
    for k in range(n):
        x = (k - (n - 1) / 2) * 0.24 / (n - 1)
        profil = [(0.014, 0), (0.014, 0.006), (0.0105, 0.01), (0.0088, 0.128), (0.014, 0.138)]
        f.tour(clair, profil, x, 0.03, 0.098, n=14)
    f.boite(clair, 0, 0.168, 0.075, 0.3, 0.024, 0.08)
    fronton = [[(-0.16, 0.192, z), (0.16, 0.192, z), (0, 0.262, z)] for z in (0.0, 0.118)]
    f.peau(ACCENT, fronton)
    f.tour(pierre, [(0.082, 0.19), (0.082, 0.24)], 0, 0, -0.045, n=24)
    dome = [(0.09 * math.cos(k * TAU / 20), 0.24 + 0.09 * math.sin(k * TAU / 20)) for k in range(6)]
    f.tour(ACCENT, dome, 0, 0, -0.045, n=24)
    f.tour(clair, [(0.016, 0.325), (0.016, 0.35), (0.001, 0.375)], 0, 0, -0.045, n=10)
    f.boite("#5b4632", 0, 0.03, 0.052, 0.045, 0.09, 0.004)
    if f.loin:
        return
    for x in (-0.18, -0.148, 0.148, 0.18):
        for y in (0.05, 0.115):
            f.boite(VERRE, x, y, 0.051, 0.018, 0.042, 0.004)
    for k in range(12):
        a = k * TAU / 12
        x, z = math.sin(a) * 0.083, math.cos(a) * 0.083 - 0.045
        f.boite(VERRE, x, 0.2, z, 0.014, 0.03, 0.004, ry=a)


# Trois livres de travers coiffés d'une toque de diplômé et de son gland
def toque(f):
    y = 0
    for teinte, a, large in (
        ("#b23a2e", 0.2, 0.27),
        ("#2f6fa8", -0.15, 0.25),
        ("#3b7f4a", 0.1, 0.23),
    ):
        f.boite(teinte, 0, y, 0, large, 0.008, large * 0.72, 0.002, ry=a)
        f.boite("#f6f1e1", 0.006, y + 0.008, 0, large * 0.94, 0.03, large * 0.66, 0.002, ry=a)
        f.boite(teinte, 0, y + 0.038, 0, large, 0.008, large * 0.72, 0.002, ry=a)
        dos = pose(0, y, 0, ry=a) @ Vector((-large / 2, 0, 0))
        f.boite(teinte, dos.x, 0 + dos.y, dos.z, 0.008, 0.046, large * 0.72, 0.002, ry=a)
        y += 0.046
    nuit = "#1d2b45"
    f.tour(nuit, [(0.066, y), (0.074, y + 0.05)], n=24)
    f.boite(nuit, 0, y + 0.05, 0, 0.225, 0.012, 0.225, 0.003, ry=TAU / 8)
    f.tour(AMBRE, [(0.011, y + 0.061), (0.008, y + 0.07)], n=12)
    bout = Vector((0.1, y + 0.066, 0.045))
    f.barre(AMBRE, (0, y + 0.066, 0), bout, 0.0045, 6)
    f.barre(AMBRE, bout, bout - Vector((0, 0.06, 0)), 0.0045, 6)
    f.tour(AMBRE, [(0.013, -0.05), (0.006, 0)], bout.x, bout.y - 0.055, bout.z, n=10)


# Salarié au casque de chantier, `accent` pour la tenue
def salarie(f):
    f.tour(ACCENT, [(0.03, 0), (0.042, 0.05), (0.038, 0.095), (0.013, 0.12)], n=18)
    f.boule("#d9b48f", 0, 0.143, 0, 0.027, 0.028, 0.027, 1, finesse=2, bosses=0)
    casque = [(0.038, 0.15), (0.038, 0.155), (0.03, 0.158), (0.026, 0.174), (0.012, 0.184)]
    f.tour("#f0b23c", casque, n=18)


# Petit commerce : vitrine, store rayé, enseigne à la couleur demandée
def boutique(f):
    f.boite(COQUE, 0, 0, 0, 0.12, 0.1, 0.1, 0.003)
    f.boite(OMBRE, 0, 0.1, 0, 0.128, 0.008, 0.108, 0.002)
    f.boite(VERRE, -0.018, 0.012, 0.0505, 0.066, 0.042, 0.003)
    f.boite("#5b4632", 0.038, 0, 0.0505, 0.024, 0.056, 0.003)
    f.boite(ACCENT, 0, 0.078, 0.052, 0.1, 0.016, 0.005, 0.001)
    n = 2 if f.loin else 8
    for k in range(n):
        x, large = (k + 0.5) / n * 0.12 - 0.06, 0.12 / n
        f.boite(ACCENT if k % 2 else "#ffffff", x, 0.058, 0.066, large, 0.005, 0.036, rx=0.35)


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


# Serre géodésique : nervures blanches, jardin en gradins visible sous le verre
def serre(f):
    f.tour("#e4dfd0", [(0.105, 0), (0.105, 0.012), (0.095, 0.016)], n=24)
    f.tour("#6faa48", [(0.09, 0.014), (0.06, 0.03), (0.0, 0.036)], n=16)
    m = 3 if f.loin else 5
    arc = [
        (0.094 * math.cos(k * TAU / 4 / m), 0.014 + 0.092 * math.sin(k * TAU / 4 / m))
        for k in range(m)
    ]
    f.tour(SERRE, [*arc, (0.004, 0.106)], n=20)
    n = 6 if f.loin else 10
    for k in range(n):
        a = k * TAU / n
        s, c = math.sin(a), math.cos(a)
        for (r, y), (r2, y2) in pairwise([*arc, (0.004, 0.106)]):
            f.barre(COQUE, (s * r, y, c * r), (s * r2, y2, c * r2), 0.002, 4)
    f.tour(COQUE, [(0.014, 0.103), (0.014, 0.109), (0.004, 0.114)], n=12)


# Arbre solaire : un tronc clair, cinq pétales de panneaux tournés vers le ciel
def arbre_solaire(f):
    f.tour(COQUE, [(0.012, 0), (0.006, 0.02), (0.005, 0.1), (0.009, 0.13)], n=12)
    f.tour(LUEUR, [(0.0068, 0.05), (0.0068, 0.056)], n=12)
    n = 5
    for k in range(n):
        a = k * TAU / n
        petale = [(-0.014, 0.012), (0.014, 0.012), (0.03, 0.055), (0, 0.075), (-0.03, 0.055)]
        for teinte, bas, haut, e in ((COQUE, 0, 0.003, 1.0), ("#2f5f8f", 0.003, 0.005, 0.88)):
            f.peau(
                teinte,
                [
                    [(x * e, 0.122 + z * 0.42 + y, z * e + 0.002) for x, z in petale]
                    for y in (bas, haut)
                ],
                pose(ry=a),
            )
    if not f.loin:
        f.tour("#e4dfd0", [(0.03, 0), (0.03, 0.007), (0.024, 0.007), (0.024, 0)], n=16, ferme=True)


def hydrolienne(f):
    f.peau(
        "#f0b23c",
        [
            [(x, y, z) for x, y in ((-0.05, 0), (0.05, 0), (0.04, 0.014), (-0.04, 0.014))]
            for z in (-0.016, 0.016)
        ],
    )
    f.boite(COQUE, 0, 0.014, 0, 0.03, 0.02, 0.018, 0.003)
    f.tour(COQUE, [(0.003, 0.034), (0.002, 0.075)], n=8)
    f.boule(AMBRE, 0, 0.078, 0, 0.005, 0.005, 0.005, 1, finesse=2, bosses=0)
    for x in (-0.034, 0.034):
        f.tour("#2f5f7a", [(0.02, -0.004), (0.02, 0.004)], x, 0.012, 0, n=16, rz=TAU / 4)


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
    f.boite("#c9a86a", 0, 0, 0, 0.14, 0.005, 0.1)
    for x in (-0.066, 0.066):
        for z in (-0.046, 0.046):
            f.tour("#c9702b", [(0.0028, 0), (0.0028, 0.026)], x, 0, z, n=8)
            f.boite("#f0b23c", x + 0.005, 0.019, z, 0.01, 0.007, 0.0014)
    f.boite(COQUE, 0.05, 0.005, -0.03, 0.012, 0.022, 0.009, 0.002)
    f.boite(LUEUR, 0.05, 0.02, -0.0252, 0.007, 0.003, 0.001)


def drapeau(f):
    f.tour(COQUE, [(0.016, 0), (0.007, 0.012), (0.004, 0.36)], n=12)
    f.boule(ACCENT, 0, 0.368, 0, 0.01, 0.01, 0.01, 1, finesse=2, bosses=0)
    n = 2 if f.loin else 8
    f.peau(
        ACCENT,
        [
            [
                (0.004 + k / n * 0.13, y - 0.012 * k / n, math.sin(k / n * 5) * 0.012 * k / n + e)
                for y, e in ((0.265, -0.001), (0.265, 0.001), (0.352, 0.001), (0.352, -0.001))
            ]
            for k in range(n + 1)
        ],
    )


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
            enseigne_metier,
            enseigne_risque,
            enseigne_eau,
            faculte,
            toque,
            salarie,
            boutique,
            chateau_eau,
            borne,
            bloc,
            volute,
            buisson,
            voiture,
            conteneur,
            ecolodge,
            serre,
            arbre_solaire,
            hydrolienne,
            phare,
            aerogare,
            tour_controle,
            voie,
            portique_rail,
            panneau_route,
            lot,
            drapeau,
        )
    ),
]
SANS_LOIN = ("massif", "ilot", "entreprise", "socle", "bloc", "volute")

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


VEGETAUX = ("feuillu", "conifere", "olivier", "buisson")
ROCHES_NUES = ("rocher", "massif", "ilot", "assise", "piton")
METALLIQUES = ("conteneur", "camion", "wagon", "motrice", "avion", "voiture", "cuve", "portique")
METALLIQUES += ("pylone", "porte_conteneurs", "remorqueur", "halle_voute", "halle_dent", "drapeau")
METALLIQUES += ("eolienne", "rotor", "seveso", "hydrolienne", "maree", "balise")
SANS_TEXTURE = ("volute", "flamme", "passant", "salarie", "panneau", "enseigne", "toque")
SANS_TEXTURE += ("banderole",)
BOIS = ("#8a6a48", "#7d6a52", "#5b4632", "#c9a86a", "#6b4a2a", "#5e4338", "#b08a5a", "#6b4f2a")
BOIS += ("#c9a06a", "#b98a55", "#4b3a2c")
VERDURE = ("#6faa48", "#5f9a3c", "#3f8a3f", "#4f9a45", "#5d8f3a", "#6f9f3f", "#3b7f4a", "#7d8a45")
MACONNERIE = ("#9a5a44", "#7d4736", "#77695a", "#8b8271")


# Texture d'une face : ce qu'est la pièce d'abord, sa couleur ensuite, un enduit sinon
def texture(nom, teinte):
    if teinte[0] in "*%" or nom.startswith(SANS_TEXTURE):
        return None
    if teinte in BOIS:
        return "bois"
    if teinte in VERDURE:
        return "feuillage"
    if nom.startswith(VEGETAUX):
        return "feuillage"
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
SOLS = dict.fromkeys((PAVE, DALLE, "#e4dfd0"), "pave")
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
        if not nom.startswith(SANS_LOIN):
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

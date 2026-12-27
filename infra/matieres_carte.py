"""Matières PBR de la carte : textures répétables calculées dans Blender, nœuds et étalonnage."""

import math

import bpy
import numpy as np

COTE = 256
# Rang de la couche, pas (taille d'une répétition, une maquette mesurant 1), métal. `carte.html` lit
# les images et ces réglages dans les matières `matiere_<nom>` du fichier exporté
MATIERES = {
    "enduit": (0.22, 0.0),
    "tole": (0.12, 0.4),
    "bois": (0.12, 0.0),
    "feuillage": (0.07, 0.0),
    "roche": (0.34, 0.0),
    "herbe": (0.12, 0.0),
    "pave": (0.11, 0.0),
}

# Étalonnage ASC CDL, en lumière linéaire : pente et puissance par canal, puis saturation.
# Hautes lumières à peine dorées, ombres à peine bleutées ; « Raccorder » ne le subit pas
ETALONNAGE = {
    "pente": [1.07, 1.04, 0.99],
    "decalage": [-0.004, -0.002, 0.003],
    "puissance": [1.09, 1.07, 1.04],
    "saturation": 1.0,
}

_hasard = np.random.default_rng(7)
V, U = np.meshgrid(*(np.arange(COTE) / COTE,) * 2, indexing="ij")


# Bruit de valeur dont la grille se referme sur elle-même : la texture se répète sans couture
def bruit(mailles, mailles_v=None):
    nu, nv = mailles, mailles_v or mailles
    grille = _hasard.random((nv, nu))
    x, y = U * nu, V * nv
    i, j = x.astype(int), y.astype(int)
    fx, fy = x - i, y - j
    fx, fy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
    i2, j2 = (i + 1) % nu, (j + 1) % nv
    haut = grille[j, i] * (1 - fx) + grille[j, i2] * fx
    bas = grille[j2, i] * (1 - fx) + grille[j2, i2] * fx
    return haut * (1 - fy) + bas * fy


def fractal(mailles, octaves=4):
    somme = sum(bruit(mailles * 2**k) / 2**k for k in range(octaves))
    return somme / sum(1 / 2**k for k in range(octaves))


# Distances aux deux germes les plus proches, et rang du premier : cailloux, feuilles
def cellules(n):
    gx, gy = _hasard.random((2, n, n))
    d1 = np.full((COTE, COTE), 9.0)
    d2, rang = d1.copy(), np.zeros((COTE, COTE), int)
    x, y = U * n, V * n
    for a in range(-1, 2):
        for b in range(-1, 2):
            i, j = x.astype(int) + a, y.astype(int) + b
            d = np.hypot(i + gx[j % n, i % n] - x, j + gy[j % n, i % n] - y)
            proche = d < d1
            d2 = np.where(proche, d1, np.minimum(d2, d))
            rang = np.where(proche, (j % n) * n + i % n, rang)
            d1 = np.where(proche, d, d1)
    return d1, d2, _hasard.random(n * n)[rang]


def marche(a, b, x):
    k = np.clip((x - a) / (b - a), 0, 1)
    return k * k * (3 - 2 * k)


# Chaque recette rend (relief, teinte autour de 0,5, rugosité), entre 0 et 1
def enduit():
    taches, grain = fractal(4), bruit(96)
    joint = np.minimum(np.abs((U * 2 + 0.5) % 1 - 0.5), np.abs((V * 2 + 0.5) % 1 - 0.5))
    creux = 1 - marche(0.006, 0.022, joint)
    relief = 0.6 + 0.1 * taches + 0.05 * grain - 0.3 * creux
    return relief, 0.5 + 0.12 * (taches - 0.5) - 0.12 * creux, 0.62 + 0.3 * taches


def tole():
    onde = 0.5 + 0.5 * np.cos(U * 8 * math.tau)
    onde, usure = marche(0.2, 0.8, onde), fractal(6)
    teinte = 0.44 + 0.08 * onde + 0.1 * (usure - 0.5)
    return onde, teinte, 0.3 + 0.35 * marche(0.45, 0.7, usure)


def bois():
    n = 5
    lame, bord = (V * n).astype(int), np.abs((V * n + 0.5) % 1 - 0.5)
    joint = 1 - marche(0.02, 0.07, bord)
    fibre = bruit(6, 80) * 0.6 + bruit(12, 128) * 0.4
    nuance = _hasard.random(n)[lame]
    teinte = 0.5 + 0.16 * (nuance - 0.5) + 0.2 * (fibre - 0.5) - 0.2 * joint
    return 0.6 + 0.2 * fibre - 0.6 * joint, teinte, 0.65 + 0.25 * fibre


def feuillage():
    d1, d2, nuance = cellules(9)
    touffe = 1 - marche(0, 0.75, d1)
    teinte = 0.4 + 0.18 * touffe + 0.18 * (nuance - 0.5) - 0.1 * (1 - marche(0, 0.2, d2 - d1))
    return touffe, teinte, 0.72 + 0.2 * nuance


# Arêtes et strates sans joint : des fissures fermées feraient un mur de pierres
def roche():
    aretes = 1 - np.abs(2 * fractal(3, 5) - 1)
    strates, grain = bruit(3, 14), fractal(16, 3)
    relief = 0.55 * aretes + 0.25 * strates + 0.2 * grain
    teinte = 0.5 + 0.3 * (aretes - 0.7) + 0.16 * (strates - 0.5) + 0.12 * (grain - 0.5)
    return relief, teinte, 0.78 + 0.2 * grain


def herbe():
    brins, plaques = bruit(64) * 0.6 + bruit(128) * 0.4, fractal(4)
    return brins, 0.5 + 0.24 * (brins - 0.5) + 0.2 * (plaques - 0.5), 0.85 + 0.1 * brins


def pave():
    n = 8
    rang = (V * n).astype(int)
    x = U * n / 2 + 0.5 * (rang % 2)
    colonne = x.astype(int) % (n // 2)
    bord = np.minimum(np.abs((x + 0.5) % 1 - 0.5) * 2, np.abs((V * n + 0.5) % 1 - 0.5))
    dalle, nuance = marche(0.03, 0.12, bord), _hasard.random((n, n // 2))[rang, colonne]
    grain = bruit(64)
    teinte = 0.4 + 0.12 * dalle + 0.12 * (nuance - 0.5) + 0.06 * (grain - 0.5)
    return 0.8 * dalle + 0.1 * grain + 0.1 * nuance, teinte, 0.7 + 0.2 * grain


RECETTES = {f.__name__: f for f in (enduit, tole, bois, feuillage, roche, herbe, pave)}
# Force du relief dans la carte de normales
RELIEF = dict(enduit=2.5, tole=5.0, bois=3.0, feuillage=6.0, roche=7.0, herbe=3.0, pave=4.0)


def _image(nom, rvb, donnees):
    image = bpy.data.images.new(nom, COTE, COTE, alpha=False, is_data=donnees)
    pixels = np.ones((COTE, COTE, 4), np.float32)
    pixels[..., :3] = np.clip(rvb, 0, 1)
    image.pixels.foreach_set(pixels.ravel())
    image.pack()
    return image


def textures(nom):
    relief, teinte, rugosite = RECETTES[nom]()
    # Pente en pixels voisins, refermée au bord ; v monte dans l'image comme dans Blender
    dx = (np.roll(relief, -1, 1) - np.roll(relief, 1, 1)) * RELIEF[nom]
    dy = (np.roll(relief, -1, 0) - np.roll(relief, 1, 0)) * RELIEF[nom]
    normale = np.stack([-dx, -dy, np.ones_like(dx)], -1)
    normale /= np.linalg.norm(normale, axis=-1, keepdims=True)
    # glTF range la rugosité dans le vert et le métal dans le bleu
    metal = np.full_like(relief, MATIERES[nom][1])
    return (
        _image(f"{nom}_teinte", np.repeat(teinte[..., None], 3, -1), False),
        _image(f"{nom}_normale", normale * 0.5 + 0.5, True),
        _image(f"{nom}_rugosite", np.stack([np.ones_like(metal), rugosite, metal], -1), True),
    )


_images = {}


def images(nom):
    if nom not in _images:
        _images[nom] = textures(nom)
    return _images[nom]


# Projection en boîte : la même que celle de la carte, donc aucun dépliage à faire ni à exporter.
# `couleur` absente : la planche d'échantillons, celle que l'export emporte avec ses images
def habiller(m, nom, couleur=None):
    m.use_nodes = True
    noeuds, relier = m.node_tree.nodes, m.node_tree.links.new
    bsdf = next(n for n in noeuds if n.type == "BSDF_PRINCIPLED")
    pas, _ = MATIERES[nom]
    sorties = []
    for image in images(nom):
        texture = noeuds.new("ShaderNodeTexImage")
        texture.image = image
        if couleur:
            place, echelle = noeuds.new("ShaderNodeTexCoord"), noeuds.new("ShaderNodeMapping")
            echelle.inputs["Scale"].default_value = (1 / pas,) * 3
            relier(place.outputs["Object"], echelle.inputs["Vector"])
            relier(echelle.outputs["Vector"], texture.inputs["Vector"])
            texture.projection, texture.projection_blend = "BOX", 0.2
        sorties.append(texture.outputs["Color"])
    teinte, normale, orm = sorties
    if couleur:
        # La texture est centrée sur le gris moyen, 0,214 en linéaire : la teinte se divise par lui
        peinte = noeuds.new("ShaderNodeVertexColor")
        for facteur in ((*(c / 0.214 for c in couleur), 1), peinte.outputs["Color"]):
            melange = noeuds.new("ShaderNodeMix")
            melange.data_type, melange.blend_type = "RGBA", "MULTIPLY"
            melange.inputs["Factor"].default_value = 1
            relier(teinte, melange.inputs["A"])
            if isinstance(facteur, tuple):
                melange.inputs["B"].default_value = facteur
            else:
                relier(facteur, melange.inputs["B"])
            teinte = melange.outputs["Result"]
    relier(teinte, bsdf.inputs["Base Color"])
    carte = noeuds.new("ShaderNodeNormalMap")
    relier(normale, carte.inputs["Color"])
    relier(carte.outputs["Normal"], bsdf.inputs["Normal"])
    canaux = noeuds.new("ShaderNodeSeparateColor")
    relier(orm, canaux.inputs["Color"])
    relier(canaux.outputs["Green"], bsdf.inputs["Roughness"])
    relier(canaux.outputs["Blue"], bsdf.inputs["Metallic"])


# Une plaque par matière : elle porte les images du fichier exporté, et se regarde dans Blender
def planche(ou):
    for rang, (nom, (pas, metal)) in enumerate(MATIERES.items()):
        bpy.ops.mesh.primitive_plane_add(size=1, location=(ou[0] + rang * 1.2, ou[1], 0))
        plaque = bpy.context.object
        plaque.name = plaque.data.name = "echantillon_" + nom
        m = bpy.data.materials.new("matiere_" + nom)
        m["rang"], m["pas"], m["metal"] = rang + 1, pas, metal
        habiller(m, nom)
        plaque.data.materials.append(m)


# Le .blend se rend avec l'étalonnage de la carte ; elle le lit dans les propriétés de la scène
def etalonner(scene):
    for cle, valeur in ETALONNAGE.items():
        scene["etalonnage_" + cle] = valeur
    scene.view_settings.view_transform = "Standard"
    scene.use_nodes = True
    noeuds, relier = scene.node_tree.nodes, scene.node_tree.links.new
    noeuds.clear()
    rendu, sortie = noeuds.new("CompositorNodeRLayers"), noeuds.new("CompositorNodeComposite")
    cdl, satur = noeuds.new("CompositorNodeColorBalance"), noeuds.new("CompositorNodeHueSat")
    cdl.correction_method = "OFFSET_POWER_SLOPE"
    cdl.slope, cdl.power = ETALONNAGE["pente"], ETALONNAGE["puissance"]
    cdl.offset = ETALONNAGE["decalage"]
    satur.inputs["Saturation"].default_value = ETALONNAGE["saturation"]
    relier(rendu.outputs["Image"], cdl.inputs["Image"])
    relier(cdl.outputs["Image"], satur.inputs["Image"])
    relier(satur.outputs["Image"], sortie.inputs["Image"])

"""Les modèles Blender de la carte : ce que la page attend de reporting/modeles/carte.glb."""

import json
import re
import struct

import numpy as np
import pytest

from reporting import carte

GABARIT = carte.gabarit()


@pytest.fixture(scope="module")
def glb() -> dict:
    octets = carte.MODELES.read_bytes()
    assert octets[:4] == b"glTF"
    (longueur,) = struct.unpack_from("<I", octets, 12)
    return json.loads(octets[20 : 20 + longueur])


@pytest.fixture(scope="module")
def modeles(glb: dict) -> dict[str, list[dict]]:
    # Les planches d'échantillons ne portent que les textures : la carte ne les pose pas
    return {
        m["name"]: m["primitives"]
        for m in glb["meshes"]
        if not m["name"].startswith("echantillon_")
    }


def _descendants(glb: dict, noeud: dict) -> list[dict]:
    enfants = [glb["nodes"][i] for i in noeud.get("children", [])]
    return enfants + [n for e in enfants for n in _descendants(glb, e)]


# Un nœud instancié pose sa pièce plusieurs fois
def _poses(glb: dict, noeuds: list[dict], piece: str) -> int:
    total = 0
    for n in noeuds:
        if "mesh" in n and glb["meshes"][n["mesh"]]["name"] == piece:
            instances = n.get("extensions", {}).get("EXT_mesh_gpu_instancing")
            total += (
                glb["accessors"][instances["attributes"]["TRANSLATION"]]["count"]
                if instances
                else 1
            )
    return total


# Chaque type de tuile de la carte a ses trois niveaux dans le fichier Blender, le socle gagne un
# gradin par niveau et ce qu'elle porte s'étoffe ; le lecteur connaît chaque mouvement qu'elle nomme
def test_trois_niveaux_par_type_de_tuile(glb: dict) -> None:
    tuiles = {n["name"][6:]: n for n in glb["nodes"] if n["name"].startswith("tuile_")}
    terrain = GABARIT.split("const TERRAIN = {")[1].split("const terrainObjs")[0]
    types = set(re.findall(r"(?:^  |, )(\w+): \{ avis:", terrain, re.MULTILINE))
    filieres = GABARIT.split("const TUILE_FILIERE = {")[1].split("}")[0]
    types |= set(re.findall(r': "(\w+)"', filieres)) | {"autre", "formation", "site"}
    assert len(types) == 24
    assert set(tuiles) == {f"{t}_{n}" for t in types for n in (1, 2, 3)}
    mouvements = GABARIT.split("const MOUVEMENTS = {")[1].split("// Pièces d'une tuile")[0]
    connus = set(re.findall(r"^  (\w+): \(o, t", mouvements, re.MULTILINE))
    for t in types:
        pieces = [_descendants(glb, tuiles[f"{t}_{n}"]) for n in (1, 2, 3)]
        for niveau, ps in enumerate(pieces, 1):
            assert _poses(glb, ps, "socle_gradin") == niveau - 1, t
            assert _poses(glb, ps, "balise") == (0, 3, 6)[niveau - 1], t
            nommes = {p["extras"]["mouvement"] for p in ps if "mouvement" in p.get("extras", {})}
            assert nommes <= connus, t


def _accents(glb: dict, noeud: dict, accent: str | None = None) -> set[tuple[str, str | None]]:
    accent = noeud.get("extras", {}).get("accent", accent)
    ici = {(glb["meshes"][noeud["mesh"]]["name"], accent)} if "mesh" in noeud else set()
    return ici.union(*(_accents(glb, glb["nodes"][i], accent) for i in noeud.get("children", [])))


# Le socle porte l'avis (vert, rouge ou noir) : rien d'autre ne prend sa couleur, et lui n'en prend
# pas d'autre
def test_le_socle_porte_seul_la_couleur_de_l_avis(glb: dict) -> None:
    porteurs = {"socle", "socle_gradin", "balise"}
    for n in glb["nodes"]:
        if n["name"].startswith("tuile_"):
            poses = _accents(glb, n)
            assert {p for p, a in poses if a == "socle"} <= porteurs, n["name"]
            assert {a for p, a in poses if p in porteurs} == {"socle"}, n["name"]
    terrain = GABARIT.split("const TERRAIN = {")[1].split("const terrainObjs")[0]
    assert terrain.count("avis: ") == terrain.count("nom: ")


def _matrice(t: list[float], q: list[float], s: list[float]) -> np.ndarray:
    x, y, z, w = q
    m = np.eye(4)
    m[:3, :3] = np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ]
    ) * np.array(s)
    m[:3, 3] = t
    return m


# Vue de dessus, une tuile est un hexagone : hors pièces mobiles, rien ne déborde du socle. Les
# branches, les bras des pylônes et les toits en porte-à-faux ont 0,025 de jeu
def test_rien_ne_deborde_de_l_hexagone(glb: dict) -> None:
    octets = carte.MODELES.read_bytes()
    debut = 28 + struct.unpack_from("<I", octets, 12)[0]

    def lire(rang: int, colonnes: int) -> np.ndarray:
        a = glb["accessors"][rang]
        depart = debut + glb["bufferViews"][a["bufferView"]].get("byteOffset", 0)
        n = a["count"] * colonnes
        valeurs = np.frombuffer(octets, "<f4", n, depart + a.get("byteOffset", 0))
        return valeurs.reshape(-1, colonnes)

    sommets = {
        i: np.vstack([lire(p["attributes"]["POSITION"], 3) for p in m["primitives"]])
        for i, m in enumerate(glb["meshes"])
    }
    normales = np.array([[np.sin(a), 0, np.cos(a)] for a in np.radians([30, 90, 150])])
    debords: dict[str, float] = {}

    def visiter(noeud: dict, monde: np.ndarray, tuile: str) -> None:
        if "mouvement" in noeud.get("extras", {}):
            return
        ici = monde @ _matrice(
            noeud.get("translation", [0, 0, 0]),
            noeud.get("rotation", [0, 0, 0, 1]),
            noeud.get("scale", [1, 1, 1]),
        )
        if "mesh" in noeud:
            poses = [np.eye(4)]
            if instances := noeud.get("extensions", {}).get("EXT_mesh_gpu_instancing"):
                lus = [
                    lire(instances["attributes"][c], n)
                    for c, n in (("TRANSLATION", 3), ("ROTATION", 4), ("SCALE", 3))
                ]
                poses = [_matrice(*trs) for trs in zip(*lus, strict=True)]
            points = sommets[noeud["mesh"]]
            for pose in poses:
                m = ici @ pose
                apotheme = np.abs((points @ m[:3, :3].T + m[:3, 3]) @ normales.T).max()
                cle = f"{tuile} {glb['meshes'][noeud['mesh']]['name']}"
                debords[cle] = max(debords.get(cle, 0), float(apotheme))
        for i in noeud.get("children", []):
            visiter(glb["nodes"][i], ici, tuile)

    for n in glb["nodes"]:
        if n["name"].startswith("tuile_"):
            visiter({**n, "translation": [0, 0, 0]}, np.eye(4), n["name"][6:])
    limite = 0.5 * np.cos(np.pi / 6) + 0.025
    assert {c: round(v, 3) for c, v in debords.items() if v > limite} == {}


# La carte teinte `signal` selon la décision : sans texture, il prend exactement la couleur demandée
def test_signal_de_la_decision(glb: dict, modeles: dict) -> None:
    def teintes(nom: str) -> set[str]:
        return {glb["materials"][p["material"]]["name"] for p in modeles[nom]}

    porteurs = {n for n in modeles if any(t.startswith("signal") for t in teintes(n))}
    assert porteurs == {"entreprise", "entreprise_halo"}
    assert "signal" in teintes("entreprise") & teintes("entreprise_halo")
    assert any(t.startswith("accent") for t in teintes("entreprise"))


def test_chaque_modele_pose_existe(modeles: dict) -> None:
    poses = set(re.findall(r'(?:modele\([\w]+, |vegetal\(|batir\(|PIECES\.get\()"(\w+)"', GABARIT))
    assert {"ilot", "assise", "feuillu", "entreprise", "entreprise_halo"} <= poses
    assert poses <= set(modeles)
    assert {f"massif_{n}{k}" for n in ("", "neige_") for k in (1, 2, 3)} <= set(modeles)

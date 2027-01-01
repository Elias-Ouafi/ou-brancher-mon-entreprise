"""Les modèles Blender de la carte : ce que carte.html attend de reporting/modeles/carte.glb."""

import base64
import gzip
import json
import re
import struct

import numpy as np
import pytest

from reporting import carte

GABARIT = carte.GABARIT.read_text(encoding="utf-8")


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


def _triangles(glb: dict, primitives: list[dict]) -> int:
    return sum(glb["accessors"][p["indices"]]["count"] for p in primitives) // 3


def _bornes(glb: dict, primitives: list[dict]) -> tuple[list[float], list[float]]:
    positions = [glb["accessors"][p["attributes"]["POSITION"]] for p in primitives]
    bas = [min(p["min"][axe] for p in positions) for axe in range(3)]
    return bas, [max(p["max"][axe] for p in positions) for axe in range(3)]


def test_chaque_modele_pose_existe(modeles: dict) -> None:
    poses = set(re.findall(r'(?:modele\([\w]+, |vegetal\(|batir\(|PIECES\.get\()"(\w+)"', GABARIT))
    assert {"ilot", "assise", "feuillu", "entreprise", "entreprise_halo"} <= poses
    assert poses <= set(modeles)
    assert {f"massif_{n}{k}" for n in ("", "neige_") for k in (1, 2, 3)} <= set(modeles)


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


def test_une_chute_par_niveau_de_barrage(glb: dict) -> None:
    tuiles = {n["name"]: n for n in glb["nodes"]}
    for niveau in (1, 2, 3):
        pieces = _descendants(glb, tuiles[f"tuile_hydraulique_{niveau}"])
        assert _poses(glb, pieces, "vanne") == niveau
        chutes = [p for p in pieces if p.get("extras", {}).get("accent") == "~chute"]
        assert sum(_poses(glb, [c, *_descendants(glb, c)], "bloc") for c in chutes) == niveau


def _modeles_poses(glb: dict, tuile: str) -> set[str]:
    [racine] = [n for n in glb["nodes"] if n["name"] == f"tuile_{tuile}"]
    return {glb["meshes"][p["mesh"]]["name"] for p in _descendants(glb, racine) if "mesh" in p}


# Le sujet de chaque tuile se comprend par ses objets, aux trois niveaux
def test_sujets_des_tuiles_de_l_adresse(glb: dict) -> None:
    allee = {"poissonnerie", "boucherie", "primeur", "banque", "camion_marche", "billet"}
    chantier = {"cle_locaux", "chantier_etage", "chantier_toit", "grue_mat", "grue_fleche"}
    for niveau in (1, 2, 3):
        tissu = _modeles_poses(glb, f"tissu_{niveau}")
        assert allee <= tissu
        assert chantier <= _modeles_poses(glb, f"locaux_{niveau}")
        # Le triangle jaune reste à Seveso
        risques = _modeles_poses(glb, f"risques_{niveau}")
        assert f"crue_{niveau}" in risques
        assert not any(n.startswith("enseigne_") for n in tissu | risques)
        assert "enseigne_danger" in _modeles_poses(glb, f"seveso_{niveau}")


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


# Le lecteur de carte.html ne lit que ces attributs, sans entrelacement
def test_format_lu_par_la_carte(glb: dict, modeles: dict) -> None:
    assert not any("byteStride" in vue for vue in glb["bufferViews"])
    matieres = {m["name"][8:] for m in glb["materials"] if m["name"].startswith("matiere_")}
    for nom, primitives in modeles.items():
        for p in primitives:
            assert {"POSITION", "NORMAL", "COLOR_0"} <= set(p["attributes"]), nom
            teinte = glb["materials"][p["material"]]["name"]
            couleur, _, matiere = teinte.partition("@")
            assert re.fullmatch(r"accent|signal|[*%]?#[0-9a-f]{6}", couleur), (nom, teinte)
            assert "@" not in teinte or matiere in matieres, (nom, teinte)


def test_version_lointaine_plus_legere(glb: dict, modeles: dict) -> None:
    for nom in {n for n in modeles if n + "_loin" in modeles}:
        assert _triangles(glb, modeles[nom + "_loin"]) < 0.75 * _triangles(glb, modeles[nom]), nom
    # Des milliers d'arbres sur la carte : chaque triangle y compte
    for arbre in ("feuillu", "conifere", "olivier"):
        assert _triangles(glb, modeles[arbre + "_loin"]) <= 50


# Les détails de zoom s'ajoutent à la pièce de base : même repère, et pas de version lointaine
# puisqu'ils ne se voient que de près
def test_details_de_zoom(glb: dict, modeles: dict) -> None:
    zooms = {n for n in modeles if "_zoom" in n}
    assert len(zooms) >= 20
    assert {"faculte_zoom", "etage_zoom", "halle_mur_zoom", "entreprise_zoom"} <= zooms
    for nom in zooms:
        base = nom.removesuffix("_zoom")
        assert base in modeles, nom
        assert _triangles(glb, modeles[nom]) > 0, nom
        bas, haut = _bornes(glb, modeles[base])
        bas_zoom, haut_zoom = _bornes(glb, modeles[nom])
        marge = 0.4 * max(h - b for b, h in zip(bas, haut, strict=True))
        assert all(z > b - marge for z, b in zip(bas_zoom, bas, strict=True)), nom
        assert all(z < h + marge for z, h in zip(haut_zoom, haut, strict=True)), nom


def test_aucun_panneau_solaire_sur_poteau(glb: dict, modeles: dict) -> None:
    assert not any(n.startswith("arbre_solaire") for n in modeles)
    assert not any("arbre_solaire" in n["name"] for n in glb["nodes"])


# La carte teinte `signal` selon la décision : sans texture, il prend exactement la couleur demandée
def test_signal_de_la_decision(glb: dict, modeles: dict) -> None:
    def teintes(nom: str) -> set[str]:
        return {glb["materials"][p["material"]]["name"] for p in modeles[nom]}

    porteurs = {n for n in modeles if any(t.startswith("signal") for t in teintes(n))}
    assert porteurs == {"entreprise", "entreprise_halo"}
    assert "signal" in teintes("entreprise") & teintes("entreprise_halo")
    assert any(t.startswith("accent") for t in teintes("entreprise"))


# Une origine hors du pivot ferait osciller le rotor et déraper les véhicules
def test_pieces_animees_centrees_sur_leur_pivot(glb: dict, modeles: dict) -> None:
    bas, haut = _bornes(glb, modeles["rotor"])
    rayon = haut[1]
    assert bas[1] == pytest.approx(-rayon / 2, rel=0.1)
    assert -bas[0] == pytest.approx(haut[0], rel=0.1)
    bas, haut = _bornes(glb, modeles["entreprise_halo"])
    assert -bas[0] == pytest.approx(haut[0], rel=0.05)
    assert -bas[1] == pytest.approx(haut[1], rel=0.05)
    bas, haut = _bornes(glb, modeles["flamme"])
    assert bas[1] == pytest.approx(0, abs=0.001)
    assert max(abs(bas[a] + haut[a]) for a in (0, 2)) < 0.1 * (haut[0] - bas[0])
    for vehicule in (
        "camion",
        "camion_marche",
        "avion",
        "porte_conteneurs",
        "remorqueur",
        "motrice",
        "wagon",
    ):
        bas, haut = _bornes(glb, modeles[vehicule])
        travers, long = (0, 2) if vehicule.startswith("camion") else (2, 0)
        assert -bas[travers] == pytest.approx(haut[travers], rel=0.02), vehicule
        # L'étrave du remorqueur dépasse un peu : 15 % de jeu en long
        assert abs(bas[long] + haut[long]) < 0.15 * (haut[long] - bas[long]), vehicule
        assert bas[1] > -0.001, vehicule


# Une pièce fermée à l'envers a un volume signé négatif : la carte n'en montrerait que l'intérieur
def test_faces_vers_l_exterieur(glb: dict, modeles: dict) -> None:
    octets = carte.MODELES.read_bytes()
    debut = 28 + struct.unpack_from("<I", octets, 12)[0]

    def lire(rang: int, colonnes: int) -> np.ndarray:
        a = glb["accessors"][rang]
        depart = debut + glb["bufferViews"][a["bufferView"]].get("byteOffset", 0)
        genre = {5121: "u1", 5123: "<u2", 5125: "<u4", 5126: "<f4"}[a["componentType"]]
        valeurs = np.frombuffer(
            octets, genre, a["count"] * colonnes, depart + a.get("byteOffset", 0)
        )
        return valeurs.reshape(-1, colonnes)

    # Les sols et les eaux des tuiles sont des surfaces : seules leurs normales disent leur sens
    ouverts = ("massif", "ilot", "conifere", "feuillu", "olivier")
    for nom, primitives in modeles.items():
        if nom.startswith(("sol_", "eau_")):
            for p in primitives:
                assert lire(p["attributes"]["NORMAL"], 3)[:, 1].min() > 0.99, nom
            continue
        if nom.startswith(ouverts):
            continue
        for p in primitives:
            sommets = lire(p["attributes"]["POSITION"], 3).astype(float)
            a, b, c = sommets[lire(p["indices"], 1).reshape(-1, 3)].transpose(1, 0, 2)
            volume = np.einsum("ij,ij->i", a, np.cross(b, c)).sum()
            assert volume > 0, (nom, glb["materials"][p["material"]]["name"])


# Étirés à la pose : un module qui n'est plus à l'unité laisse un jour entre deux travées ou décolle
# un toit, ou la fumée de sa cheminée
def test_modules_a_l_unite(glb: dict, modeles: dict) -> None:
    for module in ("halle_mur", "halle_voute", "halle_dent"):
        for version in (module, module + "_loin"):
            bas, haut = _bornes(glb, modeles[version])
            assert haut[0] - bas[0] == pytest.approx(1, abs=0.06), version
            assert bas[1] == pytest.approx(0, abs=0.001), version
    # La rampe de l'escalier dépasse de la cuve : seule sa version lointaine s'arrête à la virole
    for version in (
        "halle_mur",
        "halle_mur_loin",
        "etage",
        "etage_loin",
        "cheminee",
        "cuve_corps_loin",
    ):
        assert _bornes(glb, modeles[version])[1][1] == pytest.approx(1, abs=0.01), version
    for nom, y in (("socle", 0), ("assise", -1), ("assise_loin", -1)):
        bas, haut = _bornes(glb, modeles[nom])
        assert haut[2] == pytest.approx(0.5, abs=0.001), nom
        assert bas[1] == pytest.approx(y, abs=0.001), nom


def test_modeles_embarques_dans_la_page(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(carte.contrat_carte, "verifier_donnees", lambda texte: None)
    html = carte.rendre_html({"cases": []})
    [texte] = re.findall(r'<script type="text/plain" id="glb">([^<]+)</script>', html)
    assert gzip.decompress(base64.b64decode(texte)) == carte.MODELES.read_bytes()

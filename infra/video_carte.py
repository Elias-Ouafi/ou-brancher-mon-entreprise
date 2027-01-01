"""Vidéo de 30 secondes de la démo, image par image, avec Chrome et Blender installés.
À lancer après `vitrine` (ou `vitrine --brouillon`, avec --brouillon ici aussi) :
.\\.venv\\Scripts\\python.exe infra/video_carte.py data/vitrine"""

import argparse
import base64
import json
import msvcrt
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

from image_partage import Serveur, trouver_chrome
from PIL import Image

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE))
from reporting.vitrine import URL  # noqa: E402

BLENDER = Path(os.environ.get("PROGRAMFILES", "")) / "Blender Foundation/Blender 4.5/blender.exe"
# Page de 960 sur 540 points, à deux pixels par point : les textes de la fiche doublent de taille
LARGEUR, HAUTEUR, FINESSE = 960, 540, 2
IPS, DUREE = 30, 30
# Trois Chrome au plus : chacun tient la carte entière en mémoire
TRANCHES = 3
APERCU_LARGEUR, APERCU_IPS = 720, 10
DONNEES = re.compile(r'(<script type="application/json" id="vitrine">)(.*?)(</script>)', re.S)

# Posé avant la page : elle lit cette horloge au lieu de celle du PC, et n'avance que sur ordre
HORLOGE = """
window.maintenant = 0; window.file = [];
performance.now = () => maintenant;
window.vraieImage = requestAnimationFrame.bind(window);
window.requestAnimationFrame = f => file.push(f);
window.jouer = () => { const fs = file; file = []; for (const f of fs) f(maintenant);
  for (const a of document.getAnimations()) { a.debut ??= maintenant; a.pause();
    const t = maintenant - a.debut;
    if (t >= a.effect.getComputedTiming().endTime) a.finish(); else a.currentTime = t; } };
"""

# Joué après la carte, avec ses variables. Les nombres et les conclusions viennent de la page
SCENE = """
document.head.insertAdjacentHTML("beforeend", `<style>
.topbar, .lenses, .tip, .onglets, .reduire, .demarche, .proposition, .annexe, .communs, .etats,
  .tuile-gauche, .groupe:not(:has([aria-expanded="true"])), tr.ecartee, .cote header,
  .critere .tete, .cote .preuve
  { display: none !important; }
.city { left: 28px !important; bottom: 28px !important; max-height: none !important; }
.city.fiche, .city.fiche.reduite { width: 430px; }
.city.cote { width: 545px; }
.city header.tete h2 { font-size: 25px; } .tete .question { font-size: 15px; }
.tete .constat { font-size: 15px; } .tete .compte { font-size: 16px; }
.tete .conclusion { font-size: 23px; }
.tuile-corps { grid-template-columns: 1fr; }
.rangee .k { font-size: 14px; } .rangee .v { font-size: 20px; }
.explication p, .explication .pill { font-size: 18px; line-height: 1.35; }
table.cote { font-size: 17px; } table.cote thead th { font-size: 16px; }
.titrage { position: fixed; z-index: 9; box-sizing: border-box; opacity: 0;
  color: var(--encre); font: 700 34px/1.12 var(--f-titre); }
.titrage small { display: block; font: 600 19px/1.3 var(--f-texte); margin-top: 4px; }
.legende { left: 28px; top: 22px; padding: 10px 18px 12px; border-radius: 14px;
  background: var(--papier); }
.carton { inset: 0 auto 0 0; width: 380px; padding: 0 20px 0 32px; display: flex;
  flex-direction: column; justify-content: center; gap: 20px; background: var(--papier);
  font-size: 42px; }
.carton b { font-size: 30px; color: var(--vert); }
.fin { inset: 0; width: auto; align-items: center; text-align: center; padding: 0 60px;
  background: color-mix(in srgb, var(--papier) 90%, transparent); }
.fin u { font: 700 31px/1.2 var(--f-texte); color: var(--vert); text-decoration: none; }
.fin small { font-size: 14px; max-width: 760px; }
.essai { opacity: 1; z-index: 10; right: 20px; bottom: 20px; padding: 6px 14px; border-radius: 12px;
  background: var(--orange); color: var(--papier); font: 700 17px/1.3 var(--f-texte); }
</style>`);
const nomExemple = id => $("exemple").querySelector(`[value="${id}"]`).textContent.trim();
const titrage = (classe, html) => { const e = document.createElement("div");
  e.className = "titrage " + classe; e.innerHTML = html; document.body.append(e); return e; };
if (ESSAI) titrage("essai", "Brouillon, à ne pas publier");
// Lignes du tableau montrées : neuf ne se liraient pas sur un téléphone
const LIGNES = ["Brancher ici ?", "Survie à 3 ans", "Compétences", "Prix des locaux", "Carbone"];
const [ICI, AILLEURS] = EXEMPLES.map(nomExemple);
// Début et fin en secondes, puis ce qui apparaît et disparaît en fondu, et ce qui se joue au début
const PLANS = [
  [-1, 4.3, [titrage("carton", `<b>Où brancher mon entreprise</b>
    <span>Faut-il l'implanter à cette adresse&nbsp;?</span>`)],
    () => { lancerVague(emprises[0].x, emprises[0].z); viser(1, 5200, [.12, .78, .62]); }],
  [4.3, 8.4, [titrage("legende", `${esc(ICI)}<small>${esc(ADRESSES[0].libelle)}</small>`)],
    () => { reduite = true; showVerdict(true, 0);
      allerA(...degager(adresseTile.x, adresseTile.z, 26), 26, false,
        { duree: 3900, apres: sortirTuile, devance: .78 }); }],
  [8.4, 14, [cityEl, titrage("legende", "La conclusion")],
    () => viser26(15, [.25, .62, .7], 5600)],
  [14, 20, [cityEl, titrage("legende", "Chaque critère s'explique")],
    () => { const n = ADRESSES[0].ouvert; reduite = false; showVerdict(false, 0);
      cityEl.classList.add("critere"); ouvrirCritere(n); viser26(12, [-.3, .6, .7], 6000); }],
  [20, 26, [cityEl, titrage("legende", `${esc(ICI)}, ou ${esc(AILLEURS)}&nbsp;?`)],
    () => { showCote(); eclairerLiens([]);
      allerA(...degager(FRANCE[0] + 6, FRANCE[1] + 4, LOIN * 1.65), LOIN * 1.65, false,
        { duree: 3600, axe: [.06, .78, .62] });
      for (const tr of cityEl.querySelectorAll("tbody tr"))
        tr.classList.toggle("ecartee", !LIGNES.includes(tr.cells[0].textContent)); }],
  [26, 99, [titrage("carton fin", `<b>Où brancher mon entreprise</b>
    <span>Explorez la carte 3D</span><u>${ADRESSE_DEMO}</u>
    <small>${esc(window.CREDIT_IMAGE[0])}</small>`)], () => {}],
];
const FRANCE = [moyenne(tiles.filter(t => t.land && !t.g), "x"), emprises[0].z],
  LOIN = (emprises[0].z1 - emprises[0].z0) * 1.45;
// La France se place à droite du carton, qui couvre la gauche
const viser = (part, duree, axe) => { const d = LOIN * part;
  allerA(FRANCE[0] - d * .2, FRANCE[1] + 3, d, !duree, { duree, axe }); };
const viser26 = (d, axe, duree) =>
  allerA(...degager(adresseTile.x, adresseTile.z, d), d, false, { duree, axe });
const dessiner = renderer.render.bind(renderer);
let plan = 0;
function avancer(dessine) { const t = (maintenant - DEPART) / 1000;
  while (plan < PLANS.length && t >= PLANS[plan][0]) PLANS[plan++][3]();
  renderer.render = dessine ? dessiner : () => {}; jouer(); const parts = new Map();
  for (const [debut, fin, elements] of PLANS) for (const e of elements)
    parts.set(e, Math.max(parts.get(e) || 0, Math.min(1, (t - debut) / .4, (fin - t) / .3)));
  for (const [e, part] of parts) e.style.opacity = part; }
// Un départ identique dans chaque Chrome : les tranches se raccordent.
// Sans case choisie, aucune brume
const DEPART = 1e4; vol = null; eclairerLiens([]);
setLens("territoire"); viser(1.12, 0, [-.12, .8, .6]);
for (let k = 0; k < 300; k++) avancer(false);
// Deux pas de 1/60 s par image : les mouvements de la carte sont réglés pour ce rythme
let image = -1;
// Une erreur rejette la promesse : sans elle, le script attendrait sans fin
const allerImage = n => new Promise(vraieImage).then(() => { while (image < n) { image++;
  for (const demi of [0, 1]) { maintenant = DEPART + (image + demi / 2) * 1000 / IPS;
    avancer(demi && image === n); } } });
"""

ENCODER = """
import bpy, sys
images, sortie, ips, nombre = sys.argv[sys.argv.index("--") + 1:]
scene = bpy.context.scene
pistes = scene.sequence_editor_create().sequences
piste = pistes.new_image("carte", images + "/0000.jpg", 1, 1)
for n in range(1, int(nombre)):
    piste.elements.append(f"{n:04}.jpg")
piste.frame_final_duration = int(nombre)
scene.frame_start, scene.frame_end = 1, int(nombre)
rendu = scene.render
rendu.resolution_x, rendu.resolution_y, rendu.resolution_percentage = 1920, 1080, 100
rendu.fps, rendu.filepath, rendu.use_file_extension = int(ips), sortie, False
scene.view_settings.view_transform = "Standard"
rendu.image_settings.file_format = "FFMPEG"
rendu.ffmpeg.format, rendu.ffmpeg.codec = "MPEG4", "H264"
# Débit fixé, en kbit/s : 10 Mo au plus pour 30 s, quel que soit le détail de la mer et des arbres
rendu.ffmpeg.constant_rate_factor, rendu.ffmpeg.ffmpeg_preset = "NONE", "BEST"
rendu.ffmpeg.video_bitrate, rendu.ffmpeg.minrate, rendu.ffmpeg.maxrate = 2600, 0, 8000
rendu.ffmpeg.buffersize, rendu.ffmpeg.gopsize = 16000, 5 * int(ips)
rendu.ffmpeg.use_max_b_frames, rendu.ffmpeg.max_b_frames = True, 3
rendu.ffmpeg.audio_codec = "NONE"
bpy.ops.render.render(animation=True)
"""


# Chrome reçoit ses ordres par deux tubes : ni port ouvert ni bibliothèque à installer
class Chrome:
    def __init__(self, profil: str) -> None:
        lecture_chrome, self.ecriture = os.pipe()
        self.lecture, ecriture_chrome = os.pipe()
        poignees = [msvcrt.get_osfhandle(d) for d in (lecture_chrome, ecriture_chrome)]
        for poignee in poignees:
            os.set_handle_inheritable(poignee, True)
        demarrage = subprocess.STARTUPINFO(lpAttributeList={"handle_list": poignees})
        self.processus = subprocess.Popen(
            [
                *(trouver_chrome(), "--headless=new", f"--user-data-dir={profil}"),
                *("--no-first-run", "--mute-audio", "--hide-scrollbars"),
                "--remote-debugging-pipe",
                f"--remote-debugging-io-pipes={poignees[0]},{poignees[1]}",
                "about:blank",
            ],
            startupinfo=demarrage,
            stderr=subprocess.DEVNULL,
        )
        os.close(lecture_chrome)
        os.close(ecriture_chrome)
        self.reste, self.numero, self.session = b"", 0, None
        cible = next(c for c in self("Target.getTargets")["targetInfos"] if c["type"] == "page")
        self.session = self("Target.attachToTarget", targetId=cible["targetId"], flatten=True)[
            "sessionId"
        ]

    def __call__(self, methode: str, **parametres: Any) -> dict[str, Any]:
        self.numero += 1
        ordre = {"id": self.numero, "method": methode, "params": parametres}
        if self.session:
            ordre["sessionId"] = self.session
        os.write(self.ecriture, json.dumps(ordre).encode() + b"\0")
        while True:
            while b"\0" not in self.reste:
                if not (recu := os.read(self.lecture, 1 << 20)):
                    raise SystemExit("Chrome s'est arrêté")
                self.reste += recu
            message, self.reste = self.reste.split(b"\0", 1)
            reponse = json.loads(message)
            if reponse.get("id") == self.numero:
                if "error" in reponse:
                    raise SystemExit(f"{methode} : {reponse['error']}")
                return reponse["result"]

    def evaluer(self, code: str) -> Any:
        r = self("Runtime.evaluate", expression=code, awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in r:
            raise SystemExit(f"erreur dans la page : {r['exceptionDetails']}")
        return r["result"].get("value")

    def fermer(self) -> None:
        self.session = None
        self("Browser.close")
        self.processus.wait(30)


# La démo n'a qu'une adresse par page : la seconde s'ajoute comme le fait `carte` pour deux adresses
def preparer(dossier: Path, copie: Path) -> tuple[bool, str]:
    shutil.copytree(dossier, copie)
    page = (copie / "index.html").read_text(encoding="utf-8")
    vitrine = json.loads(DONNEES.search(page)[2])
    ici, ailleurs = vitrine["exemples"][:2]
    ici["adresse"]["autres"] = [ailleurs["adresse"]]
    donnees = json.dumps(vitrine, ensure_ascii=False).replace("</", "<\\/")
    page = DONNEES.sub(lambda m: m[1] + donnees + m[3], page)
    (copie / "index.html").write_text(page, encoding="utf-8")
    essai = any(e["manques"] for e in vitrine["exemples"])
    constantes = {
        "ESSAI": essai,
        "EXEMPLES": [ici["id"], ailleurs["id"]],
        "ADRESSE_DEMO": URL.removeprefix("https://").rstrip("/"),
        "IPS": IPS,
    }
    return essai, "".join(f"const {n} = {json.dumps(v)};\n" for n, v in constantes.items())


def filmer(url: str, scene: str, images: Path, numeros: range) -> None:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profil:
        chrome = Chrome(profil)
        try:
            chrome(
                "Emulation.setDeviceMetricsOverride",
                **{"width": LARGEUR, "height": HAUTEUR},
                **{"deviceScaleFactor": FINESSE, "mobile": False},
            )
            chrome("Page.enable")
            chrome("Page.addScriptToEvaluateOnNewDocument", source=HORLOGE)
            chrome("Page.navigate", url=url)
            # Prête quand elle a dessiné et que son ouverture a lancé un vol, que la scène annule
            chrome.evaluer(
                """new Promise((fini, echec) => { const debut = Date.now(), v = setInterval(() => {
                if (Date.now() - debut > 120000) { clearInterval(v); echec("carte non dessinée"); }
                if (typeof renderer === "undefined" || typeof vol === "undefined") return; jouer();
                if (renderer.info.render.frame > 5 && vol) { clearInterval(v);
                  setTimeout(fini, 1500); } }, 50); })"""
            )
            chrome.evaluer(scene)
            for n in numeros:
                chrome.evaluer(f"allerImage({n})")
                capture = chrome("Page.captureScreenshot", format="jpeg", quality=95)["data"]
                (images / f"{n:04}.jpg").write_bytes(base64.b64decode(capture))
        finally:
            chrome.fermer()


# GitHub n'affiche pas un MP4 versionné dans un README : une image animée, légère, l'y remplace
def animer_apercu(images: Path, sortie: Path) -> None:
    taille = (APERCU_LARGEUR, APERCU_LARGEUR * HAUTEUR // LARGEUR)
    vues = [
        Image.open(images / f"{n:04}.jpg").resize(taille, Image.Resampling.LANCZOS)
        for n in range(0, IPS * DUREE, IPS // APERCU_IPS)
    ]
    vues[0].save(
        *(sortie, "WEBP"),
        **{"save_all": True, "append_images": vues[1:], "duration": 1000 // APERCU_IPS},
        **{"loop": 0, "quality": 45, "method": 4},
    )


def realiser(dossier: Path, *, brouillon: bool, instants: list[float] | None) -> None:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temporaire:
        copie = Path(temporaire) / "page"
        essai, constantes = preparer(dossier, copie)
        if essai and not brouillon:
            raise SystemExit(
                f"{dossier} est un brouillon : des sources n'ont pas répondu. Refaire `vitrine`,"
                " ou --brouillon pour une vidéo d'essai marquée comme telle."
            )
        sortie = RACINE / "data" / ("video-brouillon.mp4" if essai else "video.mp4")
        images = sortie.with_suffix("") if instants else Path(temporaire) / "images"
        images.mkdir(exist_ok=True)
        serveur = ThreadingHTTPServer(("127.0.0.1", 0), partial(Serveur, directory=str(copie)))
        threading.Thread(target=serveur.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{serveur.server_port}/index.html#a=dunkerque"
        numeros = [round(t * IPS) for t in instants] if instants else range(IPS * DUREE)
        pas = -(-len(numeros) // TRANCHES)
        tranches = [numeros[k : k + pas] for k in range(0, len(numeros), pas)]
        with ThreadPoolExecutor(TRANCHES) as equipe:
            list(equipe.map(partial(filmer, url, constantes + SCENE, images), tranches))
        serveur.shutdown()
        if instants:
            return print(f"Images : {images}")
        encodeur = Path(temporaire) / "encoder.py"
        encodeur.write_text(ENCODER, encoding="utf-8")
        subprocess.run(
            [
                *(BLENDER, "--background", "--factory-startup", "--python-exit-code", "1"),
                *("--python", encodeur, "--", images, sortie, str(IPS), str(len(numeros))),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        animer_apercu(images, sortie.with_suffix(".webp"))
    for fichier in (sortie, sortie.with_suffix(".webp")):
        print(f"{fichier} : {fichier.stat().st_size / 1e6:.1f} Mo")
    if essai:
        print("BROUILLON, à ne pas publier : des sources n'ont pas répondu.")


if __name__ == "__main__":
    analyseur = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    analyseur.add_argument("dossier", type=Path, nargs="?", default=RACINE / "data" / "vitrine")
    analyseur.add_argument("--brouillon", action="store_true", help="accepte une démo incomplète")
    analyseur.add_argument(
        "--instants", type=float, nargs="+", help="ces secondes seulement, en images, sans vidéo"
    )
    options = analyseur.parse_args()
    realiser(options.dossier, brouillon=options.brouillon, instants=options.instants)

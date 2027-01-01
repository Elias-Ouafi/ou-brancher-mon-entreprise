"""Image d'aperçu de la démo (reporting/page_vitrine/partage.jpg), prise dans la vraie carte.
À lancer avec Chrome installé, après `vitrine` ou `vitrine --brouillon` :
.\\.venv\\Scripts\\python.exe infra/image_partage.py data/vitrine"""

import os
import shutil
import subprocess
import sys
import tempfile
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image

SORTIE = Path(__file__).resolve().parents[1] / "reporting" / "page_vitrine" / "partage.jpg"
TAILLE = (1200, 630)
# Adresse d'exemple, vue et caméra : le fragment que donne « Copier le lien » de la démo
VUE = "a=dunkerque&v=territoire&c=-1,-53,-1.4,5.3,-46.6"
# Chrome prend la page une fois chargée : l'image `/attente`, que le serveur retient jusqu'à ce que
# la carte soit dessinée, le fait patienter. En vignette de 300 pixels, tout est divisé par quatre
TITRE = """<style>
body > *:not(#scene, .titre) { display: none !important; }
.titre { position: fixed; z-index: 9; inset: 0 auto 0 0; width: 560px;
  box-sizing: border-box; padding: 0 30px 0 48px; display: flex; flex-direction: column;
  justify-content: center; gap: 30px; background: var(--papier); color: var(--encre); }
.titre b { font: 700 46px/1.1 var(--f-titre); color: var(--vert); }
.titre span { font: 700 62px/1.08 var(--f-titre); }
</style>
<div class="titre"><b>Où brancher mon entreprise</b>
<span>Faut-il l'implanter à cette adresse&nbsp;?</span></div>
<img src="/attente" alt="">
<script>
// Sans case choisie, aucune brume : toute la carte est nette
const veille = setInterval(() => { if (!vagueLancee || renderer.info.render.frame < 20) return;
  clearInterval(veille); eclairerLiens([]); setTimeout(() => fetch("/pret"), 1000); }, 200);
</script>
</body>"""


def trouver_chrome() -> str:
    candidats = [shutil.which("chrome"), shutil.which("google-chrome"), shutil.which("chromium")]
    for racine in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        candidats.append(
            str(Path(os.environ.get(racine, "")) / "Google/Chrome/Application/chrome.exe")
        )
    return next(c for c in candidats if c and Path(c).exists())


class Serveur(SimpleHTTPRequestHandler):
    dessinee = threading.Event()

    def do_GET(self) -> None:
        if self.path == "/pret":
            self.dessinee.set()
            return self.send_error(204)
        if self.path == "/attente":
            self.dessinee.wait(120)
            return self.send_error(404)
        if self.path != "/partage":
            return super().do_GET()
        page = (Path(self.directory) / "index.html").read_text(encoding="utf-8")
        page = page.replace("img-src data:", "img-src 'self' data:")
        corps = TITRE.join(page.rsplit("</body>", 1)).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(corps)))
        self.end_headers()
        self.wfile.write(corps)

    def log_message(self, *args: object) -> None:
        pass


def photographier(dossier: Path) -> None:
    serveur = ThreadingHTTPServer(("127.0.0.1", 0), partial(Serveur, directory=str(dossier)))
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temporaire:
        capture = Path(temporaire) / "capture.png"
        # Mouvement réduit : ni vol ni vague, la vue est posée dès la première image
        subprocess.run(
            [
                *(trouver_chrome(), "--headless=new", f"--user-data-dir={temporaire}/profil"),
                *("--no-first-run", "--mute-audio", "--hide-scrollbars"),
                *("--force-prefers-reduced-motion", "--force-device-scale-factor=2"),
                *(f"--window-size={TAILLE[0]},{TAILLE[1]}", f"--screenshot={capture}"),
                f"http://127.0.0.1:{serveur.server_port}/partage#{VUE}",
            ],
            check=True,
            timeout=180,
        )
        if not Serveur.dessinee.is_set():
            raise SystemExit("la carte ne s'est pas dessinée : image laissée telle quelle")
        image = Image.open(capture).convert("RGB").resize(TAILLE, Image.Resampling.LANCZOS)
    image.save(SORTIE, quality=88, optimize=True)
    print(f"{SORTIE} : {SORTIE.stat().st_size // 1000} ko")


if __name__ == "__main__":
    photographier(Path(sys.argv[1]))

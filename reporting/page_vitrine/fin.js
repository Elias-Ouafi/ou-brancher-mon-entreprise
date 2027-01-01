// Démo en ligne : joué après la carte, avec ses variables. L'écran de chargement s'efface à la première image
const finirChargement = () => renderer.info.render.frame ? $("chargement").remove() : requestAnimationFrame(finirChargement);
finirChargement();

// Lien vers une vue : #a=adresse d'exemple&v=vue&c=caméra (x et z visés, puis x, y, z de l'œil)&t=case (carte, colonne, ligne).
// Une valeur absente ou invalide est ignorée, et rien de ce qui est lu n'entre dans la page : ce sont des nombres et des noms connus
function revenirVue() { const lu = new URLSearchParams(location.hash.slice(1)), v = lu.get("v"), t = /^(\d+),(-?\d+),(-?\d+)$/.exec(lu.get("t")), tuile = t && tileAt(+t[1], +t[2], +t[3]);
  const c = /^-?[\d.]+(,-?[\d.]+){4}$/.test(lu.get("c")) ? lu.get("c").split(",").map(Number) : [];
  lienEcrit = location.hash;
  if (Object.hasOwn(LENS, v) && v !== lens) setLens(v);
  if (tuile && tuile.land) ouvrirCase(tuile); else if (!cityEl.classList.contains("fiche")) { eclairerLiens([0]); showVerdict(); }
  if (c.length && c.every(n => Math.abs(n) < 1e4) && c[3] > 0) { vol = null; controls.target.set(c[0], 0, c[1]); camera.position.set(c[2], c[3], c[4]); } }
window.revenirVue = revenirVue;
// La case lue est celle de la fiche : ni celle de l'adresse, ouverte d'office, ni un pays
function ecrireLien() { const { target: o } = controls, p = camera.position, t = cityEl.classList.contains("avec-tuile") && !cityEl.classList.contains("fiche") && caseChoisie;
  const c = [o.x, o.z, p.x, p.y, p.z].map(n => +n.toFixed(2)).join(","), lien = `#a=${window.EXEMPLE}&v=${lens}&c=${c}${t ? `&t=${t.g},${t.c},${t.r}` : ""}`;
  if (lien !== lienEcrit) { history.replaceState(null, "", lien); lienEcrit = location.hash; } }
let lienEcrit = location.hash;
if (window.VUE_RECUE) revenirVue();
// La barre d'adresse suit la vue, une fois la caméra posée ; un fragment changé à la main est d'abord lu
setInterval(() => { if (!vol && vagueLancee && location.hash === lienEcrit) ecrireLien(); }, 500);
$("copierLien").onclick = async () => { ecrireLien(); let mot = "Lien copié";
  try { await navigator.clipboard.writeText(location.href); } catch { mot = "Copie refusée : prenez l'adresse du navigateur"; }
  $("copierLien").textContent = mot; $("annonce").textContent = mot; setTimeout(() => $("copierLien").textContent = "Copier le lien", 2500); };

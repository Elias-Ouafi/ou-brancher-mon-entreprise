// Caméra : une carte à la fois, assez loin des autres pour que le brouillard les cache
let vol = null, bounds = null;
// `devance` : part du trajet (0 à 1) où `apres` part, pendant que la caméra finit son approche, sans arrêt entre les deux
function allerA(x, z, dist, immediat, { duree = 900, apres = null, axe = [-.05, .75, .66], devance = 1 } = {}) { const off = new THREE.Vector3(...axe).normalize(), toT = new THREE.Vector3(x, 0, z);
  if (immediat) { vol = null; controls.target.copy(toT); camera.position.copy(toT).addScaledVector(off, dist); if (apres) apres(); return; }
  const dep = camera.position.clone().sub(controls.target), d0 = dep.length();
  vol = { t0: performance.now(), d: REDUCED ? 1 : duree, fromT: controls.target.clone(), toT, fromA: dep.normalize(), toA: off, d0, d1: dist, apres, devance, fait: false }; }
const AXE_MONDE = [0, .93, .37];
const montrerMonde = immediat => { if (!MONDE.length) return montrerCarte(0, immediat); allerA(mondeCentre.x, mondeCentre.z, DISTANCE_MONDE, immediat, { duree: 1400, axe: AXE_MONDE }); };
const boutons = document.getElementById("cartes");
// La carte se parcourt d'un bout à l'autre : le déplacement s'arrête au bord du monde
const etendue = [...tiles, ...MONDE];
bounds = { x0: Math.min(...etendue.map(t => t.x)), x1: Math.max(...etendue.map(t => t.x)), z0: Math.min(...etendue.map(t => t.z)), z1: Math.max(...etendue.map(t => t.z)) };
const mondeCentre = { x: (bounds.x0 + bounds.x1) / 2, z: (bounds.z0 + bounds.z1) / 2 };
const emprises = GR.map((_, gi) => { const ts = tiles.filter(t => t.g === gi); return { x: moyenne(ts, "x"), z: moyenne(ts, "z"), x0: Math.min(...ts.map(t => t.x)), x1: Math.max(...ts.map(t => t.x)), z0: Math.min(...ts.map(t => t.z)), z1: Math.max(...ts.map(t => t.z)) }; });
function suivreCarte(gi) { if (gi === carte) return; carte = gi; soleil(emprises[gi].x, emprises[gi].z);
  boutons.querySelectorAll("[data-carte]").forEach(b => b.setAttribute("aria-pressed", +b.dataset.carte === gi));
  if (cityEl.querySelector(".vide")) ficheVide();
  majLegende(); }
function montrerCarte(gi, immediat) { const e = emprises[gi], terre = tiles.filter(t => t.g === gi && t.land), taille = Math.max(e.x1 - e.x0, e.z1 - e.z0);
  suivreCarte(gi); soleil(e.x, e.z); boutons.querySelectorAll("[data-carte]").forEach(b => b.setAttribute("aria-pressed", +b.dataset.carte === gi));
  allerA(moyenne(terre, "x"), moyenne(terre, "z") + (gi ? 0 : 4), Math.max(30, taille * 1.2), immediat); }
if (MONDE.length) { const b = document.createElement("button"); b.textContent = "Monde"; b.onclick = () => montrerMonde(); boutons.appendChild(b); }
// Cadre les pays qui ont des chiffres, et la France au milieu ; assez loin pour rester sur les tuiles du monde
const CHIFFRES = MONDE.filter(t => t.pays.e === 2);
if (CHIFFRES.length) { const x = CHIFFRES.map(t => t.x), z = CHIFFRES.map(t => t.z), x0 = Math.min(...x), x1 = Math.max(...x), z0 = Math.min(...z), z1 = Math.max(...z), dist = Math.max(SEUIL_MONDE * 1.15, (z1 - z0) * 1.6);
  const b = document.createElement("button"); b.textContent = "Europe"; b.onclick = () => allerA(...degager((x0 + x1) / 2, (z0 + z1) / 2, dist, dist * .15), dist, false, { axe: AXE_MONDE }); boutons.appendChild(b); }
GR.forEach((g, gi) => { if (!tiles.some(t => t.g === gi && t.land)) return; const b = document.createElement("button");
  b.dataset.carte = gi; b.textContent = nomCarte(gi); b.onclick = () => montrerCarte(gi); boutons.appendChild(b); });
// Arrivée sur l'adresse : la caméra plonge, la case se soulève, puis sa tuile sort vers l'encart
// L'encart couvre la gauche de l'écran : la caméra vise le milieu de ce qu'il laisse libre. Sur écran étroit, il couvre tout le bas,
// plus ou moins haut selon que la fiche est dépliée : un point du sol, vu de biais, recule d'un tiers de plus qu'à l'écran
const auDessus = dist => (innerHeight - barre.offsetHeight - cityEl.getBoundingClientRect().top) / innerHeight * dist * Math.tan(camera.fov * Math.PI / 360) * 4 / 3;
const degager = (x, z, dist, bas = auDessus(dist)) => { const droite = cityEl.getBoundingClientRect().right; return droite > innerWidth * .65 ? [x, z + bas] : [x - dist * Math.tan(camera.fov * Math.PI / 360) * camera.aspect * droite / innerWidth, z]; };
const vueAdresse = (immediat, duree = 1100) => { suivreCarte(adresseTile.g); showVerdict(true, 0); allerA(...degager(adresseTile.x, adresseTile.z, 26), 26, immediat, { duree, apres: sortirTuile, devance: .78 }); };
// Plusieurs adresses : la caméra recule juste assez pour les tenir toutes, la tuile si elles la partagent,
// la région si elles en occupent deux bouts, le monde si elles n'ont pas le même système électrique
const PLUSIEURS = tuilesAdresses.length > 1 && !!VERDICT && ADRESSES.every(a => a.verdict);
function vueAdresses(immediat, duree = 1100) { const ts = tuilesAdresses; arreterSon(.5); delete son.el.dataset.son; showCote(); eclairerLiens(ADRESSES.map((_, k) => k));
  if (ts.some(t => t.g !== ts[0].g)) return montrerMonde(immediat);
  const x0 = Math.min(...ts.map(t => t.x)), x1 = Math.max(...ts.map(t => t.x)), z0 = Math.min(...ts.map(t => t.z)), z1 = Math.max(...ts.map(t => t.z)),
    milieu = [(x0 + x1) / 2, (z0 + z1) / 2], ecart = Math.hypot(x1 - x0, z1 - z0);
  suivreCarte(ts[0].g); const dist = Math.max(30, ecart * 1.9 + 16); allerA(...degager(...milieu, dist, ecart * .25 + 5), dist, immediat, { duree, devance: .78, apres: () => { if (!vagueLancee) { setLens(lens); lancerVague(...milieu); } } }); }
function choisir(v) { if (v === "cote") return vueAdresses(); const k = +v, t = ADRESSES[k].tile; if (t) reagir(k); showVerdict(false, k);
  if (t) { suivreCarte(t.g); allerA(...degager(t.x, t.z, 26), 26); } }
if (adresseTile) { const b = document.createElement("button"); b.textContent = PLUSIEURS ? "Adresses" : "Adresse"; b.onclick = () => PLUSIEURS ? vueAdresses() : vueAdresse(); boutons.appendChild(b); }
soleil(emprises[0].x, emprises[0].z);

// Une case dont dépend une adresse montre le lien elle aussi
function ouvrirCase(t) { eclairerLiens([...new Set([...autourAdresses.values()].filter(G => G.t === t).flatMap(G => G.adresses))].map(A => ADRESSES.indexOf(A)), t); showDep(t.dep, t); }
// Survol et sélection
const ray = new THREE.Raycaster(), mouse = new THREE.Vector2(), tip = document.getElementById("tip"); let hovered = -1, down = null;
const pickPays = () => { const h = ray.intersectObjects([mondeLots, voisinsLots])[0]; return h ? h.object.userData.tuiles[h.instanceId].pays : null; };
const lensLine = (t, d) => lens === "decision" ? `Survie à 3 ans : ${survieCase(t)}` : !d ? "" : `Électricité ${d.co2 == null ? "n.d." : (d.co2 <= 100 ? "décarbonée" : "carbonée") + " (" + fmt(d.co2) + " g/kWh)"} · couverture régionale ${d.tc == null ? "n.d." : fmt(d.tc * 100) + " %"} · ${d.gwh == null ? "n.d." : fmt(d.gwh)} GWh industriels`;
function pick(e) { const b = renderer.domElement.getBoundingClientRect(); mouse.set((e.clientX - b.left) / b.width * 2 - 1, -(e.clientY - b.top) / b.height * 2 + 1); ray.setFromCamera(mouse, camera); const h = ray.intersectObject(landMesh)[0]; return h ? Math.floor(h.faceIndex / 18) : -1; }
const pickLot = calque => { if (!markers[calque].visible) return null; const h = ray.intersectObject(markers[calque], true)[0]; return h ? h.object.sujets[h.batchId] : null; };
const pickHub = () => pickLot("production"), pickFret = () => pickLot("fret"), pickSite = () => pickLot("sites"), pickFormation = () => pickLot("formation");
// Volume d'un pôle de fret : tonnage de l'année pour un port ou un aéroport, voies de manutention pour un chantier
const detailFret = p => p.m === "port" ? `${fmt(p.v / 1e6, 1)} Mt de marchandises en ${p.a}${p.evp ? " · " + fmt(p.evp) + " EVP" : ""}`
  : p.m === "aeroport" ? `${fmt(p.v)} t de fret et de poste en ${p.a}${p.vc ? " · " + fmt(p.vc) + " vols cargo" : ""}`
  : `${fmt(p.ml / 1000, 1)} km de voies de manutention${p.eng ? " · " + esc(p.eng) : ""}<br>Capacité, pas un tonnage : aucun n'est publié`;
renderer.domElement.addEventListener("pointermove", e => { if (e.pointerType !== "mouse") return; const i = pick(e);
  if (i !== hovered) { hovered = i; hoverBand.set(i < 0 ? [] : ringOf([land[i]], .16 * PS, col(CHARTE("discret")))); renderer.domElement.style.cursor = i < 0 ? "" : "pointer"; }
  const dire = (titre, ...lignes) => { tip.innerHTML = `<b>${titre}</b>${lignes.filter(Boolean).map(l => `<div>${l}</div>`).join("")}`; tip.hidden = false; tip.style.left = Math.min(innerWidth - 270, e.clientX + 16) + "px"; tip.style.top = (e.clientY + 18) + "px"; };
  const touche = markers.terrain.visible && ray.intersectObjects(tuilesTerrain)[0]; if (touche) { let g = touche.object; while (!g.userData.texte) g = g.parent; return dire(g.userData.texte); }
  const formation = pickFormation(); if (formation) return dire(nomFormation(formation), `Pôle de formation · ${fmt(formation.e)} étudiants, rentrée ${formation.a}`, `Universités ${fmt(formation.u)} · écoles ${fmt(formation.ec)} · lycées ${fmt(formation.ly)}`);
  const fret = pickFret(); if (fret) return dire(esc(fret.n), esc(NOM_FRET[fret.m]), detailFret(fret));
  const site = pickSite(); if (site) return dire(esc(site.n), "Site clé en main France 2030");
  const hub = pickHub(); if (hub) return dire(esc(hub.n), `${esc(nomFiliere(hub.f))} · ${fmt(hub.mw)} MW en service`, `${hub.gwh ? fmt(hub.gwh) + " GWh produits sur 12 mois · " : ""}${hub.ni} installation${hub.ni > 1 ? "s" : ""}`);
  const pays = i < 0 && pickPays(); if (i < 0) renderer.domElement.style.cursor = pays && pays.e ? "pointer" : ""; if (pays) return dire(esc(pays.n), esc(ETENDUE_PAYS[pays.e][0].toUpperCase() + ETENDUE_PAYS[pays.e].slice(1)));
  if (i < 0) { tip.hidden = true; return; } const t = land[i], d = DEP[t.dep], A = ADRESSES.filter(a => a.tile === t), zone = zoneObjs.find(o => o.t === t);
  if (A.length) return dire(A.map(a => (ADRESSES.length > 1 ? rang(ADRESSES.indexOf(a)) + " " : "") + esc(a.libelle)).join("<br>"), ...A.filter(a => a.verdict).map(a => esc(a.verdict.phrase)));
  dire(`${esc(d ? d.n : t.dep)} (${esc(t.dep)})`, d && d.rn !== d.n && esc(d.rn), zone && `Zone industrielle de RTE : ${esc(zone.z.n)}${zone.z.a ? `, ${zone.z.a}` : ""}`, esc(lensLine(t, d)), `Altitude moyenne ${t.sansAlt ? "n.d." : fmt(t.alt) + " m"}`); });
renderer.domElement.addEventListener("pointerleave", () => { tip.hidden = true; hovered = -1; hoverBand.set([]); });
// Reprendre la main pendant un vol : la tuile sort quand même
renderer.domElement.addEventListener("pointerdown", e => { down = [e.clientX, e.clientY]; if (vol) { const f = vol.fait ? null : vol.apres; vol = null; if (f) f(); } });
renderer.domElement.addEventListener("pointerup", e => { if (!down || Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 6 || e.button !== 0) return; const i = pick(e); if (i < 0) { const pays = pickPays(); if (pays && pays.e) showPays(pays); return; }
  if (vueMonde) return montrerCarte(land[i].g);
  v3.set(land[i].x, curH[i], land[i].z).project(camera); const k = ADRESSES.findIndex(a => a.tile === land[i] && a.verdict); if (k >= 0) { reagir(k, v3.x); return showVerdict(false, k); }
  jouerSon(sonPrincipal(land[i]), v3.x); ouvrirCase(land[i]); });
document.querySelectorAll(".lens").forEach(b => b.onclick = () => setLens(b.dataset.lens));
const changerHeure = h => { heure = h; soleil(...soleilXZ); poserTuiles(); };
document.getElementById("heureCurseur").oninput = e => changerHeure(+e.target.value);
document.getElementById("heureRaz").onclick = () => changerHeure(null);
// Les touches 1 et 2 ne changent pas de lentille pendant la saisie d'un champ
addEventListener("keydown", e => { if (e.key === "Escape") return fermer(); if (e.target.closest && e.target.closest("input, select, textarea")) return;
  const k = { "1": "decision", "2": "territoire" }[e.key]; if (k) setLens(k); if (e.key === "0") montrerMonde(); });

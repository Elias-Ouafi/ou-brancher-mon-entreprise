// Décision d'une adresse : ce qui bloque passe avant ce qui reste à vérifier, puis avant ce qui n'est pas évalué
const etatGeneral = V => ["obstacle", "attention", "inconnu"].find(etat => [...V.criteres, ...V.tus].some(c => c.etat === etat && c.groupe !== "commun" && (etat !== "inconnu" || c.groupe !== "departage"))) || "ok";
// De 0 (vert) à 1 (rouge) : chaque condition à lever rapproche du rouge, seul un obstacle l'atteint
const gravite = V => { const etat = etatGeneral(V); return etat === "ok" ? 0 : etat === "obstacle" ? 1 : etat === "inconnu" ? .35 : Math.min(.85, .35 + .2 * V.criteres.filter(c => c.etat === "attention" && c.groupe === "condition").length); };
const batimentDe = A => (ADRESSES.find(a => a.tile === A.tile && a.batiment) || {}).batiment;
function allumer(A) { const b = batimentDe(A); if (!b || !A.verdict) return; const g = gravite(A.verdict), s = b.userData.signal; s.cible = ramp(["vert", "soleil", "orange", "obstacle"].map(CHARTE), g); s.alerte = g === 1; }
const zoneUtile = A => A.verdict && zoneObjs.filter(o => o.z.n === A.verdict.zone).sort((a, b) => Math.hypot(a.t.x - A.tile.x, a.t.z - A.tile.z) - Math.hypot(b.t.x - A.tile.x, b.t.z - A.tile.z))[0];
// Case ou adresses choisies : leurs tuiles et celles dont elles dépendent restent au soleil et sautent, de proche en proche ; la brume prend le reste.
let choisies = [], caseChoisie = null; const anneauxLies = [];
function eclairerLiens(ks, seule = null) { choisies = ks; caseChoisie = seule; for (const m of anneauxLies.splice(0)) { scene.remove(m); m.geometry.dispose(); m.material.dispose(); followers.splice(followers.indexOf(m), 1); }
  const foyers = [], cases = new Map();
  for (const A of ks.map(k => ADRESSES[k])) { if (!A.tile || !A.tile.land) continue; allumer(A); cases.set(A.tile, null);
    const lies = [...autourAdresses.values()].filter(G => G.maquette && G.adresses.includes(A) && G.maquette.userData.calque.visible).map(G => [G.t, G.maquette, SOCLES[G.avis]]);
    const zone = markers.zones.visible && zoneUtile(A), site = markers.sites.visible && A.verdict && maquettes.sites.find(g => g.userData.site.id === A.verdict.site);
    if (zone) lies.push([zone.t, null, CHARTE("encre")]); if (site) lies.push([land[site.userData.i], site, SOCLES.atout]);
    for (const [t, g, teinte] of lies) { if (!cases.has(t)) cases.set(t, teinte); if (g) foyers.push([g.position.x, g.position.z, g.userData.pied * 1.05, Math.min(.8, (Math.hypot(g.position.x - A.tile.x, g.position.z - A.tile.z) / R) * .045)]); } }
  if (seule && !cases.has(seule)) cases.set(seule, CHARTE("encre"));
  const lues = seule ? [seule] : ks.map(k => ADRESSES[k].tile).filter(t => t && t.land);
  for (const t of lues) for (const { n } of meilleures(t)) cases.set(n, NOTE[4]);
  for (const [t, teinte] of cases) { foyers.unshift([t.x, t.z, R * .9, -1]); if (!teinte) continue;
    const m = anneauAuSol(R * .84, R * .96, new THREE.MeshBasicMaterial({ color: col(teinte), transparent: true, opacity: .8, side: THREE.DoubleSide, depthWrite: false })); m.position.set(t.x, 0, t.z); m.userData = { i: t.i, dy: .045, anneau: true }; scene.add(m); followers.push(m); poserAuSol(m); anneauxLies.push(m); }
  mise.cartes = new Set([...cases.keys()].map(t => t.g)); mise.nb = Math.min(NB_MAX_FOYERS, foyers.length); const gardes = foyers.slice(0, NB_MAX_FOYERS); gardes.forEach((f, i) => FOYERS.value[i].set(...f));
  const borne = (k, signe) => signe * Math.max(...gardes.map(f => signe * f[k] + f[2])); CADRE_FOYERS.value.set(borne(0, -1), borne(1, -1), borne(0, 1), borne(1, 1)); }
function animerChoix(t, monde) { const actif = mise.nb > 0 && !monde && mise.cartes.has(carte), vers = (v, c) => REDUCED || Math.abs(c - v) < .004 ? c : v + (c - v) * .07;
  // Dans « Décider », le sol garde ses teintes sous la brume : la couleur d'une case y est un constat
  mise.voile = vers(mise.voile, actif ? .8 : 0); mise.sol = VOILE_SOL.value = vers(mise.sol, actif && lens === "territoire" ? .8 : 0);
  mise.brume = vers(mise.brume, actif ? 1 : 0);
  // De très près, la caméra passerait au travers des nappes : elles se dissipent
  BRUME.value = mise.brume * Math.max(0, Math.min(1, (camera.position.distanceTo(controls.target) - 5) / 7)); brume.visible = BRUME.value > 0;
  SEULE.value = +(camera.position.distanceTo(controls.target) > BRUME_LOIN); brume.count = SEULE.value ? 1 : NAPPES;
  const l = Math.hypot(soleilDir[0], soleilDir[2]); SOLEIL_BRUME.value.set(soleilDir[0] / l, soleilDir[2] / l); JOUR.value = .45 + .55 * Math.min(1, sun.intensity / (lumiere.soleil * Math.PI));
  if (!REDUCED) anneauxLies.forEach((m, k) => { m.material.opacity = .45 + .4 * Math.sin(t * 2.4 - k * .7); });
  for (const { batiment: b } of ADRESSES) { const s = b && b.userData.signal; if (!s || !s.cible) continue; const part = REDUCED ? 1 : .05;
    for (const m of s.matieres) { m.color.lerp(s.cible, part); if (m.emissive) { m.emissive.lerp(s.cible, part); m.emissiveIntensity = .7 + (REDUCED ? 0 : .35 * Math.sin(t * (s.alerte ? 6 : 2))); } } } }
// Confettis lancés de l'antenne quand la décision est bonne : des carrés de papier, dont la place ne dépend que de l'âge
const NB_CONFETTIS = 220, DUREE_CONFETTIS = 5; let confettis = null;
function lancerConfettis(A) { const b = batimentDe(A); if (REDUCED || !b) return; if (confettis) finirConfettis();
  const m = new THREE.InstancedMesh(new THREE.PlaneGeometry(.13 * PS, .08 * PS), new THREE.MeshBasicMaterial({ side: THREE.DoubleSide }), NB_CONFETTIS), teintes = ["vert", "feuille", "soleil", "rang3", "rang4", "papier"].map(n => col(CHARTE(n)));
  m.frustumCulled = false; m.raycast = () => {}; m.position.copy(b.position); m.position.y += b.userData.haut; for (let k = 0; k < NB_CONFETTIS; k++) m.setColorAt(k, teintes[k % teintes.length]);
  scene.add(m); confettis = { m, t0: performance.now() / 1000 }; tomberConfettis(confettis.t0); }
const finirConfettis = () => { scene.remove(confettis.m); confettis.m.geometry.dispose(); confettis.m.material.dispose(); confettis.m.dispose(); confettis = null; };
function tomberConfettis(t) { if (!confettis) return; const age = t - confettis.t0; if (age > DUREE_CONFETTIS) return finirConfettis();
  // L'air freine l'élan du départ, puis le papier descend à vitesse constante en se balançant
  const elan = (1 - Math.exp(-age * 2.6)) / 2.6, fin = Math.min(1, (DUREE_CONFETTIS - age) * 1.4);
  for (let k = 0; k < NB_CONFETTIS; k++) { const a = hash(k, 1) * 6.283, v = (2.5 + 6 * hash(k, 2)) * PS, h = (6 + 7 * hash(k, 3)) * PS, w = 3 + 5 * hash(k, 4);
    dummy.position.set(Math.cos(a) * v * elan + .16 * PS * Math.sin(t * w + k), h * elan - 1.15 * PS * age * (.7 + .6 * hash(k, 5)), Math.sin(a) * v * elan + .16 * PS * Math.cos(t * w + k));
    dummy.rotation.set(t * w + k, k, t * w * .7); dummy.scale.setScalar(Math.max(.001, fin)); dummy.updateMatrix(); confettis.m.setMatrixAt(k, dummy.matrix); }
  dummy.rotation.set(0, 0, 0); confettis.m.instanceMatrix.needsUpdate = true; }
// La carte répond au choix d'une adresse par une musique d'ambiance, une par conclusion, et des confettis si rien ne s'oppose
function reagir(k, cote, clic = true) { const A = ADRESSES[k], etat = etatGeneral(A.verdict); eclairerLiens([k]); if (etat === "ok") lancerConfettis(A);
  if (clic || (navigator.userActivation && navigator.userActivation.hasBeenActive)) jouerSon(AMBIANCE[etat], cote); }

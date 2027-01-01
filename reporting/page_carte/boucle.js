// Boucle de rendu
const barre = document.querySelector(".topbar");
function resize() { document.documentElement.style.setProperty("--haut", barre.offsetHeight + "px"); renderer.setSize(innerWidth, innerHeight); tuile3d.taille = 0; camera.aspect = innerWidth / innerHeight; camera.updateProjectionMatrix(); }
addEventListener("resize", resize); resize();
// Une puce lente ne tient pas le débit en pleine résolution : elle baisse par paliers pendant un mouvement, où la perte de netteté ne se
// voit pas, et revient dès l'arrêt. Chaque mouvement retente un palier au-dessus : un ralentissement passager ne pénalise pas la suite
const FINESSE_MAX = Math.min(devicePixelRatio, 2), IMAGE_LENTE = 22, vueAvant = new THREE.Vector3(); let finesse = 1, finesseMouvement = 1, dernier = 0, duree = 16, bouge = 0, attente = 0, toutReposer = true, ombresEnRetard = false, imageOmbre = 0;
function adapterFinesse(ms) { const dt = ms - dernier, enMouvement = ms - bouge < 250; dernier = ms;
  if (vol || camera.position.distanceToSquared(vueAvant) > 1e-6) { if (!enMouvement) { finesseMouvement = Math.min(1, finesseMouvement + .1); duree = 16; attente = 8; } bouge = ms; } vueAvant.copy(camera.position);
  // Un onglet revenu au premier plan rend une durée qui ne dit rien de la puce
  if (enMouvement && dt < 250) { duree += (dt - duree) * .2; if (attente) attente--; else if (duree > IMAGE_LENTE && finesseMouvement > .6) { finesseMouvement = Math.max(.6, finesseMouvement - .1); attente = 8; } }
  const voulue = enMouvement ? finesseMouvement : 1; if (voulue !== finesse) { finesse = voulue; renderer.setPixelRatio(FINESSE_MAX * finesse); } }
function tick(ms) {
  const t = ms / 1000; adapterFinesse(ms);
  if (animating) { let moving = false, hauteursBougees = false; const bougees = [];
    for (let i = 0; i < land.length; i++) { if (t < depart[i]) { moving = true; continue; }
      // La case saute au passage du front, ses maquettes avec elle
      let change = false; const h = curH[i]; if (!passe[i]) { passe[i] = 1; curH[i] += .42 * PS; }
      const dh = tgtH[i] - curH[i]; if (Math.abs(dh) > .003) { curH[i] += dh * .12; moving = true; } else curH[i] = tgtH[i];
      if (curH[i] !== h) relief = true;
      for (let j = 0; j < 3; j++) { const q = i * 3 + j, dc = tgtC[q] - curC[q]; if (dc !== 0) teintes = true; if (Math.abs(dc) > .002) { curC[q] += dc * .14; moving = true; } else curC[q] = tgtC[q]; if (dc !== 0) change = true; }
      if (curH[i] !== h) hauteursBougees = change = true; if (change) bougees.push(i); }
    if (toutReposer) touchees.fill(1); else toucher(bougees); if (hauteursBougees) majRelief(); if (teintes) { teintes = false; majCouleurs(); }
    [regionBand, depBand, selBand, hoverBand, adresseBand].forEach(b => b.update()); animating = moving; }
  // Un ruban couvre plusieurs cases : il se repose toujours
  const aReposer = g => toutReposer || g.userData.cases || touchees[g.userData.i];
  if (relief) for (const g of followers) if (aReposer(g)) poserAuSol(g);
  if (!REDUCED) TEMPS.value = t % 1000;
  const distVue = camera.position.distanceTo(controls.target);
  for (const g of followers) { const u = g.userData; g.position.y = u.y + (u.dy || 0);
    // Seules les maquettes affichées et proches du regard s'animent
    if (u.mobiles && u.mobiles.length && !REDUCED && distVue < 110 && (!u.calque || u.calque.visible) && Math.hypot(g.position.x - controls.target.x, g.position.z - controls.target.z) < distVue * 1.3) for (const o of u.mobiles) { mouvoir(o, t + (u.ph || 0) * 9); poser(o); }
    if (u.pollen && !REDUCED) { g.rotation.y = t * .16; g.position.y += .14 * Math.sin(t * .9); }
    if (u.ring && !REDUCED) { const s = 1 + ((t * .6) % 1) * .35; g.scale.set(s, 1, s); draper(g); g.material.opacity = .85 * (1 - (t * .6) % 1); } }
  // La vague met plus d'une minute à atteindre l'outre-mer : seules les images où une case a bougé reposent maquettes et ombres
  if (relief) { for (const l of Object.values(maquettes)) for (const g of l) if (aReposer(g)) poser(g); relief = toutReposer = false; ombresEnRetard = true; }
  // Une ombre en retard de deux images ne se voit pas sur une case qui saute ; la refaire à chaque image prenait un tiers du temps
  if (ombresEnRetard && (!animating || !(imageOmbre++ % 3))) { ombresEnRetard = false; renderer.shadowMap.needsUpdate = true; }
  if (vol) { const k = Math.min(1, (ms - vol.t0) / vol.d), e = k * k * k * (k * (6 * k - 15) + 10), a = vol.fromA.clone().lerp(vol.toA, e).normalize();
    // Distance géométrique : du monde à la case, la plongée garde la même allure à l'œil
    controls.target.lerpVectors(vol.fromT, vol.toT, e); camera.position.copy(controls.target).addScaledVector(a, vol.d0 * Math.pow(vol.d1 / vol.d0, e));
    if (!vol.fait && vol.apres && k >= vol.devance && k < 1) { vol.fait = true; vol.apres(); }
    if (k >= 1) { const f = vol.fait ? null : vol.apres; vol = null; if (f) f(); } }
  const tg = controls.target; tg.x = Math.max(bounds.x0, Math.min(bounds.x1, tg.x)); tg.z = Math.max(bounds.z0, Math.min(bounds.z1, tg.z));
  if (tuilesHoraire.length && !(imageHoraire++ & 7)) { const v = !GR[carte].code && tuilesHoraire.some(t => t.g === carte && Math.hypot(t.x - tg.x, t.z - tg.z) < 12);
    if (v !== corseVue) { corseVue = v; soleil(...soleilXZ); poserTuiles(); } }
  controls.update(); const dist = camera.position.distanceTo(tg); cadrer(dist); cadrerOmbres(tg, dist); choisirDetail(); placerVilles(dist > SEUIL_MONDE); renderer.render(scene, camera);
  const monde = dist > SEUIL_MONDE; if (monde !== vueMonde) { vueMonde = monde; majLegende(); teinterPays(monde); }
  animerChoix(t, monde); tomberConfettis(ms / 1000);
  if (!monde) { const gi = emprises.findIndex(e => tg.x >= e.x0 && tg.x <= e.x1 && tg.z >= e.z0 && tg.z <= e.z1); if (gi >= 0) suivreCarte(gi); }
  animerTuile(t);
  requestAnimationFrame(tick);
}
setLens(lens); secherTerre();
// Ouverture sur le monde ; avec une adresse, plongée jusqu'à sa case, sautée quand la démo en ligne rouvre une vue
montrerMonde(true); cadrer(DISTANCE_MONDE);
if (!adresseTile) { ficheVide(); setTimeout(() => lancerVague(mondeCentre.x, mondeCentre.z), 400); }
else if (!VERDICT) showDep(DATA.adresse.departement, adresseTile);
if (PLUSIEURS) { if (REDUCED) vueAdresses(true); else { showCote(); setTimeout(() => vueAdresses(false, 2400), 700); } }
else if (adresseTile) { if (REDUCED || window.VUE_RECUE) vueAdresse(true); else { if (VERDICT) showVerdict(true); setTimeout(() => VERDICT ? vueAdresse(false, 2400) : allerA(adresseTile.x, adresseTile.z, 26, false, { duree: 2400, apres: sortirTuile, devance: .78 }), 700); } }
// Les programmes se compilent ensemble, page réactive, avant la première image
renderer.compileAsync(scene, camera).then(() => requestAnimationFrame(ms => { tick(ms);
  // Ceux de la tuile de la fiche suivent la première image : compilés à son arrivée, ils figeaient la page une demi-seconde
  setTimeout(() => { if (tuile3d.active) return; montrerTuile(adresseTile && adresseTile.land ? adresseTile : land[0]); cacherTuile(); tuile3d.renderer.compileAsync(tuile3d.scene, tuile3d.camera); }); }));

const v3 = new THREE.Vector3();
// La tuile de l'encart : un îlot détaillé calculé pour cette seule case à l'ouverture, jamais pour toute la carte.
// Le décor (parcelles, chemin, arbres) est figuratif ; couleur, relief et maquettes viennent des données de la case
const tuile3d = { el: $("tuile3d"), renderer: null, scene: new THREE.Scene(), camera: new THREE.PerspectiveCamera(26, 1, .1, 200), groupe: null, jetables: [], decor: null, mobiles: [], taille: 0, active: false };
tuile3d.scene.add(new THREE.HemisphereLight(col("#dcebf3"), col("#6a5a42"), .5 * Math.PI)); tuile3d.scene.onBeforeRender = () => { PEINTURE.envMapIntensity = .25; GRAIN.value = 1; VOILE.value = NB_FOYERS.value = 0; };
const soleilTuile = new THREE.DirectionalLight(col("#ffe8c4"), 1.3 * Math.PI); soleilTuile.position.set(-3 * R, 6 * R, 3.4 * R); soleilTuile.castShadow = true; soleilTuile.shadow.mapSize.set(2048, 2048); soleilTuile.shadow.radius = 2.5; soleilTuile.shadow.normalBias = .006 * R; soleilTuile.shadow.bias = -.0001;
Object.assign(soleilTuile.shadow.camera, { left: -2 * R, right: 2 * R, top: 2.4 * R, bottom: -2.4 * R, near: .1, far: 14 * R }); tuile3d.scene.add(soleilTuile, soleilTuile.target);
const copie = g => { const c = new THREE.Group(); c.position.copy(g.position); c.rotation.copy(g.rotation); c.scale.copy(g.scale); for (const o of g.children) if (o.name !== "assise") { const d = o.clone(); d.mouvement = o.mouvement; d.origine = o.origine; c.add(d); }
  const parPiece = new Map(); for (const s of g.userData.semis || []) parPiece.set(s.nom, [...(parPiece.get(s.nom) || []), s]);
  for (const [nom, liste] of parPiece) { const m = lotSemis(lotsSemis.get(nom)[1].geometry, liste.length); m.count = liste.length; liste.forEach((s, k) => { m.setMatrixAt(k, s.matrice); m.setColorAt(k, s.couleur); }); tuile3d.jetables.push(m); c.add(m); } return c; };
function cacherTuile() { tuile3d.el.hidden = true; tuile3d.active = false; }
const ondule = (x, z) => bruit(x, z) * .6 + bruit(x * 2.1 + 7, z * 2.1 + 3) * .28 + bruit(x * 4.3 + 1, z * 4.3 + 9) * .12;
const lisse = (a, b, x) => { const k = Math.max(0, Math.min(1, (x - a) / (b - a))); return k * k * (3 - 2 * k); };
// 1 sur le bord de l'hexagone, dont les sommets sont sur l'axe z comme ceux des cases
const horsHex = (x, z) => Math.max(...[30, 90, 150].map(a => Math.abs(x * Math.sin(a * Math.PI / 180) + z * Math.cos(a * Math.PI / 180)))) / (R * Math.cos(Math.PI / 6));
const srgb = c => "#" + c.getHexString();
// Le sol peint : parcelles en plaine, roche en altitude, dalles sous les maquettes et un chemin qui les dessert
function solTuile(t, dalles, chemin) { const N = 1024, cv = document.createElement("canvas"); cv.width = cv.height = N; const c = cv.getContext("2d"), px = v => (v + R) / (2 * R) * N, pas = N / (2 * R); let n = 0, alea = () => hash(t.c + ++n * .37, t.r + n * .11);
  // Verts plus francs que sur la carte : le rendu peint de Terra Nil, à l'échelle de la seule tuile
  const vive = t.biome.clone().offsetHSL(0, .14, .035); c.fillStyle = srgb(vive); c.fillRect(0, 0, N, N);
  if (t.alt < 600) { const cote = .46 * R * pas; c.save(); c.translate(N / 2, N / 2); c.rotate(alea() * 1.2);
    for (let i = -4; i <= 4; i++) for (let j = -4; j <= 4; j++) { const v = alea(), teinte = vive.clone(); if (t.alt < 300 && !MEDITERRANEE.has(t.dep) && v < .22) teinte.lerp(col("#d3bf6b"), .75); else teinte.offsetHSL((alea() - .5) * .04, (alea() - .5) * .12, (v - .5) * .13);
      c.fillStyle = srgb(teinte); c.fillRect(i * cote, j * cote, cote, cote * (.8 + alea() * .4));
      c.strokeStyle = "rgba(40,50,20,.07)"; c.lineWidth = 2; for (let k = 1; k < 8; k++) { c.beginPath(); c.moveTo(i * cote + k * cote / 8, j * cote); c.lineTo(i * cote + k * cote / 8, j * cote + cote); c.stroke(); }
      c.strokeStyle = "rgba(38,66,28,.55)"; c.lineWidth = 3.5; c.strokeRect(i * cote, j * cote, cote, cote); }
    c.restore(); }
  for (let k = 0; k < 5200; k++) { c.fillStyle = alea() < .5 ? "rgba(255,250,210,.05)" : "rgba(22,40,18,.07)"; c.beginPath(); c.arc(alea() * N, alea() * N, 1 + alea() * 7, 0, 7); c.fill(); }
  // Touches de pinceau, puis fleurs en massifs là où le bruit le veut
  c.lineCap = "round"; for (let k = 0; k < 1500; k++) { const x = alea() * N, y = alea() * N, a = alea() * 6.283, l = 8 + alea() * 26; c.strokeStyle = srgb(vive.clone().offsetHSL((alea() - .5) * .05, 0, (alea() - .5) * .16)); c.globalAlpha = .35; c.lineWidth = 2 + alea() * 5; c.beginPath(); c.moveTo(x, y); c.quadraticCurveTo(x + Math.cos(a) * l, y + Math.sin(a) * l, x + Math.cos(a + .6) * l * 1.5, y + Math.sin(a + .6) * l * 1.5); c.stroke(); }
  c.globalAlpha = 1; const FLEURS = ["#f6d44a", "#f58fb0", "#ffffff", "#b58df0", "#f28a3c"];
  if (t.altMax < 2300) for (let k = 0; k < 2200; k++) { const x = alea() * N, y = alea() * N; if (bruit(x / 90 + t.c, y / 90 + t.r) < .6) continue; c.fillStyle = FLEURS[Math.floor(bruit(x / 140 + t.r, y / 140 + t.c) * 9) % 5]; c.beginPath(); c.arc(x, y, 1.6 + alea() * 2.6, 0, 7); c.fill(); }
  if (t.alt >= 900) for (let k = 0; k < 90; k++) { const x = alea() * N, y = alea() * N, r = 12 + alea() * 46, g = c.createRadialGradient(x, y, 0, x, y, r); g.addColorStop(0, t.alt >= 1600 && alea() < .35 ? "rgba(244,246,247,.75)" : "rgba(130,125,115,.5)"); g.addColorStop(1, "rgba(130,125,115,0)"); c.fillStyle = g; c.fillRect(x - r, y - r, 2 * r, 2 * r); }
  const trait = (couleur, l) => { c.strokeStyle = couleur; c.lineWidth = l * pas; c.lineCap = c.lineJoin = "round"; c.beginPath(); chemin.forEach((p, k) => c[k ? "lineTo" : "moveTo"](px(p.x), px(p.z))); c.stroke(); };
  trait("#8c806a", .085 * R); trait("#d9cfb6", .06 * R);
  // Dalle hexagonale, tournée comme le socle qu'elle porte
  for (const d of dalles) for (const [teinte, r] of [["rgba(60,50,35,.25)", d.r + .055 * R], ["#dcd7c8", d.r + .03 * R]]) { c.fillStyle = teinte; c.beginPath(); for (let k = 0; k < 6; k++) c.lineTo(px(d.x + Math.sin(k * Math.PI / 3) * r), px(d.z + Math.cos(k * Math.PI / 3) * r)); c.fill(); }
  const tex = new THREE.CanvasTexture(cv); tex.colorSpace = THREE.SRGBColorSpace; tex.anisotropy = 4; return tex; }
const SOL_SEC = col("#d3b98b"), SOL_VIF = new THREE.Color(1, 1, 1), matricePousse = new THREE.Object3D();
function animerPousse(age) { const ressort = u => { const k = Math.min(1, u); return k <= 0 ? 0 : 1 + 2.2 * Math.pow(k - 1, 3) + 1.2 * Math.pow(k - 1, 2); };
  tuile3d.plateau.material.color.copy(SOL_SEC).lerp(SOL_VIF, Math.min(1, age / 1.1));
  for (const [m, liste] of tuile3d.pousse) { liste.forEach((o, n) => { const s = ressort((age - .15 - Math.hypot(o.x, o.z) / R * .75) / .65);
      matricePousse.position.set(o.x, o.sol + (o.y - o.sol) * s, o.z); matricePousse.rotation.set(0, o.ry || 0, 0); matricePousse.scale.set(o.sx * s + 1e-4, o.sy * s + 1e-4, o.sx * s + 1e-4); matricePousse.updateMatrix(); m.setMatrixAt(n, matricePousse.matrix); }); m.instanceMatrix.needsUpdate = true; }
  if (age > 2.2) tuile3d.fini = true; }
// La fiche et la carte dessinent la même tuile : mêmes maquettes aux mêmes places, même sol et mêmes arbres
function planTuile(t) { const portees = [...Object.values(maquettes).flat(), ...tuilesTerrain].filter(o => o.userData.i === t.i); for (const a of ADRESSES) if (a.tile === t && a.batiment) portees.unshift(a.batiment);
  const dalles = portees.map(o => ({ x: o.position.x - t.x, z: o.position.z - t.z, r: o.scale.x * .5 }));
  const angle = hash(t.r, t.c) * 6.283, bord = a => ({ x: Math.sin(a) * R, z: Math.cos(a) * R }), dep = dalles[0] || bord(angle + Math.PI), fin = bord(angle), mi = { x: (dep.x + fin.x) / 2 + (hash(t.c, 3) - .5) * R * .7, z: (dep.z + fin.z) / 2 + (hash(t.r, 5) - .5) * R * .7 };
  const chemin = Array.from({ length: 21 }, (_, n) => { const u = n / 20, v = 1 - u; return { x: v * v * dep.x + 2 * u * v * mi.x + u * u * fin.x, z: v * v * dep.z + 2 * u * v * mi.z + u * u * fin.z }; });
  return { portees, dalles, chemin }; }
function vegetationTuile(t, dalles, chemin, sol) {
  const feuilles = [], sapins = [], cailloux = [], libre = (x, z) => horsHex(x, z) < (avecAdresse.has(t.i) ? .8 : .93) && dalles.every(d => Math.hypot(x - d.x, z - d.z) > d.r * 1.08) && chemin.every(q => Math.hypot(x - q.x, z - q.z) > .09 * R);
  const haut = t.alt > 900, garrigue = MEDITERRANEE.has(t.dep);
  for (let n = 0, poses = 0; n < 260 && poses < (t.alt > 1700 ? 12 : garrigue ? 22 : 46); n++) { const a = hash(n * .73 + t.c, t.r) * 6.283, d = Math.sqrt(hash(t.c, n * 1.31 + t.r)) * R, x = Math.sin(a) * d, z = Math.cos(a) * d;
    if (!libre(x, z) || bruit(x / R * 2.4 + t.r, z / R * 2.4 + t.c) < .42) continue; poses++;
    const y = sol(x, z), s = (.13 + hash(n, t.r) * .11) * R, teinte = col(haut ? "#2c6a3a" : garrigue ? "#8f9f42" : hash(n, 7) < .3 ? "#7fb23c" : "#3f8a3f").offsetHSL(0, 0, (hash(x, z) - .5) * .09);
    if (haut || (!garrigue && hash(n, 11) < .16)) sapins.push({ x, y, z, sol: y, sx: s * .95, sy: s * 1.2, ry: hash(n, 2) * 6, c: teinte });
    else feuilles.push({ x, y, z, sol: y, sx: s * 1.05, sy: s * 1.05, ry: hash(n, 2) * 6, c: teinte }); }
  for (let n = 0; n < (t.alt >= 600 ? 26 : 7); n++) { const a = hash(n, t.c) * 6.283, d = Math.sqrt(hash(t.r, n)) * R * .9, x = Math.sin(a) * d, z = Math.cos(a) * d; if (!libre(x, z)) continue; const s = (.035 + hash(n, 4) * .06) * R; cailloux.push({ x, y: sol(x, z), z, sx: s, sy: s * .7, ry: hash(n, 5) * 6, c: col("#8b877c").offsetHSL(0, 0, (hash(n, 6) - .5) * .1) }); }
  return { feuilles, sapins, cailloux, garrigue }; }
const peinturesAdresses = new Map();
const peintureAdresse = t => { if (!peinturesAdresses.has(t.i)) { const { dalles, chemin } = planTuile(t); peinturesAdresses.set(t.i, solTuile(t, dalles, chemin)); } return peinturesAdresses.get(t.i); };
// Le décor de la tuile de l'adresse, posé sur sa case : le sol épouse le relief, les arbres suivent la case
function decorerCase(t) { const { dalles, chemin } = planTuile(t), sol = new THREE.PlaneGeometry(2 * R, 2 * R, 48, 48), p = sol.attributes.position, uv = sol.attributes.uv; sol.rotateX(-Math.PI / 2);
  for (let n = 0; n < p.count; n++) { let x = p.getX(n), z = p.getZ(n); const s = horsHex(x, z) / .985; if (s > 1) { x /= s; z /= s; } p.setXYZ(n, x, 0, z); uv.setXY(n, x / (2 * R) + .5, .5 - z / (2 * R)); }
  const m = new THREE.Mesh(sol, new THREE.MeshStandardMaterial({ map: peintureAdresse(t), roughness: .95, polygonOffset: true, polygonOffsetFactor: -1, polygonOffsetUnits: -1 })); m.receiveShadow = true; m.frustumCulled = false; m.position.set(t.x, 0, t.z); m.userData = { i: t.i, dy: .012, anneau: true }; markers.decor.add(m); followers.push(m);
  const g = new THREE.Group(), v = vegetationTuile(t, dalles, chemin, () => 0); g.position.set(t.x, 0, t.z); g.userData = { i: t.i }; markers.decor.add(g); followers.push(g);
  for (const [geo, liste] of [[CONIFERE.pres, v.sapins], [(v.garrigue ? OLIVIER : FEUILLU).pres, v.feuilles], [ROCHER.pres, v.cailloux]]) { const lot = instanced(geo, null, liste, g); lot.material = PEINTURE; lot.receiveShadow = true; } }
function montrerTuile(t) {
  if (!tuile3d.renderer) { tuile3d.renderer = new THREE.WebGLRenderer({ canvas: tuile3d.el, antialias: true, alpha: true }); tuile3d.renderer.toneMapping = THREE.CustomToneMapping; tuile3d.renderer.setClearColor(0, 0); tuile3d.renderer.setPixelRatio(Math.min(devicePixelRatio, 2)); tuile3d.renderer.shadowMap.enabled = true; tuile3d.renderer.shadowMap.type = THREE.PCFShadowMap; }
  if (tuile3d.groupe) { tuile3d.scene.remove(tuile3d.groupe); tuile3d.jetables.forEach(o => o.dispose()); tuile3d.jetables = []; tuile3d.decor.traverse(o => { if (o.material && o.material !== PEINTURE) o.material.dispose(); }); }
  const g = tuile3d.groupe = new THREE.Group(), decor = tuile3d.decor = new THREE.Group(), H = R * 1.05 + t.baseH * .2; g.add(decor);
  const { portees, dalles, chemin } = planTuile(t), adresse = avecAdresse.has(t.i);
  for (const o of portees) { const c = copie(o); c.position.set(o.position.x - t.x, H + (o.userData.levee || 0) * o.scale.y, o.position.z - t.z); c.traverse(m => { if (m.isMesh) m.castShadow = m.receiveShadow = true; }); g.add(c); }
  // Relief qui s'efface au bord et sous les dalles : les maquettes restent posées et les flancs raccordés
  const ampleur = adresse ? 0 : R * (.13 + .55 * Math.min(1, t.alt / 1800)), sol = (x, z) => { const a = lisse(.8, 1, horsHex(x, z)), b = Math.min(1, ...dalles.map(d => lisse(d.r, d.r * 1.45, Math.hypot(x - d.x, z - d.z)))); return H + ampleur * (ondule(x / R * 1.7 + t.c, z / R * 1.7 + t.r) - .42) * (1 - a) * b; };
  const dessus = new THREE.PlaneGeometry(2 * R, 2 * R, 84, 84); dessus.rotateX(-Math.PI / 2); const p = dessus.attributes.position, uv = dessus.attributes.uv;
  for (let n = 0; n < p.count; n++) { let x = p.getX(n), z = p.getZ(n); const s = horsHex(x, z); if (s > 1) { x /= s; z /= s; } p.setXYZ(n, x, sol(x, z), z); uv.setXY(n, x / (2 * R) + .5, .5 - z / (2 * R)); }
  dessus.computeVertexNormals();
  const peinture = adresse ? peintureAdresse(t) : solTuile(t, dalles, chemin), plateau = new THREE.Mesh(dessus, new THREE.MeshStandardMaterial({ map: peinture, roughness: .95 })); plateau.receiveShadow = true; decor.add(plateau);
  // Dessous en îlot : le modèle descend de 1,3 sous le dessus, étiré jusqu'à la pointe
  const ilot = new THREE.Group(); ilot.position.y = H; ilot.scale.set(R, (H + .18 * R) / 1.3, R); decor.add(ilot); tuile3d.jetables.push(dessus, ...(adresse ? [] : [peinture]));
  for (const { teinte, geo } of PIECES.get("ilot")) { const m = new THREE.Mesh(geo, roche(new THREE.MeshStandardMaterial({ vertexColors: true, roughness: .95, side: THREE.DoubleSide, ...(teinte.startsWith("accent") && { color: t.biome }) }), 6)); m.receiveShadow = true; ilot.add(m); }
  const { feuilles, sapins, cailloux, garrigue } = vegetationTuile(t, dalles, chemin, sol);
  // Les arbres poussent depuis le centre à l'ouverture, le sol sec reverdit sous eux
  const semis = (geo, liste) => { const m = instanced(geo, null, liste, decor); m.material = PEINTURE; return [m, liste]; };
  tuile3d.pousse = [semis(CONIFERE.pres, sapins), semis((garrigue ? OLIVIER : FEUILLU).pres, feuilles)]; semis(ROCHER.pres, cailloux);
  tuile3d.plateau = plateau; tuile3d.t0 = performance.now() / 1000; tuile3d.fini = REDUCED; if (!REDUCED) animerPousse(0);
  const pollen = tuile3d.pollen = nuagePollen(46, R * .95, R * .95, .07); pollen.position.y = H + .05; decor.add(pollen); tuile3d.jetables.push(pollen.geometry);
  for (const { geo, poses } of MASSIFS) for (const o of poses) if (o.t === t) { const m = new THREE.Mesh(geo, roche(new THREE.MeshStandardMaterial({ vertexColors: true, roughness: .95 }), 7)), e = nCase[t.i] ? 1 : .72; m.position.set(o.x - t.x, H, o.z - t.z); m.rotation.y = o.ry; m.scale.set(o.sx * e, o.sy * e, o.sx * e); m.castShadow = m.receiveShadow = true; decor.add(m); }
  tuile3d.mobiles = []; g.traverse(o => { if (o.name === "mobile") tuile3d.mobiles.push(o); });
  tuile3d.scene.add(g); g.rotation.y = 0; soleilTuile.target.position.set(0, H * .7, 0);
  const boite3 = new THREE.Box3().setFromObject(g), c = boite3.getCenter(new THREE.Vector3()), r = boite3.getBoundingSphere(new THREE.Sphere()).radius;
  tuile3d.camera.position.set(c.x, c.y + r * 2.2, c.z + r * 3.3); tuile3d.camera.lookAt(c); tuile3d.camera.far = r * 12; tuile3d.camera.updateProjectionMatrix();
  tuile3d.el.hidden = false; tuile3d.active = true; tuile3d.taille = 0; tuile3d.el.style.transition = "none"; tuile3d.el.style.transform = "none"; tuile3d.el.style.opacity = 1; }
// Une seule scène tourne : la voisine est une image, prise une fois avant de montrer la case choisie
const photosVoisines = new Map();
function montrerPaire(t) { const img = $("voisine"); if (img) { const n = meilleures(t)[0].n; if (!photosVoisines.has(n)) { montrerTuile(n); photosVoisines.set(n, photo(300)); } img.src = photosVoisines.get(n); }
  tuile3d.el.classList.toggle("estompee", !!img); montrerTuile(t); }
// Le canevas suit sa place dans l'encart ; il reste hors de l'encart pour pouvoir y voler depuis la carte
function animerTuile(t) { if (!tuile3d.active) return; const place = $("tuilePlace"); if (!place) return cacherTuile();
  const b = place.getBoundingClientRect(), n = Math.round(Math.min(b.width, b.height)); tuile3d.el.hidden = !n; if (!n) return;
  // Une fois l'arrivée jouée, sa rotation lente se contente d'une image sur deux : elle coûtait un quart du débit
  const retaillee = n !== tuile3d.taille, passee = tuile3d.fini && !retaillee && (tuile3d.impaire = !tuile3d.impaire);
  if (retaillee) { tuile3d.taille = n; tuile3d.renderer.setSize(n, n, false); tuile3d.el.style.width = tuile3d.el.style.height = n + "px"; }
  tuile3d.el.style.left = b.left + (b.width - n) / 2 + "px"; tuile3d.el.style.top = b.top + (b.height - n) / 2 + "px";
  // Le canevas ne dépasse pas de l'encart quand celui-ci défile
  const cadre = (place.closest(".corps") || cityEl).getBoundingClientRect(); tuile3d.el.style.clipPath = `inset(${Math.max(0, cadre.top - b.top)}px 0 ${Math.max(0, b.bottom - cadre.bottom)}px 0)`;
  if (passee) return;
  if (!REDUCED) { tuile3d.groupe.rotation.y = t * .22; for (const o of tuile3d.mobiles) mouvoir(o, t); tuile3d.pollen.rotation.y = -t * .5; tuile3d.pollen.material.opacity = .65 + .3 * Math.sin(t * 1.3); if (!tuile3d.fini) animerPousse(performance.now() / 1000 - tuile3d.t0); }
  tuile3d.renderer.render(tuile3d.scene, tuile3d.camera); }
// Effet de zoom : le canevas part de la case à l'écran et vient se ranger à gauche du résumé
function sortirTuile() { if (!adresseTile) return; if (tuileLevee !== adresseTile) { tuileLevee = adresseTile; setLens(lens); lancerVague(adresseTile.x, adresseTile.z); }
  const info = $("tuileInfo"); if (!VERDICT || !info) return;
  reagir(0, 0, false);
  montrerPaire(adresseTile); animerTuile(0); const b = tuile3d.el.getBoundingClientRect();
  v3.set(adresseTile.x, adresseTile.baseH, adresseTile.z).project(camera);
  const cx = (v3.x + 1) / 2 * innerWidth, cy = (1 - v3.y) / 2 * innerHeight;
  info.classList.remove("attente");
  if (REDUCED) return;
  tuile3d.el.style.transform = `translate(${cx - b.left - b.width / 2}px, ${cy - b.top - b.height / 2}px) scale(.16)`; tuile3d.el.style.opacity = .4; tuile3d.el.getBoundingClientRect();
  tuile3d.el.style.transition = "transform 1s cubic-bezier(.2,.8,.2,1), opacity .4s"; tuile3d.el.style.transform = "none"; tuile3d.el.style.opacity = 1; }

for (const t of tuilesAdresses) if (t.land) decorerCase(t);

const hexGeo = new THREE.CylinderGeometry(R * .97, R * .97, 1, 6); hexGeo.translate(0, .5, 0);
const dummy = new THREE.Object3D();
const curH = new Float32Array(land.length), tgtH = new Float32Array(land.length), curC = new Float32Array(land.length * 3), tgtC = new Float32Array(land.length * 3);
land.forEach((t, i) => { t.i = i; curH[i] = tgtH[i] = t.baseH; t.biome.toArray(curC, i * 3); t.biome.toArray(tgtC, i * 3); });

// Relief continu : un maillage pour toute la terre, aux sommets partagés entre cases. Le plateau d'une case a sa hauteur
// (celle que suivent maquettes et bandes), un talus le relie aux voisines ; un sommet prend la moyenne des trois cases qui le touchent, la mer
// comptant pour 0,12 et une terre voisine pour 0,45 : la pente va de case en case sans marche, les cases restent des
// aplats de couleur cernés d'un filet
const HAUT_MER = .12, HAUT_VOISIN = .45, PLATEAU = .76, FLOTS = 162;
const voisines = land.map(t => [0, 1, 2, 3, 4, 5].map(k => nb(t, k)));
const idCoin = new Map(), coinXZ = [], coinDe = new Int32Array(land.length * 6);
land.forEach((t, i) => { for (let k = 0; k < 6; k++) { const a = Math.PI / 3 * k, x = t.x + R * Math.sin(a), z = t.z + R * Math.cos(a), cle = Math.round(x * 200) + "," + Math.round(z * 200);
  let id = idCoin.get(cle); if (id === undefined) { id = coinXZ.length; idCoin.set(cle, id); coinXZ.push([x, z]); } coinDe[i * 6 + k] = id; } });
const hCoin = new Float32Array(coinXZ.length), nCoin = new Float32Array(coinXZ.length * 3);
const hVoisine = n => !n ? HAUT_MER : n.land ? curH[n.i] : n.fog ? HAUT_VOISIN : HAUT_MER;
const sommets = new Float32Array(land.length * FLOTS), normales = new Float32Array(land.length * FLOTS), couleurs = new Float32Array(land.length * FLOTS), champs = new Float32Array(land.length * FLOTS / 3);
const geoTerre = new THREE.BufferGeometry();
geoTerre.setAttribute("position", new THREE.BufferAttribute(sommets, 3)); geoTerre.setAttribute("normal", new THREE.BufferAttribute(normales, 3)); geoTerre.setAttribute("color", new THREE.BufferAttribute(couleurs, 3)); geoTerre.setAttribute("champ", new THREE.BufferAttribute(champs, 1));
const landMesh = new THREE.Mesh(geoTerre, new THREE.MeshStandardMaterial({ vertexColors: true, roughness: .85, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 }));
// Une parcelle ou une roche qui ne se voit pas n'est pas calculée : ce sol couvre l'écran
// Sol peint : deux échelles de bruit dans la teinte, sans texture à charger. Atténué dans « Décider », où la couleur est un constat.
// « Territoire » y ajoute des parcelles cultivées en plaine (décor, pas une donnée) et la roche nue des talus
const PEINT = { value: 0 };
landMesh.material.onBeforeCompile = sh => { sh.uniforms.peint = PEINT;
  sh.vertexShader = sh.vertexShader.replace("#include <common>", "#include <common>\nvarying vec2 vSol; attribute float champ; varying float vChamp, vPente;").replace("#include <begin_vertex>", "#include <begin_vertex>\nvSol = position.xz; vChamp = champ; vPente = 1. - normal.y;");
  sh.fragmentShader = sh.fragmentShader.replace("#include <common>", `#include <common>
uniform float peint; varying vec2 vSol; varying float vChamp, vPente;
${BRUIT}
vec3 parcelle(vec2 p, vec3 fond, float net) { vec2 i = floor(p), ici = vec2(0); float d1 = 9., d2 = 9.;
  for (int a = -1; a <= 1; a++) for (int b = -1; b <= 1; b++) { vec2 c = i + vec2(a, b), q = c + .15 + .7 * vec2(alea(c + 31.), alea(c + 77.)) - p; float d = abs(q.x) + abs(q.y) * 1.15; if (d < d1) { d2 = d1; d1 = d; ici = c; } else d2 = min(d2, d); }
  float h = alea(ici + 11.), an = alea(ici + 5.) * 3.14;
  vec3 c = h < .24 ? vec3(.62, .46, .1) : h < .36 ? vec3(.33, .19, .075) : h < .62 ? vec3(.2, .36, .06) : h < .8 ? vec3(.36, .46, .09) : fond;
  c *= 1. + .16 * net * sin(dot(p, vec2(cos(an), sin(an))) * 62.); return mix(vec3(.07, .15, .035), c, mix(1., smoothstep(.03, .1, d2 - d1), .4 + .6 * net)); }`)
    .replace("#include <color_fragment>", "#include <color_fragment>\ndiffuseColor.rgb *= 1. + peint * ((grain(vSol * 1.7 + 500.) - .5) * .34 + (grain(vSol * 6. + 900.) - .5) * .24);\nif (peint > .5) { vec2 fin = mat2(23., 14., -14., 23.) * vSol + 1300.; float lu = net(fin); if (lu > 0.) diffuseColor.rgb *= 1. + lu * (grain(fin) - .5) * .22;\n  vec2 p = vSol * 3. + 300.; float fines = 1. - smoothstep(.02, .12, fwidth(p.x) + fwidth(p.y));\n  if (vChamp > .35) diffuseColor.rgb = mix(diffuseColor.rgb, parcelle(p, diffuseColor.rgb, fines), .68 * smoothstep(.5, .75, vChamp + (grain(vSol * 5. + 40.) - .5) * .3));\n  if (vPente > .1) diffuseColor.rgb = mix(diffuseColor.rgb, vec3(.3, .25, .17) * (.7 + .6 * grain(vSol * 14. + 70.)), .75 * smoothstep(.1, .4, vPente)); }"); };
landMesh.castShadow = landMesh.receiveShadow = true; landMesh.frustumCulled = false; scene.add(landMesh);
// Filet des cases : chaque arête une fois, posée sur le relief
const aretes = []; { const vues = new Set(); for (let i = 0; i < land.length; i++) for (let k = 0; k < 6; k++) { const a = coinDe[i * 6 + k], b = coinDe[i * 6 + (k + 1) % 6], cle = Math.min(a, b) * 1e6 + Math.max(a, b); if (!vues.has(cle)) { vues.add(cle); aretes.push(a, b); } } }
const geoFilet = new THREE.BufferGeometry(), posFilet = new Float32Array(aretes.length * 3);
geoFilet.setAttribute("position", new THREE.BufferAttribute(posFilet, 3));
const filet = new THREE.LineSegments(geoFilet, new THREE.LineBasicMaterial({ color: col(CHARTE("encre")), transparent: true, opacity: .2 })); filet.frustumCulled = false; filet.renderOrder = 1; scene.add(filet);
// Flancs de terre au bord : sans eux, on voyait la mer sous le relief, jusque dans les Alpes
const bords = []; land.forEach((t, i) => { for (let k = 0; k < 6; k++) if (!voisines[i][k] || !voisines[i][k].land) bords.push(coinDe[i * 6 + k], coinDe[i * 6 + (k + 1) % 6]); });
const geoFlancs = new THREE.BufferGeometry(), posFlancs = new Float32Array(bords.length * 9), norFlancs = new Float32Array(bords.length * 9);
for (let e = 0; e < bords.length; e += 2) { const [ax, az] = coinXZ[bords[e]], [bx, bz] = coinXZ[bords[e + 1]], l = Math.hypot(bx - ax, bz - az);
  [[ax, az], [ax, az], [bx, bz], [bx, bz], [ax, az], [bx, bz]].forEach(([x, z], v) => { const o = (e * 3 + v) * 3; posFlancs[o] = x; posFlancs[o + 1] = -.05; posFlancs[o + 2] = z; norFlancs[o] = -(bz - az) / l; norFlancs[o + 2] = (bx - ax) / l; }); }
geoFlancs.setAttribute("position", new THREE.BufferAttribute(posFlancs, 3)); geoFlancs.setAttribute("normal", new THREE.BufferAttribute(norFlancs, 3));
const flancsMesh = new THREE.Mesh(geoFlancs, roche(new THREE.MeshStandardMaterial({ color: col("#a8946c"), roughness: .95, side: THREE.DoubleSide }), 5)); flancsMesh.frustumCulled = false; scene.add(flancsMesh);
// Pendant une vague, seules comptent les cases qui bougent et deux rangs de voisines, dont elles changent les coins et les pentes
const touchees = new Uint8Array(land.length).fill(1);
function toucher(bougees) { touchees.fill(0); let front = bougees; for (const i of front) touchees[i] = 1;
  for (let rang = 0; rang < 2; rang++) { const suite = []; for (const i of front) for (const n of voisines[i]) if (n && n.land && !touchees[n.i]) { touchees[n.i] = 1; suite.push(n.i); } front = suite; } }
function majRelief() {
  for (let i = 0; i < land.length; i++) { const v = voisines[i]; for (let k = 0; k < 6; k++) hCoin[coinDe[i * 6 + k]] = (curH[i] + hVoisine(v[(k + 5) % 6]) + hVoisine(v[k])) / 3; }
  nCoin.fill(0);
  for (let i = 0; i < land.length; i++) { const t = land[i], h = curH[i];
    for (let k = 0; k < 6; k++) { const a = coinDe[i * 6 + k], b = coinDe[i * 6 + (k + 1) % 6], [ax, az] = coinXZ[a], [bx, bz] = coinXZ[b], x = t.x + (ax - t.x) * PLATEAU, z = t.z + (az - t.z) * PLATEAU;
      const ux = ax - x, uy = hCoin[a] - h, uz = az - z, vx = bx - x, vy = hCoin[b] - h, vz = bz - z;
      const nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
      for (const q of [a, b]) { nCoin[q * 3] += nx; nCoin[q * 3 + 1] += ny; nCoin[q * 3 + 2] += nz; } } }
  // Un sixième de case : une part de plateau, puis les deux triangles du talus
  for (let i = 0; i < land.length; i++) { if (!touchees[i]) continue; const t = land[i], h = curH[i]; let o = i * FLOTS;
    const plat = (x, z) => { sommets[o] = x; sommets[o + 1] = h; sommets[o + 2] = z; normales[o] = normales[o + 2] = 0; normales[o + 1] = 1; o += 3; };
    const bord = q => plat(t.x + (coinXZ[q][0] - t.x) * PLATEAU, t.z + (coinXZ[q][1] - t.z) * PLATEAU);
    const coin = q => { const l = Math.hypot(nCoin[q * 3], nCoin[q * 3 + 1], nCoin[q * 3 + 2]) || 1; sommets[o] = coinXZ[q][0]; sommets[o + 1] = hCoin[q]; sommets[o + 2] = coinXZ[q][1]; for (let j = 0; j < 3; j++) normales[o + j] = nCoin[q * 3 + j] / l; o += 3; };
    for (let k = 0; k < 6; k++) { const a = coinDe[i * 6 + k], b = coinDe[i * 6 + (k + 1) % 6]; plat(t.x, t.z); bord(a); bord(b); bord(a); coin(a); coin(b); bord(a); coin(b); bord(b); } }
  for (let e = 0; e < aretes.length; e += 2) for (let j = 0; j < 2; j++) { const id = aretes[e + j], o = (e + j) * 3; posFilet[o] = coinXZ[id][0]; posFilet[o + 1] = hCoin[id] + .02; posFilet[o + 2] = coinXZ[id][1]; }
  // Sommets hauts de chaque flanc : a, b et b des deux triangles (a haut, a bas, b bas ; b haut, a haut, b bas)
  for (let e = 0; e < bords.length; e += 2) { const o = e * 9, ha = hCoin[bords[e]], hb = hCoin[bords[e + 1]]; posFlancs[o + 1] = ha; posFlancs[o + 10] = hb; posFlancs[o + 13] = ha; }
  geoFlancs.attributes.position.needsUpdate = geoTerre.attributes.position.needsUpdate = geoTerre.attributes.normal.needsUpdate = geoFilet.attributes.position.needsUpdate = true;
  geoTerre.computeBoundingSphere(); }
// Sable au bord de l'eau, dans la seule vue Territoire
const SABLE = col("#e6d3a0"), coteCoin = new Uint8Array(coinXZ.length);
land.forEach((t, i) => { for (let k = 0; k < 6; k++) for (const n of [voisines[i][(k + 5) % 6], voisines[i][k]]) if (!n || (!n.land && !n.fog)) coteCoin[coinDe[i * 6 + k]] = 1; });
const teinteCoin = new Float32Array(coinXZ.length * 3), nbCoin = new Uint8Array(coinXZ.length); for (const q of coinDe) nbCoin[q]++;
// Les neuf sommets d'un sixième de case : lequel des deux coins, et sa part dans la teinte (0 au centre, 1 au coin)
const SOMMET = [[0, 0], [0, .3], [1, .3], [0, .3], [0, 1], [1, 1], [0, .3], [1, 1], [1, .3]];
// « Territoire » fond les teintes d'une case à l'autre ; « Décider » garde des aplats, chaque case y porte la couleur de sa zone
function majCouleurs() { const s = [SABLE.r, SABLE.g, SABLE.b], naturel = PEINT.value === 1;
  if (naturel) { teinteCoin.fill(0); for (let i = 0; i < land.length; i++) for (let k = 0; k < 6; k++) { const q = coinDe[i * 6 + k]; for (let j = 0; j < 3; j++) teinteCoin[q * 3 + j] += curC[i * 3 + j] / nbCoin[q]; } }
  for (let i = 0; i < land.length; i++) if (touchees[i]) for (let k = 0; k < 6; k++) for (let v = 0; v < 9; v++) { const [d, part] = SOMMET[v], q = coinDe[i * 6 + (k + d) % 6], fondu = naturel ? part : 0, sable = fondu === 1 && coteCoin[q] ? .85 : 0;
    for (let j = 0; j < 3; j++) couleurs[i * FLOTS + (k * 9 + v) * 3 + j] = (curC[i * 3 + j] * (1 - fondu) + teinteCoin[q * 3 + j] * fondu) * (1 - sable) + s[j] * sable; }
  geoTerre.attributes.color.needsUpdate = true; }
majRelief(); majCouleurs();
// Hauteur du sol en un point quelconque, au besoin sur une case voisine : une maquette décentrée se pose sur ce qu'elle couvre
const solEn = (t, x, z) => { for (let pas = 0; pas < 4; pas++) { let mieux = t, d = Math.hypot(x - t.x, z - t.z); for (const n of voisines[t.i]) if (n) { const e = Math.hypot(x - n.x, z - n.z); if (e < d - 1e-6) { d = e; mieux = n; } } if (mieux === t) break; if (!mieux.land) return hVoisine(mieux); t = mieux; }
  const dx = x - t.x, dz = z - t.z, k = Math.floor((Math.atan2(dx, dz) / (Math.PI / 3) + 6) % 6), a = coinDe[t.i * 6 + k], b = coinDe[t.i * 6 + (k + 1) % 6], ax = coinXZ[a][0] - t.x, az = coinXZ[a][1] - t.z, bx = coinXZ[b][0] - t.x, bz = coinXZ[b][1] - t.z;
  const det = ax * bz - az * bx, u = (dx * bz - dz * bx) / det, v = (ax * dz - az * dx) / det, f = u + v, h = curH[t.i]; return f <= PLATEAU ? h : h + ((u * hCoin[a] + v * hCoin[b]) / f - h) * Math.min(1, (f - PLATEAU) / (1 - PLATEAU)); };
// Anneau hexagonal plaqué sur le relief : chaque sommet prend la hauteur du sol sous lui
function anneauAuSol(r0, r1, matiere) { const N = 16, pos = [], idx = []; matiere.polygonOffset = true; matiere.polygonOffsetFactor = matiere.polygonOffsetUnits = -2;
  for (let k = 0; k <= 6 * N; k++) { const c = Math.floor(k / N) % 6, v = (k % N) / N, a = c * Math.PI / 3, b = a + Math.PI / 3, x = Math.sin(a) * (1 - v) + Math.sin(b) * v, z = Math.cos(a) * (1 - v) + Math.cos(b) * v; pos.push(x * r0, 0, z * r0, x * r1, 0, z * r1); if (k) { const q = k * 2; idx.push(q - 2, q - 1, q, q - 1, q + 1, q); } }
  const geo = new THREE.BufferGeometry(); geo.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3)); geo.setIndex(idx); const m = new THREE.Mesh(geo, matiere); m.frustumCulled = false; m.renderOrder = 2; return m; }
function draper(m) { const p = m.geometry.attributes.position, { i, cases } = m.userData; for (let k = 0; k < p.count; k++) p.setY(k, solEn(land[cases ? cases[k] : i], m.position.x + p.getX(k) * m.scale.x, m.position.z + p.getZ(k) * m.scale.z)); p.needsUpdate = true; m.userData.y = 0; }
// `pied` : rayon au sol. L'objet se pose sur le point le plus haut de son pied, son assise descend jusqu'au plus bas
function poserAuSol(g) { const u = g.userData; if (u.anneau) return draper(g); if (!u.pied) { u.y = curH[u.i]; return; }
  let haut = solEn(land[u.i], g.position.x, g.position.z), bas = haut; for (let k = 0; k < 24; k++) { const a = k * Math.PI / 12, h = solEn(land[u.i], g.position.x + Math.sin(a) * u.pied, g.position.z + Math.cos(a) * u.pied); haut = Math.max(haut, h); bas = Math.min(bas, h); }
  u.y = haut + (u.levee || 0) * g.scale.y; if (u.assise) u.assise.scale.y = (haut - bas) / g.scale.y + .08; }
// Mer d'un seul tenant : turquoise au rivage, elle fonce en trois cases jusqu'à la teinte du large, sans grille
const posMer = [], teinteMer = [], normaleMer = [], fondMer = d => col(LAGON).lerp(col(MER), Math.min(1, d / 3));
for (const t of water) { const proche = n => !n ? 3 : n.land || n.fog ? 0 : Math.min(3, n.dist), v = [0, 1, 2, 3, 4, 5].map(k => nb(t, k)), centreMer = fondMer(t.dist);
  for (let k = 0; k < 6; k++) { posMer.push(t.x, .01, t.z); centreMer.toArray(teinteMer, teinteMer.length); normaleMer.push(0, 1, 0, 0, 1, 0, 0, 1, 0);
    for (const c of [k, k + 1]) { const a = Math.PI / 3 * c; posMer.push(t.x + R * Math.sin(a), .01, t.z + R * Math.cos(a)); fondMer(v[(c + 5) % 6] && v[c % 6] ? (t.dist + proche(v[(c + 5) % 6]) + proche(v[c % 6])) / 3 : 3).toArray(teinteMer, teinteMer.length); } } }
const geoMer = new THREE.BufferGeometry(); for (const [n, l] of [["position", posMer], ["color", teinteMer], ["normal", normaleMer]]) geoMer.setAttribute(n, new THREE.Float32BufferAttribute(l, 3));
const waterMesh = new THREE.Mesh(geoMer, houle(new THREE.MeshStandardMaterial({ vertexColors: true, roughness: .9 }))); waterMesh.receiveShadow = true; waterMesh.renderOrder = 1; scene.add(waterMesh);

// Pays voisins en gris papier, hors de la lecture ; plus sombre que le filet, que la lumière dorée brûlerait en jaune.
// Le monde, lui, y virait au sable : son gris tire vers le bleu pour rester neutre à l'écran
const TERNE = "#A5A79F", TERNE_MONDE = "#97A3AA";
// Un lot par carré de terrain : ceux qui sortent du champ ne coûtent rien
const parZone = (liste, cote) => { const p = new Map(); for (const o of liste) { const cle = Math.floor(o.x / cote) + "," + Math.floor(o.z / cote); if (!p.has(cle)) p.set(cle, []); p.get(cle).push(o); } return [...p.values()]; };
// Étendue des données d'un pays : rien, prix et carbone, chiffres locaux, grille fine. Ni vert ni rouge hors de France :
// « Décider » y ferait lire une survie
const TEINTE_PAYS = [TERNE_MONDE, "#C6BCD0", "#8F80A6", CHARTE("feuille")];
const matVoisins = new THREE.MeshStandardMaterial({ roughness: 1, flatShading: true }), voisinsLots = new THREE.Group(); scene.add(voisinsLots);
// Vus de loin, les pays prennent leur teinte ; de près, ils s'effacent derrière la France
const teinterPays = monde => { for (const [lots, terne] of [[voisinsLots, TERNE], [mondeLots, TERNE_MONDE]]) for (const m of lots.children) { m.userData.tuiles.forEach((t, i) => { const c = col(monde ? TEINTE_PAYS[t.pays ? t.pays.e : 0] : terne); c.offsetHSL(0, 0, (hash(t.z, t.x) - .5) * .04); m.setColorAt(i, c); }); m.instanceColor.needsUpdate = true; } };
for (const zone of parZone(fog, 24)) { const m = new THREE.InstancedMesh(hexGeo, matVoisins, zone.length); m.receiveShadow = true; m.userData.tuiles = zone; voisinsLots.add(m);
  zone.forEach((t, i) => { dummy.position.set(t.x, 0, t.z); dummy.scale.set(1, .42 + hash(t.c, t.r) * .08, 1); dummy.updateMatrix(); m.setMatrixAt(i, dummy.matrix); }); }

// Le monde en tuiles grossières, teintées selon les données du pays, sans relief
const MONDE = DATA.monde ? DATA.monde.cases.map(([x, z, p]) => ({ x, z, pays: DATA.monde.pays[p] })) : [];
const mondeLots = new THREE.Group(), matMonde = new THREE.MeshStandardMaterial({ roughness: 1, flatShading: true }); scene.add(mondeLots);
for (const zone of parZone(MONDE, 400)) { const k = DATA.monde.rayon / R, m = new THREE.InstancedMesh(hexGeo, matMonde, zone.length); m.userData.tuiles = zone; mondeLots.add(m);
  zone.forEach((t, i) => { dummy.position.set(t.x, 0, t.z); dummy.scale.set(k, .3 + hash(t.x, t.z) * .08, k); dummy.updateMatrix(); m.setMatrixAt(i, dummy.matrix); }); }
teinterPays(false);

const mountains = new THREE.Group(); scene.add(mountains);
function instanced(geo, color, list, group) { const m = new THREE.InstancedMesh(geo, new THREE.MeshStandardMaterial({ ...(color && { color: col(color) }), roughness: .8, flatShading: true }), Math.max(list.length, 1));
  m.count = list.length;
  list.forEach((o, i) => { dummy.position.set(o.x, o.y, o.z); dummy.rotation.set(0, o.ry || 0, 0); dummy.scale.set(o.sx, o.sy, o.sx); dummy.updateMatrix(); m.setMatrixAt(i, dummy.matrix); if (o.c) m.setColorAt(i, o.c); });
  m.castShadow = true; group.add(m); return m; }
// Bandes de frontière qui suivent la hauteur des cases
const vtx = (t, k, s) => { const a = 60 * k * Math.PI / 180; return [t.x + R * .97 * s * Math.sin(a), t.z + R * .97 * s * Math.cos(a)]; };
class Band {
  constructor(opacity = 1, yOff = .03) { this.yOff = yOff; this.hex = new Int32Array(0); this.coin = new Int8Array(0); this.fr = new Float32Array(0); this.mesh = new THREE.Mesh(new THREE.BufferGeometry(), new THREE.MeshBasicMaterial({ vertexColors: true, side: THREE.DoubleSide, transparent: opacity < 1, opacity, depthWrite: opacity === 1 })); this.mesh.renderOrder = 2; scene.add(this.mesh); }
  set(edges) {
    const V = edges.length * 6, pos = new Float32Array(V * 3), cl = new Float32Array(V * 3), idx = []; this.hex = new Int32Array(V); this.coin = new Int8Array(V); this.fr = new Float32Array(V);
    // Chaque sommet : sa case, son coin et sa part du chemin du centre au coin, pour suivre la pente du relief. Le sommet du
    // milieu tombe sur la diagonale du talus : sans lui, la bande coupait le sol
    edges.forEach((e, n) => { const t = land[e.i], s = 1 - e.w / R, b = n * 6; [1, s].forEach((f, l) => { const tau = Math.max(0, (.97 * f - PLATEAU) / (1 - PLATEAU)), w = tau / (.97 * f), A = vtx(t, e.k, f), B = vtx(t, e.k + 1, f);
        [[0, e.k], [w, e.k + 1], [1, e.k + 1]].forEach(([u, k], j) => { const q = b + l * 3 + j; pos.set([A[0] + (B[0] - A[0]) * u, 0, A[1] + (B[1] - A[1]) * u], q * 3); e.c.toArray(cl, q * 3); this.hex[q] = e.i; this.coin[q] = k % 6; this.fr[q] = .97 * f; }); });
      idx.push(b, b + 1, b + 4, b, b + 4, b + 3, b + 1, b + 2, b + 5, b + 1, b + 5, b + 4); });
    const g = this.mesh.geometry; g.setAttribute("position", new THREE.BufferAttribute(pos, 3)); g.setAttribute("color", new THREE.BufferAttribute(cl, 3)); g.setIndex(idx); this.update(); }
  update() { const p = this.mesh.geometry.attributes.position; if (!p || !this.hex.length) return; for (let v = 0; v < this.hex.length; v++) { const i = this.hex[v], h = curH[i]; p.array[v * 3 + 1] = h + (hCoin[coinDe[i * 6 + this.coin[v]]] - h) * Math.max(0, (this.fr[v] - PLATEAU) / (1 - PLATEAU)) + this.yOff; } p.needsUpdate = true; this.mesh.geometry.computeBoundingSphere(); }
}
const regionBand = new Band(1, .025), depBand = new Band(.28, .02), selBand = new Band(1, .05), hoverBand = new Band(.9, .06), adresseBand = new Band(1, .055);
const rE = [], dE = [];
for (const t of land) for (let k = 0; k < 6; k++) { const n = nb(t, k);
  if (!n || !n.land) rE.push({ i: t.i, k, w: .12 * PS, c: col(CHARTE("papier")) });
  else if (n.reg !== t.reg) rE.push({ i: t.i, k, w: .13 * PS, c: col("#26323b") });
  else if (n.dep !== t.dep) dE.push({ i: t.i, k, w: .06 * PS, c: col("#ffffff") }); }
regionBand.set(rE); depBand.set(dE);
const ringOf = (list, w, c) => { const set = new Set(list.map(t => t.i)), out = []; for (const t of list) for (let k = 0; k < 6; k++) { const n = nb(t, k); if (!n || !n.land || !set.has(n.i)) out.push({ i: t.i, k, w, c }); } return out; };

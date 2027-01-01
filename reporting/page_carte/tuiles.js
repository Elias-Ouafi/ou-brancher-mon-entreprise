// Pôles de production en maquettes : la plus puissante d'une carte couvre les trois quarts de la case
const FILIERES = {
  "Nucléaire": "#e9dcb8", "Hydraulique": "#58c4e6", "Thermique non renouvelable": "#b0603f", "Eolien": "#f1f3f4",
  "Solaire": "#e3b341", "Bioénergies": "#6fbf73", "Energies Marines": "#2f7fb3", "Géothermie": "#c73f8a" };
const NOM_FILIERE = { "Thermique non renouvelable": "Thermique fossile", "Energies Marines": "Énergies marines", "Eolien": "Éolien" };
const nomFiliere = f => NOM_FILIERE[f] || f;
markers.production = new THREE.Group(); scene.add(markers.production);
const mat = (c, extra) => new THREE.MeshStandardMaterial({ color: col(c), roughness: .75, ...extra });
const piece = (geo, m, x, y, z, sx = 1, sy = 1, sz = 1) => { const o = new THREE.Mesh(geo, m); o.position.set(x, y, z); o.scale.set(sx, sy, sz); o.castShadow = true; return o; };
// Les maquettes d'un calque en un appel de dessin : chaque groupe reste hors de la scène et ne sert qu'à poser ses maillages
// dans le lot
const maquettes = { production: [], fret: [], formation: [], sites: [] }, plates = new Map();
// Les arrondis gardent leurs normales lisses ; seules les formes taillées (roche, feuillage) montrent leurs facettes
const TAILLEES = new Set(), plate = geo => { if (!plates.has(geo)) { const taillee = TAILLEES.has(geo), g = taillee && geo.index ? geo.toNonIndexed() : geo; if (taillee) g.computeVertexNormals(); plates.set(geo, g); } return plates.get(geo); };
// Assombrissement du sol au bord des maquettes, dégradé en couronne : trop fin pour la carte d'ombre, il les pose sur le terrain.
// Absent de « Décider », où il ternirait la note de la case
const OMBRE_CONTACT = new THREE.MeshBasicMaterial({ vertexColors: true, transparent: true, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 });
const contactGeo = (() => { const p = [], c = [], pt = (k, r, a) => { const w = Math.PI / 3 * k; p.push(r * Math.sin(w), .004, r * Math.cos(w)); c.push(.05, .06, .03, a); };
  for (let k = 0; k < 6; k++) for (const [q, r, a] of [[k, .46, .5], [k, .68, 0], [k + 1, .68, 0], [k, .46, .5], [k + 1, .68, 0], [k + 1, .46, .5]]) pt(q, r, a);
  const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.Float32BufferAttribute(p, 3)); g.setAttribute("color", new THREE.Float32BufferAttribute(c, 4)); return g; })();
const auPied = new THREE.Matrix4();
const poser = g => { g.updateMatrixWorld(true); const c = g.userData.contact; if (c) { c.lot.setMatrixAt(c.rang, auPied.makeTranslation(0, -g.userData.levee, 0).premultiply(g.matrixWorld)); c.lot.instanceMatrix.needsUpdate = true; } g.traverse(o => { if (o.lot) o.lot.setMatrixAt(o.idLot, o.matrixWorld); }); };
function enLot(calque, sujet) { const pieces = []; for (const g of maquettes[calque]) g.traverse(o => { if (o.isMesh) pieces.push(o); });
  // Ce qui bouge a son lot, sans ombre : la carte des ombres n'est pas refaite à chaque image, l'ombre resterait sur place
  for (const bouge of [false, true]) { const ps = pieces.filter(o => (o.parent.name === "mobile") === bouge); if (!ps.length) continue;
    const vues = ps.map(o => { const { loin = o.geometry, horizon = loin } = o.geometry.userData; return [o.geometry, loin, horizon]; }), geos = [...new Set(vues.flat())], lot = new THREE.BatchedMesh(ps.length, geos.reduce((n, g) => n + g.attributes.position.count, 0), geos.reduce((n, g) => n + g.index.count, 0), PEINTURE), ids = new Map(geos.map(g => [g, lot.addGeometry(g)]));
    lot.sortObjects = false; lot.castShadow = !bouge; lot.receiveShadow = true; lot.sujets = [];
    ps.forEach((o, k) => { o.lot = lot; o.idLot = lot.addInstance(ids.get(o.geometry)); o.details = vues[k].map(g => ids.get(g)); lot.sujets[o.idLot] = o.userData[sujet];
      if (bouge) { o.geometry.computeBoundingBox(); o.infime = o.geometry.boundingBox.getSize(new THREE.Vector3()).length() < PIECE_MIN_HORIZON; } });
    markers[calque].add(lot); }
  const contacts = new THREE.InstancedMesh(contactGeo, OMBRE_CONTACT, maquettes[calque].length); contacts.frustumCulled = false; contacts.raycast = () => {}; markers[calque].add(contacts); maquettes[calque].forEach((g, rang) => { g.userData.contact = { lot: contacts, rang }; });
  for (const g of maquettes[calque]) { g.userData.calque = markers[calque]; poserAuSol(g); g.position.y = g.userData.y; poser(g); } }
// Sous ces tailles à l'écran, en pixels, une maquette prend sa version lointaine, puis celle d'horizon ; la marge évite qu'elle
// hésite entre deux. À l'horizon, une pièce mobile plus petite qu'un pixel s'efface aussi : chacune coûtait un tirage
const TAILLE_LOIN = 70, TAILLE_HORIZON = 14, ARBRE_LOIN = 8;
function choisirDetail() { const parPixel = renderer.domElement.height / finesse / (2 * Math.tan(camera.fov * Math.PI / 360));
  for (const calque of Object.keys(maquettes)) if (markers[calque].visible) for (const g of maquettes[calque]) { const u = g.userData, niveau = u.loin || 0, taille = g.scale.x * parPixel / camera.position.distanceTo(g.position);
    const loin = (taille < TAILLE_LOIN * (niveau ? 1.1 : 1)) + (taille < TAILLE_HORIZON * (niveau > 1 ? 1.1 : 1));
    if (loin === niveau) continue; u.loin = loin; g.traverse(o => { if (!o.lot) return; o.lot.setGeometryIdAt(o.idLot, o.details[loin]); if (o.infime) o.lot.setVisibleAt(o.idLot, loin < 2); }); }
  if (markers.vegetation.visible) for (const m of markers.vegetation.children) { const v = m.userData.vues; m.geometry = v.taille * parPixel / camera.position.distanceTo(v.centre) < ARBRE_LOIN * (m.geometry === v.loin ? 1.1 : 1) ? v.loin : v.pres; }
  semer(parPixel); detailler(parPixel); }
// Pièce posée sur le parvis (SOL), teinte seule : `fondre` range ensuite la couleur dans les sommets
// Une teinte peut finir par une texture (« @roche ») et commencer par un effet : « ! » accent d'une pièce instanciée, « ~ » eau qui coule (direction et écume), « * » lueur, « % » verre qui prend le ciel
const SOL = .046, peints = new Map(), EAUX = { "~chute": ["#bfe6ee", 0, -.55, 0, 1], "~riviere": ["#2f93b8", 0, 0, .16, .5], "~lac": ["#2380a6", .012, 0, .03, .12], "~bassin": ["#25789f", .03, 0, .012, .14], "~crue": ["#2b86bd", .02, 0, .03, .22] };
const peint = c => { if (!peints.has(c)) { const [nom, tissu] = c.split("@"), eau = EAUX[nom], m = mat(eau ? eau[0] : nom === "!" ? "#ffffff" : nom.replace(/^[*%]/, "")); m.userData.effet = eau ? eau.slice(1) : c[0] === "*" ? [0, 0, 0, 2] : c[0] === "%" ? [0, 0, 0, 3] : [+(nom === "!"), 0, 0, -(MATIERES.rangs[tissu] || 0)]; peints.set(c, m); } return peints.get(c); };
const pose = (g, geo, c, x, y, z, sx, sy, sz, ry = 0) => { const o = piece(geo, peint(c), x, SOL + y, z, sx, sy, sz); o.rotation.y = ry; g.add(o); return o; };
// Modèles faits dans Blender (`infra/modeliser_carte.py`) : une géométrie par matière, dont le nom est une teinte de `peint` ;
// `accent` prend la couleur demandée, `<nom>_loin` est la version lointaine. TUILES : les nœuds `tuile_<type>_<niveau>` et leurs pièces
const [PIECES, TUILES, LIRE] = (() => { const vue = new DataView(GLB), json = vue.getUint32(12, true), doc = JSON.parse(new TextDecoder().decode(new Uint8Array(GLB, 20, json))), TABLEAUX = { 5121: Uint8Array, 5123: Uint16Array, 5125: Uint32Array, 5126: Float32Array }, TAILLES = { SCALAR: 1, VEC3: 3, VEC4: 4 };
  const lire = i => { const a = doc.accessors[i], v = doc.bufferViews[a.bufferView], n = TAILLES[a.type]; return new THREE.BufferAttribute(new TABLEAUX[a.componentType](GLB, 28 + json + (v.byteOffset || 0) + (a.byteOffset || 0), a.count * n), n, !!a.normalized); };
  const lus = new Map(doc.meshes.filter(m => !m.name.startsWith("echantillon_")).map(m => [m.name, m.primitives.map(p => { const geo = new THREE.BufferGeometry(); for (const [nom, cle] of [["position", "POSITION"], ["normal", "NORMAL"], ["color", "COLOR_0"]]) geo.setAttribute(nom, lire(p.attributes[cle])); geo.setIndex(lire(p.indices)); return { teinte: doc.materials[p.material].name, geo }; })]));
  for (const [nom, ps] of lus) if (lus.has(nom + "_loin")) for (const p of ps) { const l = lus.get(nom + "_loin").find(q => q.teinte === p.teinte); p.geo.userData.loin = l ? l.geo : null; }
  return [lus, new Map(doc.nodes.filter(n => n.name.startsWith("tuile_")).map(n => [n.name.slice(6), { doc, noeuds: n.children }])), lire]; })();
const teindre = (teinte, accent) => teinte.replace(/^accent/, () => accent);
const modele = (g, nom, x, y, z, s = 1, ry = 0, accent = null, sy = s, sz = s) => { const o = new THREE.Group(); o.position.set(x, SOL + y, z); o.rotation.y = ry; o.scale.set(s, sy, sz); for (const { teinte, geo } of PIECES.get(nom)) o.add(piece(geo, peint(teindre(teinte, accent)), 0, 0, 0)); g.add(o); return o; };
// Toute une maquette en un maillage : des centaines de pièces pour un seul appel de dessin. Le pied des murs est assombri,
// comme sous une lumière diffuse, et chaque pièce varie un peu de teinte
// `loin` : la même maquette vue de loin, arrondis à peu de facettes, sans les pièces plus petites qu'un pixel
const PIECE_MIN = .02, PIECE_MIN_HORIZON = PIECE_MIN * TAILLE_LOIN / TAILLE_HORIZON;
// `sol` : la pièce touche le sol, son pied s'assombrit
// Les sommets partagés le restent : dépliée triangle par triangle, une maquette en calculait deux à trois fois plus à chaque image
function fondre(g, loin = false, sol = true, min = PIECE_MIN) { g.updateMatrixWorld(true); const inverse = g.matrixWorld.clone().invert(), nm = new THREE.Matrix3(), p = new THREE.Vector3(), n = new THREE.Vector3(), parts = []; let rang = 0, sommets = 0, coins = 0;
  const visiter = o => { if (o !== g && o.name === "mobile") return; for (const e of o.children) visiter(e); if (!o.isMesh || (loin && o.geometry.userData.loin === null)) return;
    const geo = plate(loin && o.geometry.userData.loin || o.geometry), m = new THREE.Matrix4().multiplyMatrices(inverse, o.matrixWorld), nuance = .95 + .1 * hash(++rang, 3);
    if (loin) { if (!geo.boundingBox) geo.computeBoundingBox(); if (geo.boundingBox.getSize(p).multiply(n.setFromMatrixScale(m)).length() < min) return; }
    parts.push({ geo, m, nuance, matiere: o.material }); sommets += geo.attributes.position.count; coins += (geo.index || geo.attributes.position).count; };
  visiter(g); const pos = new Float32Array(sommets * 3), nor = new Float32Array(sommets * 3), cl = new Float32Array(sommets * 3), ef = new Float32Array(sommets * 4), index = new Uint32Array(coins); let v = 0, i = 0;
  for (const { geo, m, nuance, matiere } of parts) { const { position: gp, normal: gn, color: gc } = geo.attributes, c = matiere.emissive.clone().multiplyScalar(matiere.emissiveIntensity).add(matiere.color), effet = matiere.userData.effet || [0, 0, 0, 0], uni = !sol || g.name === "mobile" || effet[3] > 0; nm.getNormalMatrix(m);
    if (geo.index) for (const k of geo.index.array) index[i++] = v + k; else for (let k = 0; k < gp.count; k++) index[i++] = v + k;
    for (let k = 0; k < gp.count; k++, v++) {
      p.fromBufferAttribute(gp, k).applyMatrix4(m).toArray(pos, v * 3); n.fromBufferAttribute(gn, k).applyMatrix3(nm).normalize().toArray(nor, v * 3); const pied = nuance * (uni ? 1 : .7 + .3 * Math.min(1, Math.max(0, p.y - SOL) / .13 + Math.max(0, n.y)));
      cl[v * 3] = c.r * pied * (gc ? gc.getX(k) : 1); cl[v * 3 + 1] = c.g * pied * (gc ? gc.getY(k) : 1); cl[v * 3 + 2] = c.b * pied * (gc ? gc.getZ(k) : 1); ef.set(effet, v * 4); } }
  const geo = new THREE.BufferGeometry(); for (const [nom, t, k] of [["position", pos, 3], ["normal", nor, 3], ["color", cl, 3], ["effet", ef, 4]]) geo.setAttribute(nom, new THREE.BufferAttribute(t, k)); geo.setIndex(new THREE.BufferAttribute(index, 1)); return geo; }
const PEINTURE = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: .72, envMap: CIEL, shadowSide: THREE.DoubleSide }), modeles = new Map();
// Foyers : cercles au sol (x, z, rayon, retard du saut ; négatif, il ne saute pas) où la carte garde ses couleurs quand une case est
// choisie : lumière chaude dedans, froide et éteinte dehors, sous la brume. Tout est calculé dans les matières : ni matrice ni ombre à refaire quand une tuile saute
// `cadre` les entoure tous : hors de lui, un sommet ou un pixel n'a pas à les parcourir
const NB_MAX_FOYERS = 48, FOYERS = { value: Array.from({ length: NB_MAX_FOYERS }, () => new THREE.Vector4()) }, NB_FOYERS = { value: 0 }, CADRE_FOYERS = { value: new THREE.Vector4() }, VOILE = { value: 0 }, VOILE_SOL = { value: 0 };
const mise = { nb: 0, voile: 0, sol: 0, brume: 0, cartes: new Set() };
const voiler = (materiau, voile = VOILE, saute = false) => { const avant = materiau.onBeforeCompile, cle = materiau.customProgramCacheKey(); materiau.onBeforeCompile = (sh, r) => { avant.call(materiau, sh, r); Object.assign(sh.uniforms, { temps: TEMPS, foyers: FOYERS, nbFoyers: NB_FOYERS, cadre: CADRE_FOYERS, voile });
  sh.vertexShader = sh.vertexShader.replace("#include <common>", `#include <common>\nuniform float temps, voile; uniform int nbFoyers; uniform vec4 cadre, foyers[${NB_MAX_FOYERS}]; varying float vVoile;`).replace("#include <begin_vertex>", `#include <begin_vertex>
vVoile = voile;
if (nbFoyers > 0) { mat4 lieu = modelMatrix;
#ifdef USE_BATCHING
lieu = lieu * batchingMatrix;
#endif
#ifdef USE_INSTANCING
lieu = lieu * instanceMatrix;
#endif
vec2 ici = (lieu * vec4(position, 1.)).xz; if (all(greaterThan(ici, cadre.xy)) && all(lessThan(ici, cadre.zw))) for (int i = 0; i < ${NB_MAX_FOYERS}; i++) { if (i >= nbFoyers) break; vec4 f = foyers[i]; if (distance(ici, f.xy) > f.z) continue; vVoile = -voile;
  ${saute ? "float u = fract(temps / 3.6 - f.w) / .16; if (f.w >= 0. && u < 1.) { transformed += vec3(lieu[0].y / dot(lieu[0].xyz, lieu[0].xyz), lieu[1].y / dot(lieu[1].xyz, lieu[1].xyz), lieu[2].y / dot(lieu[2].xyz, lieu[2].xyz)) * f.z * .4 * sin(u * 3.1416); break; }" : ""} } }`);
  sh.fragmentShader = sh.fragmentShader.replace("#include <common>", "#include <common>\nvarying float vVoile;").replace("#include <opaque_fragment>", "if (vVoile > 0.) outgoingLight = mix(outgoingLight, mix(outgoingLight, vec3(dot(outgoingLight, vec3(.2126, .7152, .0722))), .6) * vec3(.52, .62, .76) + vec3(.07, .1, .135), vVoile);\nelse outgoingLight *= 1. - vVoile * vec3(.24, .17, .05);\n#include <opaque_fragment>"); };
  materiau.customProgramCacheKey = () => cle + "voile" + saute; return materiau; };
// Arbres et massifs sont des volumes ouverts : sans leurs deux faces dans la carte d'ombre, l'ombre serait trouée.
// La matière est partagée avec la tuile de l'encart, qui a sa propre lumière
scene.onBeforeRender = () => { PEINTURE.envMapIntensity = lumiere.reflets; GRAIN.value = lumiere.grain; VOILE.value = mise.voile; NB_FOYERS.value = mise.nb; };
// Eau, lueurs et verre dans la matière commune : l'eau coule sans déplacer un seul objet
PEINTURE.onBeforeCompile = sh => { Object.assign(sh.uniforms, { temps: TEMPS, fort: GRAIN, tissus: TISSUS, reglages: REGLAGES });
  sh.vertexShader = sh.vertexShader.replace("#include <common>", "#include <common>\nattribute vec4 effet; varying vec4 vEffet; varying vec3 vLocal, vTissu, vFace;")
    // La couleur d'une instance ne teinte que l'accent de sa pièce : un tronc reste brun sous un feuillage vert
    .replace("#include <color_vertex>", THREE.ShaderChunk.color_vertex.replace("vColor.rgb *= instanceColor.rgb;", "if (effet.w <= 0. && effet.x > .5) vColor.rgb *= instanceColor.rgb;"))
    .replace("#include <begin_vertex>", `#include <begin_vertex>\nvEffet = effet; vLocal = position;\n${TISSER_SOMMET}`);
  sh.fragmentShader = sh.fragmentShader.replace("#include <common>", `#include <common>
uniform float temps, fort; varying vec4 vEffet; varying vec3 vLocal;
${BRUIT}`).replace("#include <normal_pars_fragment>", `#include <normal_pars_fragment>\n${TISSER}`)
    .replace("#include <emissivemap_fragment>", `#include <emissivemap_fragment>
tisser(int(max(.5 - vEffet.w, 0.)), fort, diffuseColor.rgb, roughnessFactor, metalnessFactor, normal);
if (vEffet.w > .01 && vEffet.w < 1.5) { float v = length(vEffet.xyz); vec3 d = vEffet.xyz / max(v, .001), c = abs(d.y) > .5 ? vec3(1, 0, 0) : vec3(-d.z, 0, d.x); float le = dot(vLocal, d) - temps * v, tr = dot(vLocal, c);
  float vague = grain(vec2(tr * 70. + 200., le * 26. + 900.)) * .65 + grain(vec2(tr * 150. + 400., le * 60. + 700.)) * .35;
  diffuseColor.rgb = mix(diffuseColor.rgb * (.82 + .36 * vague), vec3(.93, .98, 1.), smoothstep(.56, .78, vague) * vEffet.w); roughnessFactor = .3; }
else if (vEffet.w > 2.5) { roughnessFactor = .18; float rasant = 1. - abs(dot(normal, normalize(vViewPosition))); totalEmissiveRadiance += vec3(.16, .36, .46) * (.12 + .75 * rasant * rasant); }
else if (vEffet.w > 1.5) totalEmissiveRadiance += diffuseColor.rgb * .85;`); };
voiler(PEINTURE, VOILE, !REDUCED); voiler(landMesh.material, VOILE_SOL);
// Brume des cases non choisies : le relief répété en nappes de plus en plus trouées, dont les maquettes émergent. Le soleil
// dore les bords tournés vers lui, le creux reste bleu ; elle s'arrête au rivage et s'écarte des foyers
// Son bruit est une petite texture qui se répète : calculé à chaque pixel de chaque nappe, il divisait le débit par trois
const NUEES = (() => { const N = 128, d = new Uint8Array(N * N), P = 16, h = (x, y) => hash((x + P) % P + 3, (y + P) % P + 11), lisse = f => f * f * (3 - 2 * f), mele = (a, b, k) => a + (b - a) * k;
  for (let y = 0; y < N; y++) for (let x = 0; x < N; x++) { const u = x / N * P, v = y / N * P, i = Math.floor(u), j = Math.floor(v), a = lisse(u - i), b = lisse(v - j); d[y * N + x] = 255 * mele(mele(h(i, j), h(i + 1, j), a), mele(h(i, j + 1), h(i + 1, j + 1), a), b); }
  const t = new THREE.DataTexture(d, N, N, THREE.RedFormat); t.wrapS = t.wrapT = THREE.RepeatWrapping; t.magFilter = THREE.LinearFilter; t.minFilter = THREE.LinearMipmapLinearFilter; t.generateMipmaps = true; t.needsUpdate = true; return { value: t }; })();
// Mélanger une nappe à l'écran coûte bien plus que la calculer. De loin, où leur étagement ne se voit plus, les trois se composent donc
// en un passage à la hauteur du milieu, chacune décalée comme la perspective le ferait
const NAPPES = 3, BRUME_LOIN = 34, SEULE = { value: 0 }, HAUT_BRUME = .5 * R, BRUME = { value: 0 }, SOLEIL_BRUME = { value: new THREE.Vector2() }, JOUR = { value: 1 };
const brume = new THREE.InstancedMesh(geoTerre, new THREE.ShaderMaterial({ transparent: true, depthWrite: false,
  uniforms: { nuees: NUEES, temps: TEMPS, foyers: FOYERS, nbFoyers: NB_FOYERS, cadre: CADRE_FOYERS, brume: BRUME, soleil: SOLEIL_BRUME, jour: JOUR, seule: SEULE },
  vertexShader: `uniform float seule; varying vec3 vP; varying float vN; void main() { vN = seule > .5 ? 2. / 3. : (float(gl_InstanceID) + 1.) / ${NAPPES}.; vP = position; gl_Position = projectionMatrix * modelViewMatrix * vec4(position + vec3(0., vN * ${HAUT_BRUME.toFixed(3)}, 0.), 1.); }`,
  fragmentShader: `uniform sampler2D nuees; uniform float temps, brume, jour, seule; uniform vec2 soleil; uniform int nbFoyers; uniform vec4 cadre, foyers[${NB_MAX_FOYERS}]; varying vec3 vP; varying float vN;
vec4 nappe(vec2 sol, float vN) { vec2 p = sol + vN * vec2(.35, .2), g = p * .42 + vec2(temps * .035, temps * .02);
  float gros = texture2D(nuees, g / 16.).r, m = gros * .6 + texture2D(nuees, (p * 1.15 + vec2(-temps * .05, temps * .03)) / 16.).r * .4, a = mix(.75 - .6 * vN, 1., smoothstep(.12 + .4 * vN, .5 + .42 * vN, m)) * smoothstep(.14, .4, vP.y) * brume * .56; if (a < .01) return vec4(0.);
  // À plus de 4 d'un foyer, ses bords dorés ne se voient plus
  float bord = 9.; if (all(greaterThan(sol, cadre.xy - 4.)) && all(lessThan(sol, cadre.zw + 4.))) for (int i = 0; i < ${NB_MAX_FOYERS}; i++) { if (i >= nbFoyers) break; bord = min(bord, distance(sol, foyers[i].xy) - foyers[i].z); }
  float clair = clamp(.5 + (gros - texture2D(nuees, (g + soleil * .13) / 16.).r) * 2. + .25 * vN, 0., 1.);
  vec3 c = mix(vec3(.36, .46, .6), vec3(1., .95, .86), clair); c = mix(c, vec3(1., .82, .56), .55 * exp(-max(bord, 0.) * 1.8)) * jour;
  return vec4(c, a * smoothstep(-.05, .55, bord)); }
void main() { if (seule < .5) { gl_FragColor = nappe(vP.xz, vN); if (gl_FragColor.a < .01) discard; return; }
  vec3 vue = vP + vec3(0., vN * ${HAUT_BRUME.toFixed(3)}, 0.) - cameraPosition; vec2 pas = vue.xz / vue.y * ${(HAUT_BRUME / NAPPES).toFixed(4)}; vec4 somme = vec4(0.);
  for (int k = 1; k <= ${NAPPES}; k++) { vec4 n = nappe(vP.xz + pas * float(k - 2), float(k) / ${NAPPES}.); somme = vec4(n.rgb * n.a, n.a) + somme * (1. - n.a); }
  if (somme.a < .01) discard; gl_FragColor = vec4(somme.rgb / somme.a, somme.a); }` }), NAPPES);
for (let k = 0; k < NAPPES; k++) brume.setMatrixAt(k, new THREE.Matrix4());
brume.frustumCulled = false; brume.renderOrder = 4; brume.visible = false; brume.raycast = () => {}; scene.add(brume);
// L'eau d'une crue est la seule matière transparente des tuiles : on y voit les maisons et l'usine englouties
const CRUE = new THREE.MeshStandardMaterial({ vertexColors: true, transparent: true, opacity: .5, depthWrite: false, envMap: CIEL }); CRUE.onBeforeCompile = PEINTURE.onBeforeCompile; CRUE.customProgramCacheKey = PEINTURE.customProgramCacheKey;
// Socle hexagonal à la couleur de l'avis ; dessous, une assise de roche étirée jusqu'au point le plus bas du sol
const deuxVues = g => { const geo = fondre(g); geo.userData.loin = fondre(g, true); geo.userData.horizon = fondre(g, true, true, PIECE_MIN_HORIZON); return geo; };
const assiseGeo = (() => { const g = new THREE.Group(); modele(g, "assise", 0, -SOL, 0, 1, 0, null); return deuxVues(g); })();
// `cle` nomme une variante : ses maquettes partagent leurs maillages. Les pièces mobiles restent à part, chacune avec son
// mouvement : une fonction du temps, qui repart de la position d'origine
function mobile(g, x, y, z, mouvement) { const o = new THREE.Group(); o.name = "mobile"; o.position.set(x, y, z); o.mouvement = mouvement; g.add(o); return o; }
const mouvoir = (o, t) => o.mouvement(o, t, o.origine);
// Mouvements des pièces mobiles, nommés dans `infra/tuiles_carte.py` : (objet, temps, position d'origine, réglages)
const adouci = v => v * v * (3 - 2 * v), CYCLE = 52, course = t => { const p = (t / CYCLE) % 1; return p < .4 ? 0 : p < .5 ? adouci((p - .4) * 10) : p < .9 ? 1 : 1 - adouci((p - .9) * 10); };
// Le porte-conteneurs passe d'un poste à quai à l'autre ; les portiques ne lèvent qu'à l'arrêt
const escale = t => { const p = (t / CYCLE) % 1; return p < .4 || (p >= .5 && p < .9); };
// Un conteneur levé du navire, porté le long de la flèche puis posé à quai ; la pince remonte à vide
const levee = (u, zMer, yMer, zQuai) => { const p = [[0, zMer, yMer], [.16, zMer, .175], [.4, zQuai, .175], [.54, zQuai, .008], [.62, zQuai, .008], [.72, zQuai, .175], [.94, zMer, .175], [1, zMer, yMer]]; let k = 0; while (u > p[k + 1][0]) k++; const v = adouci((u - p[k][0]) / (p[k + 1][0] - p[k][0])); return [p[k][1] + (p[k + 1][1] - p[k][1]) * v, p[k][2] + (p[k + 1][2] - p[k][2]) * v]; };
const MOUVEMENTS = {
  // Bouffées en file : chacune naît à la bouche, monte, gonfle, dérive au vent et s'efface, puis repart
  fumee: (o, t, b, [s, k, n]) => { const u = (t * .085 + k / n) % 1, e = s * (.6 + 1.25 * u) * Math.min(1, u * 9) * Math.min(1, (1 - u) * 4.5); o.position.set(b.x + s * 2.3 * u * u, b.y + s * 3 * u, b.z - s * .5 * u * u); o.scale.set(Math.max(e, .001), Math.max(e * .82, .001), Math.max(e, .001)); o.rotation.y = k * 2 + t * .15; },
  ecume: (o, t, b, [k]) => { const w = .5 + .5 * Math.sin(t * 2.6 + k * 2.3); o.position.y = b.y + .012 * w; o.scale.setScalar(.75 + .5 * w); o.rotation.y = t * .5 + k; },
  rotor: (o, t, b, [vitesse, k]) => { o.rotation.z = t * vitesse + k; },
  // L'eau monte, tient, puis se retire. Elle part du plus haut : une carte sans animation montre la crue
  crue: (o, t, b, [haut]) => { const u = (t / 14 + .5) % 1, v = u < .12 ? 0 : u < .45 ? adouci((u - .12) / .33) : u < .72 ? 1 : 1 - adouci((u - .72) / .28); o.scale.y = Math.max(.001, haut * v + .0015 * v * Math.sin(t * 2.2)); },
  flamme: (o, t) => { const w = Math.sin(t * 9) * .5 + Math.sin(t * 14.3) * .5; o.scale.set(1 - .12 * w, 1 + .25 * w, 1 - .12 * w); o.rotation.y = t; },
  // Une voie par sens, demi-tour escamoté aux deux bouts
  navette: (o, t, b, [x0, x1, duree, depart]) => { const u = (t / duree + depart) % 1, retour = u >= .5, v = (retour ? u - .5 : u) * 2, k = adouci(v); o.position.set(b.x + (retour ? x1 + (x0 - x1) * k : x0 + (x1 - x0) * k), b.y, b.z + (retour ? -.012 : .012)); o.rotation.y = retour ? -Math.PI / 2 : Math.PI / 2; o.scale.setScalar(Math.max(.001, Math.min(1, Math.min(v, 1 - v) * 14))); },
  grue: (o, t, b, [amplitude, duree]) => { o.rotation.y = amplitude * Math.sin(t / duree * 6.283); },
  // Une vente de temps en temps : chaque période tire au sort si le billet paraît et quand. La première l'a déjà en vol, pour la carte sans animation
  billet: (o, t, b, [k]) => { const T = 3.4 + .53 * k, n = Math.floor(t / T), u = n && hash(n, k + 9) < .3 ? 0 : (t / T - n - (n ? .5 * hash(n, k) : -.2)) * 2, v = u > 0 && u < 1 ? Math.min(1, u * 8, (1 - u) * 5) : 0; o.position.y = b.y + .09 * u; o.rotation.set(-.35, .45 * Math.sin(t * 1.4 + k), .12 * Math.sin(t * 2.1 + k)); o.scale.setScalar(Math.max(.001, v)); },
  convoi: (o, t, b, [amplitude, duree, depart]) => { const a = Math.sin((t / duree + depart) * 6.283); o.position.x = b.x + amplitude * Math.sign(a) * Math.min(1, Math.abs(a) * 1.6); },
  navire: (o, t, b) => { o.position.set(b.x - .075 + .11 * course(t), b.y + .0025 * Math.sin(t * 1.3), b.z + (escale(t) ? 0 : .012)); o.rotation.x = .018 * Math.sin(t * .9); },
  ronde: (o, t, b, [rx, rz, duree, depart]) => { const a = (t / duree + depart) * 6.283; o.position.set(b.x + rx * Math.cos(a), b.y + .001 * Math.sin(t * 3), b.z + rz * Math.sin(a)); o.rotation.y = Math.atan2(-rz * Math.cos(a), -rx * Math.sin(a)); },
  decollage: (o, t, b) => { const u = (t / 14) % 1, v = u * u; o.position.set(b.x - .3 + .72 * v, b.y + .5 * Math.max(0, v - .42) ** 1.4, b.z); o.rotation.z = .3 * Math.min(1, Math.max(0, v - .4) * 6); o.scale.setScalar(Math.max(.001, Math.min(1, u * 12) * Math.min(1, (1 - u) * 6))); },
  levage_boite: (o, t, b, [zMer, yMer, zQuai, duree, depart, quai]) => { const u = (t / duree + depart) % 1, [z, y] = levee(Math.min(u, .54), zMer, yMer, zQuai), v = (!quai || escale(t)) && u < .97 ? u < .54 ? Math.min(1, u * 25) : 1 - Math.max(0, (u - .85) * 9) : .001; o.position.set(b.x, b.y + y, z); o.scale.setScalar(Math.max(.001, v)); },
  levage_pince: (o, t, b, [zMer, yMer, zQuai, duree, depart]) => { const [z, y] = levee((t / duree + depart) % 1, zMer, yMer, zQuai); o.position.set(b.x, b.y + y + .025, z); },
  levage_cable: (o, t, b, [zMer, yMer, zQuai, duree, depart]) => { const [z, y] = levee((t / duree + depart) % 1, zMer, yMer, zQuai); o.position.set(b.x, b.y + y + .03, z); o.scale.set(1, Math.max(.001, .22 - y - .03), 1); } };
// Pièces d'une tuile telles que Blender les a posées ; `teintes` donne les accents `bord` (couleur du type) et `socle` (avis)
// Un nœud peut porter plusieurs fois son maillage (EXT_mesh_gpu_instancing) ; l'accent vient du parent, un par couleur.
// `semis` reçoit les pièces que la carte dessine en instances, avec leur place dans la maquette ; les autres se fondent en un maillage
function monter(g, noeuds, doc, teintes, semis, accentParent) { for (const i of noeuds) { const n = doc.nodes[i], { accent = accentParent, mouvement, p } = n.extras || {}, o = new THREE.Group(), instances = n.extensions && n.extensions.EXT_mesh_gpu_instancing;
    if (n.translation) o.position.fromArray(n.translation); if (n.rotation) o.quaternion.fromArray(n.rotation); if (n.scale) o.scale.fromArray(n.scale);
    if (mouvement) { o.name = "mobile"; o.matiere = mouvement === "crue" ? CRUE : PEINTURE; o.mouvement = (m, t, b) => MOUVEMENTS[mouvement](m, t, b, p); }
    if (n.mesh != null) { const nom = doc.meshes[n.mesh].name, couleur = teintes[accent] || accent, lus = instances && ["TRANSLATION", "ROTATION", "SCALE"].map(c => LIRE(instances.attributes[c]));
      for (let k = 0; k < (lus ? lus[0].count : 1); k++) { const q = lus ? new THREE.Group() : o; if (lus) { q.position.fromBufferAttribute(lus[0], k); q.quaternion.fromBufferAttribute(lus[1], k); q.scale.fromBufferAttribute(lus[2], k); o.add(q); }
        if (semis && !mouvement && INSTANCIEES.has(nom)) { q.updateMatrix(); semis.push({ nom, matrice: q.matrix.clone(), couleur: col(couleur).multiplyScalar(.95 + .1 * hash(semis.length + 1, 3)) }); }
        else for (const { teinte, geo } of PIECES.get(nom)) q.add(piece(geo, peint(teindre(teinte, couleur)), 0, 0, 0)); } }
    g.add(o); if (n.children) monter(o, n.children, doc, teintes, mouvement ? null : semis, accent); } }
// Détails fins (`<nom>_zoom` dans Blender), montés à la première approche : seule une maquette qui occupe TAILLE_ZOOM pixels les montre
// (la tour de l'entreprise, deux fois plus haute que large, compte pour sa hauteur)
const TAILLE_ZOOM = 260, detailsZoom = new Map();
function monterZoom(g, noeuds, doc, bord, accentParent) { for (const i of noeuds) { const n = doc.nodes[i], { accent = accentParent, mouvement } = n.extras || {}, o = new THREE.Group(), instances = n.extensions && n.extensions.EXT_mesh_gpu_instancing; if (mouvement) continue;
    if (n.translation) o.position.fromArray(n.translation); if (n.rotation) o.quaternion.fromArray(n.rotation); if (n.scale) o.scale.fromArray(n.scale);
    const fins = n.mesh != null && PIECES.get(doc.meshes[n.mesh].name + "_zoom");
    if (fins) { const lus = instances && ["TRANSLATION", "ROTATION", "SCALE"].map(c => LIRE(instances.attributes[c]));
      for (let k = 0; k < (lus ? lus[0].count : 1); k++) { const q = lus ? new THREE.Group() : o; if (lus) { q.position.fromBufferAttribute(lus[0], k); q.quaternion.fromBufferAttribute(lus[1], k); q.scale.fromBufferAttribute(lus[2], k); o.add(q); }
        for (const { teinte, geo } of fins) q.add(piece(geo, peint(teindre(teinte, accent === "bord" ? bord : accent)), 0, 0, 0)); } }
    g.add(o); if (n.children) monterZoom(o, n.children, doc, bord, accent); } }
const zoomDe = (cle, bord) => { if (!detailsZoom.has(cle + bord)) { const g = new THREE.Group(), { doc, noeuds } = TUILES.get(cle); monterZoom(g, noeuds, doc, bord); detailsZoom.set(cle + bord, fondre(g)); } return detailsZoom.get(cle + bord); };
function detailler(parPixel) { for (const g of porteurs) { const u = g.userData, vu = u.calque && u.calque.visible && g.scale.x * parPixel / camera.position.distanceTo(g.position) > TAILLE_ZOOM;
    if (vu && !u.zoom) { u.zoom = new THREE.Mesh(zoomDe(...u.modele), PEINTURE); u.zoom.receiveShadow = true; u.zoom.raycast = () => {}; scene.add(u.zoom); }
    if (u.zoom) { u.zoom.visible = vu; if (vu) { u.zoom.position.copy(g.position); u.zoom.quaternion.copy(g.quaternion); u.zoom.scale.copy(g.scale); } } }
  for (const { batiment: b } of ADRESSES) if (b && b.userData.zoom) b.userData.zoom.visible = 2 * b.scale.x * parPixel / camera.position.distanceTo(b.position) > TAILLE_ZOOM; }
// Les pièces les plus répétées ne se fondent pas : un maillage par modèle et par niveau de détail pour toute la carte, une matrice et
// une couleur par exemplaire. Seules les maquettes à l'écran y versent leurs pièces, plus leurs voisines quand les ombres se refont ; sous
// TAILLE_SEMIS pixels, une maquette n'en montre plus
const INSTANCIEES = new Set(["feuillu", "conifere", "buisson", "conteneur", "balise", "halle_mur", "halle_voute", "halle_pignon", "etage", "etage_plante"]);
const porteurs = [], lotsSemis = new Map(), TAILLE_SEMIS = 24, champVu = new THREE.Frustum(), matriceVue = new THREE.Matrix4(), boulePorteur = new THREE.Sphere(), matriceSemis = new THREE.Matrix4();
const pieceSeule = nom => { const g = new THREE.Group(), sol = !/^(etage|halle_voute)/.test(nom); modele(g, nom, 0, -SOL, 0, 1, 0, "!"); return [fondre(g, true, sol), fondre(g, false, sol)]; };
const lotSemis = (geo, n) => { const m = new THREE.InstancedMesh(geo, PEINTURE, n); m.setColorAt(0, new THREE.Color(1, 1, 1)); m.count = 0; m.castShadow = m.receiveShadow = true; m.frustumCulled = false; m.raycast = () => {}; return m; };
function preparerSemis() { const n = new Map(); for (const g of porteurs) for (const { nom } of g.userData.semis) n.set(nom, (n.get(nom) || 0) + 1);
  for (const [nom, total] of n) { const lots = pieceSeule(nom).map(geo => lotSemis(geo, total)); lotsSemis.set(nom, lots); scene.add(...lots); }
  // De loin, une pièce plus petite qu'un pixel disparaît, comme dans les maquettes fondues
  const taille = new THREE.Vector3(), echelle = new THREE.Vector3(); for (const { semis } of modeles.values()) for (const p of semis) { const [{ boundingBox }] = lotsSemis.get(p.nom).map(m => (m.geometry.computeBoundingBox(), m.geometry)); p.minuscule = boundingBox.getSize(taille).multiply(echelle.setFromMatrixScale(p.matrice)).length() < PIECE_MIN; } }
function semer(parPixel) { camera.updateMatrixWorld(); champVu.setFromProjectionMatrix(matriceVue.multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse)); let change = false;
  for (const g of porteurs) { const u = g.userData, s = g.scale.x; boulePorteur.center.copy(g.position); boulePorteur.center.y += s * .3; boulePorteur.radius = s * .75;
    const vu = u.calque.visible && s * parPixel / camera.position.distanceTo(g.position) > TAILLE_SEMIS && (champVu.intersectsSphere(boulePorteur) || (renderer.shadowMap.needsUpdate && ombre.d < 130 && Math.hypot(g.position.x - ombre.x, g.position.z - ombre.z) < ombre.d * 1.3));
    const etat = vu ? (u.loin ? "l" : "p") + g.position.y : ""; if (etat !== u.seme) { u.seme = etat; change = true; } }
  if (!change) return;
  for (const lots of lotsSemis.values()) for (const m of lots) m.count = 0;
  for (const g of porteurs) if (g.userData.seme) { g.updateMatrix(); for (const { nom, matrice, couleur, minuscule } of g.userData.semis) { if (minuscule && g.userData.loin) continue; const m = lotsSemis.get(nom)[g.userData.loin ? 0 : 1]; m.setMatrixAt(m.count, matriceSemis.multiplyMatrices(g.matrix, matrice)); m.setColorAt(m.count++, couleur); } }
  for (const lots of lotsSemis.values()) for (const m of lots) for (const [a, n] of [[m.instanceMatrix, 16], [m.instanceColor, 3]]) { a.clearUpdateRanges(); if (m.count) { a.addUpdateRange(0, m.count * n); a.needsUpdate = true; } } }
// Trois niveaux par type de tuile : le socle gagne un gradin par niveau et des balises, la tuile sa taille et son contenu
const GRADIN = .075, TAILLE_NIVEAU = [.66, .83, 1];
// Socle de chaque tuile : vert si elle sert le projet, rouge si elle le dessert, noir si cela dépend du projet
const SOCLES = { atout: "#2fa34a", frein: "#d23a28", neutre: "#23282c" }, MOT_AVIS = { atout: "favorable", frein: "défavorable", neutre: "ni pour ni contre" };
function installer(type, bord, niveau = 1, avis = "neutre") { const cle = `${type}_${niveau}`, variante = cle + bord + avis, levee = GRADIN * (niveau - 1); if (!modeles.has(variante)) { const g = new THREE.Group(), { doc, noeuds } = TUILES.get(cle), semis = []; monter(g, noeuds, doc, { bord, socle: SOCLES[avis] }, semis);
    modeles.set(variante, { semis, geo: deuxVues(g), mobiles: g.children.filter(o => o.name === "mobile").map(o => [o.position.clone(), o.mouvement, deuxVues(o), o.matiere]) }); }
  const { geo, mobiles, semis } = modeles.get(variante), g = new THREE.Group(), assise = new THREE.Mesh(assiseGeo, PEINTURE); assise.name = "assise"; assise.position.y = -levee; g.add(new THREE.Mesh(geo, PEINTURE), assise); g.userData = { assise, levee, semis, mobiles: [], modele: [cle, bord], avis }; porteurs.push(g);
  for (const [p, m, r, matiere] of mobiles) { const o = mobile(g, p.x, p.y, p.z, m); o.origine = p; o.add(new THREE.Mesh(r, matiere)); mouvoir(o, 0); g.userData.mobiles.push(o); }
  g.traverse(o => { o.castShadow = o.receiveShadow = o.parent === null || o.parent.name !== "mobile"; }); return g; }
const choix = (l, h) => l[Math.floor(h * l.length) % l.length];
// Seuils des niveaux 2 et 3 de chaque type, dans l'unité de la donnée ; les seconds valent pour la Corse et l'outre-mer.
// Repères de lecture pris dans la répartition des données, pas des seuils officiels
const SEUILS_NIVEAU = { "Nucléaire": [2500, 4500], production: [400, 800, 60, 150], port: [1e7, 4e7, 1.5e6, 4e6], aeroport: [4e4, 2e5, 1e4, 3e4], rail: [3000, 5000], formation: [1e4, 4e4, 3000, 1e4],
  friches: [10, 50], zones: [20, 100], competences: [130000, 760000], tissu: [6500, 12500], trafic: [14000, 32000] };
const niveauDe = (type, v, zni = false) => { const s = SEUILS_NIVEAU[type], k = zni && s[2] ? 2 : 0; return v == null ? 1 : v >= s[k + 1] ? 3 : v >= s[k] ? 2 : 1; };
const insulaire = t => !!GR[t.g].code || t.dep === "2A" || t.dep === "2B";
// Une maquette tient dans un disque de diamètre 1, socle compris. Bâtiments, arbres et véhicules sont figuratifs :
// seuls la filière et le niveau viennent des données
const TUILE_FILIERE = { "Nucléaire": "nucleaire", "Hydraulique": "hydraulique", "Thermique non renouvelable": "thermique", "Eolien": "eolien", "Solaire": "solaire", "Bioénergies": "bioenergies", "Energies Marines": "marine" };
// Le nucléaire, peu carboné et abondant, sert tout le réseau : un atout du pays, pas de la case voisine
const avisFiliere = f => f === "Nucléaire" ? "atout" : "neutre";

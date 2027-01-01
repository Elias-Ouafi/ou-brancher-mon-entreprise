// Scène
const host = document.getElementById("scene");
// Étalonnage ASC CDL réglé dans Blender (pente, décalage, puissance, saturation), appliqué par chaque matière en fin de calcul :
// pas de seconde passe d'image. Un genou garde le détail des blancs. L'exposition de three.js y sert de dose : 0 dans « Décider »
{ const e = MATIERES.etalonnage, v = c => `vec3(${e["etalonnage_" + c].map(x => x.toFixed(4))})`;
  THREE.ShaderChunk.tonemapping_pars_fragment = THREE.ShaderChunk.tonemapping_pars_fragment.replace("vec3 CustomToneMapping( vec3 color ) { return color; }", `vec3 CustomToneMapping(vec3 color) { vec3 c = pow(max(color * ${v("pente")} + ${v("decalage")}, 0.), ${v("puissance")});
  c = max(mix(vec3(dot(c, vec3(.2126, .7152, .0722))), c, ${e.etalonnage_saturation.toFixed(4)}), 0.); vec3 haut = max(c - .8, 0.); c = min(c, .8) + .2 * (1. - exp(-haut / .2)); return mix(color, c, toneMappingExposure); }`); }
const renderer = new THREE.WebGLRenderer({ antialias: true }); renderer.toneMapping = THREE.CustomToneMapping;
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
// Relire le journal de chaque programme obligerait à les compiler un par un
renderer.debug.checkShaderErrors = false;
renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.PCFShadowMap;
// Les ombres ne se recalculent que si le relief ou le soleil bougent : leur carte, refaite à chaque image, coûtait un tiers du débit.
// Ce qui bouge (vapeur, navires, camions, pales) n'en porte donc pas
renderer.shadowMap.autoUpdate = false;
host.appendChild(renderer.domElement);
const DISTANCE_MONDE = 2100, SEUIL_MONDE = 320;
const scene = new THREE.Scene(); scene.background = col(CHARTE("papier")); scene.fog = new THREE.Fog(col(CHARTE("papier")), 120, 280);
const camera = new THREE.PerspectiveCamera(42, 1, .5, 600);
// Du monde à la case : plans de coupe et brouillard suivent la distance, sinon le relief scintille de loin
const cadrer = d => { const near = Math.max(.5, d / 60), far = Math.max(600, d * 6); if (camera.near !== near || camera.far !== far) { camera.near = near; camera.far = far; camera.updateProjectionMatrix(); } scene.fog.near = d * 1.6; scene.fog.far = d * 6; };
const controls = new THREE.OrbitControls(camera, renderer.domElement);
controls.enableDamping = true; controls.dampingFactor = .08; controls.screenSpacePanning = false;
controls.minDistance = 3; controls.maxDistance = DISTANCE_MONDE * 1.25; controls.minPolarAngle = .3; controls.maxPolarAngle = 1.08;
controls.mouseButtons = { LEFT: THREE.MOUSE.PAN, MIDDLE: THREE.MOUSE.DOLLY, RIGHT: THREE.MOUSE.ROTATE };
controls.touches = { ONE: THREE.TOUCH.PAN, TWO: THREE.TOUCH.DOLLY_ROTATE };
// À peine doré : plus chaud, il jaunit les cases neutres et rougit la roche
const OR_SOLEIL = "#fff0da";
// « Décider » garde une lumière neutre, sans reflets : la couleur d'une case y est un constat.
// « Territoire » creuse l'écart entre un soleil franc et l'ombre bleutée du ciel
const LUMIERES = { decision: { ciel: .7, teinte: "#eef3ee", soleil: .95, reflets: 0, grain: .3, etalon: 0 }, territoire: { ciel: .4, teinte: "#dbe8f0", soleil: 1.2, reflets: .22, grain: 1, etalon: 1 } };
let lumiere = LUMIERES.territoire;
const cielDiffus = new THREE.HemisphereLight(col("#eef3ee"), col("#5a5348")); scene.add(cielDiffus);
const eclairer = l => { lumiere = l; cielDiffus.intensity = l.ciel * Math.PI; cielDiffus.color.set(l.teinte); renderer.toneMappingExposure = l.etalon; soleil(...soleilXZ); };
// Ciel peint que reflètent les maquettes et le verre, du sol brun au zénith bleu. Le sol, la mer et la roche, mats, s'en passent :
// ils couvrent l'écran, et le reflet y coûtait un tiers du débit
const CIEL = (() => { const L = 256, H = 128, d = new Uint8Array(L * H * 4), paliers = [[0, "#6b5b45"], [.46, "#8f8064"], [.52, "#fff4e2"], [.68, "#b9d8ee"], [1, "#6fa9dc"]].map(([h, c]) => [h, new THREE.Color(c)]);
  for (let y = 0; y < H; y++) { const h = y / (H - 1), k = Math.max(1, paliers.findIndex(([s]) => s >= h)), [a, ca] = paliers[k - 1], [b, cb] = paliers[k], c = ca.clone().lerp(cb, (h - a) / (b - a)).convertLinearToSRGB();
    for (let x = 0; x < L; x++) d.set([c.r * 255, c.g * 255, c.b * 255, 255], (y * L + x) * 4); }
  const t = new THREE.DataTexture(d, L, H); t.mapping = THREE.EquirectangularReflectionMapping; t.colorSpace = THREE.SRGBColorSpace; t.magFilter = t.minFilter = THREE.LinearFilter; t.needsUpdate = true; return t; })();
const sun = new THREE.DirectionalLight(col(OR_SOLEIL)); sun.position.set(-45, 90, 35); sun.target.position.set(-45, 0, 0); scene.add(sun.target);
sun.castShadow = true; sun.shadow.mapSize.set(4096, 4096); scene.add(sun);
// Bruit commun aux matières, calculé sans texture. `net` l'efface dès que ses taches descendent sous deux pixels : il scintillerait
const BRUIT = `float alea(vec2 p) { p = fract(p * vec2(.1031, .1030)); p += dot(p, p.yx + 33.33); return fract((p.x + p.y) * p.x); }
float grain(vec2 p) { vec2 i = floor(p), f = fract(p); f = f * f * (3. - 2. * f); return mix(mix(alea(i), alea(i + vec2(1, 0)), f.x), mix(alea(i + vec2(0, 1)), alea(i + vec2(1, 1)), f.x), f.y); }
float net(vec2 p) { vec2 d = fwidth(p); return 1. - smoothstep(.25, .6, max(d.x, d.y)); }`;
const TEMPS = { value: 0 }, GRAIN = { value: 1 };
// Grain d'une matière dont `calcul` retouche la couleur ; `point` est la position dans le modèle, ou sur la carte pour la mer
const grainer = (materiau, pas, point, calcul) => { materiau.onBeforeCompile = sh => { Object.assign(sh.uniforms, { temps: TEMPS, fort: GRAIN, pas: { value: pas } });
  sh.vertexShader = sh.vertexShader.replace("#include <common>", "#include <common>\nvarying vec3 vPoint;").replace("#include <begin_vertex>", `#include <begin_vertex>\nvPoint = ${point};`);
  sh.fragmentShader = sh.fragmentShader.replace("#include <common>", `#include <common>\nuniform float temps, fort, pas; varying vec3 vPoint;\n${BRUIT}`).replace("#include <color_fragment>", `#include <color_fragment>\n${calcul}`); };
  materiau.customProgramCacheKey = () => point + calcul; return materiau; };
// Textures PBR faites dans Blender, une seule lecture par pixel : la face choisit son plan de projection, comme la projection en
// boîte de Blender, sans dépliage. `tissu` est une position à l'échelle de la maquette, `couche` la matière
const TISSUS = { value: null }, REGLAGES = { value: MATIERES.reglages.map(([pas, metal]) => new THREE.Vector2(pas, metal)) };
{ const { data, cote, reglages } = MATIERES, t = TISSUS.value = new THREE.DataArrayTexture(data, cote, cote, reglages.length); t.wrapS = t.wrapT = THREE.RepeatWrapping; t.magFilter = THREE.LinearFilter; t.minFilter = THREE.LinearMipmapLinearFilter; t.generateMipmaps = true; t.anisotropy = 4; t.needsUpdate = true; }
const TISSER_SOMMET = `mat4 pose = modelMatrix;
#ifdef USE_BATCHING
pose = pose * batchingMatrix;
#endif
#ifdef USE_INSTANCING
pose = pose * instanceMatrix;
#endif
vTissu = position * vec3(length(pose[0].xyz), length(pose[1].xyz), length(pose[2].xyz)) / ${(.76 * HW).toFixed(4)}; vFace = abs(normal);`;
const TISSER = `uniform highp sampler2DArray tissus; uniform vec2 reglages[${MATIERES.reglages.length}]; varying vec3 vTissu, vFace;
void tisser(int couche, float dose, inout vec3 teinte, inout float rugosite, inout float metal, inout vec3 n) {
  vec3 q = vTissu / reglages[couche].x, dx = dFdx(q), dy = dFdy(q), ox = dFdx(vViewPosition), oy = dFdy(vViewPosition); if (couche == 0) return;
  bool haut = vFace.y >= max(vFace.x, vFace.z), cote = vFace.x > vFace.z; vec2 uv = haut ? q.xz : cote ? q.zy : q.xy, ux = haut ? dx.xz : cote ? dx.zy : dx.xy, uy = haut ? dy.xz : cote ? dy.zy : dy.xy;
  vec4 t = textureGrad(tissus, vec3(uv, couche), ux, uy); vec2 pente = (t.rg - .502) * 2. * dose;
  vec3 a = cross(n, oy), b = cross(ox, n), T = a * ux.x + b * uy.x, B = a * ux.y + b * uy.y; float d = max(dot(T, T), dot(B, B));
  if (d > 0.) n = normalize(n + (T * pente.x + B * pente.y) * inversesqrt(d));
  teinte *= mix(1., t.a * 1.992, dose); rugosite = mix(rugosite, t.b, dose); metal = max(metal, reglages[couche].y * dose); }`;
// Une matière unie qui prend la texture nommée, en plus de ce que ses autres retouches calculent
const texturer = (materiau, nom, force = "dose") => { const avant = materiau.onBeforeCompile, cle = materiau.customProgramCacheKey(), couche = MATIERES.rangs[nom] || 0; materiau.onBeforeCompile = (sh, r) => { avant.call(materiau, sh, r); Object.assign(sh.uniforms, { tissus: TISSUS, reglages: REGLAGES, dose: GRAIN });
  sh.vertexShader = sh.vertexShader.replace("#include <common>", "#include <common>\nvarying vec3 vTissu, vFace;").replace("#include <begin_vertex>", `#include <begin_vertex>\n${TISSER_SOMMET}`);
  sh.fragmentShader = sh.fragmentShader.replace("#include <common>", `#include <common>\nuniform float dose;`).replace("#include <normal_pars_fragment>", `#include <normal_pars_fragment>\n${TISSER}`).replace("#include <emissivemap_fragment>", `#include <emissivemap_fragment>\ntisser(${couche}, ${force}, diffuseColor.rgb, roughnessFactor, metalnessFactor, normal);`); };
  materiau.customProgramCacheKey = () => cle + "tissu" + couche; return materiau; };
// Roche : larges taches chaudes et froides, strates couchées, grain fin ; la neige, claire, n'en garde qu'un tiers
const roche = (materiau, pas) => texturer(grainer(materiau, pas, "position", `{ vec3 q = vPoint * pas + 200.; vec2 a = q.xz + q.y * vec2(.6, -.8), b = vec2(q.y * 4., (q.x + q.z) * .5), c = a * 4.3; float na = net(a), nb = net(b), nc = net(c);
  if (na > 0.) { float k = fort * mix(1., .35, smoothstep(.45, .75, diffuseColor.b)), tache = grain(a) - .5; diffuseColor.rgb *= 1. + k * (na * tache * vec3(.75, .62, .42) + nb * (grain(b + tache) - .5) * .5 + nc * (grain(c) - .5) * .4); } }`), "roche", "dose * mix(1., .3, smoothstep(.45, .75, diffuseColor.b))");
// Mer : deux houles croisées qui dérivent lentement, obliques car le bruit aligné sur les axes dessine un tissu
const houle = materiau => grainer(materiau, 1, "(modelMatrix * vec4(position, 1.)).xyz", `{ vec2 p = vPoint.xz, a = vec2(dot(p, vec2(.8, .6)), dot(p, vec2(-1.1, 1.5))) + vec2(temps * .06, temps * .1) + 400., b = vec2(dot(p, vec2(1.5, -1.1)), dot(p, vec2(1.7, 2.3))) - vec2(temps * .09, temps * .05) + 900.; float na = net(a), nb = net(b);
  if (na > 0.) { float v = na * (grain(a) - .5) + nb * .7 * (grain(b) - .5); diffuseColor.rgb *= 1. + fort * .34 * v; } }`);
const seabed = new THREE.Mesh(new THREE.PlaneGeometry(16000, 16000), houle(new THREE.MeshStandardMaterial({ color: col(MER), roughness: .9 })));
seabed.rotation.x = -Math.PI / 2; seabed.position.y = -.05; seabed.receiveShadow = true; scene.add(seabed);
// La mer passe après la terre : seule l'eau visible est calculée
seabed.renderOrder = 2;
// Le soleil et ses ombres suivent la carte affichée
// Avec le curseur horaire (Corse et outre-mer), il suit l'heure : levé à l'est vers 6 h, couché à l'ouest vers 18 h, pâle et bleuté la nuit
let soleilXZ = [0, 0], soleilDir = [-45, 90, 35], ombre = { x: 0, z: 0, d: 0 };
const soleil = (x, z) => { soleilXZ = [x, z]; let o = [-45, 90, 35];
  if (heureActive()) { const p = Math.max(0, Math.min(1, (heure + .5 - 6) / 12)), s = Math.sin(Math.PI * p);
    o = [100 * Math.cos(Math.PI * p), 25 + 70 * s, 35]; sun.intensity = (.25 + .75 * s) * lumiere.soleil * Math.PI; sun.color.set("#9fb4d8").lerp(col(OR_SOLEIL), Math.min(1, s * 1.6)); }
  else { sun.intensity = lumiere.soleil * Math.PI; sun.color.set(OR_SOLEIL); }
  soleilDir = o; ombre.d = 0; majHeure(); };
// Étalée sur toute la carte, l'ombre d'une maquette tient en quelques pixels : l'étendue suit donc la distance de vue, par paliers.
// Le décalage qui évite les zébrures vaut quelques points de la carte d'ombre, jamais plus : fixe, il décollait les ombres du pied des arbres.
// La pénombre garde la même largeur au sol tant que la carte est assez fine
const PENOMBRE = .014, HAUT_RELIEF = 8;
function cadrerOmbres(tg, dist) { const d = dist > 90 ? 130 : 2 ** (Math.ceil(2 * Math.log2(dist)) / 2), [x, z] = d === 130 ? soleilXZ : [tg.x, tg.z];
  if (d === ombre.d && Math.hypot(x - ombre.x, z - ombre.z) < d * .15) return; ombre = { x, z, d };
  // Plus le soleil est bas, plus le sol cadré s'étire en profondeur
  const [sx, sy, sz] = soleilDir, l = Math.hypot(sx, sy, sz), fond = d * .75 * Math.hypot(sx, sz) / sy + HAUT_RELIEF * l / sy, k = (fond + 1) / l, point = 2 * d / 4096, o = sun.shadow;
  Object.assign(o.camera, { left: -d, right: d, top: d * .75, bottom: -d * .75, near: 1, far: 2 * fond + 1 }); o.camera.updateProjectionMatrix();
  o.radius = Math.max(1, Math.min(3.5, PENOMBRE / point)); o.normalBias = point * (o.radius + .5); o.bias = -point / (2 * fond);
  sun.position.set(x + sx * k, sy * k, z + sz * k); sun.target.position.set(x, 0, z); renderer.shadowMap.needsUpdate = true; }
// Métropole et Corse forment une carte, chaque département d'outre-mer la sienne, posée à sa place sur le monde
let carte = 0;
const nomCarte = gi => GR[gi].code ? GR[gi].nom : "Métropole et Corse";

const D_MAX = .76 * HW, nCase = {};
// Ce que le diagnostic sait autour de chaque adresse : une tuile par type et par case, qui cumule ses éléments, plus une tuile
// par facteur évalué sur la case de l'adresse. Un pôle de fret déjà en maquette n'a pas de seconde tuile (`pole`)
const autourAdresses = new Map();
ADRESSES.forEach(A => { const V = A.verdict || {}, liste = Object.entries(V.couches || {}).flatMap(([genre, es]) => es.map(e => [genre, e])).concat((V.facteurs || []).map(e => [e.t, { ...e, case: A.case }]));
  for (const [genre, e] of liste) { const pole = genre === "acces" && (DATA.fret || []).find(p => p.m === e.t && p.n === e.n), t = caseDe(pole ? pole.case : e.case); if (!t || !t.land) continue;
    const type = genre === "acces" ? e.t : genre, cle = t.i + type; if (!autourAdresses.has(cle)) autourAdresses.set(cle, { t, genre, type, pole, es: [], adresses: [] });
    const G = autourAdresses.get(cle); if (!G.es.some(x => (x.n || x.mot || x.km) === (e.n || e.mot || e.km))) G.es.push(e); if (!G.adresses.includes(A)) G.adresses.push(A); } });
const compter = t => { if (t && t.land) nCase[t.i] = (nCase[t.i] || 0) + 1; };
for (const s of [...DATA.production, ...DATA.sites, ...(DATA.fret || []), ...(DATA.formation || [])]) compter(caseDe(s.case));
for (const { t, pole } of autourAdresses.values()) if (!pole) compter(t);
// Le bâtiment de chaque adresse prend sa place sur sa case
tuilesAdresses.forEach(compter);
// Toutes les tuiles d'une case se partagent la place sans se toucher : côte à côte sur un cercle ou, sur la case d'une
// adresse, en couronne autour du bâtiment de l'entreprise, qui prend ce qu'elles laissent
const parCase = {}, prodObjs = [], avecAdresse = new Set(tuilesAdresses.filter(t => t.land).map(t => t.i)), BORD = .86 * R;
const place = (t, centre) => { const entoure = avecAdresse.has(t.i), n = nCase[t.i] - entoure, sin = Math.sin(Math.PI / Math.max(n, 2));
  const d = entoure ? Math.min(.46 * R, 2 * BORD * sin / (1 + sin)) : n > 1 ? D_MAX / (1 + 1 / sin) : D_MAX, rayon = entoure ? BORD - d / 2 : n > 1 ? d / (2 * sin) : 0;
  if (centre) return { d: n ? (2 * rayon - d) * .97 : D_MAX * 1.06, x: t.x, z: t.z };
  const k = parCase[t.i] = (parCase[t.i] || 0) + 1, angle = k * 2 * Math.PI / n + hash(t.c, t.r) * 6;
  return { d: d * .97, x: t.x + Math.cos(angle) * rayon, z: t.z + Math.sin(angle) * rayon }; };
for (const p of DATA.production) { const t = caseDe(p.case); if (!t || !t.land) continue;
  const niv = niveauDe(p.f === "Nucléaire" ? p.f : "production", p.mw, insulaire(t)), { d, x, z } = place(t), s = d * TAILLE_NIVEAU[niv - 1];
  const g = installer(TUILE_FILIERE[p.f] || "autre", FILIERES[p.f] || "#7fe3ff", niv, avisFiliere(p.f)); g.scale.set(s, s, s);
  g.position.set(x, 0, z);
  Object.assign(g.userData, { i: t.i, hub: p, ph: hash(t.r, t.c) * 6, pied: s * .5 }); g.traverse(o => o.userData.hub = p);
  maquettes.production.push(g); followers.push(g); prodObjs.push({ p, t, niv }); }
enLot("production", "hub");

// Pôles de fret en maquettes : port (quai, portique, conteneurs), aéroport (piste, tour, avion), chantier rail-route (voie, wagons, portique)
const FRET = { port: "#3f8fd2", aeroport: "#8fa9c4", rail: "#9b7fd1" };
const NOM_FRET = { port: "Port maritime", aeroport: "Aéroport", rail: "Chantier rail-route SNCF Réseau" };
markers.fret = new THREE.Group(); scene.add(markers.fret);
const valeurFret = p => p.m === "rail" ? p.ml : p.v;
const fretObjs = [];
for (const p of DATA.fret || []) { const t = caseDe(p.case); if (!t || !t.land) continue;
  const niv = niveauDe(p.m, valeurFret(p), insulaire(t)), { d, x, z } = place(t), s = d * TAILLE_NIVEAU[niv - 1], g = installer(p.m, FRET[p.m], niv, "atout"); g.scale.set(s, s, s);
  g.position.set(x, 0, z);
  Object.assign(g.userData, { i: t.i, ph: hash(t.r, t.c) * 6, pied: s * .5 }); g.traverse(o => o.userData.fret = p); maquettes.fret.push(g); followers.push(g); fretObjs.push({ p, t, niv }); }
enLot("fret", "fret");

// Pôles de formation : une faculté à colonnes et une pile de livres coiffée d'une toque, sur un parvis animé
const FORMATION = "#1fa79a"; markers.formation = new THREE.Group(); scene.add(markers.formation);
const formationObjs = [];
for (const p of DATA.formation || []) { const t = caseDe(p.case); if (!t || !t.land) continue; const niv = niveauDe("formation", p.e, insulaire(t)), { d, x, z } = place(t), s = d * TAILLE_NIVEAU[niv - 1], g = installer("formation", FORMATION, niv, "atout"); g.scale.set(s, s, s);
  g.position.set(x, 0, z);
  Object.assign(g.userData, { i: t.i, pied: s * .5 }); maquettes.formation.push(g); g.traverse(o => o.userData.formation = p); followers.push(g); formationObjs.push({ p, t, niv }); }
enLot("formation", "formation");
const nomFormation = p => esc(p.n) + (p.nc > 1 ? ` et ${p.nc - 1} commune${p.nc > 2 ? "s" : ""} voisine${p.nc > 2 ? "s" : ""}` : "");

// Site clé en main, mât au drapeau doré. Le niveau suit l'année annoncée : lots nus et viabilisés, halle en place, puis site complet
const niveauSite = s => { const an = parseInt(s.m); return an <= 2025 ? 3 : an === 2026 ? 2 : 1; };
for (const s of DATA.sites) { const t = caseDe(s.case); if (!t || !t.land) continue; const niv = niveauSite(s), { d, x, z } = place(t), g = installer("site", "#f1c040", niv, "atout"), e = d * TAILLE_NIVEAU[niv - 1]; g.scale.set(e, e, e);
  g.position.set(x, 0, z);
  Object.assign(g.userData, { i: t.i, pied: e * .5 }); g.traverse(o => o.userData.site = s); maquettes.sites.push(g); followers.push(g); }
enLot("sites", "site");

// Pollen et pétales qui flottent autour de l'adresse : seule cette case vit en continu
const pointDoux = (() => { const cv = document.createElement("canvas"); cv.width = cv.height = 32; const c = cv.getContext("2d"), g = c.createRadialGradient(16, 16, 0, 16, 16, 16); g.addColorStop(0, "rgba(255,255,255,1)"); g.addColorStop(.45, "rgba(255,255,255,.75)"); g.addColorStop(1, "rgba(255,255,255,0)"); c.fillStyle = g; c.fillRect(0, 0, 32, 32); return new THREE.CanvasTexture(cv); })();
function nuagePollen(n, rayon, haut, taille) { const pos = [], cl = [], TEINTES_POLLEN = ["#fff6c9", "#ffe27a", "#ffc4d6", "#ffffff", "#c9f2a6"].map(col);
  for (let k = 0; k < n; k++) { const a = hash(k, 1) * 6.283, d = Math.sqrt(hash(k, 2)) * rayon; pos.push(Math.sin(a) * d, hash(k, 3) * haut, Math.cos(a) * d); TEINTES_POLLEN[k % 5].toArray(cl, k * 3); }
  const geo = new THREE.BufferGeometry(); geo.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3)); geo.setAttribute("color", new THREE.Float32BufferAttribute(cl, 3));
  return new THREE.Points(geo, new THREE.PointsMaterial({ size: taille, map: pointDoux, vertexColors: true, transparent: true, depthWrite: false, opacity: .95 })); }

// L'entreprise du visiteur, au centre de sa case : tour hexagonale vrillée ceinte d'un halo
// qui tourne, serre sous dôme de verre reliée par une passerelle, aire de drones, parvis rond et son bassin
// Halo, antenne et anneau au sol restent pâles jusqu'à la lecture, puis vont du vert au rouge selon la décision
const SIGNAL_PALE = "#dfe5e4";
function poserEntreprise(t, teinte) { const or = col(teinte), { d: e, x, z } = place(t, true), g = new THREE.Group();
  // Matières propres au bâtiment ; les autres prennent la teinte de leur nom. L'accent dit de quelle adresse il s'agit
  const signal = mat(SIGNAL_PALE, { emissive: col(SIGNAL_PALE), emissiveIntensity: .35, roughness: .5 }), matieres = { signal, accent: mat(teinte, { emissive: or, emissiveIntensity: .5 }), "%#2f6f8f": mat("#2f6f8f", { metalness: .55, roughness: .16, envMap: CIEL }), "%#bfe6f2": mat("#bfe6f2", { metalness: .2, roughness: .08, transparent: true, opacity: .42, envMap: CIEL }),
    "#2f5f8f": mat("#2f5f8f", { metalness: .35, roughness: .4, envMap: CIEL }), "#2c86b4": mat("#2c86b4", { roughness: .15, metalness: .2, envMap: CIEL }) };
  const texturees = new Set(), batir = (nom, dans) => { for (const { teinte, geo } of PIECES.get(nom)) { const [n, tissu] = teinte.split("@"), m = matieres[n] ||= mat(n.replace(/^[*%]/, ""), n[0] === "*" ? { emissive: col(n.slice(1)), emissiveIntensity: .9 } : {}); m.vertexColors = true; if (tissu && !texturees.has(m)) texturees.add(texturer(m, tissu)); dans.add(piece(geo, m, 0, 0, 0)); } };
  batir("entreprise", g);
  let zoom = null; if (PIECES.has("entreprise_zoom")) { zoom = new THREE.Group(); zoom.visible = false; batir("entreprise_zoom", zoom); g.add(zoom); }
  // Le halo tourne autour de la verticale, sur l'axe de la tour ; son ombre ne suivrait pas, il n'en porte pas sur la carte
  const halo = new THREE.Group(); halo.position.set(-.13, .7079, -.1); halo.rotation.x = -Math.PI / 2; batir("entreprise_halo", halo); halo.children.forEach(o => { o.castShadow = false; }); halo.name = "mobile"; halo.mouvement = (o, t) => { o.rotation.z = t * 1.6; }; g.add(halo);
  const assise = piece(assiseGeo, PEINTURE, 0, 0, 0); g.add(assise); assise.name = "assise";
  g.scale.set(e, e, e); g.position.set(x, 0, z); g.userData = { i: t.i, mobiles: [halo], ph: 0, assise, pied: e * .5, zoom, haut: 1.163 * e }; scene.add(g); followers.push(g);
  // Anneau qui pulse sur la case et liseré autour d'elle : la lecture se fait de loin
  const onde = anneauAuSol(R * .95, R * 1.05, new THREE.MeshBasicMaterial({ color: col(SIGNAL_PALE), transparent: true, opacity: .8, side: THREE.DoubleSide, depthWrite: false }));
  onde.position.set(t.x, 0, t.z); onde.userData = { i: t.i, dy: .05, ring: true, anneau: true }; scene.add(onde); followers.push(onde);
  const pollen = nuagePollen(70, R * 1.5, R * 2.1, .17); pollen.position.set(t.x, 0, t.z); pollen.userData = { i: t.i, pollen: true }; scene.add(pollen); followers.push(pollen);
  g.userData.signal = { matieres: [signal, onde.material], cible: null };
  return { g, lisere: ADRESSES.length > 1 ? ringOf([t], .1 * PS, or) : [] }; }
// Un liseré par adresse les distingue quand elles sont deux ; seule, sa case ne porte que la couleur de la décision
{ const poses = ADRESSES.map((a, k) => [a, TEINTE_RANG[k]]).filter(([a]) => a.tile && a.tile.land && !a.rangDansCase).map(([a, n]) => [a.tile, poserEntreprise(a.tile, CHARTE(n))]);
  for (const [t, b] of poses) ADRESSES.find(a => a.tile === t).batiment = b.g;
  adresseBand.set(poses.flatMap(([, b]) => b.lisere)); }

// Massifs de la vue Territoire : six modèles, étirés à la hauteur de l'altitude maximale, enneigés dès 2 300 m.
// À côté d'une maquette, un petit massif au fond de la case ; aucun sur celle d'une adresse, qui se soulève
const MASSIFS = [0, 1, 2, 3, 4, 5].map(k => ({ geo: PIECES.get(`massif_${k > 2 ? "neige_" : ""}${k % 3 + 1}`)[0].geo, poses: [] })), massifMat = voiler(roche(new THREE.MeshStandardMaterial({ vertexColors: true, roughness: .95, shadowSide: THREE.DoubleSide }), 7));
for (const t of land) { if ((t.alt < 900 && t.altMax < 1700) || avecAdresse.has(t.i)) continue;
  const m = MASSIFS[Math.floor(hash(t.c, t.r) * 3) + (t.altMax >= 2300 ? 3 : 0)], e = nCase[t.i] ? .42 : 1;
  m.poses.push({ t, x: t.x, y: t.baseH - .06 * PS, z: t.z - (e < 1 ? .58 * R : 0), ry: hash(t.r, t.c) * 6.283, sx: R * (e < 1 ? .45 : voisines[t.i].every(n => n && n.land) ? 1.04 : .84), sy: (.55 + 2.7 * Math.pow(t.altMax / 4800, .75)) * PS * (e < 1 ? .55 : 1) }); }
for (const { geo, poses } of MASSIFS) for (const zone of parZone(poses, 24)) { const m = instanced(geo, null, zone, mountains); m.material = massifMat; m.receiveShadow = true; }

// Bosquets de la vue Territoire : feuillus en plaine, conifères en altitude, oliviers en garrigue ;
// aucun sur une case qui porte une maquette, pour ne rien masquer
markers.vegetation = new THREE.Group(); scene.add(markers.vegetation);
// Feuillage blanc : chaque arbre y met sa teinte. Allégés sur la carte, qui en porte des milliers ; détaillés sur la tuile seule
const vegetal = nom => { const g = new THREE.Group(); modele(g, nom, 0, -SOL, 0, 1, 0, "!"); return { pres: fondre(g), loin: fondre(g, true) }; };
// Sous quelques pixels, un arbre n'est plus qu'une tache : un volume de quatre ou huit faces, au gabarit du modèle allégé
const silhouette = ({ loin }, forme, large, bas) => { loin.computeBoundingBox(); TAILLEES.add(forme); const { min, max } = loin.boundingBox, h = max.y - min.y, g = new THREE.Group();
  pose(g, forme, "!@feuillage", 0, min.y + h * bas - SOL, 0, (max.x - min.x) * large, h * (1 - bas), (max.z - min.z) * large); return fondre(g); };
const boule = new THREE.OctahedronGeometry(.5), cone = new THREE.ConeGeometry(.5, 1, 4, 1, true); boule.translate(0, .5, 0); cone.translate(0, .5, 0);
const FEUILLU = vegetal("feuillu"), CONIFERE = vegetal("conifere"), OLIVIER = vegetal("olivier"), ROCHER = vegetal("rocher");
const feuillus = [], coniferes = [], oliviers = [], enForet = new Set();
const casesTerrain = new Set(ADRESSES.flatMap(a => Object.values((a.verdict && a.verdict.couches) || {}).flat()).map(e => caseDe(e.case)));
for (const t of land) { if (nCase[t.i] || casesTerrain.has(t) || t.alt > 1700) continue;
  const n = t.alt > 900 ? 9 : t.alt > 300 ? 19 : MEDITERRANEE.has(t.dep) ? 7 : hash(t.r, t.c) < .35 ? 18 : 4, haut = t.alt > 900, bosquet = n > 9, [bx, bz] = [(hash(t.c, 5 + t.r) - .5) * .4 * R, (hash(t.r, 9 + t.c) - .5) * .4 * R]; if (bosquet) enForet.add(t.i);
  for (let j = 0; j < n; j++) { if (hash(t.c * 3 + j, t.r) < .25) continue;
    const a = hash(t.r + j, t.c) * 6.283, d = haut ? (.6 + .28 * hash(t.c, t.r + j)) * R : bosquet ? Math.sqrt(hash(t.c, t.r + j)) * .66 * R : (.25 + .5 * hash(t.c, t.r + j)) * R, x = t.x + (bosquet ? bx : 0) + Math.cos(a) * d, z = t.z + (bosquet ? bz : 0) + Math.sin(a) * d;
    const s = (.23 + .13 * hash(j, t.c + t.r)) * PS, y = solEn(t, x, z) - .02 * PS, resineux = haut || (t.alt > 500 && hash(j, t.r) < .45);
    const teinte = col(resineux ? "#3c6b3c" : MEDITERRANEE.has(t.dep) ? "#94a053" : choix(["#4f8a3a", "#5f963d", "#437a38", "#7a9c3e"], hash(j * 3, t.c))).offsetHSL(0, 0, (hash(x, z) - .5) * .07);
    (resineux ? coniferes : MEDITERRANEE.has(t.dep) ? oliviers : feuillus).push({ x, y, z, ry: a, sx: s, sy: s * (resineux ? 1.15 : 1), c: teinte }); } }
for (const [geo, loin, tous] of [[CONIFERE.loin, silhouette(CONIFERE, cone, 1.1, .08), coniferes], [FEUILLU.loin, silhouette(FEUILLU, boule, 1.3, .12), feuillus], [OLIVIER.loin, silhouette(OLIVIER, boule, 1.3, .12), oliviers]])
  for (const zone of parZone(tous, 16)) { const m = instanced(geo, null, zone, markers.vegetation), s = zone.reduce((n, o) => n + o.sy, 0) / zone.length; m.material = PEINTURE; m.receiveShadow = true; m.computeBoundingSphere(); m.userData.vues = { pres: geo, loin, taille: s, centre: m.boundingSphere.center }; }
// Parcelles : en plaine, hors des bois, de la garrigue et du rivage
land.forEach((t, i) => { const plaine = u => u && u.land && u.alt < 300 && !enForet.has(u.i) && !MEDITERRANEE.has(u.dep) ? 1 : 0, ici = plaine(t);
  for (let k = 0; k < 6; k++) for (let v = 0; v < 9; v++) { const [d, part] = SOMMET[v], q = (k + d) % 6; champs[i * FLOTS / 3 + k * 9 + v] = part === 1 ? (ici + plaine(voisines[i][(q + 5) % 6]) + plaine(voisines[i][q])) / 3 : ici; } });
geoTerre.attributes.champ.needsUpdate = true;

// Ce que le diagnostic sait autour de chaque adresse, une tuile par type
markers.terrain = new THREE.Group(); scene.add(markers.terrain);
// Sol peint et arbres de la case de l'adresse : un paysage, qui cacherait la couleur de la case dans « Décider »
markers.decor = new THREE.Group(); scene.add(markers.decor);
const ACCES = "acces", somme = (es, c) => es.reduce((a, e) => a + (e[c] || 0), 0);
const TEINTE_RESEAU = "#7d6bb0";
// `avis` : ce que la tuile change au projet. Neutre quand cela dépend de lui (une friche est un terrain à dépolluer, le trafic amène
// des clients et des bouchons) ou quand la réponse reste à obtenir (raccordement à étudier, adresse au bord d'un plan)
const TERRAIN = {
  friches: { avis: () => "neutre", nom: "Friche", pluriel: "friches", couleur: "#b07a4a", valeur: es => somme(es, "ha"), mot: es => `${fmt(somme(es, "ha"), 1)} ha`, seuils: "surface : 10 et 50 ha" },
  zones: { avis: () => "atout", nom: "Zone d'activité", pluriel: "zones d'activité", couleur: "#6f8aa3", valeur: es => somme(es, "ha"), mot: es => `${fmt(somme(es, "ha"), 1)} ha`, seuils: "surface : 20 et 100 ha" },
  seveso: { avis: () => "frein", nom: "Seveso", pluriel: "sites Seveso", couleur: "#c2571a", niveau: es => Math.min(3, 1 + es.filter(e => /haut/i.test(e.s)).length), mot: es => es.some(e => /haut/i.test(e.s)) ? "seuil haut" : "seuil bas", seuils: "seuil bas, un site seuil haut, plusieurs" },
  autoroute: { avis: (e, n) => n > 1 ? "atout" : "neutre", nom: "Entrée d'autoroute", couleur: "#4d6f94", niveau: ([e]) => e.min == null ? 1 : e.min <= 10 ? 3 : e.min <= 20 ? 2 : 1, seuils: "trajet : plus de 20 min, 20 min, 10 min" },
  port: { avis: () => "atout", nom: NOM_FRET.port, couleur: FRET.port }, aeroport: { avis: () => "atout", nom: NOM_FRET.aeroport, couleur: FRET.aeroport }, rail: { avis: () => "atout", nom: "Chantier rail-route", couleur: FRET.rail },
  reseau: { avis: ([e]) => e.etat === "ok" ? "atout" : "neutre", nom: "Raccordement", couleur: TEINTE_RESEAU, niveau: ([e]) => e.v, seuils: "HTA, zone grise, HTB" },
  risques: { avis: (e, n) => ["atout", "neutre", "frein"][n - 1], nom: "Plan de prévention", couleur: "#d9622b", niveau: ([e]) => e.v, seuils: "hors périmètre, à vérifier, dans le périmètre" },
  competences: { avis: (e, n) => ["frein", "neutre", "atout"][n - 1], nom: "Compétences", couleur: "#2f8fb8", valeur: ([e]) => e.v, seuils: "diplômés à 45 min : 130 000 et 760 000" },
  locaux: { avis: (e, n) => ["atout", "neutre", "frein"][n - 1], nom: "Prix des locaux", couleur: "#c99a1e", niveau: ([e]) => e.v, seuils: "médiane de la commune face à celle de la France : plus de 25 % en dessous, à 25 % près, plus de 25 % au-dessus", decor: "le chantier et sa grue sont un décor. Le prix vient des ventes de locaux existants (DVF) ; les ventes sur plan n'y entrent pas" },
  tissu: { avis: (e, n) => n > 2 ? "atout" : "neutre", nom: "Tissu économique", couleur: "#59727e", valeur: ([e]) => e.v, seuils: "établissements : 6 500 et 12 500", decor: "les commerces, le camion et les billets sont un décor, pas une mesure" },
  trafic: { avis: () => "neutre", nom: "Trafic", couleur: "#3b7f4a", valeur: ([e]) => e.v, seuils: "véhicules par jour : 14 000 et 32 000" },
  eau: { avis: (e, n) => n > 1 ? "frein" : "neutre", nom: "Restriction d'eau", couleur: "#2380a6", niveau: ([e]) => e.v, seuils: "vigilance, alerte, alerte renforcée ou crise" } };
const terrainObjs = [], tuilesTerrain = [];
for (const G of autourAdresses.values()) { const { t, genre, type, pole, es } = G, T = TERRAIN[type]; if (!T) continue;
  const deja = pole && fretObjs.find(o => o.p === pole);
  G.niv = deja ? deja.niv : T.niveau ? T.niveau(es) : T.valeur ? niveauDe(type, T.valeur(es)) : 1; G.avis = T.avis(es, G.niv);
  if (!pole) { const p = place(t), m = p.d * TAILLE_NIVEAU[G.niv - 1], g = installer(type, T.couleur, G.niv, G.avis); G.maquette = g;
    g.scale.set(m, m, m); g.position.set(p.x, 0, p.z); Object.assign(g.userData, { i: t.i, pied: m * .5, calque: markers.terrain }); markers.terrain.add(g); followers.push(g); tuilesTerrain.push(g); }
  else G.maquette = maquettes.fret.find(g => g.userData.fret === pole);
  terrainObjs.push({ genre, type, es, t, niv: G.niv });
  const [e] = es, nom = es.length > 1 && T.pluriel ? `${es.length} ${T.pluriel}` : genre === ACCES && type !== "autoroute" ? `${T.nom} le plus proche` : T.nom, proche = Math.min(...es.map(e => e.km ?? Infinity));
  const mesure = [T.mot ? T.mot(es) : e.mot, e.min == null ? "" : `${fmt(e.min)} min`, proche < Infinity ? `${es.length > 1 ? "dès " : ""}${fmt(proche, proche < 10 ? 1 : 0)} km` : ""].filter(Boolean).join(" · ");
  G.texte = `<b>${esc(nom[0].toUpperCase() + nom.slice(1))}</b> · ${esc([es.length === 1 && e.n && (e.n.length > 40 ? e.n.slice(0, 39) + "…" : e.n), mesure].filter(Boolean).join(", "))}`;
  if (!pole) G.maquette.userData.texte = G.texte;}
// Zone à 45 min de chaque adresse : un ruban de la couleur de l'adresse, posé sur le relief. Chaque sommet garde sa case,
// que `draper` relit quand le sol bouge
const procheTerre = (x, z) => { let mieux = land[0], d = Infinity; for (const t of land) { const e = (t.x - x) ** 2 + (t.z - z) ** 2; if (e < d) { d = e; mieux = t; } } return mieux.i; };
function rubanAuSol(points, demi, dy, matiere) { const pos = [], idx = [], cases = [], n = points.length; matiere.polygonOffset = true; matiere.polygonOffsetFactor = matiere.polygonOffsetUnits = -2;
  points.forEach(([x, z], k) => { const [ax, az] = points[(k + n - 1) % n], [bx, bz] = points[(k + 1) % n], l = Math.hypot(bx - ax, bz - az) || 1, nx = (bz - az) / l * demi, nz = -(bx - ax) / l * demi, i = procheTerre(x, z), a = k * 2, b = (k + 1) % n * 2;
    pos.push(x - nx, 0, z - nz, x + nx, 0, z + nz); cases.push(i, i); idx.push(a, a + 1, b, a + 1, b + 1, b); });
  const geo = new THREE.BufferGeometry(); geo.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3)); geo.setIndex(idx); const m = new THREE.Mesh(geo, matiere); m.frustumCulled = false; m.renderOrder = 2; m.userData = { i: cases[0], cases, dy, anneau: true }; return m; }
ADRESSES.forEach((A, k) => { const B = A.verdict && A.verdict.bassin; if (!B || !B.contour.length || !A.tile) return;
  // Liseré sombre dessous : le doré seul se perdrait dans les champs
  for (const c of B.contour) for (const [demi, dy, teinte] of [[.075 * PS, .05, "encre"], [.045 * PS, .07, TEINTE_RANG[k]]]) { const m = rubanAuSol(c, demi, dy, new THREE.MeshBasicMaterial({ color: col(CHARTE(teinte)), side: THREE.DoubleSide })); m.renderOrder = teinte === "encre" ? 2 : 3; markers.terrain.add(m); followers.push(m); }
});
preparerSemis();

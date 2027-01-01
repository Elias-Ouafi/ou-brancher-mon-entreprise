// Repères : sites clés en main, zones RTE, adresse
const caseDe = ref => ref ? tileAt(...ref) : null;
// Une à six adresses (les suivantes voyagent sous `autres`) ; la première porte le bâtiment
const ADRESSES = DATA.adresse ? [DATA.adresse, ...(DATA.adresse.autres || [])] : [];
const CLASSE_RANG = ["", " deux", " r3", " r4", " r5", " r6"], TEINTE_RANG = ["soleil", "feuille", "rang3", "rang4", "rang5", "rang6"];
const rang = k => `<b class="rang${CLASSE_RANG[k] || ""}">${k + 1}</b>`;
let courante = 0;
// Un critère non évalué ne s'affiche pas ; son nom reste dans le compte des facteurs, et une condition non lue garde le sceau « ? »
const sansNonLus = phrase => phrase.replace(/ \(non évalué[^)]*\)/, "");
for (const { verdict: V } of ADRESSES) if (V) { V.phrase = sansNonLus(V.phrase); V.tus = V.criteres.filter(c => c.etat === "inconnu"); for (const l of ["criteres", "resume"]) V[l] = V[l].filter(c => c.etat !== "inconnu"); }
const VERDICT = DATA.adresse && DATA.adresse.verdict;
const followers = [];
const markers = { sites: new THREE.Group(), zones: new THREE.Group() }; scene.add(markers.sites, markers.zones);
const depTiles = {}; for (const t of land) (depTiles[t.dep] ||= []).push(t);
const ringMat = new THREE.MeshBasicMaterial({ color: col(CHARTE("encre")), transparent: true, opacity: .8, side: THREE.DoubleSide, depthWrite: false });
const zoneObjs = DATA.zones.map(z => ({ z, t: caseDe(z.case) })).filter(o => o.t && o.t.land);
for (const { t } of zoneObjs) { const m = anneauAuSol(R * .88, R * .97, ringMat);
  m.position.set(t.x, 0, t.z); m.userData = { i: t.i, dy: .035, anneau: true }; markers.zones.add(m); followers.push(m); }
for (const a of ADRESSES) a.tile = caseDe(a.case);
const adresseTile = DATA.adresse ? DATA.adresse.tile : null;
// Des adresses sur la même case n'ont qu'un bâtiment, celui de la première
ADRESSES.forEach((a, k) => { a.rangDansCase = ADRESSES.slice(0, k).filter(b => b.tile === a.tile).length; });
const tuilesAdresses = ADRESSES.filter(a => a.tile && !a.rangDansCase).map(a => a.tile);
// Soulèvement de la case lue : au-delà, ses talus deviennent des falaises
const LEVEE = .15 * PS;

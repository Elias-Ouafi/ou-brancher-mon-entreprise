function legendeBassin() { const zones = ADRESSES.map((A, k) => [A, k, A.verdict && A.verdict.bassin]).filter(([A, , B]) => B && A.tile && A.tile.g === carte);
  if (!zones.length) return "";
  return `<h3>Zone à ${zones[0][2].min} min</h3>${zones.map(([, k, B]) => `<div class="filieres"><span><i style="background:${CHARTE(TEINTE_RANG[k])}"></i>Diplômés du supérieur</span><span>${fmt(B.sup)}</span><span>CAP-BEP ou bac</span><span>${fmt(B.cap)}</span><span>Habitants de 15 ans ou plus</span><span>${fmt(B.hab)}</span></div>`).join("")}<p>D'où l'on rejoint l'adresse en ${zones[0][2].min} min en voiture, sans embouteillage (IGN), hors enclaves mal desservies ; le tracé s'arrête à la frontière. Habitants non scolarisés, retraités compris, des communes dont le centre est dans la zone (Insee, recensement ${esc(zones[0][2].an)}) : ni des actifs disponibles, ni une clientèle mesurée.</p>`; }
function legendeFormation() { const ps = formationObjs.filter(o => o.t.g === carte).map(o => o.p), somme = c => ps.reduce((a, p) => a + p[c], 0);
  return `<h3>Formation</h3>${ps.length ? `<div class="filieres"><span><i style="background:${FORMATION}"></i>Pôles de formation</span><span>${ps.length}</span><span>Universités</span><span>${fmt(somme("u"))}</span><span>Écoles</span><span>${fmt(somme("ec"))}</span><span>Lycées (BTS, prépas)</span><span>${fmt(somme("ly"))}</span></div>` : "<p>Aucun pôle de formation au-dessus du seuil sur cette carte.</p>"}<p>Étudiants inscrits${ps.length ? ` à la rentrée ${ps[0].a}` : ""} dans les communes d'au moins ${GR[carte].code ? "1 000" : "3 000"} étudiants${GR[carte].code ? "" : " (1 000 en Corse)"} (ministère chargé de l'Enseignement supérieur), additionnées par case. Dit où l'on forme, pas qui est disponible : les étudiants peuvent partir.</p>`; }
const PODIUM = `<div class="podium">${[1, 2, 3].map(n => `<span><i>${"<b></b>".repeat(n)}</i>niveau ${n}</span>`).join("")}</div>`;
const legendeSelection = () => `<h3>Case choisie</h3><p>La lumière reste sur la case choisie et celles dont elle dépend, la brume couvre les autres. Liseré vert : une case voisine est dans une zone d'emploi où les entreprises tiennent mieux (vue « Décider »).</p>`;
const legendeSocles = () => `<h3>Socle des tuiles</h3><div class="teintes">${Object.entries(SOCLES).map(([a, c]) => `<span><i style="background:${c}"></i>${MOT_AVIS[a]}</span>`).join("")}</div><p>Vert : zone d'activité, site clé en main, fret, formation, autoroute à 20 min ou moins, raccordement courant, hors du périmètre des plans, vivier dans le quart haut, locaux plus de 25 % sous la médiane nationale, tissu du troisième niveau, centrale nucléaire. Rouge : Seveso, adresse dans le périmètre d'un plan, vivier dans le quart bas, locaux plus de 25 % au-dessus, eau restreinte dès l'alerte. Noir : cela dépend du projet ou reste à vérifier (autre centrale, friche, trafic, niveau intermédiaire). L'atout du nucléaire, électricité peu carbonée et production abondante, vaut pour tout le réseau : être à côté d'une centrale ne change ni le carbone, ni la puissance raccordable à l'adresse. Repère de lecture : la conclusion ne vient que de la fiche.</p>`;
const legendeNiveaux = () => `<h3>Niveau des tuiles</h3>${PODIUM}<p>Chaque type de tuile a trois niveaux, qui se lisent au socle (un, deux ou trois gradins, puis des balises lumineuses), à la taille et à ce qu'elle porte. Le niveau mesure l'importance, pas la qualité : un risque de niveau 3 est plus contraignant. Seuils pris dans la répartition des données, sans valeur officielle. Production : 400 et 800 MW (nucléaire : 2 500 et 4 500 ; Corse et outre-mer : 60 et 150). Ports : 10 et 40 Mt (1,5 et 4). Aéroports : 40 000 et 200 000 t (10 000 et 30 000). Rail-route : 3 et 5 km de voies. Formation : 10 000 et 40 000 étudiants (3 000 et 10 000). Sites clés en main : prêts après 2026, en 2026, avant.</p>`;
function legendeAdresse() { if (!ADRESSES.length) return ""; const ici = terrainObjs.filter(o => o.t.g === carte), types = Object.entries(TERRAIN).filter(([k]) => ici.some(o => o.type === k));
  return `<h3>Autour de l'adresse</h3><div class="filieres">${types.map(([k, T]) => `<span>${T.nom}</span><span>niveau ${Math.max(...ici.filter(o => o.type === k).map(o => o.niv))}</span>`).join("")}</div><p>Les tuiles qui comptent pour l'adresse sautent l'une après l'autre et restent en pleine lumière, la brume couvre les autres : le pôle de fret le plus proche de chaque mode (port, aéroport, rail-route), l'entrée d'autoroute la plus rapide à rejoindre et ce que le diagnostic a trouvé autour. Un clic sur une autre case déplace la lumière sur elle. La fiche et le survol donnent les noms ; le temps en voiture s'affiche quand il a été calculé.</p><p>Une tuile par type et par case, éléments additionnés : friches de 1 ha ou plus à moins de 10 km (Cartofriches, Cerema), zones d'activité de la BD TOPO et sites Seveso en exploitation (Géorisques) à moins de 5 km, huit au plus par type. Sur la case de l'adresse, une tuile par critère évalué ; elle décrit la commune ou la zone, pas un lieu. Un type absent : rien trouvé, ou non évalué ; le diagnostic le dit. Les objets sont posés sur leur case (quelques km), pas à leur adresse exacte.</p><p>Seuils : ${types.filter(([, T]) => T.seuils).map(([, T]) => `${T.nom.toLowerCase()}, ${T.seuils}`).join(" ; ")}.</p>${types.filter(([, T]) => T.decor).map(([, T]) => `<p>${T.nom} : ${T.decor}.</p>`).join("")}`; }
// « Décider » selon la puissance : un anneau par domaine de tension autour de l'adresse, celui du projet teinté selon le
// critère Raccordement. Ce ne sont pas des distances : la légende le dit
markers.tension = new THREE.Group(); scene.add(markers.tension);
for (const a of ADRESSES) { const t = a.tile, rac = a.verdict && a.verdict.raccordement, seuils = DATA.seuils || [];
  if (!rac || !t || !t.land || a.rangDansCase || !seuils.some(s => s.d === rac.domaine)) continue;
  const etat = (a.verdict.criteres.find(c => c.nom === "Raccordement") || {}).etat, teinte = CHARTE({ ok: "vert", attention: "orange" }[etat] || "encre");
  seuils.forEach((s, k) => { const actif = s.d === rac.domaine, r = R * (1.7 + .45 * k), w = R * (actif ? .1 : .03);
    const m = anneauAuSol(r - w, r + w, new THREE.MeshBasicMaterial({ color: col(actif ? teinte : CHARTE("discret")), transparent: true, opacity: actif ? .9 : .45, side: THREE.DoubleSide, depthWrite: false }));
    m.position.set(t.x, 0, t.z); m.userData = { i: t.i, dy: .04, anneau: true }; markers.tension.add(m); followers.push(m);
  }); }

// Seul texte de la carte : les villes des adresses et les chefs-lieux de région. Taille fixe à l'écran, par-dessus les maquettes
const villes = [], CARTEL = 64;
function nommer(nom, t, choisie) { const cv = document.createElement("canvas"), c = cv.getContext("2d"), police = `${choisie ? 700 : 600} ${choisie ? 34 : 28}px ${getComputedStyle(document.body).fontFamily}`; c.font = police;
  cv.width = Math.ceil(c.measureText(nom).width) + 32; cv.height = CARTEL; c.font = police; c.textAlign = "center"; c.textBaseline = "middle"; c.lineJoin = "round"; c.lineWidth = 9; c.strokeStyle = CHARTE("papier"); c.fillStyle = CHARTE("encre");
  c.strokeText(nom, cv.width / 2, CARTEL / 2); c.fillText(nom, cv.width / 2, CARTEL / 2);
  const tex = new THREE.CanvasTexture(cv); tex.colorSpace = THREE.SRGBColorSpace; tex.generateMipmaps = false; tex.minFilter = THREE.LinearFilter;
  const s = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, transparent: true, depthTest: false, depthWrite: false, fog: false, toneMapped: false })); s.renderOrder = 10; s.raycast = () => {}; s.center.set(.5, 1.25); s.visible = false; scene.add(s); villes.push({ s, t, choisie, l: cv.width }); }
document.fonts.ready.then(() => { const parCase = new Map(); for (const A of ADRESSES) if (A.tile && A.commune) parCase.set(A.tile, new Set([...(parCase.get(A.tile) || []), A.commune]));
  for (const [t, noms] of parCase) nommer([...noms].join(" · "), t, true);
  for (const v of DATA.villes || []) { const t = caseDe(v.case); if (t && t.land && !parCase.has(t)) nommer(v.n, t, false); } });
// Un nom qui en couvrirait un autre s'efface, les villes des adresses passant d'abord
const enVue = new THREE.Vector3();
function placerVilles(monde) { const demi = Math.tan(camera.fov * Math.PI / 360), poses = [];
  for (const v of villes) { const { s, t } = v; s.position.set(t.x, curH[t.i], t.z + R * .8); const d = -enVue.copy(s.position).applyMatrix4(camera.matrixWorldInverse).z, px = 2 * demi * d / innerHeight; s.scale.set(v.l * px / 2, CARTEL * px / 2, 1);
    enVue.copy(s.position).project(camera); const x = enVue.x * innerWidth / 2, y = enVue.y * innerHeight / 2;
    s.visible = d > 0 && (v.choisie || !monde) && !poses.some(p => Math.abs(p.x - x) < (p.l + v.l) / 4 && Math.abs(p.y - y) < CARTEL / 2); if (s.visible) poses.push({ x, y, l: v.l }); } }

// Lentilles
const ramp = (stops, s) => { s = Math.max(0, Math.min(1, s)); const n = stops.length - 1, k = Math.min(n - 1, Math.floor(s * n)); return col(stops[k]).lerp(col(stops[k + 1]), s * n - k); };
// Seule la vue « Décider » porte des fausses couleurs : rouge sous la France, blanc sans écart établi, vert au-dessus
const NOTE = ["#c0392b", "#e8a59a", "#f4edd8", "#8fd07f", "#1f9a4a"];
const TEINTES = [[MER, "mer"], ["#5f8f3e", "plaines et forêts"], ["#b0a35f", "garrigue"], ["#41632f", "forêts et collines"], ["#8f8c82", "montagne"], ["#f1f3f4", "neige"]];
// Note électrique de chaque case, lue dans la fiche seulement, de -1 (défavorable) à +1 (favorable) : zone RTE prioritaire et site clé en main proches,
// postes 400 kV, contraintes RTE prévues au-delà de la médiane (4 par département), carbone, équilibre régional et relief
const enCases = (a, b) => Math.hypot(a.x - b.x, a.z - b.z) / HW;
const siteCases = DATA.sites.map(s => caseDe(s.case)).filter(t => t && t.land), POIDS_ZONE = { P1: 1, P2: .8, P3: .6 }; // codes du SDDR, jamais affichés
for (const t of land) { const d = DEP[t.dep] || {}, r = [];
  const zone = Math.max(0, ...zoneObjs.filter(o => o.t.g === t.g).map(o => (POIDS_ZONE[o.z.pr] || .6) * Math.max(0, 1 - enCases(t, o.t) / 3)));
  const site = Math.max(0, ...siteCases.filter(c => c.g === t.g).map(c => Math.max(0, 1 - enCases(t, c) / 2)));
  const eq = d.tc ? Math.max(-1, Math.min(1, Math.log2(d.tc) / 2)) : 0, contraintes = Math.max(0, Math.min(1, ((d.k || 0) - 4) / 16));
  const relief = t.alt >= 900 || t.altMax >= 2000 ? .5 : t.alt >= 600 ? .25 : 0, carbone = d.co2 > 100 ? .6 : 0, postes = d.p3 > 0 ? .1 : d.p === 0 ? -.2 : 0;
  t.elec = Math.max(-1, Math.min(1, .6 * zone + .25 * site + .15 * eq + postes - .35 * contraintes - relief - carbone));
  if (zone > .2) r.push("zone RTE prioritaire proche"); if (site > .2) r.push("site clé en main proche"); if (d.p3 > 0) r.push("poste 400 kV dans le département");
  if (d.k >= 10) r.push(`${d.k} contraintes RTE prévues`); if (relief) r.push("relief"); if (carbone) r.push("électricité carbonée"); if (eq < -.3) r.push("région importatrice");
  t.raisons = r; }
// Couleur de la vue « Décider » : la survie à 3 ans de la zone d'emploi face à la France, à activités égales. Deux adresses d'une même
// case ont parfois deux zones : la première donne la sienne, pour que la case dise ce que dit sa fiche
const RANG_SURVIE = { "au-dessus": 1, comparable: 0, "en dessous": -1 }, NON_EVALUE = "#a4aaa8", MOT_SURVIE = { "au-dessus": "plus qu'en France", comparable: "comme en France", "en dessous": "moins qu'en France" };
for (const A of ADRESSES) if (A.tile && !A.rangDansCase && A.verdict && A.verdict.survie) A.tile.zone = (DATA.survie || []).find(z => z.code === A.verdict.survie.code) || A.tile.zone;
const couleurSurvie = t => col(t.zone ? NOTE[2 + 2 * RANG_SURVIE[t.zone.pos]] : NON_EVALUE);
const survieCase = t => t.zone ? `${fmt(100 * t.zone.p, 1)} % encore actifs, ${MOT_SURVIE[t.zone.pos]} (zone d'emploi ${t.zone.n})` : "non évalué dans cette zone d'emploi";
// Cases qui partagent un bord avec `t` et dont la zone d'emploi est mieux placée face à la France, la meilleure d'abord : seulement à
// la limite de deux zones, la survie étant la même dans toute une zone
const DIRECTIONS = ["au sud-est", "à l'est", "au nord-est", "au nord-ouest", "à l'ouest", "au sud-ouest"];
const meilleures = t => t && t.land && t.zone ? voisines[t.i].map((n, k) => ({ n, k })).filter(({ n }) => n && n.land && n.zone && RANG_SURVIE[n.zone.pos] > RANG_SURVIE[t.zone.pos]).sort((a, b) => RANG_SURVIE[b.n.zone.pos] - RANG_SURVIE[a.n.zone.pos] || b.n.zone.p - a.n.zone.p) : [];
// Les deux tuiles à leur place réelle, le nord en haut ; la raison se lit au survol et au lecteur d'écran
function placeTuile(t) { const l = meilleures(t); if (!l.length) return '<div class="tuile-place" id="tuilePlace"></div>';
  const [{ n, k }] = l, a = (30 + 60 * k) * Math.PI / 180, x = 56 * Math.sin(a), y = 56 * Math.cos(a), lieu = s => `left:${128 + s * x}px;top:${118 + s * y}px`;
  const mot = `Case voisine ${DIRECTIONS[k]}, mieux notée : ${survieCase(n)}. Case choisie : ${survieCase(t)}. Indicatif : un constat sur deux zones d'emploi, l'adresse exacte n'est pas étudiée.${l.length > 1 ? ` ${l.length} cases voisines sont mieux notées, la première est montrée.` : ""}`;
  return `<div class="paire" role="img" aria-label="${esc(mot)}" title="${esc(mot)}"><div class="tuile-place" id="tuilePlace" style="${lieu(-1)}"></div><img id="voisine" alt="" style="${lieu(1)}"></div>`; }
const noteElectrique = t => `Raccordement de la case ${avis(t.elec)}${t.raisons.length ? " : " + t.raisons.join(", ") : ""}. Indicatif : l'adresse exacte n'y est pas étudiée, seule une étude Enedis ou RTE fait foi.`;
const avis = n => n > .15 ? "favorable" : n < -.15 ? "défavorable" : "neutre";
// Les deux vues portent les mêmes tuiles : seuls le sol et le paysage changent
const TUILES_DECISION = ["sites", "zones", "production", "fret", "formation", "terrain"];
const LENS = {
  decision: { tile: t => [couleurSurvie(t), t.baseH], show: [...TUILES_DECISION, "tension"],
    legend: () => `<h3>Survie à 3 ans</h3><div class="teintes">${[[NOTE[4], "plus qu'en France"], [NOTE[2], "écart non établi"], [NOTE[0], "moins qu'en France"], [NON_EVALUE, "non évalué"]].map(([c, n]) => `<span><i style="background:${c}"></i>${n}</span>`).join("")}</div><p>Part des établissements employeurs encore actifs trois ans après leur ouverture${DATA.survie && DATA.survie.length ? `, de ${DATA.survie[0].a0} à ${DATA.survie[0].a1}` : ""}, dans la zone d'emploi, face à la France à activités égales (Insee, Sirene). Toutes activités, faute d'assez d'ouvertures par secteur. Une case prend la zone de la commune la plus proche de son centre.</p><p>Un constat sur la zone : ni l'effet du lieu, ni les chances du projet. Une case verte peut porter un obstacle, que les tuiles et la fiche signalent.</p>${legendeSelection()}<h3>Raccordement</h3><p>Anneaux autour de votre site : les domaines de tension (HTA, zone grise, HTB), celui de votre puissance en couleur ; ce ne sont pas des distances. Anneau sombre au sol : zone prioritaire RTE (SDDR 2025), avec l'année de la capacité visée, sous réserve des autorisations et souvent des projets industriels ; sans année, simple exemple cité par RTE.</p>${legendeSocles()}${legendeNiveaux()}${legendeAdresse()}${legendeBassin()}${legendeProduction()}${legendeFret()}${legendeFormation()}` },
  // Paysage réel : couleurs naturelles et relief IGN, sans note ; l'électricité du territoire passe par l'encart
  territoire: { tile: t => [t.biome, t.baseH], show: ["mountains", "vegetation", "decor", ...TUILES_DECISION],
    legend: () => `<h3>Territoire</h3><div class="teintes">${TEINTES.map(([c, n]) => `<span><i style="background:${c}"></i>${n}</span>`).join("")}</div><p>Couleurs naturelles, hauteur selon l'altitude moyenne, sommets selon l'altitude maximale (IGN). Parcelles, arbres, détail des bâtiments et mouvements sont un décor, pas des données.</p>${legendeSelection()}${legendeSocles()}${legendeNiveaux()}${legendeAdresse()}${legendeBassin()}${legendeElectricite()}${legendeProduction()}${legendeFret()}${legendeFormation()}` },
};
// Carbone et prix moyen de la carte affichée : le prix est le même partout, seule la consommation le fait varier
const PRIX = DATA.prix || [];
const fourchettePrix = () => PRIX.length ? `${fmt(Math.min(...PRIX.map(p => p.e)), 2)} à ${fmt(Math.max(...PRIX.map(p => p.e)), 2)} €/kWh` : "n.d.";
const pillCo2 = v => v == null ? "" : v <= 100 ? '<span class="pill good">décarbonée</span>' : '<span class="pill bad">carbonée</span>';
function legendeElectricite() { const co2 = land.filter(t => t.g === carte).map(t => (DEP[t.dep] || {}).co2).filter(v => v != null);
  const lo = co2.length ? Math.min(...co2) : null, hi = co2.length ? Math.max(...co2) : null;
  const carbone = lo == null ? "n.d." : `${fmt(lo)}${hi > lo ? " à " + fmt(hi) : ""} g/kWh${pillCo2(lo > 100 || hi <= 100 ? hi : null)}`;
  return `<h3>Électricité</h3><div class="filieres"><span>Carbone du réseau</span><span>${carbone}</span><span>Prix moyen HTVA</span><span>${fourchettePrix()}</span></div><p>Carbone en cycle de vie, par région. Prix Eurostat des entreprises${PRIX.length ? " jusqu'à " + esc(PRIX[0].s) : ""}, identique partout (péréquation) : de ${PRIX.length ? fmt(PRIX[0].e, 2) : "n.d."} €/kWh sous 20 MWh par an à ${PRIX.length ? fmt(PRIX[PRIX.length - 1].e, 2) : "n.d."} au-delà de 150 000.</p>`; }
function legendeProduction() { const ps = prodObjs.filter(o => o.t.g === carte).map(o => o.p), tot = {};
  for (const p of ps) tot[p.f] = (tot[p.f] || 0) + p.mw;
  const lignes = Object.entries(tot).sort((a, b) => b[1] - a[1]).map(([f, mw]) => `<span><i style="background:${FILIERES[f] || "#7fe3ff"}"></i>${esc(nomFiliere(f))}</span><span>${fmt(mw)} MW</span>`).join("");
  const seuil = GR[carte].code ? 20 : 200;
  return `<h3>Production</h3>${lignes ? `<div class="filieres">${lignes}</div>` : "<p>Aucun pôle au-dessus du seuil sur cette carte.</p>"}<p>Puissance en service par commune et filière, installations d'au moins 10 MW (registre national, ODRÉ) ; pôles d'au moins ${seuil} MW${GR[carte].code ? "" : " (20 MW en Corse)"}. Taille et socle selon trois niveaux de puissance ; position au centre de la commune.</p>`; }
// Pôles de fret de la carte affichée, mode par mode, et les seuils qui les retiennent
function legendeFret() { const ps = fretObjs.filter(o => o.t.g === carte).map(o => o.p), zni = !!GR[carte].code;
  const lignes = Object.keys(FRET).map(m => [m, ps.filter(p => p.m === m)]).filter(([, l]) => l.length)
    .map(([m, l]) => `<span><i style="background:${FRET[m]}"></i>${esc(NOM_FRET[m])}</span><span>${l.length}</span>`).join("");
  return `<h3>Fret</h3>${lignes ? `<div class="filieres">${lignes}</div>` : "<p>Aucun pôle de fret au-dessus du seuil sur cette carte.</p>"}<p>Ports d'au moins ${zni ? "0,5" : "5"} Mt de marchandises par an hors tare (SDES${zni ? "" : " ; 0,5 Mt en Corse"}), aéroports d'au moins ${zni ? "3 000" : "20 000"} t de fret et de poste (DGAC${zni ? "" : " ; 3 000 t en Corse"}), dernière année publiée. Chantiers rail-route de SNCF Réseau (liste de 2022) d'au moins 2 km de voies de manutention : repère de capacité, aucun tonnage n'étant publié. HAROPA (Le Havre, Rouen, Paris) est publié d'un bloc et placé au Havre ; ports et aéroports au centre de leur commune.</p>`; }
let lens = "territoire", animating = true, relief = true, teintes = true, vueMonde = false, tuileLevee = null;
const ETENDUE_PAYS = ["pas encore de données", "prix et carbone de l'électricité", "chiffres locaux et électricité", "étude complète : relief, maquettes, adresse"];
const legendeMonde = () => `<h3>Le monde en tuiles</h3><div class="teintes">${[3, 2, 1, 0].map(e => `<span><i class="monde" style="background:${TEINTE_PAYS[e]}"></i>${ETENDUE_PAYS[e]}</span>`).join("")}</div><p>Un clic sur un pays ouvre ses chiffres. La teinte dit ce que l'outil connaît, pas si le pays convient. Chiffres locaux : survie, diplômés, prix des locaux et puissance disponible, selon ce que chaque pays publie ; la commande europe les donne à une adresse. Étude complète : France métropolitaine, Corse et les cinq départements d'outre-mer, agrandis à leur place ; les collectivités d'outre-mer n'ont pas de données. Contours des pays : Natural Earth (domaine public), frontières de fait. Une tuile ≈ ${fmt(2 * (DATA.monde ? DATA.monde.rayon * 10 : 0))} km.</p>`;
// La légende se lit en couleurs et en repères ; ses explications restent à un clic
const majLegende = () => { const L = LENS[lens], el = document.getElementById("legend"); el.innerHTML = vueMonde && DATA.monde ? legendeMonde() : typeof L.legend === "function" ? L.legend() : L.legend;
  const textes = [...el.querySelectorAll("p")]; if (!textes.length) return; const d = document.createElement("details"); d.className = "plus"; d.innerHTML = "<summary>Comment lire cette légende</summary>"; d.append(...textes); el.append(d); };
// La terre part sèche et reverdit par vagues depuis l'adresse, à la manière de Terra Nil : les vraies couleurs arrivent au passage du front
const depart = new Float64Array(land.length), passe = new Uint8Array(land.length).fill(1), VITESSE_VAGUE = 18; let vagueLancee = false;
function lancerVague(x, z) { vagueLancee = true; if (REDUCED) return; const t = performance.now() / 1000;
  // Au-delà de 20 s de trajet (l'outre-mer, vu de métropole), les cases sautent ensemble : la boucle d'animation s'arrête
  land.forEach((c, i) => { depart[i] = t + Math.min(20, Math.hypot(c.x - x, c.z - z) / VITESSE_VAGUE); passe[i] = 0; }); animating = true; }
function secherTerre() { if (REDUCED) return; depart.fill(Infinity);
  land.forEach((c, i) => { const s = col("#cdb68c").offsetHSL(0, 0, (hash(c.r, c.c) - .5) * .05); s.toArray(curC, i * 3); }); touchees.fill(1); majCouleurs(); }
// Curseur horaire : régions de la carte affichée qui ont un profil de 24 h (Corse, outre-mer hors Mayotte)
const HORAIRE = DATA.horaire || {};
let heure = null;
// Une carte d'outre-mer a toujours son curseur ; la Corse, sur la carte de la métropole, seulement quand la caméra la regarde
const tuilesHoraire = land.filter(t => HORAIRE[t.reg]); let corseVue = false, imageHoraire = 0;
const regionsHoraire = () => [...new Set(tuilesHoraire.filter(t => t.g === carte && (GR[carte].code || corseVue)).map(t => t.reg))];
const heureActive = () => heure !== null && regionsHoraire().length > 0;
// Rouge au-delà de 800 g, vert sous 100 g : le seuil décarboné reste lisible sur la teinte
const couleurCarbone = g => ramp(NOTE, 1 - g / 800);
const teinteHeure = (t, c) => heureActive() && HORAIRE[t.reg] ? c.clone().lerp(couleurCarbone(HORAIRE[t.reg][heure]), .5) : c;
function majHeure() { const panneau = document.getElementById("heure"), regions = regionsHoraire(); panneau.hidden = !regions.length; if (!regions.length) return;
  const r = regions[0], d = DATA.departements.find(x => x.r === r), g = heure === null ? null : HORAIRE[r][heure];
  document.getElementById("heureNom").textContent = d ? d.rn : "";
  document.getElementById("heureSortie").textContent = g === null ? "Glissez pour suivre la journée" : `${heure} h : ${fmt(g)} g CO₂e/kWh`;
  document.getElementById("heureRaz").hidden = heure === null; if (heure !== null) document.getElementById("heureCurseur").value = heure; }
function poserTuiles() { const L = LENS[lens];
  land.forEach((t, i) => { const [c0, h0] = L.tile(t), c = teinteHeure(t, c0), h = t === tuileLevee ? h0 + LEVEE : h0; c.toArray(tgtC, i * 3); tgtH[i] = h; if (REDUCED) { curH[i] = h; c.toArray(curC, i * 3); } });
  animating = relief = teintes = toutReposer = true; }
function setLens(name) { lens = name; eclairer(LUMIERES[name]); OMBRE_CONTACT.visible = name === "territoire"; PEINT.value = name === "territoire" ? 1 : .15; filet.material.opacity = name === "territoire" ? .09 : .2; const L = LENS[name]; poserTuiles();
  mountains.visible = L.show.includes("mountains");
  for (const [k, g] of Object.entries(markers)) g.visible = L.show.includes(k);
  document.querySelectorAll(".lens").forEach(b => b.setAttribute("aria-pressed", b.dataset.lens === name));
  eclairerLiens(choisies, caseChoisie); majLegende(); animating = relief = true; if (vagueLancee) lancerVague(controls.target.x, controls.target.z); }

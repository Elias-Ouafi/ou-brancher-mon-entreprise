// Verdict de l'adresse, ou fiche du département cliqué
const ICON = {
  factory: '<svg viewBox="0 0 24 24"><path d="M3 21V11l5 3v-3l5 3v-3l5 3V4h3v17H3Z" fill="#e3892b"/></svg>',
  pylon: '<svg viewBox="0 0 24 24"><path d="M12 2 7 22h2.2l1-4h3.6l1 4H17L12 2Zm-1.2 13 1.2-5 1.2 5h-2.4ZM5 7h14M6.5 11h11" stroke="#5b6670" stroke-width="1.7" fill="none"/></svg>',
  scale: '<svg viewBox="0 0 24 24"><path d="M12 3v17M6 20h12M4 7h16M4 7l-2.5 6h5L4 7Zm16 0-2.5 6h5L20 7Z" stroke="#58c4e6" stroke-width="1.7" fill="none"/></svg>',
  euro: '<svg viewBox="0 0 24 24"><path d="M17.5 6.5A7 7 0 1 0 17.5 17.5M4 10.5h9M4 13.5h9" stroke="#8a6d2f" stroke-width="1.8" fill="none" stroke-linecap="round"/></svg>',
  leaf: '<svg viewBox="0 0 24 24"><path d="M4 20C4 10 10 4 20 4c0 10-6 16-16 16Z" fill="#6fbf73"/></svg>',
};
const SYMBOLE = { obstacle: "×", ok: "✓", attention: "!", inconnu: "?", info: "i" };
const LIMITE = "La capacité de raccordement n'est pas publique : seule une étude Enedis ou RTE fait foi.";
const FRAICHEUR = `Carte générée le ${new Date(DATA.genereLe).toLocaleDateString("fr-FR")}. ${DATA.donnees || "Relief IGN, contours Etalab, indicateurs du gold."}`;
// Carte chiffrée : un bouton quand un détail existe, qui s'ouvre sous la grille
const cliquable = (cls, detail, contenu) => detail ? `<button class="${cls}" type="button" aria-expanded="false" data-detail="${esc(detail)}">${contenu}</button>` : `<div class="${cls}">${contenu}</div>`;
// Le seuil de décarbonation est au milieu de la jauge : l'échelle est dilatée sous le seuil, où se joue la lecture
function jaugeCarbone(g, seuil = 100) { const co2 = DATA.departements.map(d => d.co2).filter(v => v != null), max = Math.max(seuil * 2, g, ...co2), pos = g <= seuil ? g / seuil * .5 : .5 + (g - seuil) / (max - seuil) * .5;
  return `<span class="jauge" style="background:linear-gradient(90deg,var(--good) 44%,var(--warn) 56%,var(--bad))"><i style="left:${pos * 100}%"></i></span><span class="graduations"><span>0</span><span>seuil ${fmt(seuil)}</span><span>${fmt(max)}</span></span>`; }
function heroCarbone(g) { if (g == null) return `<div class="hero"><span class="k">${ICON.leaf}Électricité</span><span class="chiffre">n.d.</span></div>`;
  return `<div class="hero"><span class="k">${ICON.leaf}Électricité${g <= 100 ? '<span class="pill good">décarbonée</span>' : '<span class="pill bad">carbonée</span>'}</span><span class="chiffre">${fmt(g)}<small>gCO₂e/kWh</small></span>${jaugeCarbone(g)}</div>`; }
// Le prix se lit entre les tranches de consommation d'Eurostat : il dépend du volume, pas du lieu
const PRIX_MIN = PRIX.length ? Math.min(...PRIX.map(p => p.e)) : null, PRIX_MAX = PRIX.length ? Math.max(...PRIX.map(p => p.e)) : null;
function jaugePrix(e) { if (PRIX_MIN == null) return "";
  const repere = e != null ? `<i style="left:${Math.max(0, Math.min(1, (e - PRIX_MIN) / (PRIX_MAX - PRIX_MIN || 1))) * 100}%"></i>` : "";
  return `<span class="jauge" style="background:linear-gradient(90deg,var(--good),var(--soleil),var(--warn))">${repere}</span><span class="graduations"><span>${fmt(PRIX_MIN, 2)} €/kWh</span><span>selon la conso.</span><span>${fmt(PRIX_MAX, 2)}</span></span>`; }
const heroPrix = (bas = PRIX_MIN, haut = PRIX_MAX, jauge = jaugePrix(null)) => `<div class="hero"><span class="k">${ICON.euro}Prix moyen</span><span class="chiffre fourchette">${bas == null ? "n.d." : `${fmt(bas, 2)} à ${fmt(haut, 2)}<small>€/kWh HTVA</small>`}</span>${jauge}</div>`;
const mini = (nom, valeur, etat, detail) => cliquable(`mini ${esc(etat)}`, detail, `<span class="s ${esc(etat)}" aria-label="${esc((PILL[etat] || PILL.info)[1])}">${SYMBOLE[etat] || "i"}</span><span><span class="k">${esc(nom)}</span><span class="v">${valeur}</span></span>`);
const PILL = { obstacle: ["bad", "obstacle relevé"], ok: ["good", "favorable"], attention: ["warn", "à vérifier"], inconnu: ["neutre", "non évalué"], info: ["neutre", "pour information"] };
const cityEl = document.getElementById("city");
const genre = (classes = "") => { cityEl.className = "city frame " + classes; };
// Écran étroit : l'en-tête prend presque toute la hauteur, la fiche entière défile. Sans `corps`, la maquette se coupe au bord de la fiche
const ETROIT = matchMedia("(max-width: 760px)");
// La fiche dépliée y cacherait la carte dès l'ouverture
let reduite = ETROIT.matches;
ETROIT.addEventListener("change", () => { const suite = cityEl.querySelector(".suite"); if (suite) suite.classList.toggle("corps", !ETROIT.matches); });
const CHEVRON = '<svg class="chevron" viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/></svg>';
const ficheVide = () => { selBand.set([]); cityEl.style.removeProperty("--rc"); cacherTuile();
  const ts = land.filter(t => t.g === carte), deps = new Set(ts.map(t => t.dep)).size;
  genre(); cityEl.innerHTML = `<header><h2>${esc(nomCarte(carte))}</h2><div class="sub">${ts.length} cases d'environ ${fmt(GR[carte].rayonKm * 2, GR[carte].code ? 1 : 0)} km · ${deps} département${deps > 1 ? "s" : ""}</div></header><div class="vide">${APP ? "« Nouvelle analyse », en haut, ouvre la saisie d'une ou deux adresses. " : "Pour choisir une adresse depuis la carte : python -m ingestion.cli app. "}Cliquez sur une case pour afficher les indicateurs de son département, sur un autre pays pour ses chiffres. Changez de carte ou de lentille en bas à droite (touches 1 et 2 pour les lentilles).</div>${sources()}`; };
// Niveau de preuve, tu quand le détail affiché commence déjà par lui
const preuve = (c, detailLu) => !c.preuve || (detailLu && c.detail.toLowerCase().startsWith(c.preuve)) ? "" : `<small class="preuve">${esc(c.preuve)}</small>`;
const part = v => `${fmt(v * 100, v < .01 ? 2 : 1)} %`;
const MESURES_COMMUNE = [["Habitants de 15 ans et plus", p => fmt(p.nb_habitants)], ["Salariés", p => fmt(p.nb_salaries)], ["Habitants à 30 km", p => fmt(p.nb_habitants_30_km)], ["Écart d'activités", p => p.ecart_activites == null ? "—" : part(p.ecart_activites)],
  ["Survie à 3 ans de la zone d'emploi", p => `${p.part_active == null ? "non évaluée" : `${part(p.part_active)}, ${MOT_SURVIE[p.position_france]}`}<small>${esc(p.zone_emploi)}${p.nb_ouvertures == null ? "" : `, ${fmt(p.nb_ouvertures)} ouvertures`}</small>`]];
// Un constat hors conclusion : ordre alphabétique, aucune couleur
function comparables(C) { if (!C) return ""; if (!C.communes.length) return `<p class="annexe">Communes comparables : non disponible, ${esc(C.motif)}.</p>`;
  return `<details class="annexe"><summary>Communes comparables<small>${C.communes.length - 1} lieux semblables, pour information</small></summary><p>${esc(C.intro)}.</p>
  <table class="comparables"><thead><tr><th>Commune</th>${MESURES_COMMUNE.map(([nom]) => `<th>${nom}</th>`).join("")}</tr></thead><tbody>${C.communes.map((p, k) => `<tr><th scope="row">${esc(p.commune)} (${esc(p.code_departement)})${k ? "" : "<small>commune de l'adresse</small>"}<small>${p.secteurs.map(s => `${esc(s.secteur)} ${part(s.part_salaries)}`).join(", ")}</small></th>${MESURES_COMMUNE.map(([nom, dire]) => `<td data-nom="${nom}"><span>${dire(p)}</span></td>`).join("")}</tr>`).join("")}</tbody></table>
  ${C.limite ? `<details><summary>Limites</summary><p>${esc(C.limite)}</p></details>` : ""}</details>`; }
// Fichiers téléchargés : la liste se construit à l'ouverture, la fiche reste légère
const LUES = DATA.sources.filter(s => s.f.length), NON_LUES = DATA.sources.filter(s => !s.f.length);
const sources = () => `<details class="annexe sources"><summary>Fichiers sources<small>${LUES.length ? `connus pour ${LUES.length} jeu${LUES.length > 1 ? "x" : ""} de données sur ${DATA.sources.length}` : "non disponible"}</small></summary><div></div></details>`;
const taille = o => o < 1e3 ? `${o} octets` : o < 1e6 ? `${fmt(o / 1e3, 1)} ko` : `${fmt(o / 1e6, 1)} Mo`;
const fichier = f => `<li><a href="${esc(f.u)}" target="_blank" rel="noopener noreferrer">${esc(f.u)}</a><span>${taille(f.o)}, téléchargé le ${new Date(f.d).toLocaleDateString("fr-FR")}</span><code>SHA-256 ${esc(f.h)}</code></li>`;
const FICHIERS_VISIBLES = 3;
const listeSources = () => `<p>Les fichiers d'où viennent les chiffres de la carte. Les réponses demandées en ligne pour une adresse (trajets, urbanisme) n'y figurent pas.</p>${LUES.map(s => { const liste = `<ul>${s.f.map(fichier).join("")}</ul>`;
  return `<h4>${esc(s.n)}${s.s === "partiel" ? "<small>relevé partiel : d'autres fichiers, plus anciens, ne sont pas connus</small>" : ""}</h4>${s.f.length > FICHIERS_VISIBLES ? `<details><summary>${s.f.length} fichiers</summary>${liste}</details>` : liste}`; }).join("")}${NON_LUES.length ? `<h4>Non disponible</h4><p>Fichier d'origine inconnu, le jeu ayant été chargé avant ce relevé, ou jeu absent : ${esc(NON_LUES.map(s => s.n).join(", "))}.</p>` : ""}`;
cityEl.addEventListener("toggle", e => { const zone = e.target.matches(".sources") && e.target.lastElementChild; if (zone && !zone.innerHTML) zone.innerHTML = listeSources(); }, true);
// Ordre de lecture, le même pour la case et pour la fiche : ce qui peut bloquer, ce qui départage dans l'ordre du projet, puis le
// contexte ; à rang égal, défavorable, à vérifier, favorable
const CONTEXTE = 100, BLOQUANTS = ["reseau", "risques", "eau"], CRITERE_TUILE = { competences: "Compétences", locaux: "Prix des locaux", autoroute: "Accès", tissu: "Tissu économique", trafic: "Trafic" };
const rangLecture = G => BLOQUANTS.includes(G.type) ? 0 : CRITERE_TUILE[G.type] ? 1 + G.adresses[0].verdict.criteres.findIndex(c => c.nom === CRITERE_TUILE[G.type]) : CONTEXTE;
const poidsAvis = (avis, etat) => avis === "frein" || etat === "obstacle" ? 0 : etat === "attention" || (avis === "neutre" && etat !== "info") ? 1 : 2;
// La tuile « Plan de prévention » passe au rouge dans le périmètre, l'état du critère reste « à vérifier » : la tuile donne le rang
const poidsCritere = (V, c) => { const f = (V.facteurs || []).find(e => e.t === { Raccordement: "reseau", Risques: "risques" }[c.nom]); return poidsAvis(f ? TERRAIN[f.t].avis([f], f.v) : "", c.etat); };
// Ce que porte la case, en noms courts : la maquette se lit, le nom la confirme
const contenuCase = t => { const l = [
  ...[...autourAdresses.values()].filter(G => G.t === t && !G.pole && G.texte).map(G => [SOCLES[G.avis], G.texte, G.avis, rangLecture(G), G.es[0].etat]),
  ...fretObjs.filter(o => o.t === t).map(o => [SOCLES.atout, `<b>${esc(NOM_FRET[o.p.m])}</b> · ${esc(o.p.n)}`, "atout"]),
  ...formationObjs.filter(o => o.t === t).map(o => [SOCLES.atout, `<b>Formation</b> · ${nomFormation(o.p)}, ${fmt(o.p.e)} étudiants`, "atout"]),
  ...DATA.sites.filter(s => caseDe(s.case) === t).map(s => [SOCLES.atout, `<b>Site clé en main</b> · ${esc(s.n)}`, "atout"]),
  ...prodObjs.filter(o => o.t === t).map(o => [SOCLES[avisFiliere(o.p.f)], `<b>${esc(nomFiliere(o.p.f))}</b> · ${esc(o.p.n)}, ${fmt(o.p.mw)} MW`, avisFiliere(o.p.f)]),
  ...zoneObjs.filter(o => o.t === t).map(o => [CHARTE("encre"), `<b>Zone prioritaire RTE</b> · ${esc(o.z.n)}`]) ];
  l.sort((a, b) => (a[3] ?? CONTEXTE) - (b[3] ?? CONTEXTE) || poidsAvis(a[2], a[4]) - poidsAvis(b[2], b[4]));
  if (!l.length) l.push([srgb(t.biome), t.sansAlt ? "altitude non disponible" : t.altMax >= 1000 ? `jusqu'à ${fmt(t.altMax)} m` : `${fmt(t.alt)} m d'altitude`]);
  return `<ul class="tuile-contenu" aria-label="Sur cette case">${l.map(([c, x, avis]) => `<li><i style="background:${c}"${avis ? ` role="img" aria-label="${MOT_AVIS[avis]}" title="${MOT_AVIS[avis]}"` : ""}></i>${x}</li>`).join("")}</ul>`; };
const ETATS = `<div class="etats">× obstacle relevé · ✓ favorable · ! à vérifier avant de s'engager · i pour information · — non évalué. Un onglet ouvre le détail d'une adresse.</div>`;
const onglets = choisi => ADRESSES.length < 2 ? "" : `<div class="onglets" role="tablist">${ADRESSES.map((a, k) => `<button type="button" role="tab" aria-selected="${choisi === k}" data-adresse="${k}">${rang(k)}<span>${esc(a.libelle)}</span></button>`).join("")}<button type="button" role="tab" aria-selected="${choisi === "cote"}" data-adresse="cote"><span>Côte à côte</span></button></div>`;
// La réponse, dans l'ordre de `essentiel` : la part observée, le compte, la conclusion ; un obstacle passe devant
const constatSurvie = V => V.survie ? `Survie à 3 ans : ${V.survie.valeur}` : "Survie à 3 ans : non évalué";
function teteReponse(V, general) { const f = V.facteurs_compte, s = V.survie, mots = (l, un, des, classe) => `<span title="${esc(`${l.length} ${l.length > 1 ? des : un}${l.length ? " : " + l.join(", ") : ""}`)}"><b class="${classe}">${l.length}</b> ${l.length > 1 ? des : un}</span>`;
  const zone = s ? `<p class="constat">Établissements ouverts dans la zone d'emploi ${esc(s.zone)} de ${s.annees[0]} à ${s.annees[1]} : un constat, pas vos chances.</p>` : `<p class="constat">Trop peu d'ouvertures dans la zone d'emploi, ou source non chargée.</p>`;
  const compte = `<p class="compte">${mots(f.favorables, "favorable", "favorables", "ok")}${mots(f.a_verifier, "à vérifier", "à vérifier", "attention")}${mots(f.defavorables, "défavorable", "défavorables", "obstacle")}${f.non_evalues.length ? `<span><b>${f.non_evalues.length}</b> non évalué${f.non_evalues.length > 1 ? "s" : ""} : ${esc(f.non_evalues.join(", "))}</span>` : ""}</p>`;
  return general === "obstacle" ? `<h2>${esc(V.phrase)}</h2><p class="conclusion">${esc(constatSurvie(V))}</p>${zone}${compte}` : `<h2>${esc(constatSurvie(V))}</h2>${zone}${compte}<p class="conclusion">${esc(V.phrase)}</p>`; }
function showVerdict(enAttente = false, k = courante) { const A = ADRESSES[k], V = A && A.verdict; if (!V) return ficheVide(); courante = k; selBand.set([]); cityEl.style.removeProperty("--rc"); genre("fiche avec-tuile" + (reduite ? " reduite" : "")); if (enAttente) cacherTuile();
  const general = etatGeneral(V); $("annonce").textContent = `${A.libelle} : ${V.phrase}`;
  cityEl.innerHTML = `<header class="tete ${general}"><span class="sceau" aria-hidden="true">${SYMBOLE[general]}</span><div><div class="question">Brancher ici ? ${esc(A.libelle)}</div>${teteReponse(V, general)}</div><button class="reduire" type="button" aria-expanded="${!reduite}" aria-label="Détail de l'analyse">${CHEVRON}</button>${V.demarche ? `<div class="demarche"><b>Démarche suivante</b>${esc(V.demarche[0].toUpperCase() + V.demarche.slice(1))}.</div>` : ""}${V.proposes ? `<p class="proposition">${esc(V.proposes)}</p>` : ""}</header>${onglets(k)}
  <div class="suite${ETROIT.matches ? "" : " corps"}"><div class="tuile-corps"><div class="tuile-gauche">${placeTuile(A.tile)}${A.tile ? contenuCase(A.tile) : ""}</div>
  <div class="parcours${enAttente ? " attente" : ""}" id="tuileInfo"></div></div>${comparables(V.comparables)}${sources()}</div>${actions(k)}`; cityEl.scrollTop = 0;
  // La fiche s'ouvre sur ce qui bloque, sinon sur le premier point à vérifier, sinon sur le raccordement
  const grave = V.criteres.findIndex(c => c.etat === "obstacle");
  ouvrirCritere(A.ouvert ?? Math.max(0, grave >= 0 ? grave : V.criteres.findIndex(c => c.etat === "attention")));
  if (A.tile && !enAttente) montrerPaire(A.tile); }
// Bilan d'un groupe : ce qui demande une action d'abord. Il compte des états, il ne note pas le site
const bilan = cs => cs.every(c => c.etat === "info") ? "pour information" : [["obstacle", "obstacle"], ["attention", "à vérifier"], ["ok", "favorable"]].map(([etat, mot]) => [cs.filter(c => c.etat === etat).length, mot]).filter(([n]) => n).map(([n, mot]) => `${n} ${mot}${n > 1 && /^(obstacle|favorable)$/.test(mot) ? "s" : ""}`).join(" · ");
// `n` : le critère ouvert ; -1, aucun
function ouvrirCritere(n) { const A = ADRESSES[courante], V = A.verdict, zone = $("tuileInfo"), focus = zone.contains(document.activeElement) && document.activeElement.dataset.critere; A.ouvert = n;
  const jauge = c => c.nom === "Carbone" && V.carbone ? jaugeCarbone(V.carbone.g, V.carbone.seuil) : c.nom === "Facture" && V.prix ? jaugePrix(V.prix.eur_kwh) : "", communs = V.criteres.filter(c => c.groupe === "commun");
  const rangee = c => { const i = V.criteres.indexOf(c), ouvert = i === n, [ton, mot] = PILL[c.etat] || PILL.info;
    return `<div class="rangee"><h4><button type="button" data-critere="${i}" aria-expanded="${ouvert}" aria-controls="critere${i}"><span class="s ${esc(c.etat)}" role="img" aria-label="${mot}">${SYMBOLE[c.etat] || "i"}</span><span><span class="k">${esc(c.nom)}</span><span class="v">${esc(c.valeur)}</span>${preuve(c, ouvert)}</span>${CHEVRON}</button></h4><div class="explication" id="critere${i}"${ouvert ? "" : " hidden"}><span class="pill ${ton}" style="margin:0">${mot}</span>${jauge(c)}<p>${esc(c.detail)}</p>${c.nom === "Raccordement" && A.tile ? `<p>${esc(noteElectrique(A.tile))}</p>` : ""}</div></div>`; };
  zone.innerHTML = [["condition", "Conditions à remplir"], ["departage", "Ce qui départage"]].map(([g, titre]) => [titre, V.criteres.filter(c => c.groupe === g).sort((a, b) => g === "condition" ? poidsCritere(V, a) - poidsCritere(V, b) : 0)]).filter(([, cs]) => cs.length).map(([titre, cs]) => `<section class="groupe"><h3>${titre}<small>${bilan(cs)}</small></h3><div class="rangees">${cs.map(rangee).join("")}</div></section>`).join("")
    + (communs.length ? `<details class="communs"><summary>Identique partout sur ce réseau : ${esc(communs.map(x => x.nom.toLowerCase()).join(", "))}</summary>${communs.map(x => `<div><b>${esc(x.nom)}</b> · ${esc(x.valeur)}${preuve(x, true)}${jauge(x)}<p>${esc(x.detail)}</p></div>`).join("")}</details>` : "");
  // Le contenu est refait : au clavier, la lecture reprend sur la ligne quittée
  if (focus) zone.querySelector(`[data-critere="${focus}"]`).focus(); }
// Plusieurs adresses : les mêmes lignes en regard, sans classement
function showCote() { selBand.set([]); cacherTuile(); cityEl.style.removeProperty("--rc"); genre("cote"); cityEl.style.setProperty("--n", ADRESSES.length);
  const noms = [...new Set(ADRESSES.flatMap(a => a.verdict.resume.map(l => l.nom)))].filter(n => n !== "Survie à 3 ans");
  // Même ordre que la fiche ; un obstacle à une seule adresse fait passer la conclusion devant
  const reponse = [["Survie à 3 ans", a => a.verdict.survie ? a.verdict.survie.valeur : "non évalué"], ["Facteurs", a => (a.verdict.reponse.find(([n]) => n === "Facteurs") || [])[1]], ["Brancher ici ?", a => a.verdict.phrase]];
  if (ADRESSES.some(a => etatGeneral(a.verdict) === "obstacle")) reponse.unshift(reponse.pop());
  const valeurDe = (a, nom) => (a.verdict.resume.find(x => x.nom === nom) || {}).valeur, meme = nom => new Set(ADRESSES.map(a => valeurDe(a, nom))).size === 1;
  const rangees = (liste, classe) => liste.map(n => `<tr class="${classe}"><th>${esc(n)}</th>${ADRESSES.map(a => `<td>${cellule(a, n)}</td>`).join("")}</tr>`).join("");
  const cellule = (a, nom) => { const l = a.verdict.resume.find(x => x.nom === nom), c = a.verdict.criteres.find(x => x.nom === nom); return l ? `<span class="cellule"><span class="s ${esc(l.etat)}" aria-label="${esc((PILL[l.etat] || PILL.info)[1])}">${SYMBOLE[l.etat] || "i"}</span><span>${esc(l.valeur.replace(" dans la commune", ""))}${preuve(c)}</span></span>` : "—"; };
  cityEl.innerHTML = `<header><h2>Vos ${ADRESSES.length} adresses</h2><div class="sub">Côte à côte, sans classement : à vous de peser les critères.${ADRESSES[0].verdict.proposes ? ` ${esc(ADRESSES[0].verdict.proposes)}` : ""}</div></header>${onglets("cote")}
  <div class="defile"><table class="cote"><thead><tr><th></th>${ADRESSES.map((a, k) => `<th>${rang(k)}${esc(a.libelle)}</th>`).join("")}</tr></thead><tbody>
  ${reponse.map(([n, dire]) => `<tr><th>${n}</th>${ADRESSES.map(a => `<td>${esc(dire(a))}</td>`).join("")}</tr>`).join("")}
  ${ADRESSES.some(a => a.verdict.cout_raccordement) ? `<tr><th>Coût de raccordement</th>${ADRESSES.map(a => `<td>${esc(a.verdict.cout_raccordement || "—")}</td>`).join("")}</tr>` : ""}
  ${rangees(noms.filter(n => !meme(n)), "")}${noms.some(meme) ? `<tr class="intitule"><th colspan="${ADRESSES.length + 1}">Identique pour vos adresses</th></tr>${rangees(noms.filter(meme), "identique")}` : ""}</tbody></table></div>${ETATS}${sources()}
  ${APP ? `<div class="actions">${ADRESSES.map((_, k) => `<button class="btn primaire" type="button" data-format="pdf" data-k="${k}">Rapport PDF · adresse ${k + 1}</button>`).join("")}<button class="btn" type="button" data-action="comparer">Tableau détaillé</button></div>` : ""}`; }
// Après le verdict : le rapport PDF en un clic, puis le détail
const actions = k => APP ? `<div class="actions"><button class="btn primaire" type="button" data-format="pdf" data-k="${k}">Rapport PDF</button><button class="btn" type="button" data-action="lire" data-k="${k}">Tout le détail</button></div>` : "";
cityEl.addEventListener("click", e => { const n = e.target.closest("[data-critere]"); if (n) return ouvrirCritere(n.getAttribute("aria-expanded") === "true" ? -1 : +n.dataset.critere);
  const r = e.target.closest(".reduire"); if (r) { reduite = cityEl.classList.toggle("reduite"); r.setAttribute("aria-expanded", !reduite); return; }
  const o = e.target.closest("[data-adresse]"); if (o) return choisir(o.dataset.adresse); const b = e.target.closest("[data-detail]"); if (!b) return; const zone = cityEl.querySelector(".detail"), ouvert = b.getAttribute("aria-expanded") === "true";
  cityEl.querySelectorAll("[data-detail]").forEach(x => x.setAttribute("aria-expanded", "false")); zone.hidden = ouvert; if (!ouvert) { zone.textContent = b.dataset.detail; b.setAttribute("aria-expanded", "true"); } });
function showDep(code, tuile) { const d = DEP[code]; if (!d) return;
  const ts = depTiles[code] || []; genre(tuile ? "avec-tuile" : ""); cacherTuile();
  selBand.set(ringOf(ts, .12 * PS, col(CHARTE("encre"))));
  const equilibre = d.tc == null ? "inconnu" : d.tc >= 1 ? "ok" : "attention";
  cityEl.style.setProperty("--rc", REGION_COLORS[d.r] || CHARTE("encart"));
  cityEl.innerHTML = `<header><h2>${esc(d.n)}</h2><div class="sub">${esc(d.c)} · ${esc(d.rn)}</div><button class="close" aria-label="Fermer la fiche">×</button></header>
  <div class="${tuile ? "tuile-corps" : ""}">${tuile ? `<div class="tuile-gauche">${placeTuile(tuile)}${contenuCase(tuile)}</div>` : ""}<div class="tuile-info"><div class="heros">${heroCarbone(d.co2)}${heroPrix()}</div>
  <div class="minis">${mini(`Conso. industrielle ${d.an || ""}`, d.gwh == null ? "n.d." : `${fmt(d.gwh)} GWh`, "info", d.rk ? `Rang ${d.rk} sur ${d.nc} départements.` : "")}${tuile ? mini("Raccordement de la case", avis(tuile.elec), { favorable: "ok", défavorable: "attention" }[avis(tuile.elec)] || "info", noteElectrique(tuile)) : ""}${mini("Postes RTE", fmt(d.p), "info", `Dont ${fmt(d.p3)} en 400 kV${d.pp ? ", " + d.pp + " en projet" : ""}.`)}${mini("Couverture régionale", d.tc == null ? "n.d." : fmt(d.tc * 100) + " %", equilibre, d.tc == null ? "" : d.tc >= 1 ? "La région produit plus qu'elle ne consomme." : "La région importe une partie de son électricité.")}${mini("Contraintes RTE prévues", fmt(d.k), "info", "Contraintes prévues sur le réseau de transport du département d'ici 3 à 5 ans (RTE) ; ce n'est pas une capacité d'accueil, qui reste non publique.")}</div><div class="detail" hidden></div></div></div>${sources()}`;
  fermetureFiche(); if (tuile) montrerPaire(tuile); }
function fermetureFiche() { cityEl.querySelector(".close").onclick = () => { if (!VERDICT) { eclairerLiens([]); return ficheVide(); } eclairerLiens(PLUSIEURS ? ADRESSES.map((_, k) => k) : [courante]); if (PLUSIEURS) showCote(); else showVerdict(); }; }
// Hors de France : les chiffres du pays ; ceux d'une adresse viennent de la commande `europe`
function showPays(p) { selBand.set([]); genre(); cacherTuile(); cityEl.style.removeProperty("--rc");
  cityEl.innerHTML = `<header><h2>${esc(p.n)}</h2><div class="sub">${esc(ETENDUE_PAYS[p.e][0].toUpperCase() + ETENDUE_PAYS[p.e].slice(1))}</div><button class="close" aria-label="Fermer la fiche">×</button></header>
  ${p.e ? `<div class="tuile-info"><div class="heros pays">${heroCarbone(p.co2)}${heroPrix(...(p.prix || [null, null]), '<span class="graduations"><span>selon la consommation</span></span>')}</div>
  ${p.locaux.length ? `<div class="minis">${p.locaux.map(l => mini(l.k, esc(l.v), l.v === "n.d." ? "inconnu" : "info", l.d)).join("")}</div><div class="detail" hidden></div>` : ""}</div>` : '<div class="vide">Aucun chiffre pour ce pays.</div>'}${sources()}`; fermetureFiche(); }

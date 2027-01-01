// Application locale : la page parle au serveur de `app`, qui géocode, diagnostique, épingle et rend le rapport.
// Tout part de la fenêtre d'accueil : une adresse, une seconde si l'on veut comparer (deux au plus)
const memoire = {
  lire() { try { return JSON.parse(sessionStorage.getItem("brancher") || "null"); } catch { return null; } },
  // Une courbe trop lourde pour le stockage est oubliée au rechargement, pas le reste du projet
  ecrire(v) { for (const w of [v, { ...v, projet: { ...v.projet, courbe_nom: "", courbe_csv: "" } }]) try { sessionStorage.setItem("brancher", JSON.stringify(w)); return; } catch { /* stockage refusé : rien à garder */ } } };
let courbe = null, tableauCsv = "";
const CHAMPS = ["puissance_mw", "montee", "conso_mwh", "activite", "surface_m2", "ca_eur", "va_eur", "solaire_kwc"];
const $ = id => document.getElementById(id);
const etatEl = $("etat"), accueilEl = $("accueil"), dossierEl = $("dossier");
const SOLEIL_SVG = '<svg class="soleil" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="4.5" fill="#D9971E"/><path d="M12 1.8v3M12 19.2v3M1.8 12h3M19.2 12h3M4.8 4.8l2.1 2.1M17.1 17.1l2.1 2.1M4.8 19.2l2.1-2.1M17.1 6.9l2.1-2.1" stroke="#D9971E" stroke-width="1.8" stroke-linecap="round"/></svg>';
function etat(message, genre) { etatEl.hidden = !message; etatEl.className = "etat frame" + (genre ? " " + genre : "");
  etatEl.innerHTML = message ? (genre === "attente" ? SOLEIL_SVG : "") + `<span>${esc(message)}</span>` : ""; }
// Messages de la fenêtre d'accueil : l'attente et l'erreur se lisent là où l'on a saisi
function dire(message, genre) { const el = $("message"); el.hidden = !message; el.className = "message" + (genre ? " " + genre : "");
  el.innerHTML = message ? (genre === "attente" ? SOLEIL_SVG : "") + `<span>${esc(message)}</span>` : ""; }
function ouvrirAccueil() { accueilEl.hidden = false; $("fermerAccueil").hidden = !ADRESSES.length; dire(""); $("q").focus(); $("q").select(); }
function secondeAdresse(oui) { $("champ2").hidden = !oui; $("ajouter2").hidden = oui; $("candidats1").hidden = true; if (!oui) $("q2").value = ""; }
// Un champ proposé le reste tant que personne n'y touche ; une valeur saisie n'est jamais remplacée
const proposes = new Set(), NOMS_PROPOSES = { puissance_mw: ["puissance", "MW"], conso_mwh: ["consommation", "MWh/an"], surface_m2: ["surface", "m²"] };
const retirer = k => { if (proposes.delete(k)) $(k).value = ""; };
// Puissance et consommation décrivent un même site : l'une saisie, l'autre n'est plus proposée
const LIES = { puissance_mw: ["conso_mwh"], montee: ["puissance_mw", "conso_mwh"], conso_mwh: ["puissance_mw"], surface_m2: [] };
function saisir(k) { proposes.delete(k); if ($(k).value) for (const lie of LIES[k]) retirer(lie); majProjet(); }
function proposer() { for (const k of [...proposes]) retirer(k); const libre = !["puissance_mw", "montee", "conso_mwh"].some(k => $(k).value) && !courbe;
  for (const o of DATA.ordres || []) if (o.a === $("activite").value && !$(o.c).value && (libre || o.c === "surface_m2")) { $(o.c).value = String(o.v).replace(".", ","); proposes.add(o.c); }
  majProjet(); }
function majProposition() { const l = (DATA.ordres || []).filter(o => o.a === $("activite").value && proposes.has(o.c)); for (const k in NOMS_PROPOSES) $(k).classList.toggle("propose", proposes.has(k));
  l.sort((a, b) => Object.keys(NOMS_PROPOSES).indexOf(a.c) - Object.keys(NOMS_PROPOSES).indexOf(b.c)); $("proposition").hidden = !l.length; $("proposition").textContent = l.length ? `Ordre de grandeur, à remplacer par vos chiffres : ${l.map(o => `${NOMS_PROPOSES[o.c][0]} ${fmt(o.v, o.v < 1 ? 2 : 0)} ${NOMS_PROPOSES[o.c][1]} (${o.s})`).join(" ; ")}.` : ""; }
const saisie = () => { const p = { adresse: $("q").value.trim(), autre: $("champ2").hidden ? "" : $("q2").value.trim(), complet: $("complet").checked, courbe_nom: courbe ? courbe.nom : "", courbe_csv: courbe ? courbe.csv : "" };
  for (const k of CHAMPS) p[k] = $(k).value.trim(); p.proposes = [...proposes]; return p; };
// Le type et la jauge reflètent les champs envoyés ; les seuils de 20 et 40 MW sont ceux du seed, indicatifs
function majProjet() { majProposition(); document.querySelectorAll("#types button").forEach(b => b.setAttribute("aria-pressed", b.dataset.type === $("activite").value));
  const mw = parseFloat($("puissance_mw").value.replace(",", ".")) || 0, qui = mw <= 20 ? "Enedis" : mw <= 40 ? "Enedis ou RTE" : "RTE"; $("jaugePuissance").value = mw;
  $("lecturePuissance").textContent = $("montee").value ? "Montée en charge saisie" : mw ? `${fmt(mw, mw % 1 ? 1 : 0)} MW · ${qui} (indicatif)` : "Je ne sais pas encore"; }
// Un champ fichier ne se remplit pas par script : la courbe gardée est rappelée par son nom
function garderCourbe(c) { courbe = c; $("courbe").value = ""; $("courbeGardee").hidden = !c;
  $("courbeGardee").innerHTML = c ? `Courbe prise en compte : ${esc(c.nom)} <button class="btn" type="button" id="retirerCourbe">Retirer</button>` : ""; }
const remplir = p => { if (!p) return; $("q").value = p.adresse || ""; $("q2").value = p.autre || ""; secondeAdresse(!!p.autre); $("complet").checked = !!p.complet; for (const k of CHAMPS) $(k).value = p[k] || ""; proposes.clear(); for (const k of p.proposes || []) proposes.add(k); majProjet();
  $("reglages").open = !!p.complet || !!p.courbe_csv || CHAMPS.some(k => p[k] && !["activite", "puissance_mw"].includes(k)); garderCourbe(p.courbe_csv ? { nom: p.courbe_nom, csv: p.courbe_csv } : null); };
// La dernière analyse ne vaut que si la carte épingle encore ses adresses (la ligne de commande a pu en épingler une autre)
const derniere = () => { const m = memoire.lire(); return m && m.projet && m.adresses && m.adresses.length === ADRESSES.length && m.adresses.every((a, k) => a.adresse === ADRESSES[k].libelle) ? m : null; };
const epinglees = () => ({ adresse: ADRESSES[0] ? ADRESSES[0].libelle : "", autre: ADRESSES[1] ? ADRESSES[1].libelle : "" });
// Le projet envoyé au serveur pour l'adresse k : celui de la dernière analyse, à l'adresse telle qu'elle a été saisie
const projetDe = k => { const m = derniere(); return { ...(m ? m.projet : {}), adresse: m ? m.adresses[k].saisie : ADRESSES[k].libelle, autres: [] }; };
const appeler = (chemin, corps) => fetch(chemin, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(corps) });
const HORS_LIGNE = "L'application ne répond plus : la relancer, puis recharger cette page.";
const occupe = oui => document.querySelectorAll("#analyser, [data-format], [data-action]").forEach(b => b.disabled = oui);
function enregistrer(blob, nom) { const lien = document.createElement("a"); lien.href = URL.createObjectURL(blob); lien.download = nom;
  document.body.appendChild(lien); lien.click(); lien.remove(); setTimeout(() => URL.revokeObjectURL(lien.href), 5000); }
// Image : la vue rendue en haute définition, sur un cartouche (adresses, date, sources)
function exporterImage() {
  const pr = renderer.getPixelRatio(); renderer.setPixelRatio(Math.max(2, pr)); renderer.setSize(innerWidth, innerHeight); choisirDetail(); renderer.render(scene, camera);
  const W = renderer.domElement.width, H = renderer.domElement.height, e = W / innerWidth, pas = 19 * e, marge = 18 * e, lignes = ADRESSES.length, credits = window.CREDIT_IMAGE || [];
  const bande = marge * 2 + pas * (2 + lignes + credits.length) + 6 * e, cv = document.createElement("canvas"); cv.width = W; cv.height = H + bande;
  const c = cv.getContext("2d"), police = (px, gras) => `${gras ? 700 : 400} ${px * e}px ${getComputedStyle(document.body).fontFamily}`;
  c.drawImage(renderer.domElement, 0, 0);
  renderer.setPixelRatio(pr); renderer.setSize(innerWidth, innerHeight);
  c.textBaseline = "middle";
  c.fillStyle = CHARTE("papier"); c.fillRect(0, H, W, bande); c.fillStyle = CHARTE("filet"); c.fillRect(0, H, W, 2 * e);
  let y = H + marge + pas / 2; c.textAlign = "left"; c.fillStyle = CHARTE("encre"); c.font = police(15, true);
  c.fillText(`Carte ${nomCarte(carte)} · ${lignes ? (lignes > 1 ? `${lignes} adresses, sans classement` : "adresse épinglée") : "sans adresse"}`, marge, y);
  c.font = police(13); ADRESSES.forEach((a, k) => { y += pas; c.fillText(`${lignes > 1 ? k + 1 + ". " : ""}${a.libelle}${a.verdict ? " — " + a.verdict.phrase : ""}`, marge, y); });
  y += pas; c.fillStyle = CHARTE("discret"); c.font = police(12);
  c.fillText(`${FRAICHEUR} ${LIMITE}`.slice(0, 230), marge, y);
  for (const credit of credits) { y += pas; c.fillText(credit, marge, y, W - 2 * marge); }
  cv.toBlob(b => enregistrer(b, "carte-brancher.png"), "image/png"); }
$("image").onclick = exporterImage;
async function analyser(projet, lireApres = false) {
  if (accueilEl.hidden) ouvrirAccueil();
  if (!projet.adresse) { dire("Saisissez l'adresse du site."); $("q").focus(); return; }
  for (const k of [0, 1]) $("candidats" + k).hidden = true;
  occupe(true); dire(projet.complet ? "Diagnostic complet en cours : les sources publiques répondent une à une…" : "Analyse en cours…", "attente");
  try { const r = await appeler("/api/analyse", { ...projet, autres: projet.autre ? [projet.autre] : [] }), j = await r.json();
    if (r.status === 409) { const rang = j.rang || 0, zone = $("candidats" + rang); dire(j.erreur); zone.hidden = false;
      zone.innerHTML = j.candidats.map(c => `<button class="btn" type="button">${esc(c)}</button>`).join("");
      zone.querySelectorAll("button").forEach((b, k) => b.onclick = () => { $(rang ? "q2" : "q").value = j.candidats[k]; analyser(saisie(), lireApres); }); return; }
    if (!r.ok) { dire(j.erreur || "Analyse impossible."); return; }
    memoire.ecrire({ projet, adresses: j.adresses.map(a => ({ adresse: a.adresse, saisie: a.saisie, texte: a.texte })), lireApres });
    dire(j.adresses.length > 1 ? "Verdicts prêts : la carte s'ouvre sur vos deux adresses." : "Verdict prêt : la carte s'ouvre sur l'adresse.", "attente"); location.reload();
  } catch (e) { dire(HORS_LIGNE); }
  finally { occupe(false); } }
// La tuile montrée, vue de face et arbres poussés, en image de `cote` pixels
function photo(cote) { if (!REDUCED) animerPousse(10); const r = tuile3d.renderer, pr = r.getPixelRatio(), angle = tuile3d.groupe.rotation.y;
  r.setPixelRatio(1); r.setSize(cote, cote, false); tuile3d.groupe.rotation.y = 0; r.render(tuile3d.scene, tuile3d.camera); const png = tuile3d.el.toDataURL("image/png");
  r.setPixelRatio(pr); tuile3d.groupe.rotation.y = angle; tuile3d.taille = 0; return png; }
// La tuile 3D de l'adresse, en haute définition, pour la première page du PDF ; sans elle, le PDF a son dessin vectoriel
function photographierTuile(k) { const t = ADRESSES[k] && ADRESSES[k].tile; if (!t) return ""; const visible = tuile3d.active && courante === k;
  try { if (!visible) montrerTuile(t); return photo(1200);
  } catch (e) { return ""; }
  finally { if (!visible) cacherTuile(); } }
// Le PDF est un vrai lien servi par l'application, pas un fichier fabriqué dans la page : certains navigateurs
// bloquent ce second cas sans rien dire. Il s'ouvre seul si le clic est assez récent ; le lien reste affiché
async function preparerPdf(k = courante) {
  // Carte rouverte dans un autre navigateur : l'adresse est là, pas le projet ; un PDF sans puissance tromperait
  if (!derniere()) { ouvrirAccueil(); dire("Cette carte est rouverte sans son projet : vérifiez la puissance, relancez l'analyse, puis demandez le PDF."); return; }
  occupe(true); etat("Préparation du PDF…", "attente");
  try { const r = await appeler("/api/rapport", { ...projetDe(k), tuile_png: photographierTuile(k) }), j = await r.json();
    if (!r.ok) { etat(j.erreur || "Rapport impossible.", "erreur"); return; }
    etat("Votre rapport est prêt.");
    etatEl.insertAdjacentHTML("beforeend", `<a class="btn primaire" href="${esc(j.url)}" target="_blank" rel="noopener">Ouvrir le PDF</a><a class="btn" href="${esc(j.url)}" download="${esc(j.fichier)}">Enregistrer</a><button class="btn" type="button" id="fermerEtat" aria-label="Fermer">×</button>`);
    $("fermerEtat").onclick = () => etat("");
    if (navigator.userActivation && navigator.userActivation.isActive) window.open(j.url, "_blank", "noopener");
  } catch (e) { etat(HORS_LIGNE, "erreur"); }
  finally { occupe(false); } }
// Tableau détaillé des deux adresses dans le panneau, avec ses exports
const modeDossier = compare => { dossierEl.classList.toggle("compare", compare); $("dossierTable").hidden = !compare; $("dossierTexte").hidden = compare;
  $("exportTableau").hidden = !compare; $("dossierPdf").hidden = compare; if (compare) $("relancerComplet").hidden = true; dossierEl.hidden = false; };
const liste = v => `<ul>${v.map(x => `<li>${esc(x)}</li>`).join("")}</ul>`;
async function comparer() {
  const complet = ((derniere() || {}).projet || {}).complet;
  occupe(true); etat(complet ? "Comparaison complète en cours…" : "Comparaison en cours…", "attente");
  try { const r = await appeler("/api/compare", { ...projetDe(0), autres: [projetDe(1).adresse] }), j = await r.json();
    if (!r.ok) { etat(j.erreur || "Comparaison impossible.", "erreur"); return; }
    const c = j.comparaison; tableauCsv = j.csv;
    $("dossierTitre").textContent = `Comparaison de ${c.adresses.length} adresses, sans classement`;
    $("dossierTable").innerHTML = `<table><thead><tr><th></th>${c.adresses.map(a => `<th>${esc(a)}</th>`).join("")}</tr></thead><tbody>`
      + c.tableau.map(l => `<tr><th>${esc(l.indicateur)}</th>${l.valeurs.map(v => `<td>${esc(v)}</td>`).join("")}</tr>`).join("")
      + `</tbody></table><h3>Identique pour toutes les adresses</h3>${liste(c.communs)}<h3>Limites</h3>${liste(Object.values(c.limites))}`;
    modeDossier(true); etat("");
  } catch (e) { etat(HORS_LIGNE, "erreur"); }
  finally { occupe(false); } }
// BOM pour le CSV : Excel le lit alors en UTF-8 sans casser les accents
const exporterTableau = () => enregistrer(new Blob(["\ufeff" + tableauCsv], { type: "text/csv;charset=utf-8" }), "comparaison.csv");
// Le détail de la dernière analyse ; une adresse épinglée par la ligne de commande est d'abord analysée
function lireDiagnostic(k = courante) { const m = derniere();
  if (!m) { remplir(epinglees()); return analyser(saisie(), true); }
  courante = k; $("dossierTitre").textContent = (m.projet.complet ? "Diagnostic complet" : "L'essentiel") + (ADRESSES.length > 1 ? ` · adresse ${k + 1}` : "");
  $("dossierTexte").textContent = m.adresses[k].texte;
  modeDossier(false); $("relancerComplet").hidden = !!m.projet.complet; }
function fermer() { if (!dossierEl.hidden) dossierEl.hidden = true; else if (ADRESSES.length) accueilEl.hidden = true; }
if (APP) {
  document.body.classList.add("app"); $("nouvelle").hidden = !ADRESSES.length;
  $("nouvelle").onclick = ouvrirAccueil; $("fermerAccueil").onclick = fermer;
  remplir((derniere() || {}).projet || (ADRESSES.length ? epinglees() : (memoire.lire() || {}).projet));
  $("saisie").onsubmit = e => { e.preventDefault(); analyser(saisie()); };
  $("types").onclick = e => { const b = e.target.closest("button"); if (!b) return; $("activite").value = $("activite").value === b.dataset.type ? "" : b.dataset.type; proposer(); };
  $("jaugePuissance").oninput = e => { $("puissance_mw").value = +e.target.value ? e.target.value : ""; $("montee").value = ""; saisir("puissance_mw"); };
  for (const k of ["puissance_mw", "conso_mwh", "surface_m2"]) $(k).oninput = () => saisir(k);
  $("montee").oninput = e => { if (e.target.value) $("puissance_mw").value = ""; saisir("montee"); };
  majProjet();
  $("ajouter2").onclick = () => { secondeAdresse(true); $("q2").focus(); };
  $("retirer2").onclick = () => secondeAdresse(false);
  $("exportTableau").onclick = exporterTableau;
  $("fermerDossier").onclick = () => dossierEl.hidden = true;
  $("courbe").onchange = async e => { const f = e.target.files[0]; if (f) { garderCourbe({ nom: f.name, csv: await f.text() }); retirer("puissance_mw"); retirer("conso_mwh"); majProjet(); } };
  $("courbeGardee").onclick = e => { if (e.target.id === "retirerCourbe") garderCourbe(null); };
  $("relancerComplet").onclick = () => { dossierEl.hidden = true; remplir({ ...derniere().projet, complet: true }); analyser(saisie(), true); };
  document.addEventListener("click", e => { const b = e.target.closest("[data-format], [data-action]"); if (!b || b.disabled) return; const k = b.dataset.k == null ? courante : +b.dataset.k;
    if (b.dataset.format) preparerPdf(k); else if (b.dataset.action === "comparer") comparer(); else lireDiagnostic(k); });
  if (!ADRESSES.length) ouvrirAccueil();
  else if ((memoire.lire() || {}).lireApres && derniere()) { memoire.ecrire({ ...memoire.lire(), lireApres: false }); lireDiagnostic(0); }
}

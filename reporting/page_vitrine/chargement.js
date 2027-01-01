// Démo en ligne : module joué avant l'amorce de la carte. Il choisit l'adresse d'exemple, la pose dans le script de la
// page et télécharge le modèle 3D et les sons
const un = id => document.getElementById(id), VITRINE = JSON.parse(un("vitrine").textContent);
// Un identifiant inconnu ouvre la première adresse
const demande = () => { const a = new URLSearchParams(location.hash.slice(1)).get("a"); return VITRINE.exemples.find(e => e.id === a) || VITRINE.exemples[0]; };
const exemple = demande();
window.CREDIT_IMAGE = VITRINE.credit;
// La carte se construit autour de son adresse : en changer recharge la page, modèle et sons venant alors du cache
un("exemple").value = exemple.id;
un("exemple").onchange = e => { location.hash = "a=" + e.target.value; };
addEventListener("hashchange", () => { if (demande() !== exemple) location.reload(); else if (window.revenirVue) window.revenirVue(); });
window.EXEMPLE = exemple.id;
window.VUE_RECUE = ["v", "c", "t"].some(cle => new URLSearchParams(location.hash.slice(1)).has(cle));
un("ouvrirSources").onclick = () => un("sources").showModal();
if (exemple.manques.length) { un("brouillon").hidden = false;
  un("brouillon").textContent = `Brouillon, à ne pas publier. Sources non consultées pour cette adresse : ${exemple.manques.join(" ; ")}. Leur absence sur la carte ne veut pas dire « rien trouvé ».`; }
const source = un("carte");
source.textContent = source.textContent.replace("/*__ADRESSE__*/null", () => "/*__ADRESSE__*/" + JSON.stringify(exemple.adresse)) + "\n" + un("finVitrine").textContent;
let recus = 0;
async function telecharger(nom) { const reponse = await fetch(nom); if (!reponse.ok) throw new Error(`${nom} : ${reponse.status}`);
  const morceaux = [], lecteur = reponse.body.getReader();
  for (;;) { const { done, value } = await lecteur.read(); if (done) return new Blob(morceaux); morceaux.push(value); recus += value.length;
    const part = Math.min(1, recus / VITRINE.poids); un("progression").value = part;
    un("chargementDetail").textContent = part < 1 ? `${(recus / 1e6).toLocaleString("fr-FR", { maximumFractionDigits: 1 })} Mo sur ${(VITRINE.poids / 1e6).toLocaleString("fr-FR", { maximumFractionDigits: 1 })}` : "Préparation de la carte…"; } }
window.MODELE = Promise.all([telecharger("carte.glb.gz"), telecharger("sons.json")]).then(async ([glb, sons]) => {
  document.body.append(Object.assign(document.createElement("script"), { type: "text/plain", id: "sons", textContent: await sons.text() }));
  return new Response(glb.stream().pipeThrough(new DecompressionStream("gzip"))).arrayBuffer(); })
  .catch(e => { console.error(e); throw Object.assign(new Error("Téléchargement de la carte interrompu : rechargez la page."), { lisible: true }); });
// L'amorce l'attend plus tard : sans ce relais, un échec rapide passerait pour une erreur non traitée
window.MODELE.catch(() => {});

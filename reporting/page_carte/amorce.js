// three.js ne se charge plus par <script> et un module ne s'importe pas en file:// : chaque module
// embarqué en texte devient une URL blob:, ses imports réécrits vers l'URL du module dont il dépend
const texte = id => document.getElementById(id).textContent;
const module = code => URL.createObjectURL(new Blob([code], { type: "text/javascript" }));
// Décodeur du navigateur s'il existe ; sinon une boucle, `Uint8Array.from` étant bien plus lente sur neuf millions de caractères
const octets = base64 => { if (Uint8Array.fromBase64) return Uint8Array.fromBase64(base64); const s = atob(base64), t = new Uint8Array(s.length); for (let k = 0; k < t.length; k++) t[k] = s.charCodeAt(k); return t; };
// Les trois images d'une matière de Blender (normale, teinte, rugosité) tiennent en une couche : pente en rouge et vert, rugosité
// en bleu, teinte en alpha, ramenée à sa moyenne (128) pour qu'une texture ne change pas la couleur d'une pièce. La couche 0 est neutre
async function lireMatieres(glb) { const taille = new DataView(glb).getUint32(12, true), doc = JSON.parse(new TextDecoder().decode(new Uint8Array(glb, 20, taille))), cote = 256;
  const source = t => doc.images[doc.textures[t.index].extensions.EXT_texture_webp.source], toile = new OffscreenCanvas(cote, cote).getContext("2d", { willReadFrequently: true });
  const pixels = async t => { const image = source(t), v = doc.bufferViews[image.bufferView]; toile.drawImage(await createImageBitmap(new Blob([new Uint8Array(glb, 28 + taille + (v.byteOffset || 0), v.byteLength)], { type: image.mimeType })), 0, 0); return toile.getImageData(0, 0, cote, cote).data; };
  const matieres = doc.materials.filter(m => m.extras && m.extras.rang), n = cote * cote, data = new Uint8Array(n * 4 * (matieres.length + 1)).fill(128), rangs = {}, reglages = [[1, 0]];
  await Promise.all(matieres.map(async m => { const { rang, pas, metal } = m.extras, pbr = m.pbrMetallicRoughness, [relief, teinte, rugosite] = await Promise.all([m.normalTexture, pbr.baseColorTexture, pbr.metallicRoughnessTexture].map(pixels));
    const clarte = Float32Array.from({ length: n }, (_, k) => (teinte[k * 4] / 255) ** 2.2), moyenne = clarte.reduce((a, b) => a + b) / n;
    for (let k = 0; k < n; k++) data.set([relief[k * 4], 255 - relief[k * 4 + 1], rugosite[k * 4 + 1], Math.min(255, 128 * clarte[k] / moyenne)], (rang * n + k) * 4);
    rangs[m.name.replace("matiere_", "")] = rang; reglages[rang] = [pas, metal]; }));
  return { data, cote, rangs, reglages, etalonnage: doc.scenes[0].extras }; }
try {
  const coeur = module(texte("three-core"));
  const three = module(texte("three-module").replaceAll("'./three.core.js'", `'${coeur}'`));
  const orbite = module(texte("three-orbit").replace("from 'three'", `from '${three}'`));
  window.THREE = { ...await import(three), ...await import(orbite) };
  // La démo en ligne télécharge le modèle à part ; la carte locale le porte
  window.GLB = window.MODELE ? await window.MODELE : await new Response(new Blob([octets(texte("glb").trim())]).stream().pipeThrough(new DecompressionStream("gzip"))).arrayBuffer();
  window.MATIERES = await lireMatieres(window.GLB);
} catch (e) {
  console.error(e);
  document.body.insertAdjacentHTML("beforeend", `<div class="erreur frame">${e.lisible ? e.message : "Affichage 3D indisponible : ouvrir la carte dans un navigateur récent."}</div>`);
}
// Sans WebGL (poste sans accélération, navigateur restreint) la carte ne peut pas se dessiner : la fiche s'affiche seule
const webgl = (() => { try { const cv = document.createElement("canvas"); return !!(cv.getContext("webgl2") || cv.getContext("webgl")); } catch { return false; } })();
function ficheSansWebGL(source) {
  const esc = t => String(t).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
  const ligne = /^DATA\.adresse = \/\*__ADRESSE__\*\/(.*);$/m.exec(source), principale = ligne && JSON.parse(ligne[1]);
  const limite = (/const LIMITE = "([^"]*)"/.exec(source) || [])[1] || "", SYMBOLE = { obstacle: "×", ok: "✓", attention: "!", inconnu: "?", info: "i" };
  const adresses = principale ? [principale, ...(principale.autres || [])].filter(a => a.verdict) : [];
  document.body.classList.add("sans-webgl");
  document.getElementById("city").innerHTML = adresses.length
    ? `<header><h2>${adresses.length > 1 ? `Vos ${adresses.length} adresses` : "Brancher ici ?"}</h2><div class="sub">La carte 3D demande WebGL, absent de ce navigateur : voici la fiche, sans la carte.</div></header>`
      + adresses.map((a, k) => `<div class="avis"><b>${adresses.length > 1 ? k + 1 + ". " : ""}${esc(a.libelle)}</b>${a.verdict.reponse.map(([n, t]) => `<br>${esc(n)}${/\?$/.test(n) ? "" : " :"} ${esc(t)}`).join("")}</div>
        <ul class="criteres">${a.verdict.criteres.filter(c => c.etat !== "inconnu").map(c => `<li><span class="s ${esc(c.etat)}">${SYMBOLE[c.etat] || "i"}</span><span><b>${esc(c.nom)}</b> · ${esc(c.valeur)}<small>${esc(c.detail)}</small></span></li>`).join("")}</ul>`).join("")
      + `<div class="avis">${esc(limite)}</div>`
    : `<header><h2>Carte indisponible</h2></header><div class="vide">La carte 3D demande WebGL, absent de ce navigateur, et aucune adresse n'est épinglée : <code>python -m ingestion.cli essentiel --adresse "…"</code> donne la réponse en texte.</div>`; }
// En script classique, ses fonctions restent globales
if (window.THREE && !webgl) ficheSansWebGL(texte("carte"));
else if (window.THREE) document.body.append(Object.assign(document.createElement("script"), { textContent: texte("carte") }));

// Au clic sur une case, un son bref évoque son attrait principal : la filière la plus puissante, sinon le pôle de fret,
// sinon le vent en montagne et les oiseaux ailleurs. Enregistrements libres (CC0) taillés par
// `infra/preparer_sons.py` et embarqués dans la page ; ce n'est jamais une information que la fiche ne donne pas.
// Une ambiance tourne en boucle : le fichier se répète toutes les BOUCLE secondes, on y boucle loin du silence que le MP3 ajoute aux bords
const SON_FILIERE = { "Eolien": "vent", "Hydraulique": "eau", "Energies Marines": "ressac" }, SON_FRET = { port: "port", aeroport: "avion", rail: "train" }, AMBIANCE = { ok: "serein", attention: "attente", inconnu: "attente", obstacle: "grave" };
function sonPrincipal(t) { const parF = {}; for (const { p } of prodObjs.filter(o => o.t === t)) parF[p.f] = (parF[p.f] || 0) + p.mw;
  const [f] = Object.entries(parF).sort((a, b) => b[1] - a[1])[0] || [], fret = fretObjs.find(o => o.t === t);
  return f ? SON_FILIERE[f] || "bourdonnement" : fret ? SON_FRET[fret.p.m] : t.alt >= 900 ? "montagne" : "oiseaux"; }
const son = { el: $("son"), ctx: null, actif: true, sortie: null, demande: 0 }, SONS = JSON.parse($("sons").textContent), sonsLus = new Map();
const BOUCLE = 32, estAmbiance = nom => Object.values(AMBIANCE).includes(nom);
const arreterSon = (temps = .06) => { son.demande++; if (son.sortie) { const g = son.sortie.gain, v = g.value; g.cancelScheduledValues(0); g.setValueAtTime(v, son.ctx.currentTime); g.setTargetAtTime(0, son.ctx.currentTime, temps); son.source.stop(son.ctx.currentTime + temps * 8); son.sortie = null; } };
// Le son vient du côté de l'écran où se trouve la case ; `cote` va de -1 à 1
async function jouerSon(nom, cote = 0) { const ambiance = estAmbiance(nom); if (ambiance && son.sortie && son.el.dataset.son === nom) return;
  arreterSon(ambiance || estAmbiance(son.el.dataset.son) ? .5 : .06); son.el.dataset.son = nom; const demande = son.demande;
  // La démo en ligne ne publie pas tous les sons : celui qui manque se tait
  if (!son.actif || !SONS[nom]) return; const ctx = son.ctx ||= new AudioContext();
  if (ctx.state === "suspended") ctx.resume();
  if (!sonsLus.has(nom)) sonsLus.set(nom, ctx.decodeAudioData(Uint8Array.from(atob(SONS[nom]), c => c.charCodeAt(0)).buffer));
  const lu = await sonsLus.get(nom); if (demande !== son.demande || !son.actif) return;
  const source = ctx.createBufferSource(), pan = ctx.createStereoPanner(); son.sortie = ctx.createGain(); son.source = source; source.buffer = lu;
  if (ambiance) { Object.assign(source, { loop: true, loopStart: .5, loopEnd: .5 + BOUCLE }); son.sortie.gain.setValueAtTime(0, ctx.currentTime); son.sortie.gain.linearRampToValueAtTime(.45, ctx.currentTime + 2.5); }
  else { son.sortie.gain.value = .7; pan.pan.value = Math.max(-.6, Math.min(.6, cote * .6)); }
  source.connect(pan).connect(son.sortie).connect(ctx.destination); source.start(); }
son.el.addEventListener("click", () => { son.actif = !son.actif; son.el.setAttribute("aria-pressed", son.actif); son.el.textContent = son.actif ? "Son" : "Son coupé";
  if (!son.actif) arreterSon(); else if (estAmbiance(son.el.dataset.son)) jouerSon(son.el.dataset.son); });
document.addEventListener("visibilitychange", () => { if (son.ctx) document.hidden ? son.ctx.suspend() : son.ctx.resume(); });

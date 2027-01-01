const REDUCED = matchMedia("(prefers-reduced-motion: reduce)").matches;
const fmt = (v, d = 0) => v == null ? "n.d." : Number(v).toLocaleString("fr-FR", { minimumFractionDigits: d, maximumFractionDigits: d });
const esc = s => String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

const REGION_COLORS = { "11": "#f2cf4a", "24": "#c0663f", "27": "#8e5fc2", "28": "#4a8fd9", "32": "#d94f4f", "44": "#3fb59c", "52": "#58c4e6", "53": "#ece6d2", "75": "#e3892b", "76": "#c73f8a", "84": "#7bc043", "93": "#f08a7a", "94": "#a9a948", "01": "#e8c547", "02": "#e8c547", "03": "#e8c547", "04": "#e8c547", "06": "#e8c547" };
const MEDITERRANEE = new Set(["06", "11", "13", "30", "34", "66", "83", "84", "2A", "2B"]);

const col = h => new THREE.Color(h);
const CHARTE = n => getComputedStyle(document.documentElement).getPropertyValue("--" + n).trim();
// Le bleu-gris de la charte virait au kaki sous la lumière dorée : la carte a son propre bleu
const MER = "#357b9f", LAGON = "#62b7b6";
const DEP = Object.fromEntries(DATA.departements.map(d => [d.c, d]));
const GR = DATA.grilles, R = DATA.rayonScene, HW = Math.sqrt(3) * R, DZ = 1.5 * R, PS = R / 1.5;
const centre = (g, c, r) => [GR[g].x0 + c * HW + (r & 1) * HW / 2, GR[g].z0 + r * DZ];
const moyenne = (ts, k) => ts.reduce((a, t) => a + t[k], 0) / Math.max(1, ts.length);
const hash = (a, b) => { const s = Math.sin(a * 127.1 + b * 311.7) * 43758.5453; return s - Math.floor(s); };

const bruit = (x, z) => { const xi = Math.floor(x), zi = Math.floor(z), u = x - xi, v = z - zi, a = u * u * (3 - 2 * u), b = v * v * (3 - 2 * v);
  return (hash(xi, zi) * (1 - a) + hash(xi + 1, zi) * a) * (1 - b) + (hash(xi, zi + 1) * (1 - a) + hash(xi + 1, zi + 1) * a) * b; };

// Cases et voisinage
const tiles = [], grid = new Map();
// Mer : [g, c, r] ; pays voisin : [g, c, r, rang du pays ou -1] ; case française : 9 valeurs
for (const row of DATA.cases) {
  const [g, c, r, dep, alt, altMax, lat, lon, ze] = row, [x, z] = centre(g, c, r);
  grid.set(g + "," + c + "," + r, tiles.length);
  tiles.push({ g, c, r, x, z, land: row.length > 4, fog: row.length === 4, pays: row.length === 4 && DATA.monde ? DATA.monde.pays[dep] : null, zone: ze == null ? null : DATA.survie[ze], dep, sansAlt: alt == null, alt: alt || 0, altMax: altMax || 0, lat, lon });
}
const tileAt = (g, c, r) => { const i = grid.get(g + "," + c + "," + r); return i == null ? null : tiles[i]; };
const nb = (t, k) => { const a = (30 + 60 * k) * Math.PI / 180, x = t.x + HW * Math.sin(a), z = t.z + HW * Math.cos(a);
  const r = Math.round((z - GR[t.g].z0) / DZ); return tileAt(t.g, Math.round((x - GR[t.g].x0 - (r & 1) * HW / 2) / HW), r); };
const land = tiles.filter(t => t.land), fog = tiles.filter(t => t.fog), sea = tiles.filter(t => !t.land && !t.fog);
for (const t of land) { const d = DEP[t.dep]; t.reg = d ? d.r : "00"; }
for (const t of tiles) t.dist = t.land || t.fog ? 0 : 99;
let front = land.concat(fog);
for (let step = 1; step < 7 && front.length; step++) { const nx = []; for (const t of front) for (let k = 0; k < 6; k++) { const n = nb(t, k); if (n && n.dist > step) { n.dist = step; nx.push(n); } } front = nx; }

// Seule la mer du rivage garde ses cases : au large, la grille ne dessine pas de rectangle sur le monde
const water = sea.filter(t => t.dist <= 3);

// Relief réel : hauteur selon l'altitude moyenne, exagérée par une racine carrée
const hauteur = alt => .45 + 2.6 * Math.sqrt(Math.max(alt, 0) / 4000);
for (const t of land) {
  const code = GR[t.g].code;
  let base = t.lat > 48.6 ? "#5f8f3e" : t.lon < .5 ? "#6c9a45" : "#74a046";
  if (t.lat < 45.2 && t.lon < 1.5) base = "#8ea24b";
  if (MEDITERRANEE.has(t.dep)) base = "#b0a35f";
  if (code) base = code === "973" ? "#2f6f3a" : "#4f8f45";
  let c = col(base);
  // Collines boisées en vert sombre, roche grise en haute montagne
  if (t.alt > 300) c.lerp(col("#41632f"), Math.min(1, (t.alt - 300) / 600));
  if (t.alt > 1100) c.lerp(col("#8f8c82"), Math.min(.85, (t.alt - 1100) / 700));
  if (t.altMax >= 2300) c.lerp(col("#f1f3f4"), Math.min(.8, (t.altMax - 2300) / 1500 + .25));
  c.offsetHSL(0, 0, (hash(t.c, t.r) - .5) * .06); t.biome = c;
  t.baseH = hauteur(t.alt);
}

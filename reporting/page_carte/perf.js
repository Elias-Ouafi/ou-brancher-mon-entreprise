// ?perf=1 : mesures affichées à l'écran et gardées dans window.PERF, pour juger la fluidité sur la machine qui montre la page
if (new URLSearchParams(location.search).get("perf") === "1") { const panneau = document.createElement("pre"), durees = [], gl = renderer.getContext();
  panneau.className = "perf frame"; document.body.append(panneau); window.PERF = { chargement: null, blocages: [] };
  // Lu une seule fois : chaque lecture attend la puce et fausserait la mesure
  const info = gl.getExtension("WEBGL_debug_renderer_info"), puce = info ? gl.getParameter(info.UNMASKED_RENDERER_WEBGL) : "", rang = p => [...durees].sort((a, b) => a - b)[Math.floor(p * (durees.length - 1))] || 0; let avant = 0;
  // Calculs de plus de 50 ms d'affilée, ceux d'avant l'ouverture du panneau compris : la page n'y répond pas
  new PerformanceObserver(l => PERF.blocages.push(...l.getEntries().map(e => [Math.round(e.startTime), Math.round(e.duration)]))).observe({ type: "longtask", buffered: true });
  const mesurer = ms => { if (PERF.chargement === null && renderer.info.render.frame) PERF.chargement = Math.round(performance.now());
    if (avant && PERF.chargement !== null) { durees.push(ms - avant); if (durees.length > 120) durees.shift(); } avant = ms; requestAnimationFrame(mesurer); };
  requestAnimationFrame(mesurer);
  setInterval(() => { const { calls, triangles } = renderer.info.render, total = PERF.blocages.reduce((s, [, d]) => s + d, 0);
    Object.assign(PERF, { median: rang(.5), lent: rang(.95), appels: calls, triangles, finesse: renderer.getPixelRatio() });
    panneau.textContent = [`Première image   ${fmt(PERF.chargement)} ms`, `Temps par image  ${fmt(PERF.median, 1)} ms (médiane), ${fmt(PERF.lent, 1)} ms (95 %)`, `Appels de dessin ${fmt(calls)}`, `Triangles        ${fmt(triangles)}`,
      `Blocages         ${PERF.blocages.length}, ${fmt(total)} ms en tout`, `Points par pixel ${fmt(PERF.finesse, 1)}`, puce].join("\n"); }, 500); }

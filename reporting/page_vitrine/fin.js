// Démo en ligne : joué après la carte, avec ses variables. L'écran de chargement s'efface à la première image
const finirChargement = () => renderer.info.render.frame ? $("chargement").remove() : requestAnimationFrame(finirChargement);
finirChargement();

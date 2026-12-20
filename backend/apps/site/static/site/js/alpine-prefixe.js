// Attributs Alpine écrits en data-x-* (data-x-on:click, data-x-bind:hidden…) :
// seuls les attributs data-* sont du HTML valide (RGAA 8.2). Chargé en `defer`
// juste avant alpine.min.js, pour s'inscrire avant son démarrage.
document.addEventListener("alpine:init", function () {
    Alpine.prefix("data-x-");
});

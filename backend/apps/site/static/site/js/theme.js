/* Choix de thème clair / sombre / automatique.
 *
 * Utilisé à deux endroits (voir base.html) :
 *   1. au chargement, dans le <head> AVANT le premier rendu, pour poser le
 *      thème avant la première peinture — sans quoi le navigateur afficherait
 *      une fraction de seconde le thème par défaut avant de le corriger ;
 *   2. par le sélecteur de thème du pied de page (Alpine, data-x-data/data-x-model).
 *
 * Pourquoi résoudre la préférence système en JavaScript plutôt que de laisser
 * faire Pico (`@media (prefers-color-scheme: dark)` sur `:root:not([data-theme])`,
 * cf. pico.classless.min.css) : notre palette claire surcharge ces mêmes
 * variables `--pico-*` avec une spécificité égale et une feuille chargée plus
 * tard, donc elle écrasait Pico en mode auto — fond clair sous thème système
 * sombre, avec les formulaires restés sombres. Il faudrait sinon dupliquer la
 * liste des tokens sombres (une fois pour le média query, une fois pour le
 * choix explicite). En posant `data-theme` ici, la feuille de style n'a que
 * deux blocs (`:root:not([data-theme="dark"])` et `:root[data-theme="dark"]`)
 * qui font autorité, et le mode auto suit les changements de thème du système.
 *
 * Sans JavaScript, l'attribut reste absent et c'est le thème clair qui
 * s'applique — c'est-à-dire l'apparence historique du site.
 *
 * Pas de build : un fichier JS servi tel quel par WhiteNoise, comme
 * carte-circonscriptions.js ou spectre-popup.js.
 */
window.qvqTheme = (function () {
    var CLE = "qvq-theme";
    var THEMES = ["light", "dark"];
    var requeteSysteme =
        window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)");

    // localStorage peut être indisponible (navigation privée, cookies bloqués) :
    // le thème reste alors simplement celui du système, sans mémorisation.
    function lire() {
        try {
            return window.localStorage.getItem(CLE);
        } catch (e) {
            return null;
        }
    }

    function themeSysteme() {
        return requeteSysteme && requeteSysteme.matches ? "dark" : "light";
    }

    // `valeur` est soit un thème explicite ("light"/"dark"), soit "auto" : dans
    // ce dernier cas on oublie la préférence mémorisée et on suit le système.
    function appliquer(valeur) {
        var explicite = THEMES.indexOf(valeur) >= 0;
        var theme = explicite ? valeur : themeSysteme();
        document.documentElement.dataset.theme = theme;
        try {
            if (explicite) {
                window.localStorage.setItem(CLE, valeur);
            } else {
                window.localStorage.removeItem(CLE);
            }
        } catch (e) {
            /* Le thème reste appliqué, seule sa mémorisation est perdue. */
        }
        return theme;
    }

    // Appliqué dès le chargement du fichier (il est chargé dans le <head>,
    // avant la feuille de style) : c'est le seul moyen d'éviter le clignotement.
    appliquer(lire());

    // Changement de thème du système en cours de visite : ne concerne que le
    // mode auto, un choix explicite primant sur la préférence du système.
    if (requeteSysteme && requeteSysteme.addEventListener) {
        requeteSysteme.addEventListener("change", function () {
            if (!lire()) {
                appliquer(null);
            }
        });
    }

    return { lire: lire, appliquer: appliquer };
})();
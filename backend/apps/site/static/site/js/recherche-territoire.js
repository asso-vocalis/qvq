// Navigation au clavier des suggestions de recherche (voir
// site/_recherche_circonscription_formulaire.html), sur l'accueil et sur la
// page « Trouver mes élus ».
//
// Le champ est un `role="combobox"` : sans ce fichier, la liste de suggestions
// n'était atteignable qu'à la tabulation, en skips longs et sans ordre
// garanti — sur un téléphone à clavier, ou pour un visiteur qui navigue au
// clavier, la recherche était de fait inutilisable.
//
// Volontairement **rien de plus** que la navigation : les suggestions restent
// de vrais liens (`href` vers une URL qui rend le résultat côté serveur), donc
// le site reste entièrement utilisable sans JavaScript. C'est la même ligne de
// conduite que pour la pagination : on n'ajoute que ce que le HTML ne sait pas
// faire, jamais ce qu'il sait déjà.
//
// htmx remplace le contenu de #suggestions à chaque frappe : l'écoute est donc
// portée par le conteneur (délégation), jamais par les liens eux-mêmes, et
// aucune attache n'est à refaire après un échange.

document.addEventListener("DOMContentLoaded", function () {
    var champ = document.getElementById("adresse-recherche");
    var suggestions = document.getElementById("suggestions");
    if (!champ || !suggestions) {
        return;
    }

    function liens() {
        return Array.prototype.slice.call(suggestions.querySelectorAll("a[href]"));
    }

    // `aria-expanded` est l'état announced par le lecteur d'écran : il doit
    // dire s'il y a quelque chose à parcourir sous le champ, pas « le champ a
    // été utilisé ».
    function majExpansion() {
        champ.setAttribute("aria-expanded", liens().length ? "true" : "false");
    }

    // Flèche bas depuis le champ : on entre dans les suggestions. Sans
    // `preventDefault`, le navigateur ferait défiler la page au lieu de donner
    // le focus au premier résultat.
    champ.addEventListener("keydown", function (evenement) {
        if (evenement.key !== "ArrowDown") {
            return;
        }
        var premier = liens()[0];
        if (!premier) {
            return;
        }
        evenement.preventDefault();
        premier.focus();
    });

    // Navigation entre suggestions. Le conteneur garde l'écoute même quand son
    // contenu vient d'être échangé par htmx.
    suggestions.addEventListener("keydown", function (evenement) {
        var courant = evenement.target.closest("a[href]");
        if (!courant) {
            return;
        }
        if (evenement.key === "Escape") {
            // Retour à la saisie sans effacer ce qui est tapé : l'utilisateur
            // veut souvent corriger un caractère, pas recommencer.
            evenement.preventDefault();
            champ.focus();
            return;
        }
        if (evenement.key !== "ArrowDown" && evenement.key !== "ArrowUp") {
            return;
        }
        var liste = liens();
        var position = liste.indexOf(courant);
        if (position === -1) {
            return;
        }
        evenement.preventDefault();
        var suivant = position + (evenement.key === "ArrowDown" ? 1 : -1);
        if (suivant >= liste.length || suivant < 0) {
            // Au bout de la liste, on rend la main au champ plutôt que de
            // boucler : boucler surprises (le focus repart en haut alors qu'on
            // est en train de lire la liste).
            champ.focus();
            return;
        }
        liste[suivant].focus();
    });

    // Le contenu est échangé après la frappe (délai htmx) : c'est là que l'on
    // sait ce qu'il contient, pas à l'événement `input`.
    document.body.addEventListener("htmx:afterSettle", function (evenement) {
        if (evenement.target === suggestions) {
            majExpansion();
        }
    });

    majExpansion();
});

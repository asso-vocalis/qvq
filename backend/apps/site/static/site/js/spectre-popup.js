// Popup au clic sur un segment de l'échiquier de l'accueil (voir
// accueil.html, .spectre-segment) : identifie le parti (sigle, nom,
// effectif) et propose un lien vers sa fiche — même principe que la bulle
// de résultat sur la carte de circonscription (carte-circonscriptions.js),
// mais en JS simple : pas de widget cartographique impliqué ici, un seul
// popup positionné en `fixed` près du segment cliqué suffit (le spectre est
// une barre étroite dans la colonne latérale, pas une carte plein écran —
// pas besoin d'un mode "panneau fixe" séparé pour mobile).
document.addEventListener("DOMContentLoaded", function () {
    var popup = document.getElementById("spectre-popup");
    var segments = document.querySelectorAll(".spectre-segment");
    if (!popup || segments.length === 0) {
        return;
    }

    var titre = popup.querySelector(".spectre-popup-titre");
    var effectif = popup.querySelector(".spectre-popup-effectif");
    var lien = popup.querySelector(".spectre-popup-lien");
    var segmentActif = null;

    function fermerPopup() {
        popup.hidden = true;
        if (segmentActif) {
            segmentActif.setAttribute("aria-expanded", "false");
        }
        segmentActif = null;
    }

    function ouvrirPopup(segment) {
        titre.textContent = segment.dataset.partiSigle + " — " + segment.dataset.partiNom;
        effectif.textContent = segment.dataset.partiEffectif;
        lien.href = segment.dataset.partiUrl;
        popup.hidden = false;

        // Position sous le segment, recalée pour ne jamais déborder du
        // viewport à droite/gauche (mesurée après l'affichage : offsetWidth
        // vaut 0 tant que `hidden` est vrai).
        var rect = segment.getBoundingClientRect();
        var gauche = Math.min(
            Math.max(rect.left, 8),
            window.innerWidth - popup.offsetWidth - 8
        );
        popup.style.left = gauche + "px";
        popup.style.top = rect.bottom + 8 + "px";

        segment.setAttribute("aria-expanded", "true");
        segmentActif = segment;
        // Focus déplacé directement dans le popup (pas de dépendance à
        // l'ordre du DOM, le popup est un unique élément partagé placé une
        // fois hors des boucles de segments) : rend le lien immédiatement
        // atteignable au clavier après ouverture.
        lien.focus();
    }

    segments.forEach(function (segment) {
        segment.addEventListener("click", function (evenement) {
            evenement.stopPropagation();
            if (segmentActif === segment) {
                fermerPopup();
            } else {
                ouvrirPopup(segment);
            }
        });
    });

    document.addEventListener("click", function (evenement) {
        if (!popup.hidden && !popup.contains(evenement.target)) {
            fermerPopup();
        }
    });

    document.addEventListener("keydown", function (evenement) {
        if (evenement.key === "Escape" && !popup.hidden) {
            var declencheur = segmentActif;
            fermerPopup();
            if (declencheur) {
                // La barre est masquée aux lecteurs d'écran : le focus va à la
                // liste des partis de la même chambre.
                declencheur.closest(".spectre-chambre").querySelector("summary").focus();
            }
        }
    });
});

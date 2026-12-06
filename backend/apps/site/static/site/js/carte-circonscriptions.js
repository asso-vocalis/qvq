// Carte des territoires de la page "Circonscriptions" (voir
// site/recherche_circonscription.html, site/accueil.html et
// apps.site.views.TerritoiresTuilesView).
//
// Rendu WebGL avec **MapLibre GL JS** (vendorisé comme Leaflet l'était, pas
// de build npm), à la place de Leaflet. Trois conséquences, toutes voulues :
//
// 1. Les territoires arrivent en **tuiles** (`…/tuiles/<niveau>/<z>/<x>/<y>.json`,
//    source GeoJSON tuilée) et non plus en un GeoJSON de la fenêtre visible,
//    rechargé à chaque déplacement. C'est le principal gain : une tuile est
//    mise en cache et survit au déplacement, là où l'ancien endpoint
//    renvoyait jusqu'à 295 Ko et 1,69 s (circonscriptions, échelle nationale).
// 2. Le fond de carte reste le raster IGN, identique à l'ancien rendu : le
//    passage ne change pas l'aspect du site, seulement la façon dont il est
//    composé.
// 3. Les couleurs politiques sont lues en base (colonnes dénormalisées
//    `parti_*`, voir apps.territoires.tasks.recalculer_cartes_politiques) :
//    la jointure spatiale par circonscription, qui coûtait 0,79 s par requête
//    au niveau EPCI, n'a plus lieu d'être faite à l'affichage.
//
// Le niveau affiché reste choisi par le visiteur (un <select> dans la barre
// d'outils, et les puces posées sur la carte), jamais déduit du zoom.
document.addEventListener("DOMContentLoaded", function () {
    var conteneur = document.querySelector("[data-carte-circonscriptions]");
    if (!conteneur) {
        return;
    }
    // Carte impossible à afficher : la carte n'est pas interactive, mais la
    // recherche d'adresse reste utilisable — on le dit plutôt que d'afficher
    // une zone vide sans explication.
    function _signalerCarteIndisponible() {
        var aide = document.getElementById("carte-statut");
        if (aide) {
            aide.textContent =
                "La carte interactive n'est pas disponible sur ce navigateur. Utilisez le champ de recherche.";
        }
    }
    if (typeof maplibregl === "undefined") {
        // MapLibre n'a pas été chargé (site/_maplibre.html) : navigateur sans
        // modules ES, fichier introuvable, ou environnement de test.
        _signalerCarteIndisponible();
        return;
    }

    var messageStatut = document.getElementById("carte-statut");
    var urlResolutionPoint = conteneur.dataset.urlResolutionPoint;
    var urlTerritoire = conteneur.dataset.urlTerritoire;
    var urlContours = conteneur.dataset.urlContours;
    var urlLegende = conteneur.dataset.urlLegende;

    // Vue initiale : le rectangle de la France métropolitaine, Corse comprise
    // (borne est élargie pour ne pas la rogner). Il est appliqué par
    // `fitBounds` au chargement : une position/zoom fixe ne cadre pas la
    // France à la fois dans la carte de l'accueil (petite) et dans celle de la
    // page dédiée (pleine largeur), alors qu'un rectangle s'adapte au format.
    // Coins en **[ouest, sud] / [est, nord]** : c'est l'ordre de
    // `fitBounds`, pas celui, plus naturel, de « latitude, longitude ». Lu à
    // l'envers, le cadrage plaçait la caméra en Somalie (vérifié à l'écran).
    var EMPRISE_FRANCE = [
        [-5.6, 41.3],
        [9.9, 51.2],
    ];
    // Position de repli le temps que la carte s'initialise et que le conteneur
    // s'ait sa taille — et pour une vue partagée par l'URL, qui prime sur tout.
    var VUE_DEFAUT = { centre: [2.2, 46.6], zoom: 5.6 };
    var vueUrl = _position_depuis_url();
    var vueInitiale = vueUrl || VUE_DEFAUT;
    vueInitiale.partagee = Boolean(vueUrl);
    // L'échelon vient aussi de l'URL quand la vue est partagée : sans cela, un
    // lien pointant sur les départements d'une ville s'ouvrait sur les régions.
    // Les **puces** sont la seule référence des échelons connus : le `<select>`
    // qui les doublait a été supprimé.
    var pucesRef = conteneur.parentNode.querySelector("[data-carte-puces]");

    // Renvoie un booléen, non la puce trouvée : sinon `niveauActif` se
    // retrouvait être un élément DOM et l'URL partait avec
    // « [object HTMLButtonElement] » (constaté avec l'ancien <option>).
    function _niveau_connu(niveau) {
        return Boolean(pucesRef && pucesRef.querySelector('[data-niveau="' + niveau + '"]'));
    }

    var niveauDansUrl = new URLSearchParams(window.location.search).get("niveau");
    var niveauActif = niveauDansUrl && _niveau_connu(niveauDansUrl)
        ? niveauDansUrl
        : conteneur.dataset.niveauDefaut;
    var reduireMouvements = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    // Fond de carte : tuiles raster IGN Géoplateforme. En WMTS mode KVP, mais la
    // grille "PM_0_19" (Pseudo Mercator) s'aligne sur le schéma de tuilage
    // standard — d'où les {z}/{x}/{y} directs, sans plugin WMTS.
    //
    // Le style est construit **en entier** et posé par `setStyle` à chaque
    // changement d'échelon, plutôt que d'ajouter/retirer sources et couches à la
    // main : les couches ajoutées après coup n'étaient pas retenues de façon
    // fiable ici (constaté : la source disparaissait du style sans lever
    // d'erreur), alors que le style complet l'est toujours.
    var TUILES_FOND =
        "https://data.geopf.fr/wmts?SERVICE=WMTS&VERSION=1.0.0&REQUEST=GetTile" +
        "&LAYER=GEOGRAPHICALGRIDSYSTEMS.PLANIGNV2&STYLE=normal&FORMAT=image/png" +
        "&TILEMATRIXSET=PM_0_19&TILEMATRIX={z}&TILEROW={y}&TILECOL={x}";
    var COULEUR_NEUTRE = "#8fa3b0";

    // Le Plan IGN ne couvre ni la Nouvelle-Calédonie, ni la Polynésie
    // française, ni Wallis-et-Futuna (tuiles en 404, constaté le 2026-10-04) :
    // sous leurs contours, le fond restait vide. Les orthophotos IGN les
    // couvrent ; elles sont posées **au-dessus** du Plan, et non dessous :
    // faute de tuile à un zoom donné, MapLibre réaffiche la tuile parente du
    // Plan (couverture mondiale grossière), agrandie, qui masquait
    // l'orthophoto sous un aplat flou (constaté à Nouméa). Les `bounds`
    // limitent ces couches et leurs requêtes à ces trois territoires : aucune
    // tuile de plus en métropole ni dans les autres outre-mer.
    var TUILES_ORTHOPHOTOS =
        "https://data.geopf.fr/wmts?SERVICE=WMTS&VERSION=1.0.0&REQUEST=GetTile" +
        "&LAYER=ORTHOIMAGERY.ORTHOPHOTOS&STYLE=normal&FORMAT=image/jpeg" +
        "&TILEMATRIXSET=PM_0_19&TILEMATRIX={z}&TILEROW={y}&TILECOL={x}";
    var EMPRISES_SANS_PLAN_IGN = {
        "nouvelle-caledonie": [163.0, -23.0, 169.0, -19.0],
        polynesie: [-155.0, -28.5, -134.0, -7.5],
        "wallis-et-futuna": [-178.5, -14.6, -175.9, -13.0],
    };

    function _style() {
        var sources = {};
        var couchesOrthophotos = [];
        Object.keys(EMPRISES_SANS_PLAN_IGN).forEach(function (territoire) {
            var id = "orthophotos-" + territoire;
            sources[id] = {
                type: "raster",
                tiles: [TUILES_ORTHOPHOTOS],
                tileSize: 256,
                bounds: EMPRISES_SANS_PLAN_IGN[territoire],
            };
            couchesOrthophotos.push({ id: id, type: "raster", source: id });
        });
        return {
            version: 8,
            sources: Object.assign(sources, {
                fond: {
                    type: "raster",
                    tiles: [TUILES_FOND],
                    tileSize: 256,
                    attribution: "© IGN-F/Géoportail",
                },
                territoires: {
                    type: "geojson",
                    // Données remplacées par `setData` à chaque déplacement
                    // (voir `chargerContours`). Le tuilage vectoriel aurait été
                    // préférable — une tuile de quelques kilo-octets au lieu
                    // de la vue entière — mais il est bloqué des deux côtés
                    // dans les versions déployées : `ST_AsMVT` est incomplet
                    // côté PostGIS et MapLibre refuse les sources GeoJSON
                    // tuilées (`unknown property "tiles"`). Voir
                    // docs/architecture.md.
                    data: { type: "FeatureCollection", features: [] },
                    promoteId: "code",
                },
            }),
            layers: [{ id: "fond", type: "raster", source: "fond" }].concat(couchesOrthophotos, [

                {
                    id: "territoires",
                    type: "fill",
                    source: "territoires",
                    // La couleur vient des colonnes dénormalisées lues par le
                    // serveur (`parti_couleur`) ; la teinte neutre ne sert
                    // qu'à un territoire sans élu attribué.
                    paint: {
                        "fill-color": ["coalesce", ["get", "parti_couleur"], COULEUR_NEUTRE],
                        "fill-opacity": ["case", ["has", "parti_couleur"], 0.45, 0.15],
                    },
                },
                {
                    id: "territoires-contour",
                    type: "line",
                    source: "territoires",
                    paint: { "line-color": "#1f3a5c", "line-width": 1.4 },
                },
            ]),
        };
    }

    var carte;
    try {
        carte = new maplibregl.Map({
            container: conteneur,
            style: _style(),
            center: vueInitiale.centre,
            zoom: vueInitiale.zoom,
            minZoom: 3,
            maxZoom: 18,
            // Molette désactivée par défaut : au-dessus d'une carte, elle empêchait
            // de faire défiler la page (mesuré : défilement bloqué) — surtout
            // gênant sur l'accueil, où la carte est au-dessus du contenu à lire.
            scrollZoom: false,
            attributionControl: false,
            fadeDuration: reduireMouvements ? 0 : 200,
        });
    } catch (erreur) {
        // Depuis MapLibre 6, WebGL2 est obligatoire et son absence (navigateur
        // ancien, machine sans accélération, WebGL désactivé) n'est plus un
        // événement `error` sur une carte à moitié construite : le
        // constructeur lève `GPUInitializationError`. Même repli que sans
        // MapLibre ; toute autre erreur est un bug, qu'on laisse remonter.
        if (erreur instanceof maplibregl.GPUInitializationError) {
            _signalerCarteIndisponible();
            return;
        }
        throw erreur;
    }
    carte.addControl(new maplibregl.NavigationControl({ visualizePitch: false }), "top-right");
    carte.addControl(
        // Contours des 7 circonscriptions du Pacifique et des Antilles du Nord
        // tirés d'OpenStreetMap (voir integrations/openstreetmap.py) : la
        // licence ODbL impose cette attribution.
        new maplibregl.AttributionControl({
            compact: true,
            customAttribution: [
                "© IGN-F/Géoportail",
                'Contours : data.gouv.fr, Etalab, <a href="https://www.openstreetmap.org/copyright">© contributeurs OpenStreetMap</a>',
            ],
        }),
        "bottom-right"
    );
    // Le coin bas-gauche appartient à la légende : l'échelle y passait
    // dessous. Ajoutée après l'attribution, elle s'empile au-dessus du « i ».
    carte.addControl(new maplibregl.ScaleControl({ maxWidth: 110, unit: "metric" }), "bottom-right");
    // MapLibre ouvre l'attribution compacte et ne la replie qu'au premier
    // glisser : dépliée, elle recouvrait la légende dès l'arrivée sur la page.
    // Repliée, elle reste accessible d'un clic sur le « i ».
    var attribution = conteneur.querySelector(".maplibregl-ctrl-attrib");
    if (attribution) {
        attribution.classList.remove("maplibregl-compact-show");
    }
    carte.on("load", function () {
        // Vue initiale : le rectangle de la France, sauf si l'URL partage une
        // vue ("la carte de mon député") — auquel cas c'est elle qui fait foi.
        if (!vueInitiale.partagee) {
            _cadrerFrance(0);
        }
        // L'échelon affiché est aligné sur les deux contrôles (select et
        // puces) avant le premier chargement : il peut venir de l'URL.
        changerNiveau(niveauActif);
    });

    var particule = null;
    var filtrePartis = [];
    var infobulle = null;
    var minuteurLegende = null;

    function annoncer(texte) {
        if (messageStatut) {
            messageStatut.textContent = texte;
        }
    }

    function _position_depuis_url() {
        var parametres = new URLSearchParams(window.location.search);
        var lat = parseFloat(parametres.get("lat"));
        var lon = parseFloat(parametres.get("lon"));
        var zoom = parseFloat(parametres.get("zoom"));
        if (isNaN(lat) || isNaN(lon)) {
            return null;
        }
        return { centre: [lon, lat], zoom: isNaN(zoom) ? 12 : Math.round(zoom) };
    }

    // Cadrage France métropolitaine, Corse comprise. Partagé par la vue initiale
    // et le bouton « Vue France » : les deux doivent montrer exactement la même
    // chose, sinon « Vue France » ne revient pas où la page s'était ouverte.
    // La marge basse est plus large que les autres : la légende est posée en
    // bas à gauche et recouvrirait le sud du pays.
    function _cadrerFrance(duree) {
        carte.fitBounds(EMPRISE_FRANCE, {
            padding: { top: 24, bottom: 56, left: 24, right: 24 },
            duration: duree,
        });
    }

    // Panneaux posés sur la carte : frères du conteneur MapLibre dans
    // `.carte-zone`, donc jamais déplacés par les translations de la carte.
    var blocPuces = conteneur.parentNode.querySelector("[data-carte-puces]");
    var blocLegende = conteneur.parentNode.querySelector("[data-carte-legende]");
    var listeLegende = conteneur.parentNode.querySelector("[data-carte-legende-liste]");
    var boutonToutAfficher = conteneur.parentNode.querySelector("[data-carte-legende-tout]");
    var blocLegendeCorps = conteneur.parentNode.querySelector("[data-carte-legende-corps]");
    var basculeLegende = conteneur.parentNode.querySelector("[data-carte-legende-bascule]");
    var indiceLegende = conteneur.parentNode.querySelector("[data-carte-legende-indice]");

    // Il n'y a plus de barre d'outils : le seul contrôle de la carte est le
    // groupe de puces ci-dessus, posé dessus. La barre qui portait le
    // sélecteur d'échelon, « Vue France », la copie du lien et la case « Zoom à
    // la molette » a été supprimée, et avec elle le `hidden` qu'il fallait
    // enlever à l'exécution — un piège discret, puisque les puces, elles, sont
    // dans `.carte-zone` et fonctionnaient.
    var fiche = document.getElementById("fiche-territoire");
    var contenuFiche = document.getElementById("resultat-circonscription");

    // --- Échelon affiché et contours de la vue ---------------------------

    var controleContours = null;

    // Change d'échelon : seule la requête change, pas le style — couches et
    // expressions de couleur sont identiques pour tous les échelons.
    function _chargerNiveau(niveau) {
        niveauActif = niveau;
        chargerContours(true);
    }

    // Contours de la fenêtre visible, récupérés à la fin du geste et injectés
    // dans la source par `setData`. Le serveur répond en 6-95 ms selon
    // l'échelon (couleurs déjà calculées, géométrie simplifiée en base), et
    // une seule requête est en vol à la fois : deux réponses dans le désordre
    // afficheraient les contours d'une zone que le visiteur ne regarde plus.
    function chargerContours(annoncerNiveau) {
        var boite = carte.getBounds();
        var bbox = [
            boite.getWest(),
            boite.getSouth(),
            boite.getEast(),
            Math.min(boite.getNorth(), 85),
        ]
            .map(function (valeur) {
                return valeur.toFixed(3);
            })
            .join(",");
        if (controleContours) {
            controleContours.abort();
        }
        controleContours = new AbortController();
        fetch(urlContours + "?niveau=" + encodeURIComponent(niveauActif) + "&bbox=" + bbox, {
            signal: controleContours.signal,
        })
            .then(function (reponse) {
                return reponse.json();
            })
            .then(function (geojson) {
                var source = carte.getSource("territoires");
                if (source) {
                    source.setData(geojson);
                }
                // « Zoomez pour afficher les communes. » : renvoyé par le
                // serveur quand l'échelon choisi est trop fin pour la vue, donc
                // annoncé à chaque chargement (il dépend de la vue). L'échelon,
                // lui, n'est annoncé qu'au changement : le répéter à chaque
                // déplacement écraserait le message du geste en cours —
                // géolocalisation, ouverture d'une fiche — que le visiteur
                // n'entendrait jamais.
                if (geojson.message) {
                    annoncer(geojson.message);
                } else if (annoncerNiveau) {
                    annoncer(libelleEchelon(niveauActif));
                }
            })
            .catch(function (erreur) {
                if (erreur.name === "AbortError") {
                    return;
                }
                // Le rendu est dans le même enchaînement que la lecture de la
                // réponse : une erreur JS y atterrirait elle aussi, et se ferait
                // annoncer comme une panne réseau — trompeur, et impossible à
                // diagnostiquer depuis la page.
                if (erreur instanceof TypeError) {
                    console.error("Contours : requête en échec", erreur);
                    annoncer("Contours indisponibles pour le moment.");
                    return;
                }
                console.error("Contours : rendu en échec", (erreur && erreur.stack) || erreur);
                annoncer("Contours affichés, mais incomplets.");
            });
    }

    // Libellé **complet** de l'échelon, lu sur la puce (`data-libelle`) : le
    // texte affiché y est abrégé (« EPCI ») pour tenir sur une ligne, mais
    // c'est « EPCI (intercommunalités) » qui doit être annoncé.
    function libelleEchelon(niveau) {
        var puce = pucesRef && pucesRef.querySelector('[data-niveau="' + niveau + '"]');
        return puce ? puce.dataset.libelle || puce.textContent : niveau;
    }

    // Survol : le nom du territoire sous le curseur, dans une infobulle
    // maison (une couche de symboles MapLibre exigerait de charger un style
    // texte, pour un seul champ).
    carte.on("mousemove", "territoires", function (evenement) {
        carte.getCanvas().style.cursor = "pointer";
        _afficherInfobulle(evenement.point, evenement.features[0].properties);
    });
    carte.on("mouseleave", "territoires", function () {
        carte.getCanvas().style.cursor = "";
        _masquerInfobulle();
    });

    function _afficherInfobulle(point, proprietes) {
        if (!proprietes) {
            return;
        }
        if (!infobulle) {
            infobulle = document.createElement("div");
            infobulle.className = "carte-infobulle";
            infobulle.setAttribute("aria-hidden", "true");
            conteneur.parentNode.appendChild(infobulle);
        }
        var couleur = proprietes.parti_couleur || COULEUR_NEUTRE;
        var parti = proprietes.parti_code ? " — " + proprietes.parti_code : "";
        infobulle.innerHTML =
            '<span class="pastille-parti" style="--parti-couleur:' +
            couleur +
            '" aria-hidden="true"></span>' +
            proprietes.libelle +
            parti;
        var zone = conteneur.getBoundingClientRect();
        var x = Math.min(point.x + 12, zone.width - infobulle.offsetWidth - 8);
        var y = Math.max(8, point.y - infobulle.offsetHeight - 12);
        infobulle.style.left = Math.round(x) + "px";
        infobulle.style.top = Math.round(y) + "px";
        infobulle.hidden = false;
    }

    function _masquerInfobulle() {
        if (infobulle) {
            infobulle.hidden = true;
        }
    }

    // --- Fiche de résultat, dans la page ---------------------------------
    //
    // Un seul point d'arrivée pour les quatre entrées (clic sur un territoire,
    // recherche, géolocalisation, touche Entrée) : le bloc sous la carte. La
    // popup ancrée au point cliqué a été retirée — elle recouvrait la carte,
    // dépendait de la largeur de l'écran et coupait les longues listes
    // (conseil régional : 205 élus).

    function afficherFiche() {
        if (!fiche) {
            return;
        }
        fiche.hidden = false;
        // Le focus part sur la fiche et non sur le haut de la page : sans cela,
        // un visiteur au clavier (ou sur téléphone, où le résultat s'ouvre
        // hors de l'écran) ne voit rien se passer.
        // `block: "nearest"` : on ne fait défiler que si la fiche n'est pas
        // déjà visible. Avec la carte en pleine hauteur, un `block: "start"`
        // sautait à chaque résultat alors que la fiche était sous les yeux.
        fiche.focus({ preventScroll: true });
        fiche.scrollIntoView({ behavior: reduireMouvements ? "auto" : "smooth", block: "nearest" });
    }

    function fermerFiche() {
        if (fiche && !fiche.hidden) {
            fiche.hidden = true;
            if (contenuFiche) {
                contenuFiche.innerHTML = "";
            }
        }
    }

    // Clic sur un territoire : sa fiche d'élus. L'ancien clic « qui me
    // représente à ce point » est devenu le bouton de la fiche, la recherche
    // par adresse et la touche Entrée sur la carte : sur une carte entièrement
    // couverte de territoires, il n'y a plus de « vide » où cliquer.
    carte.on("click", "territoires", function (evenement) {
        var proprietes = evenement.features[0].properties;
        if (contenuFiche) {
            contenuFiche.innerHTML = '<p class="fiche-chargement">Chargement…</p>';
        }
        afficherFiche();
        var url =
            urlTerritoire +
            "?niveau=" +
            encodeURIComponent(proprietes.niveau || niveauActif) +
            "&code=" +
            encodeURIComponent(proprietes.code) +
            "&lat=" +
            evenement.lngLat.lat.toFixed(5) +
            "&lon=" +
            evenement.lngLat.lng.toFixed(5);
        htmx.ajax("GET", url, { target: "#resultat-circonscription", swap: "innerHTML" });
        annoncer("Fiche des élus de " + (proprietes.libelle || "") + ".");
    });

    var marqueur = null;

    function resoudrePoint(lat, lon) {
        // `marqueur.remove()` et surtout pas `carte.remove(marqueur)` :
        // `Map.remove()` détruit la carte entière.
        if (marqueur) {
            marqueur.remove();
        }
        marqueur = new maplibregl.Marker({ color: "#1f3a5c" })
            .setLngLat([lon, lat])
            .addTo(carte);
        var url = urlResolutionPoint + "?lat=" + lat + "&lon=" + lon;
        htmx.ajax("GET", url, { target: "#resultat-circonscription" });
        afficherFiche();
    }

    // Choix d'une suggestion de recherche : la carte se recentre dessus, en
    // plus de la fiche chargée par htmx (voir _adresse_suggestions_fragment.html).
    // Un territoire porte son emprise (`data-suggestion-emprise`, « ouest,sud,
    // est,nord »), une adresse son point. Ce recentrage avait disparu avec le
    // passage à MapLibre : la carte restait sur la métropole après le choix
    // de « Nouméa ». Délégation sur `document` : les suggestions sont
    // insérées par htmx après le chargement.
    var ZOOM_PAR_TYPE_SUGGESTION = { municipality: 12, locality: 13, street: 15, housenumber: 16 };
    document.addEventListener("click", function (evenement) {
        var lien = evenement.target.closest("[data-suggestion-emprise], [data-suggestion-lat]");
        if (!lien) {
            return;
        }
        var duree = reduireMouvements ? 0 : 800;
        if (lien.dataset.suggestionEmprise) {
            var b = lien.dataset.suggestionEmprise.split(",").map(parseFloat);
            carte.fitBounds(
                [
                    [b[0], b[1]],
                    [b[2], b[3]],
                ],
                { padding: 30, maxZoom: 13, duration: duree }
            );
            return;
        }
        var lat = parseFloat(lien.dataset.suggestionLat);
        var lon = parseFloat(lien.dataset.suggestionLon);
        if (marqueur) {
            marqueur.remove();
        }
        marqueur = new maplibregl.Marker({ color: "#1f3a5c" }).setLngLat([lon, lat]).addTo(carte);
        carte.flyTo({
            center: [lon, lat],
            zoom: ZOOM_PAR_TYPE_SUGGESTION[lien.dataset.suggestionType] || 13,
            duration: duree,
        });
    });

    var boutonFermerFiche = document.getElementById("fermer-fiche");
    if (boutonFermerFiche) {
        boutonFermerFiche.addEventListener("click", fermerFiche);
    }

    // Tout contenu échangé dans la fiche a pour effet de la rendre visible :
    // les quatre entrées convergent ici, sans répéter le même code. Le nom du
    // lieu resolu est annoncé quand la fiche en porte un (`data-lieu`,
    // voir _circonscription_resultat_fragment.html) : « vos élus ici » sans
    // dire où « ici » ne répond pas à la question posée.
    document.addEventListener("htmx:afterSettle", function (evenement) {
        if (evenement.target === contenuFiche) {
            afficherFiche();
            // Sans `data-lieu` (fiche d'un territoire), on annonce son titre :
            // sinon le message de la recherche précédente restait affiché
            // (« Vos élus à Saint-Martin » sous la fiche de Lyon).
            var lieu = contenuFiche.querySelector("[data-lieu]");
            var titre = contenuFiche.querySelector("h2");
            if (lieu) {
                annoncer("Vos élus à " + lieu.dataset.lieu + ".");
            } else if (titre) {
                annoncer("Élus de " + titre.textContent.trim() + ".");
            }
        }
    });

    // Délégation : le bouton « Qui me représente à cet endroit précis ? » vit
    // dans le contenu échangé, il n'est pas dans le DOM au chargement.
    if (fiche) {
        fiche.addEventListener("click", function (evenement) {
            if (evenement.target.closest("[data-territoire-resolution]")) {
                // Le point reste marqué sur la carte, et le résultat remplace
                // la fiche sur place : rien d'autre à faire ici.
                annoncer("Résolution du point cliqué sur la carte.");
            }
        });
    }

    // --- Légende et filtre par parti ---------------------------------------

    // La légende n'est pas déduite des tuiles : une tuile ne voit qu'une
    // fraction de la France, une somme par tuile donnerait une légende qui
    // changerait à chaque déplacement. Un endpoint dédié, sans géométrie.
    function chargerLegende() {
        if (!urlLegende) {
            return;
        }
        var boite = carte.getBounds();
        var url =
            urlLegende +
            "?niveau=" +
            encodeURIComponent(niveauActif) +
            "&bbox=" +
            [boite.getWest(), boite.getSouth(), boite.getEast(), borneNord(boite.getNorth())]
                .map(function (v) {
                    return v.toFixed(3);
                })
                .join(",");
        fetch(url)
            .then(function (reponse) {
                return reponse.json();
            })
            .then(construireLegende)
            .catch(function () {
                if (listeLegende) {
                    blocLegende.hidden = true;
                }
            });
    }

    // Au-delà de 85° la projection Web Mercator n'est pas définie ; la
    // légende n'a pas à remonter plus haut.
    function borneNord(latitude) {
        return Math.min(latitude, 85);
    }

    // « 67 députés + 24 sénateurs » : les deux chambres ne s'additionnent pas
    // (et les échelons sous le département n'ont que des députés), voir
    // TerritoiresLegendeView.
    // Espaces insécables (\u00a0) dans chaque groupe : quand la ligne
    // déborde, elle se coupe entre « 62 députés », « + 29 sénateurs » et
    // « · en tête : 2 », jamais au milieu de l'un d'eux.
    function _sieges(parti) {
        var parties = [];
        if (parti.deputes) {
            parties.push(parti.deputes + (parti.deputes > 1 ? "\u00a0députés" : "\u00a0député"));
        }
        if (parti.senateurs) {
            parties.push(
                parti.senateurs + (parti.senateurs > 1 ? "\u00a0sénateurs" : "\u00a0sénateur")
            );
        }
        return parties.join(" +\u00a0");
    }

    function construireLegende(donnees) {
        if (!listeLegende) {
            return;
        }
        var partis = donnees.partis || [];
        if (!partis.length) {
            blocLegende.hidden = true;
            listeLegende.innerHTML = "";
            majBoutonToutAfficher();
            return;
        }
        blocLegende.hidden = false;
        listeLegende.innerHTML = "";
        partis.forEach(function (parti) {
            var item = document.createElement("li");
            var bouton = document.createElement("button");
            bouton.type = "button";
            bouton.className = "carte-legende-parti";
            bouton.dataset.sigle = parti.sigle;
            bouton.setAttribute(
                "aria-pressed",
                filtrePartis.length === 0 || filtrePartis.indexOf(parti.sigle) !== -1 ? "true" : "false"
            );
            // Un parti qui a des élus dans la zone sans y être en tête nulle
            // part n'a aucun territoire à montrer : le filtrer viderait la
            // carte. Il reste listé (ses sièges comptent), mais inactif.
            bouton.disabled = parti.territoires === 0;
            bouton.innerHTML =
                '<span class="pastille-parti" style="--parti-couleur:' +
                parti.couleur +
                '" aria-hidden="true"></span><span class="carte-legende-nom">' +
                parti.sigle +
                '</span><span class="carte-legende-compte">' +
                _sieges(parti) +
                (parti.territoires ? " ·\u00a0en\u00a0tête\u00a0:\u00a0" + parti.territoires : "") +
                "</span>";
            item.appendChild(bouton);
            listeLegende.appendChild(item);
        });
        majBoutonToutAfficher();
        _majBascule(partis.length);
    }

    // Repli de la légende. Sur téléphone, la liste ouverte masquait près de la
    // moitié de la carte — le seul endroit où l'on voit ce qu'on filtre. Pliée,
    // elle ne coûte qu'une ligne, et son intitulé annonce quand même combien
    // de partis sont en jeu (information perdue sinon, la carte étant
    // entièrement colorée par eux).
    function _replier(repliee, nombrePartis) {
        if (basculeLegende) {
            basculeLegende.setAttribute("aria-expanded", repliee ? "false" : "true");
        }
        if (blocLegendeCorps) {
            blocLegendeCorps.hidden = repliee;
        }
        if (indiceLegende && nombrePartis !== undefined) {
            indiceLegende.textContent = repliee
                ? nombrePartis + (nombrePartis > 1 ? " partis" : " parti")
                : "▾";
        }
    }

    function _majBascule(nombrePartis) {
        var repliee = basculeLegende && basculeLegende.getAttribute("aria-expanded") === "false";
        _replier(repliee, nombrePartis);
    }

    if (basculeLegende) {
        // Repliée d'emblée sur téléphone, ouverte sur grand écran : l'état de
        // repli est celui de l'écran, pas celui du dernier visite.
        _replier(window.matchMedia("(max-width: 700px)").matches);
        basculeLegende.addEventListener("click", function () {
            var repliee = basculeLegende.getAttribute("aria-expanded") === "true";
            _replier(repliee);
            annoncer(repliee ? "Partis repliés." : "Partis dépliés.");
        });
    }

    // Filtre : sans sélection, tout est visible ; sinon seuls les territoires
    // des partis retenus. Les territoires sans parti connu restent visibles
    // dans tous les cas, sinon le filtre laisserait des trous inexpliqués.
    function _appliquerFiltre() {
        if (!carte.getLayer("territoires")) {
            return;
        }
        var etat = filtrePartis.length
            ? [
                  "any",
                  ["in", ["get", "parti_code"], ["literal", filtrePartis]],
                  ["!", ["has", "parti_code"]],
              ]
            : null;
        carte.setFilter("territoires", etat);
    }

    function majBoutonToutAfficher() {
        if (boutonToutAfficher) {
            boutonToutAfficher.hidden = filtrePartis.length === 0;
        }
    }

    if (listeLegende) {
        listeLegende.addEventListener("click", function (evenement) {
            var bouton = evenement.target.closest("[data-sigle]");
            if (!bouton) {
                return;
            }
            var sigle = bouton.dataset.sigle;
            var position = filtrePartis.indexOf(sigle);
            if (position === -1) {
                filtrePartis.push(sigle);
            } else {
                filtrePartis.splice(position, 1);
            }
            // Tous les boutons, pas seulement celui cliqué : au premier clic,
            // les autres partis quittent la carte et doivent paraître éteints.
            listeLegende.querySelectorAll("[data-sigle]").forEach(function (autre) {
                var retenu =
                    filtrePartis.length === 0 || filtrePartis.indexOf(autre.dataset.sigle) !== -1;
                autre.setAttribute("aria-pressed", retenu ? "true" : "false");
            });
            _appliquerFiltre();
            majBoutonToutAfficher();
            annoncer(
                position === -1 ? "Filtre : " + sigle + " uniquement." : "Filtre " + sigle + " désactivé."
            );
        });
    }

    if (boutonToutAfficher) {
        boutonToutAfficher.addEventListener("click", function () {
            filtrePartis = [];
            listeLegende
                .querySelectorAll("[data-sigle]")
                .forEach(function (bouton) {
                    bouton.setAttribute("aria-pressed", "true");
                });
            _appliquerFiltre();
            majBoutonToutAfficher();
            annoncer("Tous les territoires sont affichés.");
        });
    }

    // --- Échelon, mouvements, partage ---------------------------------------

    function changerNiveau(niveau) {
        if (blocPuces) {
            blocPuces.querySelectorAll("[data-niveau]").forEach(function (puce) {
                var actif = puce.dataset.niveau === niveau;
                puce.setAttribute("aria-checked", actif ? "true" : "false");
                // `radiogroup` : un seul élément atteignable au Tab, les flèches
                // passent de l'un à l'autre.
                puce.tabIndex = actif ? 0 : -1;
            });
        }
        _masquerInfobulle();
        _chargerNiveau(niveau);
        chargerLegende();
    }

    if (blocPuces) {
        blocPuces.hidden = false;
        blocPuces.addEventListener("click", function (evenement) {
            var puce = evenement.target.closest("[data-niveau]");
            if (puce) {
                changerNiveau(puce.dataset.niveau);
            }
        });
        blocPuces.addEventListener("keydown", function (evenement) {
            if (evenement.key !== "ArrowRight" && evenement.key !== "ArrowLeft") {
                return;
            }
            var puces = Array.prototype.slice.call(blocPuces.querySelectorAll("[data-niveau]"));
            var index = puces.indexOf(document.activeElement);
            if (index === -1) {
                return;
            }
            evenement.preventDefault();
            var suivant = (index + (evenement.key === "ArrowRight" ? 1 : puces.length - 1)) % puces.length;
            puces[suivant].focus();
            changerNiveau(puces[suivant].dataset.niveau);
        });
    }

    carte.on("moveend", function () {
        _masquerInfobulle();
        _masquerInfobulle();
        // Contours et légende sont rechargés à la fin du geste (250 ms sans
        // mouvement) : une requête par image serait absurde, et c'était
        // précisément la requête par déplacement qui coûtait cher avant le
        // précalcul des couleurs politiques.
        clearTimeout(minuteurLegende);
        minuteurLegende = setTimeout(function () {
            chargerContours();
            chargerLegende();
        }, 250);
        // URL partagée : le visiteur peut envoyer « sa » carte. `replaceState`
        // et non `pushState` : un push par déplacement polluerait l'historique.
        var centre = carte.getCenter();
        var parametres = new URLSearchParams(window.location.search);
        parametres.set("lat", centre.lat.toFixed(5));
        parametres.set("lon", centre.lng.toFixed(5));
        parametres.set("zoom", carte.getZoom().toFixed(1));
        parametres.set("niveau", niveauActif);
        window.history.replaceState(null, "", window.location.pathname + "?" + parametres.toString());
    });

    // Géolocalisation : le bouton est dans le formulaire de recherche, à côté
    // du champ — c'est là qu'on demande « qui me représente », pas dans la barre
    // d'outils de la carte (supprimée).
    var boutonGeo = document.getElementById("geolocalisation");
    if (boutonGeo && navigator.geolocation) {
        boutonGeo.addEventListener("click", function () {
            annoncer("Recherche de votre position…");
            boutonGeo.disabled = true;
            navigator.geolocation.getCurrentPosition(
                function (position) {
                    boutonGeo.disabled = false;
                    var lat = position.coords.latitude;
                    var lon = position.coords.longitude;
                    carte.flyTo({
                        center: [lon, lat],
                        zoom: 14,
                        duration: reduireMouvements ? 0 : 800,
                    });
                    // Déduire les élus du point, et pas seulement déplacer la
                    // carte : c'est la promesse du bouton (« où suis-je ? »
                    // doit répondre, pas poser une question au ciel).
                    resoudrePoint(lat, lon);
                    // Pas d'annonce ici : à l'échange de la fiche, celle-ci
                    // annonce le lieu résolu (`data-lieu`), ce qui vaut mieux
                    // qu'un « élus de ce point affichés » sans nom.
                },
                function (erreur) {
                    boutonGeo.disabled = false;
                    // Permission refusée, position indisponible, délai
                    // dépassé : on ne bouge pas la carte et on **dit pourquoi**,
                    // plutôt que de laisser croire à un bug. Le code de
                    // l'API distingue les trois cas.
                    var messages = {
                        1: "Position refusée : autorisez la localisation dans votre navigateur pour l'utiliser.",
                        2: "Position indisponible pour le moment.",
                        3: "Position introuvable, la recherche a expiré.",
                    };
                    annoncer(messages[erreur.code] || "Position non obtenue.");
                },
                { timeout: 10000, maximumAge: 60000 }
            );
        });
    }


    // Clavier : Entrée et Espace sur la carte résolvent le point au centre de
    // la vue. MapLibre sait déplacer et zoomer, pas sélectionner : sans ce
    // traitement, la fonction de la page était inaccessible sans souris.
    //
    // L'écoute est sur le **canvas**, pas sur le conteneur : c'est MapLibre qui
    // donne le focus et le `tabindex` au canvas, le conteneur `#carte` n'étant
    // qu'un `div` non focusable (vérifié : `tabindex` absent). Le conteneur
    // garde pour lui le rôle `region` et le nom accessible.
    carte.getCanvas().addEventListener("keydown", function (evenement) {
        if (evenement.key !== "Enter" && evenement.key !== " ") {
            return;
        }
        evenement.preventDefault();
        var centre = carte.getCenter();
        resoudrePoint(centre.lat, centre.lng);
    });
});
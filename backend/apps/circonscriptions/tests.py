import importlib
import json
from unittest import mock

from django.contrib.gis.geos import GEOSGeometry, MultiPolygon, Polygon
from django.test import SimpleTestCase

from integrations import openstreetmap as osm

from .models import _cle_tri_pays

# Table pays -> circonscription chargée par la migration de données (nom de
# module commençant par un chiffre : importlib plutôt qu'un import direct).
fe = importlib.import_module("apps.circonscriptions.migrations.0004_francais_etranger")

from .tasks import circonscription_depuis_feature, territoires_depuis_geometries

# Propriétés réelles (Ain, 4e circonscription), extraites d'un téléchargement
# du GeoJSON "Contours géographiques des circonscriptions législatives"
# (data.gouv.fr) réalisé lors de la conception de ce connecteur. Géométrie
# remplacée par un carré minimal (le fichier réel en fait ~22 Ko à lui seul
# pour cette seule circonscription) : seul le type géométrique (Polygon)
# importe pour ce test, pas le tracé exact.
_FEATURE_POLYGON = {
    "type": "Feature",
    "properties": {
        "codeDepartement": "01",
        "nomDepartement": "Ain",
        "codeCirconscription": "0104",
        "nomCirconscription": "4ème circonscription",
    },
    "geometry": {
        "type": "Polygon",
        "coordinates": [[[5.0, 46.0], [5.1, 46.0], [5.1, 46.1], [5.0, 46.1], [5.0, 46.0]]],
    },
}

# Cas réel constaté (Alpes-de-Haute-Provence, 1ère circonscription) : la
# source renvoie un MultiPolygon plutôt qu'un Polygon pour certaines
# circonscriptions (îles séparées du contour principal) — géométrie
# également remplacée par un carré minimal.
_FEATURE_MULTIPOLYGON = {
    "type": "Feature",
    "properties": {
        "codeDepartement": "04",
        "nomDepartement": "Alpes-de-Haute-Provence",
        "codeCirconscription": "0401",
        "nomCirconscription": "1ère circonscription",
    },
    "geometry": {
        "type": "MultiPolygon",
        "coordinates": [[[[6.0, 44.0], [6.1, 44.0], [6.1, 44.1], [6.0, 44.1], [6.0, 44.0]]]],
    },
}


class CirconscriptionDepuisFeatureTests(SimpleTestCase):
    def test_construit_code_et_defaults_depuis_une_feature_polygon(self):
        code, defaults = circonscription_depuis_feature(_FEATURE_POLYGON)

        self.assertEqual(code, "0104")
        self.assertEqual(defaults["departement_code"], "01")
        self.assertEqual(defaults["departement_nom"], "Ain")
        self.assertEqual(defaults["numero"], 4)
        self.assertEqual(defaults["geometrie"].geom_type, "MultiPolygon")

    def test_normalise_un_multipolygon_source_en_multipolygon(self):
        code, defaults = circonscription_depuis_feature(_FEATURE_MULTIPOLYGON)

        self.assertEqual(code, "0401")
        self.assertEqual(defaults["numero"], 1)
        self.assertEqual(defaults["geometrie"].geom_type, "MultiPolygon")

    def test_numero_sur_departement_corse(self):
        # La Corse a des codes département alphanumériques ("2A"/"2B") : vérifie
        # que le retrait de préfixe fonctionne aussi dans ce cas.
        feature = {
            "properties": {
                "codeDepartement": "2A",
                "nomDepartement": "Corse-du-Sud",
                "codeCirconscription": "2A02",
                "nomCirconscription": "2ème circonscription",
            },
            "geometry": _FEATURE_POLYGON["geometry"],
        }

        code, defaults = circonscription_depuis_feature(feature)

        self.assertEqual(code, "2A02")
        self.assertEqual(defaults["numero"], 2)


def _carre(x, y, cote=0.1):
    return Polygon.from_bbox((x, y, x + cote, y + cote))


class GeometrieOsmTests(SimpleTestCase):
    """Contours OSM : géométries à réparer et à simplifier (voir
    integrations/openstreetmap.py)."""

    def _feature(self, geometrie):
        return {
            "type": "Feature",
            "properties": {
                "codeDepartement": "ZP",
                "nomDepartement": "Polynésie française",
                "codeCirconscription": "ZP01",
            },
            "geometry": geometrie,
        }

    def test_code_et_numero_d_une_circonscription_d_outre_mer(self):
        code, defaults = circonscription_depuis_feature(
            self._feature(json.loads(_carre(-149.6, -17.6).json))
        )

        self.assertEqual(code, "ZP01")
        self.assertEqual(defaults["departement_code"], "ZP")
        self.assertEqual(defaults["numero"], 1)

    def test_repare_une_geometrie_invalide(self):
        # Polygone "papillon" (auto-intersecté), invalide comme la 1re
        # circonscription de Polynésie servie par OSM.
        papillon = {
            "type": "Polygon",
            "coordinates": [[[0, 0], [1, 1], [1, 0], [0, 1], [0, 0]]],
        }

        _, defaults = circonscription_depuis_feature(self._feature(papillon))

        self.assertTrue(defaults["geometrie"].valid)
        self.assertEqual(defaults["geometrie"].geom_type, "MultiPolygon")
        self.assertAlmostEqual(defaults["geometrie"].area, 0.5)

    def test_simplifie_si_tolerance_fournie(self):
        # Cercle très détaillé : la simplification doit réduire le nombre de
        # points sans changer le type.
        cercle = GEOSGeometry("POINT(0 0)").buffer(1, quadsegs=500)
        feature = self._feature(json.loads(cercle.json))

        _, brut = circonscription_depuis_feature(feature)
        _, simplifie = circonscription_depuis_feature(feature, tolerance=0.01)

        self.assertLess(simplifie["geometrie"].num_coords, brut["geometrie"].num_coords)
        self.assertEqual(simplifie["geometrie"].geom_type, "MultiPolygon")


class TerritoiresDepuisGeometriesTests(SimpleTestCase):
    """Saint-Barthélemy et Saint-Martin : une circonscription, deux
    territoires sénatoriaux."""

    def setUp(self):
        self.ile_a = _carre(0, 0)
        self.ilot_a = _carre(0.2, 0)  # hors de la limite communale de A
        self.ile_b = _carre(5, 5)
        self.circonscription = MultiPolygon(self.ile_a, self.ilot_a, self.ile_b, srid=4326)
        self.territoires = {
            "A": MultiPolygon(_carre(0, 0, cote=0.1), srid=4326),
            "B": MultiPolygon(_carre(5, 5, cote=0.1), srid=4326),
        }

    def test_chaque_ile_va_a_son_territoire(self):
        resultat = territoires_depuis_geometries(self.circonscription, self.territoires)

        self.assertTrue(resultat["A"].contains(self.ile_a.centroid))
        self.assertTrue(resultat["B"].contains(self.ile_b.centroid))
        self.assertFalse(resultat["A"].intersects(self.ile_b))

    def test_un_ilot_hors_des_territoires_va_au_plus_proche(self):
        resultat = territoires_depuis_geometries(self.circonscription, self.territoires)

        self.assertTrue(resultat["A"].contains(self.ilot_a.centroid))
        # Les territoires recouvrent exactement la circonscription.
        union = resultat["A"].union(resultat["B"])
        self.assertAlmostEqual(union.area, self.circonscription.area)

    def test_territoire_sans_partie_omis(self):
        territoires = dict(self.territoires, C=MultiPolygon(_carre(50, 50), srid=4326))

        resultat = territoires_depuis_geometries(self.circonscription, territoires)

        self.assertEqual(set(resultat), {"A", "B"})


class ConnecteurOpenStreetMapTests(SimpleTestCase):
    def test_features_au_format_du_jeu_data_gouv(self):
        geometrie = {"type": "MultiPolygon", "coordinates": []}
        reponse = mock.Mock(json=mock.Mock(return_value=geometrie))
        with mock.patch.object(osm.requests, "get", return_value=reponse) as get:
            features = list(osm.iter_circonscriptions())

        self.assertEqual(len(features), 7)
        codes = {f["properties"]["codeCirconscription"] for f in features}
        self.assertEqual(codes, {"ZN01", "ZN02", "ZP01", "ZP02", "ZP03", "ZW01", "ZX01"})
        self.assertEqual(features[0]["geometry"], geometrie)
        # User-Agent exigé par les services OSM.
        self.assertIn("User-Agent", get.call_args.kwargs["headers"])


class FrancaisEtrangerTests(SimpleTestCase):
    """Table pays -> circonscription (tableau n° 1 ter du Code électoral),
    chargée par la migration circonscriptions.0004."""

    def test_les_11_circonscriptions_sont_couvertes(self):
        self.assertEqual(set(fe.CIRCONSCRIPTION_PAR_PAYS.values()), set(range(1, 12)))

    def test_etats_issus_d_un_pays_du_tableau(self):
        # "Serbie-et-Monténégro", "Soudan" et "Swaziland" dans le texte de 2009.
        for pays in ("Serbie", "Monténégro", "Kosovo"):
            self.assertEqual(fe.CIRCONSCRIPTION_PAR_PAYS[pays], 7)
        self.assertEqual(fe.CIRCONSCRIPTION_PAR_PAYS["Soudan du Sud"], 10)
        self.assertEqual(fe.CIRCONSCRIPTION_PAR_PAYS["Eswatini"], 10)

    def test_territoires_absents_du_tableau_non_rattaches(self):
        for pays in ("Palestine", "Corée du Nord", "Bhoutan", "Taïwan"):
            self.assertNotIn(pays, fe.CIRCONSCRIPTION_PAR_PAYS)

    def test_libelle_aligne_sur_les_elus(self):
        # Clé de rapprochement avec Elu.departement_nom (AN et Sénat).
        self.assertEqual(fe.DEPARTEMENT_NOM, "Français établis hors de France")


class TriPaysTests(SimpleTestCase):
    def test_tri_alphabetique_sans_accents_ni_prefixe_iles(self):
        noms = ["Espagne", "Maurice", "Îles Marshall", "Égypte", "Malte", "Danemark"]

        noms.sort(key=_cle_tri_pays)

        self.assertEqual(
            noms, ["Danemark", "Égypte", "Espagne", "Malte", "Îles Marshall", "Maurice"]
        )

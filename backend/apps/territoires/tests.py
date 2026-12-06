"""
Tests de `apps.territoires`.

Pas d'accès base : ce qui est testé ici est la fonction de mapping pure
(`territoire_depuis_feature`), pas la tâche d'import — même choix que
`apps.elus.tests` et `apps.votes.tests`, le rôle applicatif `qvq` n'ayant pas
`CREATEDB` (voir docs/architecture.md).
"""

from django.test import SimpleTestCase

from .tasks import territoire_depuis_feature

# Géométries minimales : le mapping ne manipule que le type et les
# propriétés, la forme exacte du polygone n'a aucun intérêt ici.
_CARRÉ = {
    "type": "Polygon",
    "coordinates": [[[5.0, 46.0], [5.1, 46.0], [5.1, 46.1], [5.0, 46.1], [5.0, 46.0]]],
}


class TerritoireDepuisFeatureTests(SimpleTestCase):
    def test_lit_le_code_et_le_nom(self):
        code, defaults = territoire_depuis_feature(
            {"properties": {"code": "44", "nom": "Grand Est"}, "geometry": _CARRÉ}, "regions"
        )

        self.assertEqual(code, "44")
        self.assertEqual(defaults["nom"], "Grand Est")

    def test_normalise_un_polygon_en_multipolygon(self):
        # La source alterne entre Polygon et MultiPolygon selon que le
        # territoire a des îles séparées ; le modèle attend un type unique.
        _, defaults = territoire_depuis_feature(
            {"properties": {"code": "44", "nom": "Grand Est"}, "geometry": _CARRÉ}, "regions"
        )

        self.assertEqual(defaults["geometrie"].geom_type, "MultiPolygon")

    def test_conserve_un_multipolygon_deja_normalise(self):
        multipolygon = {"type": "MultiPolygon", "coordinates": [_CARRÉ["coordinates"]]}

        _, defaults = territoire_depuis_feature(
            {"properties": {"code": "44", "nom": "Grand Est"}, "geometry": multipolygon}, "regions"
        )

        self.assertEqual(defaults["geometrie"].geom_type, "MultiPolygon")

    def test_feature_sans_code_est_ignoree(self):
        # Une feature sans code n'est pas identifiable : l'import doit la laisser
        # de côté plutôt que créer une ligne sans clé.
        self.assertIsNone(
            territoire_depuis_feature(
                {"properties": {"nom": "Sans code"}, "geometry": _CARRÉ}, "regions"
            )
        )

    def test_les_echelons_englobants_ne_sont_portes_qu_aux_bons_niveaux(self):
        # La région n'a pas de parent ; le département a une région ; la
        # commune a les trois. Stocker les mêmes champs partout créerait des
        # colonnes vides sur trois modèles sur quatre.
        _, region = territoire_depuis_feature(
            {"properties": {"code": "44", "nom": "Grand Est"}, "geometry": _CARRÉ}, "regions"
        )
        _, departement = territoire_depuis_feature(
            {"properties": {"code": "67", "nom": "Bas-Rhin", "region": "44"}, "geometry": _CARRÉ},
            "departements",
        )
        _, commune = territoire_depuis_feature(
            {
                "properties": {
                    "code": "67482",
                    "nom": "Strasbourg",
                    "departement": "67",
                    "region": "44",
                    "epci": "246700488",
                },
                "geometry": _CARRÉ,
            },
            "communes",
        )

        self.assertNotIn("region_code", region)
        self.assertEqual(departement["region_code"], "44")
        self.assertNotIn("departement_code", departement)
        self.assertEqual(
            (commune["departement_code"], commune["region_code"], commune["epci_code"]),
            ("67", "44", "246700488"),
        )

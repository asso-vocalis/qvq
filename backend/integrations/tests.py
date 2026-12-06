import io
import zipfile
from datetime import date
from unittest import mock

import requests
from django.test import SimpleTestCase

from . import assemblee_nationale as an
from . import parlement_europeen as pe
from . import photos
from . import senat as sn
from . import wikidata


def _reponse(status_code, corps=None):
    reponse = mock.Mock(status_code=status_code)
    reponse.json.return_value = corps
    return reponse


class GetParlementEuropeenTests(SimpleTestCase):
    def _get(self, reponse):
        with mock.patch.object(pe._SESSION, "get", return_value=reponse):
            return pe._get("/meetings", year=2026)

    def test_renvoie_le_corps_complet(self):
        corps = {"data": [{"activity_id": "MTG-PL-2026-01-19"}], "@context": {}}
        self.assertEqual(self._get(_reponse(200, corps)), corps)

    def test_204_equivaut_a_une_liste_vide(self):
        self.assertEqual(self._get(_reponse(204)), {"data": []})

    def test_erreur_relayee_sous_un_200_leve_une_erreur_reseau(self):
        # Corps réel renvoyé par /meetings.
        corps = {
            "@id": "https://data.europarl.europa.eu/eli/dl/event/MTG-PL-2026-01-19",
            "error": "500 Internal Server Error from POST "
            "https://admin.data.europarl.europa.eu/api/v2/evts/?year=2026",
        }
        with self.assertRaises(requests.RequestException):
            self._get(_reponse(200, corps))


# Extrait réel du dump : 83008P a deux mandats clos, 21071F un mandat en cours.
_DUMP_ELUSEN = [
    "COPY autre (a, b) FROM stdin;",
    "1\t2",
    "\\.",
    "COPY elusen (eluid, dptnum, eludatdeb, eludatelu, eludatfin, etadebmancod, "
    "etafinmancod, temvalcod, evelic, evelib, evelil, eluanndeb, eluannfin, typmancod, "
    "senmat, eludatcum, turelucod, syscredat, sysmajdat) FROM stdin;",
    "1\t650\t1983-10-03 00:00:00\t1983-09-25 00:00:00\t1992-10-01 00:00:00\tELECTION"
    "\tFINMAN\tANCIEN\t\\N\t\\N\t\\N\t\\N\t\\N\tSENAT\t83008P\t\\N\tNR\t\\N\t\\N",
    "2\t650\t1992-10-02 00:00:00\t1992-09-27 00:00:00\t2001-03-02 00:00:00\tREN1"
    "\tDECEDE\tANCIEN\t\\N\t\\N\t\\N\t\\N\t2001\tSENAT\t83008P\t\\N\tNR\t\\N\t\\N",
    "53297\t335\t2023-10-02 00:00:00\t2023-09-24 00:00:00\t\\N\tELECTION\tACTIF"
    "\tACTIF\t\\N\t\\N\t\\N\t\\N\t\\N\tSENAT\t21071F\t\\N\tNR\t\\N\t\\N",
    "\\.",
    "COPY elueur (eluid) FROM stdin;",
]


def _bloc_copy(table, colonnes, lignes):
    """Bloc COPY d'un dump texte, colonnes `character(n)` complétées d'espaces."""
    return (
        [f"COPY {table} ({', '.join(colonnes)}) FROM stdin;"]
        + ["\t".join(ligne) for ligne in lignes]
        + ["\\."]
    )


# Valeurs réelles du dump dosleg pour pjl07-464 (accord avec le Bénin) :
# déposé au Sénat, adopté, transmis à l'AN, adopté définitivement, promulgué.
_DUMP_DOSLEG = [
    "SET client_encoding = 'UTF8';",
    *_bloc_copy("typloi", ["typloicod", "typloilib", "groupe"], [["cvn ", "convention", "cvn"]]),
    *_bloc_copy(
        "loi",
        ["loicod", "typloicod", "etaloicod", "deccoccod", "signet", "loidatjo", "date_decision"],
        [["29357       ", "cvn ", "04", "\\N", "pjl07-464", "2009-05-26 00:00:00", "\\N"]],
    ),
    *_bloc_copy("lecture", ["lecidt", "loicod", "typleccod"], [["1001", "29357       ", "1 "]]),
    *_bloc_copy(
        "lecass",
        ["lecassidt", "lecidt", "codass", "ordreass", "orgcod"],
        [["2001", "1001", "S", "1", "ETRA"], ["2002", "1001", "A", "2", "\\N"]],
    ),
    *_bloc_copy(
        "texte",
        ["texcod", "oritxtcod", "typtxtcod", "lecassidt", "orgcod", "txtoritxtdat"],
        [
            ["76273", "1 ", "1", "2001", "\\N", "2008-07-15 00:00:00"],
            ["77234", "11", "1", "2001", "\\N", "2008-12-16 00:00:00"],
            ["77122", "3 ", "1", "2002", "\\N", "2008-12-17 00:00:00"],
            ["78322", "14", "1", "2002", "\\N", "2009-05-14 00:00:00"],
            ["78400", "14", "1", "2002", "\\N", "\\N"],
        ],
    ),
    *_bloc_copy(
        "oritxt",
        ["oritxtcod", "oritxtlib", "oriordre", "codass"],
        [
            ["1 ", "déposé au Sénat", "1", "S"],
            ["11", "adopté par le Sénat", "2", "S"],
            ["3 ", "transmis à l'Assemblée nationale", "3", "A"],
            ["14", "adopté définitivement par l'Assemblée nationale", "4", "A"],
        ],
    ),
    *_bloc_copy("typlec", ["typleccod", "typleclib", "typlecord"], [["1 ", "Première lecture", "1"]]),
    *_bloc_copy("deccoc", ["deccoccod", "deccoclib"], [["03", "non conforme"]]),
    *_bloc_copy(
        "org",
        ["orgcod", "typorgcod", "orgnom"],
        [["ETRA", "COM  ", "commission des affaires étrangères, de la défense et des forces armées"]],
    ),
]


class DossiersDoslegTests(SimpleTestCase):
    def test_lit_les_tables_en_une_passe_sans_espaces_de_remplissage(self):
        tables = sn.tables_dump(_DUMP_DOSLEG, {"loi": ("loicod", "signet"), "typlec": ("typleccod",)})

        self.assertEqual(tables["loi"], [{"loicod": "29357", "signet": "pjl07-464"}])
        self.assertEqual(tables["typlec"], [{"typleccod": "1"}])

    def test_dump_sans_aucune_table_leve_dump_senat_vide(self):
        with self.assertRaises(sn.DumpSenatVide):
            sn.tables_dump(["SET client_encoding = 'UTF8';"], sn.COLONNES_DOSLEG)

    def test_table_absente_reste_une_erreur_de_schema(self):
        lignes = [ligne for ligne in _DUMP_DOSLEG if not ligne.startswith("COPY org ")]

        with self.assertRaises(ValueError) as contexte:
            sn.tables_dump(lignes, sn.COLONNES_DOSLEG)
        self.assertNotIsInstance(contexte.exception, sn.DumpSenatVide)

    def test_reconstitue_le_dossier_d_une_loi(self):
        tables = sn.tables_dump(_DUMP_DOSLEG, sn.COLONNES_DOSLEG)

        (dossier,) = sn.dossiers_depuis_tables_dosleg(tables)

        self.assertEqual(dossier["signet"], "pjl07-464")
        self.assertEqual(dossier["groupe"], "cvn")
        self.assertEqual(dossier["date_promulgation"], date(2009, 5, 26))
        self.assertIsNone(dossier["date_decision_cc"])
        # La version sans date est écartée ; les autres, triées par date.
        self.assertEqual(
            [(texte["date"], texte["origine"], texte["assemblee"]) for texte in dossier["textes"]],
            [
                (date(2008, 7, 15), "1", "S"),
                (date(2008, 12, 16), "11", "S"),
                (date(2008, 12, 17), "3", "A"),
                (date(2009, 5, 14), "14", "A"),
            ],
        )
        self.assertEqual(
            dossier["textes"][0]["organe"],
            "commission des affaires étrangères, de la défense et des forces armées",
        )
        self.assertEqual(dossier["textes"][3]["libelle_lecture"], "Première lecture")


class TableDumpSenatTests(SimpleTestCase):
    def test_lit_uniquement_le_bloc_de_la_table_demandee(self):
        lignes = list(sn.iter_table_dump(_DUMP_ELUSEN, "elusen"))

        self.assertEqual([ligne["senmat"] for ligne in lignes], ["83008P", "83008P", "21071F"])
        self.assertIsNone(lignes[2]["eludatfin"])

    def test_table_absente_leve_une_erreur(self):
        with self.assertRaises(ValueError):
            list(sn.iter_table_dump(_DUMP_ELUSEN, "elusen_renommee"))

    def test_dump_sans_aucune_table_leve_dump_senat_vide(self):
        # Dump réel publié sans aucun bloc COPY.
        lignes = ["--", "-- PostgreSQL database dump", "--", "SET client_encoding = 'UTF8';"]

        with self.assertRaises(sn.DumpSenatVide):
            list(sn.mandats_depuis_lignes_dump(lignes))

    def test_dump_sans_la_table_elusen_reste_une_erreur_de_schema(self):
        lignes = [ligne for ligne in _DUMP_ELUSEN if "elusen" not in ligne]

        with self.assertRaises(ValueError) as contexte:
            list(sn.mandats_depuis_lignes_dump(lignes))
        self.assertNotIsInstance(contexte.exception, sn.DumpSenatVide)

    def test_mandats_depuis_un_dump_complet(self):
        mandats = list(sn.mandats_depuis_lignes_dump(_DUMP_ELUSEN))

        self.assertEqual(
            [mandat["matricule"] for mandat in mandats], ["83008P", "83008P", "21071F"]
        )

    def test_normalise_un_mandat(self):
        lignes = list(sn.iter_table_dump(_DUMP_ELUSEN, "elusen"))

        self.assertEqual(
            [sn.mandat_depuis_ligne_elusen(ligne) for ligne in lignes[1:]],
            [
                {
                    "matricule": "83008P",
                    "date_debut": date(1992, 10, 2),
                    "date_fin": date(2001, 3, 2),
                },
                {"matricule": "21071F", "date_debut": date(2023, 10, 2), "date_fin": None},
            ],
        )


def _zip_dump(lignes):
    """ZIP export_sens minimal : un .sql fait des `lignes`."""
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w") as archive:
        archive.writestr("export_sens.sql", "\n".join(lignes) + "\n")
    return tampon.getvalue()


# Extraits réels du dump, colonnes inutiles retirées. `memgrppol` précède
# `grppol` : l'ordre des tables ne doit pas compter.
_DUMP_GROUPES = [
    "COPY memgrppol (memgrppolid, grppolcod, typapppolcod, memgrppoldatdeb, "
    "memgrppoldatfin, senmat) FROM stdin;",
    "3561\tAUCUN\tN\t2026-10-01 00:00:00\t2026-10-04 00:00:00\t19683J",
    "3600\tSOC\tN\t2026-10-05 00:00:00\t\\N\t19683J",
    "\\.",
    "COPY grppol (grppolcod, grppolliccou, grppollibcou) FROM stdin;",
    "AUCUN\tAucun\tSénateurs n'appartenant à aucun groupe",
    "SOC\tSER\tGroupe Socialiste, Écologiste et Républicain",
    "\\.",
    "COPY sen (senmat, sennomuse, senprenomuse, etasencod, sencircou) FROM stdin;",
    "19683J\tDupont\tMarie\tACTIF\tBas-Rhin",
    "\\.",
]


class ReplisDumpSenatTests(SimpleTestCase):
    """
    Exports ODSEN_* remplacés par une page HTML de connexion : les mêmes
    lignes sont reconstruites depuis le dump, au format des exports.
    """

    def test_senateur_au_format_odsen_general(self):
        self.assertEqual(
            list(sn.senateurs_depuis_dump(_zip_dump(_DUMP_GROUPES))),
            [
                {
                    "Matricule": "19683J",
                    "Nom_usuel": "Dupont",
                    "Prenom_usuel": "Marie",
                    "Etat": "ACTIF",
                    "Circonscription": "Bas-Rhin",
                }
            ],
        )

    def test_appartenances_au_format_odsen_histogroupes(self):
        appartenances = list(sn.appartenances_depuis_dump(_zip_dump(_DUMP_GROUPES)))

        self.assertEqual(
            appartenances[1],
            {
                "Matricule": "19683J",
                "Code_du_groupe_politique": "SOC",
                "Nom_court_du_groupe_politique": "Groupe Socialiste, Écologiste et Républicain",
                "Date_de_debut_d_appartenance": "2026-10-05 00:00:00",
                "Date_de_fin_d_appartenance": None,
            },
        )
        # Les dates du dump se lisent comme celles des exports.
        self.assertEqual(
            sn.date_depuis_export(appartenances[0]["Date_de_fin_d_appartenance"]),
            date(2026, 10, 4),
        )

    def _iter_senateurs(self, reponse_json, dump=None):
        with (
            mock.patch.object(sn.requests, "get", return_value=reponse_json) as get,
            mock.patch.object(sn, "_contenu_dump", return_value=dump) as contenu_dump,
        ):
            return list(sn.iter_senateurs()), get, contenu_dump

    def test_json_disponible_pas_de_dump(self):
        reponse = mock.Mock()
        reponse.json.return_value = {"results": [{"Matricule": "1"}]}

        senateurs, _, contenu_dump = self._iter_senateurs(reponse)

        self.assertEqual(senateurs, [{"Matricule": "1"}])
        contenu_dump.assert_not_called()

    def _page_html(self):
        reponse = mock.Mock()
        reponse.json.side_effect = requests.JSONDecodeError("Expecting value", "<!DOCTYPE", 0)
        return reponse

    def test_page_html_au_lieu_du_json_repli_sur_le_dump(self):
        senateurs, _, _ = self._iter_senateurs(self._page_html(), _zip_dump(_DUMP_GROUPES))

        self.assertEqual([s["Matricule"] for s in senateurs], ["19683J"])

    def test_json_et_dump_indisponibles_l_erreur_du_json_remonte(self):
        dump_vide = _zip_dump(["--", "SET client_encoding = 'UTF8';"])

        with self.assertRaises(requests.JSONDecodeError):
            self._iter_senateurs(self._page_html(), dump_vide)

    def test_erreur_http_pas_de_repli(self):
        # Une erreur HTTP/réseau est retentée par la tâche, pas masquée.
        reponse = mock.Mock()
        reponse.raise_for_status.side_effect = requests.HTTPError("503")

        with self.assertRaises(requests.HTTPError):
            self._iter_senateurs(reponse)


class SlugDossierSenatTests(SimpleTestCase):
    def _dossier(self, senat_chemin):
        return {"titreDossier": {"titre": "Texte", "senatChemin": senat_chemin}}

    def test_format_actuel(self):
        dossier = self._dossier("https://www.senat.fr/dossier-legislatif/pjl25-635.html")
        self.assertEqual(an.slug_dossier_senat(dossier), "pjl25-635")

    def test_ancien_format(self):
        dossier = self._dossier("http://www.senat.fr/dossierleg/ppl09-558.html")
        self.assertEqual(an.slug_dossier_senat(dossier), "ppl09-558")

    def test_lien_vers_un_texte_plutot_qu_un_dossier(self):
        dossier = self._dossier("http://www.senat.fr/leg/pjl16-582.html")
        self.assertIsNone(an.slug_dossier_senat(dossier))

    def test_sans_dossier_au_senat(self):
        # Balise XML vide convertie en {"@xsi:nil": "true"} par la source.
        self.assertIsNone(an.slug_dossier_senat(self._dossier({"@xsi:nil": "true"})))
        self.assertIsNone(an.slug_dossier_senat(self._dossier(None)))
        self.assertIsNone(an.slug_dossier_senat({}))


class IterScrutinsSessionSenatTests(SimpleTestCase):
    PAGE_LISTE = (
        b'<p class="my-2"><a href="/scrutin-public/2026/scr2026-1.html">Scrutin n\xc2\xb0 1</a>'
        b' <a href="/dossier-legislatif/pjl26-001.html">dossier</a></p>'
    )

    def _lister(self, session, status_code, contenu=b""):
        reponse = mock.Mock(status_code=status_code, content=contenu)
        reponse.raise_for_status.side_effect = (
            requests.HTTPError(str(status_code)) if status_code >= 400 else None
        )
        with mock.patch.object(sn.requests, "get", return_value=reponse):
            return list(sn.iter_scrutins_session(session))

    def test_session_en_cours_sans_page_liste_est_vide(self):
        # 404 tant que la session n'a eu aucun scrutin.
        self.assertEqual(self._lister(sn.SESSIONS[-1], 404), [])

    def test_404_sur_une_session_close_remonte(self):
        with self.assertRaises(requests.HTTPError):
            self._lister(sn.SESSIONS[0], 404)

    def test_session_en_cours_autre_erreur_remonte(self):
        with self.assertRaises(requests.HTTPError):
            self._lister(sn.SESSIONS[-1], 500)

    def test_session_en_cours_publiee_est_parsee(self):
        self.assertEqual(
            self._lister(sn.SESSIONS[-1], 200, self.PAGE_LISTE),
            [{"numero": "1", "dossier_slug": "pjl26-001"}],
        )


class DocumentsTests(SimpleTestCase):
    def test_texte_de_l_assemblee_servi_par_sa_reference(self):
        self.assertEqual(
            an.url_document("PIONANR5L17BTA0266", date(2026, 4, 8)),
            "https://www.assemblee-nationale.fr/dyn/opendata/PIONANR5L17BTA0266.html",
        )
        self.assertEqual(an.libelle_document("PIONANR5L17BTA0266"), "Texte adopté n° 266")
        self.assertEqual(an.libelle_document("PIONANR5L17BTC2193"), "Texte de la commission n° 2193")

    def test_texte_du_senat_par_session_d_octobre_a_septembre(self):
        # Exemples réels de ppl25-530 : déposé en avril 2026 (session 2025-2026),
        # adopté en octobre 2026 (session 2026-2027).
        self.assertEqual(
            an.url_document("PIONSNR5S479B0530", date(2026, 4, 9)),
            "https://www.senat.fr/leg/ppl25-530.html",
        )
        self.assertEqual(
            an.url_document("PIONSNR5S499BTC0062", date(2026, 10, 14)),
            "https://www.senat.fr/leg/ppl26-062.html",
        )
        self.assertEqual(
            an.url_document("PIONSNR5S499BTA0010", date(2026, 10, 19)),
            "https://www.senat.fr/leg/tas26-010.html",
        )
        self.assertEqual(
            an.url_document("PRJLSNR5S499B0155", date(2026, 11, 19)),
            "https://www.senat.fr/leg/pjl26-155.html",
        )

    def test_rapport_ou_reference_illisible_sans_lien(self):
        # Un rapport budgétaire en tomes n'a pas de page à sa référence.
        self.assertEqual(an.url_document("RAPPANR5L17B3291", date(2026, 10, 10)), "")
        self.assertEqual(an.url_document("", date(2026, 10, 10)), "")
        self.assertEqual(an.libelle_document("n'importe quoi"), "")


class UrlPhotoDeputeTests(SimpleTestCase):
    def test_numero_sans_prefixe(self):
        self.assertEqual(
            an.url_photo_depute("PA793214"),
            "https://www.assemblee-nationale.fr/dyn/static/tribun/17/photos/carre/793214.jpg",
        )


class TelechargerPhotoTests(SimpleTestCase):
    URL = "https://www.europarl.europa.eu/mepphoto/5565.jpg"

    def _session(self, status_code=200, type_mime="image/jpeg", morceaux=(b"jpeg",)):
        reponse = mock.Mock(status_code=status_code, headers={"Content-Type": type_mime})
        reponse.iter_content.return_value = list(morceaux)
        if status_code >= 400:
            reponse.raise_for_status.side_effect = requests.HTTPError(str(status_code))
        session = mock.Mock()
        session.get.return_value = reponse
        return session

    def test_image_copiee(self):
        self.assertEqual(
            photos.telecharger_photo(self.URL, session=self._session(type_mime="image/jpeg; charset=binary")),
            (b"jpeg", "image/jpeg"),
        )

    def test_404_photo_absente(self):
        with self.assertRaises(photos.PhotoAbsente):
            photos.telecharger_photo(self.URL, session=self._session(status_code=404))

    def test_page_html_refusee(self):
        with self.assertRaises(photos.PhotoInvalide):
            photos.telecharger_photo(self.URL, session=self._session(type_mime="text/html"))

    def test_image_trop_lourde_refusee(self):
        trop = (b"x" * (photos.TAILLE_MAX_OCTETS // 2 + 1),) * 2
        with self.assertRaises(photos.PhotoInvalide):
            photos.telecharger_photo(self.URL, session=self._session(morceaux=trop))

    def test_autre_erreur_http_remonte_pour_retry(self):
        with self.assertRaises(requests.RequestException):
            photos.telecharger_photo(self.URL, session=self._session(status_code=503))


class ArticlesWikipediaTests(SimpleTestCase):
    def test_lit_les_lignes_sparql(self):
        reponse = mock.Mock(status_code=200)
        reponse.json.return_value = {
            "results": {
                "bindings": [
                    {
                        "id": {"type": "literal", "value": "605782"},
                        "article": {"type": "uri", "value": "https://fr.wikipedia.org/wiki/Laurent_Marcangeli"},
                    }
                ]
            }
        }
        with mock.patch.object(wikidata.requests, "get", return_value=reponse) as get:
            articles = wikidata.articles_wikipedia("P4123")
        self.assertEqual(articles, {"605782": "https://fr.wikipedia.org/wiki/Laurent_Marcangeli"})
        self.assertIn("wdt:P4123", get.call_args.kwargs["params"]["query"])
        self.assertIn("User-Agent", get.call_args.kwargs["headers"])

    def test_erreur_http_remonte(self):
        reponse = mock.Mock(status_code=503)
        reponse.raise_for_status.side_effect = requests.HTTPError("503")
        with mock.patch.object(wikidata.requests, "get", return_value=reponse):
            with self.assertRaises(requests.RequestException):
                wikidata.articles_wikipedia("P4123")


class UrlFicheDeputeTests(SimpleTestCase):
    def test_adresse_officielle(self):
        self.assertEqual(
            an.url_fiche_depute("PA793214"), "https://www.assemblee-nationale.fr/dyn/deputes/PA793214"
        )

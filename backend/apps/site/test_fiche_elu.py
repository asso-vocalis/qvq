"""
Fiche d'un élu : en-tête d'identité, place du parti sur l'échiquier, onglets
et tableaux. Sur une vraie base (`TestCase`, voir test_base_reelle.py) : la
page entière est rendue, échiquier compris (agrégat sur jointure).
"""
import math
from datetime import date
from unittest.mock import patch

from django.db import connection
from django.template.loader import render_to_string
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from apps.elus.models import (
    Collaborateur,
    Commission,
    Elu,
    GroupeParlementaire,
    MembreCommission,
    MembreGroupe,
    PhotoElu,
)
from apps.elus_territoriaux.models import EluTerritorial
from apps.partis.models import AppartenancePartis, Parti
from apps.scrutins.models import Loi, RoleLoi, Scrutin
from apps.site.hemicycle import disposer_sieges
from apps.site.templatetags.affichage import circonscription
from apps.site.views.elus import (
    LONGUEUR_MAX_RECHERCHE,
    age_en_annees,
    annonce_resultats,
    colonnes_tableau,
    credit_photo,
    parametres_tableau,
    position_echiquier,
)
from apps.votes.models import Vote
from integrations import assemblee_nationale as an


def _elu(identifiant, **champs):
    champs.setdefault("chambre", "AN")
    champs.setdefault("mandat_en_cours", True)
    return Elu.objects.create(
        nom=f"Nom{identifiant}", prenom="Prénom", identifiant_source=identifiant, **champs
    )


class FicheEluTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.gauche = Parti.objects.create(nom="Parti de gauche", sigle="PG", position_politique=-50)
        cls.droite = Parti.objects.create(nom="Parti de droite", sigle="PD", position_politique=50)
        cls.elu = _elu("PA1")
        AppartenancePartis.objects.create(
            elu=cls.elu, parti=cls.gauche, date_debut=date(2022, 6, 1), date_fin=date(2024, 6, 9)
        )
        AppartenancePartis.objects.create(elu=cls.elu, parti=cls.droite, date_debut=date(2024, 7, 1))
        # Un collègue de chaque bord, pour que l'échiquier ait deux groupes.
        AppartenancePartis.objects.create(elu=_elu("PA2"), parti=cls.gauche, date_debut=date(2024, 7, 1))
        loi = Loi.objects.create(titre="Loi sur les essais", chambre="AN", identifiant_source="L1")
        RoleLoi.objects.create(elu=cls.elu, loi=loi, role=RoleLoi.ROLE_RAPPORTEUR)
        scrutin = Scrutin.objects.create(
            titre="Scrutin sur l'ensemble", chambre="AN", date_scrutin=date(2025, 1, 15),
            identifiant_source="S1", loi=loi,
        )
        Vote.objects.create(elu=cls.elu, scrutin=scrutin, position=Vote.POSITION_POUR)
        cls.url = reverse("site:elu-detail", args=[cls.elu.slug])

    def _page(self, **parametres):
        reponse = self.client.get(self.url, parametres)
        self.assertEqual(reponse.status_code, 200)
        return reponse

    def test_onglet_par_defaut_votes(self):
        reponse = self._page()
        self.assertEqual(reponse.context["onglet_actif"], "votes")
        self.assertContains(reponse, '<a href="/scrutins/', html=False)
        self.assertContains(reponse, f'href="{self.url}" aria-current="page"')

    def test_liens_vers_une_autre_page_hors_boost(self):
        # Boosté, le lien chercherait #fiche-elu-sections dans la page de la loi.
        self.assertContains(self._page(), '<a data-hx-boost="false" href="/lois/')

    def test_periode_en_cours_face_au_bilan(self):
        ancien = Scrutin.objects.create(
            titre="Ancien scrutin", chambre="AN", date_scrutin=date(2020, 1, 15),
            identifiant_source="S0", periode="15",
        )
        Vote.objects.create(elu=self.elu, scrutin=ancien, position=Vote.POSITION_CONTRE)
        Scrutin.objects.filter(identifiant_source="S1").update(periode=an.LEGISLATURE)
        contexte = self._page().context
        self.assertEqual(contexte["stats_votes"]["total"], 2)
        self.assertEqual(contexte["total_periode"], 1)
        self.assertEqual(
            {p["cle"]: p["nombre"] for p in contexte["repartition_periode"]}["contre"], 0
        )
        self.assertFalse(contexte["periode_seule"])

    def test_bilan_identique_a_la_periode_en_une_zone(self):
        Scrutin.objects.filter(identifiant_source="S1").update(periode=an.LEGISLATURE)
        reponse = self._page()
        self.assertTrue(reponse.context["periode_seule"])
        self.assertContains(reponse, "pas de bilan distinct")
        self.assertNotContains(reponse, "Bilan · ")
        self.assertContains(reponse, 'id="chiffres-repartition"', count=1)

    def test_onglet_inconnu_retombe_sur_votes(self):
        self.assertEqual(self._page(onglet="inexistant").context["onglet_actif"], "votes")

    def test_historique_en_tableau(self):
        reponse = self._page(onglet="historique")
        self.assertContains(reponse, "<caption")
        self.assertContains(reponse, "Parti de gauche")
        self.assertContains(reponse, 'href="?onglet=historique" aria-current="page"')
        # Seul l'onglet affiché interroge sa table.
        self.assertNotIn("page_obj", reponse.context)

    def test_lois_en_tableau(self):
        reponse = self._page(onglet="lois")
        self.assertContains(reponse, "Loi sur les essais")
        self.assertContains(reponse, "<td>Rapporteur</td>", html=False)

    def test_nombres_des_onglets(self):
        nombres = {o["cle"]: o["nombre"] for o in self._page().context["onglets"]}
        self.assertEqual(nombres, {"votes": 1, "lois": 1, "historique": 2})

    def test_onglet_vide_masque_sauf_ouvert(self):
        RoleLoi.objects.filter(elu=self.elu).delete()
        cles = lambda reponse: [o["cle"] for o in reponse.context["onglets"]]
        self.assertEqual(cles(self._page()), ["votes", "historique"])
        self.assertIn("lois", cles(self._page(onglet="lois")))

    def test_identite_en_tete_avec_echiquier(self):
        reponse = self._page()
        self.assertContains(reponse, 'class="fiche-identite encart"')
        self.assertContains(reponse, "spectre-segment-actif")
        # La phrase porte l'information de la barre, masquée aux lecteurs d'écran.
        self.assertContains(reponse, "2<sup>e</sup> groupe sur 2 en partant de la gauche")
        self.assertContains(reponse, '<div class="spectre-ligne" aria-hidden="true">')
        # L'autre groupe mène à sa fiche, hors du parcours clavier ; le sien n'est pas un lien.
        self.assertContains(reponse, f'<a class="spectre-segment" href="/partis/{self.gauche.slug}/" tabindex="-1"')
        self.assertNotContains(reponse, f'href="/partis/{self.droite.slug}/" tabindex="-1"')


class AccessibiliteFicheEluTests(TestCase):
    """Critères RGAA / WCAG propres à la fiche, vérifiables dans le HTML rendu."""

    @classmethod
    def setUpTestData(cls):
        cls.elu = _elu("PA20", date_debut_mandat=date(2024, 7, 7))
        loi = Loi.objects.create(titre="Loi A", chambre="AN", identifiant_source="L20")
        RoleLoi.objects.create(elu=cls.elu, loi=loi, role=RoleLoi.ROLE_AUTEUR)
        cls.url = reverse("site:elu-detail", args=[cls.elu.slug])

    def test_titre_de_page_par_onglet(self):
        self.assertContains(self.client.get(self.url), "<title>Prénom NomPA20 — ")
        self.assertContains(
            self.client.get(self.url, {"onglet": "lois"}), "<title>Lois — Prénom NomPA20 — "
        )

    def test_focus_repris_par_le_titre_apres_htmx_seulement(self):
        self.assertNotContains(self.client.get(self.url), "autofocus")
        reponse = self.client.get(self.url, {"onglet": "lois"}, HTTP_HX_REQUEST="true")
        self.assertContains(reponse, '<h2 id="section-titre" class="visuellement-masque" tabindex="-1" autofocus>')

    def test_nombre_des_onglets_explicite(self):
        reponse = self.client.get(self.url)
        self.assertContains(reponse, '<span class="visuellement-masque">, 1 loi</span>')
        self.assertContains(reponse, '<span class="visuellement-masque">, 0 vote</span>')

    def test_mandat_en_toutes_lettres(self):
        reponse = self.client.get(self.url)
        self.assertContains(reponse, "Depuis le 7 juillet 2024")
        self.assertNotContains(reponse, "→")

    def test_tableaux_dans_un_conteneur_defilant(self):
        reponse = self.client.get(self.url, {"onglet": "lois"})
        self.assertContains(reponse, '<div class="tableau-defilant">\n<table>')


class PositionEchiquierTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.parti = Parti.objects.create(nom="Parti seul", sigle="PS1")

    def test_ancien_elu_sans_echiquier(self):
        ancien = _elu("PA10", mandat_en_cours=False)
        AppartenancePartis.objects.create(elu=ancien, parti=self.parti, date_debut=date(2024, 7, 1))
        self.assertIsNone(position_echiquier(ancien))

    def test_appartenance_close_sans_echiquier(self):
        elu = _elu("PA11")
        AppartenancePartis.objects.create(
            elu=elu, parti=self.parti, date_debut=date(2022, 6, 1), date_fin=date(2024, 6, 9)
        )
        self.assertIsNone(position_echiquier(elu))

    def test_parti_en_cours(self):
        elu = _elu("PA12")
        AppartenancePartis.objects.create(elu=elu, parti=self.parti, date_debut=date(2024, 7, 1))
        position = position_echiquier(elu)
        self.assertEqual((position["parti"].pk, position["rang"]), (self.parti.pk, 1))


class ParametresTableauTests(SimpleTestCase):
    """Lecture des paramètres d'URL de tri et de recherche, sans base."""

    def test_tri_par_defaut(self):
        self.assertEqual(parametres_tableau("votes", {}), ("date", "desc", "", False))

    def test_colonne_ou_ordre_inconnus(self):
        self.assertEqual(
            parametres_tableau("votes", {"tri": "hack", "ordre": "drop"})[:2], ("date", "desc")
        )
        # Colonne valide, ordre invalide : le sens du premier clic sur la colonne.
        self.assertEqual(parametres_tableau("historique", {"tri": "fin", "ordre": "x"})[:2], ("fin", "desc"))

    def test_recherche_nettoyee_et_bornee(self):
        recherche = parametres_tableau("lois", {"q": "  " + "a" * 500})[2]
        self.assertEqual(len(recherche), LONGUEUR_MAX_RECHERCHE)

    def test_colonnes_aria_sort_et_prochain_clic(self):
        colonnes = {c["cle"]: c for c in colonnes_tableau("votes", "date", "desc")}
        self.assertEqual(colonnes["date"]["aria_sort"], "descending")
        self.assertEqual(colonnes["date"]["ordre_suivant"], "asc")
        self.assertIsNone(colonnes["scrutin"]["aria_sort"])
        self.assertEqual(colonnes["scrutin"]["ordre_suivant"], "asc")

    def test_annonce_accordee(self):
        self.assertEqual(
            annonce_resultats("lois", 1, "loi", "asc", "climat"),
            "1 loi pour « climat », triée par loi, ordre croissant.",
        )
        self.assertEqual(
            annonce_resultats("votes", 3, "date", "desc", ""),
            "3 votes, triés par date, ordre décroissant.",
        )


class TriRechercheFicheEluTests(TestCase):
    """Tri et recherche sur une vraie base : `qvq_unaccent`, NULL et jointures."""

    @classmethod
    def setUpTestData(cls):
        cls.elu = _elu("PA30")
        cls.url = reverse("site:elu-detail", args=[cls.elu.slug])
        retraites = Loi.objects.create(
            titre="Projet de loi portant réforme des retraites", chambre="AN", identifiant_source="L30"
        )
        climat = Loi.objects.create(titre="Loi climat et résilience", chambre="AN", identifiant_source="L31")
        RoleLoi.objects.create(elu=cls.elu, loi=retraites, role=RoleLoi.ROLE_RAPPORTEUR)
        RoleLoi.objects.create(elu=cls.elu, loi=climat, role=RoleLoi.ROLE_AUTEUR)
        for numero, (titre, loi, position) in enumerate(
            [
                ("Article 7 sur l'âge légal", retraites, Vote.POSITION_CONTRE),
                ("Amendement sur les zones à faibles émissions", climat, Vote.POSITION_POUR),
                ("Ensemble du texte", retraites, Vote.POSITION_ABSTENTION),
            ]
        ):
            scrutin = Scrutin.objects.create(
                titre=titre, chambre="AN", date_scrutin=date(2025, 1, 10 + numero),
                identifiant_source=f"S3{numero}", loi=loi,
            )
            Vote.objects.create(elu=cls.elu, scrutin=scrutin, position=position)
        ancien = Parti.objects.create(nom="Écologistes", sigle="ECO")
        actuel = Parti.objects.create(nom="Démocrates", sigle="DEM")
        AppartenancePartis.objects.create(
            elu=cls.elu, parti=ancien, date_debut=date(2020, 1, 1), date_fin=date(2022, 1, 1)
        )
        AppartenancePartis.objects.create(elu=cls.elu, parti=actuel, date_debut=date(2022, 1, 2))

    def _lignes(self, **parametres):
        return list(self.client.get(self.url, parametres).context["lignes"])

    def test_recherche_sans_accent_sur_le_titre_de_la_loi(self):
        # « reforme » sans accent, et cherché dans la loi, pas dans le scrutin.
        votes = self._lignes(q="reforme", vue="liste")
        self.assertEqual({v.scrutin.titre for v in votes}, {"Article 7 sur l'âge légal", "Ensemble du texte"})

    def test_recherche_tous_les_mots(self):
        self.assertEqual(len(self._lignes(q="emissions zones", vue="liste")), 1)
        self.assertEqual(self._lignes(q="emissions retraites"), [])

    def test_tri_des_votes(self):
        positions = [v.position for v in self._lignes(tri="position", ordre="asc", vue="liste")]
        self.assertEqual(positions, sorted(positions))
        dates = [v.scrutin.date_scrutin for v in self._lignes(tri="date", ordre="asc", vue="liste")]
        self.assertEqual(dates, sorted(dates))

    def test_historique_en_cours_en_tete_du_plus_recent(self):
        fins = [a.date_fin for a in self._lignes(onglet="historique", tri="fin", ordre="desc")]
        self.assertEqual(fins, [None, date(2022, 1, 1)])
        fins = [a.date_fin for a in self._lignes(onglet="historique", tri="fin", ordre="asc")]
        self.assertEqual(fins, [date(2022, 1, 1), None])

    def test_recherche_dans_l_historique_par_sigle_ou_nom(self):
        self.assertEqual([a.parti.sigle for a in self._lignes(onglet="historique", q="eco")], ["ECO"])
        self.assertEqual([a.parti.sigle for a in self._lignes(onglet="historique", q="democrates")], ["DEM"])

    def test_lois_triees_par_role(self):
        roles = [r.role for r in self._lignes(onglet="lois", tri="role", ordre="asc")]
        self.assertEqual(roles, [RoleLoi.ROLE_AUTEUR, RoleLoi.ROLE_RAPPORTEUR])

    def test_en_tetes_et_recherche_conservent_le_tri(self):
        reponse = self.client.get(self.url, {"onglet": "lois", "tri": "role", "ordre": "desc", "q": "loi"})
        self.assertContains(reponse, 'aria-sort="descending"')
        self.assertContains(reponse, '<input type="hidden" name="tri" value="role">')
        self.assertContains(reponse, '<input type="hidden" name="onglet" value="lois">')
        self.assertContains(reponse, "2 lois pour « loi », triées par rôle, ordre décroissant.")

    def test_aucun_resultat(self):
        self.assertContains(self.client.get(self.url, {"q": "introuvable"}), "Aucun résultat pour « introuvable ».")

    def test_focus_laisse_au_champ_ou_a_l_en_tete(self):
        # Requête déclenchée par un élément identifié : htmx lui rend le focus.
        reponse = self.client.get(
            self.url, {"q": "loi"}, HTTP_HX_REQUEST="true", HTTP_HX_TRIGGER="fiche-elu-recherche"
        )
        self.assertNotContains(reponse, "autofocus")


class FiltrePositionFicheEluTests(TestCase):
    """Barre et légende des votes : largeurs valides et filtre par position."""

    @classmethod
    def setUpTestData(cls):
        cls.elu = _elu("PA35")
        cls.url = reverse("site:elu-detail", args=[cls.elu.slug])
        scrutins = Scrutin.objects.bulk_create(
            Scrutin(
                titre=f"Scrutin {i}", chambre="AN", date_scrutin=date(2025, 1, 15),
                identifiant_source=f"S35-{i}", slug=f"s35-{i}",
            )
            for i in range(5)
        )
        Vote.objects.bulk_create(
            Vote(
                elu=cls.elu, scrutin=scrutin,
                position=Vote.POSITION_POUR if i < 3 else Vote.POSITION_ABSTENTION,
            )
            for i, scrutin in enumerate(scrutins)
        )

    def test_largeur_sans_separateur_de_milliers(self):
        # « flex-grow: 1 001 » est invalide : le segment disparaîtrait.
        # Gabarit seul : un millier de votes en base fausserait le plan
        # PostgreSQL vérifié par test_recherche.
        html = render_to_string(
            "site/elu_detail.html",
            {
                "elu": {"chambre": "AN"},
                "stats_votes": {"total": 1001},
                "repartition": [{"cle": "pour", "libelle": "Pour", "nombre": 1001, "url": "#"}],
            },
        )
        self.assertIn('style="flex-grow: 1001"', html)

    def test_filtre(self):
        reponse = self.client.get(self.url, {"position": "ABSTENTION"})
        self.assertEqual({d["vote_seul"].position for d in reponse.context["lignes"]}, {"ABSTENTION"})
        reponse_liste = self.client.get(self.url, {"position": "ABSTENTION", "vue": "liste"})
        self.assertEqual({v.position for v in reponse_liste.context["lignes"]}, {"ABSTENTION"})
        self.assertContains(reponse, "2 votes « Abstention », triés par date, ordre décroissant, regroupés par loi.")
        self.assertContains(reponse, "Retirer le filtre")
        self.assertContains(reponse, 'class="badge-position badge-position-abstention"')
        # La répartition reste celle de tous les votes, position choisie marquée.
        self.assertEqual(reponse.context["stats_votes"]["total"], 5)
        self.assertContains(reponse, 'aria-current="true"><span class="repere', count=1)

    def test_filtre_combine_a_la_recherche_et_au_tri(self):
        reponse = self.client.get(
            self.url, {"position": "POUR", "q": "2", "tri": "scrutin", "ordre": "asc"}
        )
        self.assertEqual([d["titre"] for d in reponse.context["lignes"]], ["Scrutin 2"])
        self.assertContains(reponse, '<input type="hidden" name="position" value="POUR">')
        urls = {p["cle"]: p["url"] for p in reponse.context["repartition"]}
        self.assertEqual(
            urls["abstention"],
            f"{self.url}?q=2&tri=scrutin&ordre=asc&position=ABSTENTION#fiche-elu-sections",
        )
        self.assertNotIn("position", urls["pour"])

    def test_position_inconnue_ou_autre_onglet(self):
        self.assertEqual(self.client.get(self.url, {"position": "X"}).context["position_filtree"], "")
        reponse = self.client.get(self.url, {"onglet": "lois", "q": "a", "position": "POUR"})
        self.assertEqual(reponse.context["position_filtree"], "")
        self.assertEqual(
            reponse.context["repartition"][0]["url"],
            f"{self.url}?position=POUR#fiche-elu-sections",
        )

    def test_position_sans_vote_non_cliquable(self):
        self.assertNotContains(self.client.get(self.url), "position=CONTRE")


class VotesParLoiFicheEluTests(TestCase):
    """Votes par loi : ordre, filtres, accordéon, pages et scrutins sans loi."""

    @classmethod
    def setUpTestData(cls):
        cls.elu = _elu("PA36")
        cls.url = reverse("site:elu-detail", args=[cls.elu.slug])
        cls.lois = {
            cle: Loi.objects.create(titre=f"Loi {cle}", chambre="AN", identifiant_source=f"L36{cle}")
            for cle in "AB"
        }
        # (titre, loi, jour, position) : B enjambe A, les « S » sont sans loi.
        for titre, loi, jour, position in [
            ("B1", "B", 1, "POUR"),
            ("S1", None, 2, "POUR"),
            ("A1", "A", 3, "CONTRE"),
            ("A2", "A", 4, "POUR"),
            ("B2", "B", 5, "CONTRE"),
            ("S2", None, 6, "POUR"),
            ("S3", None, 7, "CONTRE"),
        ]:
            scrutin = Scrutin.objects.create(
                titre=titre, chambre="AN", date_scrutin=date(2025, 1, jour),
                identifiant_source=f"S36{titre}", loi=cls.lois.get(loi),
            )
            Vote.objects.create(elu=cls.elu, scrutin=scrutin, position=position)

    def _dossiers(self, **parametres):
        return self.client.get(self.url, parametres).context["lignes"]

    def _resume(self, **parametres):
        return [
            (d["titre"], [v.scrutin.titre for v in d["votes"]]) for d in self._dossiers(**parametres)
        ]

    def test_lois_de_la_plus_recente_et_scrutins_sans_loi_a_leur_date(self):
        self.assertEqual(
            self._resume(),
            [("S3", []), ("S2", []), ("Loi B", ["B2", "B1"]), ("Loi A", ["A2", "A1"]), ("S1", [])],
        )

    def test_date_croissante(self):
        self.assertEqual(
            self._resume(tri="date", ordre="asc"),
            [("Loi B", ["B1", "B2"]), ("S1", []), ("Loi A", ["A1", "A2"]), ("S2", []), ("S3", [])],
        )

    def test_tri_par_titre_et_par_position_sans_objet(self):
        titres = [titre for titre, _votes in self._resume(tri="scrutin", ordre="asc")]
        self.assertEqual(titres, ["Loi A", "Loi B", "S1", "S2", "S3"])
        self.assertContains(
            self.client.get(self.url, {"tri": "scrutin", "ordre": "asc"}),
            "7 votes, triés par titre, ordre croissant, regroupés par loi.",
        )
        self.assertEqual(self._resume(tri="position", ordre="asc"), self._resume())

    def test_filtre_avant_regroupement(self):
        # Sans B2, la loi B n'est plus datée que de B1 et passe après A.
        dossiers = self._dossiers(position="POUR", q="loi")
        self.assertEqual([d["titre"] for d in dossiers], ["Loi A", "Loi B"])
        self.assertEqual([d["nombre"] for d in dossiers], [1, 1])

    def test_repartition_et_accordeon(self):
        loi_b = self._dossiers()[2]
        self.assertEqual(
            [(p["cle"], p["nombre"]) for p in loi_b["positions"]], [("pour", 1), ("contre", 1)]
        )
        reponse = self.client.get(self.url)
        self.assertContains(reponse, "Voir les 2 scrutins", count=2)
        self.assertContains(reponse, "scrutin sans loi rattachée", count=3)
        self.assertNotContains(reponse, "<details open")
        self.assertContains(self.client.get(self.url, {"q": "loi"}), "<details open", count=2)

    def test_vote_sur_l_ensemble_le_plus_recent(self):
        for jour, position in [(1, "CONTRE"), (2, "POUR")]:
            scrutin = Scrutin.objects.create(
                titre="L'ensemble du texte", chambre="AN", date_scrutin=date(2025, 3, jour),
                identifiant_source=f"S36E{jour}", loi=self.lois["A"],
            )
            Vote.objects.create(elu=self.elu, scrutin=scrutin, position=position)
        dossier = self._dossiers()[0]
        self.assertEqual(dossier["vote_ensemble"].position, "POUR")
        self.assertContains(self.client.get(self.url), "Vote sur l'ensemble", count=1)

    def test_votes_d_un_autre_elu_exclus(self):
        Vote.objects.create(
            elu=_elu("PA37"), scrutin=Scrutin.objects.get(titre="B2"), position="ABSENT"
        )
        self.assertEqual(self._dossiers()[2]["nombre"], 2)

    def test_dossier_long_renvoie_a_la_liste_de_la_loi(self):
        with patch("apps.site.views.dossiers_votes.VOTES_PAR_DOSSIER", 1):
            reponse = self.client.get(self.url)
        self.assertEqual([len(d["votes"]) for d in reponse.context["lignes"]], [0, 0, 1, 1, 0])
        self.assertContains(reponse, "?vue=liste&amp;loi=loi-a")
        liste = self.client.get(self.url, {"vue": "liste", "loi": "loi-a"})
        self.assertEqual([v.scrutin.titre for v in liste.context["lignes"]], ["A2", "A1"])
        self.assertContains(liste, '<input type="hidden" name="loi" value="loi-a">')
        self.assertContains(liste, "Voir toutes les lois")
        # Loi inconnue, ou vue par loi : pas de filtre.
        self.assertEqual(len(self._dossiers(vue="liste", loi="x")), 7)
        self.assertEqual(len(self._dossiers(loi="loi-a")), 5)

    def test_pagination_par_dossier(self):
        with patch("apps.site.views.dossiers_votes.DOSSIERS_PAR_PAGE", 2):
            pages = [self._resume(page=n) for n in (1, 2, 3)]
        self.assertEqual([len(p) for p in pages], [2, 2, 1])
        self.assertEqual(
            [titre for p in pages for titre, _votes in p], ["S3", "S2", "Loi B", "Loi A", "S1"]
        )

    def test_vue_liste_conservee(self):
        reponse = self.client.get(self.url, {"vue": "liste", "tri": "scrutin", "ordre": "asc"})
        self.assertEqual(
            [v.scrutin.titre for v in reponse.context["lignes"]],
            ["A1", "A2", "B1", "B2", "S1", "S2", "S3"],
        )
        self.assertNotContains(reponse, "dossier-votes")
        self.assertContains(reponse, '<input type="hidden" name="vue" value="liste">')
        self.assertIn("vue=liste", reponse.context["repartition"][0]["url"])

    def test_vue_inconnue_ou_autre_onglet(self):
        self.assertContains(self.client.get(self.url, {"vue": "x"}), '<li class="dossier-votes">')
        autre = self.client.get(self.url, {"onglet": "lois", "vue": "liste"})
        self.assertNotContains(autre, 'name="vue"')
        self.assertNotContains(autre, "vue-votes")

    def test_nombre_de_requetes_independant_des_lois(self):
        self.client.get(self.url)
        with CaptureQueriesContext(connection) as avant:
            self.client.get(self.url)
        for i in range(5):
            loi = Loi.objects.create(titre=f"Loi n{i}", chambre="AN", identifiant_source=f"L36n{i}")
            scrutin = Scrutin.objects.create(
                titre=f"N{i}", chambre="AN", date_scrutin=date(2025, 2, 1),
                identifiant_source=f"S36n{i}", loi=loi,
            )
            Vote.objects.create(elu=self.elu, scrutin=scrutin, position="POUR")
        with CaptureQueriesContext(connection) as apres:
            self.client.get(self.url)
        self.assertEqual(len(apres), len(avant))


class CirconscriptionTests(SimpleTestCase):
    def test_ordinal(self):
        self.assertEqual(
            circonscription("Ariège (2e circonscription)"),
            "Ariège (2<sup>e</sup> circonscription)",
        )
        self.assertEqual(
            circonscription("Ain (1e circonscription)"), "Ain (1<sup>re</sup> circonscription)"
        )

    def test_autres_libelles_inchanges_et_echappes(self):
        self.assertEqual(circonscription("Ille-et-Vilaine"), "Ille-et-Vilaine")
        self.assertEqual(circonscription(""), "")
        self.assertIn("&lt;b&gt;", circonscription("<b> (2e circonscription)"))


class ScrutinAbstentionAbsenceTests(TestCase):
    def test_segments_distincts(self):
        scrutin = Scrutin.objects.create(
            titre="Scrutin", chambre="AN", date_scrutin=date(2025, 1, 15), identifiant_source="S36"
        )
        for i, position in enumerate(["POUR", "ABSTENTION", "ABSENT", "ABSENT"]):
            Vote.objects.create(elu=_elu(f"PA36{i}"), scrutin=scrutin, position=position)
        reponse = self.client.get(reverse("site:scrutin-detail", args=[scrutin.slug]))
        compteur = dict(reponse.context["votes_par_parti"])[None]
        self.assertEqual(
            (compteur["pour"], compteur["contre"], compteur["abstention"], compteur["absent"], compteur["total"]),
            (1, 0, 1, 2, 4),
        )
        self.assertContains(reponse, 'title="Absent : 2"')
        self.assertContains(reponse, '<a class="lien-evitement" href="#contenu">')
        self.assertContains(reponse, '<main id="contenu" tabindex="-1">')


class ScrutinVotesListeTests(TestCase):
    """Filtre par parti (et sans parti), tri et pagination des votes d'un scrutin."""

    @classmethod
    def setUpTestData(cls):
        cls.scrutin = Scrutin.objects.create(
            titre="Scrutin liste", chambre="AN", date_scrutin=date(2025, 1, 15), identifiant_source="S40"
        )
        cls.parti = Parti.objects.create(nom="Parti des essais", sigle="PE")
        for i in range(24):
            elu = _elu(f"PA40{i:02d}")
            if i < 3:
                AppartenancePartis.objects.create(elu=elu, parti=cls.parti, date_debut=date(2024, 7, 1))
            Vote.objects.create(elu=elu, scrutin=cls.scrutin, position="CONTRE" if i % 2 else "POUR")

    def _get(self, entetes=None, **parametres):
        url = reverse("site:scrutin-detail", args=[self.scrutin.slug])
        return self.client.get(url, parametres, headers=entetes or {})

    def test_filtre_par_parti_et_sans_parti(self):
        reponse = self._get(parti=self.parti.slug)
        self.assertEqual(len(reponse.context["votes_filtres"]), 3)
        self.assertContains(reponse, "aria-current=\"true\">PE<")
        self.assertEqual(len(self._get(parti="aucun").context["votes_filtres"]), 21)

    def test_tri_par_position_puis_par_nom(self):
        votes = self._get(tri="position", par_page=50).context["votes_filtres"]
        self.assertEqual([v.position for v in votes[:12]], ["POUR"] * 12)
        self.assertEqual(votes[0].elu.identifiant_source, "PA4000")
        votes = self._get(tri="elu", ordre="desc", par_page=50).context["votes_filtres"]
        self.assertEqual(votes[0].elu.identifiant_source, "PA4023")

    def test_tri_du_tableau_par_parti(self):
        # Un parti sans vote, dernier par ordre alphabétique des sigles.
        gauche = Parti.objects.create(nom="Gauche des essais", sigle="ZG", position_politique=-50)
        AppartenancePartis.objects.create(elu=_elu("PA4099"), parti=gauche, date_debut=date(2024, 7, 1))
        # Par défaut, ordre alphabétique des sigles, « Non rattaché » en dernier.
        reponse = self._get()
        self.assertEqual([p for p, _ in reponse.context["votes_par_parti"]], [self.parti, gauche, None])
        reponse = self._get(tri_partis="pour", ordre_partis="desc", tri="position")
        self.assertEqual([p for p, _ in reponse.context["votes_par_parti"]], [None, self.parti, gauche])
        # Le tri des votes est indépendant.
        self.assertEqual(reponse.context["votes_filtres"][0].position, "POUR")
        self.assertContains(reponse, 'id="tri-partis-pour"')

    def test_hemicycle_sieges_votants_absents_et_vides(self):
        # Membre du groupe sans vote recensé : l'AN ne nomme pas les absents.
        absent = _elu("PA4098")
        AppartenancePartis.objects.create(elu=absent, parti=self.parti, date_debut=date(2024, 7, 1))
        Vote.objects.filter(elu__identifiant_source="PA4000").update(siege=26)
        reponse = self._get()
        sieges = reponse.context["hemicycle"]["sieges"]
        # Tous les sièges de l'Assemblée, vides compris.
        self.assertEqual(len(sieges), 577)
        self.assertContains(reponse, "<circle ", count=577)
        # Le groupe d'abord (de gauche à droite), ses votes puis son absent ;
        # ensuite « Non rattaché », puis les sièges vides.
        self.assertEqual([s["parti"] for s in sieges[:4]], [self.parti] * 4)
        self.assertEqual(sieges[3]["elu"], absent)
        self.assertEqual(sieges[3]["cle"], "vide")
        self.assertIsNone(sieges[24]["parti"])
        self.assertIsNone(sieges[-1]["elu"])
        self.assertEqual(reponse.context["sans_vote"], 577 - 24)
        # Données de l'info-bulle : nom, parti, vote, numéro de siège.
        self.assertContains(reponse, 'data-nom="Prénom NomPA4000" data-parti="PE — Parti des essais" data-vote="Pour" data-siege="26"')
        self.assertContains(reponse, 'data-nom="Prénom NomPA4098" data-parti="PE — Parti des essais" data-vote="Pas de vote enregistré"')
        # Pas recalculé pour les requêtes htmx, qui ne le réaffichent pas.
        self.assertNotIn("hemicycle", self._get({"HX-Request": "true"}).context)

    def test_vote_par_delegation_signale_et_filtrable(self):
        Vote.objects.filter(elu__identifiant_source="PA4001").update(par_delegation=True)
        reponse = self._get()
        self.assertEqual(reponse.context["delegations"], 1)
        self.assertContains(reponse, '<span class="mention-delegation">par délégation</span>', count=1)
        self.assertContains(reponse, 'class="siege-contre siege-delegation"', count=1)
        self.assertContains(reponse, 'id="delegation-filter"')
        votes = self._get(delegation="1").context["votes_filtres"]
        self.assertEqual([v.elu.identifiant_source for v in votes], ["PA4001"])

    def test_sans_delegation_ni_filtre_ni_mention(self):
        reponse = self._get()
        self.assertNotContains(reponse, 'id="delegation-filter"')
        self.assertNotContains(reponse, "siege-delegation")

    def test_pagination_et_fragment_htmx(self):
        reponse = self._get({"HX-Request": "true"}, par_page=20, page=2)
        self.assertEqual(len(reponse.context["votes_filtres"]), 4)
        self.assertEqual(reponse.context["annonce"], "24 votes, page 2 sur 2")
        self.assertTemplateUsed(reponse, "site/_scrutin_votes_fragment.html")
        self.assertNotContains(reponse, "<h1>")


class MandatsGroupesCollaborateursTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.elu = _elu("PA50")
        cls.url = reverse("site:elu-detail", args=[cls.elu.slug])
        cls.url_collaborateurs = reverse("site:elu-collaborateurs", args=[cls.elu.slug])
        for echelon, lieu, fonction in [
            ("EPCI", {"epci_nom": "Rennes Métropole"}, ""),
            ("COMMUNE", {"commune_nom": "Rennes"}, "Maire"),
        ]:
            EluTerritorial.objects.create(
                echelon=echelon, nom="N", prenom="P", fonction=fonction, elu=cls.elu,
                date_debut_mandat=date(2026, 3, 22), derniere_vue_le=date(2026, 11, 2),
                identifiant_source=f"rne-{echelon}", **lieu,
            )
        for uid, type_groupe, libelle, qualite in [
            ("PO1", "GA", "France-Albanie", "Membre"),
            ("PO2", "GA", "France-Zambie", "Présidente"),
            ("PO3", "GE", "Vie associative", "Membre"),
        ]:
            groupe = GroupeParlementaire.objects.create(
                identifiant_source=uid, type=type_groupe, libelle=libelle
            )
            MembreGroupe.objects.create(elu=cls.elu, groupe=groupe, qualite=qualite)
        Collaborateur.objects.create(elu=cls.elu, civilite="Mme", prenom="Camille", nom="Fictif")

    def test_mandats_locaux(self):
        reponse = self.client.get(self.url)
        self.assertEqual([m.echelon for m in reponse.context["mandats_locaux"]], ["COMMUNE", "EPCI"])
        self.assertContains(reponse, "<dt>Mandats locaux</dt>")
        self.assertContains(reponse, "Maire, Rennes</a>")
        self.assertContains(reponse, "Membre du conseil communautaire, Rennes Métropole</a>")
        self.assertContains(reponse, "import du 2 novembre 2026")

    def test_lien_depuis_la_fiche_territoriale(self):
        mandat = self.elu.mandats_locaux.first()
        reponse = self.client.get(reverse("site:elu-territorial-detail", args=[mandat.slug]))
        self.assertContains(reponse, f'href="{self.url}"')

    def test_rattachement_absent_de_l_api(self):
        resultats = self.client.get("/api/elus-territoriaux/").json()["results"]
        self.assertTrue(resultats)
        self.assertNotIn("elu", resultats[0])

    def test_groupes_responsabilites_d_abord(self):
        reponse = self.client.get(self.url)
        self.assertEqual(
            [(libelle, [m.groupe.libelle for m in membres]) for libelle, membres in reponse.context["groupes"]],
            [("Groupe d'études", ["Vie associative"]), ("Groupes d'amitié", ["France-Zambie", "France-Albanie"])],
        )
        self.assertContains(reponse, "(présidente)")
        self.assertContains(reponse, "dyn/org/PO2")

    def test_collaborateurs_hors_de_la_fiche_et_de_l_api(self):
        self.assertNotContains(self.client.get(self.url), "Fictif")
        self.assertContains(self.client.get(self.url), self.url_collaborateurs)
        self.assertNotContains(self.client.get("/api/elus/"), "Fictif")
        self.assertNotContains(self.client.get("/sitemap.xml"), "collaborateurs")

    def test_page_des_collaborateurs_non_indexee(self):
        for entetes in ({}, {"HTTP_HX_REQUEST": "true"}):
            reponse = self.client.get(self.url_collaborateurs, **entetes)
            self.assertContains(reponse, "Mme Camille Fictif")
            self.assertIn("noindex", reponse["X-Robots-Tag"])
            self.assertIn("HX-Request", reponse["Vary"])
        self.assertNotContains(reponse, "<html")

    def test_sans_collaborateur_ou_ancien_depute(self):
        autre = _elu("PA51")
        self.assertEqual(
            self.client.get(reverse("site:elu-collaborateurs", args=[autre.slug])).status_code, 404
        )
        Elu.objects.filter(pk=self.elu.pk).update(mandat_en_cours=False)
        self.assertEqual(self.client.get(self.url_collaborateurs).status_code, 404)
        self.assertNotContains(self.client.get(self.url), self.url_collaborateurs)


class EchiquierAccueilTests(SimpleTestCase):
    def test_segment_hors_clavier_et_lien_equivalent(self):
        contexte = {"parti": Parti(nom="Parti", sigle="PA", slug="parti", couleur="#123456")}
        contexte["parti"].effectif_actuel = 1200
        segment = render_to_string("site/_spectre_segment.html", contexte)
        self.assertIn("flex-grow: 1200;", segment)
        self.assertIn('tabindex="-1"', segment)
        self.assertIn(
            f'href="{reverse("site:parti-detail", args=["parti"])}"',
            render_to_string("site/_spectre_parti.html", contexte),
        )


class AgeEtCreditTests(SimpleTestCase):
    def test_age_revolu(self):
        self.assertEqual(age_en_annees(date(1980, 12, 10), date(2026, 11, 20)), 45)
        self.assertEqual(age_en_annees(date(1980, 12, 10), date(2026, 12, 10)), 46)
        self.assertIsNone(age_en_annees(None, date(2026, 11, 20)))

    def test_credit_selon_l_origine(self):
        self.assertEqual(
            credit_photo("https://www.assemblee-nationale.fr/dyn/static/tribun/17/photos/carre/1.jpg"),
            "Assemblée nationale",
        )
        self.assertEqual(
            credit_photo("https://www.europarl.europa.eu/mepphoto/1.jpg"),
            "© Union européenne – Source : Parlement européen",
        )
        self.assertEqual(credit_photo(""), "")


class BiographieEtPhotoFicheEluTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.elu = _elu(
            "PA40",
            date_naissance=date(1980, 12, 10),
            lieu_naissance="Ajaccio (Corse-du-Sud)",
            profession="Avocat",
            email="prenom.nom@assemblee-nationale.fr",
            url_hatvp="https://www.hatvp.fr/pages_nominatives/nom-prenom",
            url_wikipedia="https://fr.wikipedia.org/wiki/Prénom_Nom",
            url_photo_source="https://www.assemblee-nationale.fr/dyn/static/tribun/17/photos/carre/40.jpg",
        )
        commission = Commission.objects.create(
            identifiant_source="PO59046",
            chambre="AN",
            libelle="Commission de la défense nationale et des forces armées",
            libelle_abrege="Défense",
        )
        MembreCommission.objects.create(elu=cls.elu, commission=commission, qualite="Vice-présidente")
        cls.url = reverse("site:elu-detail", args=[cls.elu.slug])
        cls.url_photo = reverse("site:elu-photo", args=[cls.elu.slug])

    def test_faits_de_la_carte(self):
        reponse = self.client.get(self.url)
        self.assertContains(reponse, "<dt>Naissance</dt>")
        self.assertContains(reponse, "&nbsp;ans), à Ajaccio (Corse-du-Sud)</dd>")
        # Libellé abrégé de la commission, qualité en minuscules.
        self.assertContains(reponse, '<dd><a href="https://www.assemblee-nationale.fr/dyn/org/PO59046"')
        self.assertContains(reponse, "</a> (vice-présidente)</dd>")
        self.assertContains(reponse, 'href="mailto:prenom.nom@assemblee-nationale.fr"')

    def test_liens_en_pastilles(self):
        reponse = self.client.get(self.url)
        self.assertContains(reponse, 'href="https://www.hatvp.fr/pages_nominatives/nom-prenom"')
        self.assertContains(reponse, 'href="https://fr.wikipedia.org/wiki/Prénom_Nom"')
        self.assertContains(reponse, 'href="https://www.assemblee-nationale.fr/dyn/deputes/PA40"')
        self.assertContains(reponse, "Fiche AN officielle")

    def test_sans_biographie_ni_liens(self):
        sans = _elu("PA41", chambre="SENAT")
        reponse = self.client.get(reverse("site:elu-detail", args=[sans.slug]))
        self.assertNotContains(reponse, "<dt>Naissance</dt>")
        self.assertNotContains(reponse, 'class="fiche-identite-liens"')

    def test_chiffres_au_dessus_des_onglets(self):
        contenu = self.client.get(self.url).content.decode()
        self.assertLess(contenu.index('id="chiffres-elu-titre"'), contenu.index('class="onglets"'))
        self.assertNotIn("<aside>", contenu)

    def test_photo_seulement_si_copiee(self):
        self.assertNotContains(self.client.get(self.url), self.url_photo)
        self.assertEqual(self.client.get(self.url_photo).status_code, 404)
        PhotoElu.objects.create(
            elu=self.elu, contenu=b"jpeg", type_mime="image/jpeg",
            url_source=self.elu.url_photo_source, empreinte="abc",
        )
        reponse = self.client.get(self.url)
        self.assertContains(reponse, f'<img src="{self.url_photo}"')
        # Crédit lié au fichier d'origine (exigence de la source).
        self.assertContains(
            reponse, f'Photo : <a href="{self.elu.url_photo_source}" rel="noopener">Assemblée nationale</a>'
        )

    def test_photo_servie_avec_etag(self):
        PhotoElu.objects.create(
            elu=self.elu, contenu=b"jpeg", type_mime="image/jpeg",
            url_source=self.elu.url_photo_source, empreinte="abc",
        )
        reponse = self.client.get(self.url_photo)
        self.assertEqual((reponse.status_code, reponse.content), (200, b"jpeg"))
        self.assertEqual((reponse["Content-Type"], reponse["ETag"]), ("image/jpeg", '"abc"'))
        revalidation = self.client.get(self.url_photo, HTTP_IF_NONE_MATCH='"abc"')
        self.assertEqual((revalidation.status_code, revalidation.content), (304, b""))


class DisposerSiegesTests(SimpleTestCase):
    def test_tous_les_sieges_places_sans_chevauchement(self):
        for nombre in (1, 2, 5, 81, 348, 577):
            with self.subTest(nombre=nombre):
                positions, rayon = disposer_sieges(nombre)
                self.assertEqual(len(positions), nombre)
                for x, y in positions:
                    self.assertLessEqual(math.hypot(x, y), 1 + 1e-9)
                    self.assertLessEqual(y, 1e-9)
                distance_min = min(
                    (math.dist(a, b) for i, a in enumerate(positions) for b in positions[i + 1:]),
                    default=1,
                )
                self.assertGreaterEqual(distance_min, 2 * rayon)

    def test_de_gauche_a_droite(self):
        positions, _ = disposer_sieges(30)
        self.assertLess(positions[0][0], positions[-1][0])
        self.assertEqual(disposer_sieges(0), ([], 0))

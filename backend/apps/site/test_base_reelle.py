"""
Tests contre une vraie base PostGIS (`TestCase`), là où une simulation de
l'ORM ne verrait rien : sémantique SQL des NULL, sous-requêtes, agrégats.

Ils exigent une base où l'on peut créer la base de test : lancés par
scripts/verifier.sh (PostGIS jetable) ou par la CI, jamais contre la base de
production, dont le rôle `qvq` n'a pas CREATEDB.
"""
from datetime import date, timedelta

from django.test import RequestFactory, TestCase
from django.utils import timezone

from apps.elus.models import Elu
from apps.partis.models import AppartenancePartis, LogoParti, Parti
from apps.scrutins.models import EtapeLoi, Loi, Scrutin
from apps.site.views.accord_groupe import accord_groupe
from apps.site.views.echiquier import spectre_chambre
from apps.site.views.lois import LoiListView, annoter_activite_lois
from apps.votes.models import Vote


def _lois_listees(**parametres):
    vue = LoiListView()
    vue.setup(RequestFactory().get("/lois/", parametres))
    return list(vue.get_queryset())


class FiltreResultatLoisTests(TestCase):
    """
    Le filtre « En cours » de /lois/ porte sur une sous-requête qui vaut NULL
    pour une loi sans vote sur l'ensemble : un `exclude(... in [...])` l'aurait
    écartée en silence (NOT (NULL IN ...) est NULL en SQL).
    """

    @classmethod
    def setUpTestData(cls):
        cls.sans_vote = Loi.objects.create(
            titre="Texte sans vote sur l'ensemble", chambre="SENAT", identifiant_source="L1"
        )
        cls.adoptee = Loi.objects.create(
            titre="Texte adopté", chambre="SENAT", identifiant_source="L2"
        )
        Scrutin.objects.create(
            titre="l'ensemble du texte adopté",
            chambre="SENAT",
            date_scrutin=date(2026, 1, 10),
            identifiant_source="S1",
            loi=cls.adoptee,
            resultat=Scrutin.RESULTAT_ADOPTE,
        )

    def test_en_cours_garde_les_lois_sans_vote_sur_l_ensemble(self):
        self.assertEqual(
            _lois_listees(resultat=LoiListView.RESULTAT_EN_COURS), [self.sans_vote]
        )

    def test_adopte_ne_garde_que_le_vote_adopte(self):
        self.assertEqual(_lois_listees(resultat=Scrutin.RESULTAT_ADOPTE), [self.adoptee])


class ActiviteLoisTests(TestCase):
    """annoter_activite_lois : sous-requêtes corrélées et GREATEST sur des NULL."""

    def setUp(self):
        self.loi = Loi.objects.create(titre="Texte", chambre="AN", identifiant_source="L1")

    def _etape(self, numero, jour, libelle):
        return EtapeLoi.objects.create(
            loi=self.loi,
            identifiant_source=f"E{numero}",
            code_acte="AN1-COM",
            libelle=libelle,
            phase="1ère lecture",
            date=jour,
            ordre=numero,
        )

    def _annotee(self):
        return annoter_activite_lois(Loi.objects.filter(pk=self.loi.pk)).get()

    def test_activite_la_plus_recente_entre_etape_et_scrutin(self):
        self._etape(1, date(2026, 1, 1), "Dépôt")
        Scrutin.objects.create(
            titre="l'amendement n° 1",
            chambre="AN",
            date_scrutin=date(2026, 2, 1),
            identifiant_source="S1",
            loi=self.loi,
        )
        loi = self._annotee()
        self.assertEqual(loi.libelle_derniere_etape, "Dépôt")
        self.assertEqual(loi.date_derniere_activite, date(2026, 2, 1))

    def test_etape_a_venir_ignoree(self):
        self._etape(1, date(2026, 1, 1), "Dépôt")
        self._etape(2, timezone.localdate() + timedelta(days=30), "Réunion à venir")
        loi = self._annotee()
        self.assertEqual(loi.libelle_derniere_etape, "Dépôt")
        self.assertEqual(loi.date_derniere_activite, date(2026, 1, 1))

    def test_sans_etape_ni_scrutin(self):
        self.assertIsNone(self._annotee().date_derniere_activite)


class EchiquierAccueilTests(TestCase):
    """
    Effectif actuel par parti et par chambre : un `Count` sur une jointure
    compterait deux fois un élu qui a deux appartenances au même parti.
    """

    @classmethod
    def setUpTestData(cls):
        cls.parti = Parti.objects.create(nom="Parti A", sigle="PA", position_politique=-10)
        for numero, (chambre, en_mandat) in enumerate(
            [("AN", True), ("AN", True), ("AN", False), ("SENAT", True)]
        ):
            elu = Elu.objects.create(
                nom=f"Nom{numero}",
                prenom="Prénom",
                chambre=chambre,
                identifiant_source=f"PA{numero}",
                mandat_en_cours=en_mandat,
            )
            AppartenancePartis.objects.create(elu=elu, parti=cls.parti, date_debut=date(2024, 7, 1))
            if numero == 0:
                # Ancienne appartenance close au même parti : ne doit pas
                # compter une deuxième fois.
                AppartenancePartis.objects.create(
                    elu=elu, parti=cls.parti, date_debut=date(2022, 6, 1), date_fin=date(2024, 6, 9)
                )

    def test_effectif_par_chambre_sans_double_compte(self):
        an = spectre_chambre(("AN", "Assemblée nationale"))
        senat = spectre_chambre(("SENAT", "Sénat"))
        self.assertEqual([p.effectif_actuel for p in an["partis"]], [2])
        self.assertEqual([p.effectif_actuel for p in senat["partis"]], [1])


class AccordGroupeTests(TestCase):
    """
    accord_groupe : majorité du groupe au jour du scrutin (fenêtres de dates
    sur une jointure), égalités écartées par rang, absences non comptées.
    """

    @classmethod
    def setUpTestData(cls):
        groupe = Parti.objects.create(nom="Groupe", sigle="G", position_politique=0)
        autre = Parti.objects.create(nom="Autre", sigle="X", position_politique=10)
        elus = {}
        for nom, parti in [("A", groupe), ("B", groupe), ("C", groupe), ("D", groupe), ("E", autre)]:
            elus[nom] = Elu.objects.create(nom=nom, prenom="P", chambre="AN", identifiant_source=f"PA{nom}")
            AppartenancePartis.objects.create(elu=elus[nom], parti=parti, date_debut=date(2024, 7, 1))
        P, C, ABS = Vote.POSITION_POUR, Vote.POSITION_CONTRE, Vote.POSITION_ABSENT
        scrutins = {
            # Majorité POUR (2 contre 1, E hors groupe) : accord.
            1: {"A": P, "B": P, "C": P, "D": C, "E": C},
            # Majorité POUR : désaccord.
            2: {"A": C, "B": P, "C": P},
            # Égalité dans le groupe : pas de majorité, écarté.
            3: {"A": P, "B": P, "C": C},
            # Élu absent : écarté.
            4: {"A": ABS, "B": P, "C": P},
        }
        for numero, positions in scrutins.items():
            scrutin = Scrutin.objects.create(
                titre=f"S{numero}", chambre="AN", date_scrutin=date(2025, 1, numero),
                identifiant_source=f"S{numero}",
            )
            for nom, position in positions.items():
                Vote.objects.create(elu=elus[nom], scrutin=scrutin, position=position)
        cls.elu = elus["A"]

    def test_accords_sur_scrutins_comparables(self):
        self.assertEqual(accord_groupe(self.elu), (1, 2))


class ListeElusTests(TestCase):
    """/elus/ : tri sans accent ni casse (expressions SQL), recherche par territoire, pied de liste."""

    @classmethod
    def setUpTestData(cls):
        for nom, departement in [("Éblé", "Seine-et-Marne"), ("de Rugy", "Loire-Atlantique"), ("Zola", "Hérault")]:
            Elu.objects.create(
                nom=nom, prenom="P", chambre="AN", identifiant_source=f"PA{nom}",
                mandat_en_cours=True, departement_nom=departement,
            )

    def _noms(self, **parametres):
        reponse = self.client.get("/elus/", parametres)
        self.assertEqual(reponse.status_code, 200)
        return [elu.nom for elu in reponse.context["elus"]]

    def test_tri_alphabetique_sans_accent_ni_casse(self):
        self.assertEqual(self._noms(), ["de Rugy", "Éblé", "Zola"])
        self.assertEqual(self._noms(tri="nom", ordre="desc"), ["Zola", "Éblé", "de Rugy"])

    def test_recherche_par_departement(self):
        self.assertEqual(self._noms(q="herault"), ["Zola"])

    def test_pagination_numerotee_garde_les_parametres(self):
        reponse = self.client.get("/elus/", {"par_page": "20", "tri": "nom", "ordre": "desc"})
        self.assertFalse(reponse.context["is_paginated"])
        Elu.objects.bulk_create(
            Elu(nom=f"N{i:02}", prenom="P", chambre="AN", identifiant_source=f"PB{i}", slug=f"n{i}", mandat_en_cours=True)
            for i in range(20)
        )
        reponse = self.client.get("/elus/", {"par_page": "20", "tri": "nom", "ordre": "desc"})
        self.assertContains(reponse, 'href="?par_page=20&amp;tri=nom&amp;ordre=desc&amp;page=2"')
        self.assertContains(reponse, '<span aria-current="page"><span class="visuellement-masque">Page </span>1</span>')

    def test_requete_htmx_met_a_jour_titre_et_annonce(self):
        reponse = self.client.get("/elus/", {"q": "zola"}, HTTP_HX_REQUEST="true", HTTP_HX_TRIGGER="elu-filtres")
        self.assertContains(reponse, "<title>Élus — recherche « zola » — Qui Vote Quoi</title>")
        self.assertContains(reponse, 'role="status" data-hx-swap-oob="true">1 élu</p>')
        self.assertNotContains(reponse, "autofocus")

    def test_en_tetes_triables_et_taille_de_page_en_pied(self):
        reponse = self.client.get("/elus/", {"tri": "territoire", "q": "e"})
        # Mêmes en-têtes que la fiche élu (_entetes_triables.html).
        self.assertContains(reponse, '<th scope="col" aria-sort="ascending">')
        self.assertContains(reponse, 'id="tri-territoire" href="?tri=territoire&amp;q=e&amp;ordre=desc">Circonscription ou département<span class="tri-indicateur"')
        self.assertEqual(self._noms(tri="territoire"), ["Zola", "de Rugy", "Éblé"])
        # Le formulaire de taille de page garde recherche et tri.
        self.assertContains(reponse, '<input type="hidden" name="q" value="e">')
        self.assertContains(reponse, '<input type="hidden" name="tri" value="territoire">')


class ListePartisTests(TestCase):
    """/partis/ : onglets par chambre (EXISTS sur les appartenances), anciens partis, tri, comptes."""

    @classmethod
    def setUpTestData(cls):
        def membre(parti, chambre, en_mandat=True, date_fin=None):
            elu = Elu.objects.create(
                nom=f"N{Elu.objects.count()}", prenom="P", chambre=chambre,
                identifiant_source=f"P{Elu.objects.count()}", mandat_en_cours=en_mandat,
            )
            AppartenancePartis.objects.create(elu=elu, parti=parti, date_debut=date(2024, 7, 1), date_fin=date_fin)

        deputes = Parti.objects.create(nom="Alpha", sigle="ZA")
        senateurs = Parti.objects.create(nom="Bêta", sigle="YB")
        mixte = Parti.objects.create(nom="Gamma", sigle="XG")
        disparu = Parti.objects.create(nom="Delta", sigle="WD")
        membre(deputes, "AN")
        membre(senateurs, "SENAT")
        membre(mixte, "AN")
        membre(mixte, "SENAT")
        membre(disparu, "SENAT", en_mandat=False)
        # Élu en mandat mais sorti du parti : ne le rend pas actuel.
        membre(disparu, "AN", date_fin=date(2025, 1, 1))

    def _page(self, **parametres):
        reponse = self.client.get("/partis/", parametres)
        self.assertEqual(reponse.status_code, 200)
        return reponse

    def _sigles(self, **parametres):
        return [p.sigle for p in self._page(**parametres).context["partis"]]

    def test_onglets_par_chambre_et_anciens(self):
        self.assertEqual(self._sigles(), ["ZA", "XG"])
        self.assertEqual(self._sigles(onglet="senat"), ["YB", "XG"])
        self.assertEqual(self._sigles(onglet="ue"), [])
        self.assertEqual(self._sigles(onglet="anciens"), ["WD"])
        nombres = {o["cle"]: o["nombre"] for o in self._page().context["onglets"]}
        self.assertEqual(nombres, {"an": 2, "senat": 2, "ue": 0, "anciens": 1})

    def test_tri_par_sigle_et_ancien_filtre_chambre(self):
        self.assertEqual(self._sigles(onglet="senat", tri="sigle"), ["XG", "YB"])
        self.assertEqual(self._sigles(onglet="senat", tri="sigle", ordre="desc"), ["YB", "XG"])
        self.assertEqual(self._sigles(chambre="SENAT"), ["YB", "XG"])

    def test_anciens_partis_avec_leurs_chambres_historiques(self):
        reponse = self._page(onglet="anciens")
        self.assertContains(reponse, "<td>WD</td>", html=True)
        self.assertContains(reponse, 'class="badge-chambre badge-chambre-senat"')
        self.assertContains(reponse, '<a id="onglet-anciens" href="?onglet=anciens" aria-current="page">')


class ListeScrutinsTests(TestCase):
    """/scrutins/ : tri par colonne (date d'abord la plus récente), pied de liste, filtres reportés."""

    @classmethod
    def setUpTestData(cls):
        for numero, (titre, jour, resultat) in enumerate(
            [("Budget", 3, Scrutin.RESULTAT_REJETE), ("Agriculture", 1, Scrutin.RESULTAT_ADOPTE), ("Énergie", 2, "")]
        ):
            Scrutin.objects.create(
                titre=titre, chambre="AN", date_scrutin=date(2025, 1, jour),
                identifiant_source=f"S{numero}", resultat=resultat,
            )

    def _page(self, **parametres):
        reponse = self.client.get("/scrutins/", parametres)
        self.assertEqual(reponse.status_code, 200)
        return reponse

    def _titres(self, **parametres):
        return [s.titre for s in self._page(**parametres).context["scrutins"]]

    def test_tri_par_colonne(self):
        self.assertEqual(self._titres(), ["Budget", "Énergie", "Agriculture"])
        self.assertEqual(self._titres(tri="date", ordre="asc"), ["Agriculture", "Énergie", "Budget"])
        self.assertEqual(self._titres(tri="scrutin"), ["Agriculture", "Budget", "Énergie"])
        self.assertEqual(self._titres(tri="resultat"), ["Énergie", "Agriculture", "Budget"])

    def test_en_tetes_date_part_du_plus_recent(self):
        reponse = self._page(tri="scrutin")
        self.assertContains(reponse, 'id="tri-date" href="?tri=date&amp;ordre=desc">Date')
        self.assertContains(reponse, '<td class="tableau-scrutins-date">')

    def test_filtres_gardent_tri_et_taille_de_page(self):
        reponse = self._page(tri="scrutin", ordre="desc", par_page="20", q="e")
        self.assertContains(reponse, '<input type="hidden" name="tri" value="scrutin">')
        self.assertContains(reponse, '<input type="hidden" name="par_page" value="20">')
        self.assertContains(reponse, '<input type="hidden" name="q" value="e">')


class ListeLoisTests(TestCase):
    """/lois/ : tri sur des annotations (sous-requêtes, Count), NULL en fin de liste, statut non triable."""

    @classmethod
    def setUpTestData(cls):
        for numero, (titre, jours) in enumerate([("Budget", [3]), ("Agriculture", [1, 2]), ("Énergie", [])]):
            loi = Loi.objects.create(titre=titre, chambre="AN", identifiant_source=f"L{numero}")
            for jour in jours:
                Scrutin.objects.create(
                    titre=f"S{numero}-{jour}", chambre="AN", date_scrutin=date(2025, 1, jour),
                    identifiant_source=f"S{numero}-{jour}", loi=loi,
                )

    def _page(self, **parametres):
        reponse = self.client.get("/lois/", parametres)
        self.assertEqual(reponse.status_code, 200)
        return reponse

    def _titres(self, **parametres):
        return [loi.titre for loi in self._page(**parametres).context["lois"]]

    def test_tri_par_colonne_sans_activite_en_fin(self):
        self.assertEqual(self._titres(), ["Budget", "Agriculture", "Énergie"])
        self.assertEqual(self._titres(tri="activite", ordre="asc"), ["Agriculture", "Budget", "Énergie"])
        self.assertEqual(self._titres(tri="loi"), ["Agriculture", "Budget", "Énergie"])

    def test_statut_est_une_etiquette(self):
        reponse = self._page(tri="statut")
        self.assertEqual(reponse.context["lois"][0].titre, "Budget")
        self.assertNotContains(reponse, 'id="tri-statut"')
        # Repli sur la dernière activité, déjà triée : le lien propose l'inverse.
        self.assertContains(reponse, 'id="tri-activite" href="?tri=activite&amp;ordre=asc">Dernière activité')
        self.assertNotContains(reponse, 'id="tri-scrutins"')
        # Sans statut ni vote sur l'ensemble : en cours, en pastille.
        self.assertContains(reponse, '<span class="badge-statut badge-statut-en_cours">')


class FichePartiTests(TestCase):
    """Fiche d'un parti : présidence en tête quel que soit le tri, onglets, place dans l'hémicycle."""

    @classmethod
    def setUpTestData(cls):
        cls.parti = Parti.objects.create(nom="Groupe", sigle="GRP", position_politique=-20)
        Parti.objects.create(nom="Autre", sigle="AUT", position_politique=20)
        for nom, departement, qualite, en_mandat in [
            ("Aubry", "Nord", "Membre", True),
            ("Zidane", "Ain", "Présidente", True),
            ("Martin", "Var", "Apparenté", True),
            ("Ancien", "Cher", "Membre", False),
        ]:
            elu = Elu.objects.create(
                nom=nom, prenom="P", chambre="AN", identifiant_source=f"PA{nom}",
                mandat_en_cours=en_mandat, departement_nom=departement,
            )
            AppartenancePartis.objects.create(elu=elu, parti=cls.parti, date_debut=date(2024, 7, 1), qualite=qualite)

    def _page(self, **parametres):
        reponse = self.client.get(f"/partis/{self.parti.slug}/", parametres)
        self.assertEqual(reponse.status_code, 200)
        return reponse

    def _noms(self, **parametres):
        return [a.elu.nom for a in self._page(**parametres).context["appartenances"]]

    def test_presidence_en_tete_puis_le_tri(self):
        self.assertEqual(self._noms(), ["Zidane", "Aubry", "Martin"])
        self.assertEqual(self._noms(tri="nom", ordre="desc"), ["Zidane", "Martin", "Aubry"])
        self.assertEqual(self._noms(tri="territoire"), ["Zidane", "Aubry", "Martin"])
        self.assertContains(self._page(), 'aria-hidden="true" focusable="false"><path d="M6 1l1.5')

    def test_onglets_et_place_dans_l_hemicycle(self):
        reponse = self._page()
        self.assertEqual({o["cle"]: o["nombre"] for o in reponse.context["onglets"]}, {"actuels": 3, "anciens": 1})
        self.assertEqual(self._noms(onglet="anciens"), ["Ancien"])
        self.assertEqual([p["rang"] for p in reponse.context["positions"]], [1])
        self.assertContains(reponse, "1<sup>e</sup> groupe sur 1 en partant de la gauche")

    def test_parti_inconnu(self):
        self.assertEqual(self.client.get("/partis/inexistant/").status_code, 404)

    def test_logo_servi_avec_etag_sinon_sigle(self):
        self.assertContains(self._page(), '<div class="parti-logo-reserve" aria-hidden="true">GRP</div>')
        self.assertEqual(self.client.get(f"/partis/{self.parti.slug}/logo/").status_code, 404)
        LogoParti.objects.create(parti=self.parti, contenu=b"\x89PNG\r\n\x1a\nxx", type_mime="image/png", empreinte="abc")
        reponse = self.client.get(f"/partis/{self.parti.slug}/logo/")
        self.assertEqual((reponse.status_code, reponse["Content-Type"], reponse["X-Content-Type-Options"]),
                         (200, "image/png", "nosniff"))
        self.assertEqual(
            self.client.get(f"/partis/{self.parti.slug}/logo/", HTTP_IF_NONE_MATCH='"abc"').status_code, 304
        )
        self.assertContains(self._page(), f'src="/partis/{self.parti.slug}/logo/" alt=""')

    def test_declaration_echappee_et_page_officielle(self):
        Parti.objects.filter(pk=self.parti.pk).update(
            declaration="Nous déclarons :\n\n<script>x</script>", identifiant_an="PO845439",
        )
        reponse = self._page()
        self.assertContains(reponse, "<p>Nous déclarons :</p>")
        self.assertContains(reponse, "&lt;script&gt;x&lt;/script&gt;")
        self.assertContains(reponse, '<blockquote cite="https://www.assemblee-nationale.fr/dyn/org/PO845439">')
        self.assertContains(reponse, '<a href="https://www.assemblee-nationale.fr/dyn/org/PO845439" rel="noopener">Page officielle du groupe')

    def test_sieges_et_membres_sans_les_apparentes(self):
        reponse = self._page()
        # Zidane (présidente), Aubry (membre), Martin (apparenté) : 3 sièges, 2 membres.
        self.assertEqual((reponse.context["membres"], reponse.context["apparentes"]), (2, 1))
        self.assertContains(reponse, "<dt>Sièges à l'Assemblée nationale</dt><dd>3</dd>")
        self.assertContains(reponse, "et 1 apparenté</dd>")
        self.assertNotContains(reponse, "Page officielle du groupe")


    def test_badges_de_chambre_sans_sigle_et_onglet_vide_masque(self):
        reponse = self._page()
        self.assertEqual(reponse.context["chambres"], ["AN"])
        self.assertNotContains(reponse, "<p>GRP</p>")
        AppartenancePartis.objects.filter(elu__mandat_en_cours=False).delete()
        cles = [o["cle"] for o in self._page().context["onglets"]]
        self.assertEqual(cles, ["actuels"])
        self.assertIn("anciens", [o["cle"] for o in self._page(onglet="anciens").context["onglets"]])

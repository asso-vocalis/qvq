from django.test import SimpleTestCase

from .models import Vote
from .tasks import (
    votants_absents_par_complement,
    votes_depuis_decision_pe,
    votes_depuis_scrutin,
    votes_depuis_scrutin_senat,
)


class VotesDepuisScrutinSenatTests(SimpleTestCase):
    def test_mappe_les_codes_de_vote_et_ignore_les_elus_inconnus(self):
        # Extrait réel du JSON de votes du scrutin n°100, session 2024-2025
        # (senat.fr/scrutin-public/2024/scr2024-100.json), récupéré lors de
        # la conception du connecteur Sénat.
        votes_json = [
            {"matricule": "21071F", "vote": "c", "siege": 138},
            {"matricule": "19631V", "vote": "p", "siege": 293},
            {"matricule": "20024T", "vote": "a", "siege": 278},
            {"matricule": "05008E", "vote": "n", "siege": 90},
            # Sénateur pas encore importé (mandat antérieur au
            # renouvellement de 2023, par exemple) : doit être ignoré.
            {"matricule": "INCONNU", "vote": "p", "siege": 1},
        ]
        identifiants_elus_connus = {
            "21071F": 1,
            "19631V": 2,
            "20024T": 3,
            "05008E": 4,
        }

        resultats = votes_depuis_scrutin_senat(votes_json, identifiants_elus_connus)

        self.assertEqual(
            resultats,
            [
                ("21071F", Vote.POSITION_CONTRE, 138, None),
                ("19631V", Vote.POSITION_POUR, 293, None),
                ("20024T", Vote.POSITION_ABSTENTION, 278, None),
                ("05008E", Vote.POSITION_ABSENT, 90, None),
            ],
        )


class VotesDepuisScrutinTests(SimpleTestCase):
    def test_categorie_de_decompte_vide_est_une_chaine_pas_un_objet(self):
        # Extrait réel du scrutin n°1 de la 14e législature
        # (data.assemblee-nationale.fr, Scrutins_XIV.json.zip), récupéré lors
        # de l'extension de l'historique à cette législature : contrairement
        # aux archives 15e et suivantes, une catégorie de décompte sans aucun
        # votant y est la chaîne littérale "0" plutôt qu'un objet
        # {"votant": [...]} — faisait planter l'import
        # (AttributeError: 'str' object has no attribute 'get'). Clés "pour"/
        # "contre" ici au singulier (forme réelle sur cette législature, voir
        # le test dédié ci-dessous) : "abstentions" est la seule catégorie
        # vide de ce groupe dans l'extrait réel, elle est bien déjà au
        # pluriel (donc None ici, pas "0" — les deux formes existent selon
        # les scrutins) tandis que "nonVotants" illustre la forme "0".
        scrutin = {
            "ventilationVotes": {
                "organe": {
                    "groupes": {
                        "groupe": {
                            "organeRef": "PO656006",
                            "vote": {
                                "decompteNominatif": {
                                    "pour": {
                                        "votant": [{"acteurRef": "PA328"}]
                                    },
                                    "contre": None,
                                    "abstentions": None,
                                    "nonVotants": "0",
                                }
                            },
                        }
                    }
                }
            }
        }
        identifiants_elus_connus = {"PA328": 1}

        resultats = votes_depuis_scrutin(scrutin, identifiants_elus_connus)

        self.assertEqual(resultats, [("PA328", Vote.POSITION_POUR, None, None)])

    def test_cles_pour_contre_au_singulier_sur_la_14e(self):
        # Bug réel passé inaperçu lors du premier import en production de la
        # 14e législature (voir _CLE_DECOMPTE_ALIAS) : decompte.get("pours")
        # renvoyait silencieusement None (pas d'exception) pour la clé
        # plurielle absente, donc AUCUN vote "pour"/"contre" n'était importé
        # pour cette législature — seuls "abstentions"/"nonVotants" (déjà au
        # pluriel dans les deux formes) passaient. Extrait réel simplifié du
        # scrutin n°1 (groupe organeRef PO656002 : 267 "pour" nominatifs dans
        # la source réelle, réduit à un seul votant ici).
        scrutin = {
            "ventilationVotes": {
                "organe": {
                    "groupes": {
                        "groupe": {
                            "organeRef": "PO656002",
                            "vote": {
                                "decompteNominatif": {
                                    "pour": {"votant": [{"acteurRef": "PA1"}]},
                                    "contre": {"votant": [{"acteurRef": "PA2", "numPlace": "026", "parDelegation": "true"}]},
                                    "abstentions": None,
                                    "nonVotants": None,
                                }
                            },
                        }
                    }
                }
            }
        }
        identifiants_elus_connus = {"PA1": 1, "PA2": 2}

        resultats = votes_depuis_scrutin(scrutin, identifiants_elus_connus)

        self.assertEqual(
            resultats,
            [("PA1", Vote.POSITION_POUR, None, None), ("PA2", Vote.POSITION_CONTRE, 26, True)],
        )


class VotesDepuisDecisionPeTests(SimpleTestCase):
    def test_mappe_les_listes_de_votants_et_ignore_les_elus_hors_perimetre(self):
        # Extrait réel (simplifié) de
        # data.europarl.europa.eu/api/v2/events/MTG-PL-2025-01-20-DEC-171427 :
        # les listes contiennent des eurodéputés de tous pays, seuls les
        # identifiants français déjà importés doivent être retenus.
        decision = {
            "had_voter_favor": ["person/1", "person/2"],
            "had_voter_against": ["person/3"],
            "had_voter_abstention": ["person/4", "person/999999"],
        }
        identifiants_elus_connus = {"UE1": 10, "UE2": 11, "UE3": 12, "UE4": 13}

        resultats = votes_depuis_decision_pe(decision, identifiants_elus_connus)

        self.assertEqual(
            resultats,
            [
                ("UE1", Vote.POSITION_POUR),
                ("UE2", Vote.POSITION_POUR),
                ("UE3", Vote.POSITION_CONTRE),
                ("UE4", Vote.POSITION_ABSTENTION),
            ],
        )

    def test_aucune_liste_absente_ne_fait_pas_planter(self):
        resultats = votes_depuis_decision_pe({}, {"UE1": 10})

        self.assertEqual(resultats, [])


class VotantsAbsentsParComplementTests(SimpleTestCase):
    def test_elu_absent_des_3_listes_et_deja_en_mandat_est_compte_absent(self):
        decision = {"activity_start_date": "2025-01-20T17:17:17+01:00"}
        dates_debut_mandat_par_identifiant = {
            "UE1": "2024-07-16",
            "UE2": "2024-07-16",
        }

        resultats = votants_absents_par_complement(
            decision, dates_debut_mandat_par_identifiant, identifiants_presents={"UE1"}
        )

        self.assertEqual(resultats, ["UE2"])

    def test_elu_arrive_apres_le_scrutin_nest_jamais_compte_absent(self):
        # Remplaçant arrivé en cours de 10e mandature (ex: après démission
        # d'un titulaire précédent) : ne siégeait pas encore à la date de ce
        # scrutin, ne doit donc pas apparaître comme absent.
        decision = {"activity_start_date": "2025-01-20T17:17:17+01:00"}
        dates_debut_mandat_par_identifiant = {"UE2": "2025-06-01"}

        resultats = votants_absents_par_complement(
            decision, dates_debut_mandat_par_identifiant, identifiants_presents=set()
        )

        self.assertEqual(resultats, [])

    def test_elu_present_dans_une_des_3_listes_nest_pas_compte_absent(self):
        decision = {"activity_start_date": "2025-01-20T17:17:17+01:00"}
        dates_debut_mandat_par_identifiant = {"UE1": "2024-07-16"}

        resultats = votants_absents_par_complement(
            decision, dates_debut_mandat_par_identifiant, identifiants_presents={"UE1"}
        )

        self.assertEqual(resultats, [])

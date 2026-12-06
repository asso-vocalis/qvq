"""Page d'accueil : chiffres clés, actualité des lois, échiquier des partis."""
from django.db.models import Count
from django.views.generic import TemplateView

from apps.circonscriptions.models import PaysFrancaisEtranger
from apps.elus.models import CHAMBRE_CHOICES, Elu
from apps.elus_territoriaux.models import EluTerritorial
from apps.partis.models import Parti
from apps.scrutins.models import Loi
from apps.votes.models import Vote
from config.cache import memoiser
from integrations import senat as sn

from .carte import NIVEAUX_CARTE, NIVEAUX_PUCES_CARTE, NIVEAU_CARTE_DEFAUT
from .echiquier import spectre_chambre
from .lois import annoter_activite_lois


def _chiffres_accueil():
    return {
        "nombre_elus_nationaux": Elu.objects.exclude(chambre="UE").count(),
        "nombre_elus_europeens": Elu.objects.filter(chambre="UE").count(),
        "nombre_elus_territoriaux": EluTerritorial.objects.count(),
        "nombre_partis": Parti.objects.count(),
        "nombre_lois": Loi.objects.count(),
        "nombre_votes": Vote.objects.count(),
    }


class AccueilView(TemplateView):
    template_name = "site/accueil.html"

    NOMBRE_LOIS_ACTUALITE = 10

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # Même contexte de carte que RechercheCirconscriptionView : le fragment
        # de carte est partagé par les deux pages.
        context["niveaux_carte"] = NIVEAUX_CARTE
        context["niveau_carte_defaut"] = NIVEAU_CARTE_DEFAUT
        context["niveaux_puces_carte"] = NIVEAUX_PUCES_CARTE
        # Les textes qui ont bougé récemment plutôt que les derniers scrutins
        # bruts : c'est ce que cherche un visiteur.
        context["lois_actualite_recente"] = (
            annoter_activite_lois(Loi.objects.annotate(nombre_scrutins=Count("scrutins")))
            .filter(date_derniere_activite__isnull=False)
            .order_by("-date_derniere_activite", "-nombre_scrutins")[: self.NOMBRE_LOIS_ACTUALITE]
        )
        # En cache : des COUNT sur les plus grosses tables, pour des chiffres
        # qui ne changent qu'aux imports.
        context.update(memoiser("accueil:chiffres", _chiffres_accueil))
        # Un échiquier par chambre : un même sigle n'a pas du tout le même poids
        # d'une chambre à l'autre, et un échiquier commun noierait le Parlement
        # européen.
        context["spectres_par_chambre"] = [
            spectre for spectre in map(spectre_chambre, CHAMBRE_CHOICES) if spectre
        ]
        context["echiquier_sans_groupe"] = any(
            spectre["sans_groupe"] for spectre in context["spectres_par_chambre"]
        )
        context["url_calendrier_renouvellement_senat"] = sn.URL_CALENDRIER_RENOUVELLEMENT
        context["pays_francais_etranger"] = PaysFrancaisEtranger.objects.noms_tries()
        return context

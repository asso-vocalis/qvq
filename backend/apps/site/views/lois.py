"""Listes et fiches des lois (dossiers législatifs) et leur activité récente."""
import re

from django.core.paginator import Paginator
from django.db.models import Count, F, OuterRef, Prefetch, Q, Subquery
from django.db.models.functions import Greatest
from django.utils import timezone
from django.views.generic import DetailView, ListView

from apps.scrutins.models import EtapeLoi, Loi, RoleLoi, SUFFIXE_VOTE_FINAL_UE, Scrutin, Thematique

from ..frise_loi import est_decision, frise
from .listes import ListePagineeMixin, alpha, colonnes_triables


def annoter_activite_lois(queryset):
    """
    Annote chaque loi de sa dernière étape passée (`date_derniere_etape`,
    `libelle_derniere_etape`), de la date de son dernier scrutin et de la plus
    récente des deux (`date_derniere_activite`). Une loi avance le plus souvent
    sans scrutin public (commission, vote à main levée) : les scrutins seuls la
    feraient paraître figée.

    Sous-requêtes plutôt que `Max()` : deux agrégats sur deux relations dans un
    même `annotate()` multiplient les lignes jointes et faussent un `Count`
    voisin.
    """
    etapes_passees = EtapeLoi.objects.filter(
        loi=OuterRef("pk"), date__lte=timezone.localdate()
    ).order_by("-date", "-ordre")
    scrutins = Scrutin.objects.filter(loi=OuterRef("pk")).order_by("-date_scrutin")
    return queryset.annotate(
        date_derniere_etape=Subquery(etapes_passees.values("date")[:1]),
        libelle_derniere_etape=Subquery(etapes_passees.values("libelle")[:1]),
        date_dernier_scrutin=Subquery(scrutins.values("date_scrutin")[:1]),
        # GREATEST ignore les NULL sous PostgreSQL : une loi sans étape ou sans
        # scrutin garde l'autre date.
        date_derniere_activite=Greatest("date_derniere_etape", "date_dernier_scrutin"),
    )


# Vote sur l'ensemble du texte (adoption finale, par opposition à un article ou
# un amendement) : trois formulations coexistent à l'AN et au Sénat, et le
# Parlement européen porte le suffixe ajouté à l'import. Partagé par la liste
# et la fiche des lois pour que les deux restent d'accord ; voir
# docs/architecture.md, « Votes sur l'ensemble du texte ».
Q_VOTE_ENSEMBLE = (
    Q(titre__istartswith="l'ensemble")
    | Q(titre__istartswith="sur l'ensemble")
    | Q(titre__icontains="constituant l'ensemble")
    | Q(chambre="UE", titre__contains=SUFFIXE_VOTE_FINAL_UE)
)


# Colonnes de /lois/ : clé d'URL → libellé. Le statut ne se trie pas : il
# mêle étapes du dossier et dernier vote sur l'ensemble, et l'ordre de ses
# codes ne dirait rien.
COLONNES_LOIS = {"loi": "Loi", "activite": "Dernière activité", "statut": "Statut"}


def _ordre_lois(tri, ordre):
    """Expressions d'ordre pour la colonne `tri`, dans le sens `ordre` ; à égalité, la plus active d'abord."""
    activite = F("date_derniere_activite")
    champ = alpha("titre") if tri == "loi" else activite
    # Une loi sans aucune activité datée va en fin de liste, dans les deux sens.
    champ = champ.desc(nulls_last=True) if ordre == "desc" else champ.asc(nulls_last=True)
    return [champ, activite.desc(nulls_last=True), F("nombre_scrutins").desc(), "titre"]


class LoiListView(ListePagineeMixin, ListView):
    model = Loi
    context_object_name = "lois"
    unites = ("loi", "lois")
    parametres_liste = ("q", "chambre", "resultat", "thematique", "tri", "ordre", "par_page")
    cible = "#loi-page"

    # Filtre « en cours d'examen » : ni adoptée ni rejetée.
    RESULTAT_EN_COURS = "EN_COURS"

    def get_queryset(self):
        # Sous-requêtes plutôt qu'un prefetch : seul le dernier vote sur
        # l'ensemble est utile, parmi parfois des centaines de scrutins.
        votes_ensemble = Scrutin.objects.filter(Q_VOTE_ENSEMBLE, loi=OuterRef("pk")).order_by(
            "-date_scrutin"
        )
        # Par défaut, les lois les plus récemment actives d'abord, y compris un
        # texte encore en commission sans aucun scrutin.
        self.tri = self.request.GET.get("tri", "")
        if self.tri not in COLONNES_LOIS or self.tri == "statut":
            self.tri = "activite"
        self.ordre = self.request.GET.get("ordre", "")
        if self.ordre not in {"asc", "desc"}:
            self.ordre = "asc" if self.tri == "loi" else "desc"
        queryset = (
            annoter_activite_lois(
                super()
                .get_queryset()
                .prefetch_related("thematiques")
                .annotate(
                    nombre_scrutins=Count("scrutins"),
                    date_dernier_ensemble=Subquery(votes_ensemble.values("date_scrutin")[:1]),
                    resultat_dernier_ensemble=Subquery(votes_ensemble.values("resultat")[:1]),
                )
            )
            .order_by(*_ordre_lois(self.tri, self.ordre))
        )
        # « Sénat » inclut les lois AN fusionnées avec leur dossier du Sénat
        # (Loi.identifiant_senat).
        chambre = self.request.GET.get("chambre")
        if chambre == "SENAT":
            queryset = queryset.filter(Q(chambre="SENAT") | Q(identifiant_senat__isnull=False))
        elif chambre in {"AN", "UE"}:
            queryset = queryset.filter(chambre=chambre)

        recherche = self.request.GET.get("q", "").strip()
        if recherche:
            # Chaque mot doit figurer dans le titre, dans n'importe quel ordre.
            for mot in recherche.split():
                queryset = queryset.filter(titre__sans_accent__icontains=mot)
        thematique = self.request.GET.get("thematique", "")
        if thematique:
            queryset = queryset.filter(thematiques__code=thematique)

        # Le statut issu des étapes prime ; une loi sans étapes (Sénat) retombe
        # sur son dernier vote sur l'ensemble, comme dans la liste affichée.
        resultat = self.request.GET.get("resultat", "")
        sans_statut = Q(statut="")
        if resultat == self.RESULTAT_EN_COURS:
            # Pas de `.exclude(resultat_dernier_ensemble__in=[...])` : NOT (NULL
            # IN (...)) vaut NULL en SQL et écarterait les lois sans aucun vote
            # sur l'ensemble. On liste donc les deux formes de « en cours » :
            # NULL (aucun vote rattaché) et "" (résultat pas encore publié).
            queryset = queryset.filter(
                Q(statut__in=Loi.STATUTS_EN_COURS)
                | (
                    sans_statut
                    & (Q(resultat_dernier_ensemble__isnull=True) | Q(resultat_dernier_ensemble=""))
                )
            )
        elif resultat == Scrutin.RESULTAT_ADOPTE:
            queryset = queryset.filter(
                Q(statut__in=[Loi.STATUT_ADOPTEE, Loi.STATUT_PROMULGUEE])
                | (sans_statut & Q(resultat_dernier_ensemble=resultat))
            )
        elif resultat == Scrutin.RESULTAT_REJETE:
            queryset = queryset.filter(
                Q(statut__in=[Loi.STATUT_REJETEE, Loi.STATUT_CENSUREE])
                | (sans_statut & Q(resultat_dernier_ensemble=resultat))
            )
        elif resultat in {Loi.STATUT_RETIREE, Loi.STATUT_NON_ABOUTI}:
            queryset = queryset.filter(statut=resultat)
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["thematiques_disponibles"] = Thematique.objects.all()
        context["colonnes"] = colonnes_triables(
            COLONNES_LOIS, self.tri, self.ordre, decroissantes={"activite"}, fixes={"statut"}
        )
        # Le formulaire de filtres reporte en champs cachés tri et taille de page.
        context["caches_filtres"] = [
            (cle, valeur) for cle in ("tri", "ordre", "par_page") if (valeur := self.request.GET.get(cle, ""))
        ]
        titre = "Lois"
        recherche = self.request.GET.get("q", "").strip()
        if recherche:
            titre += f" — recherche « {recherche[:100]} »"
        if context["page_obj"].number > 1:
            titre += f", page {context['page_obj'].number}"
        context["titre_page"] = titre
        return context

    def get_template_names(self):
        # Requête htmx (recherche, filtres, tri, pagination) : le fragment de
        # liste seul, sauf pour une restauration d'historique.
        if self._fragment_demande():
            return ["site/_loi_liste_fragment.html"]
        return ["site/loi_liste.html"]


class LoiDetailView(DetailView):
    model = Loi
    context_object_name = "loi"
    template_name = "site/loi_detail.html"

    NOMBRE_VOTES_CLES = 5

    # Un texte budgétaire ou très amendé compte des centaines de scrutins.
    SCRUTINS_PAR_PAGE = 50

    def get_template_names(self):
        # Pagination de « Tous les scrutins » : le fragment seul, sauf pour une
        # restauration d'historique htmx, qui attend la page entière.
        if self._fragment_demande():
            return ["site/_loi_scrutins_fragment.html"]
        return [self.template_name]

    def _fragment_demande(self):
        entetes = self.request.headers
        return bool(entetes.get("HX-Request")) and not entetes.get("HX-History-Restore-Request")

    def get_queryset(self):
        # Pas de prefetch des scrutins : ils sont paginés dans get_context_data.
        return super().get_queryset().prefetch_related(
            "thematiques",
            # Auteurs avant rapporteurs (ordre du code de rôle), puis par nom.
            Prefetch(
                "roles", queryset=RoleLoi.objects.select_related("elu").order_by(
                    "role", "elu__nom", "elu__prenom"
                )
            ),
            Prefetch("etapes", queryset=EtapeLoi.objects.select_related("scrutin")),
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        page_scrutins = Paginator(
            self.object.scrutins.order_by("-date_scrutin", "-id"), self.SCRUTINS_PAR_PAGE
        ).get_page(self.request.GET.get("page"))
        context["page_scrutins"] = page_scrutins
        if self._fragment_demande():
            return context

        # Tri explicite : Django ignore Meta.ordering dans une requête avec
        # GROUP BY (le Count ci-dessous).
        scrutins = self.object.scrutins.annotate(
            nombre_pour=Count("votes", filter=Q(votes__position="POUR")),
            nombre_contre=Count("votes", filter=Q(votes__position="CONTRE")),
            nombre_abstention=Count("votes", filter=Q(votes__position="ABSTENTION")),
        ).order_by("-date_scrutin", "-id")

        # Une liste : un texte est voté sur l'ensemble à chaque lecture.
        votes_ensemble = list(scrutins.filter(Q_VOTE_ENSEMBLE))

        # « Mesures phares » : les votes les plus serrés du dossier, hors votes
        # sur l'ensemble, tirés des voix réelles (aucun résumé généré).
        ids_ensemble = {s.id for s in votes_ensemble}
        candidats = [
            s
            for s in scrutins
            if s.id not in ids_ensemble and (s.nombre_pour + s.nombre_contre) > 0
        ]
        candidats.sort(key=lambda s: abs(s.nombre_pour - s.nombre_contre))

        context["votes_ensemble"] = votes_ensemble
        context["votes_cles"] = candidats[: self.NOMBRE_VOTES_CLES]
        phases = self.parcours(self.object.etapes.all(), timezone.localdate())
        noeuds = frise(phases, self.object.statut)
        # Voix des décisions de la frise, déjà comptées ci-dessus.
        scrutins_comptes = {s.id: s for s in scrutins}
        for noeud in noeuds:
            if noeud["decision"] and noeud["decision"].scrutin_id:
                noeud["decision"].scrutin = scrutins_comptes.get(
                    noeud["decision"].scrutin_id, noeud["decision"].scrutin
                )
        context["frise"] = noeuds
        context["frise_ouvert"] = next((n["numero"] for n in noeuds if n["ouvert"]), 0)
        context["nombre_etapes"] = sum(noeud["nombre"] for noeud in noeuds)
        context.update(self.identite(self.object, phases))
        return context

    @staticmethod
    def identite(loi, phases):
        """
        Carte d'identité de la loi : dépôt, adoption, promulgation (dates
        tirées des étapes), dernier texte officiel, auteurs et rapporteurs
        principaux. Un projet de loi sans auteur élu est l'œuvre du
        Gouvernement (ses ministres ne sont pas des élus en base).
        """
        etapes = [etape for phase in phases for etape in phase["etapes"] if not etape.a_venir]
        depot = next((e for e in etapes if e.code_acte.endswith("-DEPOT")), None)
        adoption = None
        if loi.statut in {Loi.STATUT_ADOPTEE, Loi.STATUT_PROMULGUEE}:
            adoption = next(
                (
                    e for e in reversed(etapes)
                    if est_decision(e.code_acte) and e.code_acte != "CC-CONCLUSION"
                    and not e.conclusion.lower().startswith(("rejet", "désaccord"))
                ),
                None,
            )
        phase_adoption = next(
            (p for p in phases if adoption in p["etapes"]), None
        ) if adoption else None
        roles = list(loi.roles.all())
        principaux = {RoleLoi.ROLE_RAPPORTEUR, RoleLoi.ROLE_RAPPORTEUR_GENERAL}
        return {
            "depot": depot,
            "adoption": adoption,
            "phase_adoption": phase_adoption,
            "promulgation": next((e for e in etapes if e.code_acte == "PROM-PUB"), None),
            "texte_officiel": next((e for e in reversed(etapes) if e.url_texte), None),
            "auteurs": [r for r in roles if r.role == RoleLoi.ROLE_AUTEUR],
            "par_le_gouvernement": loi.nature.startswith("Projet"),
            "rapporteurs": [r for r in roles if r.role in principaux],
            "autres_rapporteurs": sum(
                1 for r in roles if r.role not in principaux and r.role != RoleLoi.ROLE_AUTEUR
            ),
        }

    @staticmethod
    def parcours(etapes, aujourd_hui):
        """
        Regroupe les étapes, déjà triées, par lecture (1ère lecture à
        l'Assemblée, puis au Sénat, CMP...) pour la frise de la fiche, phases
        ordonnées par leur première étape. Regroupement par préfixe du code
        d'acte plutôt que par étapes consécutives : les deux chambres
        travaillent parfois en parallèle, et une frise strictement
        chronologique alternerait les en-têtes.

        Marque `a_venir` les étapes déjà inscrites à l'agenda, fusionne les
        étapes identiques consécutives (`repetitions`) et marque `en_cours` la
        dernière phase commencée.
        """
        phases = {}
        for etape in etapes:
            etape.a_venir = etape.date > aujourd_hui
            etape.repetitions = 1
            cle = etape.code_acte.split("-")[0]
            if cle not in phases:
                phases[cle] = {
                    "cle": cle,
                    # « 1ère lecture (1ère assemblée saisie) » → « 1ère lecture » :
                    # la chambre est affichée à côté.
                    "titre": re.sub(r"\s*\(.*\)\s*$", "", etape.phase) or etape.phase,
                    "chambre": etape.get_chambre_display() if etape.chambre else "",
                    "code_chambre": etape.chambre,
                    "etapes": [],
                    "en_cours": False,
                }
            precedentes = phases[cle]["etapes"]
            if (
                precedentes
                and not etape.scrutin_id
                and (etape.libelle, etape.date, etape.organe, etape.conclusion)
                == (
                    precedentes[-1].libelle,
                    precedentes[-1].date,
                    precedentes[-1].organe,
                    precedentes[-1].conclusion,
                )
            ):
                precedentes[-1].repetitions += 1
                continue
            precedentes.append(etape)
        phases = sorted(phases.values(), key=lambda phase: phase["etapes"][0].date)
        commencees = [phase for phase in phases if not phase["etapes"][0].a_venir]
        if commencees:
            max(commencees, key=lambda phase: max(
                e.date for e in phase["etapes"] if not e.a_venir
            ))["en_cours"] = True
        return phases

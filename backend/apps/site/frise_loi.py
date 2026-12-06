"""
Frise du parcours d'une loi (fiche loi) : les grandes étapes (dépôt, une
lecture par chambre, CMP...) dans l'ordre, chacune dépliable en sous-étapes
regroupées par moment (commission, séance, décision). Fonctions pures, sur
les phases de LoiDetailView.parcours.
"""
from apps.scrutins.models import Loi

CHAMBRE_COURTE = {"AN": "Assemblée", "SENAT": "Sénat"}
# Destination d'un texte : « Le texte arrive au Sénat ».
CHAMBRE_DESTINATION = {"AN": "à l'Assemblée nationale", "SENAT": "au Sénat"}

# Étapes types encore à franchir par un texte en cours, expliquées en une
# phrase : ce ne sont pas des données, d'où leur absence des phases.
EXPLICATION_AUTRE_CHAMBRE = (
    "Le texte adopté est transmis à l'autre chambre, qui l'examine à son tour, "
    "en commission puis en séance."
)
EXPLICATION_CMP = (
    "Si les deux chambres ne votent pas le même texte, sept députés et sept "
    "sénateurs cherchent une version commune. En cas d'échec, chaque chambre "
    "relit le texte, puis l'Assemblée nationale a le dernier mot."
)
EXPLICATION_CC = (
    "Saisi par 60 députés, 60 sénateurs ou les plus hautes autorités de l'État, "
    "il vérifie que la loi respecte la Constitution et peut en censurer une "
    "partie. Sa saisine est facultative pour la plupart des lois."
)
EXPLICATION_PROMULGATION = (
    "Le Président de la République signe la loi dans les quinze jours, puis "
    "elle est publiée au Journal officiel."
)


def est_decision(code):
    """Vrai pour l'issue d'une lecture : décision en séance, texte de CMP, Conseil constitutionnel."""
    return code.endswith("-DEC") or code == "CC-CONCLUSION"


def _groupe(etape):
    """Clé et titre du moment qui regroupe `etape`, ou None si elle reste seule."""
    code = etape.code_acte
    if code.endswith("-DEPOT") or est_decision(code) or code == "PROM-PUB":
        return None
    if code.startswith("CMP"):
        return ("cmp",), "Commission mixte paritaire"
    if "-COM-FOND" in code:
        return ("fond", etape.organe), f"{etape.organe or 'Commission'} (saisie au fond)"
    if "-COM-AVIS" in code:
        return ("avis",), "Commissions saisies pour avis"
    if "-DEBATS" in code:
        return ("seance",), "Débat en séance publique"
    return None


def _moment(titre, etapes):
    return {"titre": titre, "etapes": etapes}


def _completer(moment):
    """Ajoute à un moment son nombre d'étapes, ses dates, sa décision et ses commissions."""
    etapes = moment["etapes"]
    moment["nombre"] = sum(etape.repetitions for etape in etapes)
    moment["debut"] = etapes[0].date
    moment["fin"] = max(etape.date for etape in etapes)
    moment["decision"] = next((e for e in etapes if est_decision(e.code_acte)), None)
    moment["organes"] = sorted({etape.organe for etape in etapes if etape.organe})
    return moment


def moments(etapes):
    """
    Sous-étapes regroupées par moment, dans l'ordre de leur première étape :
    une commission au fond, les commissions pour avis, la séance, la CMP ;
    dépôt, décisions et autres actes restent seuls. Sans ce regroupement, les
    dizaines de réunions d'un budget noieraient la décision.
    """
    liste, par_cle = [], {}
    for etape in etapes:
        groupe = _groupe(etape)
        if groupe is None:
            liste.append(_moment(etape.libelle, [etape]))
            continue
        cle, titre = groupe
        if cle not in par_cle:
            par_cle[cle] = _moment(titre, [])
            liste.append(par_cle[cle])
        par_cle[cle]["etapes"].append(etape)
    return [_completer(moment) for moment in liste]


def _etat(etapes, decision, en_cours, statut):
    if all(etape.a_venir for etape in etapes):
        return "a_venir"
    if decision:
        conclusion = decision.conclusion.lower()
        if conclusion.startswith(("rejet", "désaccord")) or "non conforme" in conclusion:
            return "rejetee"
        if conclusion.startswith("modifi"):
            return "modifiee"
        return "franchie"
    if en_cours and statut in Loi.STATUTS_EN_COURS:
        return "en_cours"
    return "franchie"


def _noeud(titre, code_chambre, etapes, liste_moments, etat="franchie", decision=None):
    return {
        "titre": titre,
        "code_chambre": code_chambre,
        "chambre_courte": CHAMBRE_COURTE.get(code_chambre, ""),
        "moments": liste_moments,
        "nombre": sum(moment["nombre"] for moment in liste_moments),
        "decision": decision,
        # Le dernier texte de l'étape (adopté, de la commission, déposé).
        "texte": next((e for e in reversed(etapes) if not e.a_venir and e.url_texte), None),
        "etat": etat,
        "debut": etapes[0].date if etapes else None,
        "a_venir": not etapes,
        "explication": "",
        "arrivee": "",
        "depart": "",
    }


def _a_venir(titre, code_chambre, explication):
    noeud = _noeud(titre, code_chambre, [], [], etat="a_venir")
    noeud["explication"] = explication
    return noeud


def frise(phases, statut):
    """
    Grandes étapes de la frise. Le dépôt initial a la sienne, avec ce qui le
    précède (rapporteurs d'un budget nommés avant son dépôt) ; puis une par
    phase, son issue tirée de sa dernière décision passée. Un changement de
    chambre est noté des deux côtés (`depart`, `arrivee`). Pour un
    texte de loi en cours, ou adopté sans être promulgué, suivent les étapes
    types encore à franchir. Une seule étape est ouverte : celle en cours.
    """
    noeuds = []
    for index, phase in enumerate(phases):
        etapes = phase["etapes"]
        if index == 0:
            rang = next(
                (i for i, e in enumerate(etapes) if e.code_acte.endswith("-DEPOT")), None
            )
            if rang is not None:
                avant, depot = etapes[:rang], etapes[rang]
                liste = [
                    _completer(_moment(titre, groupe))
                    for titre, groupe in (("Avant le dépôt", avant), (depot.libelle, [depot]))
                    if groupe
                ]
                noeuds.append(_noeud("Dépôt", depot.chambre, [depot], liste))
                etapes = etapes[rang + 1:]
                if not etapes:
                    continue
        decision = next(
            (e for e in reversed(etapes) if est_decision(e.code_acte) and not e.a_venir), None
        )
        noeuds.append(
            _noeud(
                phase["titre"],
                phase["code_chambre"],
                etapes,
                moments(etapes),
                _etat(etapes, decision, phase["en_cours"], statut),
                decision,
            )
        )

    for precedent, noeud in zip(noeuds, noeuds[1:]):
        if precedent["code_chambre"] and noeud["code_chambre"] and precedent["code_chambre"] != noeud["code_chambre"]:
            precedent["depart"] = noeud["arrivee"] = CHAMBRE_DESTINATION[noeud["code_chambre"]]

    cles = {phase["cle"] for phase in phases}
    if statut in Loi.STATUTS_EN_COURS:
        chambres = {phase["code_chambre"] for phase in phases} & {"AN", "SENAT"}
        if len(chambres) == 1:
            autre = ({"AN", "SENAT"} - chambres).pop()
            noeuds.append(_a_venir("1ère lecture", autre, EXPLICATION_AUTRE_CHAMBRE))
        if "CMP" not in cles:
            noeuds.append(_a_venir("Commission mixte paritaire", "", EXPLICATION_CMP))
    if statut in Loi.STATUTS_EN_COURS or statut == Loi.STATUT_ADOPTEE:
        if "CC" not in cles:
            noeuds.append(_a_venir("Conseil constitutionnel", "", EXPLICATION_CC))
        if "PROM" not in cles:
            noeuds.append(_a_venir("Promulgation", "", EXPLICATION_PROMULGATION))

    ouvert = next((n for n in noeuds if n["etat"] == "en_cours"), None)
    for numero, noeud in enumerate(noeuds, start=1):
        noeud["numero"] = numero
        noeud["ouvert"] = noeud is ouvert
    return noeuds

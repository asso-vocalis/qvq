"""
Tâches d'import des scrutins, lois et données associées, un module par
source ou par sujet (voir chacun). Ce paquet importe toutes les tâches :
Celery les découvre par `apps.scrutins.tasks` (autodiscover_tasks), et
leur nom reste `apps.scrutins.tasks.<fonction>` quel que soit le module
(voir config/celery.py, gen_task_name) — c'est ce nom que la planification
Celery Beat, en base, référence.
"""
from .an import (
    importer_rattachements_scrutin_dossier_depuis_source,
    importer_rattachements_scrutin_dossier_legislatures_anterieures,
    importer_scrutins_depuis_source,
    importer_scrutins_legislatures_anterieures,
)
from .roles import (
    importer_roles_legislatifs_depuis_source,
    importer_roles_legislatifs_legislatures_anterieures,
)
from .etapes import importer_etapes_lois_depuis_source, importer_etapes_lois_legislatures_anterieures
from .exposes import (
    importer_exposes_sommaires_depuis_source,
    importer_exposes_sommaires_legislatures_anterieures,
)
from .senat import (
    importer_etapes_lois_depuis_senat,
    importer_roles_legislatifs_depuis_senat,
    importer_scrutins_depuis_senat,
    importer_scrutins_sessions_anterieures_senat,
)
from .parlement_europeen import (
    enrichir_scrutins_parlement_europeen,
    importer_scrutins_depuis_parlement_europeen,
    importer_scrutins_historique_parlement_europeen,
    importer_syntheses_parlement_europeen,
)
from .thematiques import assigner_thematiques_lois

__all__ = [
    "assigner_thematiques_lois",
    "enrichir_scrutins_parlement_europeen",
    "importer_etapes_lois_depuis_senat",
    "importer_etapes_lois_depuis_source",
    "importer_etapes_lois_legislatures_anterieures",
    "importer_exposes_sommaires_depuis_source",
    "importer_exposes_sommaires_legislatures_anterieures",
    "importer_rattachements_scrutin_dossier_depuis_source",
    "importer_rattachements_scrutin_dossier_legislatures_anterieures",
    "importer_roles_legislatifs_depuis_senat",
    "importer_roles_legislatifs_depuis_source",
    "importer_roles_legislatifs_legislatures_anterieures",
    "importer_scrutins_depuis_parlement_europeen",
    "importer_scrutins_depuis_senat",
    "importer_scrutins_depuis_source",
    "importer_scrutins_historique_parlement_europeen",
    "importer_scrutins_legislatures_anterieures",
    "importer_scrutins_sessions_anterieures_senat",
    "importer_syntheses_parlement_europeen",
]

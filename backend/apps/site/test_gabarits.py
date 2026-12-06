from pathlib import Path

from django.template.loader import get_template
from django.test import SimpleTestCase

DOSSIER_GABARITS = Path(__file__).resolve().parent / "templates"


class GabaritsTests(SimpleTestCase):
    """
    Contrôles sur tous les gabarits du site, y compris ceux qu'aucun test de
    vue ne rend : la plupart des tests simulent l'ORM et n'affichent pas de
    page entière.
    """

    def _gabarits(self):
        return sorted(DOSSIER_GABARITS.rglob("*.html"))

    def test_tous_les_gabarits_compilent(self):
        for chemin in self._gabarits():
            nom = chemin.relative_to(DOSSIER_GABARITS).as_posix()
            with self.subTest(gabarit=nom):
                get_template(nom)

    def test_aucun_commentaire_court_sur_plusieurs_lignes(self):
        # Un {# ... #} qui s'étend sur plusieurs lignes n'est pas reconnu par
        # Django et s'affiche tel quel dans la page, sans erreur de
        # compilation (voir CLAUDE.md, "Templates Django").
        for chemin in self._gabarits():
            for numero, ligne in enumerate(chemin.read_text(encoding="utf-8").splitlines(), 1):
                debut = ligne.find("{#")
                if debut != -1 and "#}" not in ligne[debut:]:
                    self.fail(
                        f"{chemin.relative_to(DOSSIER_GABARITS)}:{numero} : commentaire {{# "
                        "non refermé sur la même ligne, utiliser {% comment %}"
                    )

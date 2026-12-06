#!/usr/bin/env python
"""Utilitaire en ligne de commande de Django (généré par `django-admin startproject`)."""
import os
import sys


def main():
    # `manage.py test` prend les réglages de test (cache en mémoire, voir
    # config/settings_test.py) sans qu'on ait à penser à --settings : un test
    # lancé par erreur depuis un conteneur de production ne touche pas son Redis.
    defaut = "config.settings_test" if sys.argv[1:2] == ["test"] else "config.settings"
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", defaut)
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Impossible d'importer Django. Vérifiez qu'il est installé et disponible "
            "dans votre PYTHONPATH, et que votre environnement virtuel est activé."
        ) from exc
    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()

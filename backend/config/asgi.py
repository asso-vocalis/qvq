"""Point d'entrée ASGI (généré par `django-admin startproject`). Non utilisé en
pratique par ce projet (le service `web` sert en WSGI via runserver/gunicorn) ; fourni
pour rester sur un layout Django standard et ne pas fermer la porte à de l'async plus tard."""
import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

application = get_asgi_application()

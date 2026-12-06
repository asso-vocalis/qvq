"""
Prépare la base de test pour que migrations et tests tournent avec les droits
du rôle applicatif de production, et non en superuser.

En superuser, les tests passaient même quand une migration exigeait un droit
que `qvq` n'a pas en production (créer une extension non « trusted », une
fonction en C) : l'erreur n'apparaissait qu'au déploiement. Ici, le superuser
de la base jetable ne fait que ce qu'il fait aussi en production
(prerequis_superuser.sql) et crée la base de test, propriété de `qvq` ;
`manage.py test --keepdb` la réutilise alors telle quelle, sans que `qvq`
ait besoin de CREATEDB, qu'il n'a pas en production.

Variables : POSTGRES_HOST, POSTGRES_USER/POSTGRES_PASSWORD/POSTGRES_DB (rôle
applicatif, créé ici), POSTGRES_SUPERUSER/POSTGRES_SUPERUSER_PASSWORD.
Usage (verifications.sh) : python scripts/preparer_base_test.py
"""
import os
from pathlib import Path

import psycopg
from psycopg import sql


def connexion(base):
    return psycopg.connect(
        host=os.environ["POSTGRES_HOST"],
        user=os.environ.get("POSTGRES_SUPERUSER", "postgres"),
        password=os.environ["POSTGRES_SUPERUSER_PASSWORD"],
        dbname=base,
        autocommit=True,
    )


def main():
    role = os.environ["POSTGRES_USER"]
    # Même nom que celui que choisit Django (« test_ » + NAME, settings.py).
    base_test = f"test_{os.environ.get('POSTGRES_DB', 'qvq')}"
    with connexion("postgres") as cnx:
        # Ni SUPERUSER ni CREATEDB : les droits de `qvq` en production.
        cnx.execute(
            sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                sql.Identifier(role), sql.Literal(os.environ["POSTGRES_PASSWORD"])
            )
        )
        cnx.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(sql.Identifier(base_test), sql.Identifier(role)))
    with connexion(base_test) as cnx:
        cnx.execute(Path(__file__).with_name("prerequis_superuser.sql").read_text(encoding="utf-8"))
    print(f"Base {base_test} prête, propriété de {role} (ni superuser ni CREATEDB).")


if __name__ == "__main__":
    main()

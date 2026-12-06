"""
Crée les 11 circonscriptions des Français établis hors de France (sans
contour, voir Circonscription.geometrie) et leurs pays
(PaysFrancaisEtranger), jusqu'ici codés en dur dans
apps/circonscriptions/francais_etranger.py (MR !95).

Source : tableau n° 1 ter annexé au Code électoral (ordonnance n° 2009-935
du 29 juillet 2009), lu le 2026-10-04 dans l'édition du code de
codes.droit.org à jour au 2026-07-01 (Légifrance est derrière un challenge
Cloudflare). Le tableau n'a pas été modifié depuis 2009. Les noms de pays
sont donc actualisés, avec les interprétations suivantes, toutes rattachées
à la circonscription du territoire dont le pays est issu :

- "Serbie-et-Monténégro" -> Serbie, Monténégro et Kosovo (7e) ;
- "ancienne République yougoslave de Macédoine" -> Macédoine du Nord (7e) ;
- "Swaziland" -> Eswatini (10e) ;
- "Soudan" -> Soudan et Soudan du Sud, indépendant en 2011 (10e).

La circonscription consulaire de Pondichéry, citée à part, relève comme le
reste de l'Inde de la 11e circonscription : pas d'entrée distincte. Les
découpages consulaires de l'Allemagne, du Canada et des États-Unis ne
concernent que l'élection des conseillers des Français de l'étranger,
chacun de ces pays restant entier dans une seule circonscription
législative. Territoires absents du tableau, donc absents d'ici (pas de
rattachement inventé ; à ajouter dans l'admin si décidé) : Palestine,
Corée du Nord, Bhoutan, Taïwan.

Codes "ZZ01" à "ZZ11" : code département "ZZ" de l'Assemblée nationale et
du ministère de l'Intérieur pour les Français établis hors de France, dans
la continuité des codes ZA...ZX des autres circonscriptions hors
métropole. Libellé de département identique à Elu.departement_nom des
députés et sénateurs concernés (même libellé à l'AN et au Sénat).

Table recopiée ici plutôt qu'importée : une migration doit rester
rejouable telle quelle même si le code applicatif évolue ensuite.
"""

from django.db import migrations

DEPARTEMENT_CODE = "ZZ"
DEPARTEMENT_NOM = "Français établis hors de France"

CIRCONSCRIPTION_PAR_PAYS = {
    # 1re circonscription
    "Canada": 1,
    "États-Unis": 1,
    # 2e circonscription
    "Antigua-et-Barbuda": 2,
    "Argentine": 2,
    "Bahamas": 2,
    "Barbade": 2,
    "Belize": 2,
    "Bolivie": 2,
    "Brésil": 2,
    "Chili": 2,
    "Colombie": 2,
    "Costa Rica": 2,
    "Cuba": 2,
    "Dominique": 2,
    "Équateur": 2,
    "Grenade": 2,
    "Guatemala": 2,
    "Guyana": 2,
    "Haïti": 2,
    "Honduras": 2,
    "Jamaïque": 2,
    "Mexique": 2,
    "Nicaragua": 2,
    "Panama": 2,
    "Paraguay": 2,
    "Pérou": 2,
    "République dominicaine": 2,
    "Saint-Christophe-et-Niévès": 2,
    "Sainte-Lucie": 2,
    "Saint-Vincent-et-les-Grenadines": 2,
    "Salvador": 2,
    "Suriname": 2,
    "Trinité-et-Tobago": 2,
    "Uruguay": 2,
    "Venezuela": 2,
    # 3e circonscription
    "Danemark": 3,
    "Estonie": 3,
    "Finlande": 3,
    "Irlande": 3,
    "Islande": 3,
    "Lettonie": 3,
    "Lituanie": 3,
    "Norvège": 3,
    "Royaume-Uni": 3,
    "Suède": 3,
    # 4e circonscription
    "Belgique": 4,
    "Luxembourg": 4,
    "Pays-Bas": 4,
    # 5e circonscription
    "Andorre": 5,
    "Espagne": 5,
    "Monaco": 5,
    "Portugal": 5,
    # 6e circonscription
    "Liechtenstein": 6,
    "Suisse": 6,
    # 7e circonscription
    "Albanie": 7,
    "Allemagne": 7,
    "Autriche": 7,
    "Bosnie-Herzégovine": 7,
    "Bulgarie": 7,
    "Croatie": 7,
    "Hongrie": 7,
    "Kosovo": 7,
    "Macédoine du Nord": 7,
    "Monténégro": 7,
    "Pologne": 7,
    "Roumanie": 7,
    "Serbie": 7,
    "Slovaquie": 7,
    "Slovénie": 7,
    "Tchéquie": 7,
    # 8e circonscription
    "Chypre": 8,
    "Grèce": 8,
    "Israël": 8,
    "Italie": 8,
    "Malte": 8,
    "Saint-Marin": 8,
    "Saint-Siège (Vatican)": 8,
    "Turquie": 8,
    # 9e circonscription
    "Algérie": 9,
    "Burkina Faso": 9,
    "Cap-Vert": 9,
    "Côte d'Ivoire": 9,
    "Gambie": 9,
    "Guinée": 9,
    "Guinée-Bissau": 9,
    "Liberia": 9,
    "Libye": 9,
    "Mali": 9,
    "Maroc": 9,
    "Mauritanie": 9,
    "Niger": 9,
    "Sénégal": 9,
    "Sierra Leone": 9,
    "Tunisie": 9,
    # 10e circonscription
    "Afrique du Sud": 10,
    "Angola": 10,
    "Arabie saoudite": 10,
    "Bahreïn": 10,
    "Bénin": 10,
    "Botswana": 10,
    "Burundi": 10,
    "Cameroun": 10,
    "Centrafrique": 10,
    "Comores": 10,
    "Congo": 10,
    "Djibouti": 10,
    "Égypte": 10,
    "Émirats arabes unis": 10,
    "Érythrée": 10,
    "Eswatini": 10,
    "Éthiopie": 10,
    "Gabon": 10,
    "Ghana": 10,
    "Guinée équatoriale": 10,
    "Irak": 10,
    "Jordanie": 10,
    "Kenya": 10,
    "Koweït": 10,
    "Lesotho": 10,
    "Liban": 10,
    "Madagascar": 10,
    "Malawi": 10,
    "Maurice": 10,
    "Mozambique": 10,
    "Namibie": 10,
    "Nigeria": 10,
    "Oman": 10,
    "Ouganda": 10,
    "Qatar": 10,
    "République démocratique du Congo": 10,
    "Rwanda": 10,
    "Sao Tomé-et-Principe": 10,
    "Seychelles": 10,
    "Somalie": 10,
    "Soudan": 10,
    "Soudan du Sud": 10,
    "Syrie": 10,
    "Tanzanie": 10,
    "Tchad": 10,
    "Togo": 10,
    "Yémen": 10,
    "Zambie": 10,
    "Zimbabwe": 10,
    # 11e circonscription
    "Afghanistan": 11,
    "Arménie": 11,
    "Australie": 11,
    "Azerbaïdjan": 11,
    "Bangladesh": 11,
    "Biélorussie": 11,
    "Birmanie": 11,
    "Brunei": 11,
    "Cambodge": 11,
    "Chine": 11,
    "Corée du Sud": 11,
    "Fidji": 11,
    "Géorgie": 11,
    "Inde": 11,
    "Indonésie": 11,
    "Iran": 11,
    "Japon": 11,
    "Kazakhstan": 11,
    "Kirghizstan": 11,
    "Kiribati": 11,
    "Laos": 11,
    "Malaisie": 11,
    "Maldives": 11,
    "Îles Marshall": 11,
    "Micronésie": 11,
    "Moldavie": 11,
    "Mongolie": 11,
    "Nauru": 11,
    "Népal": 11,
    "Nouvelle-Zélande": 11,
    "Ouzbékistan": 11,
    "Pakistan": 11,
    "Palaos": 11,
    "Papouasie-Nouvelle-Guinée": 11,
    "Philippines": 11,
    "Russie": 11,
    "Îles Salomon": 11,
    "Samoa": 11,
    "Singapour": 11,
    "Sri Lanka": 11,
    "Tadjikistan": 11,
    "Thaïlande": 11,
    "Timor oriental": 11,
    "Tonga": 11,
    "Turkménistan": 11,
    "Tuvalu": 11,
    "Ukraine": 11,
    "Vanuatu": 11,
    "Viêt Nam": 11,
}


def creer(apps, schema_editor):
    Circonscription = apps.get_model("circonscriptions", "Circonscription")
    PaysFrancaisEtranger = apps.get_model("circonscriptions", "PaysFrancaisEtranger")
    circonscriptions = {}
    for numero in range(1, 12):
        circonscriptions[numero], _ = Circonscription.objects.update_or_create(
            code=f"{DEPARTEMENT_CODE}{numero:02d}",
            defaults={
                "departement_code": DEPARTEMENT_CODE,
                "departement_nom": DEPARTEMENT_NOM,
                "numero": numero,
                "geometrie": None,
            },
        )
    for nom, numero in CIRCONSCRIPTION_PAR_PAYS.items():
        PaysFrancaisEtranger.objects.update_or_create(
            nom=nom, defaults={"circonscription": circonscriptions[numero]}
        )


def supprimer(apps, schema_editor):
    Circonscription = apps.get_model("circonscriptions", "Circonscription")
    PaysFrancaisEtranger = apps.get_model("circonscriptions", "PaysFrancaisEtranger")
    PaysFrancaisEtranger.objects.all().delete()
    Circonscription.objects.filter(departement_code=DEPARTEMENT_CODE).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("circonscriptions", "0003_pays_francais_etranger"),
    ]

    operations = [
        migrations.RunPython(creer, supprimer),
    ]

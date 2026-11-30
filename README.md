# fxhedge : suivi de la couverture de change

Une entreprise qui vend en dollars américains et paie ses fournisseurs en livres sterling ne sait pas combien elle recevra ou paiera en dollars canadiens tant que les taux bougent. Pour limiter ce risque, sa trésorerie signe des contrats à terme et se donne une politique : couvrir par exemple entre 75 % et 100 % de ce qui échoit d'ici trois mois.

Cette application répond à une question : pour chaque devise et chaque échéance, sommes-nous dans la politique ? Elle garde aussi la preuve de la façon dont on est arrivé à la réponse.

- On importe les expositions depuis un fichier CSV. Le fichier est contrôlé ligne par ligne et refusé en entier s'il contient une erreur.
- On saisit les contrats à terme, on peut les annuler avec un motif.
- L'écran principal donne, par devise et par tranche d'échéance, le ratio de couverture, la cible et le montant resté ouvert, valorisé en dollars canadiens aux taux de référence de la Banque centrale européenne.
- Chaque opération est écrite dans un journal que l'on peut vérifier et rejouer.

## Lancer en local

Il faut Python 3.10 ou plus récent, Node.js 20 ou plus récent et `make`.

```bash
make install   # environnement Python et dépendances Node
make seed      # jeu de démonstration, daté à partir d'aujourd'hui
make run       # http://127.0.0.1:8000
```

Si le port 8000 est pris : `make run PORT=8765`. La base est un fichier SQLite, `fxhedge.db`, à la racine. `make help` liste les autres commandes.

Le jeu de démonstration contient dix expositions et sept contrats choisis pour montrer une tranche conforme, une sous-couverte et une sur-couverte.

## Le journal d'audit

L'état de l'application (expositions, contrats, politique, taux) n'est jamais modifié directement. Chaque opération écrit d'abord un événement dans la table `events`, puis une seule fonction, `projector.apply`, applique cet événement aux tables d'état. Les deux écritures sont dans la même transaction.

Cette organisation donne trois garanties vérifiables.

**Contrôles d'intégrité à l'entrée.** Un fichier d'expositions est refusé si une colonne manque, si une devise est inconnue, si un montant est nul ou illisible, si une date n'existe pas, si une référence apparaît deux fois ou a déjà été importée. Le refus liste toutes les lignes en faute, pas seulement la première. Renvoyer le même fichier une seconde fois est refusé aussi, par comparaison de son empreinte SHA-256.

**Chaîne de hachage.** Chaque événement contient l'empreinte du précédent. Modifier ou retirer une ligne du journal casse la chaîne à cet endroit :

```bash
make verify
# Chaîne intacte : 10 événements.
```

**Rejeu.** Le journal est rejoué dans une base vide, puis l'état obtenu est comparé, empreinte contre empreinte, à l'état en service. Un écart signale que quelqu'un a modifié les tables d'état sans passer par le journal, ou que le code de projection a changé de comportement :

```bash
make replay
# Rejeu conforme : 10 événements, même état.
```

Si l'état est abîmé, `make rebuild` l'efface et le reconstruit depuis le journal. Les deux vérifications sont aussi disponibles dans l'onglet Journal et par l'API (`GET /api/audit/verify`, `POST /api/audit/replay`).

## Organisation du code

```
backend/fxhedge/
  journal.py     ajout au journal, chaîne de hachage, vérification
  projector.py   événement -> état ; reconstruction ; essai de rejeu
  ingest.py      lecture et contrôle du CSV d'expositions
  coverage.py    tranches d'échéance, ratios, états, alertes
  rates.py       lecture des taux de la BCE, conversion vers la devise de base
  service.py     les cinq opérations métier
  api.py         API HTTP (FastAPI)
  cli.py         seed, verify, replay, rebuild
backend/tests/   68 tests
frontend/        interface React et TypeScript (Vite)
infrastructure/terraform/   déploiement Azure
azure-pipelines.yml         pipeline Azure DevOps
.github/workflows/ci.yml    le même contrôle pour GitHub
```

Les montants sont manipulés en décimal exact et stockés en texte : un nombre à virgule flottante fausserait les ratios aux bornes de la politique.

## Tests

```bash
make test
make lint
```

Les tests couvrent chaque règle de contrôle du fichier d'import, les bornes des tranches d'échéance (jour 90 contre jour 91), chaque état de couverture à ses bornes, la détection d'une modification du journal et les essais de rejeu, dont la réparation d'un état abîmé.

## Intégration continue et déploiement

Les deux pipelines font la même chose : style et tests Python, vérification des types et construction de l'interface, `terraform validate`, puis un essai de rejeu sur une base neuve (charger le jeu de démonstration, vérifier la chaîne, rejouer). L'image de conteneur n'est construite que si tout le reste passe.

Le dossier `infrastructure/terraform` décrit un groupe de ressources Azure avec une Container App, un serveur PostgreSQL flexible et un espace Log Analytics. L'accès public est désactivé par défaut.

```bash
cd infrastructure/terraform
terraform init
terraform plan -var-file=example.tfvars
```

`docker compose up --build` lance l'application avec PostgreSQL au lieu de SQLite.

## Ce qui a été vérifié, et ce qui ne l'a pas été

Vérifié sur un poste Linux (WSL), Python 3.10 et Node.js 22 : l'installation, les 68 tests, le linter, la construction de l'interface, le chargement du jeu de démonstration, la vérification et le rejeu en ligne de commande et dans le navigateur, le chargement des taux réels depuis le site de la BCE.

Vérifié par le workflow GitHub Actions : les tests sur Python 3.10 et 3.12, l'essai de rejeu sur une base neuve, `terraform fmt` et `terraform validate`, la construction de l'image Docker.

Écrit mais pas exécuté : le démarrage du conteneur et `docker compose`, le fonctionnement avec PostgreSQL, `terraform apply` sur un abonnement Azure, le pipeline Azure DevOps.

## Limites

- **Pas d'authentification.** Le nom de l'opérateur vient d'un en-tête HTTP que le client choisit. Le journal dit donc ce qui a été fait et quand, mais ne prouve pas qui l'a fait. Ne pas exposer l'application telle quelle.
- **Un seul écrivain.** Deux écritures simultanées se disputent le même numéro d'événement ; la seconde échoue au lieu de bifurquer la chaîne, mais elle n'est pas réessayée. D'où l'instance unique dans Terraform.
- **La chaîne ne protège pas contre tout.** Quelqu'un qui peut écrire dans la base peut recalculer toute la chaîne, ou retirer les derniers événements sans être détecté (un test le montre). Il faudrait publier régulièrement la dernière empreinte hors de la base.
- **Valorisation simple.** Le montant ouvert est converti au taux de référence du jour. Les contrats ne sont pas réévalués à leur valeur de marché, et seuls les contrats à terme sont gérés (pas d'options).
- Le fichier de taux d'exemple fourni pour les tests contient des valeurs illustratives, pas des taux réels.

## Licence

MIT

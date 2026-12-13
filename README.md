# HA-incogni-extension

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-orange.svg)](https://github.com/custom-components/hacs)

Integration Home Assistant pour surveiller votre tableau de bord [Incogni](https://incogni.com).

## Fonctionnalités

- **Statistiques du tableau de bord** : demandes terminées, en cours, envoyées et planifiées
- **Vue d’ensemble des brokers** : nombre de brokers par niveau de risque (élevé / moyen / faible)
- **Diagnostic détaillé** : liste des brokers avec leur statut et leur criticité
- **Données à jour** : récupération via l’API GraphQL utilisée par le site Incogni
- **Collecte optimisée** : deux requêtes GraphQL par actualisation, exécutées en parallèle
- **Renouvellement de session** : reconnexion automatique après expiration
- **Plusieurs comptes** : ajoutez autant de comptes Incogni que souhaité
- **Configuration UI** : saisie des identifiants directement dans Home Assistant

## Prérequis

- Home Assistant >= 2023.1.0
- [HACS](https://hacs.xyz/) installé
- Un compte actif sur [incogni.com](https://incogni.com)

## Installation via HACS

1. Ouvrez HACS dans Home Assistant
2. Allez dans **Integrations** puis menu **Custom repositories**
3. Ajoutez l’URL `https://github.com/Turiko313/HA-incogni-extension` (catégorie : Integration)
4. Recherchez **Incogni** et cliquez sur **Télécharger**
5. Redémarrez Home Assistant

## Configuration

1. Allez dans **Paramètres > Appareils et services > Ajouter une intégration**
2. Recherchez **Incogni**
3. Renseignez votre **adresse e-mail** et votre **mot de passe** Incogni
4. (Optionnel) Donnez un **nom de compte** pour identifier l’entrée dans HA
5. Répétez l’opération pour ajouter plusieurs comptes

## Entites creees (par compte)

| Entite | Description |
|---|---|
| `sensor.incogni_completed_requests` | Nombre de demandes terminées (suppressed) |
| `sensor.incogni_in_progress_requests` | Demandes en cours de traitement |
| `sensor.incogni_total_sent_requests` | Total de demandes envoyees |
| `sensor.incogni_scheduled_requests` | Demandes planifiées (monitoring) |
| `sensor.incogni_high_risk_brokers` | Brokers a haut risque |
| `sensor.incogni_medium_risk_brokers` | Brokers a risque moyen |
| `sensor.incogni_low_risk_brokers` | Brokers a faible risque |
| `sensor.incogni_total_brokers` | Total de brokers |
| `sensor.incogni_broker_overview` | Vue complète (attributs : liste détaillée, désactivée par défaut) |

Le capteur de vue d’ensemble conserve le nombre de courtiers et son unité
`brokers` dans l’historique. Depuis la version 1.2.3, les listes `brokers`,
`high_risk`, `medium_risk` et `low_risk` restent disponibles en direct dans les
cartes et les modèles. Home Assistant ne les enregistre plus dans la base de données.

## Exemple de carte Lovelace

```yaml
type: entities
title: Incogni Dashboard
entities:
  - entity: sensor.incogni_mon_compte_completed_requests
  - entity: sensor.incogni_mon_compte_in_progress_requests
  - entity: sensor.incogni_mon_compte_total_sent_requests
  - entity: sensor.incogni_mon_compte_scheduled_requests
  - entity: sensor.incogni_mon_compte_high_risk_brokers
  - entity: sensor.incogni_mon_compte_medium_risk_brokers
  - entity: sensor.incogni_mon_compte_low_risk_brokers
  - entity: sensor.incogni_mon_compte_total_brokers
```

## Architecture technique

L’intégration utilise l’API GraphQL privée d’Incogni (`data.incogni.com/graphql`),
la même que le site officiel. Les données sont récupérées avec deux opérations :

- **BrokerDetails** : statistiques globales (overview, compliance)
- **Brokers** : liste et comptage des brokers par sévérité et statut

L’authentification échange d’abord le jeton de connexion contre le cookie de
session attendu par GraphQL, comme le fait l’application web. Une session
expirée est renouvelée automatiquement.

> Cette API n’est pas documentée publiquement par Incogni et peut donc évoluer.
> Les comptes imposant une validation 2FA à chaque connexion ne sont pas pris en
> charge : Home Assistant affiche alors une erreur explicite pendant la
> configuration.

## Frequence de mise a jour

Les données sont actualisées toutes les **30 minutes**.

## Développement et tests

```bash
python -m pip install -r requirements-test.txt
ruff check .
ruff format --check .
pytest -q
```

## Licence

MIT

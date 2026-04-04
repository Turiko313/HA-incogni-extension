# HA-incogni-extension

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-orange.svg)](https://github.com/custom-components/hacs)

Integration Home Assistant pour surveiller votre tableau de bord [Incogni](https://incogni.com).

## Fonctionnalites

- **Statistiques du tableau de bord** : Completed, In Progress, Total Sent, Scheduled
- **Vue d ensemble des brokers** : nombre de brokers par niveau de risque (high / medium / low)
- **Sensor Broker Overview** : liste complete de tous les brokers avec leur statut et criticite
- **Donnees en temps reel** : recuperation via l API GraphQL d Incogni (identique au site web)
- **Performances optimisees** : executions des requetes asynchrones en parallele pour de meilleures performances
- **Plusieurs comptes** : ajoutez autant de comptes Incogni que souhaite
- **Interface de configuration UI** : saisie securisee des identifiants directement dans Home Assistant

## Pre-requis

- Home Assistant >= 2023.1.0
- [HACS](https://hacs.xyz/) installe
- Un compte actif sur [incogni.com](https://incogni.com)

## Installation via HACS

1. Ouvrez HACS dans Home Assistant
2. Allez dans **Integrations** puis menu **Custom repositories**
3. Ajoutez l URL `https://github.com/Turiko313/HA-incogni-extension` (category : Integration)
4. Recherchez **Incogni** et cliquez sur **Telecharger**
5. Redemarrez Home Assistant

## Configuration

1. Allez dans **Parametres > Appareils et services > Ajouter une integration**
2. Recherchez **Incogni**
3. Renseignez votre **adresse e-mail** et votre **mot de passe** Incogni
4. (Optionnel) Donnez un **nom de compte** pour identifier l entree dans HA
5. Repetez l operation pour ajouter plusieurs comptes

## Entites creees (par compte)

| Entite | Description |
|---|---|
| `sensor.incogni_completed_requests` | Nombre de demandes completees (suppressed) |
| `sensor.incogni_in_progress_requests` | Demandes en cours de traitement |
| `sensor.incogni_total_sent_requests` | Total de demandes envoyees |
| `sensor.incogni_scheduled_requests` | Demandes planifiees (monitoring) |
| `sensor.incogni_high_risk_brokers` | Brokers a haut risque |
| `sensor.incogni_medium_risk_brokers` | Brokers a risque moyen |
| `sensor.incogni_low_risk_brokers` | Brokers a faible risque |
| `sensor.incogni_total_brokers` | Total de brokers |
| `sensor.incogni_broker_overview` | Vue complete (attributs : liste detaillee) |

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

L integration utilise l API GraphQL d Incogni (`data.incogni.com/graphql`), la meme que le site web officiel.
Les donnees sont recuperees via les operations *

- **BrokerDetails** : statistiques globales (overview, compliance)
- **Brokers** : liste et comptage des brokers par severite et statut

L authentification se fait par cookies de session, comme le navigateur.

## Frequence de mise a jour

Les donnees sont actualisees toutes les **30 minutes**.

## Licence

MIT

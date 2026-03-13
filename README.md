# HA-incogni-extension

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-orange.svg)](https://github.com/custom-components/hacs)

Intégration Home Assistant pour surveiller votre tableau de bord [Incogni](https://incogni.com).

## Fonctionnalités

- **Statistiques du tableau de bord** : Completed, In Progress, Total Sent, Scheduled
- **Vue d'ensemble des brokers** : nombre de brokers par niveau de criticité (high / medium / low)
- **Sensor Broker Overview** : liste complète de tous les brokers avec leur statut et criticité
- **Plusieurs comptes** : ajoutez autant de comptes Incogni que souhaité
- **Interface de configuration UI** : saisie sécurisée des identifiants directement dans Home Assistant

## Pré-requis

- Home Assistant ≥ 2023.1.0
- [HACS](https://hacs.xyz/) installé
- Un compte actif sur [incogni.com](https://incogni.com)

## Installation via HACS

1. Ouvrez HACS dans Home Assistant
2. Allez dans **Intégrations** → menu **⋮** → **Custom repositories**
3. Ajoutez l'URL `https://github.com/Turiko313/HA-incogni-extension` (category : Integration)
4. Recherchez **Incogni** et cliquez sur **Télécharger**
5. Redémarrez Home Assistant

## Configuration

1. Allez dans **Paramètres → Appareils et services → Ajouter une intégration**
2. Recherchez **Incogni**
3. Renseignez votre **adresse e-mail** et votre **mot de passe** Incogni
4. (Optionnel) Donnez un **nom de compte** pour identifier l'entrée dans HA
5. Répétez l'opération pour ajouter plusieurs comptes

## Entités créées (par compte)

| Entité | Description |
|---|---|
| `sensor.incogni_<compte>_completed_requests` | Nombre de demandes complétées |
| `sensor.incogni_<compte>_in_progress_requests` | Demandes en cours |
| `sensor.incogni_<compte>_total_sent_requests` | Total de demandes envoyées |
| `sensor.incogni_<compte>_scheduled_requests` | Demandes planifiées |
| `sensor.incogni_<compte>_high_risk_brokers` | Brokers à haute criticité |
| `sensor.incogni_<compte>_medium_risk_brokers` | Brokers à criticité moyenne |
| `sensor.incogni_<compte>_low_risk_brokers` | Brokers à faible criticité |
| `sensor.incogni_<compte>_total_brokers` | Total de brokers |
| `sensor.incogni_<compte>_broker_overview` | Vue complète (attributs : liste détaillée) |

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
```

## Fréquence de mise à jour

Les données sont actualisées toutes les **30 minutes** pour respecter les limites de l'API Incogni.

## Licence

MIT

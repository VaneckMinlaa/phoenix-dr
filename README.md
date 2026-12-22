# phoenix-dr

**Détruire un cluster Kubernetes, le reconstruire ailleurs et prouver que les données sont revenues.**

Une sauvegarde jamais restaurée n'est qu'une hypothèse. phoenix-dr automatise la reprise complète d'une application et de ses données sur un cluster neuf, vérifie leur intégrité et produit un rapport chiffré à chaque test.

> **État : conception.** Le cahier des charges est rédigé, le développement n'a pas commencé.

Le besoin, les exigences et les critères de réussite sont dans le [cahier des charges](docs/cahier-des-charges.md).

## Architecture prévue

```mermaid
flowchart LR
    subgraph principal[Cluster principal]
        app[Forgejo] --> db[(PostgreSQL)]
        app --> vol[(Fichiers)]
    end
    db -->|journaux en continu| s3[(Stockage S3<br/>verrouillé)]
    vol -->|Velero, planifié| s3
    panne{{Destruction<br/>du cluster}} -.-> principal
    subgraph secours[Cluster de secours]
        rest[Forgejo restauré]
    end
    ansible[Ansible] -->|crée et restaure| secours
    s3 --> rest
    rest --> verif[Contrôles<br/>d'intégrité]
    verif --> rapport[Rapport<br/>RTO et RPO]
```

## Les deux mesures qui comptent

- **RTO** : temps entre la panne et le retour du service.
- **RPO** : durée des données perdues avant la panne.

| Indicateur | Cible | Mesuré |
| --- | --- | --- |
| RTO après perte totale du cluster | Moins de 30 min | À venir |
| RPO de la base de données | Moins de 5 min | À venir |
| RPO des fichiers | Moins de 1 h | À venir |
| Restaurations réussies de suite | 5 sur 5 | À venir |

## Sinistres à simuler

| Sinistre | Ce qu'il vérifie |
| --- | --- |
| Table supprimée par erreur | Le retour à un instant précis |
| Cluster entièrement détruit | La reprise complète sur un cluster neuf |
| Tentative d'effacement des sauvegardes | La protection contre un compte compromis |
| Dernière sauvegarde inutilisable | La détection et le recours à la précédente |

## Choix techniques

| Choix | Raison |
| --- | --- |
| CloudNativePG pour la base | Archivage continu et retour à un instant choisi |
| Velero pour les fichiers et les objets Kubernetes | Restauration possible sur un autre cluster |
| S3 avec verrouillage des objets | Une version protégée ne peut pas être effacée avant la fin du délai |
| Ansible pour la reprise | Une seule commande et une procédure lisible |

## Feuille de route

- [x] Cahier des charges
- [ ] Application installée et choix techniques validés
- [ ] Sauvegardes externes et protégées
- [ ] Reprise complète en une commande
- [ ] Quatre sinistres joués et mesurés
- [ ] Vidéo de démonstration

## Auteur

Vaneck Minla'a Dongmo Mintidem, étudiant ingénieur à l'Université de Technologie de Troyes, orienté DevOps et Cloud.

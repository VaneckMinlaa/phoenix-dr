# phoenix-dr

**Détruire un cluster Kubernetes, le reconstruire ailleurs et prouver que les données sont revenues.**

Une sauvegarde jamais restaurée n'est qu'une hypothèse. phoenix-dr automatise la reprise complète d'une application et de ses données sur un cluster neuf, vérifie leur intégrité et produit un rapport chiffré à chaque test.

> **État : développé et testé en local.** Il reste à rejouer les tests de stockage sur Amazon S3 et à faire exécuter la procédure par une autre personne.

## Résultats

Valeurs maximales de cinq pertes totales d'affilée, le 30 décembre 2026, avec 12 Mo de données de test et un stockage local.

| Indicateur | Cible | Mesuré |
| --- | --- | --- |
| RTO après perte totale du cluster | Moins de 30 min | **2 min 58 s** |
| RPO de la base de données | Moins de 5 min | **33 s** |
| RPO des fichiers | Moins de 1 h | **2 min 18 s**, jusqu'à 30 min en service normal |
| Restaurations réussies de suite | 5 sur 5 | **5 sur 5** |

- **RTO** : temps entre la panne et le retour du service, contrôles compris.
- **RPO** : durée des données perdues avant la panne.

Le détail de chaque test, avec ses preuves et ses limites, est dans le [procès-verbal de recette](docs/recette.md).

## Essayer

Seul Docker est nécessaire, avec 8 Go de mémoire disponibles. Sous Windows PowerShell, remplacer `./phoenix` par `.\phoenix.ps1`.

```bash
./phoenix init       # crée les coffres de secrets
./phoenix storage    # crée le stockage S3 protégé, hors des clusters
./phoenix install    # installe Forgejo, PostgreSQL et les sauvegardes
```

Puis provoquer la perte totale du cluster et la réparer :

```bash
./phoenix disaster   # détruit le cluster et ses données, après confirmation
./phoenix recover    # reconstruit tout, contrôle et affiche le rapport
```

La procédure complète est dans le [guide d'exploitation](docs/exploitation.md).

## Architecture

```mermaid
flowchart LR
    subgraph principal[Cluster principal]
        app[Forgejo] --> db[(PostgreSQL)]
        app --> vol[(Fichiers)]
    end
    db -->|journaux en continu| s3[(Stockage S3<br/>verrouillé)]
    vol -->|Velero, toutes les 30 min| s3
    panne{{Destruction<br/>du cluster}} -.-> principal
    subgraph secours[Cluster de secours]
        rest[Forgejo restauré]
    end
    ansible[Ansible] -->|crée et restaure| secours
    s3 --> rest
    rest --> verif[Contrôles<br/>d'intégrité]
    verif --> rapport[Rapport<br/>RTO et RPO]
```

| Choix | Raison |
| --- | --- |
| CloudNativePG pour la base | Archivage continu et retour à un instant choisi |
| Velero pour les fichiers et les objets Kubernetes | Restauration possible sur un autre cluster |
| Compte de reprise en lecture seule | Une reprise ne peut pas abîmer les sauvegardes |
| S3 avec verrouillage des objets | Une version protégée ne peut pas être effacée avant la fin du délai |
| Ansible pour la reprise | Une seule commande et une procédure lisible |

Les autres décisions et les limites connues sont dans les [choix techniques](docs/choix-techniques.md).

## Sinistres simulés

| Sinistre | Commande | Ce qu'il prouve |
| --- | --- | --- |
| Table supprimée par erreur | `./phoenix scenario table-supprimee` | Le retour à un instant précis |
| Cluster entièrement détruit | `./phoenix scenario perte-totale` | La reprise complète sur un cluster neuf |
| Tentative d'effacement des sauvegardes | `./phoenix scenario effacement` | La protection contre un compte compromis |
| Dernière sauvegarde inutilisable | `./phoenix scenario sauvegarde-inutilisable` | La détection et le recours à la précédente |

## Organisation du dépôt

| Dossier | Contenu |
| --- | --- |
| `ansible/` | Installation et reprise |
| `config/` | Réglages et versions figées |
| `docs/` | Cahier des charges, guide, choix techniques, recette et preuves |
| `infra/` | Stockage protégé avec Terraform, en local et sur AWS |
| `src/`, `tests/` | Sélection des sauvegardes, contrôles, rapports et sinistres |
| `tools/` | Image contenant tous les outils, et contrôles de qualité |

Contrôles sans cluster, identiques en local et sur GitHub : `./phoenix shell bash tools/check.sh`.

## Auteur

Vaneck Minla'a Dongmo Mintidem, étudiant ingénieur à l'Université de Technologie de Troyes, orienté DevOps et Cloud.

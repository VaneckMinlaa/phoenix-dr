# Cahier des charges : phoenix-dr

**Reprise après sinistre Kubernetes, testée et mesurée**

## Identification du document

| Rubrique | Contenu |
| --- | --- |
| Référence | CDC-PHOENIX-DR |
| Version | 2.0 |
| Date | 22 décembre 2026 |
| Statut | À valider |
| Auteur et porteur | Vaneck Minla'a Dongmo Mintidem |
| Nature | Projet personnel, à visée professionnelle |
| Dépôt | [github.com/VaneckMinlaa/phoenix-dr](https://github.com/VaneckMinlaa/phoenix-dr) |
| Période visée | 15 février – 14 mars 2027 |
| Charge estimée | 60 heures |
| Budget | 5 € au maximum, pour le stockage S3 |

### Historique des versions

| Version | Date | Modification |
| --- | --- | --- |
| 1.0 | 22 décembre 2026 | Première rédaction |
| 2.0 | 22 décembre 2026 | Version formelle : acteurs, architecture, contraintes, recette, exploitation et validation |

### Conventions

- **EF** : exigence fonctionnelle. **ENF** : exigence non fonctionnelle. **RC** : test de recette.
- **Obligatoire** : sans elle, le projet n'est pas accepté. **Souhaitable** : réalisée si le planning le permet.
- « Doit » exprime une obligation.

## 1. Présentation du projet

### 1.1 Contexte

Posséder des sauvegardes ne prouve pas qu'on sait repartir. Selon le rapport 2026 de Veeam, 90 % des organisations se disent capables de récupérer après une cyberattaque, mais [moins d'une victime de rançongiciel sur trois](https://cloudsecurityalliance.org/articles/cloud-disaster-recovery-vs-ransomware-the-cyber-resilience-gap) y est réellement parvenue. Veeam vend des solutions de sauvegarde : ces chiffres sont à lire avec prudence.

Les attaquants visent aussi les sauvegardes. Un compte administrateur compromis ne doit donc pas suffire à les effacer.

### 1.2 Problématique

Comment prouver, par des tests répétés et mesurés, qu'une application et ses données peuvent être reconstruites après la perte totale de leur cluster ?

### 1.3 Objectifs

- **Objectif général :** reconstruire l'application sur un cluster neuf et produire une preuve chiffrée.
- **O1 :** rétablir le service en moins de 30 minutes (RTO).
- **O2 :** perdre moins de 5 minutes de données dans la base et moins d'une heure de fichiers (RPO).
- **O3 :** réussir cinq restaurations de suite.

## 2. Périmètre

**Inclus :** application Forgejo avec base et fichiers, deux clusters locaux, sauvegarde externe protégée, reprise automatisée, contrôles et rapport.

**Exclu :** bascule instantanée entre deux sites actifs, reprise du réseau d'une entreprise, recherche de logiciels malveillants et plan de continuité d'activité complet.

## 3. Acteurs

| Acteur | Rôle | Droits |
| --- | --- | --- |
| Utilisateur de l'application | Crée des dépôts et des données de test | Compte Forgejo |
| Responsable de la reprise | Déclenche la reprise et valide le rapport | Clusters, lecture des sauvegardes, secrets de reprise |
| Service de sauvegarde | Écrit les sauvegardes | Écriture dans le stockage, sans droit de lever la protection |
| Administrateur du stockage | Crée le stockage et règle la protection | Compte AWS, séparé du service de sauvegarde |
| Attaquant simulé | Tente d'effacer les sauvegardes | Identifiants volés du service de sauvegarde |

Le porteur du projet assure les rôles humains. Les identifiants techniques restent séparés.

## 4. Cas d'utilisation

| N° | Cas | Déroulement attendu |
| --- | --- | --- |
| CU-01 | Annuler une erreur humaine | La base est restaurée juste avant la suppression d'une table |
| CU-02 | Reprendre après une perte totale | Une commande recrée le cluster, restaure et vérifie |
| CU-03 | Résister à une attaque | Les versions protégées restent disponibles |
| CU-04 | Repartir malgré une sauvegarde inutilisable | La défaillance est détectée et la sauvegarde précédente est utilisée |
| CU-05 | Tester régulièrement | Un test planifié produit un rapport et alerte en cas d'échec |

## 5. Exigences fonctionnelles

| N° | Exigence | Priorité | Critère d'acceptation |
| --- | --- | --- | --- |
| EF-01 | La base doit être sauvegardée en continu | Obligatoire | Restauration possible à un instant choisi |
| EF-02 | Les fichiers et les objets Kubernetes doivent être sauvegardés | Obligatoire | Une sauvegarde réussie toutes les 30 minutes |
| EF-03 | Les sauvegardes doivent être stockées hors du cluster | Obligatoire | Elles restent lisibles après sa destruction |
| EF-04 | Une version protégée ne doit pas pouvoir être effacée | Obligatoire | La suppression définitive est refusée au service de sauvegarde |
| EF-05 | Une seule commande doit lancer toute la reprise | Obligatoire | Aucune autre action avant le rapport |
| EF-06 | L'intégrité doit être vérifiée | Obligatoire | Comptages, sommes de contrôle et clonage d'un dépôt restauré réussis |
| EF-07 | Chaque reprise doit produire un rapport | Obligatoire | Date, sauvegarde utilisée, RTO, RPO, contrôles et résultat |
| EF-08 | Une sauvegarde inutilisable doit être détectée | Obligatoire | La reprise utilise la précédente et le signale |
| EF-09 | Un test doit être planifié chaque semaine | Souhaitable | E-mail au responsable en cas d'échec ou d'absence de test depuis 8 jours |

## 6. Exigences non fonctionnelles

| N° | Domaine | Exigence |
| --- | --- | --- |
| ENF-01 | Performance | RTO inférieur à 30 minutes après perte totale |
| ENF-02 | Données | RPO de la base inférieur à 5 minutes |
| ENF-03 | Données | RPO des fichiers inférieur à 1 heure |
| ENF-04 | Sécurité | Sauvegardes chiffrées pendant le transfert et au repos |
| ENF-05 | Sécurité | Secrets de reprise conservés hors du cluster et testés à chaque reprise |
| ENF-06 | Sécurité | Aucun secret en clair dans le dépôt |
| ENF-07 | Sécurité | Identifiants séparés pour écrire les sauvegardes et administrer le stockage |
| ENF-08 | Fiabilité | Cinq reprises réussies de suite |
| ENF-09 | Coût | 5 € au maximum, avec alerte dès 3 € |
| ENF-10 | Maintenabilité | Procédure utilisable par une personne qui ne connaît pas le projet |

## 7. Architecture

```mermaid
flowchart LR
    subgraph P[Cluster principal]
        app[Forgejo] --> db[(PostgreSQL)]
        app --> vol[(Fichiers)]
    end
    db -->|journaux en continu| s3[(S3 protégé)]
    vol -->|toutes les 30 min| s3
    ans[Ansible] -->|crée et restaure| S
    subgraph S[Cluster de secours]
        rest[Forgejo restauré]
    end
    s3 --> rest
    rest --> ver[Contrôles]
    ver --> rap[Rapport RTO et RPO]
```

| Composant | Rôle | Raison du choix |
| --- | --- | --- |
| Forgejo | Application de démonstration | Combine une base et de vrais fichiers |
| CloudNativePG | Gérer et sauvegarder PostgreSQL | Archivage continu et retour à un instant choisi |
| Velero | Sauvegarder fichiers et objets Kubernetes | Restauration possible sur un autre cluster |
| Amazon S3 avec Object Lock | Protéger les sauvegardes | Suppression refusée pendant la durée fixée |
| Terraform | Créer le stockage | Réglages de protection relus et versionnés |
| Ansible | Enchaîner la reprise | Une commande et une procédure lisible |
| k3d | Fournir les deux clusters | Destruction et création rapides |

Les versions sont figées au jalon J1 et inscrites dans le dépôt.

### Politique de sauvegarde

| Données | Fréquence | Conservation |
| --- | --- | --- |
| Journaux PostgreSQL | En continu, au plus tard chaque minute s'il y a eu des écritures | 7 jours |
| Base complète | Chaque jour | 7 jours |
| Fichiers et objets Kubernetes | Toutes les 30 minutes | 48 heures |

La protection Object Lock dure un jour pendant les essais. Le mode Governance est utilisé d'abord. Le mode Compliance, que même l'administrateur ne peut pas lever, n'est testé qu'une fois.

### Gestion des secrets

- Les secrets nécessaires à la reprise sont chiffrés avec Ansible Vault.
- Le mot de passe du coffre est conservé dans un gestionnaire de mots de passe, avec une copie hors ligne.
- Le mot de passe de chiffrement par défaut de Velero est remplacé avant la première sauvegarde.
- Aucun secret n'est lu dans l'ancien cluster pendant une reprise.

### Mesure du RPO et du RTO

- Un programme écrit un enregistrement numéroté et daté toutes les dix secondes dans la base, et un fichier témoin chaque minute.
- Le **RPO** est l'écart entre la panne et le dernier élément restauré.
- Le **RTO** est l'écart entre la panne et la première réponse correcte de l'application, après les contrôles.

## 8. Contraintes, hypothèses et prérequis

- **Contraintes :** budget de 5 €, un seul contributeur, clusters sur un seul PC.
- **Limite :** les deux clusters partagent la même machine. Le projet simule la perte du cluster, pas celle du matériel.
- **Hypothèse 1 :** le compte AWS permet d'utiliser Object Lock.
- **Hypothèse 2 :** la connexion Internet permet de restaurer les données de test dans le délai visé.
- **Données :** uniquement fictives, 1 Go au maximum.

| Prérequis | Minimum | Recommandé |
| --- | --- | --- |
| Mémoire du PC | 16 Go, un cluster actif à la fois | 32 Go, deux clusters actifs |
| Espace disque libre | 40 Go | 80 Go |
| Système | Linux, ou Windows avec WSL 2 | Fedora ou Ubuntu |
| Logiciels | Docker, k3d, kubectl, Helm, Terraform, Ansible, Velero | Versions figées dans la documentation |
| Comptes | GitHub et AWS | Compte AWS personnel avec alerte de budget |

## 9. Recette

| N° | Exigences | Test | Résultat attendu |
| --- | --- | --- | --- |
| RC-01 | EF-01 | **Sinistre 1 :** supprimer une table, puis restaurer l'instant précédent | Table et données présentes |
| RC-02 | EF-02, EF-03, EF-05, EF-06, EF-07 | **Sinistre 2 :** détruire le cluster principal, puis lancer la reprise | Service rétabli, contrôles réussis, rapport produit |
| RC-03 | EF-04, ENF-07 | **Sinistre 3 :** effacer une version protégée avec les identifiants du service de sauvegarde | Suppression refusée, version restaurable |
| RC-04 | EF-08 | **Sinistre 4 :** rendre la dernière sauvegarde inutilisable, avec une copie de test | Défaillance signalée, reprise depuis la précédente |
| RC-05 | EF-09 | Provoquer l'échec d'un test planifié, puis suspendre la planification | E-mail reçu dans les deux cas |
| RC-06 | ENF-01, ENF-02, ENF-03, ENF-08 | Répéter cinq fois la perte totale | Cinq réussites, RTO et RPO sous les cibles |
| RC-07 | ENF-04, ENF-06 | Contrôler le chiffrement du stockage et le contenu du dépôt | Aucun écart |
| RC-08 | ENF-05 | Reprendre depuis un poste sans accès à l'ancien cluster | Reprise réussie avec les seuls secrets externes |
| RC-09 | ENF-09 | Relever la dépense et tester l'alerte de budget | Dépense sous 5 €, alerte reçue |
| RC-10 | ENF-10 | Faire exécuter la procédure par une autre personne | Reprise réussie sans aide |

## 10. Indicateurs

| Indicateur | Cible | Méthode de mesure |
| --- | --- | --- |
| RTO | Moins de 30 minutes | Valeur maximale des cinq reprises |
| RPO de la base | Moins de 5 minutes | Dernier enregistrement restauré |
| RPO des fichiers | Moins de 1 heure | Dernier fichier témoin restauré |
| Contrôles d'intégrité | 100 % réussis | Rapport de chaque reprise |
| Reprises réussies de suite | 5 sur 5 | Résultat de RC-06 |

## 11. Livrables et planning

| Jalon | Livrables | Charge | Date visée |
| --- | --- | --- | --- |
| J1 | Application installée, volumes et Object Lock validés, versions figées | 12 h | 21 février 2027 |
| J2 | Sauvegardes externes, chiffrées et protégées | 16 h | 28 février 2027 |
| J3 | Reprise complète en une commande, contrôles et rapport | 20 h | 7 mars 2027 |
| J4 | Quatre sinistres, cinq reprises, documentation et vidéo de moins de deux minutes | 12 h | 14 mars 2027 |

## 12. Exploitation

| Opération | Procédure à fournir |
| --- | --- |
| Installer | Créer le stockage, le cluster, l'application, puis les sauvegardes |
| Contrôler chaque jour | Vérifier l'âge et le résultat de la dernière sauvegarde |
| Reprendre | Procédure pas à pas, avec critères pour déclencher la reprise |
| Revenir à la normale | Rétablir les sauvegardes depuis le nouveau cluster avant de le déclarer principal |
| Renouveler les secrets | Remplacer, puis valider par une reprise de test |
| Arrêter et supprimer | Attendre la fin de la protection, vider le stockage, puis détruire les ressources |

## 13. Risques

| Risque | Probabilité | Impact | Réponse |
| --- | --- | --- | --- |
| Velero ne sauvegarde pas les fichiers des volumes `hostPath`, type utilisé par défaut dans k3d | Forte | Fort | Choisir un autre type de volume et le valider à J1 |
| Décalage entre la base et les fichiers restaurés | Forte | Moyen | Mesurer l'écart et contrôler la cohérence de chaque dépôt |
| Protection trop longue, donc objets facturés | Moyenne | Moyen | Un jour au maximum pendant les essais |
| Perte du mot de passe du coffre | Faible | Fort | Copie hors ligne, testée à chaque reprise |
| Object Lock indisponible dans le compte étudiant | Moyenne | Fort | Vérifier à J1, sinon utiliser un compte personnel |
| Mémoire insuffisante pour deux clusters | Moyenne | Moyen | Détruire le premier avant de créer le second |
| Retard dû au stage | Forte | Moyen | Reporter EF-09, seule exigence souhaitable |

## 14. Conditions de validation

Le projet est accepté si les trois conditions suivantes sont réunies :

1. Tous les tests liés à une exigence obligatoire sont réussis, avec leur preuve dans le dépôt.
2. Les indicateurs sont mesurés et publiés, même si une cible n'est pas atteinte. Tout écart est expliqué.
3. Une personne extérieure au projet peut l'installer en suivant uniquement la documentation.

Toute modification du périmètre ou d'une exigence obligatoire donne lieu à une nouvelle version de ce document.

| Rôle | Nom | Date | Décision |
| --- | --- | --- | --- |
| Porteur du projet | Vaneck Minla'a Dongmo Mintidem | À compléter | À compléter |
| Relecteur technique | À désigner | À compléter | À compléter |

## 15. Points ouverts

| N° | Question | Échéance |
| --- | --- | --- |
| 1 | Quelle licence pour le code ? | J1 |
| 2 | Compte AWS étudiant ou personnel ? | J1 |
| 3 | Qui exécutera la procédure pour RC-10 ? | J3 |

## Annexe A. Glossaire

| Terme | Définition |
| --- | --- |
| RTO | Temps entre la panne et le retour du service |
| RPO | Durée des données perdues avant la panne |
| PITR | Restauration d'une base à un instant choisi |
| WAL | Journaux de PostgreSQL qui permettent de rejouer les écritures |
| Object Lock | Protection S3 qui empêche d'effacer une version pendant une durée fixée |
| Somme de contrôle | Valeur calculée sur un fichier pour vérifier qu'il n'a pas changé |
| IaC | Infrastructure décrite et créée par du code |

## Annexe B. Références

- [Cloud Security Alliance : reprise cloud face aux rançongiciels](https://cloudsecurityalliance.org/articles/cloud-disaster-recovery-vs-ransomware-the-cyber-resilience-gap)
- [CNCF : trois scénarios de reprise Kubernetes reproductibles](https://www.cncf.io/blog/2026/09/10/kubernetes-disaster-recovery-guidance-from-three-reproducible-failure-scenarios/)

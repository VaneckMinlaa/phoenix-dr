# Cahier des charges : phoenix-dr

**Reprise après sinistre Kubernetes, testée et mesurée**

| | |
| --- | --- |
| Porteur | Vaneck Minla'a Dongmo Mintidem |
| Version | 1.0, 22 décembre 2026 |
| Période visée | 15 février – 14 mars 2027 |
| Budget | 5 € au maximum pour le stockage S3, avec alerte de budget |

## 1. Contexte et besoin

Avoir des sauvegardes ne prouve pas qu'on sait repartir. Selon le rapport 2026 de Veeam, 90 % des organisations se disent capables de récupérer après une cyberattaque, mais [moins d'une victime de rançongiciel sur trois](https://cloudsecurityalliance.org/articles/cloud-disaster-recovery-vs-ransomware-the-cyber-resilience-gap) y est réellement parvenue. Veeam vend des solutions de sauvegarde, ces chiffres sont donc à lire avec prudence.

Les attaquants visent aussi les sauvegardes elles-mêmes. Il faut donc une copie qu'un compte administrateur compromis ne peut pas effacer, et des restaurations testées régulièrement.

## 2. Objectif

Reconstruire une application et ses données sur un nouveau cluster après la destruction complète du premier, puis prouver par un rapport la durée de reprise et la quantité de données perdues.

Deux mesures guident le projet :

- **RTO** : temps entre la panne et le retour du service.
- **RPO** : durée des données perdues avant la panne.

## 3. Périmètre

**Inclus :** une application avec base de données et fichiers (Forgejo), deux clusters locaux, la sauvegarde externe protégée, la restauration automatisée et le rapport de test.

**Exclu :** la bascule instantanée entre deux sites actifs, la reprise du réseau d'une entreprise et l'analyse de logiciels malveillants.

## 4. Exigences fonctionnelles

| N° | Exigence | Priorité | Critère d'acceptation |
| --- | --- | --- | --- |
| F1 | Sauvegarder la base en continu | Obligatoire | Restauration possible à un instant choisi |
| F2 | Sauvegarder les fichiers et les objets Kubernetes | Obligatoire | Sauvegarde planifiée et réussie |
| F3 | Stocker hors du cluster | Obligatoire | Les sauvegardes survivent à la destruction du cluster |
| F4 | Empêcher l'effacement | Obligatoire | La suppression définitive d'une version protégée est refusée |
| F5 | Restaurer sur un cluster neuf | Obligatoire | Une seule commande lance toute la reprise |
| F6 | Vérifier l'intégrité | Obligatoire | Comptages, sommes de contrôle et lecture d'un dépôt Git restauré |
| F7 | Produire un rapport | Obligatoire | RTO, RPO, contrôles et résultat final dans un fichier daté |
| F8 | Tester régulièrement | Souhaitable | Test planifié, avec alerte en cas d'échec |

## 5. Exigences techniques

| N° | Exigence |
| --- | --- |
| T1 | Stockage S3 avec versions et verrouillage des objets (Object Lock) |
| T2 | Sauvegardes chiffrées |
| T3 | Compte de sauvegarde sans droit de lever le verrouillage |
| T4 | Clés et secrets nécessaires à la reprise conservés hors du cluster |
| T5 | Procédure écrite, utilisable sans connaître le projet |
| T6 | Bucket créé par Terraform, reprise pilotée par Ansible |

**Outils :** k3d, Terraform, Ansible, CloudNativePG, Velero, Amazon S3, Prometheus.

## 6. Scénarios de sinistre

| Scénario | Résultat attendu |
| --- | --- |
| Suppression accidentelle d'une table | Retour à l'instant précédant l'erreur |
| Destruction complète du cluster | Service rétabli sur le cluster de secours |
| Tentative d'effacement des sauvegardes | Version protégée toujours restaurable |
| Sauvegarde récente inutilisable | Détection, puis reprise depuis la précédente |

Pour mesurer le RPO, un programme écrit un enregistrement numéroté et daté toutes les dix secondes. Le dernier numéro restauré donne la perte exacte.

## 7. Indicateurs

Les cibles seront comparées aux mesures réelles à la fin du projet.

| Indicateur | Cible |
| --- | --- |
| RTO après perte totale du cluster | Moins de 30 minutes |
| RPO de la base de données | Moins de 5 minutes |
| RPO des fichiers | Moins de 1 heure |
| Contrôles d'intégrité réussis | 100 % |
| Restaurations réussies de suite | 5 sur 5 |

## 8. Livrables

- Code Terraform du stockage et playbooks Ansible
- Configuration des sauvegardes de la base et des fichiers
- Scripts de sinistre et de vérification
- Procédure de reprise pas à pas
- Rapports des cinq tests
- README et vidéo de démonstration de moins de deux minutes

## 9. Planning

| Jalon | Contenu | Date visée |
| --- | --- | --- |
| J1 | Application installée, choix techniques validés | 21 février |
| J2 | Sauvegardes externes et protégées | 28 février |
| J3 | Reprise complète en une commande | 7 mars |
| J4 | Quatre sinistres joués, mesures, documentation et vidéo | 14 mars |

## 10. Risques

| Risque | Réponse prévue |
| --- | --- |
| Velero ne sauvegarde pas les fichiers des volumes `hostPath`, type utilisé par défaut dans k3d | Choisir un autre type de volume et le valider au J1 |
| Décalage entre la base et les fichiers restaurés | Mesurer l'écart et contrôler la cohérence après chaque reprise |
| Verrouillage trop long : objets impossibles à supprimer et facturés | Durée d'un jour en test, mode Governance avant le mode Compliance |
| Clé de déchiffrement perdue avec le cluster | Copie séparée, vérifiée à chaque test |
| Droits limités dans un compte AWS étudiant | Vérifier Object Lock dès le J1 ; sinon compte personnel avec alerte de budget |

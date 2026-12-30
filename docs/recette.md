# Procès-verbal de recette

Version testée : 1.0.0, le 30 décembre 2026, sur un PC Windows 11 avec Docker Desktop (16 cœurs logiques, 14 Go de mémoire pour Docker). Les sauvegardes sont dans le stockage S3 local décrit dans les [choix techniques](choix-techniques.md).

## Bilan

Tous les tests réalisables sans compte AWS ni seconde personne sont réussis. **Deux tests restent à faire : RC-09 et RC-10.** Selon les conditions de validation du cahier des charges, le projet n'est donc pas encore accepté : RC-10 porte sur une exigence obligatoire.

| N° | Test | Résultat | Preuve |
| --- | --- | --- | --- |
| RC-01 | Table supprimée, puis instant précédent restauré | Réussi | [Rapport](preuves/rc-01.md) |
| RC-02 | Cluster détruit, puis reprise en une commande | Réussi | [Rapport](preuves/rc-02.md) |
| RC-03 | Effacement avec les identifiants du service de sauvegarde | Réussi en local, à rejouer sur AWS | [Rapport](preuves/rc-03.md) |
| RC-04 | Dernière sauvegarde inutilisable | Réussi | [Rapport](preuves/rc-04.md) et [reprise](preuves/rc-04-reprise.md) |
| RC-05 | Alertes du test planifié | Réussi avec une messagerie d'essai | [Rapport](preuves/rc-05.md) |
| RC-06 | Cinq pertes totales de suite | Réussi, 5 sur 5 | [Tableau](preuves/rc-06.md) |
| RC-07 | Chiffrement du stockage et contenu du dépôt | Réussi en local, à rejouer sur AWS | [Rapport](preuves/rc-07.md) |
| RC-08 | Reprise depuis un poste neuf | Réussi, avec la réserve ci-dessous | [Rapport](preuves/rc-08.md) |
| RC-09 | Dépense et alerte de budget | **À faire** : demande un compte AWS | Configuration testée par simulation |
| RC-10 | Procédure exécutée par une autre personne | **À faire** : personne à désigner | [Guide à suivre](exploitation.md) |

## Mesures

Valeurs maximales des cinq pertes totales de RC-06.

| Indicateur | Cible | Mesuré | Verdict |
| --- | --- | --- | --- |
| RTO | Moins de 30 min | 2 min 58 s | Atteinte |
| RPO de la base | Moins de 5 min | 33 s | Atteinte |
| RPO des fichiers | Moins de 1 h | 2 min 18 s | Atteinte |
| Contrôles d'intégrité | 100 % réussis | 30 sur 30 | Atteinte |
| Reprises réussies de suite | 5 sur 5 | 5 sur 5 | Atteinte |

### Comment lire ces chiffres

- **Le RPO des fichiers est favorable.** Chaque panne survient peu après une sauvegarde, car la reprise précédente vient d'en prendre une. En service normal, il faut compter jusqu'à 30 minutes, plus la durée de la sauvegarde. Une reprise réussie d'une campagne antérieure l'a mesuré à 23 min 48 s.
- **Le RTO dépend de la taille des données et de la connexion.** Les données de test pèsent environ 12 Mo, et les images de conteneurs sont téléchargées à chaque reprise. Avec 1 Go de données ou une connexion lente, il sera plus long.
- **Le stockage est sur la même machine.** Avec Amazon S3, le téléchargement des sauvegardes s'ajoute au RTO.

## Écarts et réserves

- **AWS (RC-03, RC-07, RC-09) :** aucun compte n'était disponible. Le comportement d'Object Lock a été vérifié sur RustFS. Le code Terraform pour AWS passe ses quatre tests avec un fournisseur simulé, ce qui ne remplace pas un essai réel.
- **RC-05 :** les deux e-mails ont été reçus par un serveur d'essai. L'envoi vers une vraie adresse demande un compte SMTP.
- **RC-08 :** la reprise a été lancée depuis un nouveau clone du dépôt, dans un dossier personnel vide, avec le seul coffre de reprise et son mot de passe. L'ancien cluster était détruit. Le test a toutefois eu lieu sur le même PC.
- **Mode Compliance :** essayé sur un seul objet, protégé une minute, comme le prévoit la politique de sauvegarde.

## Défauts trouvés par les tests, puis corrigés

| Défaut | Révélé par | Correction |
| --- | --- | --- |
| Restauration déclarée en échec alors que les fichiers étaient revenus | Premier exercice | Le compte de reprise peut déposer les journaux de Velero, et rien d'autre |
| Après un succès, la reprise recommençait avec une sauvegarde plus ancienne | RC-04 | La condition d'arrêt est évaluée à chaque tour |
| De bonnes sauvegardes rejetées à cause d'une perte antérieure | RC-06, échec à la cinquième reprise | Inventaire des dépôts sauvegardé avec les fichiers |
| Toutes les sauvegardes de fichiers refusées, bien qu'intactes, quand le dépôt Kopia attendait un regroupement | RC-08, premier essai en échec | Fichiers lus par Kopia en [lecture seule](choix-techniques.md#kopia-lit-les-fichiers-sans-passer-par-velero) |

Le dernier défaut était le plus grave : il ne se produisait qu'une panne sur quinze environ, et cinq reprises réussies de suite ne l'avaient pas montré. Le correctif a été vérifié sur le stockage resté dans l'état fautif, puis toute la recette réalisable a été rejouée.

Une première campagne a aussi été interrompue par la mise en veille du PC pendant une restauration. L'application est revenue intacte, mais la mesure du RTO était faussée : cette campagne n'est pas comptée.

## Rejouer la recette

```bash
./phoenix scenario table-supprimee           # RC-01
./phoenix scenario perte-totale              # RC-02
./phoenix scenario effacement                # RC-03
./phoenix scenario sauvegarde-inutilisable   # RC-04, après deux « phoenix backup »
./phoenix scenario alertes                   # RC-05
./phoenix campaign                           # RC-06
./phoenix audit                              # RC-07
```

Désactiver la mise en veille du poste avant de commencer : elle fausse les mesures.

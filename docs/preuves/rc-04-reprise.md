# Rapport de reprise 20261230t173337

**Résultat : RÉUSSITE** (exercice, cluster `phoenix-exercice`)

| Rubrique | Valeur |
| --- | --- |
| Panne | 2026-12-30T17:33:37Z (début de l'exercice) |
| Début de la reprise | 2026-12-30T17:33:37Z |
| Service rétabli et contrôlé | 2026-12-30T17:36:53Z |
| Sauvegarde de la base | `forgejo-db-20261230t124243/20261230T124534` |
| Sauvegarde des fichiers | `fichiers-20261230124533` |
| Stockage | `phoenix-dr-essais/rc04-20261230t173331/` |

## Mesures

| Indicateur | Mesuré | Cible | Verdict |
| --- | --- | --- | --- |
| RTO | 3 min 16 s | 30 min 0 s | atteinte |
| RPO de la base | 4 h 47 min 59 s | 5 min 0 s | **manquée** |
| RPO des fichiers | 4 h 48 min 29 s | 1 h 0 min 0 s | **manquée** |

Écart entre le dernier enregistrement et le dernier fichier restaurés : 30 s.

## Contrôles

| Contrôle | Résultat | Détail |
| --- | --- | --- |
| Comptes restaurés | réussi | 4 comptes |
| Dépôts, tickets et pièces jointes | réussi | 5 dépôts clonés, 45 empreintes identiques |
| Cohérence entre la base et les fichiers | réussi | 10 dépôts en base, 0 créés après la sauvegarde des fichiers |
| Continuité des données en base | réussi | 51 enregistrements continus |
| Continuité des fichiers | réussi | 11 fichiers témoins continus et intacts |
| Réponse de l'application après les contrôles | réussi | correcte |

## Sauvegardes écartées

La reprise a utilisé une sauvegarde plus ancienne.

- base `forgejo-db-20261230t173011/20261230T173250` : archive illisible (Not a gzipped file (b'\xe0t'))
- fichiers `fichiers-20261230173249` : Erreur : copie des fichiers impossible (forgejo-files) : restauration/queues/common/000018.ldb: unable to open object: e14db3a615b0b251395d4a02bb865d5b: unexpected content error: invalid checksum at p6ca3e14da8da9d3b5e551d62ea1b8d3e-sb59bb5f7622e7dfe148 offset 531085 length 481/481: decrypt: unable to decrypt content: cipher: message authentication failed

## Points d'attention

- Exercice : le cluster actif continue d'archiver ses journaux, donc le RPO de la base est optimiste. Seule une perte totale donne la vraie valeur.

## Déroulement

| Temps écoulé depuis la panne | Étape |
| --- | --- |
| 0 s | début de la reprise |
| 4 s | sauvegardes choisies |
| 1 min 13 s | restauration des fichiers (fichiers-20261230173249) |
| 2 min 47 s | restauration des fichiers (fichiers-20261230124533) |
| 3 min 12 s | contrôles d'intégrité |
| 3 min 16 s | service rétabli |

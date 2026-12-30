# Choix techniques

Ce document explique les décisions que le code seul ne justifie pas. Le besoin est dans le [cahier des charges](cahier-des-charges.md), l'usage dans le [guide d'exploitation](exploitation.md).

## Déroulement d'une reprise

```mermaid
sequenceDiagram
    participant R as Responsable
    participant A as Ansible
    participant S as Stockage S3
    participant C as Cluster neuf
    R->>A: phoenix recover
    A->>S: relit les sauvegardes, écarte les inutilisables
    A->>C: crée le cluster, les opérateurs, les secrets du coffre
    par en parallèle
        C->>S: base complète, puis journaux
    and
        C->>S: objets Kubernetes et fichiers
    end
    A->>C: contrôle l'intégrité
    alt contrôles réussis
        A->>C: rétablit les sauvegardes
        A->>R: rapport RTO et RPO
    else échec
        A->>C: recommence avec la sauvegarde précédente
    end
```

## Décisions

### Une boîte à outils dans une image Docker

Ansible ne fonctionne pas sous Windows, et sept outils aux versions différentes d'un poste à l'autre rendent une reprise imprévisible. Tous sont dans [une image](../tools/Dockerfile) aux versions figées. Les binaires sont vérifiés par leur somme de contrôle officielle, sauf le client Docker, qui n'en publie pas. Les charts et manifestes y sont aussi : une reprise ne dépend pas de GitHub. Elle dépend encore des registres d'images de conteneurs.

En contrepartie, la boîte à outils pilote Docker par son socket, ce qui équivaut à un accès administrateur sur le poste.

### RustFS pour les essais locaux, Amazon S3 pour la cible

Le stockage local tourne hors des clusters et survit à leur destruction. MinIO, choix habituel, n'est plus maintenu et ses images ne sont plus publiées. RustFS applique Object Lock et les droits comme AWS : cela a été vérifié avant de le retenir, puis l'est à chaque exécution du sinistre 3.

Le même module Terraform crée les deux stockages. Côté AWS, il est testé avec un fournisseur simulé, sans compte ni dépense.

### Droits séparés

| Compte | Peut | Ne peut pas |
| --- | --- | --- |
| Sauvegarde | Lire, écrire, masquer un objet | Effacer une version, lever un verrou, régler le bucket |
| Reprise | Lire, déposer les journaux de restauration de Velero | Écrire ou masquer une sauvegarde |
| Administration | Tout, y compris contourner le mode Governance | Contourner le mode Compliance |

Barman et Velero ont besoin de supprimer leurs sauvegardes expirées. Sur un bucket versionné, cette suppression pose un simple marqueur. Un attaquant peut donc masquer les sauvegardes, pas les détruire. `phoenix rewind` retire ces marqueurs.

La seule écriture du compte de reprise est `velero/restores/`. Sans elle, Velero déclare en échec une restauration pourtant complète.

### Deux détections pour une sauvegarde inutilisable

1. **Avant la reprise**, la sauvegarde complète de la base est décompressée en entier et la continuité des journaux est vérifiée. Les métadonnées de Velero sont relues.
2. **Pendant la reprise**, les fichiers sont chiffrés par Kopia : seule une vraie restauration révèle un bloc abîmé. Si elle échoue, ou si un contrôle d'intégrité échoue, la reprise recommence avec la sauvegarde précédente, cinq au plus.

### Les secrets ne passent jamais par les sauvegardes

Velero exclut les objets `Secret`, et le fichier `app.ini` de Forgejo, qui en contient, est dans un volume temporaire non sauvegardé. Une reprise n'utilise que le coffre : il est donc testé à chaque fois.

### Un nom d'archive par cluster

Chaque base archive ses journaux sous un nom qui contient la date de sa création. Un cluster restauré ne peut donc pas écraser les archives du précédent.

### Aucun Helm chart pour Forgejo

Le chart officiel crée lui-même des secrets, qu'il aurait fallu sauvegarder. Un [manifeste court](../ansible/roles/application/templates/forgejo.yml.j2) suffit et reste lisible.

### Un inventaire des dépôts dans la sauvegarde

Après une reprise, un dépôt illisible peut être abîmé, ou simplement plus récent que la sauvegarde des fichiers. Une première version les distinguait par leur date de création. Lors de cinq pertes d'affilée, elle prenait une ancienne perte pour une corruption et rejetait de bonnes sauvegardes. L'inventaire des dépôts, sauvegardé avec eux, donne la réponse exacte.

### Kopia lit les fichiers sans passer par Velero

Velero sauvegarde les fichiers avec Kopia, qui ajoute un manifeste à chaque fois. À partir de 16, Kopia les regroupe dès qu'un programme ouvre le dépôt en écriture. Or Velero l'ouvre toujours ainsi, même pour restaurer. Avec le compte de reprise, qui ne peut rien écrire, toutes les sauvegardes devenaient alors illisibles d'un coup, jusqu'à la sauvegarde suivante : une panne sur quinze environ tombait dans cet état.

Donner le droit d'écrire au compte de reprise aurait réglé le problème, mais affaibli la protection. La reprise procède donc en trois temps :

1. Velero restaure les volumes, vides ;
2. une tâche Kopia, ouverte en lecture seule, les remplit, puis disparaît avec ses secrets ;
3. Velero restaure les autres objets, et l'application démarre sur des fichiers complets.

Ce chemin est le seul : chaque exercice l'éprouve.

## Mesure du RPO et du RTO

Un témoin écrit un enregistrement numéroté toutes les 10 secondes et un fichier chaque minute. Le RPO est l'écart entre la panne et le dernier repère antérieur à celle-ci : les repères écrits après la reprise sont ignorés. Un trou dans la numérotation fait échouer les contrôles.

Le chronomètre du RTO part de la panne et s'arrête après les contrôles, sur une dernière réponse correcte de Forgejo. Le rétablissement des sauvegardes vient ensuite et n'est pas compté.

## Limites connues

- Les deux clusters et le stockage local partagent la même machine. Le projet simule la perte du cluster, pas celle du matériel.
- La base est plus récente que les fichiers, jusqu'à 30 minutes. Un dépôt créé dans cet intervalle existe en base sans contenu : le rapport le nomme et la reprise le rouvre, vide, pour que son auteur le pousse à nouveau. Une modification poussée dans un dépôt déjà sauvegardé peut aussi manquer, et n'est pas nommée.
- Le contrôle du témoin et des dépôts de référence ne prouve pas l'intégrité de chaque table de la base.
- Lors d'un exercice, le cluster actif continue d'archiver ses journaux. Le RPO de la base y est donc optimiste.
- Le backend KMS « static » de RustFS convient aux essais, pas à la production.

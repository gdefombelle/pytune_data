# D04 · Registre des fusions de fabricants

Cette migration crée `manufacturer_merge` dans le schéma de D02. Elle ne
fusionne aucun fabricant. La table et sa séquence d’identité reprennent le
propriétaire et les droits de `manufacturer_fact` et de sa séquence.
La migration des numéros de série est indépendante.

Le registre conserve la ligne complète du doublon dans `dup_row` et les
informations nécessaires à la restauration dans `moved`. Ces données sont
réservées à l’usage interne. Le doublon supprimé est identifié par `dup_id`,
unique et sans clé étrangère. Une clé étrangère protège le fabricant
conservé tant qu’une fusion le référence.

## Installation

Sur le poste de l’opérateur, `MIG` désigne ce répertoire et `OUT` le lot
de fusion local. Placer le schéma de D02 en tête du chemin de recherche.
Conserver les exports, les décisions et les sauvegardes hors Git.

```bash
psql "$DATABASE_URL" -X -f "$MIG/00_inspect.sql"
psql "$DATABASE_URL" -X -f "$MIG/01_migrate.sql"
psql "$DATABASE_URL" -X -f "$MIG/02_verify.sql"
```

Contrôler les références et les déclencheurs recensés par l’inspection,
puis vérifier que chaque contrôle indique `OK`. Le second passage de la
migration laisse le registre intact. Seules les paires marquées `fusion`
par Gabriel dans le CSV relu peuvent faire partie d’un lot.

## Retour arrière

Annuler chaque lot avec son propre script avant de retirer la migration.
Le retrait du schéma est refusé tant que le registre contient des fusions.

```bash
psql "$DATABASE_URL" -X -v confirm=oui -f "$OUT/rollback_merge.sql"
psql "$DATABASE_URL" -X -v confirm=oui -f "$MIG/99_rollback.sql"
```

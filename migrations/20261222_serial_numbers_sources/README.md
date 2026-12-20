# D03 · Sources des numéros de série

Les commandes ci-dessous sont destinées à l’opérateur de la base. `MIG` désigne ce
répertoire et `OUT` le lot local D03. Utiliser le schéma contenant
`manufacturer_serial_numbers` et `pytune_schema_migrations` en tête du chemin
de recherche. Conserver la sauvegarde, les exports et le lot hors Git.

## Inspection et migration

```bash
psql "$DATABASE_URL" -X -f "$MIG/00_inspect.sql"
```

Contrôler le propriétaire, les droits, la contrainte d’unicité et le déclencheur
de conversion. La colonne `reutilisable` signale les index B-tree valides, prêts
et non partiels dont les deux premières clés sont `manufacturer_id` et
`serial_number_int`, dans cet ordre. Une colonne en `INCLUDE` ne suffit pas.

```bash
psql "$DATABASE_URL" -X -f "$MIG/01_migrate.sql"
psql "$DATABASE_URL" -X -f "$MIG/02_verify.sql"
```

La migration prend un verrou exclusif sur la table et vérifie que le propriétaire
et les droits restent identiques. Les délais sont de cinq secondes pour le verrou
et de deux minutes par instruction. Les lignes historiques conservent une source
et un folio à `NULL` et portent `internal_only = false`. Si aucun index ne convient,
la migration crée `manufacturer_serial_numbers_lookup_idx` et le marque par un
commentaire. Un second passage ne change rien.

## Import et vérification

Vérifier que tous les contrôles de la migration indiquent `OK`. Le lot est réservé
à l’usage interne. Le marqueur `internal_only` signale les lignes destinées
uniquement au calcul de datation. Il ne filtre pas les requêtes de l’application.
Les couples marqués ne doivent être ni listés ni exportés.

```bash
psql "$DATABASE_URL" -X -f "$OUT/import_serials.sql"
psql "$DATABASE_URL" -X -f "$OUT/verify_serials.sql"
```

## Retour arrière

Annuler le lot avant le schéma. La suppression des trois colonnes est refusée
tant qu’il reste des lignes de source `ref_2017`. Elle retire uniquement l’index
créé et marqué par cette migration.

```bash
psql "$DATABASE_URL" -X -v confirm=oui -f "$OUT/rollback_serials.sql"
psql "$DATABASE_URL" -X -v confirm=oui -f "$MIG/99_rollback.sql"
```

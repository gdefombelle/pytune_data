# D02 · Faits sur les fabricants

Sur un poste autorisé, conserver hors Git une sauvegarde et un export CSV complet de
`manufacturer` **après** D01, avec `source_key`, avant D02. Les fichiers de simulation
et le cache APS restent locaux. Utiliser le schéma de D01 en premier dans le chemin
de recherche. Dans les commandes, `MIG` désigne ce répertoire et `OUT` les sorties.

```bash
psql "$DATABASE_URL" -X -f "$MIG/00_inspect.sql"
```

```bash
psql "$DATABASE_URL" -X -f "$MIG/01_migrate.sql"
```

```bash
psql "$DATABASE_URL" -X -f "$MIG/02_verify.sql"
```

Les scripts prévoient 5 secondes d’attente de verrou et 120 secondes par instruction.
En cas d’échec, examiner la cause avant de relancer. La migration crée la table des
faits et ses droits sans changer le schéma de `manufacturer`.

Générer le lot hors base à partir de l’export réel après D01 et relire les revues.
Pour l’essai APS, utiliser `--limit 20` à la collecte et à l’extraction.
Le cache reste hors Git.

```bash
python -m tools.datation.facts_sql --existing "$EXPORT" --ref "$OUT/ref_2017_facts.json" --aps "$OUT/aps_facts.json" --out "$OUT"
```

```bash
psql "$DATABASE_URL" -X -f "$OUT/import_facts.sql"
```

```bash
psql "$DATABASE_URL" -X -f "$OUT/verify_facts.sql"
```

À l’import, le verrou sur les deux tables empêche les écritures concurrentes pendant
la transaction. Un export périmé doit être régénéré. Les déclencheurs historiques
peuvent recalculer `updated_at` et `normalized_name` sur les fiches touchées.

Le retour arrière remet à NULL les champs appliqués lorsqu’ils portent encore la
valeur du fait. Les modifications manuelles détectées motivent un refus. La migration
s’annule après les faits.

```bash
psql "$DATABASE_URL" -X -v confirm=oui -f "$OUT/rollback_facts.sql"
```

```bash
psql "$DATABASE_URL" -X -v confirm=oui -f "$MIG/99_rollback.sql"
```

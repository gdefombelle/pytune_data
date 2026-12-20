# D01 · Importer les fabricants du référentiel 2017

Sur le Mac, partir du dépôt `~/Documents/PYTUNE-PLATFORM/src/packages/pytune_data`.
Utiliser un environnement Python 3.12 du projet avec Unidecode et RapidFuzz. Les commandes
`psql` et `pg_dump` s'exécutent depuis un poste autorisé, avec `DATABASE_URL` déjà défini,
le schéma cible en premier dans le chemin de recherche et les droits du propriétaire ou de
postgres. Si les postes diffèrent, transférer uniquement le CSV et les scripts nécessaires
par un canal privé. Garder les sorties et la sauvegarde hors Git. Les durées ci-dessous
sont indicatives pour quelques milliers de fabricants. Attente maximale des verrous 5 s,
durée maximale par instruction 120 s. Tout échec SQL interrompt la transaction du script.

```bash
export PKG="$HOME/Documents/PYTUNE-PLATFORM/src/packages/pytune_data" OUT="$HOME/Documents/datation/out"
```

```bash
export MIG="$PKG/migrations/20261220_manufacturer_sources"
```

```bash
mkdir -p "$OUT"
```

```bash
cd "$OUT"
```

## 1. Sauvegarder

Quelques secondes. Verrou de lecture sur manufacturer pendant la copie, écritures courantes
possibles. Garder la première archive avant migration, sans l'écraser au rejeu. En cas
d'erreur ou d'archive illisible, arrêter et refaire la sauvegarde.

```bash
pg_dump -Fc -t manufacturer -f manufacturer_avant_ref_2017.dump "$DATABASE_URL"
```

```bash
pg_restore --list manufacturer_avant_ref_2017.dump
```

## 2. Inspecter

Lecture seule, typiquement 1 à 3 s. Contrôler le schéma, le propriétaire, les rôles,
le suivi, les déclencheurs de normalisation et de nettoyage, les extensions, les références,
les doublons et la taille des noms. Si un objet de la migration existe sans inscription au registre,
ou si la structure diffère, arrêter avant la migration.

```bash
psql "$DATABASE_URL" -X -f "$MIG/00_inspect.sql"
```

## 3. Migrer et vérifier

Quelques secondes hors attente. Le verrou exclusif sur manufacturer bloque lectures et
écritures jusqu'à la fin de la migration. Choisir un moment calme. La vérification prend
des verrous de lecture le temps de son exécution. Si le verrou expire, réessayer après
la transaction concurrente. Pour tout autre échec ou résultat ÉCHEC, arrêter avant l'import
et examiner la cause. La migration déjà inscrite est ignorée au rejeu.

```bash
psql "$DATABASE_URL" -X -f "$MIG/01_migrate.sql"
```

```bash
psql "$DATABASE_URL" -X -f "$MIG/02_verify.sql"
```

## 4. Exporter une seule fois avant import

Quelques secondes de lecture. En cas d'échec, refaire la copie entière.
Choisir **une seule** des deux commandes. L'export étendu est recommandé pour comparer
les huit champs historiques après import. Les notes de la base restent dans le CSV privé.
Le plan ne contient que leur empreinte agrégée.

```bash
psql "$DATABASE_URL" -X -c "\copy (SELECT id, company, normalized_name, originated_by, status, place, country, years_active, notes FROM manufacturer ORDER BY id) TO 'manufacturer_existing.csv' CSV HEADER"
```

L'export minimal permet le contrôle différé de id, company, originated_by et status.
Dans les deux cas, l'import compare aussi les huit champs avant et après dans sa transaction.
L'empreinte assimile une valeur NULL à une chaîne vide.

```bash
psql "$DATABASE_URL" -X -c "\copy (SELECT id, company, normalized_name, originated_by, status FROM manufacturer ORDER BY id) TO 'manufacturer_existing.csv' CSV HEADER"
```

## 5. Générer et relire sur le Mac

Aucun verrou, quelques secondes à une minute selon le nombre de comparaisons.
Sur erreur, contrôler les chemins, l'en-tête CSV et les dépendances puis relancer à partir
de l'étape en échec. Conserver l'export et les fichiers générés ensemble.
Indiquer dans `REF_SRC` le dossier local qui contient les fichiers OCR du référentiel 2017.

```bash
cd "$PKG"
```

```bash
export REF_SRC="/chemin/vers/les/fichiers-ocr"
```

```bash
python -m tools.datation.ref_parse --src "$REF_SRC" --out "$OUT"
```

```bash
python -m tools.datation.ref_plan --entries "$OUT/ref_2017_entries.jsonl" --existing "$OUT/manufacturer_existing.csv" --out "$OUT"
```

```bash
python -m tools.datation.ref_sql --plan "$OUT/plan.json" --out "$OUT"
```

Relire **review_names.csv, review_homonyms.csv, review_matches.csv et review_relations.csv**,
puis comparer les deux rapports JSON au plan. Les rapprochements incertains et les noms trop
longs sont écartés. Les noms à revoir de longueur valide et les homonymes suffixés peuvent
être importés. Les CSV documentent les arbitrages, les modifier ne change pas le plan.
Suspendre l'import si un résultat paraît incorrect. Les tableaux de numéros restent locaux
pour D03. Aucune donnée descriptive n'est envoyée à la base.

## 6. Importer et vérifier

Quelques secondes à quelques dizaines de secondes. Le verrou SHARE ROW EXCLUSIVE sur
manufacturer permet les lectures et retient les écritures jusqu'au commit. Les déclencheurs
existants restent actifs. L'import recalcule `normalized_name` et `updated_at` des lignes
existantes rapprochées. Les retours arrière ne restaurent pas ces deux colonnes. La
vérification contrôle que `normalized_name = unaccent(company)` pour chaque ligne ayant
une `source_key` ref_2017. Les créations ont pour origine `ref_2017` et restent invisibles
à la recherche courante. Si l'export est périmé avant
le premier import, refaire les étapes 4 et 5. Pour rejouer un import réussi, réutiliser le
même SQL. Interrompre la suite en cas d'ÉCHEC à la vérification en lecture seule et
examiner les écarts avant d'envisager un retour arrière.

```bash
psql "$DATABASE_URL" -X -f "$OUT/import_ref_manufacturers.sql"
```

```bash
psql "$DATABASE_URL" -X -f "$OUT/verify_ref_import.sql"
```

## 7. Annuler si nécessaire

Annuler les données en premier. Quelques secondes, écritures bloquées sur manufacturer,
ses alias et les trois tables de référence pendant la transaction. La commande efface les
alias ref_2017, réinitialise les colonnes D01 des fiches enrichies et supprime les créations
ref_2017. Si ces colonnes ont depuis été enrichies, les sauvegarder avant toute décision.
En cas de refus, examiner les identifiants référencés sans forcer une suppression en cascade.

```bash
psql "$DATABASE_URL" -X -v confirm=oui -f "$OUT/rollback_ref_import.sql"
```

Retirer le schéma uniquement si nécessaire, après contrôle de la perte de tous les alias
et champs ajoutés. Verrou exclusif de quelques secondes, lectures et écritures bloquées.
Si la commande échoue, vérifier les dépendances et la présence de lignes ref_2017 avant reprise.

```bash
psql "$DATABASE_URL" -X -v confirm=oui -f "$MIG/99_rollback.sql"
```

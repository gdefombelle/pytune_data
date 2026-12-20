#!/usr/bin/env bash
# PostgreSQL jetable uniquement. Aucun port publié, aucun volume hôte monté.
set -euo pipefail
cd "$(dirname "$0")/../.."
version=${1:-15}
migration=migrations/20261220_manufacturer_sources
facts_migration=migrations/20261221_manufacturer_facts
serial_migration=migrations/20261222_serial_numbers_sources
merge_migration=migrations/20261223_manufacturer_merge
tmp=$(mktemp -d "${TMPDIR:-/tmp}/datation-db.XXXXXXXX")
container=""
cleanup() {
    if [[ -n "$container" ]]; then docker rm -f "$container" >/dev/null || true; fi
    rm -rf -- "$tmp"
}
trap cleanup EXIT
trap 'exit 1' INT TERM
container=$(docker run --rm -d --network none -e POSTGRES_HOST_AUTH_METHOD=trust "postgres:$version")
for _ in {1..90}; do
    if docker exec "$container" pg_isready -h 127.0.0.1 -U postgres >/dev/null 2>&1; then break; fi
    sleep 1
done
docker exec "$container" pg_isready -h 127.0.0.1 -U postgres

# Le rôle propriétaire est distinct de postgres dans les deux passages.
actor=postgres
db() {
    docker exec -i -e "PGOPTIONS=-c role=$actor" "$container" psql -X -qAt -U postgres -d postgres -v ON_ERROR_STOP=1 "$@"
}
script() {
    local file=$1
    shift
    db "$@" -f - < "$file"
}
schema() {
    # Les versions récentes de pg_dump ajoutent une clé aléatoire de protection psql.
    docker exec "$container" pg_dump -U postgres -d postgres --schema-only |
        sed -E '/^\\(un)?restrict[[:space:]]/d'
}
records() {
    db -c 'SELECT row_to_json(m) FROM manufacturer m ORDER BY id; SELECT row_to_json(a) FROM manufacturer_alias a ORDER BY id;'
    db -c 'SELECT last_value FROM manufacturer_id_seq; SELECT last_value FROM manufacturer_alias_id_seq;'
}
verify() {
    local result
    result=$(script "$1")
    printf '%s\n' "$result"
    [[ "$result" == *'|OK'* && "$result" != *ÉCHEC* ]] || exit 1
}
refuse() {
    local file=$1 expected=$2
    shift 2
    if script "$file" "$@" >"$tmp/refus" 2>&1; then
        echo "Refus attendu pour $file" >&2
        exit 1
    fi
    grep -F "$expected" "$tmp/refus" || { cat "$tmp/refus"; exit 1; }
}
tool() {
    uv run --package pytune_data python -m "tools.datation.$1" "${@:2}"
}

test_facts() {
    local dir="$tmp/facts"
    mkdir -p "$dir"
    db -c "UPDATE manufacturer SET notes='Firme Aster' WHERE company='Récif'"
    db -c "COPY (SELECT * FROM manufacturer ORDER BY id) TO STDOUT CSV HEADER" >"$dir/db.csv"
    cat >"$dir/aps.json" <<'JSON'
{"pages":[{"name":"Néravie","url":"https://antiquepianoshop.com/online-museum/fiche-fictive/","facts":
{"founded_year":null,"closed_year":null,"place":"Ville fictive","country":"France","successor":null,
"acquired_by":null,"permanently_closed":null,"aliases":[]}}]}
JSON
    tool ref_facts --entries "$tmp/ref_2017_entries.jsonl" --plan "$tmp/plan.json" --out "$dir"
    tool facts_sql --existing "$dir/db.csv" --ref "$dir/ref_2017_facts.json" --aps "$dir/aps.json" --out "$dir"
    script "$facts_migration/00_inspect.sql"
    schema >"$dir/schema-before"
    script "$facts_migration/01_migrate.sql"
    schema >"$dir/once"
    script "$facts_migration/01_migrate.sql"
    schema >"$dir/twice"
    diff -u "$dir/once" "$dir/twice"
    verify "$facts_migration/02_verify.sql"
    [[ $(db -c "SELECT pg_get_userbyid(relowner) FROM pg_class WHERE oid='manufacturer_fact'::regclass") == fixture_owner ]]
    [[ $(db -c "SELECT has_table_privilege('pytune_readonly','manufacturer_fact','SELECT') AND
                       has_sequence_privilege('fastapi_user','manufacturer_fact_id_seq','USAGE')") == t ]]

    db -c "UPDATE manufacturer SET notes='Note modifiée' WHERE company='Récif'"
    refuse "$dir/import_facts.sql" 'Le préfixe'
    db -c "UPDATE manufacturer SET notes='Firme Aster' WHERE company='Récif'"
    db -c "UPDATE manufacturer SET place='Autre lieu' WHERE company='Sélénia'"
    refuse "$dir/import_facts.sql" 'Les valeurs ont changé'
    db -c "UPDATE manufacturer SET place='Lieu fictif' WHERE company='Sélénia'"
    script "$dir/import_facts.sql"
    { records; db -c 'SELECT row_to_json(f) FROM manufacturer_fact f ORDER BY id'; } >"$dir/rows1"
    script "$dir/import_facts.sql"
    { records; db -c 'SELECT row_to_json(f) FROM manufacturer_fact f ORDER BY id'; } >"$dir/rows2"
    diff -u "$dir/rows1" "$dir/rows2"
    db -c "SELECT last_value FROM manufacturer_fact_id_seq" >"$dir/seq1"
    script "$dir/import_facts.sql"
    db -c "SELECT last_value FROM manufacturer_fact_id_seq" >"$dir/seq2"
    diff -u "$dir/seq1" "$dir/seq2"
    [[ $(script "$dir/verify_facts.sql") == 'D02 empreinte et faits OK' ]]
    db -c "UPDATE manufacturer SET place='Autre lieu' WHERE company='Sélénia'"
    refuse "$dir/verify_facts.sql" 'Empreinte ou compte de faits incorrect'
    db -c "UPDATE manufacturer SET place='Lieu fictif' WHERE company='Sélénia'"
    [[ $(db -c "SELECT count(*) FROM manufacturer
        WHERE (company='Néravie' AND place='Ville fictive' AND notes LIKE '[facts]%')
           OR (company='Récif' AND acquired_by='Firme Aster' AND notes LIKE 'Firme Aster'||chr(10)||chr(10)||'[facts]%')
           OR (company='Sélénia' AND place='Lieu fictif' AND country='XX'
               AND notes LIKE E'Essai, ligne 1\\nligne 2\\n\\n[facts]%')
           OR (company='Ancienne Maison' AND notes IS NULL)") == 4 ]]
    [[ $(db -c "SELECT count(*) FROM manufacturer_fact WHERE source='notes' AND confidence=70 AND applied") == 1 ]]
    refuse "$dir/rollback_facts.sql" 'confirm=oui'
    refuse "$facts_migration/99_rollback.sql" 'rollback_facts.sql' -v confirm=oui
    db -c "UPDATE manufacturer SET notes=notes||' RETOUCHE' WHERE company='Néravie'"
    script "$dir/rollback_facts.sql" -v confirm=oui
    [[ $(db -c "SELECT count(*) FROM manufacturer_fact WHERE source='generated' AND applied") == 1 ]]
    [[ $(db -c "SELECT count(*) FROM manufacturer WHERE
        (company='Récif' AND notes='Firme Aster' AND acquired_by IS NULL)
        OR (company='Sélénia' AND notes=E'Essai, ligne 1\\nligne 2')
        OR (company='Néravie' AND notes LIKE '% RETOUCHE' AND place IS NULL)") == 3 ]]
    db -c "UPDATE manufacturer SET notes=left(notes,length(notes)-9) WHERE company='Néravie'"
    script "$dir/rollback_facts.sql" -v confirm=oui
    [[ $(db -c "SELECT count(*) FROM manufacturer_fact") == 0 ]]
    [[ $(db -c "SELECT count(*) FROM manufacturer WHERE company='Néravie' AND notes IS NULL") == 1 ]]
    script "$facts_migration/99_rollback.sql" -v confirm=oui
    script "$facts_migration/99_rollback.sql" -v confirm=oui
    schema >"$dir/schema-after"
    diff -u "$dir/schema-before" "$dir/schema-after"
    db -c "UPDATE manufacturer SET notes=NULL WHERE company='Récif'"
}

serial_snapshot() {
    db -c 'SELECT row_to_json(s) FROM manufacturer_serial_numbers s ORDER BY id;
           SELECT last_value FROM piano_serial_numbers_id_seq;'
}

test_serials() {
    local dir="$tmp/serials" target original key acl
    local apply="$tmp/serials/import_serials.sql" check="$tmp/serials/verify_serials.sql"
    local undo="$tmp/serials/rollback_serials.sql"
    mkdir -p "$dir"
    # Marque indépendante des liens de D01 pour simuler sa disparition après export.
    target=$(db -c "INSERT INTO manufacturer(company, normalized_name, source_key)
        VALUES ('Essai D03', 'Essai D03', 'ref_2017:p999-001') RETURNING id")
    original=$(db -c "SELECT id FROM manufacturer WHERE company='Sélénia'")
    key=$(db -c "SELECT split_part(source_key, ':', 2) FROM manufacturer WHERE id=$original")
    [[ -n $key ]]
    db -c 'COPY (SELECT id, company, source_key FROM manufacturer ORDER BY id) TO STDOUT CSV HEADER' >"$dir/db.csv"
    db -c 'COPY (SELECT * FROM manufacturer_serial_numbers ORDER BY id) TO STDOUT CSV HEADER' >"$dir/serials.csv"
    cat >"$dir/entries.jsonl" <<JSON
{"entry_id":"$key","serial_tables":[{"page":998,"cells":[{"year":2048,"serial":"710000079"}]}]}
{"entry_id":"p999-002","serial_tables":[{"page":999,"cells":[{"year":2047,"serial":"810000071"},{"year":2049,"serial":"810000093"}]}]}
JSON
    cat >"$dir/plan.json" <<JSON
{"insert":[{"source_key":"ref_2017:p999-001","entry_ids":["p999-001","p999-002"]}],
 "update":[{"source_key":"ref_2017:$key","entry_ids":["$key"],"id":$original}]}
JSON
    tool serial_plan --entries "$dir/entries.jsonl" --plan "$dir/plan.json" --existing "$dir/db.csv" \
        --serials "$dir/serials.csv" --out "$dir"
    tool serial_sql --plan "$dir/serial_plan.json" --out "$dir"
    refuse "$apply" 'Appliquer 20261222_serial_numbers_sources'

    # Le deuxième passage doit conserver un index équivalent de nom différent.
    if [[ $actor == postgres ]]; then
        db -c 'CREATE INDEX fixture_lookup ON manufacturer_serial_numbers (manufacturer_id, serial_number_int)'
    fi
    schema >"$dir/before"
    acl=$(db -c "SELECT relowner, relacl FROM pg_class WHERE oid='manufacturer_serial_numbers'::regclass")
    script "$serial_migration/00_inspect.sql"
    script "$serial_migration/01_migrate.sql"
    schema >"$dir/once"
    script "$serial_migration/01_migrate.sql"
    schema >"$dir/twice"
    diff -u "$dir/once" "$dir/twice"
    verify "$serial_migration/02_verify.sql"
    [[ $(db -c "SELECT relowner, relacl FROM pg_class WHERE oid='manufacturer_serial_numbers'::regclass") == "$acl" ]]
    [[ $(db -c "SELECT count(*) FROM pg_indexes WHERE tablename='manufacturer_serial_numbers'
               AND indexdef LIKE '%(manufacturer_id, serial_number_int)'") == 1 ]]
    [[ $(db -c 'SELECT count(*) FROM manufacturer_serial_numbers
               WHERE source IS NULL AND source_ref IS NULL AND NOT internal_only') == 2 ]]

    db -c "UPDATE manufacturer SET id=-id WHERE id=$target"
    refuse "$apply" 'Fabricant absent ou déjà numéroté'
    db -c "UPDATE manufacturer SET id=-id WHERE id=-$target"
    db -c "UPDATE manufacturer_serial_numbers SET manufacturer_id=$target WHERE manufacturer_id=$original"
    refuse "$apply" 'Fabricant absent ou déjà numéroté'
    db -c "UPDATE manufacturer_serial_numbers SET manufacturer_id=$original WHERE manufacturer_id=$target"
    db -c "INSERT INTO manufacturer_serial_numbers(id, manufacturer_id, serial_number, year)
           VALUES (-1, $original, '710000083', 2048)"
    refuse "$apply" 'La table des numéros a changé'
    db -c 'DELETE FROM manufacturer_serial_numbers WHERE id=-1'
    db -c 'UPDATE manufacturer_serial_numbers SET id=id+1 WHERE id=(SELECT max(id) FROM manufacturer_serial_numbers)'
    refuse "$apply" 'La table des numéros a changé'
    db -c 'UPDATE manufacturer_serial_numbers SET id=id-1 WHERE id=(SELECT max(id) FROM manufacturer_serial_numbers)'
    db -c 'UPDATE manufacturer_serial_numbers SET kind=2 WHERE kind=1'
    refuse "$apply" 'La table des numéros a changé'
    db -c 'UPDATE manufacturer_serial_numbers SET kind=1 WHERE kind=2'
    db -c 'ALTER TABLE manufacturer_serial_numbers DISABLE TRIGGER serial_number_conversion'
    refuse "$apply" 'Lot de numéros incohérent'
    db -c 'ALTER TABLE manufacturer_serial_numbers ENABLE TRIGGER serial_number_conversion'
    [[ $(db -c 'SELECT count(*) FROM manufacturer_serial_numbers') == 2 ]]

    script "$apply"
    serial_snapshot >"$dir/rows1"
    script "$apply"
    serial_snapshot >"$dir/rows2"
    diff -u "$dir/rows1" "$dir/rows2"
    [[ $(script "$check") == *'D03 empreinte et numéros OK'* ]]
    [[ $(db -c "SELECT count(*) FROM manufacturer_serial_numbers") == 4 ]]
    [[ $(db -c "SELECT count(*) FROM manufacturer_serial_numbers WHERE manufacturer_id=$target
                AND source='ref_2017' AND source_ref='999' AND internal_only AND notes IS NULL
                AND serial_number_int=serial_number::integer AND kind=0") == 2 ]]
    db -c "UPDATE manufacturer_serial_numbers SET internal_only=false WHERE manufacturer_id=$target"
    refuse "$check" 'Lot de numéros incohérent'
    db -c "UPDATE manufacturer_serial_numbers SET internal_only=true, serial_number_int=-1 WHERE manufacturer_id=$target"
    refuse "$check" 'Lot de numéros incohérent'
    db -c "UPDATE manufacturer_serial_numbers SET serial_number=serial_number WHERE manufacturer_id=$target"
    refuse "$undo" 'confirm=oui'
    refuse "$serial_migration/99_rollback.sql" 'rollback_serials.sql' -v confirm=oui
    script "$undo" -v confirm=oui
    [[ $(db -c 'SELECT count(*) FROM manufacturer_serial_numbers') == 2 ]]
    refuse "$serial_migration/99_rollback.sql" 'confirm=oui'
    script "$serial_migration/99_rollback.sql" -v confirm=oui
    script "$serial_migration/99_rollback.sql" -v confirm=oui
    schema >"$dir/after"
    diff -u "$dir/before" "$dir/after"
    db -c 'COPY (SELECT * FROM manufacturer_serial_numbers ORDER BY id) TO STDOUT CSV HEADER' >"$dir/restored.csv"
    diff -u "$dir/serials.csv" "$dir/restored.csv"
    if [[ $actor == postgres ]]; then db -c 'DROP INDEX fixture_lookup'; fi
    db -c "DELETE FROM manufacturer WHERE id=$target"
}

merge_snapshot() {
    # Inclure toutes les colonnes, y compris les identifiants et les horodatages.
    db -c 'SELECT row_to_json(m) FROM manufacturer m ORDER BY id;
           SELECT row_to_json(s) FROM manufacturer_serial_numbers s ORDER BY id;
           SELECT row_to_json(a) FROM manufacturer_alias a ORDER BY id;
           SELECT row_to_json(f) FROM manufacturer_fact f ORDER BY id;
           SELECT row_to_json(j) FROM manufacturer_merge j ORDER BY id;'
}

merge_protected() {
    db -c "SELECT to_jsonb(m) - ARRAY['founded_year','closed_year','made_by_id','updated_at']
           FROM manufacturer m WHERE id IN (60101,60102) ORDER BY id;
           SELECT row_to_json(m) FROM manufacturer m WHERE id IN (60106,60107) ORDER BY id;
           SELECT row_to_json(s) FROM manufacturer_serial_numbers s WHERE source IS NULL ORDER BY id;
           SELECT row_to_json(a) FROM manufacturer_alias a WHERE manufacturer_id=60101 AND match_key='orvalia';
           SELECT row_to_json(f) FROM manufacturer_fact f WHERE manufacturer_id=60101 AND field='place';"
}

test_merges() {
    local dir="$tmp/merge-$actor" table
    local apply="$dir/merge.sql" check="$dir/verify_merge.sql" undo="$dir/rollback_merge.sql"
    mkdir -p "$dir"
    script "$facts_migration/01_migrate.sql"
    script "$serial_migration/01_migrate.sql"
    script tests/datation/fixture_merge.sql
    for table in manufacturer manufacturer_alias manufacturer_serial_numbers manufacturer_fact; do
        db -c "COPY (SELECT * FROM $table ORDER BY id) TO STDOUT CSV HEADER" >"$dir/$table.csv"
    done
    cat >"$dir/fusion_candidates.csv" <<'CSV'
dup_id,dup_company,hist_id,hist_company,regle,dup_numeros,hist_numeros,accord_numeros,dup_faits,dup_alias,liens_vers_dup,proposition,decision
60103,A. Orvale,60101,Orvale,prenom,2,0,,2,2,0,fusion_probable,fusion
60104,B. Méravie,60102,Méravie,prenom,1,1,1,0,0,2,fusion_probable,fusion
60106,C. Orvale,60101,Orvale,prenom,0,0,,0,0,0,fusion_probable,non
60107,D. Méravie,60102,Méravie,prenom,0,1,,0,0,0,fusion_probable,
CSV
    tool merge_sql --manufacturer "$dir/manufacturer.csv" --aliases "$dir/manufacturer_alias.csv" \
        --serials "$dir/manufacturer_serial_numbers.csv" --facts "$dir/manufacturer_fact.csv" \
        --candidates "$dir/fusion_candidates.csv" --out "$dir"
    refuse "$apply" 'Appliquer 20261223_manufacturer_merge'
    script "$merge_migration/00_inspect.sql"
    schema >"$dir/before"
    script "$merge_migration/01_migrate.sql"
    schema >"$dir/once"
    script "$merge_migration/01_migrate.sql"
    schema >"$dir/twice"
    diff -u "$dir/once" "$dir/twice"
    verify "$merge_migration/02_verify.sql"
    [[ $(db -c "SELECT m.relowner=f.relowner AND m.relacl @> f.relacl AND f.relacl @> m.relacl
                FROM pg_class m, pg_class f WHERE m.oid='manufacturer_merge'::regclass
                AND f.oid='manufacturer_fact'::regclass") == t ]]

    merge_snapshot >"$dir/original"
    merge_protected >"$dir/protected"
    # Une référence à la seconde paire doit bloquer tout le lot, même la première.
    for table in pianomodel piano_images; do
        db -c "INSERT INTO $table (manufacturer_id) VALUES (60104)"
        refuse "$apply" 'Référence au doublon'
        [[ $(db -c "SELECT count(*) FROM $table WHERE manufacturer_id=60104") == 1 ]]
        db -c "DELETE FROM $table WHERE manufacturer_id=60104"
        merge_snapshot >"$dir/refused"
        diff -u "$dir/original" "$dir/refused"
    done
    script "$apply"
    [[ $(script "$check") == *'D04 fusions OK'* ]]
    merge_protected >"$dir/kept"
    diff -u "$dir/protected" "$dir/kept"
    [[ $(db -c "SELECT count(*) FROM manufacturer_merge WHERE
        (dup_id,hist_id,dup_row->>'source_key') IN
        ((60103,60101,'ref_2017:d04-a'),(60104,60102,'ref_2017:d04-b'))") == 2 ]]
    [[ $(db -c 'SELECT count(*) FROM manufacturer WHERE id IN (60103,60104) OR made_by_id IN (60103,60104)') == 0 ]]
    [[ $(db -c 'SELECT count(*) FROM manufacturer WHERE
        (id=60101 AND founded_year=2050 AND closed_year=2061 AND made_by_id=60105)
        OR (id=60102 AND founded_year IS NULL AND closed_year IS NULL AND made_by_id IS NULL)
        OR (id=60105 AND made_by_id=60102)') == 3 ]]
    [[ $(db -c "SELECT count(*) FROM manufacturer_serial_numbers WHERE manufacturer_id=60101
        AND serial_number IN ('0970000011','970000013') AND source='ref_2017' AND internal_only") == 2 ]]
    [[ $(db -c 'SELECT count(*) FROM manufacturer_serial_numbers WHERE manufacturer_id=60102') == 1 ]]
    [[ $(db -c "SELECT count(*) FROM manufacturer_alias WHERE kind='spelling' AND source='ref_2017'
        AND ((manufacturer_id=60101 AND alias IN ('A. Orvale','Orvaline'))
          OR (manufacturer_id=60102 AND alias='B. Méravie'))") == 3 ]]
    [[ $(db -c "SELECT count(*) FROM manufacturer_fact WHERE manufacturer_id=60101
        AND field='country' AND value='XX' AND NOT applied") == 1 ]]
    merge_snapshot >"$dir/merged"
    script "$apply"
    merge_snapshot >"$dir/replayed"
    diff -u "$dir/merged" "$dir/replayed"
    refuse "$merge_migration/99_rollback.sql" 'rollback_merge.sql' -v confirm=oui
    refuse "$undo" 'confirm=oui'
    db -c "UPDATE manufacturer_serial_numbers SET notes='Retouche' WHERE manufacturer_id=60101"
    refuse "$undo" 'État modifié depuis la fusion' -v confirm=oui
    db -c 'UPDATE manufacturer_serial_numbers SET notes=NULL WHERE manufacturer_id=60101'
    db -c "UPDATE manufacturer_fact SET applied=true WHERE manufacturer_id=60101 AND field='country'"
    refuse "$undo" 'État modifié depuis la fusion' -v confirm=oui
    db -c "UPDATE manufacturer_fact SET applied=false WHERE manufacturer_id=60101 AND field='country'"
    db -c "UPDATE manufacturer_alias SET alias='Retouche' WHERE manufacturer_id=60101 AND match_key='orvaline'"
    refuse "$check" 'État modifié depuis la fusion'
    refuse "$undo" 'État modifié depuis la fusion' -v confirm=oui
    db -c "UPDATE manufacturer_alias SET alias='Orvaline' WHERE manufacturer_id=60101 AND match_key='orvaline'"
    merge_snapshot >"$dir/after-refusal"
    diff -u "$dir/merged" "$dir/after-refusal"
    script "$undo" -v confirm=oui
    merge_snapshot >"$dir/restored"
    diff -u "$dir/original" "$dir/restored"
    refuse "$merge_migration/99_rollback.sql" 'confirm=oui'
    script "$merge_migration/99_rollback.sql" -v confirm=oui
    script "$merge_migration/99_rollback.sql" -v confirm=oui
    schema >"$dir/after"
    diff -u "$dir/before" "$dir/after"
    db -c 'DELETE FROM manufacturer WHERE id BETWEEN 60101 AND 60107'
    script "$serial_migration/99_rollback.sql" -v confirm=oui
    script "$facts_migration/99_rollback.sql" -v confirm=oui
}

script tests/datation/fixture_schema.sql
[[ $(db -c "SELECT normalized_name <> unaccent(company) FROM manufacturer WHERE company='Sélénia'") == t ]]
schema > "$tmp/before"
for actor in fixture_owner postgres; do
    echo "Essai PostgreSQL $version avec $actor"
    script "$migration/00_inspect.sql"
    script "$migration/01_migrate.sql"
    schema > "$tmp/once"
    script "$migration/01_migrate.sql"
    schema > "$tmp/twice"
    diff -u "$tmp/once" "$tmp/twice"
    verify "$migration/02_verify.sql"
    [[ $(db -c "SELECT pg_get_userbyid(relowner) FROM pg_class WHERE oid = 'manufacturer_alias'::regclass") == fixture_owner ]]
    fields='id, company, normalized_name, originated_by, status'
    if [[ $actor == postgres ]]; then fields="$fields, place, country, years_active, notes"; fi
    db -c "COPY (SELECT $fields FROM manufacturer ORDER BY id) TO STDOUT CSV HEADER" > "$tmp/db.csv"
    tool ref_parse --src tests/datation/fixtures --out "$tmp"
    tool ref_plan --entries "$tmp/ref_2017_entries.jsonl" --existing "$tmp/db.csv" --out "$tmp"
    tool ref_sql --plan "$tmp/plan.json" --out "$tmp"

    apply="$tmp/import_ref_manufacturers.sql"
    undo="$tmp/rollback_ref_import.sql"
    script "$apply"
    records > "$tmp/rows1"
    script "$apply"
    records > "$tmp/rows2"
    diff -u "$tmp/rows1" "$tmp/rows2"
    verify "$tmp/verify_ref_import.sql"
    [[ $(db -c "SELECT count(*) FROM manufacturer m JOIN pianomodel p ON p.manufacturer_id=m.id
                    WHERE m.company='Sélénia' AND NOT m.is_white_label AND m.founded_year=1843 AND m.place='Lieu fictif'") == 1 ]]
    [[ $(db -c "SELECT count(*) FROM manufacturer m JOIN manufacturer t ON t.id=m.made_by_id
                    WHERE m.company='Néravie' AND m.is_white_label AND t.company='Sélénia'") == 1 ]]
    [[ $(db -c "SELECT count(*) FROM manufacturer_alias WHERE kind='spelling'") == 2 ]]

    # La normalisation précède le trim, ce qui laisse un écart sur un nom avec espaces.
    for company in Sélénia Néravie; do
        db -c "UPDATE manufacturer SET company=' ' || company WHERE company='$company'"
        [[ $(script "$tmp/verify_ref_import.sql" | grep -F 'Noms normalisés ref_2017|') == 'Noms normalisés ref_2017|ÉCHEC' ]]
        db -c "UPDATE manufacturer SET company=company WHERE company='$company'"
    done
    verify "$tmp/verify_ref_import.sql"

    test_facts
    test_serials
    test_merges

    # Insertion au format de l'application avant D01.
    db -c "INSERT INTO manufacturer(company, normalized_name, status) VALUES ('Épreuve', 'Épreuve', 0)"
    [[ $(db -c "SELECT count(*) FROM manufacturer WHERE normalized_name='Epreuve' AND NOT is_white_label AND source_key IS NULL") == 1 ]]
    refuse "$apply" 'La table a changé'
    db -c "DELETE FROM manufacturer WHERE company='Épreuve'"
    refuse "$undo" 'confirm=oui'
    refuse "$migration/99_rollback.sql" 'confirm=oui'
    refuse "$migration/99_rollback.sql" 'rollback_ref_import.sql' -v confirm=oui

    target=$(db -c "SELECT id FROM manufacturer WHERE company='Néravie' AND originated_by='ref_2017'")
    [[ "$target" =~ ^[0-9]+$ ]]
    for table in pianomodel piano_images manufacturer_serial_numbers; do
        if [[ $table == manufacturer_serial_numbers ]]; then
            db -c "INSERT INTO manufacturer_serial_numbers (manufacturer_id, serial_number) VALUES ($target, 'FX-910000099')"
        else
            db -c "INSERT INTO $table (manufacturer_id) VALUES ($target)"
        fi
        refuse "$undo" "id : $target" -v confirm=oui
        db -c "DELETE FROM $table WHERE manufacturer_id=$target"
    done
    db -c "UPDATE manufacturer SET made_by_id=$target WHERE company='Récif'"
    refuse "$undo" "id : $target" -v confirm=oui
    db -c "UPDATE manufacturer SET made_by_id=NULL WHERE company='Récif'"
    script "$undo" -v confirm=oui
    script "$undo" -v confirm=oui
    [[ $(db -c 'SELECT count(*) FROM manufacturer WHERE source_key IS NULL AND NOT is_white_label AND made_by_id IS NULL') == 3 ]]
    [[ $(db -c 'SELECT count(*) FROM manufacturer_alias') == 0 ]]
    [[ $(db -c 'SELECT count(*) FROM pianomodel') == 1 ]]
    [[ $(db -c "SELECT count(*) FROM manufacturer WHERE company='Sélénia'
                    AND normalized_name=unaccent(company) AND updated_at > '2001-01-01 00:00:00+00'") == 1 ]]
    script "$migration/99_rollback.sql" -v confirm=oui
    script "$migration/99_rollback.sql" -v confirm=oui
    schema > "$tmp/after"
    diff -u "$tmp/before" "$tmp/after"
    [[ $(db -c 'SELECT id FROM pytune_schema_migrations') == fixture_precedente ]]
done
echo 'D01 PostgreSQL OK'
echo 'D02 PostgreSQL OK'
echo 'D03 PostgreSQL OK'
echo 'D04 PostgreSQL OK'

# D05 réutilise le conteneur isolé après les vérifications de rollback.
actor=postgres
for step in "$migration" "$facts_migration" "$serial_migration" "$merge_migration"; do
    script "$step/01_migrate.sql"
done
script tests/datation/fixture_visibility.sql
uv run --package pytune_data python tests/datation/db_d05.py "$container"
echo 'D05 PostgreSQL OK'

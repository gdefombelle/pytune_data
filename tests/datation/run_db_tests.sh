#!/usr/bin/env bash
# PostgreSQL jetable uniquement. Aucun port publié, aucun volume hôte monté.
set -euo pipefail
cd "$(dirname "$0")/../.."
version=${1:-15}
migration=migrations/20261220_manufacturer_sources
facts_migration=migrations/20261221_manufacturer_facts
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
        db -c "INSERT INTO $table (manufacturer_id) VALUES ($target)"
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

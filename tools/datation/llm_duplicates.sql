-- Contrôle en lecture seule. Comme pour manufacturer.normalized_name,
-- retirer les accents des alias sans changer la casse ni la ponctuation.
SELECT m.id, m.company, m.created_at,
       (SELECT count(*) FROM pianomodel pm
        WHERE pm.manufacturer_id = m.id) AS model_count,
       -- Un piano peut porter les deux liens, ou un seul des deux.
       (SELECT count(*)
        FROM pianomodel_user p
        LEFT JOIN pianomodel pm ON pm.id = p.pianomodel_id
        WHERE p.manufacturer_id = m.id OR pm.manufacturer_id = m.id) AS piano_count
FROM manufacturer m
WHERE m.originated_by = 'llm'
  AND m.normalized_name IN (
      SELECT normalized_name FROM manufacturer WHERE originated_by = 'ref_2017'
      UNION ALL
      SELECT unaccent(alias) FROM manufacturer_alias
  )
ORDER BY m.company, m.id;

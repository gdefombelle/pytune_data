-- D04, toutes les lignes ci-dessous sont fictives.
\set ON_ERROR_STOP on
BEGIN;
INSERT INTO manufacturer (id, company, normalized_name, originated_by, status, match_key,
                          source, source_ref, source_key, made_by_id, is_white_label,
                          founded_year, closed_year, years_active, place, notes) VALUES
    (60101, 'Orvale', '', NULL, 0, 'orvale', 'ref_2017', 'H', 'ref_2017:d04-h', NULL, false,
     NULL, NULL, '2051–2060', 'Ville initiale', E'Historique, ligne 1\nligne 2'),
    (60102, 'Méravie', '', 'llm', -1, 'meravie', NULL, NULL, NULL, 60104, false,
     NULL, NULL, '2053–present', NULL, 'À conserver'),
    (60103, 'A. Orvale', '', 'ref_2017', 0, 'aorvale', 'ref_2017', 'A', 'ref_2017:d04-a', 60105, true,
     2050, 2061, NULL, 'Autre ville', 'Note propre au doublon'),
    (60104, 'B. Méravie', '', 'ref_2017', 0, 'bmeravie', 'ref_2017', 'B', 'ref_2017:d04-b', NULL, false,
     2063, 2068, NULL, NULL, NULL),
    (60105, 'Atelier fictif', '', NULL, 0, 'atelierfictif', NULL, NULL, NULL, 60104, false,
     NULL, NULL, NULL, NULL, NULL),
    (60106, 'C. Orvale', '', 'ref_2017', 0, 'corvale', 'ref_2017', 'C', 'ref_2017:d04-c', NULL, false,
     NULL, NULL, NULL, NULL, NULL),
    (60107, 'D. Méravie', '', 'ref_2017', 0, 'dmeravie', 'ref_2017', 'D', 'ref_2017:d04-d', NULL, false,
     NULL, NULL, NULL, NULL, NULL);

-- Aucun numéro sur la première cible. La deuxième possède déjà sa propre série.
INSERT INTO manufacturer_serial_numbers (manufacturer_id, serial_number, year, notes, kind,
                                          source, source_ref, internal_only) VALUES
    (60102, '970000021', 2054, 'Historique', 1, NULL, NULL, false),
    (60103, '0970000011', 2051, NULL, 0, 'ref_2017', 'A', true),
    (60103, '970000013', 2059, NULL, 0, 'ref_2017', 'A', true),
    (60104, '970000021', 2054, NULL, 0, 'ref_2017', 'B', true);

INSERT INTO manufacturer_alias (manufacturer_id, alias, match_key, kind, source) VALUES
    (60101, 'Orvalia', 'orvalia', 'former_name', NULL),
    (60103, 'Orvalia Co.', 'orvalia', 'see', 'ref_2017'),
    (60103, 'Orvaline', 'orvaline', 'spelling', 'ref_2017');
INSERT INTO manufacturer_fact (manufacturer_id, field, value, source, confidence, applied) VALUES
    (60101, 'place', 'Ville initiale', 'ref_2017', 90, true),
    (60103, 'place', 'Autre ville', 'ref_2017', 90, true),
    (60103, 'country', 'XX', 'ref_2017', 90, true);
COMMIT;

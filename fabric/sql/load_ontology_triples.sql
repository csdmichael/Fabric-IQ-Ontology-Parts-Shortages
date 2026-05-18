-- Fabric IQ: load materialized ontology triples into Lakehouse table.
-- Expected source file from deployment step:
--   Files/deployment/output/objects/ontology_triples.csv

-- Example pattern (adjust for your Fabric SQL endpoint/runtime):
-- COPY INTO ontology.ontology_triples
-- FROM 'Files/deployment/output/objects/ontology_triples.csv'
-- WITH (
--   FILE_TYPE = 'CSV',
--   FIELDTERMINATOR = ',',
--   ROWTERMINATOR = '0x0A',
--   FIRSTROW = 2
-- );

SELECT
  triple_id,
  subject,
  predicate,
  object,
  object_type,
  subject_prefix,
  predicate_prefix,
  object_prefix,
  ontology_name,
  loaded_at_utc
FROM ontology.ontology_triples;

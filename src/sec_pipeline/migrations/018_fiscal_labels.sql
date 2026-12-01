-- Fiscal year and fiscal period of each filing, read from its own DEI cover facts
-- (fiscal-labels-v1). Two reader views; no table, row or existing view changes.
-- sec_pipeline.fiscal_labels applies the same rules offline and to every stored
-- fact version; keep the two in step.

CREATE VIEW sec.dei_fiscal_facts AS
SELECT ff.filing_id, ff.source_document_id, ff.extraction_version, ff.id AS fact_id, ff.occurrence_key,
       ff.concept_namespace, ff.concept_name, ff.raw_value,
       regexp_replace(ff.raw_value, '^\s+|\s+$', '', 'g') AS value, ff.is_nil,
       jsonb_array_length(ff.dimensions) AS dimension_count, ff.period_kind, ff.period_start,
       CASE ff.period_kind WHEN 'duration' THEN ff.period_end ELSE ff.instant_date END AS context_end,
       ff.source_reference->>'context_ref' AS context_ref, ff.source_reference->>'xpath' AS xpath,
       ff.source_reference->'entity'->>'identifier' AS entity_identifier,
       (NOT ff.is_nil AND jsonb_array_length(ff.dimensions) = 0 AND ff.raw_value IS NOT NULL) AS qualified
FROM sec.financial_facts ff
WHERE ff.concept_name IN ('DocumentFiscalYearFocus', 'DocumentFiscalPeriodFocus', 'DocumentPeriodEndDate',
                          'DocumentType', 'CurrentFiscalYearEndDate')
  AND ff.concept_namespace ~ '^https?://xbrl\.sec\.gov/dei/[0-9]{4}(?:-[0-9]{2}-[0-9]{2}|q[1-4])?$';
COMMENT ON VIEW sec.dei_fiscal_facts IS
 'The five DEI cover facts behind fiscal labels, in every stored fact version, with locators. Qualified facts are undimensioned, not nil and have a value. Filter by filing_id.';

CREATE VIEW finance.filing_fiscal AS
SELECT s.company_id, s.cik, s.ticker, s.company_name, s.filing_id, s.accession_number, s.form, s.filing_date,
       s.reporting_period_end, s.amendment_of_id, s.processing_family, s.processing_set_id,
       s.fact_source_document_id, s.fact_extraction_version,
       CASE WHEN r.fiscal_status = 'passed' THEN s.dei_fiscal_year END AS fiscal_year,
       CASE WHEN r.fiscal_status = 'passed' THEN s.dei_fiscal_period END AS fiscal_period,
       CASE WHEN r.fiscal_status = 'passed' THEN 'FY' || s.dei_fiscal_year
            || CASE WHEN s.dei_fiscal_period = 'FY' THEN '' ELSE s.dei_fiscal_period END END AS fiscal_label,
       r.fiscal_status, r.fiscal_issues, s.dei_fiscal_year, s.dei_fiscal_period, s.dei_document_type,
       s.dei_period_end, s.dei_current_fiscal_year_end, s.dei_fact_ids,
       'fiscal-labels-v1'::text AS fiscal_label_version
FROM (
    -- Company sequence: original 10-K/10-Q labels must be unique and advance with report dates.
    -- Partitions lead with company_id, cik and ticker, so a filter on any of them is applied first.
    SELECT c.*,
           CASE WHEN c.sequence_rank IS NOT NULL THEN count(*) OVER (
               PARTITION BY c.company_id, c.cik, c.ticker, c.sequence_rank) END AS same_label_filings,
           CASE WHEN c.sequence_rank IS NOT NULL THEN lag(c.sequence_rank) OVER sequence END AS previous_rank,
           CASE WHEN c.sequence_rank IS NOT NULL THEN lead(c.sequence_rank) OVER sequence END AS next_rank
    FROM (
        SELECT b.*,
               CASE WHEN b.amendment_of_id IS NULL AND b.form IN ('10-K', '10-Q') AND b.dei_fiscal_year IS NOT NULL
                         AND b.dei_fiscal_period IN ('FY', 'Q1', 'Q2', 'Q3', 'Q4')
                    THEN b.dei_fiscal_year * 10 + b.period_rank END AS sequence_rank,
               array_remove(ARRAY[
                 CASE WHEN b.fact_source_document_id IS NULL THEN 'no_fact_scope'
                      WHEN b.dei_fact_count = 0 THEN 'no_dei_facts' END,
                 CASE WHEN b.dei_fact_count > 0 AND b.year_values IS NULL THEN 'fiscal_year_missing'
                      WHEN cardinality(b.year_values) > 1 THEN 'fiscal_year_conflict'
                      WHEN b.year_values IS NOT NULL AND b.dei_fiscal_year IS NULL THEN 'fiscal_year_invalid' END,
                 CASE WHEN b.dei_fact_count > 0 AND b.period_values IS NULL THEN 'fiscal_period_missing'
                      WHEN cardinality(b.period_values) > 1 THEN 'fiscal_period_conflict'
                      WHEN b.period_values IS NOT NULL AND b.dei_fiscal_period IS NULL THEN 'fiscal_period_invalid' END,
                 CASE WHEN b.dei_fact_count > 0 AND b.type_values IS NULL THEN 'document_type_missing'
                      WHEN cardinality(b.type_values) > 1 THEN 'document_type_conflict'
                      WHEN b.dei_document_type NOT IN (b.form, b.base_form) THEN 'document_type_mismatch' END,
                 CASE WHEN b.dei_fact_count > 0 AND b.end_values IS NULL THEN 'period_end_missing'
                      WHEN cardinality(b.end_values) > 1 THEN 'period_end_conflict'
                      WHEN b.end_values IS NOT NULL AND b.dei_period_end IS NULL THEN 'period_end_invalid' END,
                 CASE WHEN b.dei_period_end <> b.reporting_period_end THEN 'period_end_mismatch' END,
                 CASE WHEN b.base_form NOT IN ('10-K', '10-Q') THEN 'unsupported_form'
                      WHEN b.dei_fiscal_period IS NOT NULL
                       AND NOT (b.base_form = '10-K' AND b.dei_fiscal_period = 'FY'
                             OR b.base_form = '10-Q' AND b.dei_fiscal_period IN ('Q1', 'Q2', 'Q3'))
                      THEN 'form_period_mismatch' END,
                 CASE WHEN b.dei_period_end IS NOT NULL AND EXISTS (
                          SELECT 1 FROM unnest(b.period_context_ends) e WHERE e IS DISTINCT FROM b.dei_period_end)
                      THEN 'context_end_mismatch' END,
                 -- The quarter alone or the year to date: 13 or 14 weeks, or three months, per quarter.
                 CASE WHEN b.dei_fiscal_period IN ('FY', 'Q1', 'Q2', 'Q3', 'Q4') AND EXISTS (
                          SELECT 1 FROM unnest(b.period_context_days) d WHERE d IS NULL OR NOT CASE b.dei_fiscal_period
                            WHEN 'FY' THEN d BETWEEN 350 AND 380
                            WHEN 'Q1' THEN d BETWEEN 80 AND 100
                            WHEN 'Q2' THEN d BETWEEN 80 AND 100 OR d BETWEEN 170 AND 200
                            WHEN 'Q3' THEN d BETWEEN 80 AND 100 OR d BETWEEN 260 AND 290
                            ELSE d BETWEEN 80 AND 100 OR d BETWEEN 350 AND 380 END)
                      THEN 'context_length_mismatch' END,
                 -- The year end lies three months per remaining quarter ahead; 15 days earlier keeps a
                 -- 52/53-week year closing in early January on the prior year's name. A year ending from
                 -- January to March may be named for the year in which it began.
                 CASE WHEN b.dei_fiscal_year IS NOT NULL AND b.period_rank IS NOT NULL
                       AND coalesce(b.dei_period_end, b.reporting_period_end) IS NOT NULL
                       AND NOT (SELECT extract(year FROM y.anchor)::integer = b.dei_fiscal_year
                                    OR (extract(year FROM y.anchor)::integer = b.dei_fiscal_year + 1
                                        AND extract(month FROM y.anchor) <= 3)
                                FROM (SELECT (coalesce(b.dei_period_end, b.reporting_period_end)
                                              + make_interval(months => 3 * (4 - b.period_rank)))::date - 15 AS anchor) y)
                      THEN 'fiscal_year_implausible' END,
                 CASE WHEN EXISTS (SELECT 1 FROM unnest(b.entities) e WHERE e <> ltrim(b.cik, '0'))
                      THEN 'entity_mismatch' END
               ], NULL) AS filing_issues
        FROM (
            SELECT a.*, regexp_replace(a.form, '/A$', '') AS base_form,
                   CASE WHEN cardinality(a.year_values) = 1 AND a.year_values[1] ~ '^[0-9]{4}$'
                        THEN a.year_values[1]::integer END AS dei_fiscal_year,
                   CASE WHEN cardinality(a.period_values) = 1 AND a.period_values[1] IN
                             ('FY', 'Q1', 'Q2', 'Q3', 'Q4', 'H1', 'H2', 'M9', 'T1', 'T2', 'T3', 'M8', 'CY')
                        THEN a.period_values[1] END AS dei_fiscal_period,
                   CASE WHEN cardinality(a.period_values) = 1 THEN
                        CASE a.period_values[1] WHEN 'Q1' THEN 1 WHEN 'Q2' THEN 2 WHEN 'Q3' THEN 3
                                                WHEN 'Q4' THEN 4 WHEN 'FY' THEN 4 END END AS period_rank,
                   CASE WHEN cardinality(a.type_values) = 1 THEN a.type_values[1] END AS dei_document_type,
                   CASE WHEN cardinality(a.end_values) = 1 AND a.end_values[1] ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'
                             AND pg_input_is_valid(a.end_values[1], 'date')
                        THEN a.end_values[1]::date END AS dei_period_end,
                   CASE WHEN cardinality(a.fiscal_year_end_values) = 1 THEN a.fiscal_year_end_values[1] END
                        AS dei_current_fiscal_year_end
            FROM (
                SELECT f.company_id, f.cik, f.ticker, f.company_name, f.filing_id, f.accession_number, f.form,
                       f.filing_date, f.reporting_period_end, f.amendment_of_id, f.processing_family,
                       f.processing_set_id, f.fact_source_document_id, f.fact_extraction_version, d.*
                FROM finance.filing f
                LEFT JOIN LATERAL (
                    SELECT count(*) AS dei_fact_count,
                           array_agg(DISTINCT x.value) FILTER (WHERE x.qualified AND x.concept_name = 'DocumentFiscalYearFocus') AS year_values,
                           array_agg(DISTINCT x.value) FILTER (WHERE x.qualified AND x.concept_name = 'DocumentFiscalPeriodFocus') AS period_values,
                           array_agg(DISTINCT x.value) FILTER (WHERE x.qualified AND x.concept_name = 'DocumentType') AS type_values,
                           array_agg(DISTINCT x.value) FILTER (WHERE x.qualified AND x.concept_name = 'DocumentPeriodEndDate') AS end_values,
                           array_agg(DISTINCT x.value) FILTER (WHERE x.qualified AND x.concept_name = 'CurrentFiscalYearEndDate') AS fiscal_year_end_values,
                           array_agg(x.context_end) FILTER (WHERE x.qualified AND x.concept_name = 'DocumentFiscalPeriodFocus') AS period_context_ends,
                           array_agg(CASE WHEN x.period_kind = 'duration' THEN x.context_end - x.period_start + 1 END)
                               FILTER (WHERE x.qualified AND x.concept_name = 'DocumentFiscalPeriodFocus') AS period_context_days,
                           array_agg(DISTINCT ltrim(x.entity_identifier, '0')) FILTER (WHERE x.qualified AND x.entity_identifier <> '') AS entities,
                           array_agg(x.fact_id ORDER BY x.concept_name, x.occurrence_key) FILTER (WHERE x.fact_id IS NOT NULL) AS dei_fact_ids
                    FROM sec.dei_fiscal_facts x
                    WHERE x.filing_id = f.filing_id AND x.source_document_id = f.fact_source_document_id
                      AND x.extraction_version = f.fact_extraction_version
                ) d ON true
            ) a
        ) b
    ) c
    WINDOW sequence AS (PARTITION BY c.company_id, c.cik, c.ticker, c.sequence_rank IS NULL
                        ORDER BY coalesce(c.dei_period_end, c.reporting_period_end), c.filing_date, c.accession_number)
) s
CROSS JOIN LATERAL (
    SELECT i.issues AS fiscal_issues,
           CASE WHEN i.issues && ARRAY['no_fact_scope', 'no_dei_facts', 'fiscal_year_missing', 'fiscal_period_missing']
                THEN 'missing' WHEN cardinality(i.issues) > 0 THEN 'review_required' ELSE 'passed' END AS fiscal_status
    FROM (SELECT s.filing_issues || array_remove(ARRAY[
              CASE WHEN s.same_label_filings > 1 THEN 'duplicate_fiscal_label' END,
              CASE WHEN s.previous_rank > s.sequence_rank OR s.next_rank < s.sequence_rank
                   THEN 'fiscal_sequence_out_of_order' END], NULL) AS issues) i
) r;
COMMENT ON VIEW finance.filing_fiscal IS
 'One fiscal year, period and label (FY2026, FY2026Q1) per filing, from the DEI cover facts of the fact version finance.filing serves. Labels are NULL unless fiscal_status is passed; fiscal_issues gives the reasons. The fiscal year is the filer''s own (Walmart FY2027Q1 ends 2026-04-30). Tables, cells, chunks and metrics inherit it by filing_id. Fact periods are unchanged.';

DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sec_reader') THEN
    GRANT SELECT ON sec.dei_fiscal_facts, finance.filing_fiscal TO sec_reader;
  END IF;
END; $$;

-- bv.vw_part — business view of a part-plant.
-- Composed from ecc.marc + ecc.mbew + ecc.zmmforecast (v2 schema, datetime2 dates).
-- Demonstrates: the Part ontology entity binds to a VIRTUAL VIEW, never a raw physical table.

CREATE SCHEMA IF NOT EXISTS bv;
GO

CREATE OR ALTER VIEW bv.vw_part AS
WITH fc AS (
    SELECT  matnr,
            werks,
            AVG(TRY_CAST(cons AS float))           AS baseline_forecast_qty,
            COUNT(*)                                AS forecast_coverage_weeks
    FROM    ecc.zmmforecast
    GROUP BY matnr, werks
),
mtxt AS (
    SELECT  matnr,
            MAX(maktx) AS material_text
    FROM    ecc.zspm_shortages
    WHERE   maktx IS NOT NULL
    GROUP BY matnr
)
SELECT  marc.matnr,
        mtxt.material_text,
        marc.werks                                AS plant,
        TRY_CAST(marc.eisbe AS float)             AS safety_stock,
        TRY_CAST(marc.minbe AS float)             AS reorder_point,
        TRY_CAST(marc.mabst AS float)             AS max_stock,
        marc.ekgrp                                AS purchasing_group,
        mbew.bklas                                AS valuation_class,   -- v2 mbew adds bklas
        TRY_CAST(mbew.stprs AS float)             AS std_price,         -- v2 mbew adds stprs
        mbew.waers                                AS currency,          -- v2 mbew adds waers
        fc.baseline_forecast_qty,
        fc.forecast_coverage_weeks
FROM    ecc.marc
LEFT JOIN ecc.mbew  ON mbew.matnr = marc.matnr
LEFT JOIN mtxt      ON mtxt.matnr = marc.matnr
LEFT JOIN fc        ON fc.matnr   = marc.matnr AND fc.werks = marc.werks;
GO

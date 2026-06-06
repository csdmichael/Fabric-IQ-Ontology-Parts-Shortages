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
        marc.werks                                                AS werks,
        TRY_CAST(marc.eisbe AS float)                             AS safety_stock,
        TRY_CAST(marc.minbe AS float)                             AS reorder_point,
        TRY_CAST(marc.mabst AS float)                             AS max_stock,
        marc.ekgrp                                                AS purchasing_group,
        -- mbew in this lakehouse exposes only matnr/bwkey/lbkum;
        -- the v2 design called for bklas/stprs/waers (not yet sourced).
        CAST(NULL AS NVARCHAR(50))                                AS valuation_class,
        CAST(NULL AS FLOAT)                                       AS std_price,
        CAST(NULL AS NVARCHAR(10))                                AS currency,
        fc.baseline_forecast_qty,
        fc.forecast_coverage_weeks
FROM    ecc.marc
LEFT JOIN ecc.mbew  ON mbew.matnr = marc.matnr
LEFT JOIN mtxt      ON mtxt.matnr = marc.matnr
LEFT JOIN fc        ON fc.matnr   = marc.matnr AND fc.werks = marc.werks;
GO

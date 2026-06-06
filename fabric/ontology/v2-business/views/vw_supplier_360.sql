-- bv.vw_supplier_360 — business 360 view of a supplier.
-- Composed from mdm.supplier + aggregations of ecc.zspm_shortages + quality.rpt_nci_legacy + ml.pred_shortage_insights.

CREATE SCHEMA IF NOT EXISTS bv;
GO

CREATE OR ALTER VIEW bv.vw_supplier_360 AS
WITH open_agg AS (
    SELECT  lifnr,
            COUNT(*) AS open_shortage_count,
            -- pred_shortage_insights in this lakehouse exposes risk_score but no
            -- supplier_health_score; derive a health proxy = 1 - mean(risk_score).
            (1.0 - AVG(TRY_CAST(ml.risk_score AS float))) AS ml_supplier_health_score
    FROM    ecc.zspm_shortages s
    LEFT JOIN ml.pred_shortage_insights ml
           ON ml.shortage_id = s.zshortno
    WHERE   s.zdone_cd IS NULL OR s.zdone_cd = ''
    GROUP BY lifnr
),
cleared_agg AS (
    SELECT  lifnr,
            COUNT(*) AS cleared_shortage_count_90d,
            AVG(CASE WHEN s.zmudt <= s.zneed_dt THEN 1.0 ELSE 0.0 END) AS on_time_clearing_rate
    FROM    ecc.zspm_shortages s
    WHERE   s.zdone_cd IS NOT NULL
      AND   s.zdone_cd <> ''
      AND   s.zmudt >= DATEADD(day, -90, CAST(SYSUTCDATETIME() AS datetime2))
    GROUP BY lifnr
),
ncr_agg AS (
    SELECT  s.lifnr,
            COUNT(DISTINCT q.iqms_id) AS recent_ncr_count
    FROM    ecc.zspm_shortages s
    JOIN    quality.rpt_nci_legacy q ON q.part_number = s.matnr
    WHERE   q.date_opened >= DATEADD(day, -180, CAST(SYSUTCDATETIME() AS datetime2))
    GROUP BY s.lifnr
),
name_snap AS (
    SELECT  lifnr,
            MAX(name1) AS supplier_name
    FROM    ecc.zspm_shortages
    GROUP BY lifnr
)
SELECT  sup.supplier_code,
        COALESCE(ns.supplier_name, sup.supplier_code)        AS supplier_name,
        sup.supplier_business_mgr_text                       AS supplier_business_mgr,
        sup.scm_lead_text                                    AS scm_lead,
        sup.commodity_head_text                              AS commodity_head,
        COALESCE(o.open_shortage_count, 0)                   AS open_shortage_count,
        COALESCE(c.cleared_shortage_count_90d, 0)            AS cleared_shortage_count_90d,
        o.ml_supplier_health_score                           AS ml_supplier_health_score,
        COALESCE(n.recent_ncr_count, 0)                      AS recent_ncr_count,
        c.on_time_clearing_rate,
        CASE
            WHEN COALESCE(o.open_shortage_count, 0) = 0
                 AND COALESCE(n.recent_ncr_count, 0) = 0           THEN 'TIER1_HEALTHY'
            WHEN o.ml_supplier_health_score >= 0.75               THEN 'TIER1_HEALTHY'
            WHEN o.ml_supplier_health_score >= 0.50               THEN 'TIER2_WATCH'
            WHEN o.ml_supplier_health_score >= 0.25               THEN 'TIER3_AT_RISK'
            ELSE                                                       'TIER4_CRITICAL'
        END                                                  AS risk_tier
FROM    mdm.supplier sup
LEFT JOIN open_agg    o  ON o.lifnr  = sup.supplier_code
LEFT JOIN cleared_agg c  ON c.lifnr  = sup.supplier_code
LEFT JOIN ncr_agg     n  ON n.lifnr  = sup.supplier_code
LEFT JOIN name_snap   ns ON ns.lifnr = sup.supplier_code;
GO

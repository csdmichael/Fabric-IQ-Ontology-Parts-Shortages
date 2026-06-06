-- bv.vw_part_shortage_360 — the ONE operational entity an operator works on.
-- Blends ecc.zspm_shortages with the live ML signal bundle into a single row per shortage.
-- v1 required traversing FOUR entities (ShortageEvent + PredictedShortageRisk
-- + PredictedShortageInsight + PredictedActionRecommendation) to reason about
-- a single shortage. v2 collapses that into one PartShortage row.

CREATE SCHEMA IF NOT EXISTS bv;
GO

CREATE OR ALTER VIEW bv.vw_part_shortage_360 AS
WITH top_action AS (
    -- pred_action_recommendation has no is_top_recommendation flag in this lakehouse;
    -- pick the row with the highest action_confidence per shortage.
    SELECT  shortage_id,
            recommended_path,
            impact_usd,
            action_confidence,
            scored_at,
            model_version_id,
            ROW_NUMBER() OVER (PARTITION BY shortage_id
                               ORDER BY TRY_CAST(action_confidence AS float) DESC) AS rn
    FROM    ml.pred_action_recommendation
)
SELECT  s.zshortno                                         AS shortage_id,
        s.matnr,
        s.maktx                                            AS material_text,
        s.werks                                            AS plant,
        s.lifnr                                            AS supplier_code,
        COALESCE(sup_name.supplier_name, s.name1)          AS supplier_name,
        s.vbeln                                            AS sales_order,
        s.fcid                                             AS final_config_id,
        s.ztype                                            AS severity_band,
        TRY_CAST(s.shrt_qty AS float)                      AS qty_short,
        TRY_CAST(s.gap     AS float)                       AS gap_qty,
        DATEDIFF(day, CAST(SYSUTCDATETIME() AS datetime2), s.zneed_dt) AS days_until_need,
        s.zneed_dt                                         AS need_date,
        s.eindt                                            AS expected_delivery_date,
        s.shortdate                                        AS logged_at,
        s.zmudt                                            AS last_modified_at,
        CASE WHEN s.zdone_cd IS NULL OR s.zdone_cd = ''
             THEN 'OPEN'
             ELSE 'CLEARED'
        END                                                AS status,
        s.zdone_cd                                         AS clearing_code,
        TRY_CAST(r.risk_score AS float)                    AS ml_risk_score,
        r.risk_band                                        AS ml_risk_band,
        a.recommended_path                                 AS ml_recommended_path,
        TRY_CAST(a.impact_usd AS float)                    AS ml_expected_impact_usd,
        -- pred_shortage_insights exposes only the bundled risk_score; component scores
        -- (supplier_health / quality_risk / logistics_risk) are not yet sourced.
        CAST(NULL AS FLOAT)                                AS ml_supplier_health_score,
        CAST(NULL AS FLOAT)                                AS ml_quality_risk_score,
        CAST(NULL AS FLOAT)                                AS ml_logistics_risk_score,
        -- rationale is not present in pred_action_recommendation in this lakehouse.
        CAST(NULL AS NVARCHAR(MAX))                        AS ml_rationale,
        a.scored_at                                        AS ml_scored_at,
        a.model_version_id                                 AS ml_model_version_id
FROM    ecc.zspm_shortages s
LEFT JOIN (
    SELECT  shortage_id, MAX(risk_score) AS risk_score, MAX(risk_band) AS risk_band
    FROM    ml.pred_shortage_risk
    GROUP BY shortage_id
) r ON r.shortage_id = s.zshortno
LEFT JOIN top_action a
       ON  a.shortage_id = s.zshortno
       AND a.rn = 1
LEFT JOIN (
    SELECT  supplier_code, MAX(supplier_business_mgr_text) AS supplier_name
    FROM    mdm.supplier
    GROUP BY supplier_code
) sup_name ON sup_name.supplier_code = s.lifnr;
GO

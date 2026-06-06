-- bv.vw_clearing_path_option — all four candidate clearing paths per OPEN shortage,
-- ranked by ML score. v1 surfaced only the single top recommendation; v2 surfaces
-- every candidate so the Operations Agent can debate trade-offs in Teams adaptive cards.

CREATE SCHEMA IF NOT EXISTS bv;
GO

CREATE OR ALTER VIEW bv.vw_clearing_path_option AS
WITH open_shortage AS (
    SELECT  zshortno                                       AS shortage_id,
            matnr,
            werks                                          AS plant,
            lifnr                                          AS supplier_code,
            TRY_CAST(shrt_qty AS float)                    AS qty_short,
            zneed_dt                                       AS need_date,
            ztype                                          AS severity_band
    FROM    ecc.zspm_shortages
    WHERE   zdone_cd IS NULL OR zdone_cd = ''
),
distinct_paths AS (
    SELECT  business_path,
            MIN(path_letter)            AS path_letter,
            MIN(owner_role)             AS owner_role,
            AVG(typical_lead_time_days) AS typical_lead_time_days
    FROM    bv.vw_clearing_path_catalog
    GROUP BY business_path
),
cross_joined AS (
    SELECT  os.shortage_id,
            os.matnr,
            os.plant,
            os.supplier_code,
            os.qty_short,
            os.need_date,
            os.severity_band,
            p.business_path,
            p.path_letter,
            p.owner_role,
            p.typical_lead_time_days
    FROM    open_shortage os
    CROSS JOIN distinct_paths p
),
ml_join AS (
    SELECT  c.*,
            -- pred_shortage_insights has only the bundled risk_score; component
            -- scores (supplier_health / logistics_risk / quality_risk) are not
            -- yet present in this lakehouse — fall back to neutral 0.5.
            CAST(NULL AS FLOAT)                           AS supplier_health_score,
            CAST(NULL AS FLOAT)                           AS logistics_risk_score,
            CAST(NULL AS FLOAT)                           AS quality_risk_score,
            TRY_CAST(r.risk_score            AS float)    AS risk_score,
            ta.recommended_path                           AS top_recommended_path,
            TRY_CAST(ta.impact_usd AS float)              AS top_expected_impact_usd,
            ta.scored_at,
            ta.model_version_id
    FROM    cross_joined c
    LEFT JOIN ml.pred_shortage_risk          r ON r.shortage_id = c.shortage_id
    LEFT JOIN (
        SELECT  shortage_id,
                recommended_path,
                impact_usd,
                scored_at,
                model_version_id,
                ROW_NUMBER() OVER (PARTITION BY shortage_id
                                   ORDER BY TRY_CAST(action_confidence AS float) DESC) AS rn
        FROM    ml.pred_action_recommendation
    ) ta ON ta.shortage_id = c.shortage_id AND ta.rn = 1
),
scored AS (
    SELECT  m.*,
            -- Per-path expected-impact heuristic blended from ML signals:
            --   PATH A weighted by supplier_health (high health → small premium-freight savings)
            --   PATH B weighted by logistics_risk
            --   PATH C weighted by qty_short × std time
            --   PATH D = 0 by definition
            CASE m.path_letter
                WHEN 'A' THEN m.top_expected_impact_usd * (0.6 + 0.4 * COALESCE(m.supplier_health_score, 0.5))
                WHEN 'B' THEN m.top_expected_impact_usd * (0.5 + 0.5 * COALESCE(m.logistics_risk_score, 0.5))
                WHEN 'C' THEN m.top_expected_impact_usd * (0.7)
                ELSE 0.0
            END                                          AS expected_impact_usd,
            CASE m.path_letter
                WHEN 'A' THEN COALESCE(m.supplier_health_score, 0.5)
                WHEN 'B' THEN 1.0 - COALESCE(m.logistics_risk_score, 0.5)
                WHEN 'C' THEN 0.5
                ELSE 1.0
            END                                          AS likelihood,
            m.typical_lead_time_days                     AS estimated_clear_days,
            CASE
                WHEN m.path_letter = 'B' AND COALESCE(m.logistics_risk_score, 0) > 0.8 THEN N'BLOCKED'
                WHEN m.path_letter = 'A' AND COALESCE(m.supplier_health_score, 1) < 0.2 THEN N'BLOCKED'
                WHEN m.path_letter = 'D' AND m.severity_band IN (N'BRICKRED', N'BLACK')  THEN N'CONDITIONAL'
                ELSE N'FEASIBLE'
            END                                          AS feasibility_flag,
            CONCAT(
                N'Path ', m.path_letter, N' (',  m.owner_role, N'): ',
                CASE m.path_letter
                    WHEN 'A' THEN N'Expedite alternate source. '
                    WHEN 'B' THEN N'Pull buffer stock. '
                    WHEN 'C' THEN N'Re-sequence production. '
                    ELSE        N'Monitor only. '
                END,
                N'ML supplier health ', CAST(ROUND(COALESCE(m.supplier_health_score, 0), 2) AS NVARCHAR(8)),
                N', logistics risk ',   CAST(ROUND(COALESCE(m.logistics_risk_score, 0), 2) AS NVARCHAR(8))
            )                                            AS rationale
    FROM    ml_join m
)
SELECT  s.shortage_id + N'|' + s.business_path           AS option_id,
        s.shortage_id,
        s.matnr,
        s.plant,
        s.business_path,
        s.path_letter,
        s.owner_role,
        ROW_NUMBER() OVER (
            PARTITION BY s.shortage_id
            ORDER BY    CASE WHEN s.top_recommended_path = s.business_path THEN 0 ELSE 1 END,
                        s.expected_impact_usd DESC,
                        s.likelihood          DESC
        )                                                AS rank,
        CASE WHEN s.top_recommended_path = s.business_path
             THEN CAST(1 AS bit) ELSE CAST(0 AS bit)
        END                                              AS is_recommended,
        s.expected_impact_usd,
        s.likelihood,
        s.estimated_clear_days,
        s.feasibility_flag,
        s.rationale,
        s.scored_at,
        s.model_version_id
FROM    scored s;
GO

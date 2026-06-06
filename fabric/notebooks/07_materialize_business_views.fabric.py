# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   },
# META   "dependencies": {
# META     "lakehouse": {
# META       "default_lakehouse": "d487748c-006e-4945-a2ac-9ddb26c999f1",
# META       "default_lakehouse_name": "lh_part_shortages_v2",
# META       "default_lakehouse_workspace_id": "2b2c447d-86e1-4982-a5b6-09d2e0f3482d"
# META     }
# META   }
# META }

# MARKDOWN ********************

# # 07 - Materialize Business Views as Delta Tables
#
# Fabric ontology data bindings require **managed Delta tables in OneLake**;
# T-SQL views created in the SQL analytics endpoint are invisible to OneLake
# and cannot be used as ontology contextualization sources.
#
# This notebook materializes the 10 `bv.vw_*` business views as actual Delta
# tables at `lh_part_shortages_v2.bv.vw_*`. Each definition mirrors the
# corresponding T-SQL file under `fabric/ontology/v2-business/views/`,
# translated to Spark SQL:
#
#   * `N'X'`              → `'X'`
#   * `NVARCHAR(n|MAX)`   → `STRING`
#   * `DATETIME2`         → `TIMESTAMP`
#   * `FLOAT`             → `DOUBLE`
#   * `bit`               → `BOOLEAN`
#   * `a + N'|' + b`      → `concat(a, '|', b)`
#   * `DATEDIFF(day,a,b)` → `datediff(b, a)`     (note arg swap)
#   * `DATEADD(day,-n,x)` → `date_add(x, -n)`
#   * `SYSUTCDATETIME()`  → `current_timestamp()`
#
# The materialization order matters: catalog before event before option.

# CELL ********************

import json
from datetime import datetime, timezone


def run(name: str, select_sql: str) -> int:
    fq = f"bv.{name}"
    spark.sql(f"CREATE OR REPLACE TABLE {fq} USING DELTA AS\n{select_sql}")
    n = spark.sql(f"SELECT COUNT(*) AS n FROM {fq}").collect()[0]["n"]
    print(f"  materialized {fq:38s} {n} rows")
    return int(n)


spark.sql("CREATE SCHEMA IF NOT EXISTS bv")
print("schema bv ready")

# CELL ********************

# ----- 1) bv.vw_clearing_path_catalog ---------------------------------------
run("vw_clearing_path_catalog", """
WITH path_map AS (
    SELECT * FROM VALUES
        ('A1', 'PATH A: EXPEDITE ALTERNATE SOURCE',  'A', 'SBM',  3,  'Pull alternate-source PO and air-freight to receiving plant.'),
        ('A2', 'PATH A: EXPEDITE ALTERNATE SOURCE',  'A', 'SBM',  5,  'Authorise premium-freight on existing PO with primary supplier.'),
        ('B1', 'PATH B: PULL REGIONAL BUFFER STOCK', 'B', 'SCSP', 2,  'Transfer stock from regional buffer warehouse.'),
        ('B2', 'PATH B: PULL REGIONAL BUFFER STOCK', 'B', 'SCSP', 4,  'Reallocate inventory from a lower-priority machine build.'),
        ('C1', 'PATH C: RE-SEQUENCE PRODUCTION',     'C', 'MFG',  7,  'Re-sequence production schedule to absorb the gap.'),
        ('C2', 'PATH C: RE-SEQUENCE PRODUCTION',     'C', 'MFG',  10, 'Substitute approved alternate material per engineering MR.'),
        ('D1', 'PATH D: MONITOR ONLY',               'D', 'PMO',  0,  'Monitor; no action required - within tolerance.'),
        ('D2', 'PATH D: MONITOR ONLY',               'D', 'PMO',  0,  'Defer to next planning cycle.')
    AS p(path_code, business_path, path_letter, owner_role, typical_lead_time_days, description)
)
SELECT  m.path_code,
        COALESCE(z.zdesc, m.description)        AS path_label,
        m.business_path,
        m.path_letter,
        m.owner_role,
        m.typical_lead_time_days,
        m.description
FROM    path_map m
LEFT JOIN ecc.zsupp_code_mstr z ON z.zcode = m.path_code
""")

# CELL ********************

# ----- 2) bv.vw_part --------------------------------------------------------
run("vw_part", """
WITH fc AS (
    SELECT  matnr,
            werks,
            AVG(TRY_CAST(cons AS DOUBLE))      AS baseline_forecast_qty,
            COUNT(*)                            AS forecast_coverage_weeks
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
        TRY_CAST(marc.eisbe AS DOUBLE)                            AS safety_stock,
        TRY_CAST(marc.minbe AS DOUBLE)                            AS reorder_point,
        TRY_CAST(marc.mabst AS DOUBLE)                            AS max_stock,
        marc.ekgrp                                                AS purchasing_group,
        CAST(NULL AS STRING)                                      AS valuation_class,
        CAST(NULL AS DOUBLE)                                      AS std_price,
        CAST(NULL AS STRING)                                      AS currency,
        fc.baseline_forecast_qty,
        fc.forecast_coverage_weeks
FROM    ecc.marc marc
LEFT JOIN ecc.mbew  ON mbew.matnr = marc.matnr
LEFT JOIN mtxt      ON mtxt.matnr = marc.matnr
LEFT JOIN fc        ON fc.matnr   = marc.matnr AND fc.werks = marc.werks
""")

# CELL ********************

# ----- 3) bv.vw_supplier_360 ------------------------------------------------
run("vw_supplier_360", """
WITH open_agg AS (
    SELECT  s.lifnr,
            COUNT(*) AS open_shortage_count,
            (1.0 - AVG(TRY_CAST(ml.risk_score AS DOUBLE))) AS ml_supplier_health_score
    FROM    ecc.zspm_shortages s
    LEFT JOIN ml.pred_shortage_insights ml
           ON ml.shortage_id = s.zshortno
    WHERE   s.zdone_cd IS NULL OR s.zdone_cd = ''
    GROUP BY s.lifnr
),
cleared_agg AS (
    SELECT  s.lifnr,
            COUNT(*) AS cleared_shortage_count_90d,
            AVG(CASE WHEN s.zmudt <= s.zneed_dt THEN 1.0 ELSE 0.0 END) AS on_time_clearing_rate
    FROM    ecc.zspm_shortages s
    WHERE   s.zdone_cd IS NOT NULL
      AND   s.zdone_cd <> ''
      AND   s.zmudt >= date_add(current_timestamp(), -90)
    GROUP BY s.lifnr
),
ncr_agg AS (
    SELECT  s.lifnr,
            COUNT(DISTINCT q.iqms_id) AS recent_ncr_count
    FROM    ecc.zspm_shortages s
    JOIN    quality.rpt_nci_legacy q ON q.part_number = s.matnr
    WHERE   q.date_opened >= date_add(current_timestamp(), -180)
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
                 AND COALESCE(n.recent_ncr_count, 0) = 0          THEN 'TIER1_HEALTHY'
            WHEN o.ml_supplier_health_score >= 0.75              THEN 'TIER1_HEALTHY'
            WHEN o.ml_supplier_health_score >= 0.50              THEN 'TIER2_WATCH'
            WHEN o.ml_supplier_health_score >= 0.25              THEN 'TIER3_AT_RISK'
            ELSE                                                      'TIER4_CRITICAL'
        END                                                  AS risk_tier
FROM    mdm.supplier sup
LEFT JOIN open_agg    o  ON o.lifnr  = sup.supplier_code
LEFT JOIN cleared_agg c  ON c.lifnr  = sup.supplier_code
LEFT JOIN ncr_agg     n  ON n.lifnr  = sup.supplier_code
LEFT JOIN name_snap   ns ON ns.lifnr = sup.supplier_code
""")

# CELL ********************

# ----- 4) bv.vw_part_shortage_360 -------------------------------------------
run("vw_part_shortage_360", """
WITH top_action AS (
    SELECT  shortage_id,
            recommended_path,
            impact_usd,
            action_confidence,
            scored_at,
            model_version_id,
            ROW_NUMBER() OVER (PARTITION BY shortage_id
                               ORDER BY TRY_CAST(action_confidence AS DOUBLE) DESC) AS rn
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
        TRY_CAST(s.shrt_qty AS DOUBLE)                     AS qty_short,
        TRY_CAST(s.gap     AS DOUBLE)                      AS gap_qty,
        datediff(s.zneed_dt, current_timestamp())          AS days_until_need,
        s.zneed_dt                                         AS need_date,
        s.eindt                                            AS expected_delivery_date,
        s.shortdate                                        AS logged_at,
        s.zmudt                                            AS last_modified_at,
        CASE WHEN s.zdone_cd IS NULL OR s.zdone_cd = ''
             THEN 'OPEN'
             ELSE 'CLEARED'
        END                                                AS status,
        s.zdone_cd                                         AS clearing_code,
        TRY_CAST(r.risk_score AS DOUBLE)                   AS ml_risk_score,
        r.risk_band                                        AS ml_risk_band,
        a.recommended_path                                 AS ml_recommended_path,
        TRY_CAST(a.impact_usd AS DOUBLE)                   AS ml_expected_impact_usd,
        CAST(NULL AS DOUBLE)                               AS ml_supplier_health_score,
        CAST(NULL AS DOUBLE)                               AS ml_quality_risk_score,
        CAST(NULL AS DOUBLE)                               AS ml_logistics_risk_score,
        CAST(NULL AS STRING)                               AS ml_rationale,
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
) sup_name ON sup_name.supplier_code = s.lifnr
""")

# CELL ********************

# ----- 5) bv.vw_clearing_event ---------------------------------------------
run("vw_clearing_event", """
SELECT  concat(s.zshortno, '|', s.zdone_cd)                AS clearing_event_id,
        s.zshortno                                         AS shortage_id,
        s.matnr,
        s.werks                                            AS plant,
        s.lifnr                                            AS supplier_code,
        s.name1                                            AS supplier_name,
        s.zdone_cd                                         AS clearing_code,
        cm.zdesc                                           AS clearing_label,
        cat.business_path,
        cat.owner_role,
        s.ztype                                            AS severity_at_close,
        TRY_CAST(s.shrt_qty AS DOUBLE)                     AS cleared_qty,
        s.shortdate                                        AS shortage_logged_at,
        s.zmudt                                            AS cleared_at,
        datediff(s.zmudt, s.shortdate)                     AS days_to_clear,
        CASE WHEN s.zmudt <= s.zneed_dt THEN CAST(1 AS BOOLEAN) ELSE CAST(0 AS BOOLEAN) END
                                                           AS before_need_date,
        cat.owner_role                                     AS recorded_by_role
FROM    ecc.zspm_shortages s
LEFT JOIN ecc.zsupp_code_mstr cm ON cm.zcode = s.zdone_cd
LEFT JOIN bv.vw_clearing_path_catalog cat
                                  ON cat.path_code = s.zdone_cd
WHERE   s.zdone_cd IS NOT NULL
  AND   s.zdone_cd <> ''
""")

# CELL ********************

# ----- 6) bv.vw_clearing_path_option ----------------------------------------
run("vw_clearing_path_option", """
WITH open_shortage AS (
    SELECT  zshortno                                       AS shortage_id,
            matnr,
            werks                                          AS plant,
            lifnr                                          AS supplier_code,
            TRY_CAST(shrt_qty AS DOUBLE)                   AS qty_short,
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
            CAST(NULL AS DOUBLE)                          AS supplier_health_score,
            CAST(NULL AS DOUBLE)                          AS logistics_risk_score,
            CAST(NULL AS DOUBLE)                          AS quality_risk_score,
            TRY_CAST(r.risk_score AS DOUBLE)              AS risk_score,
            ta.recommended_path                           AS top_recommended_path,
            TRY_CAST(ta.impact_usd AS DOUBLE)             AS top_expected_impact_usd,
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
                                   ORDER BY TRY_CAST(action_confidence AS DOUBLE) DESC) AS rn
        FROM    ml.pred_action_recommendation
    ) ta ON ta.shortage_id = c.shortage_id AND ta.rn = 1
),
scored AS (
    SELECT  m.*,
            CASE m.path_letter
                WHEN 'A' THEN m.top_expected_impact_usd * (0.6 + 0.4 * COALESCE(m.supplier_health_score, 0.5))
                WHEN 'B' THEN m.top_expected_impact_usd * (0.5 + 0.5 * COALESCE(m.logistics_risk_score, 0.5))
                WHEN 'C' THEN m.top_expected_impact_usd * 0.7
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
                WHEN m.path_letter = 'B' AND COALESCE(m.logistics_risk_score, 0) > 0.8 THEN 'BLOCKED'
                WHEN m.path_letter = 'A' AND COALESCE(m.supplier_health_score, 1) < 0.2 THEN 'BLOCKED'
                WHEN m.path_letter = 'D' AND m.severity_band IN ('BRICKRED', 'BLACK')  THEN 'CONDITIONAL'
                ELSE 'FEASIBLE'
            END                                          AS feasibility_flag,
            concat(
                'Path ', m.path_letter, ' (',  m.owner_role, '): ',
                CASE m.path_letter
                    WHEN 'A' THEN 'Expedite alternate source. '
                    WHEN 'B' THEN 'Pull buffer stock. '
                    WHEN 'C' THEN 'Re-sequence production. '
                    ELSE        'Monitor only. '
                END,
                'ML supplier health ', CAST(ROUND(COALESCE(m.supplier_health_score, 0), 2) AS STRING),
                ', logistics risk ',   CAST(ROUND(COALESCE(m.logistics_risk_score, 0), 2) AS STRING)
            )                                            AS rationale
    FROM    ml_join m
)
SELECT  concat(s.shortage_id, '|', s.business_path)      AS option_id,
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
             THEN CAST(1 AS BOOLEAN) ELSE CAST(0 AS BOOLEAN)
        END                                              AS is_recommended,
        s.expected_impact_usd,
        s.likelihood,
        s.estimated_clear_days,
        s.feasibility_flag,
        s.rationale,
        s.scored_at,
        s.model_version_id
FROM    scored s
""")

# CELL ********************

# ----- 7) bv.vw_machine_build -----------------------------------------------
run("vw_machine_build", """
WITH milestone_latest AS (
    SELECT  knum,
            MAX(milestone_date) AS target_ship_date,
            MAX(milestone)      AS machine_status
    FROM    ecc.zpp_lpr_mch_detl
    WHERE   inactive IS NULL OR inactive = '' OR inactive = '0'
    GROUP BY knum
),
shortage_agg AS (
    SELECT  s.vbeln                                AS sales_order,
            s.fcid                                 AS final_config_id,
            COUNT(*)                               AS open_shortage_count,
            SUM(CASE WHEN s.ztype IN ('BRICKRED', 'BLACK') THEN 1 ELSE 0 END)
                                                   AS critical_shortage_count,
            SUM(TRY_CAST(i.impact_usd AS DOUBLE))
                                                   AS total_at_risk_usd
    FROM    ecc.zspm_shortages s
    LEFT JOIN ml.pred_shortage_insights i ON i.shortage_id = s.zshortno
    WHERE   s.zdone_cd IS NULL OR s.zdone_cd = ''
    GROUP BY s.vbeln, s.fcid
)
SELECT  concat(h.vbeln_vauf, '|', h.fcid)          AS build_id,
        h.vbeln_vauf                               AS sales_order,
        h.fcid                                     AS final_config_id,
        s.customer                                 AS customer,
        h.configtype                               AS product_family,
        m.target_ship_date,
        m.machine_status,
        COALESCE(sa.open_shortage_count,     0)    AS open_shortage_count,
        COALESCE(sa.critical_shortage_count, 0)    AS critical_shortage_count,
        COALESCE(sa.total_at_risk_usd,       0.0)  AS total_at_risk_usd
FROM    ecc.zpp_lpr_mch_head h
LEFT JOIN milestone_latest m ON m.knum = h.knum
LEFT JOIN shortage_agg     sa ON sa.sales_order   = h.vbeln_vauf
                              AND sa.final_config_id = h.fcid
LEFT JOIN (
    SELECT vbeln, MAX(customer) AS customer
    FROM   ecc.zspm_shortages
    WHERE  customer IS NOT NULL
    GROUP BY vbeln
) s ON s.vbeln = h.vbeln_vauf
""")

# CELL ********************

# ----- 8) bv.vw_machine_build_part -----------------------------------------
run("vw_machine_build_part", """
SELECT  h.vbeln_vauf                               AS sales_order,
        h.fcid                                     AS final_config_id,
        i.product                                  AS matnr
FROM    ecc.zpp_lpr_mch_head h
JOIN    ecc.zpp_lpr_mch_item i ON i.knum = h.knum
WHERE  (i.inactive IS NULL OR i.inactive = '' OR i.inactive = '0')
  AND   i.product IS NOT NULL
""")

# CELL ********************

# ----- 9) bv.vw_material_demand_plan ---------------------------------------
run("vw_material_demand_plan", """
WITH supply AS (
    SELECT  k.matnr,
            k.plwrk                                 AS plant,
            SUM(TRY_CAST(t.mng01 AS DOUBLE))        AS planned_supply_qty
    FROM    ecc.mdkp k
    JOIN    ecc.mdtb t ON t.dtnum = k.dtnum
    WHERE   t.plumi = '+'
    GROUP BY k.matnr, k.plwrk
),
demand AS (
    SELECT  k.matnr,
            k.plwrk                                 AS plant,
            SUM(TRY_CAST(t.mng01 AS DOUBLE))        AS planned_demand_qty
    FROM    ecc.mdkp k
    JOIN    ecc.mdtb t ON t.dtnum = k.dtnum
    WHERE   t.plumi = '-'
    GROUP BY k.matnr, k.plwrk
),
resv AS (
    SELECT  matnr,
            wempf                                   AS plant,
            COUNT(*)                                AS reservations_qty
    FROM    ecc.resb
    GROUP BY matnr, wempf
),
baseline AS (
    SELECT  matnr,
            werks                                   AS plant,
            AVG(TRY_CAST(cons AS DOUBLE))           AS baseline_forecast_mean_qty,
            COUNT(*)                                AS horizon_weeks
    FROM    ecc.zmmforecast
    GROUP BY matnr, werks
),
mlfc AS (
    SELECT  part_number                             AS matnr,
            plant,
            AVG(TRY_CAST(forecast_demand AS DOUBLE)) AS ml_forecast_mean_qty,
            CAST(NULL AS DOUBLE)                    AS ml_forecast_low,
            CAST(NULL AS DOUBLE)                    AS ml_forecast_high,
            MAX(scored_at)                          AS ml_scored_at
    FROM    ml.pred_demand_forecast
    GROUP BY part_number, plant
)
SELECT  concat(
            COALESCE(b.matnr, s.matnr, d.matnr, r.matnr, m.matnr),
            '|',
            COALESCE(b.plant, s.plant, d.plant, r.plant, m.plant)
        )                                                                AS plan_id,
        COALESCE(b.matnr, s.matnr, d.matnr, r.matnr, m.matnr)            AS matnr,
        COALESCE(b.plant, s.plant, d.plant, r.plant, m.plant)            AS plant,
        s.planned_supply_qty,
        d.planned_demand_qty,
        r.reservations_qty,
        b.baseline_forecast_mean_qty,
        m.ml_forecast_mean_qty,
        m.ml_forecast_low,
        m.ml_forecast_high,
        b.horizon_weeks,
        m.ml_scored_at
FROM    baseline b
FULL OUTER JOIN supply s ON s.matnr = b.matnr AND s.plant = b.plant
FULL OUTER JOIN demand d ON d.matnr = COALESCE(b.matnr, s.matnr) AND d.plant = COALESCE(b.plant, s.plant)
FULL OUTER JOIN resv   r ON r.matnr = COALESCE(b.matnr, s.matnr, d.matnr) AND r.plant = COALESCE(b.plant, s.plant, d.plant)
FULL OUTER JOIN mlfc   m ON m.matnr = COALESCE(b.matnr, s.matnr, d.matnr, r.matnr) AND m.plant = COALESCE(b.plant, s.plant, d.plant, r.plant)
""")

# CELL ********************

# ----- 10) bv.vw_purchase_commitment ----------------------------------------
run("vw_purchase_commitment", """
SELECT  concat(rpo.po_number, '|', rpo.po_line)             AS commitment_id,
        rpo.po_number,
        rpo.po_line,
        CAST(NULL AS STRING)                                AS matnr,
        CAST(NULL AS STRING)                                AS supplier_code,
        CAST(NULL AS STRING)                                AS supplier_name,
        CAST(NULL AS DOUBLE)                                AS order_qty,
        TRY_CAST(rpo.open_qty AS DOUBLE)                    AS open_qty,
        CAST(NULL AS TIMESTAMP)                             AS expected_delivery_date,
        rpo.po_final_create_date                            AS po_created_at,
        rpo.buyer_group,
        rpo.buyer_group_name,
        rpo.loekz                                           AS deletion_flag,
        CASE
            WHEN rpo.loekz = 'X'                                   THEN 'DELETED'
            WHEN TRY_CAST(rpo.open_qty AS DOUBLE) <= 0             THEN 'CLOSED'
            ELSE                                                        'OPEN'
        END                                                 AS status
FROM    scm.rpt_purchase_orders rpo
""")

# CELL ********************

# ----- 11) bv.vw_quality_signal --------------------------------------------
run("vw_quality_signal", """
WITH ncr AS (
    SELECT  part_number                              AS matnr,
            SUM(CASE WHEN is_closed = false OR is_closed IS NULL THEN 1 ELSE 0 END)
                                                     AS open_ncr_count,
            SUM(CASE WHEN date_opened >= date_add(current_timestamp(), -180)
                     THEN 1 ELSE 0 END)              AS ncr_count_180d,
            MAX(date_opened)                         AS last_ncr_date
    FROM    quality.rpt_nci_legacy
    GROUP BY part_number
),
pr AS (
    SELECT  pp.part_name                             AS matnr,
            SUM(CASE WHEN pr.state IS NOT NULL THEN 1 ELSE 0 END) AS recent_pr_count,
            MAX(current_timestamp())                 AS last_pr_date
    FROM    eng.zt_iplm_part_pr pp
    LEFT JOIN eng.zt_iplm_problem_report pr ON pr.name = pp.pr_name
    GROUP BY pp.part_name
)
SELECT  COALESCE(n.matnr, p.matnr)                   AS quality_signal_id,
        COALESCE(n.matnr, p.matnr)                   AS matnr,
        COALESCE(n.open_ncr_count, 0)                AS open_ncr_count,
        COALESCE(n.ncr_count_180d, 0)                AS ncr_count_180d,
        COALESCE(p.recent_pr_count, 0)               AS recent_pr_count,
        n.last_ncr_date,
        p.last_pr_date,
        CASE
            WHEN COALESCE(n.open_ncr_count, 0) >= 3
              OR COALESCE(p.recent_pr_count, 0) >= 3                          THEN 'HIGH'
            WHEN COALESCE(n.ncr_count_180d, 0) >= 1
              OR COALESCE(p.recent_pr_count, 0) >= 1                          THEN 'MEDIUM'
            ELSE                                                                   'LOW'
        END                                          AS severity_rating
FROM    ncr n
FULL OUTER JOIN pr p ON p.matnr = n.matnr
""")

# CELL ********************

# ----- summary --------------------------------------------------------------
counts = {}
for v in [
    "vw_clearing_path_catalog",
    "vw_part",
    "vw_supplier_360",
    "vw_part_shortage_360",
    "vw_clearing_event",
    "vw_clearing_path_option",
    "vw_machine_build",
    "vw_machine_build_part",
    "vw_material_demand_plan",
    "vw_purchase_commitment",
    "vw_quality_signal",
]:
    n = spark.sql(f"SELECT COUNT(*) AS n FROM bv.{v}").collect()[0]["n"]
    counts[v] = int(n)
    print(f"  bv.{v:30s} {n}")

result = {
    "status": "ok",
    "completed_at_utc": datetime.now(timezone.utc).isoformat(),
    "counts": counts,
}
print(json.dumps(result, indent=2))

# also exit value so the runner can parse
try:
    notebookutils.notebook.exit(json.dumps(result))
except Exception:
    pass

-- bv.vw_machine_build — flatten the v1 SalesOrderItem + MachineConfigHeader +
-- MachineConfigItem + MachineConfigDetail + Product chain into one row per
-- (sales_order, final_config_id) with rolled-up open-shortage exposure.

CREATE SCHEMA IF NOT EXISTS bv;
GO

CREATE OR ALTER VIEW bv.vw_machine_build AS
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
            SUM(CASE WHEN s.ztype IN (N'BRICKRED', N'BLACK') THEN 1 ELSE 0 END)
                                                    AS critical_shortage_count,
            SUM(TRY_CAST(i.expected_impact_usd AS float))
                                                    AS total_at_risk_usd
    FROM    ecc.zspm_shortages s
    LEFT JOIN ml.pred_shortage_insights i ON i.shortage_id = s.zshortno
    WHERE   s.zdone_cd IS NULL OR s.zdone_cd = ''
    GROUP BY s.vbeln, s.fcid
)
SELECT  h.vbeln_vauf + N'|' + h.fcid               AS build_id,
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
) s ON s.vbeln = h.vbeln_vauf;
GO

-- Helper view used by the MachineBuild ↔ Part many-to-many relationship.
CREATE OR ALTER VIEW bv.vw_machine_build_part AS
SELECT  h.vbeln_vauf                               AS sales_order,
        h.fcid                                     AS final_config_id,
        i.product                                  AS matnr
FROM    ecc.zpp_lpr_mch_head h
JOIN    ecc.zpp_lpr_mch_item i ON i.knum = h.knum
WHERE  (i.inactive IS NULL OR i.inactive = '' OR i.inactive = '0')
  AND   i.product IS NOT NULL;
GO

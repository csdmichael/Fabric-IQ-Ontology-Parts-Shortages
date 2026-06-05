-- bv.vw_material_demand_plan — single row per (matnr, plant) summarising the
-- supply / demand picture: planned supply, planned demand, reservations,
-- customer baseline forecast (zmmforecast), and the ML forward forecast
-- band (ml.pred_demand_forecast). Replaces the v1
-- MrpHeader + MrpElement + Reservation + DemandForecast + PredictedDemandForecast chain.

CREATE SCHEMA IF NOT EXISTS bv;
GO

CREATE OR ALTER VIEW bv.vw_material_demand_plan AS
WITH supply AS (
    SELECT  k.matnr,
            k.plwrk                                 AS plant,
            SUM(TRY_CAST(t.mng01 AS float))         AS planned_supply_qty
    FROM    ecc.mdkp k
    JOIN    ecc.mdtb t ON t.dtnum = k.dtnum
    WHERE   t.plumi = N'+'
    GROUP BY k.matnr, k.plwrk
),
demand AS (
    SELECT  k.matnr,
            k.plwrk                                 AS plant,
            SUM(TRY_CAST(t.mng01 AS float))         AS planned_demand_qty
    FROM    ecc.mdkp k
    JOIN    ecc.mdtb t ON t.dtnum = k.dtnum
    WHERE   t.plumi = N'-'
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
            AVG(TRY_CAST(cons AS float))            AS baseline_forecast_mean_qty,
            COUNT(*)                                AS horizon_weeks
    FROM    ecc.zmmforecast
    GROUP BY matnr, werks
),
mlfc AS (
    SELECT  matnr,
            plant,
            AVG(TRY_CAST(forecast_qty AS float))    AS ml_forecast_mean_qty,
            MIN(TRY_CAST(forecast_low  AS float))   AS ml_forecast_low,
            MAX(TRY_CAST(forecast_high AS float))   AS ml_forecast_high,
            MAX(scored_at)                          AS ml_scored_at
    FROM    ml.pred_demand_forecast
    GROUP BY matnr, plant
)
SELECT  COALESCE(b.matnr, s.matnr, d.matnr, r.matnr, m.matnr) + N'|' +
        COALESCE(b.plant, s.plant, d.plant, r.plant, m.plant)            AS plan_id,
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
FULL OUTER JOIN mlfc   m ON m.matnr = COALESCE(b.matnr, s.matnr, d.matnr, r.matnr) AND m.plant = COALESCE(b.plant, s.plant, d.plant, r.plant);
GO

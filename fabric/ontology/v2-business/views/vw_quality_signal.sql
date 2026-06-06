-- bv.vw_quality_signal — one row per material rolling up NCRs + problem-report history.

CREATE SCHEMA IF NOT EXISTS bv;
GO

CREATE OR ALTER VIEW bv.vw_quality_signal AS
WITH ncr AS (
    SELECT  part_number                              AS matnr,
            -- quality.rpt_nci_legacy.is_closed is BIT (not varchar).
            SUM(CASE WHEN is_closed = 0 OR is_closed IS NULL THEN 1 ELSE 0 END)
                                                     AS open_ncr_count,
            SUM(CASE WHEN date_opened >= DATEADD(day, -180, CAST(SYSUTCDATETIME() AS datetime2))
                     THEN 1 ELSE 0 END)              AS ncr_count_180d,
            MAX(date_opened)                         AS last_ncr_date
    FROM    quality.rpt_nci_legacy
    GROUP BY part_number
),
pr AS (
    SELECT  pp.part_name                             AS matnr,
            SUM(CASE WHEN pr.state IS NOT NULL THEN 1 ELSE 0 END) AS recent_pr_count,
            MAX(CAST(SYSUTCDATETIME() AS datetime2)) AS last_pr_date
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
              OR COALESCE(p.recent_pr_count, 0) >= 3                          THEN N'HIGH'
            WHEN COALESCE(n.ncr_count_180d, 0) >= 1
              OR COALESCE(p.recent_pr_count, 0) >= 1                          THEN N'MEDIUM'
            ELSE                                                                   N'LOW'
        END                                          AS severity_rating
FROM    ncr n
FULL OUTER JOIN pr p ON p.matnr = n.matnr;
GO

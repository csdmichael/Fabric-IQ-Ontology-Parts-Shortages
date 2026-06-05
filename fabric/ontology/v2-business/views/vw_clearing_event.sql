-- bv.vw_clearing_event — first-class business entity for clearing actions.
-- Materialises the SHORTAGE DISPOSITION event (when zdone_cd is populated) as
-- its own ontology entity with timeline, owner role, severity-at-close,
-- and the business path classification (PATH A..D).
-- This is the centerpiece of v2: clearing events are now first-class.

CREATE SCHEMA IF NOT EXISTS bv;
GO

CREATE OR ALTER VIEW bv.vw_clearing_event AS
SELECT  s.zshortno + N'|' + s.zdone_cd                     AS clearing_event_id,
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
        TRY_CAST(s.shrt_qty AS float)                      AS cleared_qty,
        s.shortdate                                        AS shortage_logged_at,
        s.zmudt                                            AS cleared_at,
        DATEDIFF(day, s.shortdate, s.zmudt)                AS days_to_clear,
        CASE WHEN s.zmudt <= s.zneed_dt THEN CAST(1 AS bit) ELSE CAST(0 AS bit) END
                                                           AS before_need_date,
        cat.owner_role                                     AS recorded_by_role
FROM    ecc.zspm_shortages s
LEFT JOIN ecc.zsupp_code_mstr cm   ON cm.zcode = s.zdone_cd
LEFT JOIN bv.vw_clearing_path_catalog cat
                                   ON cat.path_code = s.zdone_cd
WHERE   s.zdone_cd IS NOT NULL
  AND   s.zdone_cd <> '';
GO

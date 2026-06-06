-- bv.vw_clearing_path_catalog — reference entity classifying the four business clearing paths.
-- Left-joins ecc.zsupp_code_mstr to a static path-classification CTE so every raw
-- disposition code rolls up to PATH A..D with an owner role and typical lead time.
--
-- PATH A: EXPEDITE ALTERNATE SOURCE  (SBM)
-- PATH B: PULL REGIONAL BUFFER STOCK (SCSP)
-- PATH C: RE-SEQUENCE PRODUCTION     (MFG / PMO)
-- PATH D: MONITOR ONLY               (PMO)

CREATE SCHEMA IF NOT EXISTS bv;
GO

CREATE OR ALTER VIEW bv.vw_clearing_path_catalog AS
WITH path_map AS (
    --   path_code, business_path, path_letter, owner_role, typical_lead_time_days, description
    SELECT * FROM (VALUES
        (N'A1', N'PATH A: EXPEDITE ALTERNATE SOURCE',  N'A', N'SBM',  3,  N'Pull alternate-source PO and air-freight to receiving plant.'),
        (N'A2', N'PATH A: EXPEDITE ALTERNATE SOURCE',  N'A', N'SBM',  5,  N'Authorise premium-freight on existing PO with primary supplier.'),
        (N'B1', N'PATH B: PULL REGIONAL BUFFER STOCK', N'B', N'SCSP', 2,  N'Transfer stock from regional buffer warehouse.'),
        (N'B2', N'PATH B: PULL REGIONAL BUFFER STOCK', N'B', N'SCSP', 4,  N'Reallocate inventory from a lower-priority machine build.'),
        (N'C1', N'PATH C: RE-SEQUENCE PRODUCTION',     N'C', N'MFG',  7,  N'Re-sequence production schedule to absorb the gap.'),
        (N'C2', N'PATH C: RE-SEQUENCE PRODUCTION',     N'C', N'MFG',  10, N'Substitute approved alternate material per engineering MR.'),
        (N'D1', N'PATH D: MONITOR ONLY',               N'D', N'PMO',  0,  N'Monitor; no action required — within tolerance.'),
        (N'D2', N'PATH D: MONITOR ONLY',               N'D', N'PMO',  0,  N'Defer to next planning cycle.')
    ) AS p(path_code, business_path, path_letter, owner_role, typical_lead_time_days, description)
)
SELECT  m.path_code,
        COALESCE(z.zdesc, m.description)        AS path_label,
        m.business_path,
        m.path_letter,
        m.owner_role,
        m.typical_lead_time_days,
        m.description
FROM    path_map m
LEFT JOIN ecc.zsupp_code_mstr z ON z.zcode = m.path_code;
GO

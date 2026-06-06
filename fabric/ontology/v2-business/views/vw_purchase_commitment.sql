-- bv.vw_purchase_commitment — one row per PO line with supplier name resolved inline.

CREATE SCHEMA IF NOT EXISTS bv;
GO

CREATE OR ALTER VIEW bv.vw_purchase_commitment AS
-- scm.rpt_purchase_orders in this lakehouse exposes only po_number, po_line,
-- po_final_create_date, po_line_creation_date, buyer_group(_name), loekz, open_qty.
-- matnr / order_qty / expected_delivery_date are not yet sourced; the supplier
-- code lives in ecc.ekko.lifnr which is also absent here — so supplier_code and
-- supplier_name are NULL until those fields land.
SELECT  rpo.po_number + N'|' + rpo.po_line                  AS commitment_id,
        rpo.po_number,
        rpo.po_line,
        CAST(NULL AS NVARCHAR(40))                          AS matnr,
        CAST(NULL AS NVARCHAR(20))                          AS supplier_code,
        CAST(NULL AS NVARCHAR(200))                         AS supplier_name,
        CAST(NULL AS FLOAT)                                 AS order_qty,
        TRY_CAST(rpo.open_qty AS float)                     AS open_qty,
        CAST(NULL AS DATETIME2)                             AS expected_delivery_date,
        rpo.po_final_create_date                            AS po_created_at,
        rpo.buyer_group,
        rpo.buyer_group_name,
        rpo.loekz                                           AS deletion_flag,
        CASE
            WHEN rpo.loekz = N'X'                                   THEN N'DELETED'
            WHEN TRY_CAST(rpo.open_qty AS float) <= 0               THEN N'CLOSED'
            ELSE                                                         N'OPEN'
        END                                                 AS status
FROM    scm.rpt_purchase_orders rpo;
GO

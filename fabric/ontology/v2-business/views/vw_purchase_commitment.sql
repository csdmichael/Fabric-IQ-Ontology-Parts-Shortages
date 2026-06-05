-- bv.vw_purchase_commitment — one row per PO line with supplier name resolved inline.

CREATE SCHEMA IF NOT EXISTS bv;
GO

CREATE OR ALTER VIEW bv.vw_purchase_commitment AS
SELECT  rpo.po_number + N'|' + rpo.po_line                  AS commitment_id,
        rpo.po_number,
        rpo.po_line,
        rpo.matnr,
        ekko.lifnr                                          AS supplier_code,
        sup.supplier_business_mgr_text                      AS supplier_name,
        TRY_CAST(rpo.order_qty AS float)                    AS order_qty,
        TRY_CAST(rpo.open_qty  AS float)                    AS open_qty,
        rpo.expected_delivery_date,
        rpo.po_final_create_date                            AS po_created_at,
        rpo.buyer_group,
        rpo.buyer_group_name,
        rpo.loekz                                           AS deletion_flag,
        CASE
            WHEN rpo.loekz = N'X'                                   THEN N'DELETED'
            WHEN TRY_CAST(rpo.open_qty AS float) <= 0               THEN N'CLOSED'
            WHEN TRY_CAST(rpo.open_qty AS float) < TRY_CAST(rpo.order_qty AS float)
                                                                    THEN N'PARTIAL'
            ELSE                                                         N'OPEN'
        END                                                 AS status
FROM    scm.rpt_purchase_orders rpo
LEFT JOIN ecc.ekko          ON ekko.ebeln          = rpo.po_number
LEFT JOIN mdm.supplier sup  ON sup.supplier_code   = ekko.lifnr;
GO

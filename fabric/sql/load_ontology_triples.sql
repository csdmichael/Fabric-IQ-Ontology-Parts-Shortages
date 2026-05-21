-- Fabric IQ: strict customer contract scope (20 tables).
-- This script now performs a quick validation query over in-scope shortage data.

SELECT
  zshortno,
  matnr,
  werks,
  lifnr,
  ztype,
  gap,
  zneed_dt,
  eindt
FROM ecc.zspm_shortages;

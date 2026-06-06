-- Create-all-views script for the v2 business ontology.
-- Run against the SQL analytics endpoint for lh_part_shortages_v2.
-- Order matters: vw_clearing_path_catalog must exist before vw_clearing_event
-- and vw_clearing_path_option (both reference it).

:r vw_part.sql
GO
:r vw_supplier_360.sql
GO
:r vw_part_shortage_360.sql
GO
:r vw_clearing_path_catalog.sql
GO
:r vw_clearing_event.sql
GO
:r vw_clearing_path_option.sql
GO
:r vw_machine_build.sql
GO
:r vw_material_demand_plan.sql
GO
:r vw_purchase_commitment.sql
GO
:r vw_quality_signal.sql
GO

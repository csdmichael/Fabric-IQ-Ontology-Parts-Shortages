from __future__ import annotations

import argparse
import hashlib
import json
import random
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

TABLES = [
    'ecc.afko',
    'ecc.afpo',
    'ecc.aufk',
    'ecc.jest',
    'ecc.eord',
    'ecc.zmcmo_lifnr',
    'ecc.zspo_location',
    'ecc.t001w',
    'ecc.zmmfg_plant',
    'ecc.zopen_order_com',
    'ecc.zmmrr_peg',
    'ecc.vbuk',
    'ecc.vekp',
    'ecc.ztms_hu',
    'mdm.supplier',
    'mdm.material',
    'mdm.functional_location',
    'cdm.rpt_mast_snap',
    'cdm.rpt_ww_inventory_onhand_snapshot',
    'scm.rpt_purchase_orders',
    'eng.rpt_matbom_flat',
    'quality.rpt_nci_legacy',
    'quality.rpt_nce_legacy',
    'plan.vw_sobom_explosion',
    'ecc.mard',
    'ecc.mdtb',
    'ecc.mdkp',
    'ecc.marc',
    'ecc.zpp_lpr_mch_head',
    'ecc.zpp_lpr_mch_item',
    'ecc.zpp_lpr_mch_detl',
    'ecc.zpp_lpr_pom',
    'ecc.zpp_lpr_product',
    'ecc.zspm_shortages',
    'ecc.ekko',
    'ecc.zopen_order_po',
    'ecc.zsupp_code_mstr',
    'ecc.mbew',
    'ecc.resb',
    'ecc.vbap',
    'ecc.zmmforecast',
    'ecc.b502',
    'eng.zt_iplm_problem_report',
    'eng.zt_iplm_part_pr',
]

SEVERITY_PATH = {
    'critical': 'Path A: Expedite Alternate Source',
    'high': 'Path B: Materials Pull-in / Buffer Stock',
    'medium': 'Path C: PPO Re-sequence / Production Reschedule',
    'low': 'Path D: Monitor / Demand Change',
}


@dataclass
class Context:
    days: int
    seed: int
    start_date: date
    today: date
    rng: np.random.Generator


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _pick(rng: np.random.Generator, values: list[str], size: int) -> np.ndarray:
    return rng.choice(np.array(values, dtype=object), size=size)


def _random_dates(ctx: Context, size: int, max_back_days: int | None = None) -> pd.Series:
    span = max_back_days if max_back_days is not None else ctx.days
    offsets = ctx.rng.integers(0, span, size=size)
    return pd.Series(pd.to_datetime(ctx.today) - pd.to_timedelta(offsets, unit='D'))


def _base_dimensions(ctx: Context) -> dict[str, pd.DataFrame | list[str]]:
    plants = ['US01', 'SG02', 'IE03', 'MY04', 'US05']
    regions = ['NA', 'APAC', 'EMEA', 'LATAM', 'NA']
    countries = ['US', 'SG', 'IE', 'MY', 'US']

    suppliers = pd.DataFrame(
        {
            'supplier_id': [f'SUP-{i:04d}' for i in range(1, 161)],
            'supplier_name': [f'Supplier {i:03d}' for i in range(1, 161)],
            'risk_tier': _pick(ctx.rng, ['low', 'medium', 'high'], 160),
            'preferred_flag': ctx.rng.choice([True, False], size=160, p=[0.7, 0.3]),
            'lead_time_days': ctx.rng.integers(5, 55, size=160),
        }
    )

    materials = pd.DataFrame(
        {
            'material_id': [f'MAT-{i:05d}' for i in range(120, 920)],
            'material_desc': [f'Part Material {i:05d}' for i in range(120, 920)],
            'commodity': _pick(ctx.rng, ['Semiconductor', 'Mechanical', 'Electrical', 'Chemical'], 800),
            'abc_class': _pick(ctx.rng, ['A', 'B', 'C'], 800),
            'shelf_life_days': ctx.rng.integers(90, 1080, size=800),
        }
    )

    plants_df = pd.DataFrame(
        {
            'plant': plants,
            'plant_name': ['Austin', 'Singapore', 'Cork', 'Penang', 'Phoenix'],
            'region': regions,
            'country': countries,
        }
    )

    functional_locations = pd.DataFrame(
        {
            'location_id': [f'LOC-{i:04d}' for i in range(1, 81)],
            'plant': _pick(ctx.rng, plants, 80),
            'area_code': _pick(ctx.rng, ['ASSY', 'TEST', 'PACK', 'QMS'], 80),
            'work_center': [f'WC-{i:03d}' for i in range(1, 81)],
        }
    )

    return {
        'plants': plants,
        'suppliers': suppliers,
        'materials': materials,
        'plants_df': plants_df,
        'functional_locations': functional_locations,
    }


def _shortages(ctx: Context, materials: pd.DataFrame, suppliers: pd.DataFrame, plants: list[str]) -> pd.DataFrame:
    rows = ctx.days * 24
    demand_qty = ctx.rng.integers(120, 900, size=rows)
    onhand_qty = np.maximum(0, demand_qty - ctx.rng.integers(-100, 500, size=rows))
    lead_time = ctx.rng.integers(4, 55, size=rows)
    quality = ctx.rng.integers(0, 100, size=rows)
    logistics = ctx.rng.integers(0, 100, size=rows)

    gap_ratio = np.maximum(0.0, (demand_qty - onhand_qty) / np.maximum(demand_qty, 1))
    shortage_probability = np.round(
        gap_ratio * 0.46 + np.minimum(lead_time / 45, 1) * 0.24 + (quality / 100) * 0.16 + (logistics / 100) * 0.14,
        2,
    )

    severity = np.where(
        shortage_probability >= 0.8,
        'critical',
        np.where(shortage_probability >= 0.65, 'high', np.where(shortage_probability >= 0.45, 'medium', 'low')),
    )

    event_dates = pd.date_range(start=ctx.start_date, periods=ctx.days, freq='D').repeat(24)

    result = pd.DataFrame(
        {
            'shortage_id': [f'SH-{i:08d}' for i in range(1, rows + 1)],
            'event_date': pd.to_datetime(event_dates).date,
            'material_id': _pick(ctx.rng, materials['material_id'].tolist(), rows),
            'supplier_id': _pick(ctx.rng, suppliers['supplier_id'].tolist(), rows),
            'plant': _pick(ctx.rng, plants, rows),
            'demand_qty': demand_qty,
            'onhand_qty': onhand_qty,
            'lead_time_days': lead_time,
            'quality_risk_score': quality,
            'logistics_risk_score': logistics,
            'shortage_probability': shortage_probability,
            'severity': severity,
            'recommended_path': [SEVERITY_PATH[s] for s in severity],
            'is_shortage': shortage_probability >= 0.65,
        }
    )
    return result


def _generate_tables(ctx: Context) -> dict[str, pd.DataFrame]:
    base = _base_dimensions(ctx)
    plants = base['plants']
    suppliers = base['suppliers']
    materials = base['materials']
    shortages = _shortages(ctx, materials, suppliers, plants)

    afko_rows = ctx.days * 6
    afko = pd.DataFrame(
        {
            'order_id': [f'ORD-{i:08d}' for i in range(1, afko_rows + 1)],
            'plant': _pick(ctx.rng, plants, afko_rows),
            'material_id': _pick(ctx.rng, materials['material_id'].tolist(), afko_rows),
            'start_date': _random_dates(ctx, afko_rows, ctx.days).dt.date,
            'finish_date': _random_dates(ctx, afko_rows, ctx.days).dt.date,
        }
    )

    afpo = pd.DataFrame(
        {
            'order_id': np.repeat(afko['order_id'].values, 2),
            'item_id': [f'{i:04d}' for i in range(1, afko_rows * 2 + 1)],
            'material_id': _pick(ctx.rng, materials['material_id'].tolist(), afko_rows * 2),
            'req_qty': ctx.rng.integers(10, 1000, size=afko_rows * 2),
            'uom': _pick(ctx.rng, ['EA', 'KG', 'M'], afko_rows * 2),
        }
    )

    ekko_rows = ctx.days * 4
    ekko = pd.DataFrame(
        {
            'po_number': [f'PO-{i:09d}' for i in range(1, ekko_rows + 1)],
            'po_type': _pick(ctx.rng, ['NB', 'FO', 'ST'], ekko_rows),
            'company_code': _pick(ctx.rng, ['US10', 'SG20', 'IE30', 'MY40'], ekko_rows),
            'created_on': _random_dates(ctx, ekko_rows, ctx.days).dt.date,
            'vendor_id': _pick(ctx.rng, suppliers['supplier_id'].tolist(), ekko_rows),
        }
    )

    purchase_orders = pd.DataFrame(
        {
            'po_number': np.repeat(ekko['po_number'].values, 2),
            'line_id': [f'{i:04d}' for i in range(1, ekko_rows * 2 + 1)],
            'material_id': _pick(ctx.rng, materials['material_id'].tolist(), ekko_rows * 2),
            'supplier_id': _pick(ctx.rng, suppliers['supplier_id'].tolist(), ekko_rows * 2),
            'due_date': (_random_dates(ctx, ekko_rows * 2, ctx.days) + pd.to_timedelta(ctx.rng.integers(1, 45, size=ekko_rows * 2), unit='D')).dt.date,
            'qty': ctx.rng.integers(20, 1500, size=ekko_rows * 2),
            'status': _pick(ctx.rng, ['OPEN', 'PARTIAL', 'CLOSED'], ekko_rows * 2),
        }
    )

    zopen_order_po = purchase_orders[purchase_orders['status'] != 'CLOSED'].copy()
    zopen_order_po = zopen_order_po.rename(columns={'qty': 'open_qty'})[['po_number', 'line_id', 'material_id', 'open_qty', 'due_date']]

    bom_rows = 6000
    matbom = pd.DataFrame(
        {
            'assembly_material': _pick(ctx.rng, materials['material_id'].tolist(), bom_rows),
            'component_material': _pick(ctx.rng, materials['material_id'].tolist(), bom_rows),
            'component_qty': ctx.rng.integers(1, 20, size=bom_rows),
            'effective_from': _random_dates(ctx, bom_rows, ctx.days).dt.date,
            'effective_to': (pd.to_datetime(_random_dates(ctx, bom_rows, ctx.days)) + pd.to_timedelta(ctx.rng.integers(60, 540, size=bom_rows), unit='D')).dt.date,
        }
    )

    feedback_base = shortages.sample(frac=0.2, random_state=ctx.seed).reset_index(drop=True)
    feedback = pd.DataFrame(
        {
            'feedback_id': [f'FB-{i:08d}' for i in range(1, len(feedback_base) + 1)],
            'shortage_id': feedback_base['shortage_id'],
            'approved_path': feedback_base['recommended_path'],
            'approved_by': _pick(ctx.rng, ['SPM-US', 'SPM-APAC', 'SPM-EMEA'], len(feedback_base)),
            'comments': _pick(ctx.rng, ['Approved', 'Approved with expedite', 'Need follow-up'], len(feedback_base)),
            'approved_at': pd.to_datetime(feedback_base['event_date']) + pd.to_timedelta(ctx.rng.integers(1, 96, size=len(feedback_base)), unit='h'),
            'outcome_status': _pick(ctx.rng, ['resolved', 'partially_resolved', 'pending'], len(feedback_base)),
        }
    )

    tables: dict[str, pd.DataFrame] = {
        'mdm.supplier': suppliers,
        'mdm.material': materials,
        'mdm.functional_location': base['functional_locations'],
        'ecc.t001w': base['plants_df'],
        'ecc.zmmfg_plant': pd.DataFrame(
            {
                'plant': plants,
                'business_unit': ['Systems', 'Systems', 'Compute', 'Compute', 'Network'],
                'manufacturing_group': ['MG-1', 'MG-1', 'MG-2', 'MG-2', 'MG-3'],
            }
        ),
        'ecc.zmcmo_lifnr': pd.DataFrame(
            {
                'supplier_id': suppliers['supplier_id'],
                'commodity_code': _pick(ctx.rng, ['CMC01', 'CMC02', 'CMC03', 'CMC04'], len(suppliers)),
                'managed_by': _pick(ctx.rng, ['Manager-A', 'Manager-B', 'Manager-C'], len(suppliers)),
            }
        ),
        'ecc.zspo_location': pd.DataFrame(
            {
                'supplier_id': suppliers['supplier_id'],
                'location_code': [f'LOC-{i:04d}' for i in range(1, len(suppliers) + 1)],
                'region': _pick(ctx.rng, ['NA', 'APAC', 'EMEA', 'LATAM'], len(suppliers)),
                'country': _pick(ctx.rng, ['US', 'SG', 'IE', 'MY', 'BR', 'MX'], len(suppliers)),
            }
        ),
        'ecc.afko': afko,
        'ecc.afpo': afpo,
        'ecc.aufk': pd.DataFrame(
            {
                'order_id': afko['order_id'],
                'order_type': _pick(ctx.rng, ['PP01', 'PP02', 'PP03'], len(afko)),
                'planner_group': _pick(ctx.rng, ['PLN-A', 'PLN-B', 'PLN-C'], len(afko)),
                'status': _pick(ctx.rng, ['REL', 'TECO', 'PCNF'], len(afko)),
                'created_on': _random_dates(ctx, len(afko), ctx.days).dt.date,
            }
        ),
        'ecc.jest': pd.DataFrame(
            {
                'object_number': [f'OBJ-{i:08d}' for i in range(1, len(afko) + 1)],
                'status_code': _pick(ctx.rng, ['I0001', 'I0002', 'I0045'], len(afko)),
                'status_text': _pick(ctx.rng, ['Created', 'Released', 'Confirmed'], len(afko)),
                'is_inactive': ctx.rng.choice([True, False], size=len(afko), p=[0.2, 0.8]),
                'status_date': _random_dates(ctx, len(afko), ctx.days).dt.date,
            }
        ),
        'ecc.eord': pd.DataFrame(
            {
                'material_id': _pick(ctx.rng, materials['material_id'].tolist(), len(materials)),
                'supplier_id': _pick(ctx.rng, suppliers['supplier_id'].tolist(), len(materials)),
                'valid_from': _random_dates(ctx, len(materials), ctx.days).dt.date,
                'valid_to': (pd.to_datetime(_random_dates(ctx, len(materials), ctx.days)) + pd.to_timedelta(365, unit='D')).dt.date,
                'source_rank': ctx.rng.integers(1, 4, size=len(materials)),
            }
        ),
        'ecc.zopen_order_com': pd.DataFrame(
            {
                'order_id': afpo['order_id'],
                'line_id': afpo['item_id'],
                'commit_date': (_random_dates(ctx, len(afpo), ctx.days) + pd.to_timedelta(ctx.rng.integers(1, 30, size=len(afpo)), unit='D')).dt.date,
                'commit_qty': afpo['req_qty'] * ctx.rng.uniform(0.5, 1.0, size=len(afpo)),
            }
        ),
        'ecc.zmmrr_peg': pd.DataFrame(
            {
                'peg_id': [f'PEG-{i:08d}' for i in range(1, len(afpo) + 1)],
                'material_id': afpo['material_id'],
                'demand_ref': [f'DEM-{i:08d}' for i in range(1, len(afpo) + 1)],
                'pegged_qty': afpo['req_qty'] * ctx.rng.uniform(0.3, 1.2, size=len(afpo)),
            }
        ),
        'ecc.vbuk': pd.DataFrame(
            {
                'sales_doc': [f'SO-{i:09d}' for i in range(1, len(afko) + 1)],
                'overall_status': _pick(ctx.rng, ['A', 'B', 'C'], len(afko)),
                'delivery_status': _pick(ctx.rng, ['A', 'B', 'C'], len(afko)),
                'billing_status': _pick(ctx.rng, ['A', 'B', 'C'], len(afko)),
            }
        ),
        'ecc.vekp': pd.DataFrame(
            {
                'handling_unit': [f'HU-{i:09d}' for i in range(1, 7001)],
                'material_id': _pick(ctx.rng, materials['material_id'].tolist(), 7000),
                'qty': ctx.rng.integers(1, 300, size=7000),
                'warehouse': _pick(ctx.rng, ['WH-US', 'WH-SG', 'WH-IE', 'WH-MY'], 7000),
            }
        ),
        'ecc.ztms_hu': pd.DataFrame(
            {
                'handling_unit': [f'HU-{i:09d}' for i in range(1, 7001)],
                'shipment_id': [f'SHP-{i:09d}' for i in range(1, 7001)],
                'planned_departure': _random_dates(ctx, 7000, ctx.days),
                'eta': _random_dates(ctx, 7000, ctx.days) + pd.to_timedelta(ctx.rng.integers(1, 12, size=7000), unit='D'),
            }
        ),
        'cdm.rpt_mast_snap': pd.DataFrame(
            {
                'snapshot_date': _random_dates(ctx, 20000, ctx.days).dt.date,
                'material_id': _pick(ctx.rng, materials['material_id'].tolist(), 20000),
                'plant': _pick(ctx.rng, plants, 20000),
                'available_qty': ctx.rng.integers(0, 2500, size=20000),
                'demand_qty': ctx.rng.integers(10, 3000, size=20000),
            }
        ),
        'cdm.rpt_ww_inventory_onhand_snapshot': pd.DataFrame(
            {
                'snapshot_week': _random_dates(ctx, 12000, ctx.days).dt.strftime('%G-W%V'),
                'material_id': _pick(ctx.rng, materials['material_id'].tolist(), 12000),
                'plant': _pick(ctx.rng, plants, 12000),
                'onhand_qty': ctx.rng.integers(0, 3000, size=12000),
            }
        ),
        'scm.rpt_purchase_orders': purchase_orders,
        'eng.rpt_matbom_flat': matbom,
        'quality.rpt_nci_legacy': pd.DataFrame(
            {
                'incident_id': [f'NCI-{i:08d}' for i in range(1, 2401)],
                'material_id': _pick(ctx.rng, materials['material_id'].tolist(), 2400),
                'supplier_id': _pick(ctx.rng, suppliers['supplier_id'].tolist(), 2400),
                'severity': _pick(ctx.rng, ['low', 'medium', 'high', 'critical'], 2400),
                'opened_on': _random_dates(ctx, 2400, ctx.days).dt.date,
                'closed_on': _random_dates(ctx, 2400, ctx.days).dt.date,
            }
        ),
        'quality.rpt_nce_legacy': pd.DataFrame(
            {
                'event_id': [f'NCE-{i:08d}' for i in range(1, 2201)],
                'material_id': _pick(ctx.rng, materials['material_id'].tolist(), 2200),
                'defect_type': _pick(ctx.rng, ['Cosmetic', 'Functional', 'Packaging', 'Documentation'], 2200),
                'event_date': _random_dates(ctx, 2200, ctx.days).dt.date,
                'disposition': _pick(ctx.rng, ['UseAsIs', 'Rework', 'Scrap'], 2200),
            }
        ),
        'plan.vw_sobom_explosion': pd.DataFrame(
            {
                'demand_id': [f'DEM-{i:09d}' for i in range(1, 6001)],
                'parent_material': _pick(ctx.rng, materials['material_id'].tolist(), 6000),
                'component_material': _pick(ctx.rng, materials['material_id'].tolist(), 6000),
                'required_qty': ctx.rng.integers(1, 100, size=6000),
                'due_date': _random_dates(ctx, 6000, ctx.days).dt.date,
            }
        ),
        'ecc.mard': pd.DataFrame(
            {
                'material_id': _pick(ctx.rng, materials['material_id'].tolist(), 25000),
                'plant': _pick(ctx.rng, plants, 25000),
                'storage_location': _pick(ctx.rng, ['S001', 'S002', 'S003', 'S004'], 25000),
                'unrestricted_stock': ctx.rng.integers(0, 5000, size=25000),
                'blocked_stock': ctx.rng.integers(0, 600, size=25000),
            }
        ),
        'ecc.mdtb': pd.DataFrame(
            {
                'planning_run_id': [f'RUN-{i:07d}' for i in range(1, 10001)],
                'material_id': _pick(ctx.rng, materials['material_id'].tolist(), 10000),
                'planned_qty': ctx.rng.integers(1, 3000, size=10000),
                'requirement_date': _random_dates(ctx, 10000, ctx.days).dt.date,
            }
        ),
        'ecc.mdkp': pd.DataFrame(
            {
                'planning_run_id': [f'RUN-{i:07d}' for i in range(1, 1501)],
                'run_date': _random_dates(ctx, 1500, ctx.days).dt.date,
                'planner': _pick(ctx.rng, ['PLN-A', 'PLN-B', 'PLN-C'], 1500),
                'planning_scope': _pick(ctx.rng, ['GLOBAL', 'PLANT', 'MATERIAL'], 1500),
            }
        ),
        'ecc.marc': pd.DataFrame(
            {
                'material_id': _pick(ctx.rng, materials['material_id'].tolist(), 18000),
                'plant': _pick(ctx.rng, plants, 18000),
                'mrp_type': _pick(ctx.rng, ['PD', 'VB', 'VV'], 18000),
                'lot_size': _pick(ctx.rng, ['EX', 'FX', 'HB'], 18000),
                'safety_stock': ctx.rng.integers(0, 800, size=18000),
            }
        ),
        'ecc.zpp_lpr_mch_head': pd.DataFrame(
            {
                'scenario_id': [f'SCN-{i:06d}' for i in range(1, 501)],
                'scenario_name': [f'Scenario {i:03d}' for i in range(1, 501)],
                'created_on': _random_dates(ctx, 500, ctx.days).dt.date,
                'status': _pick(ctx.rng, ['draft', 'approved', 'active'], 500),
            }
        ),
        'ecc.zpp_lpr_mch_item': pd.DataFrame(
            {
                'scenario_id': _pick(ctx.rng, [f'SCN-{i:06d}' for i in range(1, 501)], 6000),
                'item_id': [f'ITM-{i:07d}' for i in range(1, 6001)],
                'material_id': _pick(ctx.rng, materials['material_id'].tolist(), 6000),
                'demand_qty': ctx.rng.integers(10, 6000, size=6000),
            }
        ),
        'ecc.zpp_lpr_mch_detl': pd.DataFrame(
            {
                'scenario_id': _pick(ctx.rng, [f'SCN-{i:06d}' for i in range(1, 501)], 12000),
                'item_id': _pick(ctx.rng, [f'ITM-{i:07d}' for i in range(1, 6001)], 12000),
                'operation_seq': ctx.rng.integers(10, 120, size=12000),
                'workstation': _pick(ctx.rng, ['WS-100', 'WS-200', 'WS-300', 'WS-400'], 12000),
                'capacity_hours': np.round(ctx.rng.uniform(0.25, 18, size=12000), 2),
            }
        ),
        'ecc.zpp_lpr_pom': pd.DataFrame(
            {
                'plan_id': [f'POM-{i:07d}' for i in range(1, 3001)],
                'material_id': _pick(ctx.rng, materials['material_id'].tolist(), 3000),
                'target_qty': ctx.rng.integers(10, 8000, size=3000),
                'due_date': _random_dates(ctx, 3000, ctx.days).dt.date,
            }
        ),
        'ecc.zpp_lpr_product': pd.DataFrame(
            {
                'product_id': [f'PRD-{i:06d}' for i in range(1, 3001)],
                'product_family': _pick(ctx.rng, ['Compute', 'Storage', 'Network', 'IoT'], 3000),
                'release_status': _pick(ctx.rng, ['active', 'hold', 'retired'], 3000),
                'launch_date': _random_dates(ctx, 3000, ctx.days).dt.date,
            }
        ),
        'ecc.zspm_shortages': shortages,
        'ecc.ekko': ekko,
        'ecc.zopen_order_po': zopen_order_po,
        'ecc.zsupp_code_mstr': pd.DataFrame(
            {
                'supplier_code': suppliers['supplier_id'],
                'supplier_name': suppliers['supplier_name'],
                'region': _pick(ctx.rng, ['NA', 'APAC', 'EMEA', 'LATAM'], len(suppliers)),
                'quality_tier': _pick(ctx.rng, ['Q1', 'Q2', 'Q3'], len(suppliers)),
            }
        ),
        'ecc.mbew': pd.DataFrame(
            {
                'material_id': _pick(ctx.rng, materials['material_id'].tolist(), 12000),
                'valuation_area': _pick(ctx.rng, ['US01', 'SG02', 'IE03', 'MY04', 'US05'], 12000),
                'standard_price': np.round(ctx.rng.uniform(2, 1200, size=12000), 2),
                'moving_avg_price': np.round(ctx.rng.uniform(2, 1200, size=12000), 2),
            }
        ),
        'ecc.resb': pd.DataFrame(
            {
                'reservation_number': [f'RES-{i:08d}' for i in range(1, 14001)],
                'item_id': [f'{i:04d}' for i in range(1, 14001)],
                'material_id': _pick(ctx.rng, materials['material_id'].tolist(), 14000),
                'req_qty': ctx.rng.integers(1, 2000, size=14000),
                'req_date': _random_dates(ctx, 14000, ctx.days).dt.date,
            }
        ),
        'ecc.vbap': pd.DataFrame(
            {
                'sales_doc': [f'SO-{i:09d}' for i in range(1, 9001)],
                'item_id': [f'{i:04d}' for i in range(1, 9001)],
                'material_id': _pick(ctx.rng, materials['material_id'].tolist(), 9000),
                'order_qty': ctx.rng.integers(1, 1600, size=9000),
                'request_date': _random_dates(ctx, 9000, ctx.days).dt.date,
            }
        ),
        'ecc.zmmforecast': pd.DataFrame(
            {
                'forecast_month': _random_dates(ctx, 9000, ctx.days).dt.strftime('%Y-%m'),
                'material_id': _pick(ctx.rng, materials['material_id'].tolist(), 9000),
                'forecast_qty': ctx.rng.integers(10, 6000, size=9000),
                'version': _pick(ctx.rng, ['v1', 'v2', 'v3'], 9000),
            }
        ),
        'ecc.b502': pd.DataFrame(
            {
                'condition_record': [f'CR-{i:08d}' for i in range(1, 8001)],
                'material_id': _pick(ctx.rng, materials['material_id'].tolist(), 8000),
                'valid_from': _random_dates(ctx, 8000, ctx.days).dt.date,
                'valid_to': (pd.to_datetime(_random_dates(ctx, 8000, ctx.days)) + pd.to_timedelta(180, unit='D')).dt.date,
                'condition_value': np.round(ctx.rng.uniform(0.01, 0.35, size=8000), 4),
            }
        ),
        'eng.zt_iplm_problem_report': pd.DataFrame(
            {
                'report_id': [f'PRB-{i:08d}' for i in range(1, 3201)],
                'material_id': _pick(ctx.rng, materials['material_id'].tolist(), 3200),
                'issue_type': _pick(ctx.rng, ['Design', 'Supplier', 'Manufacturing', 'Logistics'], 3200),
                'opened_on': _random_dates(ctx, 3200, ctx.days).dt.date,
                'closed_on': _random_dates(ctx, 3200, ctx.days).dt.date,
                'impact_level': _pick(ctx.rng, ['low', 'medium', 'high', 'critical'], 3200),
            }
        ),
        'eng.zt_iplm_part_pr': pd.DataFrame(
            {
                'pr_id': [f'PPR-{i:08d}' for i in range(1, 3601)],
                'material_id': _pick(ctx.rng, materials['material_id'].tolist(), 3600),
                'requested_qty': ctx.rng.integers(1, 1000, size=3600),
                'request_date': _random_dates(ctx, 3600, ctx.days).dt.date,
                'approval_status': _pick(ctx.rng, ['requested', 'approved', 'rejected'], 3600),
            }
        ),
    }

    return tables | {'ecc.zspm_shortages_feedback': feedback}


def _validate(tables: dict[str, pd.DataFrame], ctx: Context) -> dict[str, object]:
    errors: list[str] = []
    warnings: list[str] = []

    expected = set(TABLES)
    generated = set(tables.keys()) - {'ecc.zspm_shortages_feedback'}
    missing = sorted(expected - generated)
    if missing:
        errors.append(f'Missing required tables: {missing}')

    shortages = tables['ecc.zspm_shortages']
    if len(shortages) != ctx.days * 24:
        errors.append(f'ecc.zspm_shortages row count mismatch. expected={ctx.days * 24}, actual={len(shortages)}')

    invalid_probability = shortages[(shortages['shortage_probability'] < 0) | (shortages['shortage_probability'] > 1)]
    if not invalid_probability.empty:
        errors.append(f'ecc.zspm_shortages has {len(invalid_probability)} rows with invalid probability values')

    severity_invalid = shortages[
        ((shortages['shortage_probability'] >= 0.8) & (shortages['severity'] != 'critical'))
        | ((shortages['shortage_probability'] >= 0.65) & (shortages['shortage_probability'] < 0.8) & (shortages['severity'] != 'high'))
        | ((shortages['shortage_probability'] >= 0.45) & (shortages['shortage_probability'] < 0.65) & (shortages['severity'] != 'medium'))
        | ((shortages['shortage_probability'] < 0.45) & (shortages['severity'] != 'low'))
    ]
    if not severity_invalid.empty:
        errors.append(f'ecc.zspm_shortages has {len(severity_invalid)} rows with invalid severity mapping')

    materials = set(tables['mdm.material']['material_id'])
    suppliers = set(tables['mdm.supplier']['supplier_id'])
    plants = set(tables['ecc.t001w']['plant'])

    shortage_fk_invalid = shortages[
        (~shortages['material_id'].isin(materials))
        | (~shortages['supplier_id'].isin(suppliers))
        | (~shortages['plant'].isin(plants))
    ]
    if not shortage_fk_invalid.empty:
        errors.append(f'ecc.zspm_shortages has {len(shortage_fk_invalid)} rows failing dimension foreign-key checks')

    feedback = tables['ecc.zspm_shortages_feedback']
    unknown_shortage = feedback[~feedback['shortage_id'].isin(shortages['shortage_id'])]
    if not unknown_shortage.empty:
        errors.append(f'ecc.zspm_shortages_feedback has {len(unknown_shortage)} rows pointing to unknown shortage_id values')

    if feedback['approved_path'].isna().mean() > 0.01:
        warnings.append('More than 1% of feedback rows are missing approved_path values')

    return {
        'status': 'passed' if not errors else 'failed',
        'errorCount': len(errors),
        'warningCount': len(warnings),
        'errors': errors,
        'warnings': warnings,
    }


def _write_outputs(output_dir: Path, tables: dict[str, pd.DataFrame], validation: dict[str, object], ctx: Context) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)

    manifest_rows: list[dict[str, object]] = []
    for table_name, frame in sorted(tables.items()):
        csv_path = output_dir / f'{table_name}.csv'
        frame.to_csv(csv_path, index=False)
        manifest_rows.append(
            {
                'table': table_name,
                'file': csv_path.name,
                'rows': int(len(frame)),
                'columns': list(frame.columns),
                'sha256': _sha256(csv_path),
            }
        )

    manifest = {
        'generatedAtUtc': datetime.now(UTC).isoformat(timespec='seconds').replace('+00:00', 'Z'),
        'seed': ctx.seed,
        'days': ctx.days,
        'totalTables': len(manifest_rows),
        'requiredTables': TABLES,
        'objects': manifest_rows,
        'validation': validation,
    }

    with (output_dir / 'object_generation_manifest.json').open('w', encoding='utf-8') as handle:
        json.dump(manifest, handle, indent=2)

    with (output_dir / 'data_quality_report.json').open('w', encoding='utf-8') as handle:
        json.dump(
            {
                'generatedAtUtc': manifest['generatedAtUtc'],
                'validation': validation,
                'summary': {
                    'tableCount': len(manifest_rows),
                    'totalRowCount': int(sum(r['rows'] for r in manifest_rows)),
                    'criticalTableRows': {
                        'ecc.zspm_shortages': int(len(tables['ecc.zspm_shortages'])),
                        'ecc.zspm_shortages_feedback': int(len(tables['ecc.zspm_shortages_feedback'])),
                    },
                },
            },
            handle,
            indent=2,
        )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description='Generate deterministic multi-table synthetic objects for Fabric IQ with validation artifacts.'
    )
    parser.add_argument('--days', type=int, default=730, help='Lookback window in days. Default: 730')
    parser.add_argument('--seed', type=int, default=42, help='Deterministic seed. Default: 42')
    parser.add_argument(
        '--output-dir',
        type=Path,
        default=Path('fabric/output/objects'),
        help='Output folder for generated object CSV files and manifests.',
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    random.seed(args.seed)
    np.random.seed(args.seed)

    today = date.today()
    ctx = Context(
        days=args.days,
        seed=args.seed,
        start_date=today - timedelta(days=args.days - 1),
        today=today,
        rng=np.random.default_rng(args.seed),
    )

    tables = _generate_tables(ctx)
    validation = _validate(tables, ctx)
    _write_outputs(args.output_dir, tables, validation, ctx)

    print('Fabric data objects generated.')
    print(f'Tables generated: {len(tables)}')
    print(f'Output directory: {args.output_dir.resolve()}')
    print(f'Validation status: {validation["status"]}')
    if validation['errors']:
        print('Validation errors:')
        for entry in validation['errors']:
            print(f' - {entry}')


if __name__ == '__main__':
    main()

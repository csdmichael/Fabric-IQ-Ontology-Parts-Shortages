from __future__ import annotations

import argparse
import json
import random
from datetime import date, timedelta
from pathlib import Path
from typing import Iterable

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
    'eng.zt_iplm_part_pr'
]


def daterange(start: date, days: int) -> Iterable[date]:
    for offset in range(days):
        yield start + timedelta(days=offset)


def build_shortage_records(days: int, seed: int) -> pd.DataFrame:
    random.seed(seed)
    start = date.today() - timedelta(days=days)
    materials = [f'MAT-{index:05d}' for index in range(120, 320)]
    suppliers = [f'SUP-{index:04d}' for index in range(10, 90)]
    plants = ['US01', 'SG02', 'IE03', 'MY04', 'US05']

    records: list[dict[str, object]] = []
    for current_day in daterange(start, days):
        for _ in range(24):
            demand_qty = random.randint(120, 900)
            onhand_qty = max(0, demand_qty - random.randint(-100, 500))
            gap_ratio = max(0.0, (demand_qty - onhand_qty) / max(demand_qty, 1))
            lead_time = random.randint(4, 55)
            quality = random.randint(0, 100)
            logistics = random.randint(0, 100)

            shortage_probability = round(
                gap_ratio * 0.46 + min(lead_time / 45, 1) * 0.24 + (quality / 100) * 0.16 + (logistics / 100) * 0.14,
                2
            )

            if shortage_probability >= 0.8:
                severity = 'critical'
                recommended_path = 'Path A: Expedite alternate supplier'
            elif shortage_probability >= 0.65:
                severity = 'high'
                recommended_path = 'Path B: Pull regional buffer stock'
            elif shortage_probability >= 0.45:
                severity = 'medium'
                recommended_path = 'Path C: Re-sequence production'
            else:
                severity = 'low'
                recommended_path = 'Path D: Monitor only'

            records.append(
                {
                    'shortage_id': f'SH-{current_day:%Y%m%d}-{random.randint(10000, 99999)}',
                    'event_date': current_day.isoformat(),
                    'material_id': random.choice(materials),
                    'supplier_id': random.choice(suppliers),
                    'plant': random.choice(plants),
                    'demand_qty': demand_qty,
                    'onhand_qty': onhand_qty,
                    'lead_time_days': lead_time,
                    'quality_risk_score': quality,
                    'logistics_risk_score': logistics,
                    'shortage_probability': shortage_probability,
                    'severity': severity,
                    'recommended_path': recommended_path,
                    'is_shortage': shortage_probability >= 0.65
                }
            )

    return pd.DataFrame(records)


def save_dataset(output_dir: Path, shortages: pd.DataFrame) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    shortages.to_csv(output_dir / 'ecc.zspm_shortages.csv', index=False)

    table_manifest = {
        'generated_table': 'ecc.zspm_shortages',
        'input_table_count': len(TABLES),
        'supported_tables': TABLES,
        'rows_generated': int(shortages.shape[0])
    }

    with (output_dir / 'dataset_manifest.json').open('w', encoding='utf-8') as handle:
        json.dump(table_manifest, handle, indent=2)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description='Generate 2 years of synthetic shortages data for Fabric.')
    parser.add_argument('--days', type=int, default=730, help='Number of days to generate. Default: 730')
    parser.add_argument('--seed', type=int, default=42, help='Random seed for repeatability.')
    parser.add_argument(
        '--output-dir',
        type=Path,
        default=Path('fabric/output'),
        help='Output directory for generated CSV and manifest.'
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    shortages = build_shortage_records(days=args.days, seed=args.seed)
    save_dataset(args.output_dir, shortages)

    print('Synthetic shortage dataset created successfully.')
    print(f'Rows: {shortages.shape[0]}')
    print(f'Output: {args.output_dir.resolve()}')


if __name__ == '__main__':
    main()

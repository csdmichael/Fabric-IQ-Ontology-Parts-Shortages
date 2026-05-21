"""Quick read-only inspection of the OneLake ML prediction tables."""

from __future__ import annotations

import json
import sys
from pathlib import Path

# Allow running from repo root: scripts/_inspect_ml_predictions.py
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "api"))

from onelake_sql import get_client  # type: ignore  # noqa: E402


def show(title: str, rows: list[dict]) -> None:
    print(f"\n=== {title} ===")
    print(json.dumps(rows, default=str, indent=2))


def main() -> int:
    c = get_client()

    show(
        "pred_shortage_risk top 5 by score",
        c.query(
            "select top 5 part_number, plant, shortage_id, risk_score, risk_band,"
            " days_until_need from dbo.pred_shortage_risk order by risk_score desc"
        ),
    )

    show(
        "pred_action_recommendation distribution",
        c.query(
            "select recommended_path, count(*) as n,"
            " avg(expected_impact_usd) as avg_impact_usd"
            " from dbo.pred_action_recommendation"
            " group by recommended_path order by n desc"
        ),
    )

    show(
        "pred_demand_forecast for MTL-1008",
        c.query(
            "select part_number, plant, forecast_week_starting,"
            " forecast_horizon_weeks, forecast_qty"
            " from dbo.pred_demand_forecast"
            " where part_number = 'MTL-1008'"
            " order by forecast_horizon_weeks"
        ),
    )

    cols = [
        r["COLUMN_NAME"]
        for r in c.query(
            "select COLUMN_NAME from INFORMATION_SCHEMA.COLUMNS"
            " where TABLE_NAME = 'pred_shortage_insights'"
            " order by ORDINAL_POSITION"
        )
    ]
    print(f"\npred_shortage_insights columns: {cols}")
    show(
        "pred_shortage_insights top 3",
        c.query("select top 3 * from dbo.pred_shortage_insights"),
    )

    return 0


if __name__ == "__main__":
    sys.exit(main())

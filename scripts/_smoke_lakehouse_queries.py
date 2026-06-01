"""Smoke-test the fixed lakehouse SQL queries against the live v2 endpoint."""
import sys, traceback
sys.path.insert(0, "api")
from datetime import date, timedelta
import onelake_queries as q

today = date.today()
date_from = (today - timedelta(days=30)).strftime("%Y%m%d")
date_to = today.strftime("%Y%m%d")

TESTS = [
    ("shortageKpi",         lambda: q.get_shortage_kpis(date_from=date_from, date_to=date_to)),
    ("shortageSeverity",    lambda: q.get_shortage_severity(date_from=date_from, date_to=date_to)),
    ("shortageTrend",       lambda: q.get_shortage_trend(date_from=date_from, date_to=date_to)),
    ("supplierHealth",      lambda: q.get_supplier_health(date_from=date_from, date_to=date_to)),
    ("predictionsInsights", lambda: q.get_predictions_insights(part_number=None, limit=5)),
    ("topAtRiskParts",      lambda: q.get_top_at_risk_parts(limit=5, date_from=date_from, date_to=date_to)),
]

for name, fn in TESTS:
    print(f"\n=== {name} ===")
    try:
        r = fn()
        print(f"  OK -> {type(r).__name__}", f"len={len(r)}" if hasattr(r, '__len__') else "")
        if isinstance(r, list) and r:
            print(f"  first: {r[0]}")
        elif isinstance(r, dict):
            for k, v in list(r.items())[:6]:
                print(f"    {k}: {v}")
    except Exception as e:
        print(f"  FAIL: {e}")
        traceback.print_exc()

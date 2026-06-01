"""One-shot diagnostic: dump the actual value distributions of
ztype, risk_band, recommended_path so we can see *why* the dashboard tiles
all show 0 and the ML output looks uniform."""

import sys

sys.path.insert(0, "api")
from onelake_sql import get_client  # noqa: E402

c = get_client()


def show(title: str, sql: str) -> None:
    print(f"\n=== {title} ===")
    try:
        rows = c.query(sql)
    except Exception as exc:  # noqa: BLE001
        print(f"  ERROR: {exc}")
        return
    if not rows:
        print("  (no rows)")
        return
    for r in rows:
        print(f"  {dict(r)}")


# 1. Source operational table — ztype distribution (the column the
#    severity tiles ultimately depend on).
show(
    "ecc.zspm_shortages — ztype distribution (open shortages)",
    """
    SELECT UPPER(ISNULL(ztype, '(blank)')) AS ztype,
           COUNT_BIG(*) AS n
    FROM ecc.zspm_shortages
    WHERE ISNULL(zdone_cd, '') = ''
    GROUP BY UPPER(ISNULL(ztype, '(blank)'))
    ORDER BY n DESC
    """,
)

show(
    "ecc.zspm_shortages — ztype distribution (ALL incl. resolved)",
    """
    SELECT UPPER(ISNULL(ztype, '(blank)')) AS ztype,
           COUNT_BIG(*) AS n
    FROM ecc.zspm_shortages
    GROUP BY UPPER(ISNULL(ztype, '(blank)'))
    ORDER BY n DESC
    """,
)

# 2. Source operational table — how many fall inside the dashboard's
#    default 30-day window (today - 30d → today) keyed on shortdate.
show(
    "ecc.zspm_shortages — total rows + open rows + max(shortdate)",
    """
    SELECT
        COUNT_BIG(*) AS total,
        SUM(CASE WHEN ISNULL(zdone_cd, '') = '' THEN 1 ELSE 0 END) AS open_rows,
        MIN(shortdate) AS min_shortdate,
        MAX(shortdate) AS max_shortdate
    FROM ecc.zspm_shortages
    """,
)

# 3. ML risk_band distribution
show(
    "ml.pred_shortage_risk — risk_band distribution",
    """
    SELECT risk_band, COUNT_BIG(*) AS n, MIN(risk_score) AS min_s,
           MAX(risk_score) AS max_s, AVG(risk_score) AS avg_s
    FROM ml.pred_shortage_risk
    GROUP BY risk_band
    ORDER BY n DESC
    """,
)

# 4. ML recommended_path distribution
show(
    "ml.pred_action_recommendation — recommended_path distribution",
    """
    SELECT recommended_path, COUNT_BIG(*) AS n,
           MIN(impact_usd) AS min_impact, MAX(impact_usd) AS max_impact
    FROM ml.pred_action_recommendation
    GROUP BY recommended_path
    ORDER BY n DESC
    """,
)

# 5. ML insights — joined view — distribution by risk_band + recommended_path
show(
    "ml.pred_shortage_insights — risk_band x recommended_path",
    """
    SELECT risk_band, recommended_path, COUNT_BIG(*) AS n
    FROM ml.pred_shortage_insights
    GROUP BY risk_band, recommended_path
    ORDER BY n DESC
    """,
)

# 6. Cross-check: how many open shortages have an insight row?
show(
    "Coverage: open shortages with pred_shortage_insights row",
    """
    SELECT
        SUM(CASE WHEN i.shortage_id IS NOT NULL THEN 1 ELSE 0 END) AS with_insight,
        SUM(CASE WHEN i.shortage_id IS NULL THEN 1 ELSE 0 END) AS without_insight,
        COUNT_BIG(*) AS open_total
    FROM ecc.zspm_shortages s
    LEFT JOIN ml.pred_shortage_insights i ON i.shortage_id = s.zshortno
    WHERE ISNULL(s.zdone_cd, '') = ''
    """,
)

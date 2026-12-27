"""Profile the Bronze GA sessions table: measure the traps before writing Silver rules.

Read-only. Runs inside an Airflow container, which has the settings and libraries:

    docker compose exec -T -e PYTHONPATH=/opt/airflow airflow-scheduler \
        python - < scripts/profile_bronze.py

Reads the whole table into memory (fine for the 8 loaded days; filter by date before
running it on the full window).
"""

from __future__ import annotations

import duckdb
import pyarrow as pa

from ingestion.config import SESSIONS_TABLE, load_settings
from ingestion.lakehouse import connect_catalog

# Each check: (title, SQL). `s` = one row per session, `h` = one row per hit,
# `p` = one row per product per hit. Views are defined in `register_views`.
CHECKS: list[tuple[str, str]] = [
    (
        "1. Rows per day (sessions)",
        "SELECT date, date_raw, COUNT(*) AS rows FROM s GROUP BY ALL ORDER BY date",
    ),
    (
        "2. totals.visits: values (NULL = session without interaction hits)",
        """SELECT totals.visits AS visits, COUNT(*) AS sessions,
                  ROUND(100 * COUNT(*) / SUM(COUNT(*)) OVER (), 2) AS pct
           FROM s GROUP BY ALL ORDER BY visits NULLS LAST""",
    ),
    (
        "3. NULL share of session measures (%)",
        """SELECT
             ROUND(100 * AVG((totals.visits IS NULL)::INT), 2)                  AS visits,
             ROUND(100 * AVG((totals.pageviews IS NULL)::INT), 2)               AS pageviews,
             ROUND(100 * AVG((totals.bounces IS NULL)::INT), 2)                 AS bounces,
             ROUND(100 * AVG((totals.transactions IS NULL)::INT), 2)            AS transactions,
             ROUND(100 * AVG((totals.totalTransactionRevenue IS NULL)::INT), 2) AS total_revenue,
             ROUND(100 * AVG((totals.timeOnSite IS NULL)::INT), 2)              AS time_on_site
           FROM s""",
    ),
    (
        "4. Zeros stored as 0 instead of NULL? (count of explicit 0)",
        """SELECT
             COUNT(*) FILTER (WHERE totals.bounces = 0)                 AS bounces_0,
             COUNT(*) FILTER (WHERE totals.transactions = 0)            AS transactions_0,
             COUNT(*) FILTER (WHERE totals.totalTransactionRevenue = 0) AS revenue_0
           FROM s""",
    ),
    (
        "5. Session key uniqueness: fullVisitorId + visitId + date",
        """SELECT COUNT(*) AS rows,
                  COUNT(DISTINCT (fullVisitorId, visitId, date)) AS distinct_keys,
                  COUNT(*) - COUNT(DISTINCT (fullVisitorId, visitId, date)) AS duplicates
           FROM s""",
    ),
    (
        "6. Without date in the key: visits split at midnight",
        """SELECT COUNT(*) AS visitor_visit_pairs_on_2_dates
           FROM (SELECT fullVisitorId, visitId FROM s GROUP BY ALL
                 HAVING COUNT(DISTINCT date) > 1)""",
    ),
    (
        "7. visitId alone: shared by different visitors?",
        """SELECT COUNT(*) AS visit_ids_with_2plus_visitors
           FROM (SELECT visitId FROM s GROUP BY ALL
                 HAVING COUNT(DISTINCT fullVisitorId) > 1)""",
    ),
    (
        "8. Identity columns: NULL share (%)",
        """SELECT ROUND(100 * AVG((fullVisitorId IS NULL)::INT), 2) AS fullVisitorId,
                  ROUND(100 * AVG((userId IS NULL)::INT), 2)        AS userId,
                  ROUND(100 * AVG((visitorId IS NULL)::INT), 2)     AS visitorId,
                  MIN(LENGTH(fullVisitorId)) AS min_len, MAX(LENGTH(fullVisitorId)) AS max_len
           FROM s""",
    ),
    (
        "9. Two clocks: visitStartTime (UTC, and US Pacific) on a different day from `date`",
        """SELECT COUNT(*) AS sessions,
                  COUNT(*) FILTER (WHERE CAST(to_timestamp(visitStartTime)
                                   AT TIME ZONE 'UTC' AS DATE) <> date) AS utc_day_differs,
                  COUNT(*) FILTER (WHERE CAST(to_timestamp(visitStartTime)
                                   AT TIME ZONE 'America/Los_Angeles' AS DATE) <> date)
                                   AS pacific_day_differs
           FROM s""",
    ),
    (
        "10. Placeholder share per dimension (% of sessions)",
        """WITH v AS (
             SELECT 'trafficSource.source' AS col, trafficSource.source AS val FROM s
             UNION ALL SELECT 'trafficSource.medium', trafficSource.medium FROM s
             UNION ALL SELECT 'trafficSource.campaign', trafficSource.campaign FROM s
             UNION ALL SELECT 'trafficSource.keyword', trafficSource.keyword FROM s
             UNION ALL SELECT 'channelGrouping', channelGrouping FROM s
             UNION ALL SELECT 'device.deviceCategory', device.deviceCategory FROM s
             UNION ALL SELECT 'device.browser', device.browser FROM s
             UNION ALL SELECT 'geoNetwork.country', geoNetwork.country FROM s
             UNION ALL SELECT 'geoNetwork.city', geoNetwork.city FROM s
           )
           SELECT col,
             ROUND(100 * AVG((val IS NULL)::INT), 1)                           AS "NULL",
             ROUND(100 * AVG((val = '(not set)')::INT), 1)                     AS "(not set)",
             ROUND(100 * AVG((val = 'not available in demo dataset')::INT), 1) AS "not available",
             ROUND(100 * AVG((val = '(none)')::INT), 1)                        AS "(none)",
             ROUND(100 * AVG((val = '(direct)')::INT), 1)                      AS "(direct)",
             ROUND(100 * AVG((val = '(other)')::INT), 1)                       AS "(other)"
           FROM v GROUP BY col ORDER BY col""",
    ),
    (
        "11. Channel grouping",
        """SELECT channelGrouping, COUNT(*) AS sessions
           FROM s GROUP BY ALL ORDER BY sessions DESC""",
    ),
    (
        "12. Hits: unnested rows vs totals.hits (fan-out size)",
        """SELECT (SELECT COUNT(*) FROM s) AS sessions,
                  (SELECT COUNT(*) FROM h) AS hit_rows,
                  (SELECT SUM(totals.hits) FROM s) AS sum_totals_hits,
                  ROUND((SELECT COUNT(*) FROM h) / (SELECT COUNT(*) FROM s), 1) AS hits_per_session,
                  (SELECT MAX(len(hits)) FROM s) AS max_hits_in_a_session""",
    ),
    (
        "13. Fan-out demo: SUM(totals.transactions) before and after UNNEST(hits)",
        """SELECT (SELECT SUM(totals.transactions) FROM s)         AS correct,
                  (SELECT SUM(session_transactions) FROM h)        AS after_unnest""",
    ),
    (
        "14. Hit types",
        "SELECT hit.type AS type, COUNT(*) AS hits FROM h GROUP BY ALL ORDER BY hits DESC",
    ),
    (
        "15. eCommerceAction.action_type values (stored as text)",
        """SELECT hit.eCommerceAction.action_type AS action_type,
                  typeof(hit.eCommerceAction.action_type) AS stored_as, COUNT(*) AS hits
           FROM h GROUP BY ALL ORDER BY action_type""",
    ),
    (
        "16. Product rows: impressions vs real product actions",
        """SELECT product.isImpression AS isImpression, COUNT(*) AS product_rows,
                  ROUND(100 * COUNT(*) / SUM(COUNT(*)) OVER (), 1) AS pct
           FROM p GROUP BY ALL ORDER BY isImpression NULLS LAST""",
    ),
    (
        "17. Bounced sessions: pageviews and transactions",
        """SELECT totals.pageviews AS pageviews, COUNT(*) AS bounced_sessions,
                  COUNT(*) FILTER (WHERE totals.transactions >= 1) AS with_transaction
           FROM s WHERE totals.bounces = 1 GROUP BY ALL ORDER BY pageviews NULLS LAST""",
    ),
    (
        "18. AVG trap on bounces",
        """SELECT AVG(totals.bounces) AS avg_bounces_wrong,
                  ROUND(COUNT(*) FILTER (WHERE totals.bounces = 1) / COUNT(*), 4)
                    AS bounce_rate_right
           FROM s WHERE totals.visits = 1""",
    ),
    (
        "19. Revenue in micros: session totals",
        """SELECT COUNT(totals.totalTransactionRevenue)        AS sessions_with_revenue,
                  MIN(totals.totalTransactionRevenue)          AS min_micros,
                  MAX(totals.totalTransactionRevenue)          AS max_micros,
                  ROUND(MIN(totals.totalTransactionRevenue) / 1e6, 2) AS min_usd,
                  ROUND(MEDIAN(totals.totalTransactionRevenue) / 1e6, 2) AS median_usd,
                  ROUND(MAX(totals.totalTransactionRevenue) / 1e6, 2) AS max_usd,
                  ROUND(SUM(totals.totalTransactionRevenue) / 1e6, 2) AS total_usd,
                  COUNT(*) FILTER (WHERE totals.totalTransactionRevenue < 0) AS negative
           FROM s""",
    ),
    (
        "20. Revenue fields compared (USD, all 8 days)",
        """SELECT
             (SELECT ROUND(SUM(totals.totalTransactionRevenue) / 1e6, 2) FROM s)
               AS total_transaction_revenue,
             (SELECT ROUND(SUM(totals.transactionRevenue) / 1e6, 2) FROM s)
               AS transaction_revenue_deprecated,
             (SELECT ROUND(SUM(hit.transaction.transactionRevenue) / 1e6, 2) FROM h)
               AS hit_transaction_revenue,
             (SELECT ROUND(SUM(product.productRevenue) / 1e6, 2) FROM p
              WHERE product.isImpression IS NOT TRUE)
               AS product_revenue""",
    ),
    (
        "21. Transactions: session totals vs distinct transaction IDs",
        """SELECT (SELECT SUM(totals.transactions) FROM s) AS sum_totals_transactions,
                  (SELECT COUNT(DISTINCT hit.transaction.transactionId) FROM h
                   WHERE hit.transaction.transactionId IS NOT NULL) AS distinct_transaction_ids,
                  (SELECT COUNT(*) FROM s WHERE totals.transactions >= 1) AS buying_sessions,
                  (SELECT MAX(totals.transactions) FROM s) AS max_per_session""",
    ),
    (
        "22. Purchase hits (action_type '6') vs sessions with transactions",
        """SELECT
             (SELECT COUNT(DISTINCT session_id) FROM h
              WHERE hit.eCommerceAction.action_type = '6') AS sessions_with_purchase_hit,
             (SELECT COUNT(*) FROM s WHERE totals.transactions >= 1)
               AS sessions_with_transactions""",
    ),
    (
        "23. Conversion by country, top 10 by sessions (rate with count)",
        """SELECT geoNetwork.country AS country,
                  COUNT(*) FILTER (WHERE totals.visits = 1) AS sessions,
                  COUNT(*) FILTER (WHERE totals.visits = 1 AND totals.transactions >= 1) AS buying,
                  ROUND(100 * buying / sessions, 2) AS conversion_pct
           FROM s GROUP BY ALL ORDER BY sessions DESC LIMIT 10""",
    ),
]


def load_sessions() -> pa.Table:
    """Read the whole Bronze sessions table."""
    catalog = connect_catalog(load_settings())
    return catalog.load_table(SESSIONS_TABLE).scan().to_arrow()


def register_views(con: duckdb.DuckDBPyConnection) -> None:
    """Create the three grains as views over the session table `bronze`."""
    con.execute("""
        CREATE VIEW s AS
        SELECT *, row_number() OVER () AS session_id FROM bronze""")
    con.execute("""
        CREATE VIEW h AS
        SELECT session_id, totals.transactions AS session_transactions, UNNEST(hits) AS hit
        FROM s""")
    con.execute("""
        CREATE VIEW p AS
        SELECT session_id, hit.hitNumber AS hit_number, UNNEST(hit.product) AS product
        FROM h""")


def main() -> None:
    bronze = load_sessions()  # noqa: F841 (DuckDB reads it by variable name)
    con = duckdb.connect()
    con.register("bronze", bronze)
    register_views(con)
    print(f"Bronze table {SESSIONS_TABLE}: {bronze.num_rows} rows\n")
    for title, sql in CHECKS:
        print(f"== {title}")
        try:
            con.sql(sql).show(max_width=160, max_rows=40)
        except duckdb.Error as error:
            print(f"   FAILED: {error}")
        print()


if __name__ == "__main__":
    main()

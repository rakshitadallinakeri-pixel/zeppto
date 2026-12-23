"""Core DuckDB data cleaning, unit economics, and 12-question pipeline for Zippto Night Owl."""

from pathlib import Path
import duckdb

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"

BASE_CTE = """
WITH raw_orders AS (
    SELECT * FROM read_csv_auto('{data_dir}/orders.csv', sample_size=-1, types={{'created_at': 'VARCHAR'}})
),
stores AS (
    SELECT * FROM read_csv_auto('{data_dir}/stores.csv')
),
exp AS (
    SELECT * FROM read_csv_auto('{data_dir}/experiment_assignment.csv')
),
rider_cost AS (
    SELECT * FROM read_csv_auto('{data_dir}/cost_rider_by_hour.csv')
),
parsed AS (
    SELECT
        order_id,
        customer_id,
        store_id,
        rider_id,
        CASE LOWER(TRIM(city))
            WHEN 'bengaluru' THEN 'Bengaluru'
            WHEN 'bangalore' THEN 'Bengaluru'
            WHEN 'blr' THEN 'Bengaluru'
            WHEN 'mumbai' THEN 'Mumbai'
            WHEN 'bombay' THEN 'Mumbai'
            WHEN 'gurugram' THEN 'Gurugram'
            WHEN 'gurgaon' THEN 'Gurugram'
            WHEN 'hyderabad' THEN 'Hyderabad'
            WHEN 'hyd' THEN 'Hyderabad'
        END AS city,
        CASE
            WHEN source_system = 'legacy_pos'
            THEN (CAST(REPLACE(REPLACE(created_at, 'T', ' '), 'Z', '') AS TIMESTAMP) + INTERVAL '330 minutes')
            ELSE CAST(created_at AS TIMESTAMP)
        END AS created_at_ist,
        source_system,
        status,
        gmv,
        discount,
        delivery_fee,
        promo_code,
        promised_minutes,
        delivered_minutes,
        is_test,
        ROW_NUMBER() OVER (
            PARTITION BY order_id
            ORDER BY CASE WHEN source_system = 'app' THEN 0 ELSE 1 END, created_at
        ) AS rn
    FROM raw_orders
),
refunds AS (
    SELECT
        REPLACE(order_id, '-R', '') AS order_id,
        ABS(gmv) AS refund_gmv
    FROM parsed
    WHERE rn = 1 AND NOT is_test AND status = 'REFUNDED'
),
delivered_orders AS (
    SELECT
        o.order_id,
        o.customer_id,
        o.store_id,
        o.rider_id,
        o.city,
        o.created_at_ist,
        CAST(o.created_at_ist AS DATE) AS order_date_ist,
        CAST(EXTRACT(HOUR FROM o.created_at_ist) AS INT) AS order_hour_ist,
        CASE WHEN EXTRACT(HOUR FROM o.created_at_ist) BETWEEN 0 AND 3 THEN 'Night' ELSE 'Day' END AS day_night,
        CASE
            WHEN EXTRACT(HOUR FROM o.created_at_ist) BETWEEN 0 AND 3 THEN '00-04 Night'
            WHEN EXTRACT(HOUR FROM o.created_at_ist) BETWEEN 4 AND 5 THEN '04-06 Early'
            WHEN EXTRACT(HOUR FROM o.created_at_ist) BETWEEN 6 AND 21 THEN '06-22 Day'
            ELSE '22-24 Late Eve'
        END AS hour_band,
        CASE WHEN o.created_at_ist >= TIMESTAMP '2026-09-28 00:00:00' THEN 1 ELSE 0 END AS since_launch,
        CAST(FLOOR(DATE_DIFF('day', DATE '2026-08-03', CAST(o.created_at_ist AS DATE)) / 7) + 1 AS INT) AS week_num,
        o.gmv,
        o.discount,
        o.delivery_fee,
        o.promo_code,
        o.promised_minutes,
        o.delivered_minutes,
        CASE WHEN o.delivered_minutes <= o.promised_minutes THEN 1 ELSE 0 END AS is_on_time,
        COALESCE(r.refund_gmv, 0.0) AS refund_gmv,
        o.gmv - COALESCE(r.refund_gmv, 0.0) AS net_gmv,
        rc.rider_cost_per_order,
        0.22 * (o.gmv - o.discount) + o.delivery_fee AS net_revenue,
        7.0 AS packaging_cost,
        e.experiment_group,
        s.night_enabled
    FROM parsed o
    LEFT JOIN refunds r ON o.order_id = r.order_id
    LEFT JOIN rider_cost rc ON EXTRACT(HOUR FROM o.created_at_ist) = rc.hour
    LEFT JOIN exp e ON o.customer_id = e.customer_id
    LEFT JOIN stores s ON o.store_id = s.store_id
    WHERE o.rn = 1 AND NOT o.is_test AND o.status = 'DELIVERED'
)
"""

def build_duckdb(db_path: Path | None = None) -> duckdb.DuckDBPyConnection:
    """Create or open a DuckDB connection with cleaned tables materialized."""
    con = duckdb.connect(str(db_path) if db_path else ":memory:")
    data_dir = DATA_DIR.as_posix()
    con.execute(f"""
        CREATE OR REPLACE TABLE raw_orders AS
        SELECT * FROM read_csv_auto('{data_dir}/orders.csv', sample_size=-1, types={{'created_at': 'VARCHAR'}});
        CREATE OR REPLACE TABLE customers AS SELECT * FROM read_csv_auto('{data_dir}/customers.csv');
        CREATE OR REPLACE TABLE stores AS SELECT * FROM read_csv_auto('{data_dir}/stores.csv');
        CREATE OR REPLACE TABLE riders AS SELECT * FROM read_csv_auto('{data_dir}/riders.csv');
        CREATE OR REPLACE TABLE exp AS SELECT * FROM read_csv_auto('{data_dir}/experiment_assignment.csv');
        CREATE OR REPLACE TABLE rider_cost AS SELECT * FROM read_csv_auto('{data_dir}/cost_rider_by_hour.csv');
    """)
    con.execute(f"""
        CREATE OR REPLACE TABLE parsed_orders AS
        SELECT
            order_id,
            customer_id,
            store_id,
            rider_id,
            CASE LOWER(TRIM(city))
                WHEN 'bengaluru' THEN 'Bengaluru'
                WHEN 'bangalore' THEN 'Bengaluru'
                WHEN 'blr' THEN 'Bengaluru'
                WHEN 'mumbai' THEN 'Mumbai'
                WHEN 'bombay' THEN 'Mumbai'
                WHEN 'gurugram' THEN 'Gurugram'
                WHEN 'gurgaon' THEN 'Gurugram'
                WHEN 'hyderabad' THEN 'Hyderabad'
                WHEN 'hyd' THEN 'Hyderabad'
            END AS city,
            CASE
                WHEN source_system = 'legacy_pos'
                THEN (CAST(REPLACE(REPLACE(created_at, 'T', ' '), 'Z', '') AS TIMESTAMP) + INTERVAL '330 minutes')
                ELSE CAST(created_at AS TIMESTAMP)
            END AS created_at_ist,
            source_system,
            status,
            gmv,
            discount,
            delivery_fee,
            promo_code,
            promised_minutes,
            delivered_minutes,
            is_test,
            ROW_NUMBER() OVER (
                PARTITION BY order_id
                ORDER BY CASE WHEN source_system = 'app' THEN 0 ELSE 1 END, created_at
            ) AS rn
        FROM raw_orders;

        CREATE OR REPLACE TABLE refunds AS
        SELECT
            REPLACE(order_id, '-R', '') AS order_id,
            ABS(gmv) AS refund_gmv
        FROM parsed_orders
        WHERE rn = 1 AND NOT is_test AND status = 'REFUNDED';

        CREATE OR REPLACE TABLE delivered_orders AS
        SELECT
            o.order_id,
            o.customer_id,
            o.store_id,
            o.rider_id,
            o.city,
            o.created_at_ist,
            CAST(o.created_at_ist AS DATE) AS order_date_ist,
            CAST(EXTRACT(HOUR FROM o.created_at_ist) AS INT) AS order_hour_ist,
            CASE WHEN EXTRACT(HOUR FROM o.created_at_ist) BETWEEN 0 AND 3 THEN 'Night' ELSE 'Day' END AS day_night,
            CASE
                WHEN EXTRACT(HOUR FROM o.created_at_ist) BETWEEN 0 AND 3 THEN '00-04 Night'
                WHEN EXTRACT(HOUR FROM o.created_at_ist) BETWEEN 4 AND 5 THEN '04-06 Early'
                WHEN EXTRACT(HOUR FROM o.created_at_ist) BETWEEN 6 AND 21 THEN '06-22 Day'
                ELSE '22-24 Late Eve'
            END AS hour_band,
            CASE WHEN o.created_at_ist >= TIMESTAMP '2026-09-28 00:00:00' THEN 1 ELSE 0 END AS since_launch,
            CAST(FLOOR(DATE_DIFF('day', DATE '2026-08-03', CAST(o.created_at_ist AS DATE)) / 7) + 1 AS INT) AS week_num,
            o.gmv,
            o.discount,
            o.delivery_fee,
            o.promo_code,
            o.promised_minutes,
            o.delivered_minutes,
            CASE WHEN o.delivered_minutes <= o.promised_minutes THEN 1 ELSE 0 END AS is_on_time,
            COALESCE(r.refund_gmv, 0.0) AS refund_gmv,
            o.gmv - COALESCE(r.refund_gmv, 0.0) AS net_gmv,
            rc.rider_cost_per_order,
            0.22 * (o.gmv - o.discount) + o.delivery_fee AS net_revenue,
            7.0 AS packaging_cost,
            e.experiment_group,
            s.night_enabled
        FROM parsed_orders o
        LEFT JOIN refunds r ON o.order_id = r.order_id
        LEFT JOIN rider_cost rc ON EXTRACT(HOUR FROM o.created_at_ist) = rc.hour
        LEFT JOIN exp e ON o.customer_id = e.customer_id
        LEFT JOIN stores s ON o.store_id = s.store_id
        WHERE o.rn = 1 AND NOT o.is_test AND o.status = 'DELIVERED';
    """)
    return con

QUESTION_QUERIES = {
    "Q1": """-- Q1: Delivered orders after cleaning (all 16 weeks)
SELECT COUNT(*) AS delivered_orders
FROM delivered_orders;""",
    "Q2": """-- Q2: Net GMV (GMV minus refunds) by city since launch, ranked
SELECT
    city,
    ROUND(SUM(net_gmv), 2) AS net_gmv,
    RANK() OVER (ORDER BY SUM(net_gmv) DESC) AS rank
FROM delivered_orders
WHERE since_launch = 1
GROUP BY city
ORDER BY net_gmv DESC;""",
    "Q3": """-- Q3: Share of orders since launch that are night orders (%)
SELECT
    ROUND(100.0 * SUM(CASE WHEN day_night = 'Night' THEN 1 ELSE 0 END) / COUNT(*), 2) AS night_share_pct
FROM delivered_orders
WHERE since_launch = 1;""",
    "Q4": """-- Q4: Average order value (GMV) of night and day orders since launch
SELECT
    day_night,
    ROUND(AVG(gmv), 2) AS aov_gmv
FROM delivered_orders
WHERE since_launch = 1
GROUP BY day_night;""",
    "Q5": """-- Q5: On-time % (delivered <= promised minutes) for night and day since launch
SELECT
    day_night,
    ROUND(100.0 * AVG(is_on_time), 2) AS on_time_pct
FROM delivered_orders
WHERE since_launch = 1
GROUP BY day_night;""",
    "Q6": """-- Q6: Contribution margin per order for night and day since launch
WITH store_nights AS (
    SELECT COUNT(*) * 2300.0 AS total_night_store_cost
    FROM (SELECT DISTINCT order_date_ist FROM delivered_orders WHERE since_launch = 1) d
    CROSS JOIN (SELECT store_id FROM stores WHERE night_enabled = TRUE) s
)
SELECT
    day_night,
    ROUND(
        (SUM(net_revenue) - SUM(rider_cost_per_order) - SUM(packaging_cost)
         - CASE WHEN day_night = 'Night' THEN (SELECT total_night_store_cost FROM store_nights) ELSE 0.0 END)
        / COUNT(*),
    2) AS cm_per_order
FROM delivered_orders
WHERE since_launch = 1
GROUP BY day_night;""",
    "Q7": """-- Q7: City with most negative contribution margin per night order
WITH city_store_nights AS (
    SELECT s.city, COUNT(DISTINCT s.store_id) * 56 * 2300.0 AS night_store_cost
    FROM stores s
    WHERE s.night_enabled = TRUE
    GROUP BY s.city
)
SELECT
    d.city,
    ROUND(
        (SUM(d.net_revenue) - SUM(d.rider_cost_per_order) - SUM(d.packaging_cost) - csn.night_store_cost)
        / COUNT(*),
    2) AS cm_per_night_order
FROM delivered_orders d
JOIN city_store_nights csn ON d.city = csn.city
WHERE d.since_launch = 1 AND d.day_night = 'Night'
GROUP BY d.city, csn.night_store_cost
ORDER BY cm_per_night_order ASC
LIMIT 1;""",
    "Q8": """-- Q8: Night repeat rate since launch (% of night customers with >= 2 night orders)
WITH cust_nights AS (
    SELECT customer_id, COUNT(*) AS night_orders
    FROM delivered_orders
    WHERE since_launch = 1 AND day_night = 'Night'
    GROUP BY customer_id
)
SELECT
    ROUND(100.0 * SUM(CASE WHEN night_orders >= 2 THEN 1 ELSE 0 END) / COUNT(*), 2) AS night_repeat_rate_pct
FROM cust_nights;""",
    "Q9": """-- Q9: Refund rate (refunded GMV as % of GMV) for night and day since launch
SELECT
    day_night,
    ROUND(100.0 * SUM(refund_gmv) / SUM(gmv), 2) AS refund_rate_pct
FROM delivered_orders
WHERE since_launch = 1
GROUP BY day_night;""",
    "Q10": """-- Q10: Duplicate order rows removed
SELECT COUNT(*) AS duplicate_rows_removed
FROM parsed_orders
WHERE rn > 1;""",
    "Q11": """-- Q11: Raw rows with timestamps stamped in UTC
SELECT COUNT(*) AS raw_utc_rows
FROM raw_orders
WHERE source_system = 'legacy_pos';""",
    "Q12": """-- Q12: Experiment night orders per assigned user & % lift
WITH user_nights AS (
    SELECT
        e.customer_id,
        e.experiment_group,
        COUNT(d.order_id) AS night_orders
    FROM exp e
    LEFT JOIN delivered_orders d
        ON e.customer_id = d.customer_id
        AND d.since_launch = 1
        AND d.day_night = 'Night'
    GROUP BY e.customer_id, e.experiment_group
)
SELECT
    experiment_group,
    COUNT(*) AS assigned_users,
    SUM(night_orders) AS total_night_orders,
    ROUND(AVG(night_orders), 4) AS night_orders_per_user
FROM user_nights
GROUP BY experiment_group;""",
}

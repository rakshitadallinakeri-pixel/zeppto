from pathlib import Path
import duckdb
import numpy as np
from scipy import stats

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

def get_con():
    con = duckdb.connect(":memory:")
    con.execute(f"""
        CREATE TABLE raw_orders AS SELECT * FROM read_csv_auto('{DATA_DIR.as_posix()}/orders.csv', sample_size=-1, types={{'created_at': 'VARCHAR'}});
        CREATE TABLE customers AS SELECT * FROM read_csv_auto('{DATA_DIR.as_posix()}/customers.csv');
        CREATE TABLE stores AS SELECT * FROM read_csv_auto('{DATA_DIR.as_posix()}/stores.csv');
        CREATE TABLE riders AS SELECT * FROM read_csv_auto('{DATA_DIR.as_posix()}/riders.csv');
        CREATE TABLE exp AS SELECT * FROM read_csv_auto('{DATA_DIR.as_posix()}/experiment_assignment.csv');
        CREATE TABLE rider_cost AS SELECT * FROM read_csv_auto('{DATA_DIR.as_posix()}/cost_rider_by_hour.csv');

        CREATE TABLE clean_orders_all AS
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

        CREATE TABLE refunds AS
        SELECT
            REPLACE(order_id, '-R', '') AS order_id,
            ABS(gmv) AS refund_gmv
        FROM clean_orders_all
        WHERE rn = 1 AND NOT is_test AND status = 'REFUNDED';

        CREATE TABLE delivered_orders AS
        SELECT
            o.order_id,
            o.customer_id,
            o.store_id,
            o.rider_id,
            o.city,
            o.created_at_ist,
            CAST(o.created_at_ist AS DATE) AS order_date_ist,
            EXTRACT(HOUR FROM o.created_at_ist) AS order_hour_ist,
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
            7.0 AS packaging_cost
        FROM clean_orders_all o
        LEFT JOIN refunds r ON o.order_id = r.order_id
        LEFT JOIN rider_cost rc ON EXTRACT(HOUR FROM o.created_at_ist) = rc.hour
        WHERE o.rn = 1 AND NOT o.is_test AND o.status = 'DELIVERED';
    """)
    return con

def main():
    con = get_con()

    print("=== CHECK NIGHT ORDERS AT NON-NIGHT-ENABLED STORES ===")
    print(con.execute("""
        SELECT s.night_enabled, COUNT(*) AS orders
        FROM delivered_orders d
        JOIN stores s ON d.store_id = s.store_id
        WHERE d.day_night = 'Night'
        GROUP BY 1
    """).fetchdf().to_string(index=False))

    print("\n=== Q1: Delivered orders after cleaning (all 16 weeks) ===")
    print(con.execute("SELECT COUNT(*) AS delivered_orders_all_16w FROM delivered_orders").fetchdf().to_string(index=False))

    print("\n=== Q2: Net GMV by city since launch, ranked ===")
    print(con.execute("""
        SELECT
            city,
            COUNT(*) AS orders,
            ROUND(SUM(gmv), 2) AS gross_gmv,
            ROUND(SUM(refund_gmv), 2) AS refunded_gmv,
            ROUND(SUM(net_gmv), 2) AS net_gmv,
            RANK() OVER (ORDER BY SUM(net_gmv) DESC) AS city_rank
        FROM delivered_orders
        WHERE since_launch = 1
        GROUP BY city
        ORDER BY net_gmv DESC
    """).fetchdf().to_string(index=False))

    print("\n=== Q3: Share of orders since launch that are night orders (%) ===")
    print(con.execute("""
        SELECT
            COUNT(*) AS total_orders,
            SUM(CASE WHEN day_night = 'Night' THEN 1 ELSE 0 END) AS night_orders,
            ROUND(100.0 * SUM(CASE WHEN day_night = 'Night' THEN 1 ELSE 0 END) / COUNT(*), 2) AS night_share_pct
        FROM delivered_orders
        WHERE since_launch = 1
    """).fetchdf().to_string(index=False))

    print("\n=== Q4: AOV (GMV) of night and day orders since launch ===")
    print(con.execute("""
        SELECT day_night, COUNT(*) AS orders, ROUND(AVG(gmv), 2) AS aov_gmv
        FROM delivered_orders
        WHERE since_launch = 1
        GROUP BY day_night
    """).fetchdf().to_string(index=False))

    print("\n=== Q5: On-time % for night and day orders since launch ===")
    print(con.execute("""
        SELECT day_night, COUNT(*) AS orders, ROUND(100.0 * AVG(is_on_time), 2) AS on_time_pct
        FROM delivered_orders
        WHERE since_launch = 1
        GROUP BY day_night
    """).fetchdf().to_string(index=False))

    print("\n=== Q6: Contribution margin per order for night and day since launch ===")
    print(con.execute("""
        WITH store_nights AS (
            SELECT COUNT(*) * 2300.0 AS total_night_store_cost
            FROM (SELECT DISTINCT order_date_ist FROM delivered_orders WHERE since_launch = 1) d
            CROSS JOIN (SELECT store_id FROM stores WHERE night_enabled = TRUE) s
        )
        SELECT
            d.day_night,
            COUNT(*) AS orders,
            ROUND(SUM(d.net_revenue), 2) AS total_net_rev,
            ROUND(SUM(d.rider_cost_per_order), 2) AS total_rider_cost,
            ROUND(SUM(d.packaging_cost), 2) AS total_pkg_cost,
            CASE WHEN d.day_night = 'Night' THEN (SELECT total_night_store_cost FROM store_nights) ELSE 0.0 END AS total_night_store_cost,
            ROUND(
                (SUM(d.net_revenue) - SUM(d.rider_cost_per_order) - SUM(d.packaging_cost)
                 - CASE WHEN d.day_night = 'Night' THEN (SELECT total_night_store_cost FROM store_nights) ELSE 0.0 END)
                / COUNT(*),
            2) AS cm_per_order
        FROM delivered_orders d
        WHERE d.since_launch = 1
        GROUP BY d.day_night
    """).fetchdf().to_string(index=False))

    print("\n=== Q7: City with most negative contribution margin per night order ===")
    print(con.execute("""
        WITH city_store_nights AS (
            SELECT s.city, COUNT(DISTINCT s.store_id) * 56 * 2300.0 AS night_store_cost
            FROM stores s
            WHERE s.night_enabled = TRUE
            GROUP BY s.city
        )
        SELECT
            d.city,
            COUNT(*) AS night_orders,
            ROUND(AVG(d.gmv), 2) AS aov,
            ROUND(AVG(d.net_revenue), 2) AS avg_net_rev,
            ROUND(AVG(d.rider_cost_per_order), 2) AS avg_rider_cost,
            ROUND(AVG(d.packaging_cost), 2) AS avg_pkg_cost,
            ROUND(csn.night_store_cost / COUNT(*), 2) AS avg_store_cost,
            ROUND(
                (SUM(d.net_revenue) - SUM(d.rider_cost_per_order) - SUM(d.packaging_cost) - csn.night_store_cost) / COUNT(*),
            2) AS cm_per_night_order
        FROM delivered_orders d
        JOIN city_store_nights csn ON d.city = csn.city
        WHERE d.since_launch = 1 AND d.day_night = 'Night'
        GROUP BY d.city, csn.night_store_cost
        ORDER BY cm_per_night_order ASC
    """).fetchdf().to_string(index=False))

    print("\n=== Q8: Night repeat rate since launch ===")
    print(con.execute("""
        WITH cust_nights AS (
            SELECT customer_id, COUNT(*) AS night_orders
            FROM delivered_orders
            WHERE since_launch = 1 AND day_night = 'Night'
            GROUP BY customer_id
        )
        SELECT
            COUNT(*) AS night_customers,
            SUM(CASE WHEN night_orders >= 2 THEN 1 ELSE 0 END) AS repeat_customers,
            ROUND(100.0 * SUM(CASE WHEN night_orders >= 2 THEN 1 ELSE 0 END) / COUNT(*), 2) AS repeat_rate_pct
        FROM cust_nights
    """).fetchdf().to_string(index=False))

    print("\n=== Q9: Refund rate (refunded GMV as % of GMV) night vs day since launch ===")
    print(con.execute("""
        SELECT
            day_night,
            ROUND(SUM(gmv), 2) AS gross_gmv,
            ROUND(SUM(refund_gmv), 2) AS refunded_gmv,
            ROUND(100.0 * SUM(refund_gmv) / SUM(gmv), 2) AS refund_rate_pct
        FROM delivered_orders
        WHERE since_launch = 1
        GROUP BY day_night
    """).fetchdf().to_string(index=False))

    print("\n=== Q10 & Q11: Duplicates removed & UTC raw rows ===")
    print(con.execute("""
        SELECT
            (SELECT COUNT(*) FROM clean_orders_all WHERE rn > 1) AS total_dup_rows_removed,
            (SELECT COUNT(*) FROM clean_orders_all WHERE rn > 1 AND status = 'DELIVERED') AS delivered_dup_rows,
            (SELECT COUNT(*) FROM clean_orders_all WHERE rn > 1 AND NOT is_test) AS non_test_dup_rows,
            (SELECT COUNT(*) FROM raw_orders WHERE source_system = 'legacy_pos') AS raw_utc_rows
    """).fetchdf().to_string(index=False))

    print("\n=== Q12: Experiment night orders per assigned user & % lift ===")
    print(con.execute("""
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
        GROUP BY experiment_group
    """).fetchdf().to_string(index=False))

    print("\n=== M2: Unit economics by hour band (since launch) ===")
    print(con.execute("""
        WITH store_nights AS (
            SELECT COUNT(*) * 2300.0 AS total_night_store_cost
            FROM (SELECT DISTINCT order_date_ist FROM delivered_orders WHERE since_launch = 1) d
            CROSS JOIN (SELECT store_id FROM stores WHERE night_enabled = TRUE) s
        )
        SELECT
            hour_band,
            COUNT(*) AS orders,
            ROUND(AVG(gmv), 2) AS aov,
            ROUND(AVG(discount), 2) AS avg_discount,
            ROUND(AVG(delivery_fee), 2) AS avg_deliv_fee,
            ROUND(AVG(net_revenue), 2) AS avg_net_rev,
            ROUND(AVG(rider_cost_per_order), 2) AS avg_rider_cost,
            ROUND(AVG(packaging_cost), 2) AS avg_pkg_cost,
            ROUND(CASE WHEN hour_band = '00-04 Night' THEN (SELECT total_night_store_cost FROM store_nights) / COUNT(*) ELSE 0.0 END, 2) AS avg_store_cost,
            ROUND(
                (SUM(net_revenue) - SUM(rider_cost_per_order) - SUM(packaging_cost)
                 - CASE WHEN hour_band = '00-04 Night' THEN (SELECT total_night_store_cost FROM store_nights) ELSE 0.0 END)
                / COUNT(*),
            2) AS cm_per_order
        FROM delivered_orders
        WHERE since_launch = 1
        GROUP BY hour_band
        ORDER BY hour_band
    """).fetchdf().to_string(index=False))

if __name__ == "__main__":
    main()

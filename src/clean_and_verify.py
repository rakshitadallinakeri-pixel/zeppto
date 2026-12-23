import json
from pathlib import Path
import duckdb

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

def main():
    con = duckdb.connect(":memory:")
    con.execute(f"""
        CREATE TABLE raw_orders AS SELECT * FROM read_csv_auto('{DATA_DIR.as_posix()}/orders.csv', sample_size=-1, types={{'created_at': 'VARCHAR'}});
        CREATE TABLE customers AS SELECT * FROM read_csv_auto('{DATA_DIR.as_posix()}/customers.csv');
        CREATE TABLE stores AS SELECT * FROM read_csv_auto('{DATA_DIR.as_posix()}/stores.csv');
        CREATE TABLE riders AS SELECT * FROM read_csv_auto('{DATA_DIR.as_posix()}/riders.csv');
        CREATE TABLE exp AS SELECT * FROM read_csv_auto('{DATA_DIR.as_posix()}/experiment_assignment.csv');
        CREATE TABLE rider_cost AS SELECT * FROM read_csv_auto('{DATA_DIR.as_posix()}/cost_rider_by_hour.csv');
    """)

    print("=== M1 DATA QUALITY STEP-BY-STEP ===")
    q = con.execute("""
        SELECT
            COUNT(*) AS raw_rows,
            SUM(CASE WHEN source_system = 'legacy_pos' THEN 1 ELSE 0 END) AS utc_rows,
            SUM(CASE WHEN is_test THEN 1 ELSE 0 END) AS test_rows,
            SUM(CASE WHEN status = 'CANCELLED' THEN 1 ELSE 0 END) AS cancelled_rows,
            SUM(CASE WHEN status = 'REFUNDED' THEN 1 ELSE 0 END) AS refunded_rows,
            SUM(CASE WHEN status = 'DELIVERED' THEN 1 ELSE 0 END) AS delivered_rows
        FROM raw_orders
    """).fetchdf()
    print(q.to_string(index=False))

    # City spelling counts
    print("\nCity normalization:")
    print(con.execute("""
        SELECT city, COUNT(*) AS rows,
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
                ELSE 'UNKNOWN'
            END AS clean_city
        FROM raw_orders
        GROUP BY 1, 3
        ORDER BY 3, 2 DESC
    """).fetchdf().to_string(index=False))

    # Deduplication + cleaning
    con.execute("""
        CREATE TABLE clean_orders_all_status AS
        WITH parsed AS (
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
        )
        SELECT * FROM parsed;
    """)

    print("\nDuplicate breakdown:")
    print(con.execute("""
        SELECT
            status,
            is_test,
            COUNT(*) AS total_rows,
            SUM(CASE WHEN rn > 1 THEN 1 ELSE 0 END) AS dup_rows,
            SUM(CASE WHEN rn = 1 THEN 1 ELSE 0 END) AS unique_rows
        FROM clean_orders_all_status
        GROUP BY 1, 2
        ORDER BY 1, 2
    """).fetchdf().to_string(index=False))

    # Create final cleaned delivered orders table + refunds table
    con.execute("""
        CREATE TABLE refunds AS
        SELECT
            REPLACE(order_id, '-R', '') AS order_id,
            ABS(gmv) AS refund_gmv
        FROM clean_orders_all_status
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
        FROM clean_orders_all_status o
        LEFT JOIN refunds r ON o.order_id = r.order_id
        LEFT JOIN rider_cost rc ON EXTRACT(HOUR FROM o.created_at_ist) = rc.hour
        WHERE o.rn = 1 AND NOT o.is_test AND o.status = 'DELIVERED';
    """)

    print("\nDate range & weeks:")
    print(con.execute("""
        SELECT
            MIN(created_at_ist) AS min_dt,
            MAX(created_at_ist) AS max_dt,
            MIN(week_num) AS min_wk,
            MAX(week_num) AS max_wk,
            COUNT(*) AS total_delivered_clean,
            SUM(since_launch) AS since_launch_delivered
        FROM delivered_orders
    """).fetchdf().to_string(index=False))

    # Check night orders before launch!
    print("\nNight orders before vs since launch:")
    print(con.execute("""
        SELECT since_launch, day_night, COUNT(*) AS orders
        FROM delivered_orders
        GROUP BY 1, 2
        ORDER BY 1, 2
    """).fetchdf().to_string(index=False))

    # Check store-nights since launch!
    print("\nStore-nights since launch check:")
    print(con.execute("""
        WITH date_bounds AS (
            SELECT DATE '2026-09-28' AS start_dt, MAX(order_date_ist) AS end_dt
            FROM delivered_orders
        ),
        nights AS (
            SELECT CAST(d AS DATE) AS night_date
            FROM date_bounds, generate_series(start_dt, end_dt, INTERVAL '1 day') t(d)
        ),
        night_stores AS (
            SELECT store_id, city FROM stores WHERE night_enabled = TRUE
        )
        SELECT
            (SELECT COUNT(*) FROM nights) AS num_nights,
            (SELECT COUNT(*) FROM night_stores) AS num_night_stores,
            (SELECT COUNT(*) FROM nights) * (SELECT COUNT(*) FROM night_stores) AS total_store_nights,
            (SELECT COUNT(*) FROM nights) * (SELECT COUNT(*) FROM night_stores) * 2300.0 AS total_night_store_cost
    """).fetchdf().to_string(index=False))

if __name__ == "__main__":
    main()

from pathlib import Path
import numpy as np
import pandas as pd
from scipy import stats
from answer_12_questions import get_con

def diff_ci_and_p(a: np.ndarray, b: np.ndarray):
    """Two-sample Welch t-test and 95% CI for (mean(a) - mean(b))."""
    m1, m2 = np.mean(a), np.mean(b)
    v1, v2 = np.var(a, ddof=1), np.var(b, ddof=1)
    n1, n2 = len(a), len(b)
    se = np.sqrt(v1 / n1 + v2 / n2)
    diff = m1 - m2
    t_stat, p_val = stats.ttest_ind(a, b, equal_var=False)
    ci_low = diff - 1.96 * se
    ci_high = diff + 1.96 * se
    return m1, m2, diff, ci_low, ci_high, p_val

def prop_ci_and_p(c1: int, n1: int, c2: int, n2: int):
    """Two-proportion z-test and 95% Wald CI for (p1 - p2)."""
    p1, p2 = c1 / n1, c2 / n2
    diff = p1 - p2
    se_wald = np.sqrt(p1 * (1 - p1) / n1 + p2 * (1 - p2) / n2)
    p_pool = (c1 + c2) / (n1 + n2)
    se_pool = np.sqrt(p_pool * (1 - p_pool) * (1 / n1 + 1 / n2))
    z = diff / se_pool
    p_val = 2 * (1 - stats.norm.cdf(abs(z)))
    return p1, p2, diff, diff - 1.96 * se_wald, diff + 1.96 * se_wald, p_val

def main():
    con = get_con()

    print("=== 1. RANDOMIZATION CHECK ===")
    exp_df = con.execute("""
        SELECT e.customer_id, e.experiment_group, c.city, c.signup_date
        FROM exp e
        JOIN customers c ON e.customer_id = c.customer_id
    """).fetchdf()
    n_free = (exp_df["experiment_group"] == "free_delivery").sum()
    n_ctrl = (exp_df["experiment_group"] == "control").sum()
    srm_res = stats.binomtest(n_free, n_free + n_ctrl, p=0.5)
    print(f"SRM: free_delivery={n_free}, control={n_ctrl}, share={n_free/(n_free+n_ctrl):.4%}, p={srm_res.pvalue:.4f}")

    ct_city = pd.crosstab(exp_df["city"], exp_df["experiment_group"])
    chi2_city, p_city, _, _ = stats.chi2_contingency(ct_city)
    print(f"City balance chi2={chi2_city:.4f}, p={p_city:.4f}")

    # Pre-launch (weeks 1-8) balance
    pre = con.execute("""
        SELECT
            e.customer_id,
            e.experiment_group,
            COUNT(d.order_id) AS pre_orders,
            COALESCE(SUM(d.gmv), 0.0) AS pre_gmv
        FROM exp e
        LEFT JOIN delivered_orders d
            ON e.customer_id = d.customer_id AND d.since_launch = 0
        GROUP BY e.customer_id, e.experiment_group
    """).fetchdf()
    f_pre = pre[pre["experiment_group"] == "free_delivery"]
    c_pre = pre[pre["experiment_group"] == "control"]
    for col in ["pre_orders", "pre_gmv"]:
        m1, m2, diff, lo, hi, p = diff_ci_and_p(f_pre[col].values, c_pre[col].values)
        print(f"Pre-launch {col}: free={m1:.4f}, ctrl={m2:.4f}, diff={diff:.4f} [{lo:.4f}, {hi:.4f}], p={p:.4f}")

    print("\n=== 2. EXPERIMENT EFFECTS (SINCE LAUNCH, WEEKS 9-16) ===")
    user_post = con.execute("""
        SELECT
            e.customer_id,
            e.experiment_group,
            COUNT(CASE WHEN d.day_night = 'Night' THEN 1 END) AS night_orders,
            COUNT(CASE WHEN d.day_night = 'Day' THEN 1 END) AS day_orders,
            COUNT(d.order_id) AS total_orders,
            COALESCE(SUM(CASE WHEN d.day_night = 'Night' THEN d.gmv END), 0.0) AS night_gmv,
            COALESCE(SUM(CASE WHEN d.day_night = 'Night' THEN d.net_revenue - d.rider_cost_per_order - d.packaging_cost END), 0.0) AS night_var_margin,
            COALESCE(SUM(d.net_revenue - d.rider_cost_per_order - d.packaging_cost), 0.0) AS total_var_margin
        FROM exp e
        LEFT JOIN delivered_orders d
            ON e.customer_id = d.customer_id AND d.since_launch = 1
        GROUP BY e.customer_id, e.experiment_group
    """).fetchdf()
    user_post["night_converted"] = (user_post["night_orders"] > 0).astype(int)

    f_u = user_post[user_post["experiment_group"] == "free_delivery"]
    c_u = user_post[user_post["experiment_group"] == "control"]

    p1, p2, diff, lo, hi, p = prop_ci_and_p(
        f_u["night_converted"].sum(), len(f_u),
        c_u["night_converted"].sum(), len(c_u)
    )
    print(f"Night conversion: free={p1:.4%}, ctrl={p2:.4%}, diff={diff*100:.2f}pp [{lo*100:.2f}, {hi*100:.2f}], rel_lift={(p1/p2-1)*100:.2f}%, p={p:.2e}")

    for col in ["night_orders", "day_orders", "total_orders", "night_var_margin", "total_var_margin"]:
        m1, m2, diff, lo, hi, p = diff_ci_and_p(f_u[col].values, c_u[col].values)
        print(f"User-level {col}: free={m1:.4f}, ctrl={m2:.4f}, diff={diff:.4f} [{lo:.4f}, {hi:.4f}], rel_lift={(m1/m2-1)*100:.2f}%, p={p:.2e}")

    # Order-level AOV and margin for night orders
    night_orders = con.execute("""
        SELECT
            d.order_id,
            e.experiment_group,
            d.gmv,
            d.delivery_fee,
            d.net_revenue - d.rider_cost_per_order - d.packaging_cost AS var_margin
        FROM delivered_orders d
        JOIN exp e ON d.customer_id = e.customer_id
        WHERE d.since_launch = 1 AND d.day_night = 'Night'
    """).fetchdf()
    f_o = night_orders[night_orders["experiment_group"] == "free_delivery"]
    c_o = night_orders[night_orders["experiment_group"] == "control"]
    for col in ["gmv", "var_margin"]:
        m1, m2, diff, lo, hi, p = diff_ci_and_p(f_o[col].values, c_o[col].values)
        print(f"Night order-level {col}: free={m1:.2f}, ctrl={m2:.2f}, diff={diff:.2f} [{lo:.2f}, {hi:.2f}], rel_lift={(m1/m2-1)*100:.2f}%, p={p:.2e}")

    print("\n=== 3. NOVELTY EFFECT BY WEEK (WEEKS 9-16) ===")
    weekly = con.execute("""
        WITH wk_users AS (
            SELECT w.week_num, e.experiment_group, COUNT(DISTINCT e.customer_id) AS assigned_users
            FROM (SELECT DISTINCT week_num FROM delivered_orders WHERE since_launch = 1) w
            CROSS JOIN exp e
            GROUP BY w.week_num, e.experiment_group
        ),
        wk_orders AS (
            SELECT
                d.week_num,
                e.experiment_group,
                COUNT(*) AS night_orders,
                COUNT(DISTINCT d.customer_id) AS night_buyers,
                AVG(d.gmv) AS aov,
                AVG(d.net_revenue - d.rider_cost_per_order - d.packaging_cost) AS var_margin_per_order
            FROM delivered_orders d
            JOIN exp e ON d.customer_id = e.customer_id
            WHERE d.since_launch = 1 AND d.day_night = 'Night'
            GROUP BY d.week_num, e.experiment_group
        )
        SELECT
            u.week_num,
            u.experiment_group,
            o.night_orders,
            ROUND(100.0 * o.night_buyers / u.assigned_users, 2) AS conv_pct,
            ROUND(1.0 * o.night_orders / u.assigned_users, 4) AS orders_per_user,
            ROUND(o.aov, 2) AS aov,
            ROUND(o.var_margin_per_order, 2) AS var_margin_per_order
        FROM wk_users u
        JOIN wk_orders o ON u.week_num = o.week_num AND u.experiment_group = o.experiment_group
        ORDER BY u.week_num, u.experiment_group
    """).fetchdf()
    piv = weekly.pivot(index="week_num", columns="experiment_group", values=["orders_per_user", "conv_pct", "aov", "var_margin_per_order"])
    piv["orders_lift_pct"] = ((piv[("orders_per_user", "free_delivery")] / piv[("orders_per_user", "control")] - 1) * 100).round(2)
    piv["conv_lift_pct"] = ((piv[("conv_pct", "free_delivery")] / piv[("conv_pct", "control")] - 1) * 100).round(2)
    print(piv.to_string())

    print("\n=== 4. STORE-NIGHTS WITH ZERO ORDERS & HOURLY BREAKDOWN ===")
    sn = con.execute("""
        WITH nights AS (
            SELECT DISTINCT order_date_ist AS night_date FROM delivered_orders WHERE since_launch = 1
        ),
        ns AS (
            SELECT n.night_date, s.store_id, s.city
            FROM nights n CROSS JOIN (SELECT store_id, city FROM stores WHERE night_enabled = TRUE) s
        ),
        counts AS (
            SELECT order_date_ist, store_id, COUNT(*) AS orders
            FROM delivered_orders
            WHERE since_launch = 1 AND day_night = 'Night'
            GROUP BY 1, 2
        )
        SELECT
            COUNT(*) AS total_store_nights,
            SUM(CASE WHEN COALESCE(c.orders, 0) = 0 THEN 1 ELSE 0 END) AS zero_order_store_nights,
            MIN(COALESCE(c.orders, 0)) AS min_orders,
            MAX(COALESCE(c.orders, 0)) AS max_orders,
            ROUND(AVG(COALESCE(c.orders, 0)), 2) AS avg_orders_per_store_night
        FROM ns
        LEFT JOIN counts c ON ns.night_date = c.order_date_ist AND ns.store_id = c.store_id
    """).fetchdf()
    print(sn.to_string(index=False))

    print("\n=== 5. SENSITIVITY: CM/ORDER IF REFUNDS REDUCE NET REVENUE ===")
    print(con.execute("""
        SELECT
            day_night,
            ROUND(AVG(0.22 * (gmv - refund_gmv - discount) + delivery_fee - rider_cost_per_order - packaging_cost), 2) AS var_cm_after_refunds
        FROM delivered_orders
        WHERE since_launch = 1
        GROUP BY day_night
    """).fetchdf().to_string(index=False))

if __name__ == "__main__":
    main()

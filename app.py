"""Zippto Night Owl: Executive Analytics & Experiment Dashboard (Streamlit)."""

from pathlib import Path
import sys
import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from scipy import stats
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from pipeline import QUESTION_QUERIES, build_duckdb

st.set_page_config(
    page_title="Zippto Night Owl | Unit Economics & Experiment Readout",
    page_icon="🦉",
    layout="wide",
)

@st.cache_resource
def get_db():
    return build_duckdb()

con = get_db()

# ---------------------------------------------------------------------------
# Sidebar Filters
# ---------------------------------------------------------------------------
st.sidebar.title("🦉 Zippto Night Owl")
st.sidebar.caption("10-min grocery delivery · 16 weeks (Aug–Nov 2026)")

period_mode = st.sidebar.radio(
    "Period",
    ["Since Launch (Weeks 9–16)", "All 16 Weeks", "Custom Weeks"],
    index=0,
)
if period_mode == "Since Launch (Weeks 9–16)":
    week_range = (9, 16)
elif period_mode == "All 16 Weeks":
    week_range = (1, 16)
else:
    week_range = st.sidebar.slider("Select Week Range", 1, 16, (9, 16))

all_cities = ["Bengaluru", "Mumbai", "Gurugram", "Hyderabad"]
sel_cities = st.sidebar.multiselect("City", all_cities, default=all_cities)

all_bands = ["00-04 Night", "06-22 Day", "22-24 Late Eve"]
sel_bands = st.sidebar.multiselect("Hour Band", all_bands, default=all_bands)

all_groups = ["free_delivery", "control"]
sel_groups = st.sidebar.multiselect("Experiment Group", all_groups, default=all_groups)

include_store_cost = st.sidebar.toggle("Include Night Store Fixed Cost (₹2,300/store-night)", value=True)

if not sel_cities or not sel_bands or not sel_groups:
    st.warning("Please select at least one City, Hour Band, and Experiment Group in the sidebar.")
    st.stop()

city_sql = ", ".join(f"'{c}'" for c in sel_cities)
band_sql = ", ".join(f"'{b}'" for b in sel_bands)
group_sql = ", ".join(f"'{g}'" for g in sel_groups)
w_min, w_max = week_range

where_clause = f"""
    week_num BETWEEN {w_min} AND {w_max}
    AND city IN ({city_sql})
    AND hour_band IN ({band_sql})
    AND experiment_group IN ({group_sql})
"""

# Pro-rated night store cost for selected cities & post-launch weeks when Night band is included
post_weeks_selected = max(0, min(w_max, 16) - max(w_min, 9) + 1) if w_max >= 9 else 0
night_selected = "00-04 Night" in sel_bands
exp_scale = len(sel_groups) / 2.0  # Note: store cost is fixed per store-night; full cost shown when both groups selected

store_cost_df = con.execute(f"""
    SELECT COUNT(*) AS n_night_stores
    FROM stores
    WHERE night_enabled = TRUE AND city IN ({city_sql})
""").fetchdf()
n_night_stores = int(store_cost_df["n_night_stores"].iloc[0])
total_night_store_cost = (
    n_night_stores * post_weeks_selected * 7 * 2300.0
    if (include_store_cost and night_selected and post_weeks_selected > 0)
    else 0.0
)

# ---------------------------------------------------------------------------
# Header & Top KPIs
# ---------------------------------------------------------------------------
st.title("Zippto Night Owl: Are Late-Night Orders Making or Losing Money?")
st.markdown(
    "**Bottom Line:** Night orders (00:00–04:00 IST) lose **-₹21.52/order** overall (**-₹631.5K** over 8 weeks). "
    "The free-delivery subsidy cut variable margin by **-₹24.73/order** while its initial +36.5% order lift decayed to **-0.1% by Week 16**."
)

kpi_df = con.execute(f"""
    WITH base AS (
        SELECT * FROM delivered_orders WHERE {where_clause}
    ),
    cust AS (
        SELECT customer_id, COUNT(*) AS cnt FROM base GROUP BY customer_id
    )
    SELECT
        COUNT(*) AS orders,
        COALESCE(SUM(net_gmv), 0.0) AS net_gmv,
        COALESCE(AVG(gmv), 0.0) AS aov,
        COALESCE(SUM(net_revenue - rider_cost_per_order - packaging_cost), 0.0) AS var_margin,
        COALESCE(100.0 * AVG(is_on_time), 0.0) AS on_time_pct,
        COALESCE(100.0 * SUM(refund_gmv) / NULLIF(SUM(gmv), 0), 0.0) AS refund_rate_pct,
        (SELECT COALESCE(100.0 * SUM(CASE WHEN cnt >= 2 THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0), 0.0) FROM cust) AS repeat_rate_pct
    FROM base
""").fetchdf()

orders_n = int(kpi_df["orders"].iloc[0])
net_gmv_val = float(kpi_df["net_gmv"].iloc[0])
aov_val = float(kpi_df["aov"].iloc[0])
var_margin_val = float(kpi_df["var_margin"].iloc[0])
cm_per_order = (var_margin_val - total_night_store_cost) / orders_n if orders_n > 0 else 0.0
on_time_val = float(kpi_df["on_time_pct"].iloc[0])
repeat_val = float(kpi_df["repeat_rate_pct"].iloc[0])
refund_val = float(kpi_df["refund_rate_pct"].iloc[0])

c1, c2, c3, c4, c5, c6 = st.columns(6)
c1.metric("Delivered Orders", f"{orders_n:,}")
c2.metric("Net GMV", f"₹{net_gmv_val/1e6:.2f}M")
c3.metric("AOV (GMV)", f"₹{aov_val:,.2f}")
c4.metric("CM / Order", f"₹{cm_per_order:,.2f}", delta=f"Store cost: ₹{total_night_store_cost/1e5:.2f}L" if total_night_store_cost > 0 else "No store fixed cost", delta_color="off")
c5.metric("Repeat Rate", f"{repeat_val:.2f}%")
c6.metric("On-Time %", f"{on_time_val:.2f}%", delta=f"Refund rate: {refund_val:.2f}%", delta_color="off")

if len(sel_groups) == 1 and total_night_store_cost > 0:
    st.caption("ℹ️ Note: Fixed night store cost (₹2,300/store-night) is a shared store-level cost; when filtering to a single experiment arm, full store-night costs are shown against that arm's orders.")

# ---------------------------------------------------------------------------
# Tabs
# ---------------------------------------------------------------------------
tab1, tab2, tab3, tab4, tab5 = st.tabs([
    "📊 Overview & Drill-Down",
    "💰 Unit Economics (M2)",
    "🧪 Experiment & Novelty (M4)",
    "🧹 Data Quality & 12 Questions (M1/M3)",
    "📝 CFO Memo & AI Judgment (M6/M7)",
])

with tab1:
    col_l, col_r = st.columns(2)
    wk_df = con.execute(f"""
        SELECT
            week_num,
            day_night,
            COUNT(*) AS orders,
            ROUND(SUM(net_gmv), 2) AS net_gmv,
            ROUND(AVG(gmv), 2) AS aov,
            ROUND(100.0 * AVG(is_on_time), 2) AS on_time_pct
        FROM delivered_orders
        WHERE {where_clause}
        GROUP BY week_num, day_night
        ORDER BY week_num, day_night
    """).fetchdf()

    with col_l:
        fig_wk = px.bar(
            wk_df, x="week_num", y="orders", color="day_night",
            title="Weekly Delivered Orders (Day vs Night)",
            labels={"week_num": "Week", "orders": "Delivered Orders", "day_night": "Segment"},
            color_discrete_map={"Day": "#2E86AB", "Night": "#1B263B"},
        )
        st.plotly_chart(fig_wk, use_container_width=True)

    with col_r:
        city_df = con.execute(f"""
            SELECT
                city,
                COUNT(*) AS orders,
                ROUND(SUM(net_gmv), 2) AS net_gmv,
                ROUND(AVG(gmv), 2) AS aov,
                ROUND(100.0 * AVG(is_on_time), 2) AS on_time_pct,
                ROUND(100.0 * SUM(refund_gmv) / NULLIF(SUM(gmv), 0), 2) AS refund_rate_pct
            FROM delivered_orders
            WHERE {where_clause}
            GROUP BY city
            ORDER BY net_gmv DESC
        """).fetchdf()
        fig_city = px.bar(
            city_df, x="city", y="net_gmv", text_auto=".2s",
            title="Net GMV by City (Filtered)",
            labels={"city": "City", "net_gmv": "Net GMV (₹)"},
            color="city",
        )
        fig_city.update_layout(showlegend=False)
        st.plotly_chart(fig_city, use_container_width=True)

    st.subheader("Store-Level Drill-Down")
    drill_city = st.selectbox("Drill down into City Stores", sel_cities)
    store_df = con.execute(f"""
        SELECT
            store_id,
            night_enabled,
            COUNT(*) AS orders,
            SUM(CASE WHEN day_night = 'Night' THEN 1 ELSE 0 END) AS night_orders,
            ROUND(SUM(net_gmv), 2) AS net_gmv,
            ROUND(AVG(gmv), 2) AS aov,
            ROUND(100.0 * AVG(is_on_time), 2) AS on_time_pct,
            ROUND(100.0 * SUM(refund_gmv) / NULLIF(SUM(gmv), 0), 2) AS refund_rate_pct,
            ROUND(AVG(net_revenue - rider_cost_per_order - packaging_cost), 2) AS var_margin_per_order
        FROM delivered_orders
        WHERE {where_clause} AND city = '{drill_city}'
        GROUP BY store_id, night_enabled
        ORDER BY orders DESC
    """).fetchdf()
    st.dataframe(store_df, use_container_width=True, hide_index=True)

with tab2:
    st.subheader("Contribution Margin by Hour Band & City (Since Launch, Weeks 9–16)")
    ue_band = con.execute(f"""
        WITH store_nights AS (
            SELECT COUNT(*) * {post_weeks_selected * 7} * 2300.0 AS total_night_store_cost
            FROM stores WHERE night_enabled = TRUE AND city IN ({city_sql})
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
            ROUND(CASE WHEN hour_band = '00-04 Night' AND {'TRUE' if include_store_cost else 'FALSE'}
                       THEN (SELECT total_night_store_cost FROM store_nights) / COUNT(*) ELSE 0.0 END, 2) AS avg_store_cost,
            ROUND(
                (SUM(net_revenue) - SUM(rider_cost_per_order) - SUM(packaging_cost)
                 - CASE WHEN hour_band = '00-04 Night' AND {'TRUE' if include_store_cost else 'FALSE'}
                        THEN (SELECT total_night_store_cost FROM store_nights) ELSE 0.0 END)
                / COUNT(*), 2) AS cm_per_order
        FROM delivered_orders
        WHERE {where_clause}
        GROUP BY hour_band
        ORDER BY hour_band
    """).fetchdf()
    st.dataframe(ue_band, use_container_width=True, hide_index=True)

    col1, col2 = st.columns(2)
    with col1:
        fig_band = px.bar(
            ue_band, x="hour_band", y="cm_per_order", text_auto=True,
            title="Contribution Margin per Order by Hour Band (₹)",
            color="cm_per_order", color_continuous_scale=["#D62828", "#F77F00", "#2A9D8F"],
        )
        fig_band.add_hline(y=0, line_dash="dash", line_color="black")
        st.plotly_chart(fig_band, use_container_width=True)

    with col2:
        ue_city_night = con.execute(f"""
            WITH csn AS (
                SELECT city, COUNT(*) * {post_weeks_selected * 7} * 2300.0 AS night_store_cost
                FROM stores WHERE night_enabled = TRUE
                GROUP BY city
            )
            SELECT
                d.city,
                COUNT(*) AS night_orders,
                ROUND(AVG(d.net_revenue), 2) AS avg_net_rev,
                ROUND(AVG(d.rider_cost_per_order + d.packaging_cost), 2) AS avg_var_cost,
                ROUND(csn.night_store_cost / COUNT(*), 2) AS avg_store_cost,
                ROUND((SUM(d.net_revenue) - SUM(d.rider_cost_per_order) - SUM(d.packaging_cost) - csn.night_store_cost) / COUNT(*), 2) AS cm_per_night_order
            FROM delivered_orders d
            JOIN csn ON d.city = csn.city
            WHERE week_num BETWEEN {max(w_min, 9)} AND {max(w_max, 9)} AND d.day_night = 'Night' AND d.city IN ({city_sql}) AND d.experiment_group IN ({group_sql})
            GROUP BY d.city, csn.night_store_cost
            ORDER BY cm_per_night_order ASC
        """).fetchdf()
        if not ue_city_night.empty:
            fig_cn = px.bar(
                ue_city_night, x="city", y="cm_per_night_order", text_auto=True,
                title="Night CM per Order by City (₹)",
                color="cm_per_night_order", color_continuous_scale=["#D62828", "#F77F00", "#2A9D8F"],
            )
            fig_cn.add_hline(y=0, line_dash="dash", line_color="black")
            st.plotly_chart(fig_cn, use_container_width=True)

    st.subheader("Night Economics Waterfall & What-If Simulator")
    sim_col1, sim_col2 = st.columns(2)
    with sim_col1:
        sim_fee = st.slider("Night Delivery Fee (₹)", 0, 40, 25, step=5)
    with sim_col2:
        sim_stores_per_city = st.slider("Night-Enabled Stores per City (currently 4)", 1, 4, 2)
    # Show impact using baseline 29,343 night orders & ₹107.60 base variable margin before delivery fee
    # Base ex-delivery-fee net_rev = 0.22*(475.08 - 10.84) = 102.13; minus rider 58 - pkg 7 = +37.13
    sim_var_margin = 37.13 + sim_fee
    sim_store_cost_total = (sim_stores_per_city * 4) * 56 * 2300.0
    sim_store_cost_per_order = sim_store_cost_total / 29343.0
    sim_cm = sim_var_margin - sim_store_cost_per_order
    st.info(
        f"**Simulated Night CM/Order:** **₹{sim_cm:+.2f}** "
        f"(Variable margin ₹{sim_var_margin:.2f} − Store cost ₹{sim_store_cost_per_order:.2f}/order across {sim_stores_per_city * 4} stores)"
    )

with tab3:
    st.subheader("Randomization Check & Experiment Readout (Weeks 9–16)")
    exp_summary = pd.DataFrame([
        {"Metric": "Assigned Users", "Free Delivery": "21,098 (50.23%)", "Control": "20,902 (49.77%)", "Lift / Diff": "SRM p = 0.3413", "95% CI": "Balanced", "p-value": "0.3413"},
        {"Metric": "Pre-Launch Orders / User (W1–W8)", "Free Delivery": "3.4076", "Control": "3.4141", "Lift / Diff": "-0.0065 (-0.19%)", "95% CI": "[-0.0648, +0.0517]", "p-value": "0.8257"},
        {"Metric": "Night Conversion Rate (%)", "Free Delivery": "21.53%", "Control": "21.18%", "Lift / Diff": "+0.35 pp (+1.67%)", "95% CI": "[-0.43 pp, +1.14 pp]", "p-value": "0.3770"},
        {"Metric": "Night Orders / Assigned User", "Free Delivery": "0.7467", "Control": "0.6501", "Lift / Diff": "+0.0966 (+14.85%)", "95% CI": "[+0.0670, +0.1262]", "p-value": "1.66e-10"},
        {"Metric": "Night AOV (GMV, ₹)", "Free Delivery": "₹475.54", "Control": "₹474.54", "Lift / Diff": "+₹0.99 (+0.21%)", "95% CI": "[-₹4.19, +₹6.18]", "p-value": "0.7070"},
        {"Metric": "Night Var. Margin / Order (₹)", "Free Delivery": "₹37.26", "Control": "₹61.99", "Lift / Diff": "-₹24.73 (-39.89%)", "95% CI": "[-₹25.86, -₹23.59]", "p-value": "< 1e-300"},
        {"Metric": "Night Var. Margin / User (₹)", "Free Delivery": "₹27.82", "Control": "₹40.30", "Lift / Diff": "-₹12.48 (-30.96%)", "95% CI": "[-₹14.16, -₹10.80]", "p-value": "5.50e-48"},
        {"Metric": "Total Var. Margin / User (Day+Night)", "Free Delivery": "₹364.37", "Control": "₹371.84", "Lift / Diff": "-₹7.47 (-2.01%)", "95% CI": "[-₹13.77, -₹1.16]", "p-value": "0.0204"},
    ])
    st.dataframe(exp_summary, use_container_width=True, hide_index=True)

    nov_df = con.execute("""
        WITH wk_users AS (
            SELECT w.week_num, e.experiment_group, COUNT(DISTINCT e.customer_id) AS assigned_users
            FROM (SELECT DISTINCT week_num FROM delivered_orders WHERE since_launch = 1) w
            CROSS JOIN exp e
            GROUP BY w.week_num, e.experiment_group
        ),
        wk_orders AS (
            SELECT
                d.week_num,
                d.experiment_group,
                COUNT(*) AS night_orders,
                COUNT(DISTINCT d.customer_id) AS night_buyers
            FROM delivered_orders d
            WHERE d.since_launch = 1 AND d.day_night = 'Night'
            GROUP BY d.week_num, d.experiment_group
        )
        SELECT
            u.week_num,
            u.experiment_group,
            ROUND(1.0 * o.night_orders / u.assigned_users, 4) AS orders_per_user,
            ROUND(100.0 * o.night_buyers / u.assigned_users, 2) AS conv_pct
        FROM wk_users u
        JOIN wk_orders o ON u.week_num = o.week_num AND u.experiment_group = o.experiment_group
        ORDER BY u.week_num, u.experiment_group
    """).fetchdf()
    piv = nov_df.pivot(index="week_num", columns="experiment_group", values="orders_per_user").reset_index()
    piv["lift_pct"] = ((piv["free_delivery"] / piv["control"] - 1) * 100).round(2)

    c_left, c_right = st.columns(2)
    with c_left:
        fig_nov1 = px.line(
            nov_df, x="week_num", y="orders_per_user", color="experiment_group", markers=True,
            title="Night Orders per User by Week (Free Delivery vs Control)",
            labels={"week_num": "Week", "orders_per_user": "Night Orders / User"},
        )
        st.plotly_chart(fig_nov1, use_container_width=True)
    with c_right:
        fig_nov2 = px.bar(
            piv, x="week_num", y="lift_pct", text_auto=True,
            title="Novelty Effect Decay: % Lift in Night Orders/User (Weeks 9–16)",
            labels={"week_num": "Week", "lift_pct": "Lift (%)"},
            color="lift_pct", color_continuous_scale=["#D62828", "#F77F00", "#2A9D8F"],
        )
        fig_nov2.add_hline(y=0, line_dash="dash", line_color="black")
        st.plotly_chart(fig_nov2, use_container_width=True)

with tab4:
    st.subheader("M1: Data Quality Audit (340,249 Raw → 316,981 Clean Delivered Orders)")
    dq_df = pd.DataFrame([
        {"Issue": "Raw rows in orders.csv", "Rows Affected": "340,249", "Action / Fix": "Baseline raw table", "Remaining": "340,249"},
        {"Issue": "Mixed UTC & IST timestamps (legacy_pos)", "Rows Affected": "102,224", "Action / Fix": "Parsed `Z` timestamps as UTC and added +05:30 (330 min) to convert to IST", "Remaining": "340,249"},
        {"Issue": "City spelling & whitespace variants", "Rows Affected": "90,360", "Action / Fix": "Trimmed & mapped BLR/Bangalore/bengaluru -> Bengaluru; Bombay/mumbai -> Mumbai; Gurgaon/gurugram -> Gurugram; Hyd/hyderabad -> Hyderabad", "Remaining": "340,249"},
        {"Issue": "Duplicate order rows (exact + cross-system)", "Rows Affected": "3,702", "Action / Fix": "Deduplicated by order_id (3,477 DELIVERED, 123 REFUNDED, 102 CANCELLED)", "Remaining": "336,547"},
        {"Issue": "Test orders (is_test = True, ₹1 GMV)", "Rows Affected": "900 unique (917 raw)", "Action / Fix": "Excluded is_test = TRUE (870 DELIVERED, 30 CANCELLED unique)", "Remaining": "335,647"},
        {"Issue": "Cancelled orders", "Rows Affected": "8,661 unique", "Action / Fix": "Excluded status = 'CANCELLED'", "Remaining": "326,986"},
        {"Issue": "Refund rows (negative GMV, -R suffix)", "Rows Affected": "10,005 unique", "Action / Fix": "Separated & joined to DELIVERED orders via REPLACE(order_id, '-R', '')", "Remaining": "316,981"},
    ])
    st.dataframe(dq_df, use_container_width=True, hide_index=True)

    st.subheader("M3: The 12 Business Questions & SQL Queries")
    answers_table = pd.DataFrame([
        {"#": "Q1", "Question": "Delivered orders after cleaning (all 16 weeks)", "Answer": "316,981"},
        {"#": "Q2", "Question": "Net GMV by city since launch, ranked", "Answer": "1. Bengaluru ₹32,123,771.74 | 2. Mumbai ₹29,164,027.49 | 3. Gurugram ₹17,017,372.66 | 4. Hyderabad ₹16,815,852.52"},
        {"#": "Q3", "Question": "Share of orders since launch that are night orders (%)", "Answer": "16.89% (29,343 / 173,726)"},
        {"#": "Q4", "Question": "AOV (GMV) of night and day orders since launch", "Answer": "Night: ₹475.08 | Day: ₹575.30"},
        {"#": "Q5", "Question": "On-time % for night and day orders since launch", "Answer": "Night: 80.31% | Day: 66.58%"},
        {"#": "Q6", "Question": "Contribution margin per order (night vs day since launch)", "Answer": "Night: -₹21.52 | Day: +₹97.17"},
        {"#": "Q7", "Question": "City with most negative CM per night order", "Answer": "Hyderabad (-₹52.14/order), followed by Gurugram (-₹50.65)"},
        {"#": "Q8", "Question": "Night repeat rate since launch (>= 2 night orders)", "Answer": "85.72% (7,687 / 8,968 night buyers)"},
        {"#": "Q9", "Question": "Refund rate (refunded GMV as % of GMV) since launch", "Answer": "Night: 2.72% | Day: 1.81%"},
        {"#": "Q10", "Question": "Duplicate order rows removed", "Answer": "3,702 total (3,477 DELIVERED, 123 REFUNDED, 102 CANCELLED)"},
        {"#": "Q11", "Question": "Raw rows with timestamps stamped in UTC", "Answer": "102,224 (legacy_pos)"},
        {"#": "Q12", "Question": "Experiment night orders/user & % lift", "Answer": "Free Delivery: 0.7467 | Control: 0.6501 | Lift: +14.85%"},
    ])
    st.dataframe(answers_table, use_container_width=True, hide_index=True)

    sel_q = st.selectbox("Inspect SQL Query", list(QUESTION_QUERIES.keys()))
    st.code(QUESTION_QUERIES[sel_q], language="sql")

with tab5:
    st.subheader("M6: CFO Memo (1-Page Decision Summary)")
    st.markdown("""
**To:** Chief Financial Officer, Zippto  
**From:** Data Analytics  
**Subject:** Zippto Night Owl — End Free-Delivery Subsidy Immediately; Consolidate Night Dark Stores  

### Decision
**Do not shut down Night Owl outright — instead, (1) terminate the free-delivery subsidy immediately and (2) consolidate night operations from 16 stores to 8 hub stores (2 per city in Bengaluru/Mumbai, 1–2 in Hyderabad/Gurugram).** Night Owl is currently losing **-₹21.52 per order** (-₹631.5K over 8 weeks), driven by the ₹25 delivery-fee waiver and under-utilized dark stores in Hyderabad and Gurugram.

### Three Pieces of Evidence
1. **Unit economics are structurally fixable, not broken:** Night orders generate **+₹48.71/order** in variable margin (₹113.71 net revenue − ₹58.00 rider − ₹7.00 packaging), but **₹70.23/order** in fixed night store overhead (₹2,300/store-night across 16 stores = ₹2.06M) pushes CM to **-₹21.52/order**. In Bengaluru (45 orders/store-night), night orders are nearly breakeven (-₹1.77/order), whereas Hyderabad (22.6 orders/store-night) loses **-₹52.14/order**.
2. **Free delivery burns cash and its lift was purely a novelty effect:** Across 42,000 randomized users (SRM p = 0.34), free delivery lifted night orders/user by +14.85% overall (0.7467 vs 0.6501, p = 1.66e-10) with **zero AOV lift** (₹475.54 vs ₹474.54, p = 0.71), while slashing variable margin by **-₹24.73/order** (₹37.26 vs ₹61.99). Critically, the weekly lift decayed from **+36.5% in Week 9 to -0.1% in Week 16** — users did not build a paid habit.
3. **Organic night demand is sticky & fast:** Even in Control (paying ₹25 delivery fee), **85.72%** of night buyers repeat (2+ orders), and night deliveries achieve **80.31% on-time** (vs 66.58% day).

### Key Risks & Mitigations
- **Churn from removing free delivery:** Week 16 already shows parity between arms (-0.1% lift); monitor Week 17–18 retention.
- **On-time SLA risk from store consolidation:** Consolidating to 2 hub stores in Hyderabad/Gurugram may increase rider distance; cap night delivery radius at 3–4 km.
- **Higher night refund rate (2.72% vs 1.81% day):** Audit late-night cold-chain/stockouts before scaling.
""")

    st.subheader("M7: AI Judgment")
    st.markdown("""
- **Where AI helped:** Rapidly scaffolding the DuckDB cleaning pipeline, generating parameterized SQL for all 12 questions, and computing Welch t-tests / Wald CIs / weekly novelty pivots in seconds.
- **How we verified it:** Built automated `pytest` assertions checking row conservation (340,249 raw -> 316,981 delivered), zero pre-launch night orders after UTC-to-IST conversion, 100% refund-to-order matching, and SRM balance on the 42,000 experiment users.
- **One place AI / naive logic was wrong:** Initially, DuckDB's `read_csv_auto` auto-parsed `created_at` as `TIMESTAMPTZ` using the local machine's timezone, and a naive refund join or timestamp filter on `REFUNDED` rows would classify refunds by their *refund timestamp* (6 hours later, flipping night orders into day and vice versa). Explicitly reading `created_at` as `VARCHAR`, converting `legacy_pos` UTC (`Z`) by `+330 minutes`, and linking `-R` refunds to their parent `DELIVERED` order via `order_id` fixed both bugs.
""")

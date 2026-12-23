import json
from pathlib import Path
import pandas as pd

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

def main():
    orders = pd.read_csv(DATA_DIR / "orders.csv", dtype={"promo_code": str}, low_memory=False)
    customers = pd.read_csv(DATA_DIR / "customers.csv")
    stores = pd.read_csv(DATA_DIR / "stores.csv")
    riders = pd.read_csv(DATA_DIR / "riders.csv")
    exp = pd.read_csv(DATA_DIR / "experiment_assignment.csv")

    print("=== TABLE SHAPES ===")
    print(f"orders: {orders.shape}")
    print(f"customers: {customers.shape}, unique customer_id: {customers['customer_id'].nunique()}")
    print(f"stores: {stores.shape}, unique store_id: {stores['store_id'].nunique()}")
    print(f"riders: {riders.shape}, unique rider_id: {riders['rider_id'].nunique()}")
    print(f"experiment_assignment: {exp.shape}, unique customer_id: {exp['customer_id'].nunique()}")

    print("\n=== ORDERS COLUMNS & NULLS ===")
    print(orders.isna().sum())

    print("\n=== SOURCE_SYSTEM & TIMESTAMP FORMATS ===")
    print(orders["source_system"].value_counts(dropna=False))
    has_z = orders["created_at"].astype(str).str.endswith("Z")
    has_t = orders["created_at"].astype(str).str.contains("T", regex=False)
    has_plus = orders["created_at"].astype(str).str.contains("+", regex=False)
    print(pd.crosstab(orders["source_system"], [has_z.rename("ends_Z"), has_t.rename("has_T"), has_plus.rename("has_plus")]))

    print("\n=== IS_TEST ===")
    print(orders["is_test"].value_counts(dropna=False))

    print("\n=== STATUS ===")
    print(orders["status"].value_counts(dropna=False))

    print("\n=== CITY RAW VALUES ===")
    print(orders["city"].value_counts(dropna=False))

    print("\n=== DUPLICATES ===")
    exact_dups = orders.duplicated(keep="first").sum()
    print(f"Exact full-row duplicates: {exact_dups}")
    print("Duplicates by (order_id, status):")
    print(orders.duplicated(subset=["order_id", "status"], keep="first").sum())
    
    # Check order_ids appearing > 1 time
    oid_counts = orders["order_id"].value_counts()
    multi_oids = oid_counts[oid_counts > 1].index
    print(f"order_ids appearing >1 time: {len(multi_oids)}")
    sub = orders[orders["order_id"].isin(multi_oids[:10])].sort_values(["order_id", "status"])
    print("Sample multi-row order_ids:")
    print(sub[["order_id", "status", "gmv", "discount", "delivery_fee", "created_at", "source_system", "is_test"]].to_string())

    # Breakdown of (order_id, status) patterns for multi-row order_ids
    multi_df = orders[orders["order_id"].isin(multi_oids)]
    print("\nStatus combinations for multi-row order_ids:")
    combos = multi_df.groupby("order_id")["status"].apply(lambda s: tuple(sorted(s))).value_counts()
    print(combos)

    print("\n=== NUMERIC RANGES BY STATUS ===")
    print(orders.groupby("status")[["gmv", "discount", "delivery_fee", "promised_minutes", "delivered_minutes"]].agg(["min", "max", "count"]))

    print("\n=== CHECK REFUND ROWS IN DETAIL ===")
    refunds = orders[orders["status"] == "REFUNDED"]
    print(f"Refund rows: {len(refunds)}, is_test in refunds: {refunds['is_test'].value_counts().to_dict()}")
    print("Duplicate (order_id, status) in refunds:", refunds.duplicated(subset=["order_id", "status"]).sum())
    print("Sample refunds:")
    print(refunds.head(5).to_string())

    print("\n=== CHECK PROMO_CODE ===")
    print(orders["promo_code"].value_counts(dropna=False))

if __name__ == "__main__":
    main()

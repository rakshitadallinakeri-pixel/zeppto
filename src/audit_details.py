from pathlib import Path
import pandas as pd

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

def main():
    orders = pd.read_csv(DATA_DIR / "orders.csv", dtype={"promo_code": str}, low_memory=False)
    stores = pd.read_csv(DATA_DIR / "stores.csv")
    customers = pd.read_csv(DATA_DIR / "customers.csv")
    exp = pd.read_csv(DATA_DIR / "experiment_assignment.csv")

    print("=== ORDER_ID MULTIPLICITY ===")
    print(orders["order_id"].value_counts().value_counts())

    print("\n=== OVERLAP OF IS_TEST AND DUPLICATES ===")
    print("is_test=True count:", orders["is_test"].sum())
    print("is_test=True & duplicated(order_id):", orders[orders["is_test"]].duplicated(subset=["order_id"]).sum())
    print("is_test=False & duplicated(order_id):", orders[~orders["is_test"]].duplicated(subset=["order_id"]).sum())
    print("is_test=True by status:\n", orders[orders["is_test"]]["status"].value_counts())

    # Check if any order_id has both is_test=True and False
    test_oids = set(orders.loc[orders["is_test"], "order_id"])
    non_test_oids = set(orders.loc[~orders["is_test"], "order_id"])
    print("Overlap order_ids between test and non-test:", len(test_oids & non_test_oids))

    print("\n=== REFUND LINKING TO DELIVERED ORDERS ===")
    deliv = orders[(orders["status"] == "DELIVERED") & (~orders["is_test"])].drop_duplicates(subset=["order_id"])
    ref = orders[(orders["status"] == "REFUNDED") & (~orders["is_test"])].drop_duplicates(subset=["order_id"])
    ref = ref.copy()
    ref["base_order_id"] = ref["order_id"].str.replace("-R$", "", regex=True)
    merged = ref.merge(deliv, left_on="base_order_id", right_on="order_id", suffixes=("_ref", "_deliv"), how="left")
    print(f"Unique non-test refunds: {len(ref)}, matched to DELIVERED: {merged['order_id_deliv'].notna().sum()}")
    print("Unmatched refunds:", merged["order_id_deliv"].isna().sum())
    print("Same created_at?:", (merged["created_at_ref"] == merged["created_at_deliv"]).value_counts().to_dict())
    print("Same source_system?:", (merged["source_system_ref"] == merged["source_system_deliv"]).value_counts().to_dict())
    print("Sample matched refunds vs delivered:")
    print(merged[["order_id_ref", "order_id_deliv", "created_at_ref", "created_at_deliv", "gmv_ref", "gmv_deliv", "discount_deliv", "delivery_fee_deliv"]].head(5).to_string())

    print("\n=== CHECK SMALL GMV / DISCOUNT / DELIVERY_FEE ===")
    print("DELIVERED gmv < 50:", (deliv["gmv"] < 50).sum())
    print("DELIVERED discount > gmv:", (deliv["discount"] > deliv["gmv"]).sum())
    print("DELIVERED delivery_fee values:\n", deliv["delivery_fee"].value_counts().head(10))

    print("\n=== CHECK CITY VS STORE_ID ===")
    city_map = {
        "Bengaluru": "Bengaluru", "bengaluru ": "Bengaluru", "Bangalore": "Bengaluru", "BLR": "Bengaluru",
        "Mumbai": "Mumbai", "Bombay": "Mumbai", "mumbai": "Mumbai",
        "Gurugram": "Gurugram", "Gurgaon": "Gurugram", "gurugram": "Gurugram",
        "Hyderabad": "Hyderabad", "hyderabad": "Hyderabad", "Hyd": "Hyderabad",
    }
    orders["city_clean"] = orders["city"].map(city_map)
    print("Unmapped cities:", orders["city_clean"].isna().sum())
    m = orders.merge(stores, on="store_id", suffixes=("_ord", "_store"))
    print("City mismatch between order and store:", (m["city_clean"] != m["city_store"]).sum())

    print("\n=== EXPERIMENT ASSIGNMENT CHECK ===")
    print("exp groups:\n", exp["experiment_group"].value_counts(dropna=False))
    print("assigned_at values:\n", exp["assigned_at"].value_counts(dropna=False))
    cust_exp = customers.merge(exp, on="customer_id", how="outer")
    print("Customers without exp:", cust_exp["experiment_group"].isna().sum())
    print("Exp without customers:", cust_exp["city"].isna().sum())
    print("City vs experiment_group:\n", pd.crosstab(cust_exp["city"], cust_exp["experiment_group"]))

if __name__ == "__main__":
    main()

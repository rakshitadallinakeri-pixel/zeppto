"""Automated verification tests for Zippto Night Owl pipeline and 12 questions."""

from pathlib import Path
import sys
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from pipeline import QUESTION_QUERIES, build_duckdb

@pytest.fixture(scope="module")
def con():
    return build_duckdb()

def test_data_quality_invariants(con):
    raw_cnt = con.execute("SELECT COUNT(*) FROM raw_orders").fetchone()[0]
    assert raw_cnt == 340249

    # Zero night orders before launch (2026-09-28 00:00 IST) proves UTC->IST conversion
    pre_night = con.execute(
        "SELECT COUNT(*) FROM delivered_orders WHERE since_launch = 0 AND day_night = 'Night'"
    ).fetchone()[0]
    assert pre_night == 0

    # All refund rows match a cleaned delivered order
    unmatched_refunds = con.execute("""
        SELECT COUNT(*) FROM refunds r
        LEFT JOIN delivered_orders d ON r.order_id = d.order_id
        WHERE d.order_id IS NULL
    """).fetchone()[0]
    assert unmatched_refunds == 0

def test_12_questions(con):
    q1 = con.execute(QUESTION_QUERIES["Q1"]).fetchone()[0]
    assert q1 == 316981

    q2 = con.execute(QUESTION_QUERIES["Q2"]).fetchdf()
    assert list(q2["city"]) == ["Bengaluru", "Mumbai", "Gurugram", "Hyderabad"]

    q3 = con.execute(QUESTION_QUERIES["Q3"]).fetchone()[0]
    assert q3 == pytest.approx(16.89, abs=0.01)

    q4 = con.execute(QUESTION_QUERIES["Q4"]).fetchdf().set_index("day_night")["aov_gmv"]
    assert q4["Night"] == pytest.approx(475.08, abs=0.01)
    assert q4["Day"] == pytest.approx(575.30, abs=0.01)

    q5 = con.execute(QUESTION_QUERIES["Q5"]).fetchdf().set_index("day_night")["on_time_pct"]
    assert q5["Night"] == pytest.approx(80.31, abs=0.01)
    assert q5["Day"] == pytest.approx(66.58, abs=0.01)

    q6 = con.execute(QUESTION_QUERIES["Q6"]).fetchdf().set_index("day_night")["cm_per_order"]
    assert q6["Night"] == pytest.approx(-21.52, abs=0.01)
    assert q6["Day"] == pytest.approx(97.17, abs=0.01)

    q7 = con.execute(QUESTION_QUERIES["Q7"]).fetchone()
    assert q7[0] == "Hyderabad"
    assert q7[1] == pytest.approx(-52.14, abs=0.01)

    q8 = con.execute(QUESTION_QUERIES["Q8"]).fetchone()[0]
    assert q8 == pytest.approx(85.72, abs=0.01)

    q9 = con.execute(QUESTION_QUERIES["Q9"]).fetchdf().set_index("day_night")["refund_rate_pct"]
    assert q9["Night"] == pytest.approx(2.72, abs=0.01)
    assert q9["Day"] == pytest.approx(1.81, abs=0.01)

    q10 = con.execute(QUESTION_QUERIES["Q10"]).fetchone()[0]
    assert q10 == 3702

    q11 = con.execute(QUESTION_QUERIES["Q11"]).fetchone()[0]
    assert q11 == 102224

    q12 = con.execute(QUESTION_QUERIES["Q12"]).fetchdf().set_index("experiment_group")["night_orders_per_user"]
    lift = (q12["free_delivery"] / q12["control"] - 1) * 100
    assert lift == pytest.approx(14.85, abs=0.05)

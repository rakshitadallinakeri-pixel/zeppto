# Zippto Night Owl: Unit Economics & Experiment Readout

Analysis, SQL/DuckDB pipeline, statistical experiment readout, CFO memo, and interactive Streamlit dashboard for **Zippto Night Owl** (India AI Open Round 2 — Data Analyst Gen AI).

## Key Findings
- **Night Orders (00:00–04:00 IST)** lose **-₹21.52/order** (-₹631.5K over 8 weeks) after ₹2.06M in night store overhead, despite **+₹48.71/order** variable margin.
- **Free Delivery Experiment (42,000 users, SRM p = 0.34):** Lifted night orders/user by **+14.85%** overall (0.7467 vs 0.6501, `p = 1.66e-10`) with no AOV lift (`p = 0.71`), while cutting variable margin by **-₹24.73/order**.
- **Novelty Effect:** Weekly lift decayed monotonically from **+36.52% in Week 9** to **-0.12% in Week 16**.
- **Recommendation:** End the free-delivery subsidy immediately and consolidate night-enabled dark stores from 16 to 8 hub stores.

## Project Structure
- `app.py` — Interactive Streamlit dashboard (filters by City, Hour Band, Week, Experiment Group, with store drill-down, unit economics simulator, novelty decay chart, 12 questions + SQL, and CFO memo).
- `src/pipeline.py` — DuckDB data cleaning, UTC→IST conversion, refund linking, and all 12 SQL queries.
- `src/audit_data.py` & `src/experiment_analysis.py` — Data quality audit and statistical experiment/novelty tests.
- `tests/test_pipeline.py` — Automated `pytest` verification suite.
- `docs/REPORT.md` — Complete report covering M1–M4, M6 (CFO Memo), and M7 (AI Judgment).

## Quickstart
```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
pytest
streamlit run app.py
```

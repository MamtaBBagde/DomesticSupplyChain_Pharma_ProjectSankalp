"""
tests/test_rules.py — Deterministic boundary unit tests (no API key required).
Tests values just below, at, and just above every CO-POL-014 v4.2 & SC-AGR-CF-003 limit.
"""
from datetime import date
import pandas as pd

from agent.data import CleanedDataStore, clean_code, clean_invoice_no
from agent.rules import (
    build_executive_dashboard,
    check_claim_window,
    detect_fefo_and_block_risks,
    evaluate_claim,
    evaluate_scheme_guardrail,
)


def _mock_store() -> CleanedDataStore:
    sku = pd.DataFrame([
        {"sku_code": "PFL1401", "product_description": "Panto 40", "therapy_area": "Gastro", "shelf_life_months": 24, "pts_inr": 98.70, "mrp_inr": 140.0},
    ])
    batch = pd.DataFrame([
        {"batch_no": "F2440122", "sku_code": "PFL1401", "mfg_site": "Goa", "mfg_date": pd.Timestamp("2024-06-01"), "expiry_date": pd.Timestamp("2026-06-30"), "batch_qty_packs": 5000},
        {"batch_no": "F2540999", "sku_code": "PFL1401", "mfg_site": "Goa", "mfg_date": pd.Timestamp("2025-06-01"), "expiry_date": pd.Timestamp("2027-06-30"), "batch_qty_packs": 5000},
    ])
    stk = pd.DataFrame([
        {"stockist_code": "STK0025", "stockist_name": "Demo Pharma", "cnf_code": "CF-N01", "city": "Delhi", "state": "DL"},
    ])
    ps = pd.DataFrame([
        {
            "invoice_no": "INV/N01/2504/000100",
            "invoice_date": pd.Timestamp("2026-04-15"),
            "cnf_code": "CF-E01",
            "stockist_code": "STK0025",
            "sku_code": "PFL1401",
            "batch_no": "F2540999",
            "ordered_qty": 300.0,
            "invoiced_qty": 250.0,
            "free_qty": 22.0,
            "pts_inr": 98.70,
            "net_value_inr": 24675.0,
            "scheme_code": "QS10P2",
            "expiry_date": pd.Timestamp("2027-06-30"),
        },
        {
            "invoice_no": "INV/N01/2501/000050",
            "invoice_date": pd.Timestamp("2025-01-15"),
            "cnf_code": "CF-N01",
            "stockist_code": "STK0025",
            "sku_code": "PFL1401",
            "batch_no": "F2440122",
            "ordered_qty": 272.0,
            "invoiced_qty": 250.0,
            "free_qty": 22.0,
            "pts_inr": 98.70,
            "net_value_inr": 24675.0,
            "scheme_code": "",
            "expiry_date": pd.Timestamp("2026-06-30"),
        },
    ])
    snap = pd.DataFrame([
        {
            "snapshot_date": pd.Timestamp("2026-04-30"),
            "cnf_code": "CF-E01",
            "cnf_city": "Kolkata",
            "sku_code": "PFL1401",
            "batch_no": "F2440122",
            "expiry_date": pd.Timestamp("2026-07-15"),
            "qty_on_hand_packs": 400.0,
            "avg_monthly_outward_packs": 100.0,
            "pts_inr": 98.70,
        },
    ])
    clm = pd.DataFrame([
        {
            "claim_no": "CLM-2604-00001",
            "claim_date": pd.Timestamp("2026-04-10"),
            "stockist_code": "STK0025",
            "cnf_code": "CF-N01",
            "sku_code": "PFL1401",
            "batch_no": "F2440122",
            "qty_claimed": 272.0,
            "claim_value_inr": 26846.40,
            "original_invoice_ref": "INV/N01/2501/000050",
        },
    ])
    return CleanedDataStore(sku, batch, stk, ps, snap, clm, pd.DataFrame(), {})


# 1. Boundary tests for ±90-day claim window (CO-POL-014 §5.2)
def test_claim_window_boundaries():
    expiry = date(2026, 6, 30)
    assert check_claim_window(date(2026, 3, 31), expiry)["passed"] is False  # -91 days (saleable)
    assert check_claim_window(date(2026, 4, 1), expiry)["passed"] is True    # -90 days (pass)
    assert check_claim_window(date(2026, 9, 28), expiry)["passed"] is True   # +90 days (pass)
    assert check_claim_window(date(2026, 9, 29), expiry)["passed"] is False  # +91 days (expired)


# 2. Duplicate claim detection (CO-POL-014 §5.6)
def test_duplicate_claim_rejected():
    store = _mock_store()
    res = evaluate_claim(
        store,
        stockist_code="STK0025",
        batch_no="F2440122",
        qty_claimed=272,
        claim_date=date(2026, 5, 10),
        invoice_ref="INV/N01/2501/000050",
        claim_id="CLM-2605-04488",
    )
    assert res["verdict"] == "REJECT"
    assert "DUPLICATE_CLAIM" in res["reason"]
    assert res["claim_value_inr"] == 26846.40


# 3. Missing invoice escalates to human review (CO-POL-014 §5.4)
def test_missing_invoice_escalates():
    store = _mock_store()
    store.expiry_claims = store.expiry_claims.iloc[0:0]
    res = evaluate_claim(
        store,
        stockist_code="STK0025",
        batch_no="F2440122",
        qty_claimed=100,
        claim_date=date(2026, 5, 10),
        invoice_ref=None,
    )
    assert res["verdict"] == "NEEDS_HUMAN_REVIEW"
    assert "MISSING_INVOICE_REF" in res["reason"]


# 4. Quantity limit check (CO-POL-014 §5.5): 272 passes, 273 fails
def test_quantity_limit_boundaries():
    store = _mock_store()
    store.expiry_claims = store.expiry_claims.iloc[0:0]
    ok = evaluate_claim(store, "STK0025", "F2440122", 272, date(2026, 5, 10), "INV-N01-2501-000050")
    assert ok["verdict"] == "APPROVE"

    over = evaluate_claim(store, "STK0025", "F2440122", 273, date(2026, 5, 10), "INV/N01/2501/000050")
    assert over["verdict"] == "REJECT"
    assert "QTY_EXCEEDS_BILLED" in over["reason"]


# 5. FEFO breach detection (SC-AGR-CF-003 Clause 6.3)
def test_fefo_violation_detected():
    store = _mock_store()
    res = detect_fefo_and_block_risks(store, as_of_date=date(2026, 4, 30), cnf_code="CF-E01")
    assert res["fefo_breaches_count"] == 1
    assert res["fefo_breaches"][0]["shipped_batch"] == "F2540999"


# 6. Pre-scheme FOC cap breach & invoice normalization
def test_scheme_guardrail_and_normalizers():
    store = _mock_store()
    res = evaluate_scheme_guardrail(store, stockist_code="STK0025")
    assert res["foc_cap_breached"] is True
    assert clean_invoice_no("inv-s02-2510-053444") == "INV/S02/2510/053444"
    assert clean_code(" stk0025 ") == "STK0025"


def test_foc_cap_is_calculated_for_latest_fiscal_quarter():
    store = _mock_store()
    store.primary_sales = pd.DataFrame([
        {
            "invoice_date": pd.Timestamp("2026-03-15"),
            "stockist_code": "STK0025",
            "sku_code": "PFL1401",
            "invoiced_qty": 100.0,
            "free_qty": 100.0,
            "pts_inr": 100.0,
            "net_value_inr": 1000.0,
            "scheme_code": "Q4",
        },
        {
            "invoice_date": pd.Timestamp("2026-04-15"),
            "stockist_code": "STK0025",
            "sku_code": "PFL1401",
            "invoiced_qty": 100.0,
            "free_qty": 0.0,
            "pts_inr": 100.0,
            "net_value_inr": 10000.0,
            "scheme_code": "",
        },
    ])

    result = evaluate_scheme_guardrail(store)

    assert result["foc_period"] == "FY27 Q1"
    assert result["foc_pct"] == 0.0
    assert result["foc_cap_breached"] is False


def test_executive_dashboard_reports_source_backed_sku_margin_leakage_matrix():
    store = _mock_store()
    store.expiry_claims = store.expiry_claims.iloc[0:0]
    dashboard = build_executive_dashboard(store)

    sku_matrix = dashboard["allocation"]["sku_margin_leakage_matrix"]
    sku_row = sku_matrix["rows"][0]

    assert sku_matrix["foc_period"] == "FY27 Q1"
    assert sku_matrix["high_risk_claims_share_pct"] == 0.0
    assert sku_row["sku_code"] == "PFL1401"
    assert sku_row["primary_sales_lakh"] == 0.2
    assert sku_row["foc_pct"] == 8.8
    assert sku_row["stock_cover_months"] == 4.0
    assert sku_row["action_codes"] == ["REDUCE_ALLOCATION", "CAP_SCHEMES", "MONITOR_FEFO"]
    assert sku_row["source_evidence"]["primary_sales_invoice_ids"] == ["INV/N01/2504/000100"]
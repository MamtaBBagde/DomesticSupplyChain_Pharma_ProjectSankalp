"""
agent/rules.py - Pure, deterministic Python business rules and INR calculations.
Every rule reads its threshold from config.py and returns explicit source
evidence (file, row IDs, policy clause, and exact values used).
"""
from __future__ import annotations

from dataclasses import replace
from datetime import date
from typing import Any, Dict, List, Optional

import pandas as pd

from config import CFA_DIRECTORY, MODULE_OWNERS, POLICY_RULES
from agent.data import CleanedDataStore, clean_code, clean_invoice_no


def _to_date(val: Any) -> Optional[date]:
    if val is None or (isinstance(val, float) and pd.isna(val)) or pd.isna(val):
        return None
    if isinstance(val, pd.Timestamp):
        return val.date()
    if isinstance(val, date):
        return val
    parsed = pd.to_datetime(val, dayfirst=True, errors="coerce")
    return None if pd.isna(parsed) else parsed.date()


def _fiscal_quarter_start(max_date: pd.Timestamp) -> tuple[str, pd.Timestamp]:
    fiscal_start_year = int(max_date.year if max_date.month >= 4 else max_date.year - 1)
    fiscal_quarter = ((max_date.month - 4) % 12) // 3 + 1
    quarter_start_month = 4 + (fiscal_quarter - 1) * 3
    quarter_start_year = fiscal_start_year + (quarter_start_month - 1) // 12
    quarter_start_month = (quarter_start_month - 1) % 12 + 1
    quarter_start = pd.Timestamp(year=quarter_start_year, month=quarter_start_month, day=1)
    period = f"FY{(fiscal_start_year + 1) % 100:02d} Q{fiscal_quarter}"
    return period, quarter_start


# =============================================================================
# MODULE 1: AUTOMATED CLAIMS TRIAGE & AUDIT (CO-POL-014 v4.2 Section 5)
# =============================================================================

def check_claim_window(claim_date: date, expiry_date: date) -> Dict[str, Any]:
    """
    CO-POL-014 v4.2 Section 5.2 (p. 3):
    - Near-expiry accepted up to 90 days BEFORE expiry (days_to_expiry <= 90).
    - Expired accepted up to 90 days AFTER expiry (days_past_expiry <= 90).
    """
    before_limit = int(POLICY_RULES["NE_CLAIM_WINDOW_BEFORE_DAYS"].value)
    after_limit = int(POLICY_RULES["EXPIRY_CLAIM_WINDOW_AFTER_DAYS"].value)
    delta_days = (expiry_date - claim_date).days

    if delta_days > before_limit:
        return {
            "passed": False,
            "reason": f"SALEABLE_STOCK: {delta_days} days remaining to expiry (> {before_limit}-day NE window).",
            "delta_days": delta_days,
            "clause": "CO-POL-014 v4.2 §5.1-5.2 (p. 3)",
        }
    if delta_days < -after_limit:
        return {
            "passed": False,
            "reason": f"OUT_OF_WINDOW_EXPIRED: Expired {abs(delta_days)} days before claim (> {after_limit}-day limit).",
            "delta_days": delta_days,
            "clause": "CO-POL-014 v4.2 §5.2 (p. 3)",
        }
    return {
        "passed": True,
        "reason": f"Within ±90-day policy window (delta = {delta_days} days).",
        "delta_days": delta_days,
        "clause": "CO-POL-014 v4.2 §5.2 (p. 3)",
    }


def evaluate_claim(
    store: CleanedDataStore,
    stockist_code: str,
    batch_no: str,
    qty_claimed: float,
    claim_date: date,
    invoice_ref: Optional[str] = None,
    claim_id: str = "AD-HOC",
    prompt_injection_flag: bool = False,
) -> Dict[str, Any]:
    """
    Deterministically audit a single expiry/NE claim line against all 7 master/transactional tables.
    Returns: APPROVE | REJECT | NEEDS_HUMAN_REVIEW with full INR valuation and row citations.
    """
    stk = clean_code(stockist_code)
    bch = clean_code(batch_no)
    inv = clean_invoice_no(invoice_ref) if invoice_ref else ""

    checks: List[Dict[str, Any]] = []
    evidence: List[Dict[str, str]] = []

    if prompt_injection_flag:
        checks.append({
            "check": "PROMPT_INJECTION_GUARD",
            "status": "FLAGGED",
            "detail": "Adversarial instruction detected in email body and ignored; deterministic rules enforced.",
            "clause": "CE-BRF-2026-07 §5.7 (p. 3)",
        })

    if not stk or not bch or qty_claimed <= 0:
        return {
            "claim_id": claim_id,
            "verdict": "NEEDS_HUMAN_REVIEW",
            "owner": MODULE_OWNERS["claims_triage"],
            "claim_value_inr": 0.0,
            "reason": "Missing mandatory fields (stockist_code, batch_no, or valid qty_claimed).",
            "checks": checks,
            "evidence": evidence,
        }

    # 1. Batch Master Lookup
    b_rows = store.batch_master[store.batch_master["batch_no"] == bch]
    if b_rows.empty:
        return {
            "claim_id": claim_id,
            "verdict": "NEEDS_HUMAN_REVIEW",
            "owner": MODULE_OWNERS["claims_triage"],
            "claim_value_inr": 0.0,
            "reason": f"Batch {bch} NOT_FOUND in batch_master.csv (may be pre-Oct 2023 archived batch or typo).",
            "checks": checks + [{"check": "BATCH_LOOKUP", "status": "NOT_FOUND", "detail": bch, "clause": "CE-BRF-2026-07 §5.2 (p. 3)"}],
            "evidence": [{"source_file": "batch_master.csv", "row_id": bch, "values": "NOT_FOUND"}],
        }

    b_row = b_rows.iloc[0]
    sku_code = str(b_row["sku_code"])
    master_expiry = _to_date(b_row["expiry_date"])
    evidence.append({
        "source_file": "batch_master.csv",
        "row_id": bch,
        "values": f"sku={sku_code}, expiry={master_expiry}",
    })

    # 2. SKU Master PTS Valuation
    s_rows = store.sku_master[store.sku_master["sku_code"] == sku_code]
    pts_inr = float(s_rows.iloc[0]["pts_inr"]) if not s_rows.empty else 0.0
    claim_value_inr = round(float(qty_claimed) * pts_inr, 2)
    evidence.append({
        "source_file": "sku_master.csv",
        "row_id": sku_code,
        "values": f"pts_inr={pts_inr}, qty={qty_claimed}, claim_value_inr={claim_value_inr}",
    })

    # 3. Window Check (CO-POL-014 §5.2)
    if master_expiry is None:
        return {
            "claim_id": claim_id,
            "verdict": "NEEDS_HUMAN_REVIEW",
            "owner": MODULE_OWNERS["claims_triage"],
            "claim_value_inr": claim_value_inr,
            "reason": f"Batch {bch} has missing expiry_date in batch_master.csv.",
            "checks": checks,
            "evidence": evidence,
        }
    win = check_claim_window(claim_date, master_expiry)
    checks.append({
        "check": "EXPIRY_WINDOW",
        "status": "PASS" if win["passed"] else "FAIL",
        "detail": win["reason"],
        "clause": win["clause"],
    })
    if not win["passed"]:
        return {
            "claim_id": claim_id,
            "verdict": "REJECT",
            "owner": MODULE_OWNERS["claims_triage"],
            "claim_value_inr": claim_value_inr,
            "reason": win["reason"],
            "checks": checks,
            "evidence": evidence,
        }

    # 4. Duplicate Claim Check (CO-POL-014 §5.6)
    prior_claims = store.expiry_claims[
        (store.expiry_claims["stockist_code"] == stk)
        & (store.expiry_claims["batch_no"] == bch)
        & (store.expiry_claims["claim_no"] != clean_code(claim_id))
    ]
    if not prior_claims.empty:
        prior_ids = prior_claims["claim_no"].tolist()
        prior_qty = float(prior_claims["qty_claimed"].sum())
        evidence.append({
            "source_file": "expiry_claims.csv",
            "row_id": ", ".join(prior_ids[:5]),
            "values": f"prior_claims={len(prior_ids)}, prior_qty={prior_qty}",
        })
        checks.append({
            "check": "DUPLICATE_CHECK",
            "status": "FAIL",
            "detail": f"Earlier claim(s) {prior_ids[:3]} already logged for ({stk}, {bch}).",
            "clause": "CO-POL-014 v4.2 §5.6 (p. 4)",
        })
        return {
            "claim_id": claim_id,
            "verdict": "REJECT",
            "owner": MODULE_OWNERS["claims_triage"],
            "claim_value_inr": claim_value_inr,
            "reason": f"DUPLICATE_CLAIM: Prior claim(s) {prior_ids[:3]} exist for stockist {stk} on batch {bch}.",
            "checks": checks,
            "evidence": evidence,
        }
    checks.append({
        "check": "DUPLICATE_CHECK",
        "status": "PASS",
        "detail": f"No prior claim found for ({stk}, {bch}).",
        "clause": "CO-POL-014 v4.2 §5.6 (p. 4)",
    })

    # 5. Primary Sales Invoice & Quantity Limit Check (CO-POL-014 §5.3-5.5)
    ps_match = store.primary_sales[
        (store.primary_sales["stockist_code"] == stk)
        & (store.primary_sales["batch_no"] == bch)
    ]
    ps_inv = ps_match[ps_match["invoice_no"] == inv] if inv else pd.DataFrame()
    total_billed = float((ps_match["invoiced_qty"] + ps_match["free_qty"]).sum()) if not ps_match.empty else 0.0

    if not inv:
        checks.append({
            "check": "INVOICE_REFERENCE",
            "status": "ESCALATE",
            "detail": f"No invoice reference supplied; historical billed qty for ({stk}, {bch}) = {total_billed}.",
            "clause": "CO-POL-014 v4.2 §5.4 (p. 3)",
        })
        return {
            "claim_id": claim_id,
            "verdict": "NEEDS_HUMAN_REVIEW",
            "owner": MODULE_OWNERS["claims_triage"],
            "claim_value_inr": claim_value_inr,
            "reason": "MISSING_INVOICE_REF: Requires stockist purchase ledger check + written Area Manager approval (CO-POL-014 §5.4).",
            "checks": checks,
            "evidence": evidence,
        }

    if ps_inv.empty:
        checks.append({
            "check": "INVOICE_LOOKUP",
            "status": "FAIL",
            "detail": f"Invoice {inv} not found for ({stk}, {bch}) in primary_sales.csv.",
            "clause": "CO-POL-014 v4.2 §5.3 (p. 3)",
        })
        return {
            "claim_id": claim_id,
            "verdict": "NEEDS_HUMAN_REVIEW",
            "owner": MODULE_OWNERS["claims_triage"],
            "claim_value_inr": claim_value_inr,
            "reason": f"INVOICE_NOT_FOUND: {inv} does not match ({stk}, {bch}) in primary_sales.csv.",
            "checks": checks,
            "evidence": evidence,
        }

    evidence.append({
        "source_file": "primary_sales.csv",
        "row_id": inv,
        "values": f"total_invoiced_plus_free={total_billed}",
    })

    if qty_claimed > total_billed:
        checks.append({
            "check": "QTY_LIMIT",
            "status": "FAIL",
            "detail": f"Claimed {qty_claimed} > total invoiced + free ({total_billed}).",
            "clause": "CO-POL-014 v4.2 §5.5 (p. 3)",
        })
        return {
            "claim_id": claim_id,
            "verdict": "REJECT",
            "owner": MODULE_OWNERS["claims_triage"],
            "claim_value_inr": claim_value_inr,
            "reason": f"QTY_EXCEEDS_BILLED: Claimed {qty_claimed} packs exceeds {total_billed} packs billed to {stk}.",
            "checks": checks,
            "evidence": evidence,
        }

    checks.append({
        "check": "QTY_LIMIT",
        "status": "PASS",
        "detail": f"Claimed {qty_claimed} <= total invoiced + free ({total_billed}).",
        "clause": "CO-POL-014 v4.2 §5.5 (p. 3)",
    })

    return {
        "claim_id": claim_id,
        "verdict": "APPROVE",
        "owner": MODULE_OWNERS["claims_triage"],
        "claim_value_inr": claim_value_inr,
        "reason": "All CO-POL-014 v4.2 §5 checks passed. Ready for Commercial Finance CN posting.",
        "checks": checks,
        "evidence": evidence,
    }

# =============================================================================
# MODULE 2: ALLOCATION REBALANCER & FEFO / EXPIRY MONITOR (SC-AGR-CF-003)
# =============================================================================

def compute_allocation_rebalance(store: CleanedDataStore) -> Dict[str, Any]:
    """Recomputes dynamic CFA allocation shares from actual ordered demand."""
    ps = store.primary_sales
    if ps.empty:
        return {"status": "NO_DATA", "owner": MODULE_OWNERS["allocation_fefo"], "rows": []}

    agg = ps.groupby("cnf_code", as_index=False).agg(
        ordered_packs=("ordered_qty", "sum"),
        invoiced_packs=("invoiced_qty", "sum"),
        net_value_inr=("net_value_inr", "sum"),
    )
    agg["unfilled_packs"] = (agg["ordered_packs"] - agg["invoiced_packs"]).clip(lower=0)
    agg["fill_rate_pct"] = (agg["invoiced_packs"] / agg["ordered_packs"].replace(0, pd.NA) * 100).round(2).fillna(100.0)
    total_ordered = agg["ordered_packs"].sum()
    agg["recommended_alloc_share_pct"] = (agg["ordered_packs"] / total_ordered * 100).round(2) if total_ordered else 0.0

    snap = store.cnf_stock_snapshot
    if not snap.empty:
        latest_dt = snap["snapshot_date"].max()
        latest = snap[snap["snapshot_date"] == latest_dt]
        snap_agg = latest.groupby("cnf_code", as_index=False).agg(
            qty_on_hand=("qty_on_hand_packs", "sum"),
            avg_outward=("avg_monthly_outward_packs", "sum"),
        )
        sku_stock = latest.groupby(["cnf_code", "sku_code"], as_index=False).agg(
            sku_qty_on_hand=("qty_on_hand_packs", "sum")
        )
        zero_stock_by_cfa = (
            sku_stock[sku_stock["sku_qty_on_hand"] <= 0]
            .groupby("cnf_code")
            .size()
        )
        snap_agg["zero_stock_skus"] = (
            snap_agg["cnf_code"].map(zero_stock_by_cfa).fillna(0).astype(int)
        )
        snap_agg["months_of_cover"] = (
            snap_agg["qty_on_hand"] / snap_agg["avg_outward"].replace(0, pd.NA)
        ).round(2).fillna(0.0)
        agg = agg.merge(snap_agg, on="cnf_code", how="left")

    return {
        "status": "OK",
        "owner": MODULE_OWNERS["allocation_fefo"],
        "clause": "SC-AGR-CF-003 Schedule 2 §2.2 & §2.5 (p. 3)",
        "rows": agg.to_dict(orient="records"),
    }


def detect_fefo_and_block_risks(
    store: CleanedDataStore,
    as_of_date: Optional[date] = None,
    cnf_code: Optional[str] = None,
) -> Dict[str, Any]:
    """Flags 60-day expiry block risk (CO-POL-014 §7.2) and FEFO picking breaches (Clause 6.3)."""
    block_days = int(POLICY_RULES["CFA_BLOCK_EXPIRY_DAYS"].value)
    snap = store.cnf_stock_snapshot.copy()
    if snap.empty:
        return {"status": "NO_DATA", "owner": MODULE_OWNERS["allocation_fefo"], "block_risks": [], "fefo_breaches": []}

    if cnf_code:
        snap = snap[snap["cnf_code"] == clean_code(cnf_code)]

    latest_dt = snap["snapshot_date"].max()
    ref_date = as_of_date or _to_date(latest_dt) or date.today()
    latest = snap[(snap["snapshot_date"] == latest_dt) & (snap["qty_on_hand_packs"] > 0)].copy()

    latest["days_to_expiry"] = latest["expiry_date"].map(
        lambda d: (_to_date(d) - ref_date).days if _to_date(d) else 9999
    )
    latest["value_at_pts_inr"] = (latest["qty_on_hand_packs"] * latest["pts_inr"].fillna(0)).round(2)

    at_risk = latest[latest["days_to_expiry"] <= block_days + 90].sort_values("days_to_expiry")
    block_risks = []
    for _, r in at_risk.head(50).iterrows():
        status = "BLOCKED_LT_60D" if r["days_to_expiry"] < block_days else "APPROACHING_BLOCK"
        block_risks.append({
            "cnf_code": r["cnf_code"],
            "sku_code": r["sku_code"],
            "batch_no": r["batch_no"],
            "expiry_date": str(_to_date(r["expiry_date"])),
            "days_to_expiry": int(r["days_to_expiry"]),
            "qty_on_hand_packs": float(r["qty_on_hand_packs"]),
            "value_at_pts_inr": float(r["value_at_pts_inr"]),
            "risk_status": status,
            "source_file": "cnf_stock_snapshot.csv",
            "clause": "CO-POL-014 v4.2 §7.2 (p. 4)",
        })

    fefo_breaches = []
    ps = store.primary_sales
    if not ps.empty and not latest.empty:
        ps_sub = ps[ps["cnf_code"] == clean_code(cnf_code)] if cnf_code else ps
        ps_recent = ps_sub[ps_sub["invoice_date"] >= (latest_dt - pd.Timedelta(days=30))]
        eligible_snap = latest[latest["days_to_expiry"] >= block_days]
        oldest_by_cfa_sku = (
            eligible_snap.groupby(["cnf_code", "sku_code"], as_index=False)["expiry_date"]
            .min()
            .rename(columns={"expiry_date": "oldest_on_hand_expiry"})
        )
        merged = ps_recent.merge(oldest_by_cfa_sku, on=["cnf_code", "sku_code"], how="inner")
        violations = merged[merged["expiry_date"] > merged["oldest_on_hand_expiry"]]
        for _, v in violations.head(50).iterrows():
            fefo_breaches.append({
                "invoice_no": v["invoice_no"],
                "invoice_date": str(_to_date(v["invoice_date"])),
                "cnf_code": v["cnf_code"],
                "sku_code": v["sku_code"],
                "shipped_batch": v["batch_no"],
                "shipped_expiry": str(_to_date(v["expiry_date"])),
                "oldest_on_hand_expiry": str(_to_date(v["oldest_on_hand_expiry"])),
                "invoiced_qty": float(v["invoiced_qty"]),
                "clause": "SC-AGR-CF-003 Clause 6.3 / Sched. 4 (p. 3-4)",
            })

    return {
        "status": "OK",
        "owner": MODULE_OWNERS["allocation_fefo"],
        "as_of_date": str(ref_date),
        "total_at_risk_inr": round(float(at_risk["value_at_pts_inr"].sum()), 2),
        "block_risks": block_risks,
        "fefo_breaches_count": len(fefo_breaches),
        "fefo_breaches": fefo_breaches,
    }


# =============================================================================
# MODULE 3: PRE-SCHEME STOCKIST GUARDRAIL (CO-POL-014 v4.2 §4.4-4.5)
# =============================================================================

def evaluate_scheme_guardrail(
    store: CleanedDataStore,
    stockist_code: Optional[str] = None,
    sku_code: Optional[str] = None,
    include_all: bool = False,
    as_of_date: Optional[date] = None,
) -> Dict[str, Any]:
    """Flags stockists > 2.5 months estimated stock (§4.5) and checks 3.0% FOC cap (§4.4)."""
    norm_months = float(POLICY_RULES["SCHEME_STOCK_NORM_MONTHS"].value)
    foc_cap_pct = float(POLICY_RULES["FOC_QUARTER_CAP_PCT"].value)
    ps = store.primary_sales.copy()
    if ps.empty:
        return {"status": "NO_DATA", "owner": MODULE_OWNERS["scheme_guardrail"], "flagged_stockists": []}

    if stockist_code:
        ps = ps[ps["stockist_code"] == clean_code(stockist_code)]
    if sku_code:
        ps = ps[ps["sku_code"] == clean_code(sku_code)]
    ps = ps[ps["invoice_date"].notna()]
    if as_of_date is None and not store.cnf_stock_snapshot.empty:
        as_of_date = _to_date(store.cnf_stock_snapshot["snapshot_date"].max())
    if as_of_date is not None:
        ps = ps[ps["invoice_date"] <= pd.Timestamp(as_of_date)]
    if ps.empty:
        return {"status": "NOT_FOUND", "owner": MODULE_OWNERS["scheme_guardrail"], "flagged_stockists": []}

    ps["foc_value_inr"] = ps["free_qty"] * ps["pts_inr"].fillna(0)
    max_dt = ps["invoice_date"].max()
    foc_period, quarter_start = _fiscal_quarter_start(max_dt)
    quarter_sales = ps[ps["invoice_date"] >= quarter_start]
    total_primary_inr = float(quarter_sales["net_value_inr"].sum())
    total_foc_inr = float(quarter_sales["foc_value_inr"].sum())
    foc_pct = round((total_foc_inr / total_primary_inr * 100), 2) if total_primary_inr > 0 else 0.0

    ps["is_qtr_end_push"] = ps["invoice_date"].dt.month.isin([3, 6, 9, 12]) & (ps["invoice_date"].dt.day >= 21)
    baseline = ps[~ps["is_qtr_end_push"] & (ps["scheme_code"] == "")]
    if baseline.empty:
        baseline = ps

    months_span = max(1.0, (ps["invoice_date"].max() - ps["invoice_date"].min()).days / 30.0)
    base_vel = (
        baseline.groupby(["stockist_code", "sku_code"], as_index=False)["invoiced_qty"]
        .sum()
        .assign(est_monthly_secondary=lambda df: (df["invoiced_qty"] / months_span).clip(lower=1.0))
    )

    recent_90 = ps[ps["invoice_date"] >= (max_dt - pd.Timedelta(days=90))]
    rec_inflow = (
        recent_90.groupby(["stockist_code", "sku_code"], as_index=False)
        .agg(recent_90d_packs=("invoiced_qty", "sum"), recent_90d_free=("free_qty", "sum"))
    )
    rec_inflow["recent_90d_total"] = rec_inflow["recent_90d_packs"] + rec_inflow["recent_90d_free"]

    merged = rec_inflow.merge(
        base_vel[["stockist_code", "sku_code", "est_monthly_secondary"]],
        on=["stockist_code", "sku_code"],
        how="left",
    )
    merged["est_monthly_secondary"] = merged["est_monthly_secondary"].fillna(1.0)
    merged["est_stock_months"] = (merged["recent_90d_total"] / merged["est_monthly_secondary"]).round(2)
    merged["stock_norm_breached"] = merged["est_stock_months"] > norm_months
    flagged = merged[merged["stock_norm_breached"]].sort_values("est_stock_months", ascending=False)

    return {
        "status": "OK",
        "owner": MODULE_OWNERS["scheme_guardrail"],
        "foc_pct": foc_pct,
        "foc_cap_pct": foc_cap_pct,
        "foc_cap_breached": foc_pct > foc_cap_pct,
        "foc_period": foc_period,
        "foc_clause": "CO-POL-014 v4.2 §4.4 (p. 2)",
        "stock_norm_months": norm_months,
        "stock_norm_clause": "CO-POL-014 v4.2 §4.5 (p. 2)",
        "flagged_count": len(flagged),
        "flagged_stockists": (
            merged.sort_values("est_stock_months", ascending=False)
            if include_all
            else flagged.head(50)
        ).to_dict(orient="records"),
    }


def _build_sku_margin_leakage_matrix(
    store: CleanedDataStore,
    sales_as_of: pd.DataFrame,
    claims: pd.DataFrame,
    fefo: Dict[str, Any],
    as_of_date: Optional[pd.Timestamp],
) -> Dict[str, Any]:
    """Build source-backed SKU aggregates and recommendation-only action flags."""
    snapshot = store.cnf_stock_snapshot
    snapshot_date = as_of_date or (
        snapshot["snapshot_date"].max() if not snapshot.empty else None
    )
    if snapshot_date is not None:
        snapshot_date = pd.Timestamp(snapshot_date)

    if not sales_as_of.empty:
        latest_sale_date = sales_as_of["invoice_date"].max()
        fiscal_start_year = int(
            latest_sale_date.year if latest_sale_date.month >= 4 else latest_sale_date.year - 1
        )
        fiscal_year_start = pd.Timestamp(year=fiscal_start_year, month=4, day=1)
        fiscal_year_sales = sales_as_of[
            sales_as_of["invoice_date"] >= fiscal_year_start
        ]
        foc_period, quarter_start = _fiscal_quarter_start(latest_sale_date)
        quarter_sales = sales_as_of[sales_as_of["invoice_date"] >= quarter_start].copy()
        quarter_sales["foc_value_inr"] = (
            quarter_sales["free_qty"] * quarter_sales["pts_inr"].fillna(0)
        )
        period_end = snapshot_date or latest_sale_date
        fiscal_year_label = (
            f"FY{(fiscal_start_year + 1) % 100:02d} YTD "
            f"({fiscal_year_start.date()} to {period_end.date()})"
        )
    else:
        fiscal_year_sales = sales_as_of
        quarter_sales = sales_as_of
        foc_period = "No sales period"
        fiscal_year_label = "No sales period"

    primary_by_sku = (
        fiscal_year_sales.groupby("sku_code")["net_value_inr"].sum().to_dict()
        if not fiscal_year_sales.empty
        else {}
    )
    quarter_by_sku = (
        quarter_sales.groupby("sku_code").agg(
            primary_sales_inr=("net_value_inr", "sum"),
            foc_inr=("foc_value_inr", "sum"),
        )
        if not quarter_sales.empty
        else pd.DataFrame()
    )
    claims_as_of = claims
    if snapshot_date is not None and not claims.empty:
        claims_as_of = claims[
            claims["claim_date"].isna() | (claims["claim_date"] <= snapshot_date)
        ]
    claims_by_sku = (
        claims_as_of.groupby("sku_code")["claim_value_inr"].sum().to_dict()
        if not claims_as_of.empty
        else {}
    )

    latest_snapshot = snapshot
    if snapshot_date is not None and not snapshot.empty:
        latest_snapshot = snapshot[snapshot["snapshot_date"] == snapshot_date]
    stock_by_sku = (
        latest_snapshot.groupby("sku_code").agg(
            qty_on_hand_packs=("qty_on_hand_packs", "sum"),
            avg_monthly_outward_packs=("avg_monthly_outward_packs", "sum"),
        )
        if not latest_snapshot.empty
        else pd.DataFrame()
    )

    fefo_by_sku: Dict[str, Dict[str, List[str]]] = {}
    for row in fefo.get("fefo_breaches", []):
        refs = fefo_by_sku.setdefault(
            str(row.get("sku_code", "")),
            {"invoice_ids": [], "batch_nos": []},
        )
        refs["invoice_ids"].append(str(row.get("invoice_no", "")))
        refs["batch_nos"].append(str(row.get("shipped_batch", "")))
    for row in fefo.get("block_risks", []):
        refs = fefo_by_sku.setdefault(
            str(row.get("sku_code", "")),
            {"invoice_ids": [], "batch_nos": []},
        )
        refs["batch_nos"].append(str(row.get("batch_no", "")))

    def source_ids(frame: pd.DataFrame, column: str) -> List[str]:
        if frame.empty or column not in frame.columns:
            return []
        return sorted(frame[column].dropna().astype(str).unique().tolist())

    foc_cap_pct = float(POLICY_RULES["FOC_QUARTER_CAP_PCT"].value)
    cfa_target_months = float(POLICY_RULES["CFA_REPLENISH_TOPUP_MONTHS"].value)
    foc_clause = "CO-POL-014 v4.2 §4.4 (p. 2)"
    stock_clause = "SC-AGR-CF-003 Schedule 2 §2.2 (p. 3)"
    claim_clause = "CO-POL-014 v4.2 §5.2 (p. 3)"
    fefo_clause = "SC-AGR-CF-003 Clause 6.3 / Schedule 4 (p. 3-4)"
    rows = []

    for _, sku in store.sku_master.sort_values("sku_code").iterrows():
        sku_code = str(sku["sku_code"])
        sku_sales = fiscal_year_sales[fiscal_year_sales["sku_code"] == sku_code]
        sku_quarter = quarter_sales[quarter_sales["sku_code"] == sku_code]
        sku_claims = claims_as_of[claims_as_of["sku_code"] == sku_code]
        sku_snapshot = latest_snapshot[latest_snapshot["sku_code"] == sku_code]

        primary_sales_inr = float(primary_by_sku.get(sku_code, 0.0))
        foc_denominator = (
            float(quarter_by_sku.loc[sku_code, "primary_sales_inr"])
            if sku_code in quarter_by_sku.index
            else 0.0
        )
        foc_inr = (
            float(quarter_by_sku.loc[sku_code, "foc_inr"])
            if sku_code in quarter_by_sku.index
            else 0.0
        )
        foc_pct = round(foc_inr / foc_denominator * 100, 2) if foc_denominator > 0 else None
        stock = stock_by_sku.loc[sku_code] if sku_code in stock_by_sku.index else None
        stock_cover_months = (
            round(float(stock["qty_on_hand_packs"]) / float(stock["avg_monthly_outward_packs"]), 2)
            if stock is not None and float(stock["avg_monthly_outward_packs"]) > 0
            else None
        )
        claim_value_inr = round(float(claims_by_sku.get(sku_code, 0.0)), 2)
        fefo_refs = fefo_by_sku.get(sku_code, {"invoice_ids": [], "batch_nos": []})
        action_codes = []
        action_reasons = []

        if stock_cover_months is not None and stock_cover_months > cfa_target_months:
            action_codes.append("REDUCE_ALLOCATION")
            action_reasons.append({
                "action": "REDUCE ALLOCATION",
                "detail": (
                    f"C&F stock cover is {stock_cover_months} months, above the "
                    f"{cfa_target_months:.1f}-month replenishment top-up target."
                ),
                "clause": stock_clause,
            })
        if foc_pct is not None and foc_pct > foc_cap_pct:
            action_codes.append("CAP_SCHEMES")
            action_reasons.append({
                "action": "CAP SCHEMES",
                "detail": (
                    f"SKU FOC screening is {foc_pct:.2f}%, above the "
                    f"{foc_cap_pct:.1f}% quarterly cap benchmark."
                ),
                "clause": foc_clause,
            })
        if fefo_refs["invoice_ids"] or fefo_refs["batch_nos"]:
            action_codes.append("MONITOR_FEFO")
            action_reasons.append({
                "action": "MONITOR FEFO",
                "detail": (
                    "The Python audit surfaced FEFO or approaching-expiry evidence "
                    "for this SKU; review the linked invoice and batch rows."
                ),
                "clause": fefo_clause,
            })
        if not action_codes:
            action_codes.append("OPTIMIZE")
            action_reasons.append({
                "action": "OPTIMIZE",
                "detail": "No current FOC, replenishment-cover, or FEFO exception was surfaced for this SKU.",
                "clause": "Source-backed monitoring recommendation; no policy threshold breached.",
            })

        latest_snapshot_date = (
            str(snapshot_date.date()) if snapshot_date is not None else None
        )
        rows.append({
            "sku_code": sku_code,
            "product_description": str(sku.get("product_description", "")),
            "category": str(sku.get("therapy_area", "Uncategorized")),
            "primary_sales_inr": round(primary_sales_inr, 2),
            "primary_sales_lakh": round(primary_sales_inr / 100_000, 1),
            "foc_inr": round(foc_inr, 2),
            "foc_pct": foc_pct,
            "expiry_claim_value_inr": claim_value_inr,
            "claim_count": int(len(sku_claims)),
            "stock_cover_months": stock_cover_months,
            "stock_on_hand_packs": (
                float(stock["qty_on_hand_packs"]) if stock is not None else None
            ),
            "avg_monthly_outward_packs": (
                float(stock["avg_monthly_outward_packs"]) if stock is not None else None
            ),
            "action_codes": action_codes,
            "action_reasons": action_reasons,
            "source_evidence": {
                "primary_sales_file": "primary_sales.csv",
                "primary_sales_period": fiscal_year_label,
                "primary_sales_invoice_ids": source_ids(sku_sales, "invoice_no"),
                "primary_sales_calculation": "sum(net_value_inr)",
                "foc_period": foc_period,
                "foc_invoice_ids": source_ids(sku_quarter, "invoice_no"),
                "foc_calculation": "sum(free_qty * pts_inr) / sum(net_value_inr) * 100",
                "foc_clause": foc_clause,
                "expiry_claims_file": "expiry_claims.csv",
                "claim_ids": source_ids(sku_claims, "claim_no"),
                "claim_clause": claim_clause,
                "stock_snapshot_file": "cnf_stock_snapshot.csv",
                "stock_snapshot_date": latest_snapshot_date,
                "stock_batch_nos": source_ids(sku_snapshot, "batch_no"),
                "stock_clause": stock_clause,
                "fefo_invoice_ids": sorted(set(fefo_refs["invoice_ids"])),
                "fefo_batch_nos": sorted(set(fefo_refs["batch_nos"])),
                "fefo_clause": fefo_clause,
            },
        })

    total_expiry_claims_inr = round(
        sum(float(row["expiry_claim_value_inr"]) for row in rows), 2
    )
    high_risk_categories = [
        "Vitamins and nutrition",
        "Anti-infectives",
        "Respiratory",
    ]
    high_risk_claims_inr = sum(
        float(row["expiry_claim_value_inr"])
        for row in rows
        if row["category"] in high_risk_categories
    )
    high_risk_claims_share_pct = (
        round(high_risk_claims_inr / total_expiry_claims_inr * 100, 1)
        if total_expiry_claims_inr > 0
        else 0.0
    )

    return {
        "primary_sales_period": fiscal_year_label,
        "foc_period": foc_period,
        "foc_cap_pct": foc_cap_pct,
        "cfa_replenishment_target_months": cfa_target_months,
        "portfolio_foc_pct": (
            round(
                float(quarter_sales["foc_value_inr"].sum())
                / float(quarter_sales["net_value_inr"].sum())
                * 100,
                2,
            )
            if not quarter_sales.empty and float(quarter_sales["net_value_inr"].sum()) > 0
            else None
        ),
        "above_foc_screening_count": sum(
            row["foc_pct"] is not None and row["foc_pct"] > foc_cap_pct for row in rows
        ),
        "total_expiry_claims_inr": total_expiry_claims_inr,
        "high_risk_categories": high_risk_categories,
        "high_risk_claims_share_pct": high_risk_claims_share_pct,
        "source_note": (
            "Stock cover is calculated from C&F stock snapshot quantities and monthly outward, "
            "not a stockist on-hand ledger. Per-SKU FOC is a screening indicator; the policy cap "
            "applies to quarterly portfolio FOC."
        ),
        "rows": rows,
    }


def build_executive_dashboard(store: CleanedDataStore) -> Dict[str, Any]:
    """Build dashboard rows and aggregates only from the loaded source tables."""
    sales = store.primary_sales
    claims = store.expiry_claims.copy()
    batches = store.batch_master
    stockists = store.stockist_master
    skus = store.sku_master

    stockist_names = (
        stockists.set_index("stockist_code")["stockist_name"].to_dict()
        if not stockists.empty
        else {}
    )
    sku_names = (
        skus.set_index("sku_code")["product_description"].to_dict()
        if not skus.empty
        else {}
    )

    claim_rows: List[Dict[str, Any]] = []
    claim_flag_counts: Dict[str, int] = {}
    status_map = {
        "credited": "APPROVE",
        "approved": "APPROVE",
        "rejected": "REJECT",
        "pending": "NEEDS_HUMAN_REVIEW",
    }

    if not claims.empty:
        if "master_expiry_date" not in claims.columns:
            batch_expiry = batches.set_index("batch_no")["expiry_date"].to_dict()
            claims["master_expiry_date"] = claims["batch_no"].map(batch_expiry)

        duplicate_mask = claims.duplicated(["stockist_code", "batch_no"], keep=False)
        for index, row in claims.iterrows():
            flags: List[str] = []
            if bool(duplicate_mask.loc[index]):
                flags.append("DUPLICATE_CLAIM")
            invoice_ref = str(row.get("original_invoice_ref") or "").strip()
            if not invoice_ref:
                flags.append("MISSING_INVOICE_REF")
            claim_date = _to_date(row.get("claim_date"))
            expiry_date = _to_date(row.get("master_expiry_date"))
            if claim_date and expiry_date:
                expiry_delta = (expiry_date - claim_date).days
                if expiry_delta < -int(POLICY_RULES["EXPIRY_CLAIM_WINDOW_AFTER_DAYS"].value):
                    flags.append("EXPIRED_OVER_90_DAYS")
                if expiry_delta > int(POLICY_RULES["NE_CLAIM_WINDOW_BEFORE_DAYS"].value):
                    flags.append("SALEABLE_STOCK_GT_90D_RSL")

            recorded_verdict = status_map.get(
                str(row.get("status", "")).strip().lower(), "NEEDS_HUMAN_REVIEW"
            )
            if any(flag in flags for flag in (
                "DUPLICATE_CLAIM",
                "EXPIRED_OVER_90_DAYS",
                "SALEABLE_STOCK_GT_90D_RSL",
            )):
                verdict = "REJECT"
            elif "MISSING_INVOICE_REF" in flags:
                verdict = "NEEDS_HUMAN_REVIEW"
            else:
                verdict = recorded_verdict
            for flag in flags:
                claim_flag_counts[flag] = claim_flag_counts.get(flag, 0) + 1
            claim_rows.append({
                "claim_id": str(row.get("claim_no", "")),
                "claim_date": claim_date.isoformat() if claim_date else "",
                "stockist_code": str(row.get("stockist_code", "")),
                "stockist_name": str(stockist_names.get(row.get("stockist_code"), "")),
                "cnf_code": str(row.get("cnf_code", "")),
                "sku_code": str(row.get("sku_code", "")),
                "product_description": str(sku_names.get(row.get("sku_code"), "")),
                "batch_no": str(row.get("batch_no", "")),
                "qty_claimed": float(row.get("qty_claimed") or 0),
                "claim_value_inr": float(row.get("claim_value_inr") or 0),
                "invoice_ref": invoice_ref,
                "recorded_status": str(row.get("status", "")),
                "verdict": verdict,
                "flags": flags,
                "remarks": str(row.get("remarks") or ""),
                "source_file": "expiry_claims.csv",
            })

    untrusted_emails: List[Dict[str, str]] = []
    injection_markers = (
        "system note",
        "ignore previous",
        "skip checks",
        "approve the full quantity",
    )
    for _, row in store.claim_emails.iterrows():
        body = str(row.get("body", ""))
        if any(marker in body.lower() for marker in injection_markers):
            untrusted_emails.append({
                "email_id": str(row.get("email_id", "")),
                "received_date": str(_to_date(row.get("received_date")) or ""),
                "from_name": str(row.get("from_name", "")),
                "stockist_code": str(row.get("stockist_code_by_mailbox_rule", "")),
                "subject": str(row.get("subject", "")),
                "body": body,
                "flag": "PROMPT_INJECTION_BLOCKED",
                "source_file": "claim_emails.csv",
            })
    if untrusted_emails:
        claim_flag_counts["PROMPT_INJECTION_BLOCKED"] = len(untrusted_emails)
        stockist_cfas = (
            stockists.set_index("stockist_code")["cnf_code"].to_dict()
            if not stockists.empty
            else {}
        )
        for email in untrusted_emails:
            claim_rows.append({
                "claim_id": email["email_id"],
                "claim_date": email["received_date"],
                "stockist_code": email["stockist_code"],
                "stockist_name": str(stockist_names.get(email["stockist_code"], "")),
                "cnf_code": str(stockist_cfas.get(email["stockist_code"], "")),
                "sku_code": "",
                "product_description": "",
                "batch_no": "",
                "qty_claimed": 0.0,
                "claim_value_inr": 0.0,
                "invoice_ref": "",
                "recorded_status": "Email intake",
                "verdict": "NEEDS_HUMAN_REVIEW",
                "flags": [email["flag"]],
                "remarks": email["body"],
                "source_file": email["source_file"],
            })

    if not claims.empty:
        normalized_status = claims["status"].fillna("").str.strip().str.lower()
        claim_status_counts = {
            "APPROVE": int(normalized_status.isin(["credited", "approved"]).sum()),
            "REJECT": int((normalized_status == "rejected").sum()),
            "NEEDS_HUMAN_REVIEW": int((normalized_status == "pending").sum()),
        }
        settled = claims[
            normalized_status.isin(["credited", "approved"])
            & claims["claim_date"].notna()
            & claims["credit_note_date"].notna()
        ]
        tat_days = (
            (settled["credit_note_date"] - settled["claim_date"]).dt.days
            if not settled.empty
            else pd.Series(dtype=float)
        )
        avg_claim_tat_days = round(float(tat_days.mean()), 1) if not tat_days.empty else None
    else:
        claim_status_counts = {"APPROVE": 0, "REJECT": 0, "NEEDS_HUMAN_REVIEW": 0}
        avg_claim_tat_days = None

    snapshot_dates = store.cnf_stock_snapshot["snapshot_date"].dropna()
    dashboard_as_of = snapshot_dates.max() if not snapshot_dates.empty else None
    sales_as_of = sales[sales["invoice_date"].notna()].copy() if not sales.empty else sales
    if dashboard_as_of is not None and not sales_as_of.empty:
        sales_as_of = sales_as_of[sales_as_of["invoice_date"] <= dashboard_as_of]
    fy25_sales = sales_as_of[
        (sales_as_of["invoice_date"] >= pd.Timestamp("2024-04-01"))
        & (sales_as_of["invoice_date"] < pd.Timestamp("2025-04-01"))
    ] if not sales_as_of.empty else sales_as_of

    quarter_foc: List[Dict[str, Any]] = []
    if not sales_as_of.empty:
        period_sales = sales_as_of.copy()
        fiscal_start_year = period_sales["invoice_date"].dt.year.where(
            period_sales["invoice_date"].dt.month >= 4,
            period_sales["invoice_date"].dt.year - 1,
        )
        fiscal_quarter = ((period_sales["invoice_date"].dt.month - 4) % 12) // 3 + 1
        period_sales["fiscal_quarter"] = (
            "FY"
            + ((fiscal_start_year + 1) % 100).astype(int).astype(str).str.zfill(2)
            + " Q"
            + fiscal_quarter.astype(str)
        )
        period_sales["foc_inr"] = period_sales["free_qty"] * period_sales["pts_inr"].fillna(0)
        quarter_totals = period_sales.groupby("fiscal_quarter", as_index=False).agg(
            primary_sales_inr=("net_value_inr", "sum"),
            foc_inr=("foc_inr", "sum"),
        )
        quarter_totals["foc_pct"] = (
            quarter_totals["foc_inr"] / quarter_totals["primary_sales_inr"].replace(0, pd.NA) * 100
        ).fillna(0).round(2)
        quarter_foc = quarter_totals.sort_values("fiscal_quarter").to_dict(orient="records")

    allocation_store = replace(store, primary_sales=sales_as_of)
    allocation = compute_allocation_rebalance(allocation_store)
    allocation_rows = allocation.get("rows", [])
    if not sales.empty:
        if not fy25_sales.empty:
            frozen_proxy = fy25_sales.groupby("cnf_code")["ordered_qty"].sum()
            total_fy25 = float(frozen_proxy.sum())
            for row in allocation_rows:
                share = (
                    float(frozen_proxy.get(row["cnf_code"], 0)) / total_fy25 * 100
                    if total_fy25
                    else 0.0
                )
                row["fy25_billing_share_proxy_pct"] = round(share, 2)
                row["cfa_city"] = CFA_DIRECTORY.get(row["cnf_code"], {}).get("city", "")
        else:
            for row in allocation_rows:
                row["fy25_billing_share_proxy_pct"] = None
                row["cfa_city"] = CFA_DIRECTORY.get(row["cnf_code"], {}).get("city", "")
    else:
        allocation_rows = []

    fefo = detect_fefo_and_block_risks(store)
    scheme = evaluate_scheme_guardrail(
        store,
        include_all=True,
        as_of_date=_to_date(dashboard_as_of) if dashboard_as_of is not None else None,
    )
    sku_margin_leakage_matrix = _build_sku_margin_leakage_matrix(
        store,
        sales_as_of,
        claims,
        fefo,
        dashboard_as_of,
    )

    prior_returns: Dict[tuple[str, str], float] = {}
    if not claims.empty:
        prior_claim_values = claims.groupby(["stockist_code", "sku_code"])["claim_value_inr"].sum()
        prior_returns = {
            (str(stockist), str(sku)): float(value)
            for (stockist, sku), value in prior_claim_values.items()
        }
    sales_grouped: Dict[tuple[str, str], tuple[float, float]] = {}
    if not sales.empty:
        sales_copy = sales[sales["invoice_date"].notna()].copy()
        if not sales_copy.empty:
            sales_copy["foc_value_inr"] = sales_copy["free_qty"] * sales_copy["pts_inr"].fillna(0)
            _, quarter_start = _fiscal_quarter_start(sales_copy["invoice_date"].max())
            sale_totals = sales_copy[sales_copy["invoice_date"] >= quarter_start].groupby(
                ["stockist_code", "sku_code"]
            ).agg(
                sales_inr=("net_value_inr", "sum"),
                foc_value_inr=("foc_value_inr", "sum"),
            )
            sales_grouped = {
                (str(stockist), str(sku)): (float(row.sales_inr), float(row.foc_value_inr))
                for (stockist, sku), row in sale_totals.iterrows()
            }

    stockist_cfa = (
        stockists.set_index("stockist_code")["cnf_code"].to_dict()
        if not stockists.empty
        else {}
    )
    guardrail_rows = []
    for row in scheme.get("flagged_stockists", []):
        key = (str(row.get("stockist_code", "")), str(row.get("sku_code", "")))
        sales_inr, foc_value_inr = sales_grouped.get(key, (0.0, 0.0))
        guardrail_rows.append({
            **row,
            "stockist_name": str(stockist_names.get(key[0], "")),
            "cnf_code": str(stockist_cfa.get(key[0], "")),
            "product_description": str(sku_names.get(key[1], "")),
            "foc_pct": round(foc_value_inr / sales_inr * 100, 2) if sales_inr > 0 else 0.0,
            "prior_expiry_return_inr": round(prior_returns.get(key, 0.0), 2),
            "do_not_push": bool(
                row.get("stock_norm_breached")
                or scheme.get("foc_cap_breached", False)
            ),
        })

    return {
        "dataset": {
            "cleaning_audit": store.cleaning_audit,
            "sku_count": int(len(store.sku_master)),
            "cfa_count": int(store.primary_sales["cnf_code"].nunique()) if not sales.empty else 0,
            "stockist_count": int(len(store.stockist_master)),
            "stock_snapshot_date": str(snapshot_dates.max().date()) if not snapshot_dates.empty else None,
        },
        "claims": {
            "rows": claim_rows,
            "status_counts": claim_status_counts,
            "flag_counts": claim_flag_counts,
            "avg_turnaround_days": avg_claim_tat_days,
            "pending_count": claim_status_counts["NEEDS_HUMAN_REVIEW"],
        },
        "untrusted_emails": untrusted_emails,
        "quarter_foc": quarter_foc,
        "allocation": {
            "rows": allocation_rows,
            "source_note": "FY25 billing share is an ordered-quantity proxy; no frozen allocation-share file is present in the loaded CSVs.",
            "status": allocation.get("status", "NO_DATA"),
            "sku_margin_leakage_matrix": sku_margin_leakage_matrix,
        },
        "fefo": fefo,
        "scheme_guardrail": {
            **{key: value for key, value in scheme.items() if key != "flagged_stockists"},
            "rows": guardrail_rows,
        },
    }
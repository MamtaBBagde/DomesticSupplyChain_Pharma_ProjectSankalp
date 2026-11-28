from datetime import datetime
from functools import lru_cache
from pathlib import Path
import numpy as np
import pandas as pd
from langchain_core.tools import tool

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

POLICY_RULES = {
    "CLAIM_WINDOW_DAYS": {
        "value": 90,
        "clause": "CO-POL-014 v4.2 §5.2 (p. 3)",
        "owner": "Neha Bansal (Controller, Commercial Finance)",
    },
    "MIN_RSL_PCT": {
        "value": 60.0,
        "clause": "CO-POL-014 v4.2 §7.1 (p. 4)",
        "owner": "Kavita Rao (Head, Supply Chain) & Subhajit Banerjee (RDM East)",
    },
    "CFA_BLOCK_DAYS": {
        "value": 60,
        "clause": "SC-AGR-CF-003 Sch. 2 §2.3(4), §6.3 & CO-POL-014 §7.2 (p. 4)",
        "owner": "Kavita Rao (Head, Supply Chain) & Subhajit Banerjee (RDM East)",
    },
    "SCHEME_FOC_CAP_PCT": {
        "value": 3.0,
        "clause": "CO-POL-014 v4.2 §4.4 (p. 2)",
        "owner": "Arjun Sethi (NSM, Primary Care) & Rohan Mehta (CFO)",
    },
    "STOCKIST_NORM_MONTHS": {
        "value": 2.5,
        "clause": "CO-POL-014 v4.2 §4.5 (pp. 2-3)",
        "owner": "Arjun Sethi (NSM, Primary Care) & RSMs",
    },
}


@lru_cache(maxsize=1)
def load_tables() -> dict[str, pd.DataFrame]:
    files = {
        "sku_master": "sku_master.csv",
        "batch_master": "batch_master.csv",
        "stockist_master": "stockist_master.csv",
        "primary_sales": "primary_sales.csv",
        "cnf_stock": "cnf_stock_snapshot.csv",
        "expiry_claims": "expiry_claims.csv",
        "claim_emails": "claim_emails.csv",
    }
    tables: dict[str, pd.DataFrame] = {}
    for key, fname in files.items():
        path = DATA_DIR / fname
        if path.exists():
            df = pd.read_csv(path, dtype=str).fillna("")
            df.columns = [c.strip() for c in df.columns]
            for col in df.columns:
                df[col] = df[col].str.strip()
            tables[key] = df
        else:
            tables[key] = pd.DataFrame()
    return tables


def _parse_date(date_str: str) -> datetime | None:
    if not date_str:
        return None
    dt = pd.to_datetime(date_str, dayfirst=True, errors="coerce")
    return None if pd.isna(dt) else dt.to_pydatetime()


def _get_sku_pts(sku_code: str) -> float:
    df = load_tables()["sku_master"]
    if df.empty or not sku_code:
        return 0.0
    m = df[df["sku_code"].str.upper() == sku_code.strip().upper()]
    if m.empty:
        return 0.0
    val = pd.to_numeric(m.iloc[0].get("pts_inr", 0), errors="coerce")
    return float(0.0 if np.isnan(val) else val)


def _get_batch_row(batch_no: str) -> dict | None:
    df = load_tables()["batch_master"]
    if df.empty or not batch_no:
        return None
    m = df[df["batch_no"].str.upper() == batch_no.strip().upper()]
    return m.iloc[0].to_dict() if not m.empty else None


@tool
def lookup_claim_email(email_id: str) -> dict:
    """Fetch a raw stockist claim email from claim_emails.csv by email_id (e.g., 'EML-013')."""
    df = load_tables()["claim_emails"]
    if df.empty or "email_id" not in df.columns:
        return {"found": False, "source_file": "claim_emails.csv", "email_id": email_id}
    m = df[df["email_id"].str.upper() == email_id.strip().upper()]
    if m.empty:
        return {"found": False, "source_file": "claim_emails.csv", "email_id": email_id}
    return {"found": True, "source_file": "claim_emails.csv", "record": m.iloc[0].to_dict()}


@tool
def verify_claim_against_erp(
    stockist_code: str,
    batch_no: str,
    qty_claimed: int,
    claim_date: str = "",
    invoice_no: str = "",
) -> dict:
    """
    Verify an expiry/return claim against stockist_master.csv, expiry_claims.csv,
    batch_master.csv, and primary_sales.csv under CO-POL-014 v4.2 §5.1-5.6.
    """
    evidence: list[dict] = []
    tables = load_tables()

    if not stockist_code or not batch_no:
        return {
            "decision": "NEEDS_A_PERSON",
            "rule_applied": "CO-POL-014 v4.2 §5.3(1) (Missing stockist or batch)",
            "owner": "Neha Bansal (Controller, Commercial Finance)",
            "exposure_inr": 0.0,
            "evidence": [{
                "source_file": "claim_emails.csv / input",
                "row_ref": stockist_code or "UNMAPPED",
                "values": f"stockist='{stockist_code}', batch='{batch_no}'",
                "clause": "CO-POL-014 v4.2 §5.3(1)",
            }],
        }

    # 1. Verify stockist exists in stockist_master.csv
    stk_df = tables["stockist_master"]
    if not stk_df.empty:
        stk_m = stk_df[stk_df["stockist_code"].str.upper() == stockist_code.strip().upper()]
        if stk_m.empty:
            return {
                "decision": "NEEDS_A_PERSON",
                "rule_applied": "CO-POL-014 v4.2 §8.3 (Unmapped stockist / sender)",
                "owner": "Neha Bansal (Controller, Commercial Finance)",
                "exposure_inr": 0.0,
                "evidence": [{
                    "source_file": "stockist_master.csv",
                    "row_ref": stockist_code,
                    "values": "Stockist code not found in active master",
                    "clause": "CO-POL-014 v4.2 §8.3",
                }],
            }

    # 2. Check duplicate settled claims in expiry_claims.csv
    claims_df = tables["expiry_claims"]
    if not claims_df.empty:
        dup_mask = (claims_df["stockist_code"].str.upper() == stockist_code.strip().upper()) & (
            claims_df["batch_no"].str.upper() == batch_no.strip().upper()
        )
        prior = claims_df[dup_mask].to_dict(orient="records")
        settled = [
            c for c in prior if c.get("status", "").lower() in {"credited", "approved", "settled"}
        ]
        if settled:
            c0 = settled[0]
            pts = _get_sku_pts(c0.get("sku_code", ""))
            exposure = round(qty_claimed * pts, 2)
            evidence.append({
                "source_file": "expiry_claims.csv",
                "row_ref": c0.get("claim_no", "N/A"),
                "values": f"Status: {c0.get('status')} | Qty: {c0.get('qty_claimed')} | CN: {c0.get('credit_note_no')} | Est INR: ₹{exposure:,.2f}",
                "clause": "CO-POL-014 v4.2 §5.3 & §5.6 (p. 3)",
            })
            return {
                "decision": "REJECT",
                "rule_applied": "CO-POL-014 v4.2 §5.3 & §5.6 (Duplicate claim)",
                "owner": "Neha Bansal (Controller, Commercial Finance)",
                "exposure_inr": exposure,
                "evidence": evidence,
            }

    # 3. Check batch_master.csv & 90-day post-expiry window
    b_row = _get_batch_row(batch_no)
    if not b_row:
        return {
            "decision": "NEEDS_A_PERSON",
            "rule_applied": "CO-POL-014 v4.2 §5.3 (Batch not found in active master)",
            "owner": "Neha Bansal (Controller, Commercial Finance)",
            "exposure_inr": 0.0,
            "evidence": [{
                "source_file": "batch_master.csv",
                "row_ref": batch_no,
                "values": "Batch not found in batch_master.csv",
                "clause": "CO-POL-014 v4.2 §5.3",
            }],
        }

    pts = _get_sku_pts(b_row.get("sku_code", ""))
    exposure = round(qty_claimed * pts, 2)
    evidence.append({
        "source_file": "batch_master.csv",
        "row_ref": b_row["batch_no"],
        "values": f"SKU: {b_row['sku_code']} | Mfg: {b_row['mfg_date']} | Exp: {b_row['expiry_date']} | PTS: ₹{pts}",
        "clause": "CO-POL-014 v4.2 §5.2",
    })

    if claim_date:
        c_dt = _parse_date(claim_date)
        e_dt = _parse_date(b_row["expiry_date"])
        if c_dt and e_dt:
            days_elapsed = int((c_dt - e_dt).days)
            if days_elapsed < 0:
                evidence.append({
                    "source_file": "batch_master.csv + claim_date",
                    "row_ref": b_row["batch_no"],
                    "values": f"Saleable stock ({abs(days_elapsed)} days before expiry) | Exposure: ₹{exposure:,.2f}",
                    "clause": "CO-POL-014 v4.2 §5.1",
                })
                return {
                    "decision": "REJECT",
                    "rule_applied": "CO-POL-014 v4.2 §5.1 (No saleable returns)",
                    "owner": "Neha Bansal (Controller, Commercial Finance)",
                    "exposure_inr": exposure,
                    "evidence": evidence,
                }
            limit = POLICY_RULES["CLAIM_WINDOW_DAYS"]["value"]
            if days_elapsed > limit:
                evidence.append({
                    "source_file": "batch_master.csv + claim_date",
                    "row_ref": b_row["batch_no"],
                    "values": f"{days_elapsed} days post-expiry (> {limit}d limit) | Exposure: ₹{exposure:,.2f}",
                    "clause": POLICY_RULES["CLAIM_WINDOW_DAYS"]["clause"],
                })
                return {
                    "decision": "REJECT",
                    "rule_applied": POLICY_RULES["CLAIM_WINDOW_DAYS"]["clause"],
                    "owner": POLICY_RULES["CLAIM_WINDOW_DAYS"]["owner"],
                    "exposure_inr": exposure,
                    "evidence": evidence,
                }

    # 4. Missing invoice -> Section 5.4 Area Manager ledger verification
    if not invoice_no:
        return {
            "decision": "NEEDS_A_PERSON",
            "rule_applied": "CO-POL-014 v4.2 §5.4 (No invoice reference - ledger audit)",
            "owner": "Area Manager & Neha Bansal (Controller, Commercial Finance)",
            "exposure_inr": exposure,
            "evidence": evidence,
        }

    # 5. Check primary_sales.csv invoice & supplied quantity cap
    sales_df = tables["primary_sales"]
    if sales_df.empty:
        return {
            "decision": "NEEDS_A_PERSON",
            "rule_applied": "CO-POL-014 v4.2 §5.3(2)",
            "owner": "Neha Bansal (Controller, Commercial Finance)",
            "exposure_inr": exposure,
            "evidence": evidence,
        }

    s_mask = (
        (sales_df["stockist_code"].str.upper() == stockist_code.strip().upper())
        & (sales_df["batch_no"].str.upper() == batch_no.strip().upper())
        & (sales_df["invoice_no"].str.upper() == invoice_no.strip().upper())
    )
    sales_rows = sales_df[s_mask].to_dict(orient="records")
    if not sales_rows:
        return {
            "decision": "NEEDS_A_PERSON",
            "rule_applied": "CO-POL-014 v4.2 §5.3(2) & §5.4 (Invoice not matched)",
            "owner": "Area Manager & Neha Bansal",
            "exposure_inr": exposure,
            "evidence": evidence,
        }

    inv_arr = np.array([float(r.get("invoiced_qty") or 0) for r in sales_rows], dtype=float)
    free_arr = np.array([float(r.get("free_qty") or 0) for r in sales_rows], dtype=float)
    supplied = int(np.sum(inv_arr + free_arr))

    for s in sales_rows:
        evidence.append({
            "source_file": "primary_sales.csv",
            "row_ref": f"{s.get('invoice_no')} ({s.get('invoice_date')})",
            "values": f"Invoiced: {s.get('invoiced_qty')} | Free: {s.get('free_qty')} | Net: ₹{s.get('net_value_inr')}",
            "clause": "CO-POL-014 v4.2 §5.5 (p. 3)",
        })

    if qty_claimed <= 0 or qty_claimed > supplied:
        return {
            "decision": "REJECT",
            "rule_applied": "CO-POL-014 v4.2 §5.5 (Claimed qty exceeds supplied packs)",
            "owner": "Neha Bansal (Controller, Commercial Finance)",
            "exposure_inr": exposure,
            "evidence": evidence,
        }

    return {
        "decision": "APPROVE",
        "rule_applied": "CO-POL-014 v4.2 §5.2-5.5 (All checks passed)",
        "owner": "Neha Bansal (Controller, Commercial Finance)",
        "exposure_inr": exposure,
        "evidence": evidence,
    }


@tool
def check_dispatch_shelf_life(batch_no: str, dispatch_date: str) -> dict:
    """Check whether a batch dispatched on dispatch_date met the >=60% Remaining Shelf Life rule (CO-POL-014 v4.2 §7.1)."""
    b_row = _get_batch_row(batch_no)
    rule = POLICY_RULES["MIN_RSL_PCT"]
    if not b_row:
        return {
            "decision": "NEEDS_A_PERSON",
            "rule_applied": rule["clause"],
            "owner": rule["owner"],
            "exposure_inr": 0.0,
            "evidence": [{"source_file": "batch_master.csv", "row_ref": batch_no, "values": "Not found", "clause": rule["clause"]}],
        }
    m_dt = _parse_date(b_row["mfg_date"])
    e_dt = _parse_date(b_row["expiry_date"])
    d_dt = _parse_date(dispatch_date)
    rsl_pct = 0.0
    if m_dt and e_dt and d_dt and (e_dt - m_dt).days > 0:
        raw = ((e_dt - d_dt).days / (e_dt - m_dt).days) * 100.0
        rsl_pct = float(np.round(np.clip(raw, 0.0, 100.0), 1))
    passed = bool(rsl_pct >= rule["value"])
    return {
        "decision": "APPROVE" if passed else "REJECT",
        "rule_applied": rule["clause"],
        "owner": rule["owner"],
        "exposure_inr": 0.0,
        "evidence": [{
            "source_file": "batch_master.csv",
            "row_ref": batch_no,
            "values": f"Mfg: {b_row['mfg_date']} | Exp: {b_row['expiry_date']} | Dispatch: {dispatch_date} | RSL: {rsl_pct}%",
            "clause": rule["clause"],
        }],
    }


@tool
def audit_cfa_allocations_and_expiry(days_threshold: int = 90) -> dict:
    """
    Recompute dynamic CFA allocation shares from trailing ordered_qty (replacing frozen FY25 split)
    and flag CFA batches expiring within days_threshold days or breaching FEFO (SC-AGR-CF-003 §6.3 & Sch. 2).
    """
    tables = load_tables()
    sales = tables["primary_sales"]
    snap = tables["cnf_stock"]
    skus = tables["sku_master"]
    batches = tables["batch_master"]
    evidence: list[dict] = []
    total_risk_inr = 0.0

    # 1. Dynamic CFA allocation shares from trailing ordered_qty
    if not sales.empty:
        df = sales.copy()
        df["ord_qty"] = pd.to_numeric(df["ordered_qty"], errors="coerce").fillna(0.0).to_numpy()
        df["inv_qty"] = pd.to_numeric(df["invoiced_qty"], errors="coerce").fillna(0.0).to_numpy()
        df["pts"] = pd.to_numeric(df["pts_inr"], errors="coerce").fillna(0.0).to_numpy()
        df["unfilled_inr"] = np.maximum(df["ord_qty"] - df["inv_qty"], 0.0) * df["pts"]

        agg = df.groupby("cnf_code", as_index=False).agg(
            total_ordered=("ord_qty", "sum"),
            total_invoiced=("inv_qty", "sum"),
            gross_unfilled_inr=("unfilled_inr", "sum"),
        )
        total_ord = float(np.sum(agg["total_ordered"].to_numpy()))
        if total_ord > 0:
            ord_arr = agg["total_ordered"].to_numpy()
            inv_arr = agg["total_invoiced"].to_numpy()
            agg["share_pct"] = np.round((ord_arr / total_ord) * 100.0, 2)
            agg["fill_rate_pct"] = np.round(np.where(ord_arr > 0, (inv_arr / ord_arr) * 100.0, 0.0), 1)
            for row in agg.sort_values("share_pct", ascending=False).to_dict(orient="records"):
                evidence.append({
                    "source_file": "primary_sales.csv (Dynamic Allocation)",
                    "row_ref": row["cnf_code"],
                    "values": (
                        f"Recommended Share: {row['share_pct']}% | "
                        f"Fill Rate: {row['fill_rate_pct']}% | Unfilled: ₹{row['gross_unfilled_inr']:,.0f}"
                    ),
                    "clause": "Dynamic CFA Allocation Reset (replaces frozen FY25 split)",
                })

    # 2. Near-expiry & FEFO breach scan on cnf_stock_snapshot.csv
    if not snap.empty:
        latest_dt = snap["snapshot_date"].max()
        cur = snap[snap["snapshot_date"] == latest_dt].copy()
        cur["qty"] = pd.to_numeric(cur["qty_on_hand_packs"], errors="coerce").fillna(0.0)
        cur = cur[cur["qty"] > 0]

        exp_dt = pd.to_datetime(cur["expiry_date"], dayfirst=True, errors="coerce")
        ref_dt = pd.to_datetime(latest_dt, dayfirst=True, errors="coerce")
        days_left = (exp_dt - ref_dt).dt.days.fillna(9999).to_numpy()
        cur["days_to_expiry"] = days_left

        if not skus.empty:
            cur = cur.merge(skus[["sku_code", "pts_inr"]], on="sku_code", how="left")
            pts_arr = pd.to_numeric(cur["pts_inr"], errors="coerce").fillna(0.0).to_numpy()
        else:
            pts_arr = np.zeros(len(cur), dtype=float)

        cur["at_risk_value_inr"] = np.round(cur["qty"].to_numpy() * pts_arr, 2)
        cur["risk_tier"] = np.select(
            [days_left < 0, days_left <= 60, days_left <= days_threshold],
            ["EXPIRED", "BLOCKED (<60d)", "NEAR-EXPIRY (60-90d)"],
            default="OK",
        )

        fefo_flagged: set[tuple[str, str]] = set()
        if not sales.empty and not batches.empty:
            s_join = sales[sales["batch_no"] != ""].merge(
                batches[["batch_no", "expiry_date"]], on="batch_no", how="inner"
            )
            s_join["inv_exp_dt"] = pd.to_datetime(s_join["expiry_date"], dayfirst=True, errors="coerce")
            max_inv_exp = s_join.groupby(["cnf_code", "sku_code"], as_index=False)["inv_exp_dt"].max()
            cur_chk = cur.merge(max_inv_exp, on=["cnf_code", "sku_code"], how="left")
            cur_chk["hold_exp_dt"] = pd.to_datetime(cur_chk["expiry_date"], dayfirst=True, errors="coerce")
            breaches = cur_chk[
                (cur_chk["days_to_expiry"] >= 60) & (cur_chk["inv_exp_dt"] > cur_chk["hold_exp_dt"])
            ]
            fefo_flagged = set(zip(breaches["cnf_code"], breaches["batch_no"]))

        cur["fefo_breach"] = [(c, b) in fefo_flagged for c, b in zip(cur["cnf_code"], cur["batch_no"])]
        risky = cur[(cur["days_to_expiry"] <= days_threshold) | (cur["fefo_breach"])].sort_values(
            "days_to_expiry"
        )
        for r in risky.head(8).to_dict(orient="records"):
            val = float(r.get("at_risk_value_inr", 0.0))
            total_risk_inr += val
            tag = " | FEFO BREACH" if r.get("fefo_breach") else ""
            evidence.append({
                "source_file": "cnf_stock_snapshot.csv",
                "row_ref": f"{r.get('cnf_code')} | {r.get('sku_code')} | {r.get('batch_no')}",
                "values": f"On Hand: {r.get('qty_on_hand_packs')} | Days Left: {r.get('days_to_expiry')} | {r.get('risk_tier')}{tag} | ₹{val:,.0f}",
                "clause": POLICY_RULES["CFA_BLOCK_DAYS"]["clause"],
            })

    return {
        "decision": "NEEDS_A_PERSON",
        "rule_applied": POLICY_RULES["CFA_BLOCK_DAYS"]["clause"],
        "owner": POLICY_RULES["CFA_BLOCK_DAYS"]["owner"],
        "exposure_inr": round(total_risk_inr, 2),
        "evidence": evidence,
    }


@tool
def check_pre_scheme_stock_norms() -> dict:
    """
    Flag stockists estimated above the 2.5-month secondary stock norm (CO-POL-014 v4.2 §4.5)
    using inferred non-quarter-end baseline velocity and audit quarterly FOC % against the 3.0% cap (§4.4).
    """
    sales = load_tables()["primary_sales"]
    norm = POLICY_RULES["STOCKIST_NORM_MONTHS"]["value"]
    cap = POLICY_RULES["SCHEME_FOC_CAP_PCT"]["value"]
    evidence: list[dict] = []
    if sales.empty:
        return {
            "decision": "NEEDS_A_PERSON",
            "rule_applied": POLICY_RULES["STOCKIST_NORM_MONTHS"]["clause"],
            "owner": POLICY_RULES["STOCKIST_NORM_MONTHS"]["owner"],
            "exposure_inr": 0.0,
            "evidence": evidence,
        }

    df = sales.copy()
    df["inv_dt"] = pd.to_datetime(df["invoice_date"], dayfirst=True, errors="coerce")
    inv_q = pd.to_numeric(df["invoiced_qty"], errors="coerce").fillna(0.0).to_numpy()
    free_q = pd.to_numeric(df["free_qty"], errors="coerce").fillna(0.0).to_numpy()
    pts = pd.to_numeric(df["pts_inr"], errors="coerce").fillna(0.0).to_numpy()
    net_val = pd.to_numeric(df["net_value_inr"], errors="coerce").fillna(0.0).to_numpy()

    df["total_packs"] = inv_q + free_q
    df["foc_cost_inr"] = free_q * pts
    df["net_val"] = net_val

    df["quarter"] = df["inv_dt"].dt.to_period("Q").astype(str)
    q_agg = df.groupby("quarter", as_index=False).agg(
        total_foc_inr=("foc_cost_inr", "sum"),
        total_sales_inr=("net_val", "sum"),
    )
    s_arr = q_agg["total_sales_inr"].to_numpy()
    f_arr = q_agg["total_foc_inr"].to_numpy()
    q_agg["foc_pct"] = np.round(np.where(s_arr > 0, (f_arr / s_arr) * 100.0, 0.0), 2)
    latest_q = q_agg.sort_values("quarter").iloc[-1].to_dict()

    evidence.append({
        "source_file": "primary_sales.csv (FOC Cap Audit)",
        "row_ref": f"Quarter {latest_q.get('quarter')}",
        "values": f"FOC Spend: ₹{latest_q.get('total_foc_inr', 0):,.0f} | FOC %: {latest_q.get('foc_pct', 0)}% (Cap: {cap}%)",
        "clause": POLICY_RULES["SCHEME_FOC_CAP_PCT"]["clause"],
    })

    # Proxy secondary velocity (excluding last 10 days of quarter-end months)
    is_qe_push = df["inv_dt"].dt.month.isin([3, 6, 9, 12]) & (df["inv_dt"].dt.day >= 21)
    baseline = df[~is_qe_push]
    months_span = max(1, int(baseline["inv_dt"].dt.to_period("M").nunique()))

    vel = (
        baseline.groupby(["stockist_code", "sku_code"], as_index=False)["total_packs"]
        .sum()
        .rename(columns={"total_packs": "baseline_total"})
    )
    vel["est_monthly_secondary"] = np.round(vel["baseline_total"].to_numpy() / months_span, 1)

    max_dt = df["inv_dt"].max()
    recent = df[df["inv_dt"] >= (max_dt - pd.Timedelta(days=60))]
    rec_agg = (
        recent.groupby(["stockist_code", "sku_code"], as_index=False)["total_packs"]
        .sum()
        .rename(columns={"total_packs": "recent_60d_inflow"})
    )

    merged = vel.merge(rec_agg, on=["stockist_code", "sku_code"], how="inner")
    sec_arr = merged["est_monthly_secondary"].to_numpy()
    inflow_arr = merged["recent_60d_inflow"].to_numpy()
    merged["est_months_cover"] = np.round(np.where(sec_arr > 0, inflow_arr / sec_arr, 0.0), 2)

    flagged = merged[merged["est_months_cover"] > norm].sort_values("est_months_cover", ascending=False)
    for f in flagged.head(10).to_dict(orient="records"):
        evidence.append({
            "source_file": "primary_sales.csv (Proxy Secondary Velocity)",
            "row_ref": f"{f['stockist_code']} | {f['sku_code']}",
            "values": (
                f"Est Monthly Secondary: {f['est_monthly_secondary']} | "
                f"Recent 60d Inflow: {f['recent_60d_inflow']} | Cover: {f['est_months_cover']} mos (> {norm}m)"
            ),
            "clause": POLICY_RULES["STOCKIST_NORM_MONTHS"]["clause"],
        })

    return {
        "decision": "REJECT" if not flagged.empty else "APPROVE",
        "rule_applied": POLICY_RULES["STOCKIST_NORM_MONTHS"]["clause"],
        "owner": POLICY_RULES["STOCKIST_NORM_MONTHS"]["owner"],
        "exposure_inr": float(latest_q.get("total_foc_inr", 0.0)),
        "evidence": evidence,
    }


ALL_TOOLS = [
    lookup_claim_email,
    verify_claim_against_erp,
    check_dispatch_shelf_life,
    audit_cfa_allocations_and_expiry,
    check_pre_scheme_stock_norms,
]
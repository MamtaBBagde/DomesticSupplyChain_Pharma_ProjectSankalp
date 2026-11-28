"""
agent/data.py — Loads, cleans, deduplicates, and joins all 7 raw CSV extracts
once in memory. Handles mixed date formats, inconsistent invoice/batch/stockist
codes, repeated rows, and split-batch ordered_qty lines.
"""
from __future__ import annotations

import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Dict, Iterator, Optional

import pandas as pd

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def clean_code(val: object) -> str:
    """Normalize codes (SKU, batch, stockist, CFA): uppercase, strip whitespace."""
    if pd.isna(val):
        return ""
    return re.sub(r"\s+", "", str(val).strip().upper())


def clean_invoice_no(val: object) -> str:
    """Standardize invoice separators (e.g. INV-S02-2510-053444 -> INV/S02/2510/053444)."""
    code = clean_code(val)
    if not code:
        return ""
    return re.sub(r"[-_]+", "/", code)


def parse_mixed_date(series: pd.Series) -> pd.Series:
    """Parse mixed Indian/ISO date formats (DD-MM-YYYY, YYYY-MM-DD, Mon-YY, MM/YYYY)."""
    s = series.astype(str).str.strip().replace({"": pd.NA, "nan": pd.NA, "None": pd.NA})
    return pd.to_datetime(s, format="mixed", dayfirst=True, errors="coerce")


def _load_csv_safe(
    filename: str,
    required_cols: list[str],
    data_dir: Path,
    csv_overrides: Optional[Dict[str, pd.DataFrame]],
) -> pd.DataFrame:
    if csv_overrides and filename in csv_overrides:
        df = csv_overrides[filename].copy()
    else:
        path = data_dir / filename
        if not path.exists():
            return pd.DataFrame(columns=required_cols)
        df = pd.read_csv(path, dtype=str, keep_default_na=True)
    df.columns = [c.strip().lower() for c in df.columns]
    for col in required_cols:
        if col not in df.columns:
            df[col] = pd.NA
    return df


@dataclass
class CleanedDataStore:
    sku_master: pd.DataFrame
    batch_master: pd.DataFrame
    stockist_master: pd.DataFrame
    primary_sales: pd.DataFrame
    cnf_stock_snapshot: pd.DataFrame
    expiry_claims: pd.DataFrame
    claim_emails: pd.DataFrame
    cleaning_audit: Dict[str, Dict[str, int]]


def load_and_clean_all(
    data_dir: Optional[Path] = None,
    csv_overrides: Optional[Dict[str, pd.DataFrame]] = None,
) -> CleanedDataStore:
    """Clean, standardize, deduplicate, and join all 7 Project Sankalp CSVs."""
    source_dir = Path(data_dir) if data_dir is not None else DATA_DIR

    audit: Dict[str, Dict[str, int]] = {}

    # 1. sku_master.csv
    sku_cols = [
        "sku_code", "product_description", "pack", "therapy_area",
        "shelf_life_months", "storage", "nlem_scheduled", "pts_inr", "mrp_inr",
    ]
    sku = _load_csv_safe("sku_master.csv", sku_cols, source_dir, csv_overrides)
    raw_n = len(sku)
    sku["sku_code"] = sku["sku_code"].map(clean_code)
    sku["shelf_life_months"] = pd.to_numeric(sku["shelf_life_months"], errors="coerce")
    sku["pts_inr"] = pd.to_numeric(sku["pts_inr"], errors="coerce")
    sku["mrp_inr"] = pd.to_numeric(sku["mrp_inr"], errors="coerce")
    sku = sku[sku["sku_code"] != ""].drop_duplicates(subset=["sku_code"], keep="last").reset_index(drop=True)
    audit["sku_master"] = {"raw_rows": raw_n, "clean_rows": len(sku), "removed": raw_n - len(sku)}

    # 2. batch_master.csv
    batch_cols = ["batch_no", "sku_code", "mfg_site", "mfg_date", "expiry_date", "batch_qty_packs"]
    batch = _load_csv_safe("batch_master.csv", batch_cols, source_dir, csv_overrides)
    raw_n = len(batch)
    batch["batch_no"] = batch["batch_no"].map(clean_code)
    batch["sku_code"] = batch["sku_code"].map(clean_code)
    batch["mfg_date"] = parse_mixed_date(batch["mfg_date"])
    batch["expiry_date"] = parse_mixed_date(batch["expiry_date"])
    batch["batch_qty_packs"] = pd.to_numeric(batch["batch_qty_packs"], errors="coerce").fillna(0)
    batch = batch[batch["batch_no"] != ""].drop_duplicates(subset=["batch_no", "sku_code"], keep="last").reset_index(drop=True)
    audit["batch_master"] = {"raw_rows": raw_n, "clean_rows": len(batch), "removed": raw_n - len(batch)}

    # 3. stockist_master.csv
    stk_cols = [
        "stockist_code", "stockist_name", "cnf_code", "city", "state",
        "appointed_on", "drug_licence_no", "gstin",
    ]
    stk = _load_csv_safe("stockist_master.csv", stk_cols, source_dir, csv_overrides)
    raw_n = len(stk)
    stk["stockist_code"] = stk["stockist_code"].map(clean_code)
    stk["cnf_code"] = stk["cnf_code"].map(clean_code)
    stk["appointed_on"] = parse_mixed_date(stk["appointed_on"])
    stk = stk[stk["stockist_code"] != ""].drop_duplicates(subset=["stockist_code"], keep="last").reset_index(drop=True)
    audit["stockist_master"] = {"raw_rows": raw_n, "clean_rows": len(stk), "removed": raw_n - len(stk)}

    # 4. primary_sales.csv
    ps_cols = [
        "invoice_no", "invoice_date", "cnf_code", "stockist_code", "sku_code",
        "batch_no", "ordered_qty", "invoiced_qty", "free_qty", "pts_inr",
        "net_value_inr", "scheme_code",
    ]
    ps = _load_csv_safe("primary_sales.csv", ps_cols, source_dir, csv_overrides)
    raw_n = len(ps)
    ps["invoice_no"] = ps["invoice_no"].map(clean_invoice_no)
    ps["invoice_date"] = parse_mixed_date(ps["invoice_date"])
    ps["cnf_code"] = ps["cnf_code"].map(clean_code)
    ps["stockist_code"] = ps["stockist_code"].map(clean_code)
    ps["sku_code"] = ps["sku_code"].map(clean_code)
    ps["batch_no"] = ps["batch_no"].map(clean_code)
    ps["scheme_code"] = ps["scheme_code"].map(clean_code)
    for num_col in ["ordered_qty", "invoiced_qty", "free_qty", "pts_inr", "net_value_inr"]:
        ps[num_col] = pd.to_numeric(ps[num_col], errors="coerce").fillna(0.0)
    ps = ps.drop_duplicates(
        subset=["invoice_no", "stockist_code", "sku_code", "batch_no", "invoiced_qty", "free_qty"]
    ).reset_index(drop=True)
    if not ps.empty and not sku.empty:
        ps = ps.merge(
            sku[["sku_code", "product_description", "therapy_area", "shelf_life_months", "pts_inr"]].rename(
                columns={"pts_inr": "master_pts_inr"}
            ),
            on="sku_code",
            how="left",
        )
        ps["pts_inr"] = ps["master_pts_inr"].combine_first(ps["pts_inr"])
    if not ps.empty and not batch.empty:
        ps = ps.merge(batch[["batch_no", "sku_code", "expiry_date"]], on=["batch_no", "sku_code"], how="left")
    audit["primary_sales"] = {"raw_rows": raw_n, "clean_rows": len(ps), "removed": raw_n - len(ps)}

    # 5. cnf_stock_snapshot.csv
    snap_cols = [
        "snapshot_date", "cnf_code", "cnf_city", "sku_code", "batch_no",
        "expiry_date", "qty_on_hand_packs", "avg_monthly_outward_packs",
    ]
    snap = _load_csv_safe("cnf_stock_snapshot.csv", snap_cols, source_dir, csv_overrides)
    raw_n = len(snap)
    snap["snapshot_date"] = parse_mixed_date(snap["snapshot_date"])
    snap["cnf_code"] = snap["cnf_code"].map(clean_code)
    snap["sku_code"] = snap["sku_code"].map(clean_code)
    snap["batch_no"] = snap["batch_no"].map(clean_code)
    snap["expiry_date"] = parse_mixed_date(snap["expiry_date"])
    snap["qty_on_hand_packs"] = pd.to_numeric(snap["qty_on_hand_packs"], errors="coerce").fillna(0.0)
    snap["avg_monthly_outward_packs"] = pd.to_numeric(snap["avg_monthly_outward_packs"], errors="coerce").fillna(0.0)
    snap = snap.drop_duplicates(subset=["snapshot_date", "cnf_code", "sku_code", "batch_no"]).reset_index(drop=True)
    if not snap.empty and not sku.empty:
        snap = snap.merge(sku[["sku_code", "product_description", "therapy_area", "pts_inr"]], on="sku_code", how="left")
    audit["cnf_stock_snapshot"] = {"raw_rows": raw_n, "clean_rows": len(snap), "removed": raw_n - len(snap)}

    # 6. expiry_claims.csv
    clm_cols = [
        "claim_no", "claim_date", "stockist_code", "cnf_code", "sku_code", "batch_no",
        "expiry_date_as_claimed", "qty_claimed", "claim_value_inr", "claim_type",
        "original_invoice_ref", "status", "verified_by", "credit_note_no",
        "credit_note_date", "credit_value_inr", "remarks",
    ]
    clm = _load_csv_safe("expiry_claims.csv", clm_cols, source_dir, csv_overrides)
    raw_n = len(clm)
    clm["claim_no"] = clm["claim_no"].map(clean_code)
    clm["claim_date"] = parse_mixed_date(clm["claim_date"])
    clm["stockist_code"] = clm["stockist_code"].map(clean_code)
    clm["cnf_code"] = clm["cnf_code"].map(clean_code)
    clm["sku_code"] = clm["sku_code"].map(clean_code)
    clm["batch_no"] = clm["batch_no"].map(clean_code)
    clm["expiry_date_as_claimed"] = parse_mixed_date(clm["expiry_date_as_claimed"])
    clm["original_invoice_ref"] = clm["original_invoice_ref"].map(clean_invoice_no)
    clm["credit_note_date"] = parse_mixed_date(clm["credit_note_date"])
    for num_col in ["qty_claimed", "claim_value_inr", "credit_value_inr"]:
        clm[num_col] = pd.to_numeric(clm[num_col], errors="coerce").fillna(0.0)
    clm = clm.drop_duplicates(subset=["claim_no", "stockist_code", "batch_no", "qty_claimed"]).reset_index(drop=True)
    if not clm.empty and not sku.empty:
        clm = clm.merge(sku[["sku_code", "product_description", "pts_inr"]], on="sku_code", how="left")
    if not clm.empty and not batch.empty:
        clm = clm.merge(
            batch[["batch_no", "sku_code", "expiry_date"]].rename(columns={"expiry_date": "master_expiry_date"}),
            on=["batch_no", "sku_code"],
            how="left",
        )
    audit["expiry_claims"] = {"raw_rows": raw_n, "clean_rows": len(clm), "removed": raw_n - len(clm)}

    # 7. claim_emails.csv
    eml_cols = [
        "email_id", "received_date", "from_name", "stockist_code_by_mailbox_rule",
        "subject", "body",
    ]
    eml = _load_csv_safe("claim_emails.csv", eml_cols, source_dir, csv_overrides)
    raw_n = len(eml)
    eml["email_id"] = eml["email_id"].map(clean_code)
    eml["received_date"] = parse_mixed_date(eml["received_date"])
    eml["stockist_code_by_mailbox_rule"] = eml["stockist_code_by_mailbox_rule"].map(clean_code)
    eml = eml.drop_duplicates(subset=["email_id"]).reset_index(drop=True)
    audit["claim_emails"] = {"raw_rows": raw_n, "clean_rows": len(eml), "removed": raw_n - len(eml)}

    return CleanedDataStore(
        sku_master=sku,
        batch_master=batch,
        stockist_master=stk,
        primary_sales=ps,
        cnf_stock_snapshot=snap,
        expiry_claims=clm,
        claim_emails=eml,
        cleaning_audit=audit,
    )


_DATA_STORE_CONTEXT: ContextVar[Optional[CleanedDataStore]] = ContextVar(
    "sankalp_data_store", default=None
)


@contextmanager
def use_data_store(store: CleanedDataStore) -> Iterator[None]:
    token = _DATA_STORE_CONTEXT.set(store)
    try:
        yield
    finally:
        _DATA_STORE_CONTEXT.reset(token)


@lru_cache(maxsize=1)
def _get_default_data_store() -> CleanedDataStore:
    return load_and_clean_all()


def get_data_store() -> CleanedDataStore:
    """Return the request-scoped uploaded store or the cached bundled data."""
    return _DATA_STORE_CONTEXT.get() or _get_default_data_store()
"""Optional FastAPI compatibility API; the local Streamlit UI does not require it."""
from __future__ import annotations

from copy import deepcopy
from collections import OrderedDict
from functools import lru_cache
from io import StringIO
from threading import RLock
from typing import Literal, Optional
from uuid import UUID

import pandas as pd
from fastapi import FastAPI, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from agent.data import CleanedDataStore, get_data_store, load_and_clean_all, use_data_store
from agent.graph import sankalp_graph
from agent.llm import is_model_configured
from agent.rules import build_executive_dashboard, evaluate_claim

app = FastAPI(title="Project Sankalp AI Copilot API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class AskRequest(BaseModel):
    module: Literal["claims_triage", "allocation_fefo", "scheme_guardrail"] = "claims_triage"
    raw_email_text: Optional[str] = None
    stockist_code: Optional[str] = None
    batch_no: Optional[str] = None
    qty_claimed: Optional[float] = None
    claim_date: Optional[str] = None
    invoice_ref: Optional[str] = None
    cnf_code: Optional[str] = None
    sku_code: Optional[str] = None
    session_id: Optional[str] = None


class DatasetUploadRequest(BaseModel):
    session_id: str = Field(min_length=36, max_length=36)
    csv_files: dict[str, str]


class DatasetResetRequest(BaseModel):
    session_id: str = Field(min_length=36, max_length=36)


class ClaimAuditRequest(BaseModel):
    session_id: Optional[str] = None
    claim_id: str
    stockist_code: str
    batch_no: str
    qty_claimed: float
    claim_date: str
    invoice_ref: Optional[str] = None


UPLOAD_COLUMNS = {
    "sku_master.csv": {
        "sku_code", "product_description", "pack", "therapy_area", "shelf_life_months",
        "storage", "nlem_scheduled", "pts_inr", "mrp_inr",
    },
    "batch_master.csv": {
        "batch_no", "sku_code", "mfg_site", "mfg_date", "expiry_date", "batch_qty_packs",
    },
    "stockist_master.csv": {
        "stockist_code", "stockist_name", "cnf_code", "city", "state", "appointed_on",
        "drug_licence_no", "gstin",
    },
    "primary_sales.csv": {
        "invoice_no", "invoice_date", "cnf_code", "stockist_code", "sku_code", "batch_no",
        "ordered_qty", "invoiced_qty", "free_qty", "pts_inr", "net_value_inr", "scheme_code",
    },
    "cnf_stock_snapshot.csv": {
        "snapshot_date", "cnf_code", "cnf_city", "sku_code", "batch_no", "expiry_date",
        "qty_on_hand_packs", "avg_monthly_outward_packs",
    },
    "expiry_claims.csv": {
        "claim_no", "claim_date", "stockist_code", "cnf_code", "sku_code", "batch_no",
        "expiry_date_as_claimed", "qty_claimed", "claim_value_inr", "claim_type",
        "original_invoice_ref", "status", "verified_by", "credit_note_no", "credit_note_date",
        "credit_value_inr", "remarks",
    },
    "claim_emails.csv": {
        "email_id", "received_date", "from_name", "stockist_code_by_mailbox_rule", "subject", "body",
    },
}
MAX_UPLOAD_BYTES = 16 * 1024 * 1024
MAX_DATA_SESSIONS = 3
_DATA_SESSIONS: OrderedDict[str, tuple[dict[str, pd.DataFrame], CleanedDataStore]] = OrderedDict()
_DATA_SESSIONS_LOCK = RLock()


def _normalize_session_id(session_id: Optional[str]) -> Optional[str]:
    if not session_id:
        return None
    try:
        return str(UUID(session_id))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="session_id must be a UUID.") from exc


def _get_session_data(session_id: Optional[str]) -> tuple[Optional[CleanedDataStore], list[str]]:
    normalized_id = _normalize_session_id(session_id)
    if normalized_id is None:
        return None, []
    with _DATA_SESSIONS_LOCK:
        session = _DATA_SESSIONS.get(normalized_id)
        if session is None:
            return None, []
        _DATA_SESSIONS.move_to_end(normalized_id)
        return session[1], sorted(session[0])


def _store_for_session(session_id: Optional[str]) -> CleanedDataStore:
    store, _ = _get_session_data(session_id)
    return store or get_data_store()


@lru_cache(maxsize=1)
def _default_dashboard_data() -> dict:
    return build_executive_dashboard(get_data_store())


@app.get("/api/health")
def health():
    store = get_data_store()
    return {
        "ok": True,
        "model_key_set": is_model_configured(),
        "cleaning_audit": store.cleaning_audit,
    }


@app.get("/api/dashboard")
def dashboard(session_id: Optional[str] = None):
    store, uploaded_files = _get_session_data(session_id)
    result = build_executive_dashboard(store) if store else deepcopy(_default_dashboard_data())
    result["dataset"]["custom_data_active"] = store is not None
    result["dataset"]["uploaded_files"] = uploaded_files
    return jsonable_encoder(result)


@app.post("/api/data/upload")
def upload_dataset(req: DatasetUploadRequest):
    session_id = _normalize_session_id(req.session_id)
    if session_id is None:
        raise HTTPException(status_code=400, detail="session_id is required.")
    if not req.csv_files:
        raise HTTPException(status_code=400, detail="Select at least one supported CSV file.")

    parsed_files: dict[str, pd.DataFrame] = {}
    total_bytes = 0
    for filename, contents in req.csv_files.items():
        if filename not in UPLOAD_COLUMNS:
            raise HTTPException(status_code=400, detail=f"Unsupported CSV file: {filename}")
        file_bytes = len(contents.encode("utf-8"))
        total_bytes += file_bytes
        if file_bytes > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail=f"{filename} exceeds the 16 MB upload limit.")
        try:
            frame = pd.read_csv(StringIO(contents.lstrip("\ufeff")), dtype=str, keep_default_na=True)
        except (pd.errors.ParserError, UnicodeError) as exc:
            raise HTTPException(status_code=400, detail=f"Could not parse {filename}: {exc}") from exc
        frame.columns = [str(column).strip().lower() for column in frame.columns]
        missing_columns = sorted(UPLOAD_COLUMNS[filename] - set(frame.columns))
        if missing_columns:
            raise HTTPException(
                status_code=400,
                detail=f"{filename} is missing required columns: {', '.join(missing_columns)}",
            )
        parsed_files[filename] = frame

    if total_bytes > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Combined CSV uploads exceed the 16 MB limit.")

    with _DATA_SESSIONS_LOCK:
        previous = _DATA_SESSIONS.get(session_id)
        if previous is None and len(_DATA_SESSIONS) >= MAX_DATA_SESSIONS:
            raise HTTPException(
                status_code=409,
                detail="Three in-memory data sessions are active. Reset one before uploading another.",
            )
        overrides = dict(previous[0]) if previous else {}
        overrides.update(parsed_files)

    try:
        store = load_and_clean_all(csv_overrides=overrides)
    except (KeyError, TypeError, ValueError, pd.errors.ParserError) as exc:
        raise HTTPException(status_code=400, detail=f"Could not clean uploaded CSV data: {exc}") from exc

    with _DATA_SESSIONS_LOCK:
        _DATA_SESSIONS[session_id] = (overrides, store)
        _DATA_SESSIONS.move_to_end(session_id)
    return {
        "ok": True,
        "session_id": session_id,
        "uploaded_files": sorted(overrides),
        "cleaning_audit": store.cleaning_audit,
        "message": "CSV data is active in memory for this session only.",
    }


@app.post("/api/data/reset")
def reset_dataset(req: DatasetResetRequest):
    session_id = _normalize_session_id(req.session_id)
    if session_id is None:
        raise HTTPException(status_code=400, detail="session_id is required.")
    with _DATA_SESSIONS_LOCK:
        _DATA_SESSIONS.pop(session_id, None)
    return {"ok": True, "session_id": session_id, "message": "Using the bundled project CSV data."}


@app.post("/api/claims/audit")
def audit_claim(req: ClaimAuditRequest):
    try:
        store = _store_for_session(req.session_id)
        with use_data_store(store):
            result = evaluate_claim(
                store=store,
                stockist_code=req.stockist_code,
                batch_no=req.batch_no,
                qty_claimed=req.qty_claimed,
                claim_date=pd.Timestamp(req.claim_date).date(),
                invoice_ref=req.invoice_ref,
                claim_id=req.claim_id,
            )
        return jsonable_encoder(result)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid claim date: {exc}") from exc


@app.post("/api/ask")
def ask(req: AskRequest):
    try:
        payload = req.model_dump(exclude_none=True, exclude={"session_id"})
        with use_data_store(_store_for_session(req.session_id)):
            output = sankalp_graph.invoke(payload)
        return {
            "ok": True,
            "module": req.module,
            "explanation": output.get("explanation", ""),
            "deterministic_result": output.get("deterministic_result", {}),
            "extracted_email": output.get("extracted_email"),
            "used_llm": output.get("used_llm", False),
        }
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


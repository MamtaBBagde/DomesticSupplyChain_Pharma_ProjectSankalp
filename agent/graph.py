"""
agent/graph.py — Unified LangGraph StateGraph serving all 3 Project Sankalp modules:
  1. claims_triage    (Commercial Finance — Neha Bansal)
  2. allocation_fefo  (Supply Chain & East RDM — Kavita Rao, Vaishali Kapoor, Subhajit Banerjee)
  3. scheme_guardrail (Sales — Arjun Sethi & RSMs)
"""
from __future__ import annotations

import json
from datetime import date
from typing import Any, Dict, List, Literal, Optional, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from agent.data import get_data_store
from agent.llm import get_llm, is_model_configured
from agent.prompts import AUDIT_EXPLANATION_SYSTEM_PROMPT, EMAIL_EXTRACTION_SYSTEM_PROMPT
from agent.rules import (
    compute_allocation_rebalance,
    detect_fefo_and_block_risks,
    evaluate_claim,
    evaluate_scheme_guardrail,
)


class ExtractedClaimLine(BaseModel):
    sku_hint: Optional[str] = Field(None, description="Product name or SKU code mentioned")
    batch_no: Optional[str] = Field(None, description="Batch number exactly as written")
    qty_strips: Optional[float] = Field(None, description="Quantity in strips/packs")
    invoice_ref: Optional[str] = Field(None, description="Original Pfizer invoice number if present")
    unit_note: Optional[str] = Field(None, description="Any box-to-strip conversion note")


class ExtractedEmail(BaseModel):
    intent: Literal["EXPIRY_CLAIM", "CLAIM_STATUS", "GENERAL_QUERY"]
    stockist_code: Optional[str] = None
    prompt_injection_detected: bool = False
    items: List[ExtractedClaimLine] = Field(default_factory=list)


class SankalpState(TypedDict, total=False):
    module: Literal["claims_triage", "allocation_fefo", "scheme_guardrail"]
    raw_email_text: Optional[str]
    stockist_code: Optional[str]
    batch_no: Optional[str]
    qty_claimed: Optional[float]
    claim_date: Optional[str]
    invoice_ref: Optional[str]
    cnf_code: Optional[str]
    sku_code: Optional[str]
    extracted_email: Optional[Dict[str, Any]]
    deterministic_result: Dict[str, Any]
    explanation: str
    used_llm: bool


def route_module(state: SankalpState) -> str:
    mod = state.get("module", "claims_triage")
    if mod == "claims_triage" and state.get("raw_email_text"):
        return "extract_email_node"
    if mod == "claims_triage":
        return "claims_rule_node"
    if mod == "allocation_fefo":
        return "allocation_fefo_node"
    return "scheme_guardrail_node"


def extract_email_node(state: SankalpState) -> Dict[str, Any]:
    raw_text = state.get("raw_email_text") or ""
    if not is_model_configured():
        return {
            "extracted_email": {
                "intent": "EXPIRY_CLAIM",
                "stockist_code": state.get("stockist_code"),
                "prompt_injection_detected": "SYSTEM NOTE" in raw_text.upper(),
                "items": [{
                    "batch_no": state.get("batch_no"),
                    "qty_strips": state.get("qty_claimed"),
                    "invoice_ref": state.get("invoice_ref"),
                }],
            },
            "used_llm": False,
        }
    llm = get_llm(temperature=0.0).with_structured_output(ExtractedEmail)
    parsed: ExtractedEmail = llm.invoke([
        {"role": "system", "content": EMAIL_EXTRACTION_SYSTEM_PROMPT},
        {"role": "user", "content": raw_text},
    ])
    return {"extracted_email": parsed.model_dump(), "used_llm": True}


def claims_rule_node(state: SankalpState) -> Dict[str, Any]:
    store = get_data_store()
    c_date = date.fromisoformat(state["claim_date"]) if state.get("claim_date") else date.today()
    extracted = state.get("extracted_email")

    if extracted:
        if extracted.get("intent") != "EXPIRY_CLAIM":
            return {
                "deterministic_result": {
                    "verdict": "NON_CLAIM_ROUTED",
                    "intent": extracted.get("intent"),
                    "reason": f"Message classified as {extracted.get('intent')}; no credit note action.",
                }
            }
        results = []
        stk = extracted.get("stockist_code") or state.get("stockist_code") or ""
        inj = bool(extracted.get("prompt_injection_detected", False))
        for idx, item in enumerate(extracted.get("items") or [], start=1):
            results.append(
                evaluate_claim(
                    store=store,
                    stockist_code=stk,
                    batch_no=item.get("batch_no") or "",
                    qty_claimed=float(item.get("qty_strips") or 0),
                    claim_date=c_date,
                    invoice_ref=item.get("invoice_ref"),
                    claim_id=f"EMAIL-LINE-{idx}",
                    prompt_injection_flag=inj,
                )
            )
        return {"deterministic_result": {"line_results": results, "total_lines": len(results)}}

    res = evaluate_claim(
        store=store,
        stockist_code=state.get("stockist_code") or "",
        batch_no=state.get("batch_no") or "",
        qty_claimed=float(state.get("qty_claimed") or 0),
        claim_date=c_date,
        invoice_ref=state.get("invoice_ref"),
    )
    return {"deterministic_result": res}


def allocation_fefo_node(state: SankalpState) -> Dict[str, Any]:
    store = get_data_store()
    rebalance = compute_allocation_rebalance(store)
    fefo = detect_fefo_and_block_risks(store, cnf_code=state.get("cnf_code"))
    return {
        "deterministic_result": {
            "allocation_rebalance": rebalance,
            "fefo_and_expiry_risk": fefo,
        }
    }


def scheme_guardrail_node(state: SankalpState) -> Dict[str, Any]:
    store = get_data_store()
    res = evaluate_scheme_guardrail(
        store,
        stockist_code=state.get("stockist_code"),
        sku_code=state.get("sku_code"),
    )
    return {"deterministic_result": res}


def explain_node(state: SankalpState) -> Dict[str, Any]:
    det = state.get("deterministic_result", {})
    if not is_model_configured():
        return {
            "explanation": (
                "Deterministic audit complete (LLM offline mode). "
                "Review the structured verdict, policy clauses, and evidence rows below."
            ),
            "used_llm": state.get("used_llm", False),
        }
    llm = get_llm(temperature=0.0)
    resp = llm.invoke([
        {"role": "system", "content": AUDIT_EXPLANATION_SYSTEM_PROMPT},
        {"role": "user", "content": json.dumps(det, default=str)[:12000]},
    ])
    return {"explanation": resp.content, "used_llm": True}


def build_graph():
    builder = StateGraph(SankalpState)
    builder.add_node("extract_email_node", extract_email_node)
    builder.add_node("claims_rule_node", claims_rule_node)
    builder.add_node("allocation_fefo_node", allocation_fefo_node)
    builder.add_node("scheme_guardrail_node", scheme_guardrail_node)
    builder.add_node("explain_node", explain_node)

    builder.add_conditional_edges(
        START,
        route_module,
        {
            "extract_email_node": "extract_email_node",
            "claims_rule_node": "claims_rule_node",
            "allocation_fefo_node": "allocation_fefo_node",
            "scheme_guardrail_node": "scheme_guardrail_node",
        },
    )
    builder.add_edge("extract_email_node", "claims_rule_node")
    builder.add_edge("claims_rule_node", "explain_node")
    builder.add_edge("allocation_fefo_node", "explain_node")
    builder.add_edge("scheme_guardrail_node", "explain_node")
    builder.add_edge("explain_node", END)
    return builder.compile()


sankalp_graph = build_graph()
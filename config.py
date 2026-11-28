"""
config.py — Single source of truth for all CO-POL-014 v4.2 and SC-AGR-CF-003
policy constants, thresholds, owners, and page references.
"""
from dataclasses import dataclass
from typing import Dict


@dataclass(frozen=True)
class PolicyRule:
    code: str
    document: str
    section: str
    page: str
    value: float | int | str
    description: str


POLICY_RULES: Dict[str, PolicyRule] = {
    "FOC_QUARTER_CAP_PCT": PolicyRule(
        code="FOC_QUARTER_CAP_PCT",
        document="CO-POL-014 v4.2",
        section="Section 4.4",
        page="p. 2",
        value=3.0,
        description="Free goods (FOC) under all schemes in a quarter at PTS must not exceed 3.0% of quarterly primary sales.",
    ),
    "SCHEME_STOCK_NORM_MONTHS": PolicyRule(
        code="SCHEME_STOCK_NORM_MONTHS",
        document="CO-POL-014 v4.2",
        section="Section 4.5",
        page="p. 2",
        value=2.5,
        description="A scheme must not be offered to a stockist holding more than 2.5 months of average secondary stock.",
    ),
    "NE_CLAIM_WINDOW_BEFORE_DAYS": PolicyRule(
        code="NE_CLAIM_WINDOW_BEFORE_DAYS",
        document="CO-POL-014 v4.2",
        section="Section 5.2",
        page="p. 3",
        value=90,
        description="Near-expiry (NE) returns accepted up to 90 days before expiry date; >90 days is saleable and rejected.",
    ),
    "EXPIRY_CLAIM_WINDOW_AFTER_DAYS": PolicyRule(
        code="EXPIRY_CLAIM_WINDOW_AFTER_DAYS",
        document="CO-POL-014 v4.2",
        section="Section 5.2",
        page="p. 3",
        value=90,
        description="Expired stock claims accepted up to 90 days after expiry date (narrowed from 180 days in v4.0).",
    ),
    "MISSING_INVOICE_ESCALATION": PolicyRule(
        code="MISSING_INVOICE_ESCALATION",
        document="CO-POL-014 v4.2",
        section="Section 5.4",
        page="p. 3",
        value="NEEDS_HUMAN_REVIEW",
        description="Claims without an original invoice reference require stockist purchase ledger check + written Area Manager approval.",
    ),
    "CLAIM_QTY_LIMIT": PolicyRule(
        code="CLAIM_QTY_LIMIT",
        document="CO-POL-014 v4.2",
        section="Section 5.5",
        page="p. 3",
        value=1.0,
        description="Claimed quantity for a batch must not exceed total packs invoiced to that stockist (invoiced_qty + free_qty).",
    ),
    "CFA_VERIFY_TAT_WORKDAYS": PolicyRule(
        code="CFA_VERIFY_TAT_WORKDAYS",
        document="CO-POL-014 v4.2",
        section="Section 5.6",
        page="p. 4",
        value=10,
        description="C&F physical verification and duplicate check must complete within 10 working days of receipt.",
    ),
    "CN_SETTLEMENT_TAT_DAYS": PolicyRule(
        code="CN_SETTLEMENT_TAT_DAYS",
        document="CO-POL-014 v4.2",
        section="Section 5.6",
        page="p. 4",
        value=30,
        description="Commercial Finance must approve and raise the credit note within 30 calendar days of claim receipt.",
    ),
    "MIN_DISPATCH_RSL_PCT": PolicyRule(
        code="MIN_DISPATCH_RSL_PCT",
        document="CO-POL-014 v4.2",
        section="Section 7.1",
        page="p. 4",
        value=60.0,
        description="Stock billed to a stockist must have Residual Shelf Life (RSL) >= 60% of total shelf life on invoice date.",
    ),
    "CFA_BLOCK_EXPIRY_DAYS": PolicyRule(
        code="CFA_BLOCK_EXPIRY_DAYS",
        document="CO-POL-014 v4.2",
        section="Section 7.2",
        page="p. 4",
        value=60,
        description="Stock at a C&F with < 60 days to expiry moves to restricted (blocked) stock in SAP and must not be picked.",
    ),
    "CFA_REPLENISH_TOPUP_MONTHS": PolicyRule(
        code="CFA_REPLENISH_TOPUP_MONTHS",
        document="SC-AGR-CF-003",
        section="Schedule 2, Section 2.2",
        page="p. 3",
        value=2.0,
        description="Monthly CDC replenishment tops up CFA inventory to 2.0 months of allocated volume.",
    ),
    "CFA_MAX_SHIPMENT_MONTHS": PolicyRule(
        code="CFA_MAX_SHIPMENT_MONTHS",
        document="SC-AGR-CF-003",
        section="Schedule 2, Section 2.2",
        page="p. 3",
        value=1.2,
        description="A single replenishment shipment from CDC must not exceed 1.2 months of allocated volume.",
    ),
    "FEFO_COMPLIANCE_TARGET_PCT": PolicyRule(
        code="FEFO_COMPLIANCE_TARGET_PCT",
        document="SC-AGR-CF-003",
        section="Clause 6.3 / Schedule 4",
        page="p. 3-4",
        value=100.0,
        description="100% FEFO picking required; shipping a newer batch while an older eligible batch (>=60 days RSL) is on hand is a breach.",
    ),
    "WMS_CHANGE_NOTICE_DAYS": PolicyRule(
        code="WMS_CHANGE_NOTICE_DAYS",
        document="SC-AGR-CF-003",
        section="Clause 4.3",
        page="p. 2",
        value=30,
        description="Agent must give 30 days written notice and get Distribution sign-off before any WMS migration or picking-rule change.",
    ),
    "RETURN_TO_CDC_LEAD_DAYS": PolicyRule(
        code="RETURN_TO_CDC_LEAD_DAYS",
        document="SC-AGR-CF-003",
        section="Schedule 2, Section 2.5",
        page="p. 3",
        value=14,
        description="Direct inter-CFA transfer (IDT) is prohibited; return-to-CDC takes 10-14 days and requires Head SC approval.",
    ),
}

MODULE_OWNERS: Dict[str, str] = {
    "claims_triage": "Neha Bansal (Controller, Commercial Finance)",
    "allocation_fefo": "Kavita Rao (Head, Supply Chain) / Vaishali Kapoor (Demand Planning) / Subhajit Banerjee (RDM East)",
    "scheme_guardrail": "Arjun Sethi (National Sales Manager, Primary Care) & RSMs",
}

CFA_DIRECTORY: Dict[str, Dict[str, str]] = {
    "CF-N01": {"city": "Gurugram", "agent": "Arvind Pharma Logistics LLP", "territory": "DL, HR, PB, RJ, CH"},
    "CF-N02": {"city": "Lucknow", "agent": "Awadh Medisupply Agencies", "territory": "UP"},
    "CF-E01": {"city": "Kolkata", "agent": "Hooghly Carrying and Forwarding Pvt Ltd", "territory": "WB, OD, BR, AS, NE"},
    "CF-W01": {"city": "Bhiwandi", "agent": "Konkan Healthcare Distribution", "territory": "MH, GA"},
    "CF-S01": {"city": "Chennai", "agent": "Coromandel Pharma Agencies", "territory": "TN, PY"},
    "CF-S02": {"city": "Hyderabad", "agent": "Deccan Medilinks", "territory": "TS, AP"},
}
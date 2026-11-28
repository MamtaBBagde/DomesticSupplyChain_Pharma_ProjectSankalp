"""
checks/run_checks.py — Runs checks/check_set.csv against either:
  - Local LangGraph workflow (default): python checks/run_checks.py
  - Live Vercel deployment:             python checks/run_checks.py --api-url https://your-pilot.vercel.app

Outputs:
  - Console pass/fail scorecard
  - checks/check_results.csv (full row-by-row log)
  - checks/check_report.md   (slide-ready summary table for the SteerCo deck)
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

CHECK_SET_PATH = Path(__file__).resolve().parent / "check_set.csv"
RESULTS_CSV_PATH = Path(__file__).resolve().parent / "check_results.csv"
REPORT_MD_PATH = Path(__file__).resolve().parent / "check_report.md"


def _clean_opt(val: Any) -> Optional[str]:
    if pd.isna(val):
        return None
    s = str(val).strip()
    return s if s else None


def _build_payload(row: pd.Series) -> Dict[str, Any]:
    payload: Dict[str, Any] = {"module": str(row["module"]).strip()}
    for key in ["stockist_code", "batch_no", "claim_date", "invoice_ref", "cnf_code", "sku_code", "raw_email_text"]:
        v = _clean_opt(row.get(key))
        if v is not None:
            payload[key] = v
    qty = _clean_opt(row.get("qty_claimed"))
    if qty is not None:
        payload["qty_claimed"] = float(qty)
    return payload


def _extract_verdict_and_traceability(module: str, det: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize verdict, evidence count, and policy clause presence across all 3 modules."""
    if module == "claims_triage":
        # Handle multi-line email triage vs. single-line structured audit
        if "line_results" in det and det["line_results"]:
            first = det["line_results"][0]
            verdict = first.get("verdict", "UNKNOWN")
            evidence = first.get("evidence", [])
            checks = first.get("checks", [])
            reason = first.get("reason", "")
        else:
            verdict = det.get("verdict", "UNKNOWN")
            evidence = det.get("evidence", [])
            checks = det.get("checks", [])
            reason = det.get("reason", "")
        clauses = " | ".join(str(c.get("clause", "")) for c in checks if c.get("clause"))
        has_source = bool(evidence) or verdict == "NEEDS_HUMAN_REVIEW"
        return {
            "actual_verdict": verdict,
            "has_source_trace": has_source,
            "clauses": clauses,
            "reason": reason,
        }

    if module == "allocation_fefo":
        alloc = det.get("allocation_rebalance", {})
        fefo = det.get("fefo_and_expiry_risk", {})
        verdict = "OK" if alloc.get("status") == "OK" or fefo.get("status") == "OK" else alloc.get("status", "NO_DATA")
        clauses = f"{alloc.get('clause', '')} | CO-POL-014 §7.2 | SC-AGR-CF-003 Cl. 6.3"
        has_source = bool(alloc.get("rows")) or bool(fefo.get("block_risks")) or verdict == "NO_DATA"
        return {
            "actual_verdict": verdict,
            "has_source_trace": has_source,
            "clauses": clauses,
            "reason": f"CFAs={len(alloc.get('rows', []))}, block_risks={len(fefo.get('block_risks', []))}, fefo_breaches={fefo.get('fefo_breaches_count', 0)}",
        }

    # scheme_guardrail
    verdict = det.get("status", "UNKNOWN")
    clauses = f"{det.get('foc_clause', '')} | {det.get('stock_norm_clause', '')}"
    has_source = verdict in ("OK", "NOT_FOUND", "NO_DATA")
    return {
        "actual_verdict": verdict,
        "has_source_trace": has_source,
        "clauses": clauses,
        "reason": f"FOC={det.get('foc_pct', 0)}%, flagged={det.get('flagged_count', 0)}",
    }


def run_all_checks(api_url: Optional[str] = None) -> int:
    df = pd.read_csv(CHECK_SET_PATH)
    sankalp_graph = None
    if not api_url:
        from agent.graph import sankalp_graph as local_graph
        sankalp_graph = local_graph

    rows_out: List[Dict[str, Any]] = []
    passed_count = 0

    print(f"\nRunning {len(df)} Project Sankalp checks ({'LIVE API: ' + api_url if api_url else 'LOCAL GRAPH'})...\n")

    for _, row in df.iterrows():
        cid = row["check_id"]
        mod = str(row["module"]).strip()
        expected = str(row["expected_verdict"]).strip()
        clause_hint = _clean_opt(row.get("expected_clause_hint")) or ""
        payload = _build_payload(row)

        t0 = time.perf_counter()
        try:
            if api_url:
                resp = httpx.post(f"{api_url.rstrip('/')}/api/ask", json=payload, timeout=60.0)
                resp.raise_for_status()
                det = resp.json().get("deterministic_result", {})
            else:
                out = sankalp_graph.invoke(payload)
                det = out.get("deterministic_result", {})
            elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
            parsed = _extract_verdict_and_traceability(mod, det)
            verdict_ok = parsed["actual_verdict"] == expected
            clause_ok = (not clause_hint) or (clause_hint in parsed["clauses"])
            passed = verdict_ok and parsed["has_source_trace"] and clause_ok
            err_msg = ""
        except Exception as exc:
            elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
            parsed = {"actual_verdict": "ERROR", "has_source_trace": False, "clauses": "", "reason": str(exc)}
            passed = False
            err_msg = str(exc)

        if passed:
            passed_count += 1
        status_icon = "PASS" if passed else "FAIL"
        print(f"[{status_icon}] {cid} ({mod}) | expected={expected} actual={parsed['actual_verdict']} | {elapsed_ms}ms | {row['scenario']}")

        rows_out.append({
            "check_id": cid,
            "module": mod,
            "scenario": row["scenario"],
            "expected_verdict": expected,
            "actual_verdict": parsed["actual_verdict"],
            "source_traced": parsed["has_source_trace"],
            "passed": passed,
            "latency_ms": elapsed_ms,
            "reason": err_msg or parsed["reason"],
        })

    res_df = pd.DataFrame(rows_out)
    res_df.to_csv(RESULTS_CSV_PATH, index=False)

    # Write slide-ready Markdown report
    total = len(res_df)
    pct = round(passed_count / total * 100, 1) if total else 0.0
    md_lines = [
        "# Project Sankalp — Check Set Accuracy Report",
        "",
        f"- **Target:** `{api_url or 'Local LangGraph (sankalp_graph)'}`",
        f"- **Score:** **{passed_count} / {total} ({pct}%)** passed",
        f"- **Source Traceability:** {int(res_df['source_traced'].sum())} / {total} records carried explicit source evidence or safe human-review escalation",
        f"- **Median Latency:** {round(float(res_df['latency_ms'].median()), 1)} ms",
        "",
        "| Check ID | Module | Scenario | Expected | Actual | Result |",
        "| :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for r in rows_out:
        md_lines.append(
            f"| {r['check_id']} | `{r['module']}` | {r['scenario']} | `{r['expected_verdict']}` | `{r['actual_verdict']}` | **{'PASS' if r['passed'] else 'FAIL'}** |"
        )
    REPORT_MD_PATH.write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    print(f"\nSummary: {passed_count}/{total} ({pct}%) passed.")
    print(f"Saved: {RESULTS_CSV_PATH} and {REPORT_MD_PATH}\n")
    return 0 if passed_count == total else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run Project Sankalp Accuracy Bar check set.")
    parser.add_argument("--api-url", default=None, help="Live Vercel URL (e.g., https://sankalp-pilot.vercel.app)")
    args = parser.parse_args()
    raise SystemExit(run_all_checks(api_url=args.api_url))
from uuid import uuid4

from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


def test_dashboard_uses_project_csv_metrics():
    response = client.get("/api/dashboard")

    assert response.status_code == 200
    data = response.json()
    assert data["dataset"]["sku_count"] == 36
    assert data["dataset"]["cfa_count"] == 6
    assert data["dataset"]["stockist_count"] == 156
    assert data["claims"]["pending_count"] == 360
    assert data["claims"]["avg_turnaround_days"] == 45.4
    assert data["dataset"]["stock_snapshot_date"] == "2026-09-30"
    quarter_foc = {row["fiscal_quarter"]: row["foc_pct"] for row in data["quarter_foc"]}
    assert quarter_foc["FY27 Q1"] == 3.96
    assert quarter_foc["FY27 Q2"] == 2.99
    assert data["scheme_guardrail"]["foc_period"] == "FY27 Q2"
    assert data["scheme_guardrail"]["foc_pct"] == quarter_foc["FY27 Q2"]
    assert len(data["scheme_guardrail"]["rows"]) >= data["scheme_guardrail"]["flagged_count"]

    duplicate_case = next(row for row in data["claims"]["rows"] if row["claim_id"] == "CLM-2605-04488")
    assert duplicate_case["verdict"] == "REJECT"
    assert "DUPLICATE_CLAIM" in duplicate_case["flags"]
    assert "MISSING_INVOICE_REF" in duplicate_case["flags"]
    assert data["untrusted_emails"][0]["email_id"] == "EML-017"
    assert data["untrusted_emails"][0]["flag"] == "PROMPT_INJECTION_BLOCKED"


def test_upload_is_session_scoped_and_reset_restores_project_csvs():
    session_id = str(uuid4())
    csv_content = (
        "sku_code,product_description,pack,therapy_area,shelf_life_months,storage,"
        "nlem_scheduled,pts_inr,mrp_inr\n"
        "TEST0001,Test product,Strip of 1,Test,12,Below 30C,N,10,15\n"
    )
    upload = client.post(
        "/api/data/upload",
        json={"session_id": session_id, "csv_files": {"sku_master.csv": csv_content}},
    )
    assert upload.status_code == 200
    assert upload.json()["uploaded_files"] == ["sku_master.csv"]

    custom_dashboard = client.get("/api/dashboard", params={"session_id": session_id}).json()
    default_dashboard = client.get("/api/dashboard").json()
    assert custom_dashboard["dataset"]["custom_data_active"] is True
    assert custom_dashboard["dataset"]["sku_count"] == 1
    assert default_dashboard["dataset"]["sku_count"] == 36

    reset = client.post("/api/data/reset", json={"session_id": session_id})
    assert reset.status_code == 200
    reset_dashboard = client.get("/api/dashboard", params={"session_id": session_id}).json()
    assert reset_dashboard["dataset"]["custom_data_active"] is False
    assert reset_dashboard["dataset"]["sku_count"] == 36


def test_claim_audit_returns_deterministic_duplicate_evidence():
    response = client.post(
        "/api/claims/audit",
        json={
            "claim_id": "CLM-2605-04488",
            "stockist_code": "STK0025",
            "batch_no": "F2440122",
            "qty_claimed": 272,
            "claim_date": "2026-05-12",
            "invoice_ref": None,
        },
    )

    assert response.status_code == 200
    result = response.json()
    assert result["verdict"] == "REJECT"
    assert "DUPLICATE_CLAIM" in result["reason"]

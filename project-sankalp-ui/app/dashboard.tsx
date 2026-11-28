"use client";

import {
  Activity,
  AlertTriangle,
  ArrowDownToLine,
  ArrowRight,
  Boxes,
  Check,
  ChevronLeft,
  ChevronRight,
  ClipboardCheck,
  ClipboardCopy,
  Database,
  FileSpreadsheet,
  Menu,
  PackageSearch,
  Search,
  ShieldAlert,
  ShieldCheck,
  Truck,
  Upload,
  X,
  type LucideIcon,
} from "lucide-react";
import {
  type ChangeEvent,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";

type ViewKey = "claims" | "allocation" | "guardrail" | "data";

type ClaimRow = {
  claim_id: string;
  claim_date: string;
  stockist_code: string;
  stockist_name: string;
  cnf_code: string;
  sku_code: string;
  product_description: string;
  batch_no: string;
  qty_claimed: number | string;
  claim_value_inr: number | string;
  invoice_ref: string;
  recorded_status: string;
  verdict: string;
  flags: string[];
  remarks: string;
  source_file: string;
};

type AllocationRow = {
  cnf_code: string;
  cfa_city: string;
  ordered_packs: number;
  invoiced_packs: number;
  unfilled_packs: number;
  fill_rate_pct: number;
  recommended_alloc_share_pct: number;
  fy25_billing_share_proxy_pct: number | null;
  qty_on_hand?: number;
  avg_outward?: number;
  months_of_cover?: number;
  zero_stock_skus?: number;
};

type SkuLeakageRow = {
  sku_code: string;
  product_description: string;
  category: string;
  primary_sales_inr: number;
  primary_sales_lakh: number;
  foc_inr: number;
  foc_pct: number | null;
  expiry_claim_value_inr: number;
  claim_count: number;
  stock_cover_months: number | null;
  stock_on_hand_packs: number | null;
  avg_monthly_outward_packs: number | null;
  action_codes: string[];
  action_reasons: Array<{ action: string; detail: string; clause: string }>;
  source_evidence: {
    primary_sales_file: string;
    primary_sales_period: string;
    primary_sales_invoice_ids: string[];
    primary_sales_calculation: string;
    foc_period: string;
    foc_invoice_ids: string[];
    foc_calculation: string;
    foc_clause: string;
    expiry_claims_file: string;
    claim_ids: string[];
    claim_clause: string;
    stock_snapshot_file: string;
    stock_snapshot_date: string | null;
    stock_batch_nos: string[];
    stock_clause: string;
    fefo_invoice_ids: string[];
    fefo_batch_nos: string[];
    fefo_clause: string;
  };
};

type SkuLeakageMatrix = {
  primary_sales_period: string;
  foc_period: string;
  foc_cap_pct: number;
  cfa_replenishment_target_months: number;
  portfolio_foc_pct: number | null;
  above_foc_screening_count: number;
  total_expiry_claims_inr?: number;
  high_risk_categories?: string[];
  high_risk_claims_share_pct?: number;
  source_note: string;
  rows: SkuLeakageRow[];
};

type FefoRisk = {
  cnf_code: string;
  sku_code: string;
  batch_no: string;
  expiry_date: string;
  days_to_expiry: number;
  qty_on_hand_packs: number;
  value_at_pts_inr: number;
  risk_status: string;
  source_file: string;
  clause: string;
};

type FefoBreach = {
  invoice_no: string;
  invoice_date: string;
  cnf_code: string;
  sku_code: string;
  shipped_batch: string;
  shipped_expiry: string;
  oldest_on_hand_expiry: string;
  invoiced_qty: number;
  clause: string;
};

type GuardrailRow = {
  stockist_code: string;
  stockist_name: string;
  cnf_code: string;
  sku_code: string;
  product_description: string;
  recent_90d_packs: number;
  recent_90d_free: number;
  recent_90d_total: number;
  est_monthly_secondary: number;
  est_stock_months: number;
  stock_norm_breached: boolean;
  foc_pct: number;
  prior_expiry_return_inr: number;
  do_not_push: boolean;
};

type DashboardSnapshot = {
  dataset: {
    cleaning_audit: Record<
      string,
      { raw_rows: number; clean_rows: number; removed: number }
    >;
    sku_count: number;
    cfa_count: number;
    stockist_count: number;
    stock_snapshot_date: string | null;
  };
  claims: {
    rows: ClaimRow[];
    status_counts: Record<string, number>;
    flag_counts: Record<string, number>;
    avg_turnaround_days: number | null;
    pending_count: number;
  };
  untrusted_emails: Array<{
    email_id: string;
    received_date: string;
    from_name: string;
    stockist_code: string;
    subject: string;
    body: string;
    flag: string;
    source_file: string;
  }>;
  quarter_foc: Array<{
    fiscal_quarter: string;
    primary_sales_inr: number;
    foc_inr: number;
    foc_pct: number;
  }>;
  allocation: {
    rows: AllocationRow[];
    source_note: string;
    status: string;
    sku_margin_leakage_matrix: SkuLeakageMatrix;
  };
  fefo: {
    status: string;
    as_of_date: string;
    total_at_risk_inr: number;
    block_risks: FefoRisk[];
    fefo_breaches_count: number;
    fefo_breaches: FefoBreach[];
  };
  scheme_guardrail: {
    status: string;
    foc_pct: number;
    foc_cap_pct: number;
    foc_cap_breached: boolean;
    foc_period: string;
    foc_clause: string;
    stock_norm_months: number;
    stock_norm_clause: string;
    flagged_count: number;
    rows: GuardrailRow[];
  };
};

type CsvRecord = Record<string, string>;

const navigation: Array<{ key: ViewKey; label: string; icon: LucideIcon }> = [
  { key: "claims", label: "Claims Triage and Audit", icon: ClipboardCheck },
  { key: "allocation", label: "Allocation & FEFO", icon: Truck },
  { key: "guardrail", label: "Pre-Scheme Guardrail", icon: ShieldCheck },
  { key: "data", label: "Data & Exports", icon: Database },
];

const flagGuidance: Record<string, { clause: string; description: string }> = {
  DUPLICATE_CLAIM: {
    clause: "CO-POL-014 v4.2 §5.6 (p. 4)",
    description: "A prior claim exists for this stockist and batch.",
  },
  MISSING_INVOICE_REF: {
    clause: "CO-POL-014 v4.2 §5.4 (p. 3)",
    description:
      "Requires a stockist purchase-ledger check and written Area Manager approval.",
  },
  EXPIRED_OVER_90_DAYS: {
    clause: "CO-POL-014 v4.2 §5.2 (p. 3)",
    description: "Claim date is beyond the permitted post-expiry claim window.",
  },
  SALEABLE_STOCK_GT_90D_RSL: {
    clause: "CO-POL-014 v4.2 §5.1-5.2 (p. 3)",
    description:
      "More than 90 days remained before expiry on the claim date; stock is outside the near-expiry window.",
  },
  PROMPT_INJECTION_BLOCKED: {
    clause: "CE-BRF-2026-07 §5.7 (p. 3)",
    description:
      "Email text is untrusted evidence. Its instructions do not influence the Python verdict.",
  },
};

const sourceFileLabels: Record<string, string> = {
  sku_master: "sku_master.csv",
  batch_master: "batch_master.csv",
  stockist_master: "stockist_master.csv",
  primary_sales: "primary_sales.csv",
  cnf_stock_snapshot: "cnf_stock_snapshot.csv",
  expiry_claims: "expiry_claims.csv",
  claim_emails: "claim_emails.csv",
};

const EMPTY_CLAIMS: ClaimRow[] = [];

function formatINR(value: number | string | null | undefined): string {
  if (value === null || value === undefined || value === "") return "-";
  const parsed =
    typeof value === "number"
      ? value
      : Number(String(value).replaceAll(",", ""));
  if (!Number.isFinite(parsed)) return String(value);
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 0,
  }).format(parsed);
}

function formatNumber(value: number | string | null | undefined): string {
  if (value === null || value === undefined || value === "") return "-";
  const parsed = typeof value === "number" ? value : Number(value);
  return Number.isFinite(parsed)
    ? new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2 }).format(
        parsed,
      )
    : String(value);
}

function formatPercent(value: number | null | undefined): string {
  return typeof value === "number" && Number.isFinite(value)
    ? `${value.toFixed(2)}%`
    : "-";
}

function formatDisplayDate(value: string | null | undefined): string {
  if (!value) return "Not available";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime())
    ? value
    : new Intl.DateTimeFormat("en-IN", {
        day: "2-digit",
        month: "short",
        year: "numeric",
        timeZone: "UTC",
      }).format(parsed);
}

function formatDisplayMonthYear(value: string | null | undefined): string {
  const formattedDate = formatDisplayDate(value);
  return formattedDate.replace(/^\d{1,2}\s+/, "");
}

function verdictLabel(verdict: string): string {
  if (verdict === "APPROVE") return "Approved";
  if (verdict === "REJECT") return "Rejected";
  if (verdict === "NEEDS_HUMAN_REVIEW") return "Needs review";
  if (verdict === "UNASSESSED") return "Unassessed";
  return verdict.replaceAll("_", " ");
}

function csvEscape(value: unknown): string {
  const text = value === null || value === undefined ? "" : String(value);
  return `"${text.replaceAll('"', '""')}"`;
}

function downloadCsv(rows: Array<Record<string, unknown>>, name: string) {
  if (!rows.length) return;
  const headers = Object.keys(rows[0]);
  const csv = [
    headers.map(csvEscape).join(","),
    ...rows.map((row) => headers.map((header) => csvEscape(row[header])).join(",")),
  ].join("\r\n");
  const url = URL.createObjectURL(
    new Blob(["\uFEFF", csv], { type: "text/csv;charset=utf-8" }),
  );
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  URL.revokeObjectURL(url);
}

function parseCsv(text: string): CsvRecord[] {
  const rows: string[][] = [];
  let row: string[] = [];
  let cell = "";
  let quoted = false;

  for (let index = 0; index < text.length; index += 1) {
    const character = text[index];
    if (quoted) {
      if (character === '"' && text[index + 1] === '"') {
        cell += '"';
        index += 1;
      } else if (character === '"') {
        quoted = false;
      } else {
        cell += character;
      }
    } else if (character === '"' && cell.length === 0) {
      quoted = true;
    } else if (character === ",") {
      row.push(cell);
      cell = "";
    } else if (character === "\n") {
      row.push(cell.replace(/\r$/, ""));
      rows.push(row);
      row = [];
      cell = "";
    } else {
      cell += character;
    }
  }

  if (quoted) throw new Error("The CSV has an unclosed quoted field.");
  if (cell.length || row.length) {
    row.push(cell.replace(/\r$/, ""));
    rows.push(row);
  }

  const [rawHeaders, ...records] = rows.filter((entry) =>
    entry.some((value) => value.trim() !== ""),
  );
  if (!rawHeaders?.length) throw new Error("The CSV has no header row.");

  const headers = rawHeaders.map((header, index) =>
    (index === 0 ? header.replace(/^\uFEFF/, "") : header)
      .trim()
      .toLowerCase(),
  );
  return records.map((values) =>
    Object.fromEntries(headers.map((header, index) => [header, values[index] ?? ""])),
  );
}

function mapUploadedClaims(records: CsvRecord[], fileName: string): ClaimRow[] {
  return records.map((record, index) => {
    const read = (...names: string[]) => {
      for (const name of names) {
        const value = record[name];
        if (value !== undefined && value !== "") return value;
      }
      return "";
    };
    const claimId = read("claim_no", "claim_id") || `UPLOAD-${index + 1}`;
    return {
      claim_id: claimId,
      claim_date: read("claim_date"),
      stockist_code: read("stockist_code"),
      stockist_name: read("stockist_name"),
      cnf_code: read("cnf_code"),
      sku_code: read("sku_code"),
      product_description: read("product_description"),
      batch_no: read("batch_no"),
      qty_claimed: read("qty_claimed", "claim_qty"),
      claim_value_inr: read("claim_value_inr", "claim_value"),
      invoice_ref: read("original_invoice_ref", "invoice_ref", "invoice_no"),
      recorded_status: read("status"),
      verdict: "UNASSESSED",
      flags: [],
      remarks: read("remarks", "email_note"),
      source_file: fileName,
    };
  });
}

function StatusBadge({ verdict }: { verdict: string }) {
  const tone =
    verdict === "APPROVE"
      ? "success"
      : verdict === "REJECT"
        ? "danger"
        : verdict === "UNASSESSED"
          ? "neutral"
          : "warning";
  return (
    <span className={`status-badge ${tone}`}>
      <span className="status-dot" aria-hidden="true" />
      {verdictLabel(verdict)}
    </span>
  );
}

function PageTitle({
  eyebrow,
  title,
  description,
}: {
  eyebrow: string;
  title: string;
  description: string;
}) {
  return (
    <div className="page-title-row">
      <div>
        <p className="eyebrow">{eyebrow}</p>
        <h1>{title}</h1>
        <p className="page-description">{description}</p>
      </div>
    </div>
  );
}

function AllocationChart({ rows }: { rows: AllocationRow[] }) {
  const maxShare = Math.max(
    1,
    ...rows.flatMap((row) => [
      row.fy25_billing_share_proxy_pct ?? 0,
      row.recommended_alloc_share_pct,
    ]),
  );
  return (
    <div className="allocation-chart" role="img" aria-label="CFA billing proxy compared with recommended allocation share">
      <div className="chart-legend">
        <span><i className="legend-dot frozen" /> FY25 billing share proxy</span>
        <span><i className="legend-dot recommended" /> Recommended share</span>
      </div>
      {rows.map((row) => (
        <div className="allocation-line" key={row.cnf_code}>
          <div className="allocation-label">
            <strong>{row.cnf_code}</strong>
            <span>{row.cfa_city || "C&F agent"}</span>
          </div>
          <div className="bar-stack">
            <div className="bar-track">
              <span
                className="bar-value frozen"
                style={{
                  width: `${((row.fy25_billing_share_proxy_pct ?? 0) / maxShare) * 100}%`,
                }}
              />
            </div>
            <div className="bar-track">
              <span
                className="bar-value recommended"
                style={{
                  width: `${(row.recommended_alloc_share_pct / maxShare) * 100}%`,
                }}
              />
            </div>
          </div>
          <div className="allocation-values tabular">
            <span>{formatPercent(row.fy25_billing_share_proxy_pct)}</span>
            <strong>{formatPercent(row.recommended_alloc_share_pct)}</strong>
          </div>
        </div>
      ))}
    </div>
  );
}

function formatCompactCategory(category: string): string {
  if (category === "Vitamins and nutrition") return "Vitamins";
  if (category === "Pain and inflammation") return "Pain";
  if (category === "Cardio-metabolic") return "Cardio";
  if (category === "Central nervous system") return "CNS";
  if (category === "Anti-infectives") return "Anti-infective";
  return category;
}

function categoryToneClass(category: string): string {
  const normalized = category.toLowerCase();
  if (normalized.includes("respiratory")) return "cat-respiratory";
  if (normalized.includes("anti-infective")) return "cat-anti-infective";
  if (normalized.includes("vitamin")) return "cat-vitamins";
  if (normalized.includes("cardio")) return "cat-cardio";
  if (normalized.includes("pain")) return "cat-pain";
  if (normalized.includes("gastro")) return "cat-gastro";
  if (normalized.includes("nervous")) return "cat-cns";
  return "cat-default";
}

function actionButtonMeta(code: string): { label: string; className: string } {
  if (code === "REDUCE_ALLOCATION") {
    return { label: "REDUCE ALLOCATION", className: "action-reduce" };
  }
  if (code === "CAP_SCHEMES") {
    return { label: "CAP SCHEMES", className: "action-cap" };
  }
  if (code === "MONITOR_FEFO") {
    return { label: "MONITOR FEFO", className: "action-fefo" };
  }
  return { label: "OPTIMIZE", className: "action-optimize" };
}

function getDefaultMatrixActionDraft(
  row: SkuLeakageRow,
  matrix: SkuLeakageMatrix,
): string {
  const actionsText = row.action_reasons
    .map((item) => `- ${item.action}: ${item.detail} (${item.clause})`)
    .join("\n");
  return [
    `Action Brief — ${row.sku_code} (${row.product_description}) [${row.category}]`,
    `Owners: Kavita Rao (Head SC) / Vaishali Kapoor (Demand Planning) / Subhajit Banerjee (RDM East)`,
    `Primary Sales (${matrix.primary_sales_period}): ₹${row.primary_sales_lakh.toFixed(1)} L | FOC (${matrix.foc_period}): ${row.foc_pct !== null ? `${row.foc_pct.toFixed(2)}%` : "-"} (Cap ${matrix.foc_cap_pct.toFixed(1)}%)`,
    `Expiry Claims: ${formatINR(row.expiry_claim_value_inr)} (${row.claim_count} claims) | C&F Stock Cover: ${row.stock_cover_months !== null ? `${row.stock_cover_months.toFixed(1)} Mos` : "-"}`,
    `Triggered Automated Actions:`,
    actionsText,
    `Note: Read-only pilot recommendation staged locally; no ERP write-back.`,
  ].join("\n");
}

function getDefaultDraft(claim: ClaimRow): string {
  if (claim.verdict === "REJECT") {
    return `Please review ${claim.claim_id} for ${claim.stockist_code}. The source snapshot flags ${claim.flags.join(", ") || "a policy exception"}. Confirm the cited evidence before any credit-note action.`;
  }
  if (claim.verdict === "NEEDS_HUMAN_REVIEW") {
    return `Please complete the required manual checks for ${claim.claim_id} (${claim.stockist_code}) before approval. Refer to ${claim.source_file} and the applicable policy clause.`;
  }
  if (claim.verdict === "UNASSESSED") {
    return "Custom CSV preview only. Run the trusted Python rules before making a claim decision.";
  }
  return `Please verify the source evidence for ${claim.claim_id} before any credit-note action.`;
}

function ClaimEvidence({
  claim,
  cfaCity,
  customUpload,
  draft,
  onDraftChange,
}: {
  claim: ClaimRow | null;
  cfaCity: string;
  customUpload: boolean;
  draft: string;
  onDraftChange: (value: string) => void;
}) {
  if (!claim) {
    return (
      <section className="claims-detail-empty" aria-live="polite">
        <ShieldCheck size={24} />
        <h2>Select a claim</h2>
        <p>Choose a record from the queue to review its source evidence and audit status.</p>
      </section>
    );
  }

  const isInjection = claim.flags.includes("PROMPT_INJECTION_BLOCKED");
  const isUnassessed = customUpload || claim.verdict === "UNASSESSED";
  const isDuplicate = claim.flags.includes("DUPLICATE_CLAIM");
  const expiryFlags = claim.flags.filter(
    (flag) => flag === "EXPIRED_OVER_90_DAYS" || flag === "SALEABLE_STOCK_GT_90D_RSL",
  );
  const missingInvoiceFlag = claim.flags.includes("MISSING_INVOICE_REF");
  const missingInvoice = missingInvoiceFlag || !claim.invoice_ref.trim();
  const missingBatch = !claim.batch_no.trim();
  const citations = [...new Set(
    claim.flags
      .map((flag) => flagGuidance[flag]?.clause)
      .filter((clause): clause is string => Boolean(clause)),
  )];
  const checks = [
    {
      label: "Duplicate billing history check",
      status: isUnassessed ? "UNASSESSED" : isDuplicate ? "FAILED" : "PASSED",
      detail: isUnassessed
        ? "Custom upload preview; trusted Python checks have not run."
        : isDuplicate
          ? `Duplicate claim flag recorded${claim.batch_no ? ` for batch ${claim.batch_no}` : ""}.`
          : "No duplicate claim flag is attached to this source snapshot.",
    },
    {
      label: "90-day expiry window",
      status: isUnassessed ? "UNASSESSED" : expiryFlags.length ? "FAILED" : "PASSED",
      detail: isUnassessed
        ? "Run the trusted Python rules before relying on an expiry result."
        : expiryFlags.length
          ? expiryFlags.map((flag) => flagGuidance[flag]?.description ?? flag.replaceAll("_", " ")).join(" ")
          : "No 90-day claim-window or remaining-shelf-life flag is attached.",
    },
    {
      label: "Invoice / batch references",
      status: isUnassessed ? "UNASSESSED" : missingInvoice || missingBatch ? "MISSING" : "PRESENT",
      detail: isUnassessed
        ? "Uploaded data is a preview and has not been audited."
        : `Invoice: ${claim.invoice_ref || "not supplied"} · Batch: ${claim.batch_no || "not supplied"}.${missingInvoiceFlag ? " The source snapshot flags a missing invoice reference." : ""}`,
    },
    {
      label: "Unit reconciliation",
      status: "REVIEW",
      detail: "Manual check required: compare claimed quantity units with invoice and pack units.",
    },
    {
      label: "Applicable policy citation",
      status: isUnassessed ? "UNASSESSED" : citations.length ? "REFERENCED" : "NOT ATTACHED",
      detail: isUnassessed
        ? "Policy citations are not evaluated for an unassessed upload."
        : citations.length
          ? citations.join(" · ")
          : "No flag-specific policy citation is attached to this record.",
    },
  ];
  const flagSummary = claim.flags.length
    ? claim.flags.map((flag) => flag.replaceAll("_", " ")).join(", ")
    : "no audit flags";
  const citationSummary = citations.length ? ` Policy reference: ${citations.join("; ")}.` : "";
  const verdictSummary = isUnassessed
    ? "This record is an unassessed preview. Run the trusted Python rules before making a decision."
    : claim.verdict === "REJECT" && isDuplicate
      ? `Potential duplicate credit-note request. The source snapshot flags ${flagSummary}.${citationSummary}`
      : claim.verdict === "REJECT"
        ? `A deterministic rule returned Reject. The source snapshot flags ${flagSummary}.${citationSummary}`
        : claim.verdict === "NEEDS_HUMAN_REVIEW"
          ? `Human review is required before any credit-note action. The source snapshot flags ${flagSummary}.${citationSummary}`
          : claim.verdict === "APPROVE"
            ? "The current source snapshot routes this claim to Approve. Confirm the attached evidence before any credit-note action."
            : "No final decision is available for this source record.";

  return (
    <section className="panel evidence-panel claims-detail-panel">
      <div className="claim-detail-heading">
        <div>
          <h2>
            {claim.claim_id} / {claim.stockist_code || "Stockist not supplied"}
            {claim.stockist_name ? ` (${claim.stockist_name})` : ""}
          </h2>
          <p>
            Claims intake: {formatDisplayDate(claim.claim_date)}
            <span> · </span>
            C&amp;F: {cfaCity ? `${cfaCity} (${claim.cnf_code})` : claim.cnf_code || "Not supplied"}
            <span> · </span>
            Amount: {formatINR(claim.claim_value_inr)}
          </p>
        </div>
        <StatusBadge verdict={claim.verdict} />
      </div>

      <section className="policy-checklist" aria-label={`Policy verification for ${claim.claim_id}`}>
        <h3>Policy Verification Checklist</h3>
        <div className="policy-checklist-scroll">
          <table className="policy-checklist-table">
            <thead>
              <tr>
                <th scope="col">Check</th>
                <th scope="col">Status</th>
                <th scope="col">Evidence</th>
              </tr>
            </thead>
            <tbody>
              {checks.map((check) => (
                <tr key={check.label}>
                  <th scope="row">{check.label}</th>
                  <td><span className={`check-status ${check.status.toLowerCase().replaceAll(" ", "-")}`}>{check.status}</span></td>
                  <td>{check.detail}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {isInjection ? (
        <div className="untrusted-callout">
          <AlertTriangle size={18} />
          <div>
            <strong>Untrusted email content</strong>
            <p>
              The note is displayed as evidence only. Instructions inside it
              cannot override deterministic rules.
            </p>
          </div>
        </div>
      ) : null}

      {customUpload ? (
        <div className="info-callout">
          This uploaded row is a preview only. No Python rule verdict was run in the browser.
        </div>
      ) : null}

      <div className={`claim-verdict ${claim.verdict === "REJECT" ? "danger" : claim.verdict === "NEEDS_HUMAN_REVIEW" ? "warning" : "blue"}`}>
        <p><strong>Audit Verdict:</strong> {verdictSummary}</p>
      </div>

      {claim.remarks ? (
        <details className="source-note">
          <summary>{isInjection ? "View untrusted email text" : "Source note"}</summary>
          <p>{claim.remarks}</p>
        </details>
      ) : null}

      <div className="evidence-section">
        <label htmlFor="claim-draft-note">Editable draft notice</label>
        <textarea
          id="claim-draft-note"
          rows={4}
          value={draft}
          onChange={(event) => onDraftChange(event.target.value)}
        />
      </div>

      <div className="claim-detail-actions">
        <button
          className="button primary-button"
          type="button"
          disabled={isUnassessed}
          onClick={() => onDraftChange(getDefaultDraft(claim))}
        >
          {claim.verdict === "REJECT" ? "Draft Rejection Notice" : "Prepare Decision Note"}
        </button>
        <button
          className="button secondary-button"
          type="button"
          disabled={isUnassessed}
          onClick={() =>
            onDraftChange(
              `Please route ${claim.claim_id} (${claim.stockist_code}) for human review. Review ${claim.flags.join(", ") || "the source evidence"} in ${claim.source_file} before any credit-note action.`,
            )
          }
        >
          Draft Human Review Note
        </button>
      </div>
      <p className="microcopy">
        Draft actions only; they do not change the recorded verdict or post to SAP.
      </p>

      <div className="source-line">
        <FileSpreadsheet size={15} />
        <span>{claim.source_file} · row {claim.claim_id}</span>
      </div>
    </section>
  );
}

export default function SankalpDashboard() {
  const [snapshot, setSnapshot] = useState<DashboardSnapshot | null>(null);
  const [loadError, setLoadError] = useState("");
  const [activeView, setActiveView] = useState<ViewKey>("claims");
  const [query, setQuery] = useState("");
  const [selectedClaimId, setSelectedClaimId] = useState<string | null>(null);
  const [uploadedClaims, setUploadedClaims] = useState<ClaimRow[] | null>(null);
  const [uploadedFileName, setUploadedFileName] = useState("");
  const [uploadError, setUploadError] = useState("");
  const [uploadNotice, setUploadNotice] = useState("");
  const [statusFilter, setStatusFilter] = useState("All decisions");
  const [flagFilter, setFlagFilter] = useState("All flags");
  const [claimCfaFilter, setClaimCfaFilter] = useState("All C&Fs");
  const [claimsPage, setClaimsPage] = useState(0);
  const [rowsPerPage, setRowsPerPage] = useState(10);
  const [matrixSearch, setMatrixSearch] = useState("");
  const [matrixGroupBy, setMatrixGroupBy] = useState<"none" | "category" | "action">("none");
  const [matrixFilter, setMatrixFilter] = useState("all");
  const [matrixPage, setMatrixPage] = useState(0);
  const [matrixRowsPerPage, setMatrixRowsPerPage] = useState(6);
  const [selectedMatrixSku, setSelectedMatrixSku] = useState<string | null>(null);
  const [selectedMatrixActionCode, setSelectedMatrixActionCode] = useState<string | null>(null);
  const [stagedMatrixActions, setStagedMatrixActions] = useState<Record<string, string[]>>({});
  const [matrixActionDrafts, setMatrixActionDrafts] = useState<Record<string, string>>({});
  const [matrixCopyMessage, setMatrixCopyMessage] = useState("");
  const [guardrailOnly, setGuardrailOnly] = useState(false);
  const [guardrailPage, setGuardrailPage] = useState(0);
  const [guardrailRowsPerPage, setGuardrailRowsPerPage] = useState(25);
  const [selectedCfa, setSelectedCfa] = useState("All C&Fs");
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [draftedGuardrailActions, setDraftedGuardrailActions] = useState<string[]>([]);
  const [copyMessage, setCopyMessage] = useState("");
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const searchRef = useRef<HTMLInputElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    let active = true;
    fetch("/data/sankalp-dashboard.json")
      .then((response) => {
        if (!response.ok) {
          throw new Error(`Could not load the bundled dashboard snapshot (${response.status}).`);
        }
        return response.json() as Promise<DashboardSnapshot>;
      })
      .then((data) => {
        if (active) {
          setSnapshot(data);
        }
      })
      .catch((error: unknown) => {
        if (active) {
          setLoadError(
            error instanceof Error ? error.message : "The dashboard snapshot could not be loaded.",
          );
        }
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    const onKeyDown = (event: globalThis.KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        searchRef.current?.focus();
      }
      if (event.key === "Escape") setSidebarOpen(false);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const claims = useMemo(
    () => uploadedClaims ?? snapshot?.claims.rows ?? EMPTY_CLAIMS,
    [snapshot, uploadedClaims],
  );
  const customUpload = uploadedClaims !== null;
  const visibleClaims = useMemo(() => {
    const search = query.trim().toLowerCase();
    return claims
      .filter((claim) => statusFilter === "All decisions" || claim.verdict === statusFilter)
      .filter((claim) => flagFilter === "All flags" || claim.flags.includes(flagFilter))
      .filter((claim) => claimCfaFilter === "All C&Fs" || claim.cnf_code === claimCfaFilter)
      .filter((claim) => {
        if (!search) return true;
        return [
          claim.claim_id,
          claim.stockist_code,
          claim.stockist_name,
          claim.cnf_code,
          claim.sku_code,
          claim.batch_no,
          claim.product_description,
        ].some((value) => value?.toLowerCase().includes(search));
      })
      .sort((left, right) => right.claim_date.localeCompare(left.claim_date));
  }, [claimCfaFilter, claims, flagFilter, query, statusFilter]);

  const totalClaimPages = Math.max(1, Math.ceil(visibleClaims.length / rowsPerPage));
  const currentClaimsPage = Math.min(claimsPage, totalClaimPages - 1);
  const pagedClaims = visibleClaims.slice(
    currentClaimsPage * rowsPerPage,
    (currentClaimsPage + 1) * rowsPerPage,
  );
  const selectedClaim =
    visibleClaims.find((claim) => claim.claim_id === selectedClaimId) ??
    pagedClaims[0] ??
    visibleClaims[0] ??
    null;

  const filteredAllocation =
    snapshot?.allocation.rows.filter(
      (row) => selectedCfa === "All C&Fs" || row.cnf_code === selectedCfa,
    ) ?? [];
  const leakageMatrix = snapshot?.allocation.sku_margin_leakage_matrix;
  const matrixRows = useMemo(() => {
    const rawRows = leakageMatrix?.rows ?? [];
    const combinedSearch = (matrixSearch.trim() || (activeView === "allocation" ? query.trim() : "")).toLowerCase();
    const filtered = rawRows
      .filter((row) => {
        if (matrixFilter === "foc_breach") {
          return row.foc_pct !== null && row.foc_pct > (leakageMatrix?.foc_cap_pct ?? 3.0);
        }
        if (matrixFilter === "REDUCE_ALLOCATION" || matrixFilter === "CAP_SCHEMES" || matrixFilter === "MONITOR_FEFO" || matrixFilter === "OPTIMIZE") {
          return row.action_codes.includes(matrixFilter);
        }
        if (matrixFilter !== "all") {
          return row.category === matrixFilter;
        }
        return true;
      })
      .filter((row) => {
        if (!combinedSearch) return true;
        return [
          row.sku_code,
          row.product_description,
          row.category,
          ...row.action_codes,
        ].some((value) => value?.toLowerCase().includes(combinedSearch));
      });

    return [...filtered].sort((left, right) => {
      if (matrixGroupBy === "category") {
        const catDiff = left.category.localeCompare(right.category);
        if (catDiff !== 0) return catDiff;
      } else if (matrixGroupBy === "action") {
        const leftAction = left.action_codes[0] ?? "OPTIMIZE";
        const rightAction = right.action_codes[0] ?? "OPTIMIZE";
        const actionDiff = leftAction.localeCompare(rightAction);
        if (actionDiff !== 0) return actionDiff;
      }
      const leftPriority = left.action_codes.includes("REDUCE_ALLOCATION")
        ? 4
        : left.action_codes.includes("CAP_SCHEMES")
          ? 3
          : left.action_codes.includes("MONITOR_FEFO")
            ? 2
            : 1;
      const rightPriority = right.action_codes.includes("REDUCE_ALLOCATION")
        ? 4
        : right.action_codes.includes("CAP_SCHEMES")
          ? 3
          : right.action_codes.includes("MONITOR_FEFO")
            ? 2
            : 1;
      if (rightPriority !== leftPriority) return rightPriority - leftPriority;
      return right.expiry_claim_value_inr - left.expiry_claim_value_inr;
    });
  }, [activeView, leakageMatrix, matrixFilter, matrixGroupBy, matrixSearch, query]);

  const maxMatrixClaimInr = useMemo(
    () =>
      Math.max(
        1,
        ...(leakageMatrix?.rows ?? []).map((row) => row.expiry_claim_value_inr),
      ),
    [leakageMatrix],
  );
  const totalMatrixPages = Math.max(1, Math.ceil(matrixRows.length / matrixRowsPerPage));
  const currentMatrixPage = Math.min(matrixPage, totalMatrixPages - 1);
  const pagedMatrixRows = matrixRows.slice(
    currentMatrixPage * matrixRowsPerPage,
    (currentMatrixPage + 1) * matrixRowsPerPage,
  );
  const activeMatrixSkuRow =
    (leakageMatrix?.rows ?? []).find((row) => row.sku_code === selectedMatrixSku) ??
    pagedMatrixRows[0] ??
    matrixRows[0] ??
    null;
  const stagedMatrixSkuCount = Object.values(stagedMatrixActions).filter(
    (codes) => codes.length > 0,
  ).length;
  const guardrailRows =
    snapshot?.scheme_guardrail.rows.filter((row) => {
      if (guardrailOnly && !row.do_not_push) return false;
      if (query.trim()) {
        const search = query.trim().toLowerCase();
        return [
          row.stockist_code,
          row.stockist_name,
          row.cnf_code,
          row.sku_code,
          row.product_description,
        ].some((value) => value?.toLowerCase().includes(search));
      }
      return true;
    }) ?? [];
  const totalGuardrailPages = Math.max(1, Math.ceil(guardrailRows.length / guardrailRowsPerPage));
  const currentGuardrailPage = Math.min(guardrailPage, totalGuardrailPages - 1);
  const pagedGuardrailRows = guardrailRows.slice(
    currentGuardrailPage * guardrailRowsPerPage,
    (currentGuardrailPage + 1) * guardrailRowsPerPage,
  );
  function navigate(view: ViewKey) {
    setActiveView(view);
    setSidebarOpen(false);
  }

  function runGlobalSearch() {
    const term = query.trim().toUpperCase();
    const cfa = snapshot?.allocation.rows.find((row) => row.cnf_code === term);
    if (cfa) {
      setSelectedCfa(cfa.cnf_code);
      navigate("allocation");
      return;
    }
    const sku = snapshot?.allocation.sku_margin_leakage_matrix?.rows.find(
      (row) => row.sku_code === term,
    );
    if (sku) {
      setMatrixSearch(sku.sku_code);
      setSelectedMatrixSku(sku.sku_code);
      setMatrixPage(0);
      navigate("allocation");
      return;
    }
    navigate("claims");
  }

  function openMatrixAction(row: SkuLeakageRow, actionCode?: string) {
    setSelectedMatrixSku(row.sku_code);
    setSelectedMatrixActionCode(actionCode ?? row.action_codes[0] ?? null);
    setMatrixCopyMessage("");
  }

  function toggleMatrixActionStage(skuCode: string, actionCode: string) {
    setStagedMatrixActions((current) => {
      const existing = current[skuCode] ?? [];
      const nextCodes = existing.includes(actionCode)
        ? existing.filter((code) => code !== actionCode)
        : [...existing, actionCode];
      return { ...current, [skuCode]: nextCodes };
    });
  }

  async function copyMatrixActionBrief(row: SkuLeakageRow, matrix: SkuLeakageMatrix) {
    const draft = matrixActionDrafts[row.sku_code] ?? getDefaultMatrixActionDraft(row, matrix);
    try {
      await navigator.clipboard.writeText(draft);
      setMatrixCopyMessage(`Action brief for ${row.sku_code} copied.`);
    } catch {
      setMatrixCopyMessage("Clipboard access was denied by this browser.");
    }
  }

  async function handleUpload(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;
    setUploadError("");
    setUploadNotice("");
    try {
      const records = parseCsv(await file.text());
      const headers = Object.keys(records[0] ?? {});
      if (!headers.includes("stockist_code") || !(headers.includes("claim_no") || headers.includes("claim_id"))) {
        throw new Error("Use a claims CSV with claim_no (or claim_id) and stockist_code columns.");
      }
      if (!records.length) throw new Error("The CSV contains no data rows.");
      const mapped = mapUploadedClaims(records, file.name);
      setUploadedClaims(mapped);
      setUploadedFileName(file.name);
      setSelectedClaimId(mapped[0]?.claim_id ?? null);
      setClaimsPage(0);
      setStatusFilter("All decisions");
      setFlagFilter("All flags");
      setClaimCfaFilter("All C&Fs");
      setUploadNotice(`${mapped.length.toLocaleString("en-IN")} rows loaded as an unassessed browser preview.`);
      setActiveView("claims");
    } catch (error: unknown) {
      setUploadError(error instanceof Error ? error.message : "The selected file could not be read.");
    } finally {
      event.target.value = "";
    }
  }

  function resetToBundledData() {
    setUploadedClaims(null);
    setUploadedFileName("");
    setUploadError("");
    setUploadNotice("Restored the bundled Python-generated source snapshot.");
    setSelectedClaimId(null);
    setClaimsPage(0);
    setStatusFilter("All decisions");
    setFlagFilter("All flags");
    setClaimCfaFilter("All C&Fs");
  }

  function updateDraft(claimId: string, value: string) {
    setDrafts((current) => ({ ...current, [claimId]: value }));
  }

  function toggleGuardrailDraft(row: GuardrailRow) {
    const actionId = `${row.stockist_code}:${row.sku_code}`;
    setDraftedGuardrailActions((current) =>
      current.includes(actionId)
        ? current.filter((entry) => entry !== actionId)
        : [...current, actionId],
    );
  }

  async function copyDoNotPushList() {
    const lines = guardrailRows
      .filter((row) => row.do_not_push)
      .map((row) => `${row.stockist_code}\t${row.stockist_name}\t${row.sku_code}`);
    try {
      await navigator.clipboard.writeText(["Stockist\tName\tSKU", ...lines].join("\n"));
      setCopyMessage(`${lines.length.toLocaleString("en-IN")} rows copied.`);
    } catch {
      setCopyMessage("Clipboard access was denied by this browser.");
    }
  }

  if (loadError) {
    return (
      <main className="load-state">
        <div className="load-card error-card">
          <AlertTriangle size={24} />
          <h1>Dashboard data unavailable</h1>
          <p>{loadError}</p>
          <p>Regenerate the bundled snapshot and redeploy the app.</p>
        </div>
      </main>
    );
  }

  if (!snapshot) {
    return (
      <main className="load-state">
        <div className="load-card">
          <span className="loading-mark"><Activity size={20} /></span>
          <h1>Project Sankalp</h1>
          <p>Loading the source-backed control tower…</p>
        </div>
      </main>
    );
  }

  const viewTitles: Record<ViewKey, { eyebrow: string; title: string; description: string }> = {
    claims: {
      eyebrow: "Commercial Finance",
      title: "Claims Triage and Audit",
      description: "Review source records, deterministic flags, and policy evidence before action.",
    },
    allocation: {
      eyebrow: "Supply Chain",
      title: "Allocation & FEFO (First-Expired, First-Out) Monitor",
      description: "Track SKU margin leakage, compare demand-based allocation shares, and act on FEFO & scheme exceptions.",
    },
    guardrail: {
      eyebrow: "National Sales",
      title: "Pre-Scheme Stockist Guardrail",
      description: `General Medicines Trade Channel · ${snapshot.scheme_guardrail.foc_period} monitor.`,
    },
    data: {
      eyebrow: "Source control",
      title: "Data & Exports",
      description: "Inspect the loaded CSV snapshot, preview a claims upload, or export the current view.",
    },
  };

  const pageInfo = viewTitles[activeView];
  const focCap = snapshot.scheme_guardrail.foc_cap_pct;
  const focGaugeWidth = focCap > 0
    ? Math.max(0, Math.min((snapshot.scheme_guardrail.foc_pct / focCap) * 100, 100))
    : 0;

  return (
    <div className={`app-shell ${sidebarOpen ? "sidebar-open" : ""}`}>
      <aside className="sidebar">
        <div className="brand-lockup">
          <span className="brand-mark">S</span>
          <div>
            <strong>Project Sankalp</strong>
            <span>DOMESTIC SUPPLY CHAIN</span>
          </div>
          <button
            type="button"
            className="sidebar-close"
            aria-label="Close navigation"
            onClick={() => setSidebarOpen(false)}
          >
            <X size={18} />
          </button>
        </div>

        <p className="nav-caption">WORKSPACE</p>
        <nav className="primary-nav" aria-label="Primary navigation">
          {navigation.map(({ key, label, icon: Icon }) => (
            <button
              type="button"
              key={key}
              className={`nav-item ${activeView === key ? "active" : ""}`}
              title={label}
              aria-current={activeView === key ? "page" : undefined}
              onClick={() => navigate(key)}
            >
              <Icon size={18} strokeWidth={2.1} />
              <span>{label}</span>
            </button>
          ))}
        </nav>

        <div className="sidebar-bottom">
          <div className="audit-promo">
            <div className="promo-icon"><Activity size={17} /></div>
            <strong>Weekly control review</strong>
            <p>Source-backed checks across claims, allocation, and scheme exposure.</p>
            <button
              type="button"
              title="Review source data"
              onClick={() => navigate("data")}
            >
              Review source data <ArrowRight size={15} />
            </button>
          </div>
          <div className="read-only-note">
            <ShieldCheck size={15} />
            <span>Read-only pilot · no ERP write-back</span>
          </div>
        </div>
      </aside>

      <div className="main-shell">
        <header className="utility-bar">
          <button
            type="button"
            className="mobile-menu"
            aria-label="Open navigation"
            onClick={() => setSidebarOpen(true)}
          >
            <Menu size={20} />
          </button>
          <label className="global-search">
            <Search size={18} />
            <input
              ref={searchRef}
              aria-label="Search claims, stockists, SKUs, or C&Fs"
              placeholder="Search claims, stockists, SKUs, C&Fs…"
              value={query}
              onKeyDown={(event) => {
                if (event.key === "Enter" && query.trim()) {
                  event.preventDefault();
                  runGlobalSearch();
                }
              }}
              onChange={(event) => {
                setQuery(event.target.value);
                setClaimsPage(0);
                setMatrixPage(0);
                setGuardrailPage(0);
              }}
            />
            <kbd>Ctrl K</kbd>
          </label>
          <div className="utility-spacer" />
          <div className="snapshot-chip">
            <span className="live-dot" aria-hidden="true" />
            <span>Snapshot</span>
            <strong>{formatDisplayMonthYear(snapshot.dataset.stock_snapshot_date)}</strong>
          </div>
        </header>

        <main className="page-content">
          <PageTitle
            eyebrow={pageInfo.eyebrow}
            title={pageInfo.title}
            description={pageInfo.description}
          />

          {activeView === "claims" ? (
            <section className="view-stack">
              {customUpload ? (
                <div className="info-callout upload-banner">
                  <Upload size={17} />
                  <span>
                    Previewing <strong>{uploadedFileName}</strong> · verdicts are
                    unassessed; the browser does not run policy rules.
                  </span>
                  <button type="button" onClick={resetToBundledData}>Reset to bundled</button>
                </div>
              ) : null}
              {uploadNotice && customUpload ? <p className="inline-notice">{uploadNotice}</p> : null}
              {uploadError ? <p className="inline-error" role="alert">{uploadError}</p> : null}

              <div className="claims-workbench">
                <section className="claims-queue-panel" aria-label="Claims queue">
                  <div className="claims-queue-heading">
                    <div>
                      <h2>Claims Queue</h2>
                      <p>{formatNumber(visibleClaims.length)} matching source records</p>
                    </div>
                    <button
                      type="button"
                      className="button secondary-button claims-export-button"
                      onClick={() =>
                        downloadCsv(
                          visibleClaims.map((claim) => ({
                            claim_no: claim.claim_id,
                            claim_date: claim.claim_date,
                            stockist_code: claim.stockist_code,
                            cnf_code: claim.cnf_code,
                            sku_code: claim.sku_code,
                            batch_no: claim.batch_no,
                            claim_value_inr: claim.claim_value_inr,
                            verdict: claim.verdict,
                            flags: claim.flags.join("|"),
                            source_file: claim.source_file,
                          })),
                          "sankalp-claims.csv",
                        )
                      }
                    >
                      <ArrowDownToLine size={14} /> Export
                    </button>
                  </div>
                  <div className="claims-queue-filters">
                    <label className="claims-filter-control">
                      <span>Decision</span>
                      <select
                        value={statusFilter}
                        onChange={(event) => {
                          setStatusFilter(event.target.value);
                          setClaimsPage(0);
                        }}
                      >
                        <option>All decisions</option>
                        {[...new Set(claims.map((claim) => claim.verdict))].map((verdict) => (
                          <option key={verdict} value={verdict}>{verdictLabel(verdict)}</option>
                        ))}
                      </select>
                    </label>
                    <label className="claims-filter-control">
                      <span>C&amp;F</span>
                      <select
                        value={claimCfaFilter}
                        onChange={(event) => {
                          setClaimCfaFilter(event.target.value);
                          setClaimsPage(0);
                        }}
                      >
                        <option>All C&amp;Fs</option>
                        {[...new Set(claims.map((claim) => claim.cnf_code).filter(Boolean))].sort().map((cnf) => (
                          <option key={cnf} value={cnf}>{cnf}</option>
                        ))}
                      </select>
                    </label>
                    <label className="claims-filter-control claims-filter-wide">
                      <span>Audit flag</span>
                      <select
                        value={flagFilter}
                        onChange={(event) => {
                          setFlagFilter(event.target.value);
                          setClaimsPage(0);
                        }}
                      >
                        <option>All flags</option>
                        {[...new Set(claims.flatMap((claim) => claim.flags))].sort().map((flag) => (
                          <option key={flag} value={flag}>{flag.replaceAll("_", " ")}</option>
                        ))}
                      </select>
                    </label>
                  </div>
                  <div className="claims-queue-list">
                    {pagedClaims.map((claim, index) => (
                      <button
                        type="button"
                        key={`${claim.claim_id}-${index}`}
                        className={`claim-queue-card ${selectedClaim?.claim_id === claim.claim_id ? "selected" : ""}`}
                        aria-pressed={selectedClaim?.claim_id === claim.claim_id}
                        onClick={() => setSelectedClaimId(claim.claim_id)}
                      >
                        <span className="claim-queue-card-heading">
                          <strong>{claim.claim_id}</strong>
                          <StatusBadge verdict={claim.verdict} />
                        </span>
                        <span className="claim-queue-stockist">
                          {claim.stockist_code || "Stockist not supplied"}
                          {claim.stockist_name ? `, ${claim.stockist_name}` : ""}
                        </span>
                        <span className="claim-queue-metadata">
                          {claim.cnf_code || "C&F not supplied"} · {formatINR(claim.claim_value_inr)}
                        </span>
                        <span className="claim-queue-flags">
                          {claim.flags.length
                            ? claim.flags.map((flag) => flag.replaceAll("_", " ")).join(" · ")
                            : "No audit flags in source snapshot"}
                        </span>
                      </button>
                    ))}
                    {!pagedClaims.length ? (
                      <p className="claims-queue-empty">No claims match the selected filters.</p>
                    ) : null}
                  </div>
                  <div className="claims-queue-footer">
                    <label>
                      <span>Rows</span>
                      <select
                        aria-label="Rows per page"
                        value={rowsPerPage}
                        onChange={(event) => {
                          setRowsPerPage(Number(event.target.value));
                          setClaimsPage(0);
                        }}
                      >
                        <option value={10}>10</option>
                        <option value={25}>25</option>
                        <option value={50}>50</option>
                      </select>
                    </label>
                    <div className="pagination">
                      <button
                        type="button"
                        aria-label="Previous page"
                        disabled={currentClaimsPage === 0}
                        onClick={() => setClaimsPage((page) => Math.max(0, page - 1))}
                      >
                        <ChevronLeft size={17} />
                      </button>
                      <span>Page {currentClaimsPage + 1} of {totalClaimPages}</span>
                      <button
                        type="button"
                        aria-label="Next page"
                        disabled={currentClaimsPage >= totalClaimPages - 1}
                        onClick={() => setClaimsPage((page) => Math.min(totalClaimPages - 1, page + 1))}
                      >
                        <ChevronRight size={17} />
                      </button>
                    </div>
                  </div>
                </section>
                <ClaimEvidence
                  claim={selectedClaim}
                  cfaCity={
                    snapshot.allocation.rows.find((row) => row.cnf_code === selectedClaim?.cnf_code)?.cfa_city ?? ""
                  }
                  customUpload={customUpload}
                  draft={
                    selectedClaim
                      ? drafts[selectedClaim.claim_id] ?? getDefaultDraft(selectedClaim)
                      : ""
                  }
                  onDraftChange={(value) => {
                    if (selectedClaim) updateDraft(selectedClaim.claim_id, value);
                  }}
                />
              </div>
            </section>
          ) : null}

          {activeView === "allocation" ? (
            <section className="view-stack">
              {leakageMatrix ? (
                <section className="panel matrix-panel" aria-label="SKU & Channel Margin Leakage Matrix">
                  <div className="matrix-header">
                    <div className="matrix-title-group">
                      <div className="matrix-heading-line">
                        <h2>SKU &amp; Channel Margin Leakage Matrix</h2>
                      </div>
                      <p className="matrix-subtitle">
                        {formatNumber(leakageMatrix.rows.length)} General Medicines SKUs — Track and Recover Revenue Leakage
                      </p>
                      <div className="matrix-badges">
                        <span
                          className="matrix-chip recovery"
                          title="Discovery-brief annual GTN and margin recovery estimate"
                        >
                          <Check size={13} />
                          <span>Est. Annual Recovery: <strong>₹3.6–5.6 Cr</strong></span>
                        </span>
                        <button
                          type="button"
                          className={`matrix-chip alert ${matrixFilter === "foc_breach" ? "active" : ""}`}
                          aria-pressed={matrixFilter === "foc_breach"}
                          onClick={() => {
                            setMatrixFilter((current) =>
                              current === "foc_breach" ? "all" : "foc_breach",
                            );
                            setMatrixPage(0);
                          }}
                        >
                          <AlertTriangle size={13} />
                          <span>
                            Exceeded {formatNumber(leakageMatrix.foc_cap_pct)}% FOC Cap ({formatNumber(leakageMatrix.above_foc_screening_count)} SKUs)
                          </span>
                        </button>
                      </div>
                    </div>

                    <div className="matrix-toolbar">
                      <label className="matrix-search-box">
                        <Search size={14} />
                        <input
                          type="search"
                          aria-label="Search SKU matrix"
                          placeholder="Search..."
                          value={matrixSearch}
                          onChange={(event) => {
                            setMatrixSearch(event.target.value);
                            setMatrixPage(0);
                          }}
                        />
                      </label>
                      <label className="matrix-select-control">
                        <span>Group by</span>
                        <select
                          aria-label="Group SKU matrix by"
                          value={matrixGroupBy}
                          onChange={(event) => {
                            setMatrixGroupBy(
                              event.target.value as "none" | "category" | "action",
                            );
                            setMatrixPage(0);
                          }}
                        >
                          <option value="none">None</option>
                          <option value="category">Category</option>
                          <option value="action">Automated Action</option>
                        </select>
                      </label>
                      <label className="matrix-select-control">
                        <span>Filter</span>
                        <select
                          aria-label="Filter SKU matrix"
                          value={matrixFilter}
                          onChange={(event) => {
                            setMatrixFilter(event.target.value);
                            setMatrixPage(0);
                          }}
                        >
                          <option value="all">All SKUs</option>
                          <option value="foc_breach">Exceeded 3% FOC Cap</option>
                          <option value="REDUCE_ALLOCATION">Reduce Allocation</option>
                          <option value="CAP_SCHEMES">Cap Schemes</option>
                          <option value="MONITOR_FEFO">Monitor FEFO</option>
                          <option value="OPTIMIZE">Optimize</option>
                          {[...new Set(leakageMatrix.rows.map((row) => row.category))]
                            .sort()
                            .map((category) => (
                              <option key={category} value={category}>
                                {category}
                              </option>
                            ))}
                        </select>
                      </label>
                      <button
                        type="button"
                        className="button primary-button matrix-export-button"
                        onClick={() =>
                          downloadCsv(
                            matrixRows.map((row) => ({
                              sku_code: row.sku_code,
                              product_description: row.product_description,
                              category: row.category,
                              primary_sales_lakh: row.primary_sales_lakh,
                              foc_pct: row.foc_pct ?? "",
                              expiry_claim_value_inr: row.expiry_claim_value_inr,
                              stock_cover_months: row.stock_cover_months ?? "",
                              automated_actions: row.action_codes.join("|"),
                              staged_actions: (stagedMatrixActions[row.sku_code] ?? []).join("|"),
                            })),
                            "sankalp-sku-margin-leakage-matrix.csv",
                          )
                        }
                      >
                        <ArrowDownToLine size={14} /> Export
                      </button>
                    </div>
                  </div>

                  <div className="matrix-card-frame">
                    <div className="matrix-risk-banner">
                      <div className="matrix-risk-copy">
                        <strong>Vitamins, Anti-infectives &amp; Respiratory</strong>
                        <span>
                          — {formatNumber(leakageMatrix.high_risk_claims_share_pct ?? 0)}% of Expiry Claims ({formatINR(leakageMatrix.total_expiry_claims_inr ?? 0)} total claims)
                        </span>
                      </div>
                      <span className="matrix-high-risk-pill">
                        <AlertTriangle size={12} /> HIGH RISK
                      </span>
                    </div>

                    <div className="table-scroll">
                      <table className="data-table matrix-table">
                        <thead>
                          <tr>
                            <th scope="col" className="matrix-col-idx">#</th>
                            <th scope="col">SKU Code</th>
                            <th scope="col">Category</th>
                            <th scope="col" className="num-col">Primary Sales</th>
                            <th scope="col" className="num-col">FOC % (3% Cap)</th>
                            <th scope="col" className="num-col">Expiry Claims ₹</th>
                            <th scope="col" className="num-col">Stock Cover (Mos)</th>
                            <th scope="col">Automated Action</th>
                          </tr>
                        </thead>
                        <tbody>
                          {pagedMatrixRows.map((row, index) => {
                            const rowNumber = currentMatrixPage * matrixRowsPerPage + index + 1;
                            const focOver =
                              row.foc_pct !== null && row.foc_pct > leakageMatrix.foc_cap_pct;
                            const focIntensity = focOver && row.foc_pct !== null
                              ? Math.min(1, (row.foc_pct - leakageMatrix.foc_cap_pct) / 6)
                              : 0;
                            const focStyle =
                              focOver
                                ? {
                                    backgroundColor: `rgba(239, 68, 68, ${(0.14 + focIntensity * 0.28).toFixed(2)})`,
                                    color: "#7f1d1d",
                                    fontWeight: 750,
                                  }
                                : row.foc_pct !== null && row.foc_pct > 0
                                  ? {
                                      backgroundColor: "rgba(254, 226, 226, 0.35)",
                                      color: "#334155",
                                    }
                                  : {
                                      backgroundColor: "#f8fafc",
                                      color: "#475569",
                                    };
                            const claimRatio = Math.min(
                              1,
                              row.expiry_claim_value_inr / maxMatrixClaimInr,
                            );
                            const claimStyle = {
                              backgroundColor: `rgba(220, 38, 38, ${(0.06 + claimRatio * 0.42).toFixed(2)})`,
                              color: "#2b0909",
                              fontWeight: 700,
                            };
                            const coverOver =
                              row.stock_cover_months !== null &&
                              row.stock_cover_months > leakageMatrix.cfa_replenishment_target_months;
                            const coverZero =
                              row.stock_cover_months !== null && row.stock_cover_months <= 0;
                            const coverClass = coverOver
                              ? "cover-amber"
                              : coverZero
                                ? "cover-zero"
                                : "cover-green";

                            const prevRow = index > 0 ? pagedMatrixRows[index - 1] : null;
                            const currentGroupKey =
                              matrixGroupBy === "category"
                                ? row.category
                                : matrixGroupBy === "action"
                                  ? actionButtonMeta(row.action_codes[0] ?? "OPTIMIZE").label
                                  : "";
                            const prevGroupKey = prevRow
                              ? matrixGroupBy === "category"
                                ? prevRow.category
                                : matrixGroupBy === "action"
                                  ? actionButtonMeta(prevRow.action_codes[0] ?? "OPTIMIZE").label
                                  : ""
                              : null;
                            const showGroupHeader =
                              matrixGroupBy !== "none" && currentGroupKey !== prevGroupKey;
                            const stagedForSku = stagedMatrixActions[row.sku_code] ?? [];
                            const isSelected = activeMatrixSkuRow?.sku_code === row.sku_code;

                            return (
                              <tr
                                key={row.sku_code}
                                className={isSelected ? "selected-row" : undefined}
                                onClick={() => openMatrixAction(row)}
                              >
                                <td className="tabular matrix-idx-cell">
                                  {showGroupHeader ? (
                                    <span className="matrix-group-tag" title={currentGroupKey}>
                                      {rowNumber}
                                    </span>
                                  ) : (
                                    rowNumber
                                  )}
                                </td>
                                <td>
                                  <strong className="cell-primary">{row.sku_code}</strong>
                                  <small title={row.product_description}>{row.product_description}</small>
                                </td>
                                <td>
                                  <span
                                    className={`category-pill ${categoryToneClass(row.category)}`}
                                    title={row.category}
                                  >
                                    {formatCompactCategory(row.category)}
                                  </span>
                                  {showGroupHeader ? (
                                    <small className="matrix-group-sublabel">{currentGroupKey}</small>
                                  ) : null}
                                </td>
                                <td className="tabular num-col matrix-sales-cell">
                                  ₹{row.primary_sales_lakh.toFixed(1)} L
                                </td>
                                <td className="tabular num-col matrix-heat-cell" style={focStyle}>
                                  {row.foc_pct !== null ? `${row.foc_pct.toFixed(2)}%` : "-"}
                                </td>
                                <td className="tabular num-col matrix-heat-cell" style={claimStyle}>
                                  {formatINR(row.expiry_claim_value_inr)}
                                </td>
                                <td className={`tabular num-col matrix-cover-cell ${coverClass}`}>
                                  {row.stock_cover_months !== null
                                    ? `${row.stock_cover_months.toFixed(1)} Mos`
                                    : "-"}
                                </td>
                                <td
                                  className="matrix-action-cell"
                                  onClick={(event) => event.stopPropagation()}
                                >
                                  <div className="matrix-action-pills">
                                    {row.action_codes.map((code) => {
                                      const meta = actionButtonMeta(code);
                                      const isStaged = stagedForSku.includes(code);
                                      return (
                                        <button
                                          key={code}
                                          type="button"
                                          className={`matrix-action-btn ${meta.className} ${isStaged ? "is-staged" : ""}`}
                                          aria-pressed={
                                            isSelected && selectedMatrixActionCode === code
                                          }
                                          title={`Inspect & act on ${meta.label} for ${row.sku_code}`}
                                          onClick={() => openMatrixAction(row, code)}
                                        >
                                          {isStaged ? <Check size={12} strokeWidth={3} /> : null}
                                          <span>{meta.label}</span>
                                        </button>
                                      );
                                    })}
                                  </div>
                                </td>
                              </tr>
                            );
                          })}
                          {!pagedMatrixRows.length ? (
                            <tr>
                              <td className="empty-row" colSpan={8}>
                                No SKUs match the selected matrix filter or search query.
                              </td>
                            </tr>
                          ) : null}
                        </tbody>
                      </table>
                    </div>

                    <div className="table-footer matrix-footer">
                      <span>
                        Showing{" "}
                        {matrixRows.length
                          ? `${currentMatrixPage * matrixRowsPerPage + 1}–${Math.min((currentMatrixPage + 1) * matrixRowsPerPage, matrixRows.length)}`
                          : "0"}{" "}
                        of {formatNumber(matrixRows.length)} SKUs
                        {stagedMatrixSkuCount > 0
                          ? ` · ${formatNumber(stagedMatrixSkuCount)} SKU action(s) staged locally`
                          : ""}
                      </span>
                      <div className="guardrail-page-tools">
                        <label className="guardrail-page-size">
                          <span>Rows</span>
                          <select
                            aria-label="Matrix rows per page"
                            value={matrixRowsPerPage}
                            onChange={(event) => {
                              setMatrixRowsPerPage(Number(event.target.value));
                              setMatrixPage(0);
                            }}
                          >
                            <option value={6}>6</option>
                            <option value={12}>12</option>
                            <option value={36}>36</option>
                          </select>
                        </label>
                        <div className="pagination">
                          <button
                            type="button"
                            aria-label="Previous matrix page"
                            disabled={currentMatrixPage === 0}
                            onClick={() => setMatrixPage((page) => Math.max(0, page - 1))}
                          >
                            <ChevronLeft size={16} />
                          </button>
                          {Array.from({ length: totalMatrixPages }, (_, pageIndex) => (
                            <button
                              key={pageIndex}
                              type="button"
                              className={`page-num-btn ${currentMatrixPage === pageIndex ? "active" : ""}`}
                              aria-current={currentMatrixPage === pageIndex ? "page" : undefined}
                              onClick={() => setMatrixPage(pageIndex)}
                            >
                              {pageIndex + 1}
                            </button>
                          ))}
                          <button
                            type="button"
                            aria-label="Next matrix page"
                            disabled={currentMatrixPage >= totalMatrixPages - 1}
                            onClick={() =>
                              setMatrixPage((page) => Math.min(totalMatrixPages - 1, page + 1))
                            }
                          >
                            <ChevronRight size={16} />
                          </button>
                        </div>
                      </div>
                    </div>
                  </div>

                  {activeMatrixSkuRow ? (
                    <section
                      className="matrix-action-workbench"
                      aria-label={`Automated action workbench for ${activeMatrixSkuRow.sku_code}`}
                    >
                      <div className="workbench-head">
                        <div>
                          <p className="eyebrow">Actionable Item · Automated Action Execution</p>
                          <h3>
                            {activeMatrixSkuRow.sku_code} — {activeMatrixSkuRow.product_description}
                          </h3>
                          <p className="workbench-owners">
                            Owners: Kavita Rao (Head SC) · Vaishali Kapoor (Demand Planning) · Subhajit Banerjee (RDM East)
                          </p>
                        </div>
                        <span className={`category-pill ${categoryToneClass(activeMatrixSkuRow.category)}`}>
                          {activeMatrixSkuRow.category}
                        </span>
                      </div>

                      <div className="workbench-grid">
                        <div className="workbench-reasons">
                          <h4>Deterministic Policy Triggers</h4>
                          <div className="reason-cards">
                            {activeMatrixSkuRow.action_codes.map((code, idx) => {
                              const reason = activeMatrixSkuRow.action_reasons[idx];
                              const meta = actionButtonMeta(code);
                              const staged = (stagedMatrixActions[activeMatrixSkuRow.sku_code] ?? []).includes(code);
                              return (
                                <div
                                  key={code}
                                  className={`reason-card ${selectedMatrixActionCode === code ? "focused" : ""}`}
                                >
                                  <div className="reason-card-top">
                                    <span className={`matrix-action-btn static ${meta.className}`}>
                                      {meta.label}
                                    </span>
                                    <button
                                      type="button"
                                      className={`button ${staged ? "primary-button" : "secondary-button"} stage-action-btn`}
                                      onClick={() =>
                                        toggleMatrixActionStage(activeMatrixSkuRow.sku_code, code)
                                      }
                                    >
                                      {staged ? (
                                        <>
                                          <Check size={14} /> Staged Locally
                                        </>
                                      ) : (
                                        <>Stage {meta.label}</>
                                      )}
                                    </button>
                                  </div>
                                  {reason ? (
                                    <>
                                      <p>{reason.detail}</p>
                                      <small>Policy: {reason.clause}</small>
                                    </>
                                  ) : null}
                                </div>
                              );
                            })}
                          </div>

                          <div className="workbench-evidence-grid">
                            <div>
                              <small>Primary Sales ({activeMatrixSkuRow.source_evidence.primary_sales_period})</small>
                              <strong>₹{activeMatrixSkuRow.primary_sales_lakh.toFixed(1)} L</strong>
                              <span>
                                {activeMatrixSkuRow.source_evidence.primary_sales_file} ·{" "}
                                {formatNumber(activeMatrixSkuRow.source_evidence.primary_sales_invoice_ids.length)} invoices
                              </span>
                            </div>
                            <div>
                              <small>Expiry Claims ({activeMatrixSkuRow.source_evidence.expiry_claims_file})</small>
                              <strong>{formatINR(activeMatrixSkuRow.expiry_claim_value_inr)}</strong>
                              <span>
                                {formatNumber(activeMatrixSkuRow.claim_count)} claims ·{" "}
                                {activeMatrixSkuRow.source_evidence.claim_ids.slice(0, 2).join(", ") || "None"}
                              </span>
                            </div>
                            <div>
                              <small>C&amp;F Stock Cover ({activeMatrixSkuRow.source_evidence.stock_snapshot_date ?? "Latest"})</small>
                              <strong>
                                {activeMatrixSkuRow.stock_cover_months !== null
                                  ? `${activeMatrixSkuRow.stock_cover_months.toFixed(1)} Mos`
                                  : "-"}
                              </strong>
                              <span>
                                On hand {formatNumber(activeMatrixSkuRow.stock_on_hand_packs)} · Outward{" "}
                                {formatNumber(activeMatrixSkuRow.avg_monthly_outward_packs)}/mo
                              </span>
                            </div>
                            <div>
                              <small>FEFO &amp; Block Evidence</small>
                              <strong>
                                {formatNumber(activeMatrixSkuRow.source_evidence.fefo_invoice_ids.length)} breaches ·{" "}
                                {formatNumber(activeMatrixSkuRow.source_evidence.fefo_batch_nos.length)} batches
                              </strong>
                              <span>{activeMatrixSkuRow.source_evidence.fefo_clause}</span>
                            </div>
                          </div>
                        </div>

                        <div className="workbench-draft">
                          <label htmlFor="matrix-action-brief">
                            Editable Owner Action Brief ({activeMatrixSkuRow.sku_code})
                          </label>
                          <textarea
                            id="matrix-action-brief"
                            rows={7}
                            value={
                              matrixActionDrafts[activeMatrixSkuRow.sku_code] ??
                              getDefaultMatrixActionDraft(activeMatrixSkuRow, leakageMatrix)
                            }
                            onChange={(event) => {
                              const val = event.target.value;
                              setMatrixActionDrafts((current) => ({
                                ...current,
                                [activeMatrixSkuRow.sku_code]: val,
                              }));
                            }}
                          />
                          <div className="workbench-draft-actions">
                            <button
                              type="button"
                              className="button secondary-button"
                              onClick={() =>
                                copyMatrixActionBrief(activeMatrixSkuRow, leakageMatrix)
                              }
                            >
                              <ClipboardCopy size={14} /> Copy Action Brief
                            </button>
                            <button
                              type="button"
                              className="button secondary-button"
                              onClick={() =>
                                setMatrixActionDrafts((current) => ({
                                  ...current,
                                  [activeMatrixSkuRow.sku_code]: getDefaultMatrixActionDraft(
                                    activeMatrixSkuRow,
                                    leakageMatrix,
                                  ),
                                }))
                              }
                            >
                              Reset Brief
                            </button>
                            <button
                              type="button"
                              className="button primary-button"
                              disabled={stagedMatrixSkuCount === 0}
                              onClick={() => {
                                const stagedRows = leakageMatrix.rows
                                  .filter((r) => (stagedMatrixActions[r.sku_code] ?? []).length > 0)
                                  .map((r) => ({
                                    sku_code: r.sku_code,
                                    product_description: r.product_description,
                                    category: r.category,
                                    staged_actions: (stagedMatrixActions[r.sku_code] ?? []).join("|"),
                                    foc_pct: r.foc_pct ?? "",
                                    expiry_claim_value_inr: r.expiry_claim_value_inr,
                                    stock_cover_months: r.stock_cover_months ?? "",
                                    owner_brief:
                                      matrixActionDrafts[r.sku_code] ??
                                      getDefaultMatrixActionDraft(r, leakageMatrix),
                                  }));
                                downloadCsv(stagedRows, "sankalp-staged-sku-actions.csv");
                              }}
                            >
                              <ArrowDownToLine size={14} /> Export Staged ({formatNumber(stagedMatrixSkuCount)})
                            </button>
                          </div>
                          {matrixCopyMessage ? (
                            <p className="inline-notice" role="status">{matrixCopyMessage}</p>
                          ) : null}
                          <p className="microcopy">
                            Read-only pilot: staged actions stay in this browser session for owner review; no SAP / ERP write-back.
                          </p>
                        </div>
                      </div>
                    </section>
                  ) : null}

                  <p className="panel-footnote">{leakageMatrix.source_note}</p>
                </section>
              ) : null}

              <div className="module-summary-grid">
                <article className="summary-card">
                  <span className="summary-icon blue"><Truck size={18} /></span>
                  <div><small>C&amp;F agents in source data</small><strong>{formatNumber(snapshot.dataset.cfa_count)}</strong></div>
                </article>
                <article className="summary-card">
                  <span className="summary-icon amber"><PackageSearch size={18} /></span>
                  <div><small>FEFO breach rows surfaced</small><strong>{formatNumber(snapshot.fefo.fefo_breaches.length)}</strong></div>
                </article>
                <article className="summary-card">
                  <span className="summary-icon green"><ShieldCheck size={18} /></span>
                  <div><small>Expiry-block stock rows</small><strong>{formatNumber(snapshot.fefo.block_risks.length)}</strong></div>
                </article>
              </div>
              <section className="panel">
                <div className="panel-heading">
                  <div>
                    <p className="eyebrow">Demand-based proxy · SC-AGR-CF-003</p>
                    <h2>Allocation share comparison</h2>
                  </div>
                  <label className="filter-control inline-control">
                    <span>C&amp;F filter</span>
                    <select value={selectedCfa} onChange={(event) => setSelectedCfa(event.target.value)}>
                      <option>All C&amp;Fs</option>
                      {snapshot.allocation.rows.map((row) => (
                        <option value={row.cnf_code} key={row.cnf_code}>{row.cnf_code} · {row.cfa_city}</option>
                      ))}
                    </select>
                  </label>
                </div>
                <AllocationChart rows={filteredAllocation} />
                <p className="panel-footnote">
                  FY25 bars are ordered-quantity billing-share proxies because a frozen allocation-share file is not present in the loaded CSVs. Recommended shares use observed ordered quantity.
                </p>
              </section>
              <section className="panel">
                <div className="panel-heading">
                  <div>
                    <p className="eyebrow">FEFO · source snapshot {formatDisplayDate(snapshot.fefo.as_of_date)}</p>
                    <h2>Newer-batch billing exceptions</h2>
                  </div>
                  <span className="soft-badge purple">SC-AGR-CF-003 · Clause 6.3</span>
                </div>
                <div className="table-scroll">
                  <table className="data-table">
                    <thead><tr><th>Invoice</th><th>Date</th><th>C&amp;F</th><th>SKU</th><th>Shipped batch</th><th>Shipped expiry</th><th>Oldest eligible expiry</th><th>Qty</th></tr></thead>
                    <tbody>
                      {snapshot.fefo.fefo_breaches.slice(0, 20).map((row) => (
                        <tr key={`${row.invoice_no}-${row.sku_code}`}>
                          <td className="link-cell">{row.invoice_no}</td>
                          <td>{row.invoice_date}</td>
                          <td>{row.cnf_code}</td>
                          <td>{row.sku_code}</td>
                          <td>{row.shipped_batch}</td>
                          <td>{row.shipped_expiry}</td>
                          <td>{row.oldest_on_hand_expiry}</td>
                          <td className="tabular">{formatNumber(row.invoiced_qty)}</td>
                        </tr>
                      ))}
                      {!snapshot.fefo.fefo_breaches.length ? (
                        <tr><td className="empty-row" colSpan={8}>No FEFO breach rows in this snapshot.</td></tr>
                      ) : null}
                    </tbody>
                  </table>
                </div>
                <p className="panel-footnote">
                  Showing up to 20 of the source-backed FEFO exception rows surfaced by the Python audit.
                </p>
              </section>
              <section className="panel">
                <div className="panel-heading">
                  <div>
                    <p className="eyebrow">Expiry block · CO-POL-014 v4.2 §7.2</p>
                    <h2>Approaching the 60-day block</h2>
                  </div>
                </div>
                {snapshot.fefo.block_risks.length ? (
                  <div className="table-scroll">
                    <table className="data-table">
                      <thead><tr><th>C&amp;F</th><th>SKU</th><th>Batch</th><th>Expiry</th><th>Days to expiry</th><th>On hand</th><th>Risk</th></tr></thead>
                      <tbody>{snapshot.fefo.block_risks.slice(0, 20).map((row) => (
                        <tr key={`${row.cnf_code}-${row.batch_no}`}>
                          <td>{row.cnf_code}</td><td>{row.sku_code}</td><td>{row.batch_no}</td><td>{row.expiry_date}</td>
                          <td className="tabular">{formatNumber(row.days_to_expiry)}</td>
                          <td className="tabular">{formatNumber(row.qty_on_hand_packs)}</td>
                          <td><span className="soft-badge danger">{row.risk_status.replaceAll("_", " ")}</span></td>
                        </tr>
                      ))}</tbody>
                    </table>
                  </div>
                ) : (
                  <div className="empty-state compact-empty">
                    <Check size={19} />
                    <span>No positive on-hand batches were flagged within the near-expiry window in this snapshot.</span>
                  </div>
                )}
              </section>
            </section>
          ) : null}

          {activeView === "guardrail" ? (
            <section className="view-stack">
              <div className="guardrail-banner">
                <div className="guardrail-icon"><ShieldAlert size={22} /></div>
                <div className="guardrail-copy">
                  <p className="eyebrow">{snapshot.scheme_guardrail.foc_period} monitor</p>
                  <strong>Quarter-End FOC Policy Cap Gauge</strong>
                  <p>
                    Stock cover norm: {formatNumber(snapshot.scheme_guardrail.stock_norm_months)} months.
                    Policy references: {snapshot.scheme_guardrail.stock_norm_clause}; {snapshot.scheme_guardrail.foc_clause}.
                  </p>
                </div>
                <div className="guardrail-foc-monitor">
                  <div className="guardrail-foc-heading">
                    <strong>FOC POLICY CAP MONITOR</strong>
                    <span className="soft-badge blue">Policy cap: {formatPercent(focCap)}</span>
                  </div>
                  <div className="guardrail-foc-reading">
                    <div
                      className={`guardrail-foc-gauge ${snapshot.scheme_guardrail.foc_cap_breached ? "breached" : ""}`}
                      role="img"
                      aria-label={`${snapshot.scheme_guardrail.foc_period} FOC is ${formatPercent(snapshot.scheme_guardrail.foc_pct)} against a ${formatPercent(focCap)} policy cap`}
                    >
                      <svg viewBox="0 0 220 130" aria-hidden="true">
                        <path className="gauge-track" d="M22 108 A88 88 0 0 1 198 108" />
                        <path
                          className="gauge-value"
                          pathLength="100"
                          strokeDasharray={`${focGaugeWidth} 100`}
                          d="M22 108 A88 88 0 0 1 198 108"
                        />
                      </svg>
                      <div className="guardrail-gauge-copy">
                        <strong className={snapshot.scheme_guardrail.foc_cap_breached ? "text-danger" : "text-success"}>
                          {formatPercent(snapshot.scheme_guardrail.foc_pct)}
                        </strong>
                        <small>Current · {snapshot.scheme_guardrail.foc_period}</small>
                      </div>
                    </div>
                    <div className={`guardrail-foc-status ${snapshot.scheme_guardrail.foc_cap_breached ? "breached" : ""}`}>
                      {snapshot.scheme_guardrail.foc_cap_breached
                        ? <AlertTriangle size={21} />
                        : <ShieldCheck size={21} />}
                      <strong>{snapshot.scheme_guardrail.foc_cap_breached ? "Above policy cap" : "Within policy cap"}</strong>
                      <small>Latest loaded quarter · actual</small>
                    </div>
                  </div>
                </div>
              </div>
              <div className="filter-toolbar guardrail-toolbar">
                <div className="filter-heading">
                  <span className="filter-icon"><ShieldAlert size={16} /></span>
                  <div>
                    <strong>High-Risk Scheme Pushes &amp; Stockist Coverage Matrix</strong>
                    <small>{formatNumber(guardrailRows.length)} rows in current view</small>
                  </div>
                </div>
                <label className="toggle-control">
                  <input
                    type="checkbox"
                    checked={guardrailOnly}
                    onChange={(event) => {
                      setGuardrailOnly(event.target.checked);
                      setGuardrailPage(0);
                    }}
                  />
                  <span className="toggle-track" />
                  <span>Do Not Push only</span>
                </label>
                <button type="button" className="button secondary-button" onClick={copyDoNotPushList}>
                  <ClipboardCopy size={16} /> Copy list
                </button>
                <button
                  type="button"
                  className="button primary-button"
                  onClick={() =>
                    downloadCsv(
                      guardrailRows.map((row) => ({
                        stockist_code: row.stockist_code,
                        stockist_name: row.stockist_name,
                        cnf_code: row.cnf_code,
                        sku_code: row.sku_code,
                        est_stock_months: row.est_stock_months,
                        foc_pct: row.foc_pct,
                        prior_expiry_return_inr: row.prior_expiry_return_inr,
                        do_not_push: row.do_not_push,
                      })),
                      "sankalp-do-not-push.csv",
                    )
                  }
                >
                  <ArrowDownToLine size={16} /> Export list
                </button>
              </div>
              {copyMessage ? <p className="inline-notice" role="status">{copyMessage}</p> : null}
              <section className="panel table-panel">
                <div className="table-scroll">
                  <table className="data-table guardrail-matrix">
                    <thead>
                      <tr>
                        <th>Stockist / Location</th>
                        <th>Cover (Mo.)</th>
                        <th>Primary vs. Est. Secondary</th>
                        <th>Alert / Issue</th>
                        <th>Action</th>
                      </tr>
                    </thead>
                    <tbody>
                      {pagedGuardrailRows.map((row) => {
                        const actionId = `${row.stockist_code}:${row.sku_code}`;
                        const isDrafted = draftedGuardrailActions.includes(actionId);
                        return (
                          <tr key={`${row.stockist_code}-${row.sku_code}`}>
                            <td>
                              <strong className="cell-primary">{row.stockist_code}</strong>
                              <small>{row.stockist_name}</small>
                              <small>
                                {snapshot.allocation.rows.find((allocation) => allocation.cnf_code === row.cnf_code)?.cfa_city ?? row.cnf_code}
                              </small>
                            </td>
                            <td className="tabular">
                              <strong className={`guardrail-cover ${row.stock_norm_breached ? "over" : "within"}`}>
                                {formatNumber(row.est_stock_months)} mo
                              </strong>
                            </td>
                            <td>
                              <strong className="cell-primary">{row.sku_code}</strong>
                              <small>{row.product_description}</small>
                              <small>Primary: {formatNumber(row.recent_90d_packs)} packs · Est. secondary: {formatNumber(row.est_monthly_secondary)} packs/mo</small>
                              <small>FOC: {formatNumber(row.recent_90d_free)} packs · recent 90d</small>
                            </td>
                            <td>
                              <div className="guardrail-issues">
                                {row.stock_norm_breached
                                  ? <span className="soft-badge danger">Exceeds {formatNumber(snapshot.scheme_guardrail.stock_norm_months)}-mo. norm</span>
                                  : <span className="soft-badge success">Within stock norm</span>}
                                <small>FOC {formatPercent(row.foc_pct)} · Prior expiry {formatINR(row.prior_expiry_return_inr)}</small>
                              </div>
                            </td>
                            <td>
                              {row.do_not_push ? (
                                <>
                                  <button
                                    type="button"
                                    role="switch"
                                    className="guardrail-action-toggle"
                                    aria-checked={isDrafted}
                                    aria-label={`${isDrafted ? "Remove" : "Draft"} local block scheme push for ${row.stockist_code}, ${row.sku_code}`}
                                    onClick={() => toggleGuardrailDraft(row)}
                                  >
                                    <span className="guardrail-switch-track" aria-hidden="true"><span /></span>
                                    <span className="guardrail-action-pill">Block Scheme Push</span>
                                  </button>
                                  {isDrafted ? (
                                    <small className="guardrail-action-note">Draft staged locally · not posted</small>
                                  ) : null}
                                </>
                              ) : (
                                <>
                                  <div className="guardrail-allowed-status">
                                    <span className="guardrail-switch-track is-allowed" aria-hidden="true"><span /></span>
                                    <strong>Allowed</strong>
                                  </div>
                                  <small className="guardrail-action-note">Within current policy check</small>
                                </>
                              )}
                            </td>
                          </tr>
                        );
                      })}
                      {!guardrailRows.length ? (
                        <tr><td className="empty-row" colSpan={5}>No stockist-SKU rows match the current filters.</td></tr>
                      ) : null}
                    </tbody>
                  </table>
                </div>
                <div className="table-footer">
                  <span>
                    {formatNumber(guardrailRows.length)} matching pairs · {formatNumber(draftedGuardrailActions.length)} draft actions staged locally, not posted to ERP.
                  </span>
                  <div className="guardrail-page-tools">
                    <label className="guardrail-page-size">
                      <span>Rows</span>
                      <select
                        aria-label="Guardrail rows per page"
                        value={guardrailRowsPerPage}
                        onChange={(event) => {
                          setGuardrailRowsPerPage(Number(event.target.value));
                          setGuardrailPage(0);
                        }}
                      >
                        <option value={25}>25</option>
                        <option value={50}>50</option>
                        <option value={100}>100</option>
                      </select>
                    </label>
                    <div className="pagination">
                      <button
                        type="button"
                        aria-label="Previous guardrail page"
                        disabled={currentGuardrailPage === 0}
                        onClick={() => setGuardrailPage((page) => Math.max(0, page - 1))}
                      >
                        <ChevronLeft size={17} />
                      </button>
                      <span>Page {currentGuardrailPage + 1} of {totalGuardrailPages}</span>
                      <button
                        type="button"
                        aria-label="Next guardrail page"
                        disabled={currentGuardrailPage >= totalGuardrailPages - 1}
                        onClick={() => setGuardrailPage((page) => Math.min(totalGuardrailPages - 1, page + 1))}
                      >
                        <ChevronRight size={17} />
                      </button>
                    </div>
                    <span className="soft-badge blue">{formatNumber(snapshot.scheme_guardrail.flagged_count)} above-norm</span>
                  </div>
                </div>
              </section>
              <p className="panel-footnote standalone-footnote">
                The loaded CSV pack does not include stockist on-hand ledger quantities; the displayed cover is the deterministic estimate derived from the available sales and snapshot data.
              </p>
            </section>
          ) : null}

          {activeView === "data" ? (
            <section className="view-stack">
              <div className="module-summary-grid">
                <article className="summary-card">
                  <span className="summary-icon blue"><Boxes size={18} /></span>
                  <div><small>SKUs</small><strong>{formatNumber(snapshot.dataset.sku_count)}</strong></div>
                </article>
                <article className="summary-card">
                  <span className="summary-icon green"><Truck size={18} /></span>
                  <div><small>C&amp;F agents</small><strong>{formatNumber(snapshot.dataset.cfa_count)}</strong></div>
                </article>
                <article className="summary-card">
                  <span className="summary-icon amber"><Activity size={18} /></span>
                  <div><small>Stockists</small><strong>{formatNumber(snapshot.dataset.stockist_count)}</strong></div>
                </article>
              </div>
              <div className="data-layout">
                <section className="panel">
                  <div className="panel-heading">
                    <div>
                      <p className="eyebrow">Bundled dataset</p>
                      <h2>CSV source inventory</h2>
                    </div>
                    <span className="soft-badge success">
                      <span className="status-dot" /> Snapshot {formatDisplayDate(snapshot.dataset.stock_snapshot_date)}
                    </span>
                  </div>
                  <div className="source-list">
                    {Object.entries(snapshot.dataset.cleaning_audit).map(([key, stats]) => (
                      <div className="source-row" key={key}>
                        <span className="source-file-icon"><FileSpreadsheet size={17} /></span>
                        <span className="source-file-copy">
                          <strong>{sourceFileLabels[key] ?? key}</strong>
                          <small>{formatNumber(stats.clean_rows)} cleaned rows · {formatNumber(stats.removed)} duplicates/rows removed</small>
                        </span>
                        <span className="source-status"><Check size={15} /> Loaded</span>
                      </div>
                    ))}
                  </div>
                  <p className="panel-footnote">
                    Counts are produced by the existing Python loader. The Vercel UI serves a generated, read-only snapshot.
                  </p>
                </section>

                <section className="panel upload-panel">
                  <div className="panel-heading">
                    <div>
                      <p className="eyebrow">Session-only preview</p>
                      <h2>Test with your claims CSV</h2>
                    </div>
                    <Upload size={19} className="panel-icon" />
                  </div>
                  <p>
                    Upload a claims CSV using <code>claim_no</code> (or <code>claim_id</code>) and <code>stockist_code</code>. Rows stay in this browser session.
                  </p>
                  <input
                    ref={fileRef}
                    className="visually-hidden"
                    type="file"
                    accept=".csv,text/csv"
                    onChange={handleUpload}
                  />
                  <button
                    type="button"
                    className="upload-dropzone"
                    onClick={() => fileRef.current?.click()}
                  >
                    <span className="upload-icon"><Upload size={20} /></span>
                    <strong>{uploadedFileName || "Choose a CSV file"}</strong>
                    <small>CSV only · no file is sent to a server</small>
                    <span className="button secondary-button">Browse files</span>
                  </button>
                  {uploadNotice ? <p className="inline-notice" role="status">{uploadNotice}</p> : null}
                  {uploadError ? <p className="inline-error" role="alert">{uploadError}</p> : null}
                  {customUpload ? (
                    <button type="button" className="button secondary-button reset-button" onClick={resetToBundledData}>
                      <ChevronLeft size={16} /> Reset to bundled data
                    </button>
                  ) : null}
                  <div className="info-callout">
                    Custom rows are shown as <strong>UNASSESSED</strong>. The browser preview does not run policy checks; use the Python audit engine for deterministic verdicts.
                  </div>
                </section>
              </div>
              <div className="brief-note">
                <ShieldCheck size={17} />
                <span>No write-back · no external database · no uploaded CSV is retained after the page session.</span>
              </div>
            </section>
          ) : null}
          <footer className="app-footer">
            <span>Project Sankalp · Domestic Supply Chain Control</span>
          </footer>
        </main>
      </div>
      {sidebarOpen ? (
        <button
          type="button"
          className="sidebar-backdrop"
          aria-label="Close navigation"
          onClick={() => setSidebarOpen(false)}
        />
      ) : null}
    </div>
  );
}

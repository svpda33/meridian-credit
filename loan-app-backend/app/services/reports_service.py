"""Authoritative MySQL-backed Reports Aggregation, Overview Snapshot & Formula-Safe CSV Export (Stage 5.5)."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rbac import AuthenticatedActor
from app.models.governance import AuditLog, OverviewPortfolioSnapshot
from app.services.application_service import ROLE_LABEL_MAP, list_applications

WORKFLOW_ACTIVE_STATUSES = {
    "Submitted",
    "Under Review",
    "Verification Pending",
    "Ready for Decision Review",
    "Escalated for Manager Review",
}

REPORT_ALL_STATUSES = [
    "Submitted",
    "Under Review",
    "Verification Pending",
    "Ready for Decision Review",
    "Escalated for Manager Review",
    "Approved",
    "Rejected",
]


def sanitize_csv_cell(value: Any) -> str:
    """RFC-4180 CSV escaping + spreadsheet formula-injection neutralization."""
    raw = "" if value is None else str(value)
    formula_safe = f"'{raw}" if raw[:1] in {"=", "+", "-", "@", "\t", "\r"} else raw
    if any(ch in formula_safe for ch in {',', '"', "\r", "\n"}):
        escaped = formula_safe.replace('"', '""')
        return f'"{escaped}"'
    return formula_safe


def _get_latest_valid_manager_decision(app: dict[str, Any]) -> dict[str, Any] | None:
    decisions = app.get("decisions") or []
    valid = [
        d
        for d in decisions
        if d.get("outcome") in {"Approved", "Rejected", "Returned for Additional Information"}
        and d.get("role") in {"Manager", "manager", None}
        and str(d.get("rationale") or "").strip()
    ]
    return valid[0] if valid else None


async def build_reports_snapshot(
    db: AsyncSession,
    *,
    actor: AuthenticatedActor,
    date_from: str | None = None,
    date_to: str | None = None,
    status_filter: str | None = None,
    loan_type: str | None = None,
    officer_id: int | None = None,
) -> dict[str, Any]:
    if actor.role_key not in {"admin", "manager", "loan_officer"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Authorized staff role required to access portfolio reports.",
        )

    # Row-level scoping: Loan Officers may query ONLY applications assigned to them
    effective_officer_id = actor.user.user_id if actor.role_key == "loan_officer" else officer_id

    scoped_all = await list_applications(db, actor=actor)
    filtered = await list_applications(
        db,
        actor=actor,
        status_filter=status_filter,
        officer_id=effective_officer_id,
        loan_type=loan_type,
        date_from=date_from,
        date_to=date_to,
    )

    approved = 0
    rejected = 0
    pending_in_progress = 0
    returned_apps = 0
    total_amount = 0.0
    durations_hours: list[float] = []

    daily_counts: dict[str, int] = defaultdict(int)
    monthly_counts: dict[str, int] = defaultdict(int)
    status_counts: dict[str, int] = {st: 0 for st in REPORT_ALL_STATUSES}
    loan_type_agg: dict[str, dict[str, Any]] = {}

    s1_eval = 0
    s1_unavail = 0
    s1_acc = 0
    s1_rej = 0
    s1_sum = 0.0

    s2_eval = 0
    s2_unavail = 0
    s2_flagged = 0
    s2_below = 0
    s2_sum = 0.0
    bands = [
        {"key": "lt10", "label": "< 10% Low", "count": 0, "isFlaggedBand": False},
        {"key": "10_20", "label": "10%–20%", "count": 0, "isFlaggedBand": False},
        {"key": "20_30", "label": "20%–30% Watch", "count": 0, "isFlaggedBand": False},
        {"key": "30_45", "label": "30%–45% Flagged", "count": 0, "isFlaggedBand": True},
        {"key": "gt45", "label": "≥ 45% High", "count": 0, "isFlaggedBand": True},
    ]
    matrix = {
        "flagged": {"label": "Stage 2 Flagged (≥ 0.30 Watch)", "total": 0, "approved": 0, "rejected": 0, "returned": 0, "awaitingDecision": 0},
        "belowWatch": {"label": "Stage 2 Below Watch (< 0.30)", "total": 0, "approved": 0, "rejected": 0, "returned": 0, "awaitingDecision": 0},
        "unavailable": {"label": "Stage 2 Prediction Unavailable", "total": 0, "approved": 0, "rejected": 0, "returned": 0, "awaitingDecision": 0},
    }

    pending_verif_cases = 0
    missing_docs_cases = 0
    ready_count = 0
    escalated_count = 0
    unassigned_count = 0
    doc_pct_sum = 0.0
    officer_rows: dict[str, dict[str, Any]] = {}

    for app in filtered:
        st = app["status"]
        amt = float(app["requestedAmount"])
        total_amount += amt

        if st == "Approved":
            approved += 1
        elif st == "Rejected":
            rejected += 1
        elif st in WORKFLOW_ACTIVE_STATUSES:
            pending_in_progress += 1

        if any(d.get("outcome") == "Returned for Additional Information" for d in app.get("decisions", [])):
            returned_apps += 1

        latest_dec = _get_latest_valid_manager_decision(app)
        if st in {"Approved", "Rejected"} and latest_dec and latest_dec.get("decidedAt") and app.get("submittedAt"):
            sub_dt = datetime.fromisoformat(app["submittedAt"])
            dec_dt = datetime.fromisoformat(latest_dec["decidedAt"])
            if dec_dt >= sub_dt:
                durations_hours.append((dec_dt - sub_dt).total_seconds() / 3600.0)

        day_key = app["submissionDate"]
        daily_counts[day_key] += 1
        monthly_counts[day_key[:7]] += 1
        status_counts[st] = status_counts.get(st, 0) + 1

        lt = app["loanType"]
        if lt not in loan_type_agg:
            loan_type_agg[lt] = {"loanType": lt, "count": 0, "totalAmount": 0.0}
        loan_type_agg[lt]["count"] += 1
        loan_type_agg[lt]["totalAmount"] += amt

        fin = app["financial"]
        s1 = fin.get("stage1ProxyProb")
        s2 = fin.get("stage2DefaultProb")

        if isinstance(s1, (int, float)):
            s1_eval += 1
            s1_sum += s1
            if s1 >= 0.8:
                s1_acc += 1
            else:
                s1_rej += 1
        else:
            s1_unavail += 1

        if isinstance(s2, (int, float)):
            s2_eval += 1
            s2_sum += s2
            if s2 >= 0.3:
                s2_flagged += 1
                m_row = matrix["flagged"]
            else:
                s2_below += 1
                m_row = matrix["belowWatch"]

            if s2 < 0.10:
                bands[0]["count"] += 1
            elif s2 < 0.20:
                bands[1]["count"] += 1
            elif s2 < 0.30:
                bands[2]["count"] += 1
            elif s2 < 0.45:
                bands[3]["count"] += 1
            else:
                bands[4]["count"] += 1
        else:
            s2_unavail += 1
            m_row = matrix["unavailable"]

        m_row["total"] += 1
        if latest_dec and latest_dec["outcome"] == "Approved":
            m_row["approved"] += 1
        elif latest_dec and latest_dec["outcome"] == "Rejected":
            m_row["rejected"] += 1
        elif latest_dec and latest_dec["outcome"] == "Returned for Additional Information":
            m_row["returned"] += 1
        else:
            m_row["awaitingDecision"] += 1

        docs = app.get("documents", [])
        ver_cnt = sum(1 for d in docs if d["status"] == "Verified")
        miss_req = sum(1 for d in docs if d["required"] and d["status"] == "Missing")
        ver_pct = round((ver_cnt / len(docs)) * 100) if docs else 0
        doc_pct_sum += ver_pct

        if st == "Verification Pending":
            pending_verif_cases += 1
        if miss_req > 0:
            missing_docs_cases += 1
        if st == "Ready for Decision Review":
            ready_count += 1
        if st == "Escalated for Manager Review":
            escalated_count += 1
        off_name = app["assignedOfficer"] or "Unassigned"
        if off_name == "Unassigned":
            unassigned_count += 1

        if off_name not in officer_rows:
            officer_rows[off_name] = {
                "officer": off_name,
                "assignedCount": 0,
                "requestedVolume": 0.0,
                "pendingVerificationCount": 0,
                "readyOrEscalatedCount": 0,
                "finalizedCount": 0,
                "approvedCount": 0,
                "rejectedCount": 0,
                "recommendationNotesCount": 0,
                "_pctSum": 0.0,
            }
        orow = officer_rows[off_name]
        orow["assignedCount"] += 1
        orow["requestedVolume"] += amt
        if st == "Verification Pending" or miss_req > 0:
            orow["pendingVerificationCount"] += 1
        if st in {"Ready for Decision Review", "Escalated for Manager Review"}:
            orow["readyOrEscalatedCount"] += 1
        if st == "Approved":
            orow["approvedCount"] += 1
            orow["finalizedCount"] += 1
        elif st == "Rejected":
            orow["rejectedCount"] += 1
            orow["finalizedCount"] += 1
        orow["recommendationNotesCount"] += sum(
            1 for n in app.get("notes", []) if n.get("type") == "Officer Recommendation"
        )
        orow["_pctSum"] += ver_pct

    finalized = approved + rejected
    n_filtered = len(filtered)

    officer_perf = []
    for r in officer_rows.values():
        cnt = r["assignedCount"]
        pct_sum = r.pop("_pctSum")
        r["avgDocCompletionPercent"] = (pct_sum / cnt) if cnt > 0 else None
        officer_perf.append(r)
    officer_perf.sort(key=lambda r: (r["officer"] == "Unassigned", -r["assignedCount"], r["officer"]))

    role_label = ROLE_LABEL_MAP.get(actor.role_key, actor.role_key)
    scope = "assigned_only" if actor.role_key == "loan_officer" else "institution"

    return {
        "permissions": {
            "role": role_label,
            "allowed": True,
            "scope": scope,
            "assignedOfficerName": actor.user.full_name if scope == "assigned_only" else None,
            "readOnly": actor.role_key != "manager",
            "canExportCsv": True,
            "notice": (
                f"Loan Officer Scoped Reporting ({actor.user.full_name}): FastAPI + MySQL server-enforced row filtering."
                if scope == "assigned_only"
                else f"{role_label} Server-Enforced Reporting: Authoritative MySQL 8 institution-wide analytics."
            ),
        },
        "authorized": True,
        "meta": {
            "datasetMode": "Authoritative MySQL 8 Database (FastAPI Backend)",
            "overviewNote": (
                "Metrics are queried dynamically from MySQL 8 applications, predictions, and Manager decisions — "
                "strictly separated from the illustrative 148-record Overview Portfolio Snapshot."
            ),
            "scopedTotal": len(scoped_all),
            "filteredTotal": n_filtered,
            "fullInteractiveRegistryTotal": len(scoped_all),
        },
        "portfolio": {
            "totalApplications": n_filtered,
            "scopedTotal": len(scoped_all),
            "approvedCount": approved,
            "rejectedCount": rejected,
            "pendingInProgressCount": pending_in_progress,
            "returnedAppsCount": returned_apps,
            "finalizedCount": finalized,
            "totalRequestedAmount": total_amount,
            "avgRequestedAmount": (total_amount / n_filtered) if n_filtered > 0 else None,
            "approvalRate": (approved / finalized * 100.0) if finalized > 0 else None,
            "rejectionRate": (rejected / finalized * 100.0) if finalized > 0 else None,
            "avgProcessingHours": (sum(durations_hours) / len(durations_hours)) if durations_hours else None,
            "validTimestampSampleSize": len(durations_hours),
        },
        "trends": {
            "dailySeries": [
                {
                    "key": k,
                    "label": datetime.strptime(k, "%Y-%m-%d").strftime("%d %b"),
                    "count": daily_counts[k],
                }
                for k in sorted(daily_counts.keys())
            ],
            "monthlySeries": [
                {
                    "key": k,
                    "label": datetime.strptime(k, "%Y-%m").strftime("%b %Y"),
                    "count": monthly_counts[k],
                }
                for k in sorted(monthly_counts.keys())
            ],
            "statusDistribution": [
                {"status": k, "count": v}
                for k, v in status_counts.items()
                if v > 0 or n_filtered == 0
            ],
            "loanTypeDistribution": sorted(
                [
                    {
                        **row,
                        "sharePercent": (row["count"] / n_filtered * 100.0) if n_filtered > 0 else 0.0,
                    }
                    for row in loan_type_agg.values()
                ],
                key=lambda r: (-r["count"], r["loanType"]),
            ),
        },
        "riskAnalytics": {
            "stage1": {
                "evaluatedCount": s1_eval,
                "unavailableCount": s1_unavail,
                "acceptedProxyCount": s1_acc,
                "rejectedProxyCount": s1_rej,
                "acceptedProxyRate": (s1_acc / s1_eval * 100.0) if s1_eval > 0 else None,
                "meanProxyProb": (s1_sum / s1_eval) if s1_eval > 0 else None,
                "threshold": 0.80,
            },
            "stage2": {
                "evaluatedCount": s2_eval,
                "unavailableCount": s2_unavail,
                "flaggedCount": s2_flagged,
                "belowWatchCount": s2_below,
                "flaggedShareRate": (s2_flagged / s2_eval * 100.0) if s2_eval > 0 else None,
                "meanRiskScore": (s2_sum / s2_eval) if s2_eval > 0 else None,
                "threshold": 0.30,
            },
            "riskBands": bands,
            "decisionComparisonMatrix": [
                matrix["flagged"],
                matrix["belowWatch"],
                *([matrix["unavailable"]] if matrix["unavailable"]["total"] > 0 else []),
            ],
        },
        "operational": {
            "pendingVerificationCases": pending_verif_cases,
            "missingRequiredDocsCases": missing_docs_cases,
            "readyForDecisionCount": ready_count,
            "escalatedForManagerCount": escalated_count,
            "unassignedCount": unassigned_count,
            "avgDocCompletionPercent": (doc_pct_sum / n_filtered) if n_filtered > 0 else None,
            "officerPerformance": officer_perf,
        },
        "filteredRecords": filtered,
        "academicEvaluation": get_academic_evaluation_summary(),
    }


def get_academic_evaluation_summary() -> dict[str, Any]:
    """
    Validated empirical evaluation metrics extracted verbatim from notebooks 04–10
    and fitted joblib model artifacts (never fabricated at runtime).
    """
    return {
        "sourceScope": "Offline Notebook Evaluation (Notebooks 04–10 & Saved Joblib Pipelines)",
        "isOperationalPortfolioData": False,
        "tasks": [
            {
                "stage": "Stage 1",
                "taskName": "Historical Approval Outcome Proxy",
                "algorithm": "Random Forest (66 encoded features from 4 inputs)",
                "threshold": 0.80,
                "evalSplit": "Held-out random test split (N = 17,880; Rejected = 16,533, Accepted = 1,347)",
                "rocAuc": 0.9463,
                "prAuc": 0.6281,
                "accuracy": 0.9497,
                "precisionPos": 0.6462,
                "recallPos": 0.7335,
                "f1Pos": 0.6871,
                "confusion": {"tn": 15992, "fp": 541, "fn": 359, "tp": 988},
                "baselineRef": {"threshold": 0.50, "fp": 1666, "fn": 154, "costInr": 11816000},
                "selectedCost": {"fpUnitCostInr": 7000, "fnUnitCostInr": 1000, "totalCostInr": 4146000, "costPerRecordInr": 231.88},
                "allRejectCostInr": 1347000,
                "featureImportance": [
                    {"feature": "employment_length", "metric": "Gini sum (1-hot)", "value": 0.8280},
                    {"feature": "dti_percent", "metric": "Gini", "value": 0.1061},
                    {"feature": "loan_amount", "metric": "Gini", "value": 0.0596},
                    {"feature": "state", "metric": "Gini sum (1-hot)", "value": 0.0063},
                ],
            },
            {
                "stage": "Stage 2",
                "taskName": "Future Repayment-Risk Prediction",
                "algorithm": "LightGBM (Expanded 24 features, moderate class weighting)",
                "threshold": 0.30,
                "evalSplit": "Unused temporal holdout 2015-08 to 2015-12 (N = 105,045; Paid = 89,605, Default = 15,440)",
                "rocAuc": 0.7061,
                "prAuc": 0.2855,
                "accuracy": 0.6787,
                "precisionPos": 0.2519,
                "recallPos": 0.6021,
                "f1Pos": 0.3552,
                "confusion": {"tn": 61997, "fp": 27608, "fn": 6143, "tp": 9297},
                "featureImportance": [
                    {"feature": "addr_state", "metric": "Split count", "value": 978},
                    {"feature": "sub_grade", "metric": "Split count", "value": 602},
                    {"feature": "annual_inc", "metric": "Split count", "value": 274},
                    {"feature": "emp_length", "metric": "Split count", "value": 237},
                    {"feature": "total_rev_hi_lim", "metric": "Split count", "value": 181},
                    {"feature": "purpose", "metric": "Split count", "value": 174},
                    {"feature": "dti", "metric": "Split count", "value": 171},
                    {"feature": "fico_range_low", "metric": "Split count", "value": 168},
                ],
            },
        ],
        "fairnessEvaluation": {
            "source": "Notebook 06 — Stage 1 Random Forest at threshold 0.50 (N = 17,880)",
            "note": "Employment tenure subgroup error rates show stark False Positive / False Negative disparity. Stage 2 demographic fairness was not evaluated because LendingClub data excludes protected demographic attributes.",
            "subgroups": [
                {"attribute": "Employment Length", "group": "< 1 year", "n": 13883, "fpr": 0.000, "fnr": 1.000},
                {"attribute": "Employment Length", "group": "5 years", "n": 1441, "fpr": 0.386, "fnr": 0.145},
                {"attribute": "Employment Length", "group": "10+ years", "n": 678, "fpr": 0.937, "fnr": 0.000},
                {"attribute": "Employment Length", "group": "Other groups", "n": 740, "fpr": 0.978, "fnr": 0.000},
                {"attribute": "Employment Length", "group": "Missing", "n": 620, "fpr": 0.616, "fnr": 0.116},
            ],
        },
    }


def render_applications_csv(snapshot: dict[str, Any]) -> str:
    headers = [
        "Application ID",
        "Applicant",
        "State",
        "Loan Type",
        "Requested Amount (USD)",
        "Tenure",
        "Submission Date",
        "Assigned Officer",
        "Current Status",
        "DTI (%)",
        "FICO Lower Bound",
        "Revolving Util (%)",
        "Docs Verified",
        "Docs Total",
        "Missing Required Docs",
        "Stage 1 Proxy Prob",
        "Stage 2 Risk Prob",
        "Stage 2 Watch Flag (>=0.30)",
        "Latest Manager Decision",
        "Latest Decision Actor",
        "Latest Decision Timestamp",
        "Data Source",
    ]
    lines = [",".join(sanitize_csv_cell(h) for h in headers)]
    for app in snapshot.get("filteredRecords", []):
        docs = app.get("documents", [])
        ver_cnt = sum(1 for d in docs if d["status"] == "Verified")
        miss_req = sum(1 for d in docs if d["required"] and d["status"] == "Missing")
        fin = app["financial"]
        s1 = fin.get("stage1ProxyProb")
        s2 = fin.get("stage2DefaultProb")
        latest_dec = _get_latest_valid_manager_decision(app)
        row = [
            app["id"],
            app["applicantName"],
            app["state"],
            app["loanType"],
            int(round(app["requestedAmount"])),
            app["tenure"],
            app["submissionDate"],
            app["assignedOfficer"],
            app["status"],
            fin.get("dtiPercent") if fin.get("dtiPercent") is not None else "Unavailable",
            fin.get("ficoRangeLow") if fin.get("ficoRangeLow") is not None else "Unavailable",
            fin.get("revolvingUtil") if fin.get("revolvingUtil") is not None else "Unavailable",
            ver_cnt,
            len(docs),
            miss_req,
            f"{s1*100:.1f}%" if isinstance(s1, (int, float)) else "Unavailable",
            f"{s2*100:.1f}%" if isinstance(s2, (int, float)) else "Unavailable",
            ("Yes" if s2 >= 0.30 else "No") if isinstance(s2, (int, float)) else "Unavailable",
            latest_dec["outcome"] if latest_dec else "None",
            latest_dec["actor"] if latest_dec else "",
            latest_dec["timestamp"] if latest_dec else "",
            "Authoritative MySQL 8 Export",
        ]
        lines.append(",".join(sanitize_csv_cell(v) for v in row))
    return "\r\n".join(lines)


def render_officers_csv(snapshot: dict[str, Any]) -> str:
    headers = [
        "Assigned Officer",
        "Assigned Applications",
        "Total Requested Amount (USD)",
        "Pending Verification / Missing Docs",
        "Ready or Escalated for Decision",
        "Finalized Decisions",
        "Approved",
        "Rejected",
        "Officer Recommendation Notes",
        "Avg Doc Completion (%)",
        "Data Source",
    ]
    lines = [",".join(sanitize_csv_cell(h) for h in headers)]
    for r in snapshot.get("operational", {}).get("officerPerformance", []):
        row = [
            r["officer"],
            r["assignedCount"],
            int(round(r["requestedVolume"])),
            r["pendingVerificationCount"],
            r["readyOrEscalatedCount"],
            r["finalizedCount"],
            r["approvedCount"],
            r["rejectedCount"],
            r["recommendationNotesCount"],
            f"{r['avgDocCompletionPercent']:.1f}" if r["avgDocCompletionPercent"] is not None else "N/A",
            "Authoritative MySQL 8 Export",
        ]
        lines.append(",".join(sanitize_csv_cell(v) for v in row))
    return "\r\n".join(lines)


async def get_overview_illustrative_snapshot(
    db: AsyncSession, *, actor: AuthenticatedActor
) -> dict[str, Any]:
    """Fetch isolated 148-record illustrative snapshot for Overview Dashboard without merging into applications."""
    if actor.role_key not in {"admin", "manager", "loan_officer"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Employee workspace overview is restricted to authorized staff roles.",
        )

    snap = (
        await db.execute(
            select(OverviewPortfolioSnapshot).where(
                OverviewPortfolioSnapshot.institution_id == actor.institution_id,
                OverviewPortfolioSnapshot.snapshot_key == "stage1_overview_148",
            )
        )
    ).scalar_one_or_none()

    if snap is None:
        return {"present": False, "is_illustrative": True, "record_count": 0, "payload": None}

    return {
        "present": True,
        "snapshot_key": snap.snapshot_key,
        "snapshot_label": snap.snapshot_label,
        "record_count": snap.record_count,
        "is_illustrative": bool(snap.is_illustrative),
        "payload": snap.payload_json,
    }

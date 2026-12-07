"""
Meridian Credit — Application Integrity & Anomaly Detection Engine.

Deterministic, transparent, MySQL-backed integrity screening across 5 categories:
  A. Duplicate Application Detection
  B. Duplicate Document Detection (SHA-256 checksums + metadata consistency)
  C. Financial Information Consistency
  D. Employment & Applicant Information Consistency
  E. Unusual Application Patterns

Safeguards:
  - Uses existing MySQL 8 records only (no fabricated OCR, no external sources, no extra ML model).
  - Never auto-merges, auto-deletes, auto-approves, or auto-rejects applications.
  - Never labels anomalies as proven fraud; preserves distinction between confirmed data mismatch,
    possible duplicate, incomplete record, and unverified pattern.
  - Idempotent reconciliation by (application_id, dedup_key): repeated scans never create duplicates.
"""

from __future__ import annotations

import csv
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from io import StringIO
import re
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import ensure_utc, utc_now
from app.core.rbac import (
    AuthenticatedActor,
    assert_application_read_access,
    assert_application_write_access,
)
from app.models.applications import (
    ApplicantFinancialProfile,
    ApplicationDocument,
    LoanApplication,
)
from app.models.governance import AuditLog
from app.models.identity import User
from app.models.integrity import (
    IntegrityCheck,
    IntegrityFinding,
    IntegrityReview,
    IntegrityRuleConfig,
)
from app.schemas.integrity import (
    IntegrityResolutionRequest,
    IntegrityReviewRequest,
    IntegrityRuleConfigUpdateRequest,
)

# Canonical rule catalog (admin-configurable enablement & lookback windows)
RULE_CATALOG: dict[str, dict[str, Any]] = {
    "DUP_APP_EXACT_IDENTITY": {
        "category": "Duplicate Application",
        "default_window_days": 90,
        "description": "Detects another application with identical normalized identity, loan type, and near-identical amount.",
    },
    "DUP_APP_SAME_APPLICANT": {
        "category": "Duplicate Application",
        "default_window_days": 180,
        "description": "Detects multiple applications from the same normalized email or phone number.",
    },
    "DUP_APP_SIMILAR_PROFILE": {
        "category": "Duplicate Application",
        "default_window_days": 90,
        "description": "Detects potentially similar applications matching normalized name, state, and amount within 10%.",
    },
    "DUP_DOC_SAME_APP_REPEAT": {
        "category": "Duplicate Document",
        "default_window_days": 365,
        "description": "Detects identical SHA-256 files uploaded under multiple document categories on the same application.",
    },
    "DUP_DOC_CROSS_APP_SHARED": {
        "category": "Duplicate Document",
        "default_window_days": 365,
        "description": "Detects identical SHA-256 files uploaded across different application records.",
    },
    "DOC_METADATA_MISMATCH": {
        "category": "Duplicate Document",
        "default_window_days": 365,
        "description": "Detects filename extension vs detected MIME type inconsistencies on uploaded documents.",
    },
    "FIN_ANNUAL_MONTHLY_MISMATCH": {
        "category": "Financial Consistency",
        "default_window_days": 365,
        "description": "Detects conflict (>5% and >$100) between declared annual income and monthly_income * 12.",
    },
    "FIN_DTI_OBLIGATION_MISMATCH": {
        "category": "Financial Consistency",
        "default_window_days": 365,
        "description": "Detects declared DTI significantly lower than implied minimum obligation-to-income ratio.",
    },
    "FIN_INSTALLMENT_AMOUNT_INCONSISTENT": {
        "category": "Financial Consistency",
        "default_window_days": 365,
        "description": "Detects scheduled installment mathematically inconsistent with requested loan amount and tenure.",
    },
    "FIN_MANDATORY_INCOMPLETE": {
        "category": "Financial Consistency",
        "default_window_days": 365,
        "description": "Informational notice when Stage 2 financial/credit terms are not yet recorded (never suspicious).",
    },
    "EMP_CROSS_APP_EMPLOYER_MISMATCH": {
        "category": "Employment & Identity Consistency",
        "default_window_days": 180,
        "description": "Detects conflicting normalized employer or occupation across related applications for the same contact.",
    },
    "EMP_LENGTH_CONFLICT": {
        "category": "Employment & Identity Consistency",
        "default_window_days": 365,
        "description": "Detects employment status/length conflicts with DOB or declared employer/income.",
    },
    "EMP_SHARED_CONTACT_DIFF_NAME": {
        "category": "Employment & Identity Consistency",
        "default_window_days": 365,
        "description": "Detects different normalized applicant names sharing the exact same normalized email or phone.",
    },
    "PAT_RAPID_REPEAT_SUBMISSIONS": {
        "category": "Unusual Application Pattern",
        "default_window_days": 30,
        "description": "Detects repeated applications from the same contact within the configurable lookback window.",
    },
    "PAT_SHARED_DOC_UNRELATED_APPLICANTS": {
        "category": "Unusual Application Pattern",
        "default_window_days": 365,
        "description": "Detects identical supporting document SHA-256 shared across unrelated applicant identities.",
    },
    "PAT_CLUSTER_SHARED_CONTACT_OR_ADDRESS": {
        "category": "Unusual Application Pattern",
        "default_window_days": 180,
        "description": "Detects clusters of 3+ applications sharing the same normalized residential address or phone.",
    },
    "PAT_REPEATED_FINANCIAL_CONFLICTS": {
        "category": "Unusual Application Pattern",
        "default_window_days": 60,
        "description": "Detects >25% declared annual income discrepancies across repeated applications for the same applicant.",
    },
}

UNRESOLVED_STATUSES = {"Open", "Under Review"}
BLOCKING_ACK_SEVERITIES = {"High", "Medium"}

_COMPANY_SUFFIX_RE = re.compile(r"\b(inc|llc|ltd|corp|corporation|co|company|plc|pvt|private|limited)\b\.?")


def _norm_text(val: str | None) -> str:
    if not val:
        return ""
    cleaned = re.sub(r"[^a-z0-9\s]", " ", val.strip().lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def _norm_company(val: str | None) -> str:
    base = _norm_text(val)
    if not base:
        return ""
    stripped = _COMPANY_SUFFIX_RE.sub("", base)
    return re.sub(r"\s+", " ", stripped).strip()


def _norm_email(val: str | None) -> str:
    return (val or "").strip().lower()


def _norm_phone(val: str | None) -> str:
    digits = re.sub(r"\D+", "", val or "")
    if len(digits) < 7:
        return ""
    return digits[-10:] if len(digits) >= 10 else digits


def _short_hash(sha256: str | None) -> str:
    return (sha256 or "")[:12]


def _parse_emp_years(emp_length: str | None) -> int | None:
    if not emp_length:
        return None
    s = emp_length.strip().lower()
    if s.startswith("<"):
        return 0
    m = re.search(r"(\d+)", s)
    return int(m.group(1)) if m else None


def _sanitize_csv_cell(val: Any) -> str:
    if val is None:
        return ""
    text = str(val).replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    if text and text[0] in ("=", "+", "-", "@", "\t"):
        return f"'{text}"
    return text


async def _load_rule_configs(db: AsyncSession, institution_id: int) -> dict[str, dict[str, Any]]:
    rows = (
        await db.execute(
            select(IntegrityRuleConfig).where(IntegrityRuleConfig.institution_id == institution_id)
        )
    ).scalars().all()
    by_rule = {r.rule_id: r for r in rows}
    merged: dict[str, dict[str, Any]] = {}
    for rule_id, meta in RULE_CATALOG.items():
        cfg = by_rule.get(rule_id)
        merged[rule_id] = {
            "rule_id": rule_id,
            "category": meta["category"],
            "description": meta["description"],
            "is_enabled": bool(cfg.is_enabled) if cfg is not None else True,
            "window_days": int(cfg.window_days) if cfg is not None else int(meta["default_window_days"]),
            "updated_at": ensure_utc(cfg.updated_at).isoformat() if cfg and cfg.updated_at else None,
        }
    return merged


async def _load_app_for_integrity(
    db: AsyncSession, app_code: str
) -> tuple[LoanApplication, ApplicantFinancialProfile | None]:
    app = (
        await db.execute(
            select(LoanApplication).where(
                LoanApplication.application_code == app_code,
                LoanApplication.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if app is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found.")
    prof = (
        await db.execute(
            select(ApplicantFinancialProfile).where(
                ApplicantFinancialProfile.application_id == app.application_id
            )
        )
    ).scalar_one_or_none()
    return app, prof


async def _serialize_findings(
    db: AsyncSession,
    findings: list[IntegrityFinding],
    *,
    include_reviews: bool = True,
) -> list[dict[str, Any]]:
    if not findings:
        return []

    app_ids = {f.application_id for f in findings}
    user_ids = {
        uid
        for f in findings
        for uid in (f.assigned_reviewer_user_id, f.resolved_by_user_id)
        if uid is not None
    }
    finding_ids = [f.finding_id for f in findings]

    app_rows = (
        await db.execute(
            select(LoanApplication.application_id, LoanApplication.application_code, LoanApplication.applicant_name).where(
                LoanApplication.application_id.in_(app_ids)
            )
        )
    ).all()
    apps_by_id = {aid: (code, name) for aid, code, name in app_rows}

    users_by_id: dict[int, str] = {}
    if user_ids:
        u_rows = (
            await db.execute(select(User.user_id, User.full_name).where(User.user_id.in_(user_ids)))
        ).all()
        users_by_id = {uid: name for uid, name in u_rows}

    reviews_by_finding: dict[int, list[dict[str, Any]]] = {fid: [] for fid in finding_ids}
    if include_reviews:
        rev_rows = (
            await db.execute(
                select(IntegrityReview)
                .where(IntegrityReview.finding_id.in_(finding_ids))
                .order_by(desc(IntegrityReview.created_at), desc(IntegrityReview.review_id))
            )
        ).scalars().all()
        for rev in rev_rows:
            reviews_by_finding[rev.finding_id].append(
                {
                    "reviewId": rev.review_id,
                    "action": rev.action,
                    "previousStatus": rev.previous_status,
                    "newStatus": rev.new_status,
                    "comment": rev.comment,
                    "resolutionReason": rev.resolution_reason,
                    "actorName": rev.actor_name,
                    "actorRole": rev.actor_role,
                    "createdAt": ensure_utc(rev.created_at).isoformat(),  # type: ignore[union-attr]
                }
            )

    sev_rank = {"High": 0, "Medium": 1, "Low": 2, "Informational": 3}
    status_rank = {"Open": 0, "Under Review": 1, "Unable to Verify": 2, "Resolved": 3, "False Positive": 4}
    sorted_findings = sorted(
        findings,
        key=lambda f: (status_rank.get(f.status, 9), sev_rank.get(f.severity, 9), -f.finding_id),
    )

    out: list[dict[str, Any]] = []
    for f in sorted_findings:
        app_code, app_name = apps_by_id.get(f.application_id, (str(f.application_id), "Unknown"))
        out.append(
            {
                "findingId": f.finding_id,
                "findingCode": f.finding_code,
                "applicationId": app_code,
                "applicantName": app_name,
                "category": f.category,
                "ruleId": f.rule_id,
                "classification": f.classification,
                "severity": f.severity,
                "title": f.title,
                "explanation": f.explanation,
                "evidence": f.evidence_json,
                "status": f.status,
                "assignedReviewerId": f.assigned_reviewer_user_id,
                "assignedReviewerName": users_by_id.get(f.assigned_reviewer_user_id) if f.assigned_reviewer_user_id else None,
                "reviewerComments": f.reviewer_comments,
                "resolutionReason": f.resolution_reason,
                "resolvedByName": users_by_id.get(f.resolved_by_user_id) if f.resolved_by_user_id else None,
                "resolvedAt": ensure_utc(f.resolved_at).isoformat() if f.resolved_at else None,
                "detectedAt": ensure_utc(f.detected_at).isoformat(),  # type: ignore[union-attr]
                "lastDetectedAt": ensure_utc(f.last_detected_at).isoformat(),  # type: ignore[union-attr]
                "updatedAt": ensure_utc(f.updated_at).isoformat(),  # type: ignore[union-attr]
                "reviews": reviews_by_finding.get(f.finding_id, []),
            }
        )
    return out


async def run_integrity_check(
    db: AsyncSession,
    *,
    app_code: str,
    actor: AuthenticatedActor,
) -> dict[str, Any]:
    """
    Execute all enabled deterministic integrity rules for an application, reconcile findings
    idempotently in MySQL 8, record scan summary and audit logs, and return full summary.
    """
    app, prof = await _load_app_for_integrity(db, app_code)
    assert_application_read_access(actor, app)
    if actor.role_key == "loan_officer":
        assert_application_write_access(actor, app, allowed_roles={"loan_officer"})
    elif actor.role_key not in {"manager", "admin"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions.")

    started_at = utc_now()
    rule_cfgs = await _load_rule_configs(db, app.institution_id)

    db.add(
        AuditLog(
            institution_id=actor.institution_id,
            actor_user_id=actor.user.user_id,
            actor_email=actor.user.email,
            actor_role=actor.role_key,
            event_type="INTEGRITY_CHECK_STARTED",
            entity_type="loan_application",
            entity_id=app.application_code,
            summary=f"Started application integrity check on {app.application_code}.",
            created_at=started_at,
        )
    )

    # Load all active peer applications & financial profiles in same institution
    peer_rows = (
        await db.execute(
            select(LoanApplication, ApplicantFinancialProfile)
            .outerjoin(
                ApplicantFinancialProfile,
                ApplicantFinancialProfile.application_id == LoanApplication.application_id,
            )
            .where(
                LoanApplication.institution_id == app.institution_id,
                LoanApplication.deleted_at.is_(None),
            )
        )
    ).all()

    other_apps: list[tuple[LoanApplication, ApplicantFinancialProfile | None]] = [
        (a, p) for a, p in peer_rows if a.application_id != app.application_id
    ]

    # Load documents for this app + all institution documents with SHA-256 checksums
    app_docs = list(
        (
            await db.execute(
                select(ApplicationDocument).where(
                    ApplicationDocument.application_id == app.application_id,
                    ApplicationDocument.deleted_at.is_(None),
                )
            )
        ).scalars().all()
    )
    all_hashed_docs = (
        await db.execute(
            select(ApplicationDocument, LoanApplication)
            .join(LoanApplication, LoanApplication.application_id == ApplicationDocument.application_id)
            .where(
                LoanApplication.institution_id == app.institution_id,
                LoanApplication.deleted_at.is_(None),
                ApplicationDocument.deleted_at.is_(None),
                ApplicationDocument.sha256_checksum.is_not(None),
            )
        )
    ).all()

    candidates: list[dict[str, Any]] = []
    unavailable_checks: list[str] = [
        "Document-extracted income vs. declared income comparison unavailable (no verified OCR/document extraction values present)."
    ]
    rules_evaluated = 0

    def _enabled(rid: str) -> bool:
        return bool(rule_cfgs.get(rid, {}).get("is_enabled", True))

    def _window(rid: str) -> int:
        return int(rule_cfgs.get(rid, {}).get("window_days", 30))

    my_email = _norm_email(app.applicant_email)
    my_phone = _norm_phone(app.applicant_phone)
    my_name = _norm_text(app.applicant_name)
    my_addr = _norm_text(app.residential_address)
    my_amt = float(app.requested_amount)
    my_sub = ensure_utc(app.submitted_at) or started_at

    # ------------------------------------------------------------------
    # CATEGORY A: DUPLICATE APPLICATION DETECTION
    # ------------------------------------------------------------------
    exact_matches: list[LoanApplication] = []
    same_applicant_matches: list[LoanApplication] = []
    similar_matches: list[LoanApplication] = []

    for peer, _peer_prof in other_apps:
        p_email = _norm_email(peer.applicant_email)
        p_phone = _norm_phone(peer.applicant_phone)
        p_name = _norm_text(peer.applicant_name)
        p_amt = float(peer.requested_amount)
        email_match = bool(my_email and p_email == my_email)
        phone_match = bool(my_phone and p_phone == my_phone)
        name_match = bool(my_name and p_name == my_name)
        amt_close_5 = abs(my_amt - p_amt) <= max(100.0, my_amt * 0.05)
        amt_close_10 = abs(my_amt - p_amt) <= max(250.0, my_amt * 0.10)
        dob_conflict = bool(app.applicant_dob and peer.applicant_dob and app.applicant_dob != peer.applicant_dob)

        if email_match and name_match and not dob_conflict and peer.loan_type == app.loan_type and amt_close_5:
            exact_matches.append(peer)
        elif (email_match or phone_match) and name_match:
            same_applicant_matches.append(peer)
        elif name_match and peer.state_code == app.state_code and amt_close_10:
            similar_matches.append(peer)

    if _enabled("DUP_APP_EXACT_IDENTITY"):
        rules_evaluated += 1
        if exact_matches:
            codes = sorted(p.application_code for p in exact_matches)
            candidates.append(
                {
                    "category": "Duplicate Application",
                    "rule_id": "DUP_APP_EXACT_IDENTITY",
                    "dedup_key": f"DUP_APP_EXACT_IDENTITY:{','.join(codes)}",
                    "classification": "Possible Duplicate",
                    "severity": "High",
                    "title": f"Potential exact duplicate of {', '.join(codes)}",
                    "explanation": (
                        f"Application shares the same normalized applicant name, email, loan type ({app.loan_type}), "
                        f"and requested amount within 5% as {', '.join(codes)}. Manual review is required before proceeding."
                    ),
                    "evidence": {
                        "matchedApplicationCodes": codes,
                        "matchedFields": ["applicant_name", "applicant_email", "loan_type", "requested_amount"],
                    },
                }
            )

    if _enabled("DUP_APP_SAME_APPLICANT"):
        rules_evaluated += 1
        if same_applicant_matches:
            codes = sorted(p.application_code for p in same_applicant_matches)
            candidates.append(
                {
                    "category": "Duplicate Application",
                    "rule_id": "DUP_APP_SAME_APPLICANT",
                    "dedup_key": f"DUP_APP_SAME_APPLICANT:{','.join(codes)}",
                    "classification": "Possible Duplicate",
                    "severity": "Medium",
                    "title": f"Multiple applications from same applicant ({', '.join(codes)})",
                    "explanation": (
                        f"Normalized applicant identity and contact details also appear on {', '.join(codes)}. "
                        "Confirm whether this is a separate credit request or a duplicate submission."
                    ),
                    "evidence": {
                        "matchedApplicationCodes": codes,
                        "matchedFields": ["applicant_name", "contact_identity"],
                    },
                }
            )

    if _enabled("DUP_APP_SIMILAR_PROFILE"):
        rules_evaluated += 1
        if similar_matches:
            codes = sorted(p.application_code for p in similar_matches)
            candidates.append(
                {
                    "category": "Duplicate Application",
                    "rule_id": "DUP_APP_SIMILAR_PROFILE",
                    "dedup_key": f"DUP_APP_SIMILAR_PROFILE:{','.join(codes)}",
                    "classification": "Possible Duplicate",
                    "severity": "Low",
                    "title": f"Similar application profile detected ({', '.join(codes)})",
                    "explanation": (
                        f"Another application ({', '.join(codes)}) shares the same normalized applicant name, state ({app.state_code}), "
                        "and requested amount within 10% under different contact details."
                    ),
                    "evidence": {
                        "matchedApplicationCodes": codes,
                        "matchedFields": ["applicant_name", "state_code", "requested_amount"],
                    },
                }
            )

    # ------------------------------------------------------------------
    # CATEGORY B: DUPLICATE DOCUMENT DETECTION (SHA-256 + METADATA)
    # ------------------------------------------------------------------
    uploaded_app_docs = [d for d in app_docs if d.sha256_checksum]
    if not uploaded_app_docs:
        unavailable_checks.append(
            "SHA-256 duplicate document comparison unavailable: no supporting files have been uploaded to this application yet."
        )

    if _enabled("DUP_DOC_SAME_APP_REPEAT"):
        rules_evaluated += 1
        by_hash: dict[str, list[ApplicationDocument]] = {}
        for d in uploaded_app_docs:
            by_hash.setdefault(d.sha256_checksum or "", []).append(d)
        for sha, docs_list in by_hash.items():
            if len(docs_list) >= 2:
                cats = sorted(d.document_name for d in docs_list)
                candidates.append(
                    {
                        "category": "Duplicate Document",
                        "rule_id": "DUP_DOC_SAME_APP_REPEAT",
                        "dedup_key": f"DUP_DOC_SAME_APP_REPEAT:{_short_hash(sha)}",
                        "classification": "Confirmed Data Mismatch",
                        "severity": "Medium",
                        "title": "Identical file uploaded across multiple document categories",
                        "explanation": (
                            f"The exact same file (SHA-256 prefix {_short_hash(sha)}) was uploaded under multiple categories "
                            f"on this application: {', '.join(cats)}."
                        ),
                        "evidence": {
                            "sha256Prefix": _short_hash(sha),
                            "documentIds": [d.document_id for d in docs_list],
                            "documentCategories": cats,
                        },
                    }
                )

    cross_doc_unrelated: list[dict[str, Any]] = []
    if _enabled("DUP_DOC_CROSS_APP_SHARED"):
        rules_evaluated += 1
        for d in uploaded_app_docs:
            sha = d.sha256_checksum or ""
            peer_matches = [
                (pd, pa)
                for pd, pa in all_hashed_docs
                if pd.sha256_checksum == sha and pa.application_id != app.application_id
            ]
            if peer_matches:
                peer_codes = sorted({pa.application_code for _, pa in peer_matches})
                unrelated_codes = sorted(
                    {
                        pa.application_code
                        for _, pa in peer_matches
                        if _norm_text(pa.applicant_name) != my_name and _norm_email(pa.applicant_email) != my_email
                    }
                )
                if unrelated_codes:
                    cross_doc_unrelated.append(
                        {
                            "sha256Prefix": _short_hash(sha),
                            "documentId": d.document_id,
                            "documentName": d.document_name,
                            "unrelatedApplicationCodes": unrelated_codes,
                        }
                    )
                candidates.append(
                    {
                        "category": "Duplicate Document",
                        "rule_id": "DUP_DOC_CROSS_APP_SHARED",
                        "dedup_key": f"DUP_DOC_CROSS_APP_SHARED:{_short_hash(sha)}:{','.join(peer_codes)}",
                        "classification": "Possible Duplicate",
                        "severity": "High",
                        "title": f"Identical document uploaded on {', '.join(peer_codes)}",
                        "explanation": (
                            f"Document '{d.document_name}' (SHA-256 prefix {_short_hash(sha)}) matches a file already uploaded "
                            f"on application(s) {', '.join(peer_codes)}. Verify document provenance manually."
                        ),
                        "evidence": {
                            "sha256Prefix": _short_hash(sha),
                            "sourceDocumentId": d.document_id,
                            "sourceDocumentCategory": d.document_name,
                            "matchedApplicationCodes": peer_codes,
                            "matchedDocumentIds": [pd.document_id for pd, _ in peer_matches],
                        },
                    }
                )

    if _enabled("DOC_METADATA_MISMATCH"):
        rules_evaluated += 1
        mime_ext_map = {
            "application/pdf": (".pdf",),
            "image/png": (".png",),
            "image/jpeg": (".jpg", ".jpeg"),
        }
        for d in uploaded_app_docs:
            fname = (d.original_filename or "").lower()
            allowed_exts = mime_ext_map.get(d.mime_type or "", ())
            if fname and allowed_exts and not any(fname.endswith(ext) for ext in allowed_exts):
                candidates.append(
                    {
                        "category": "Duplicate Document",
                        "rule_id": "DOC_METADATA_MISMATCH",
                        "dedup_key": f"DOC_METADATA_MISMATCH:{d.document_id}",
                        "classification": "Unverified Pattern",
                        "severity": "Low",
                        "title": f"Document filename extension disagrees with file format ({d.document_name})",
                        "explanation": (
                            f"Uploaded filename '{d.original_filename}' does not match detected MIME type '{d.mime_type}'. "
                            "Inspect the document to confirm it is unaltered."
                        ),
                        "evidence": {
                            "documentId": d.document_id,
                            "documentCategory": d.document_name,
                            "originalFilename": d.original_filename,
                            "detectedMimeType": d.mime_type,
                        },
                    }
                )

    # ------------------------------------------------------------------
    # CATEGORY C: FINANCIAL INFORMATION CONSISTENCY
    # ------------------------------------------------------------------
    if prof is not None:
        annual_inc = float(prof.annual_income) if prof.annual_income is not None else None
        monthly_inc = float(prof.monthly_income) if prof.monthly_income is not None else None

        if _enabled("FIN_ANNUAL_MONTHLY_MISMATCH"):
            rules_evaluated += 1
            if annual_inc and monthly_inc and annual_inc > 0 and monthly_inc > 0:
                implied_annual = monthly_inc * 12.0
                diff = abs(annual_inc - implied_annual)
                pct_diff = (diff / annual_inc) * 100.0
                if diff > 100.0 and pct_diff > 5.0:
                    candidates.append(
                        {
                            "category": "Financial Consistency",
                            "rule_id": "FIN_ANNUAL_MONTHLY_MISMATCH",
                            "dedup_key": "FIN_ANNUAL_MONTHLY_MISMATCH",
                            "classification": "Confirmed Data Mismatch",
                            "severity": "High",
                            "title": "Annual income conflicts with monthly income",
                            "explanation": (
                                f"Declared annual income (${annual_inc:,.2f}) differs by {pct_diff:.1f}% from "
                                f"12 × monthly income (${implied_annual:,.2f}). Reconcile income figures with supporting pay documentation."
                            ),
                            "evidence": {
                                "annualIncome": annual_inc,
                                "monthlyIncome": monthly_inc,
                                "impliedAnnualFromMonthly": round(implied_annual, 2),
                                "percentDifference": round(pct_diff, 2),
                            },
                        }
                    )

        if _enabled("FIN_DTI_OBLIGATION_MISMATCH"):
            rules_evaluated += 1
            if (
                monthly_inc
                and monthly_inc > 0
                and prof.existing_obligations is not None
                and prof.dti_percent is not None
            ):
                oblig = float(prof.existing_obligations)
                dti_decl = float(prof.dti_percent)
                implied_min_dti = (oblig / monthly_inc) * 100.0
                if implied_min_dti - dti_decl > 8.0:
                    candidates.append(
                        {
                            "category": "Financial Consistency",
                            "rule_id": "FIN_DTI_OBLIGATION_MISMATCH",
                            "dedup_key": "FIN_DTI_OBLIGATION_MISMATCH",
                            "classification": "Confirmed Data Mismatch",
                            "severity": "Medium",
                            "title": "Declared DTI is inconsistent with monthly debt obligations",
                            "explanation": (
                                f"Existing monthly obligations (${oblig:,.2f}) divided by monthly income (${monthly_inc:,.2f}) "
                                f"implies a minimum DTI of {implied_min_dti:.1f}%, which exceeds declared DTI ({dti_decl:.1f}%)."
                            ),
                            "evidence": {
                                "declaredDtiPercent": dti_decl,
                                "impliedMinDtiPercent": round(implied_min_dti, 2),
                                "existingObligations": oblig,
                                "monthlyIncome": monthly_inc,
                            },
                        }
                    )

        if _enabled("FIN_INSTALLMENT_AMOUNT_INCONSISTENT"):
            rules_evaluated += 1
            if prof.installment is not None and app.tenure_months:
                inst_val = float(prof.installment)
                total_repay = inst_val * int(app.tenure_months)
                if total_repay < my_amt * 0.98:
                    candidates.append(
                        {
                            "category": "Financial Consistency",
                            "rule_id": "FIN_INSTALLMENT_AMOUNT_INCONSISTENT",
                            "dedup_key": "FIN_INSTALLMENT_AMOUNT_INCONSISTENT",
                            "classification": "Confirmed Data Mismatch",
                            "severity": "Medium",
                            "title": "Scheduled installment is below requested principal repayment",
                            "explanation": (
                                f"Installment (${inst_val:,.2f}) × {app.tenure_months} months = ${total_repay:,.2f}, "
                                f"which is below the requested loan principal (${my_amt:,.2f})."
                            ),
                            "evidence": {
                                "installment": inst_val,
                                "tenureMonths": int(app.tenure_months),
                                "totalScheduledPayments": round(total_repay, 2),
                                "requestedAmount": my_amt,
                            },
                        }
                    )

        if _enabled("FIN_MANDATORY_INCOMPLETE"):
            rules_evaluated += 1
            missing_s2: list[str] = []
            if prof.int_rate is None:
                missing_s2.append("int_rate")
            if prof.installment is None:
                missing_s2.append("installment")
            if prof.pub_rec is None:
                missing_s2.append("pub_rec")
            if not prof.application_type:
                missing_s2.append("application_type")
            if not prof.sub_grade:
                missing_s2.append("sub_grade")
            if prof.dti_percent is None:
                missing_s2.append("dti_percent")
            if prof.fico_range_low is None:
                missing_s2.append("fico_range_low")
            if prof.open_accounts is None:
                missing_s2.append("open_accounts")
            if prof.total_accounts is None:
                missing_s2.append("total_accounts")
            if prof.revolving_balance is None:
                missing_s2.append("revolving_balance")
            if prof.credit_age_years is None:
                missing_s2.append("credit_age_years")
            if missing_s2:
                candidates.append(
                    {
                        "category": "Financial Consistency",
                        "rule_id": "FIN_MANDATORY_INCOMPLETE",
                        "dedup_key": "FIN_MANDATORY_INCOMPLETE",
                        "classification": "Incomplete Record",
                        "severity": "Informational",
                        "title": f"{len(missing_s2)} Stage 2 financial/credit field(s) not yet recorded",
                        "explanation": (
                            f"Missing fields ({', '.join(missing_s2)}) are incomplete data only and are not treated as suspicious. "
                            "Record verified terms before running Stage 2 Repayment Risk."
                        ),
                        "evidence": {"missingFields": missing_s2},
                    }
                )
    elif _enabled("FIN_MANDATORY_INCOMPLETE"):
        rules_evaluated += 1
        candidates.append(
            {
                "category": "Financial Consistency",
                "rule_id": "FIN_MANDATORY_INCOMPLETE",
                "dedup_key": "FIN_MANDATORY_INCOMPLETE",
                "classification": "Incomplete Record",
                "severity": "Informational",
                "title": "Applicant financial profile has not been recorded yet",
                "explanation": (
                    "No financial profile record is present for this application. Missing data is treated strictly as an "
                    "Incomplete Record and is never fabricated or classified as suspicious."
                ),
                "evidence": {"missingFields": ["financial_profile"]},
            }
        )

    # ------------------------------------------------------------------
    # CATEGORY D: EMPLOYMENT & APPLICANT INFORMATION CONSISTENCY
    # ------------------------------------------------------------------
    if _enabled("EMP_SHARED_CONTACT_DIFF_NAME"):
        rules_evaluated += 1
        diff_name_peers = [
            peer
            for peer, _ in other_apps
            if (
                (my_email and _norm_email(peer.applicant_email) == my_email)
                or (my_phone and _norm_phone(peer.applicant_phone) == my_phone)
            )
            and _norm_text(peer.applicant_name) != my_name
        ]
        if diff_name_peers:
            codes = sorted(p.application_code for p in diff_name_peers)
            candidates.append(
                {
                    "category": "Employment & Identity Consistency",
                    "rule_id": "EMP_SHARED_CONTACT_DIFF_NAME",
                    "dedup_key": f"EMP_SHARED_CONTACT_DIFF_NAME:{','.join(codes)}",
                    "classification": "Possible Duplicate",
                    "severity": "High",
                    "title": f"Contact details shared with different applicant name ({', '.join(codes)})",
                    "explanation": (
                        f"Normalized email or phone matches application(s) {', '.join(codes)} submitted under a different applicant name. "
                        "Verify applicant identity manually."
                    ),
                    "evidence": {
                        "matchedApplicationCodes": codes,
                        "currentApplicantName": app.applicant_name,
                        "matchedApplicantNames": [p.applicant_name for p in diff_name_peers],
                    },
                }
            )

    if _enabled("EMP_CROSS_APP_EMPLOYER_MISMATCH") and prof is not None:
        rules_evaluated += 1
        my_emp = _norm_company(prof.employer)
        my_occ = _norm_text(prof.occupation)
        emp_conflicts: list[dict[str, Any]] = []
        win_cutoff = my_sub - timedelta(days=_window("EMP_CROSS_APP_EMPLOYER_MISMATCH"))
        for peer, peer_prof in other_apps:
            if peer_prof is None:
                continue
            peer_sub = ensure_utc(peer.submitted_at) or started_at
            if peer_sub < win_cutoff:
                continue
            same_contact = (my_email and _norm_email(peer.applicant_email) == my_email) or (
                my_phone and _norm_phone(peer.applicant_phone) == my_phone
            )
            if not same_contact:
                continue
            p_emp = _norm_company(peer_prof.employer)
            p_occ = _norm_text(peer_prof.occupation)
            if (my_emp and p_emp and my_emp != p_emp) or (my_occ and p_occ and my_occ != p_occ):
                emp_conflicts.append(
                    {
                        "applicationCode": peer.application_code,
                        "peerEmployer": peer_prof.employer,
                        "peerOccupation": peer_prof.occupation,
                    }
                )
        if emp_conflicts:
            codes = sorted(c["applicationCode"] for c in emp_conflicts)
            candidates.append(
                {
                    "category": "Employment & Identity Consistency",
                    "rule_id": "EMP_CROSS_APP_EMPLOYER_MISMATCH",
                    "dedup_key": f"EMP_CROSS_APP_EMPLOYER_MISMATCH:{','.join(codes)}",
                    "classification": "Confirmed Data Mismatch",
                    "severity": "Medium",
                    "title": f"Employment details differ from related application ({', '.join(codes)})",
                    "explanation": (
                        f"Normalized employer or occupation ('{prof.employer or 'Unset'}' / '{prof.occupation or 'Unset'}') "
                        f"conflicts with related application(s) {', '.join(codes)} for the same contact identity."
                    ),
                    "evidence": {
                        "currentEmployer": prof.employer,
                        "currentOccupation": prof.occupation,
                        "conflictingApplications": emp_conflicts,
                    },
                }
            )

    if _enabled("EMP_LENGTH_CONFLICT") and prof is not None:
        rules_evaluated += 1
        emp_years = _parse_emp_years(prof.employment_length)
        conflict_reasons: list[str] = []
        if app.applicant_dob and emp_years is not None:
            age_years = (date.today() - app.applicant_dob).days / 365.25
            if age_years - emp_years < 14:
                conflict_reasons.append(
                    f"Declared employment length ({prof.employment_length}) is implausible relative to applicant age ({age_years:.1f} yrs)."
                )
        if _norm_text(prof.employment_status) == "unemployed" and _norm_company(prof.employer):
            conflict_reasons.append(
                f"Employment status is 'Unemployed' while an active employer ('{prof.employer}') is recorded."
            )
        if conflict_reasons:
            candidates.append(
                {
                    "category": "Employment & Identity Consistency",
                    "rule_id": "EMP_LENGTH_CONFLICT",
                    "dedup_key": "EMP_LENGTH_CONFLICT",
                    "classification": "Unverified Pattern",
                    "severity": "Low",
                    "title": "Employment status or tenure inconsistency",
                    "explanation": " ".join(conflict_reasons),
                    "evidence": {
                        "employmentStatus": prof.employment_status,
                        "employmentLength": prof.employment_length,
                        "employer": prof.employer,
                        "dateOfBirth": app.applicant_dob.isoformat() if app.applicant_dob else None,
                    },
                }
            )

    # ------------------------------------------------------------------
    # CATEGORY E: UNUSUAL APPLICATION PATTERNS
    # ------------------------------------------------------------------
    if _enabled("PAT_RAPID_REPEAT_SUBMISSIONS"):
        rules_evaluated += 1
        win_days = _window("PAT_RAPID_REPEAT_SUBMISSIONS")
        cutoff = my_sub - timedelta(days=win_days)
        recent_same_contact = [
            peer
            for peer, _ in other_apps
            if (ensure_utc(peer.submitted_at) or started_at) >= cutoff
            and (
                (my_email and _norm_email(peer.applicant_email) == my_email)
                or (my_phone and _norm_phone(peer.applicant_phone) == my_phone)
            )
        ]
        if recent_same_contact:
            codes = sorted(p.application_code for p in recent_same_contact)
            candidates.append(
                {
                    "category": "Unusual Application Pattern",
                    "rule_id": "PAT_RAPID_REPEAT_SUBMISSIONS",
                    "dedup_key": f"PAT_RAPID_REPEAT_SUBMISSIONS:{win_days}d",
                    "classification": "Unverified Pattern",
                    "severity": "Medium",
                    "title": f"Repeated submissions within {win_days}-day window ({len(codes) + 1} applications)",
                    "explanation": (
                        f"{len(codes) + 1} applications share the same normalized email or phone within {win_days} days "
                        f"(including {', '.join(codes)})."
                    ),
                    "evidence": {
                        "windowDays": win_days,
                        "relatedApplicationCodes": codes,
                        "submissionCountInWindow": len(codes) + 1,
                    },
                }
            )

    if _enabled("PAT_SHARED_DOC_UNRELATED_APPLICANTS"):
        rules_evaluated += 1
        if cross_doc_unrelated:
            all_unrelated_codes = sorted(
                {c for item in cross_doc_unrelated for c in item["unrelatedApplicationCodes"]}
            )
            candidates.append(
                {
                    "category": "Unusual Application Pattern",
                    "rule_id": "PAT_SHARED_DOC_UNRELATED_APPLICANTS",
                    "dedup_key": f"PAT_SHARED_DOC_UNRELATED:{','.join(all_unrelated_codes)}",
                    "classification": "Unverified Pattern",
                    "severity": "High",
                    "title": f"Supporting document shared across unrelated applicants ({', '.join(all_unrelated_codes)})",
                    "explanation": (
                        f"Identical document checksum(s) appear on unrelated applicant record(s) {', '.join(all_unrelated_codes)}. "
                        "This requires manual verification and is not a determination of fraud."
                    ),
                    "evidence": {"sharedDocuments": cross_doc_unrelated},
                }
            )

    if _enabled("PAT_CLUSTER_SHARED_CONTACT_OR_ADDRESS"):
        rules_evaluated += 1
        cluster_peers = [
            peer
            for peer, _ in other_apps
            if (my_addr and _norm_text(peer.residential_address) == my_addr)
            or (my_phone and _norm_phone(peer.applicant_phone) == my_phone)
        ]
        if len(cluster_peers) >= 2:  # 3+ total applications including current
            codes = sorted(p.application_code for p in cluster_peers)
            candidates.append(
                {
                    "category": "Unusual Application Pattern",
                    "rule_id": "PAT_CLUSTER_SHARED_CONTACT_OR_ADDRESS",
                    "dedup_key": "PAT_CLUSTER_SHARED_CONTACT_OR_ADDRESS",
                    "classification": "Unverified Pattern",
                    "severity": "Medium",
                    "title": f"Cluster of {len(codes) + 1} applications sharing phone or address",
                    "explanation": (
                        f"Normalized phone or residential address appears across {len(codes) + 1} active applications "
                        f"({', '.join(codes)})."
                    ),
                    "evidence": {"clusterApplicationCodes": codes, "clusterSize": len(codes) + 1},
                }
            )

    if _enabled("PAT_REPEATED_FINANCIAL_CONFLICTS") and prof is not None and prof.annual_income is not None:
        rules_evaluated += 1
        win_days = _window("PAT_REPEATED_FINANCIAL_CONFLICTS")
        cutoff = my_sub - timedelta(days=win_days)
        my_inc = float(prof.annual_income)
        inc_conflicts: list[dict[str, Any]] = []
        for peer, peer_prof in other_apps:
            if peer_prof is None or peer_prof.annual_income is None:
                continue
            if (ensure_utc(peer.submitted_at) or started_at) < cutoff:
                continue
            if my_email and _norm_email(peer.applicant_email) == my_email:
                p_inc = float(peer_prof.annual_income)
                if my_inc > 0 and abs(my_inc - p_inc) / my_inc > 0.25:
                    inc_conflicts.append({"applicationCode": peer.application_code, "peerAnnualIncome": p_inc})
        if inc_conflicts:
            codes = sorted(c["applicationCode"] for c in inc_conflicts)
            candidates.append(
                {
                    "category": "Unusual Application Pattern",
                    "rule_id": "PAT_REPEATED_FINANCIAL_CONFLICTS",
                    "dedup_key": f"PAT_REPEATED_FINANCIAL_CONFLICTS:{','.join(codes)}",
                    "classification": "Unverified Pattern",
                    "severity": "Medium",
                    "title": f"Material income discrepancy (>25%) across related applications ({', '.join(codes)})",
                    "explanation": (
                        f"Declared annual income (${my_inc:,.2f}) differs by more than 25% from recent application(s) "
                        f"{', '.join(codes)} submitted under the same email within {win_days} days."
                    ),
                    "evidence": {"currentAnnualIncome": my_inc, "conflictingApplications": inc_conflicts},
                }
            )

    # ------------------------------------------------------------------
    # IDEMPOTENT RECONCILIATION INTO MySQL 8
    # ------------------------------------------------------------------
    completed_at = utc_now()
    check_row = IntegrityCheck(
        application_id=app.application_id,
        institution_id=app.institution_id,
        triggered_by_user_id=actor.user.user_id,
        triggered_by_role=actor.role_key,
        overall_status="No Issue Detected",
        rules_evaluated_count=rules_evaluated,
        unavailable_checks_json=unavailable_checks,
        started_at=started_at,
        completed_at=completed_at,
    )
    db.add(check_row)
    await db.flush()

    existing_rows = list(
        (
            await db.execute(
                select(IntegrityFinding).where(IntegrityFinding.application_id == app.application_id)
            )
        ).scalars().all()
    )
    existing_by_key = {f.dedup_key: f for f in existing_rows}

    max_fid = (await db.execute(select(func.max(IntegrityFinding.finding_id)))).scalar_one() or 0
    next_seq = int(max_fid) + 1

    created_count = 0
    updated_count = 0

    for cand in candidates:
        dkey = cand["dedup_key"][:160]
        existing = existing_by_key.get(dkey)
        if existing is None:
            fcode = f"INT-2026-{next_seq:04d}"
            next_seq += 1
            new_f = IntegrityFinding(
                finding_code=fcode,
                application_id=app.application_id,
                institution_id=app.institution_id,
                last_check_id=check_row.check_id,
                category=cand["category"],
                rule_id=cand["rule_id"],
                dedup_key=dkey,
                classification=cand["classification"],
                severity=cand["severity"],
                title=cand["title"][:180],
                explanation=cand["explanation"],
                evidence_json=cand["evidence"],
                status="Open",
                assigned_reviewer_user_id=app.assigned_officer_id,
                detected_at=completed_at,
                last_detected_at=completed_at,
                updated_at=completed_at,
            )
            db.add(new_f)
            await db.flush()
            existing_by_key[dkey] = new_f
            created_count += 1
            db.add(
                AuditLog(
                    institution_id=actor.institution_id,
                    actor_user_id=actor.user.user_id,
                    actor_email=actor.user.email,
                    actor_role=actor.role_key,
                    event_type="INTEGRITY_FINDING_CREATED",
                    entity_type="integrity_finding",
                    entity_id=fcode,
                    new_state_json={
                        "application_code": app.application_code,
                        "rule_id": cand["rule_id"],
                        "severity": cand["severity"],
                        "classification": cand["classification"],
                    },
                    summary=f"Created {cand['severity']} integrity finding {fcode} ({cand['rule_id']}) on {app.application_code}.",
                    created_at=completed_at,
                )
            )
        else:
            changed = (
                existing.evidence_json != cand["evidence"]
                or existing.severity != cand["severity"]
                or existing.explanation != cand["explanation"]
            )
            existing.last_check_id = check_row.check_id
            existing.last_detected_at = completed_at
            existing.title = cand["title"][:180]
            existing.explanation = cand["explanation"]
            existing.evidence_json = cand["evidence"]
            existing.severity = cand["severity"]
            existing.classification = cand["classification"]
            existing.updated_at = completed_at
            if changed:
                updated_count += 1
                db.add(
                    AuditLog(
                        institution_id=actor.institution_id,
                        actor_user_id=actor.user.user_id,
                        actor_email=actor.user.email,
                        actor_role=actor.role_key,
                        event_type="INTEGRITY_FINDING_UPDATED",
                        entity_type="integrity_finding",
                        entity_id=existing.finding_code,
                        new_state_json={"application_code": app.application_code, "severity": existing.severity},
                        summary=f"Reconciled existing finding {existing.finding_code} on {app.application_code}.",
                        created_at=completed_at,
                    )
                )

    all_findings = list(existing_by_key.values())
    unresolved = [f for f in all_findings if f.status in UNRESOLVED_STATUSES]
    high_cnt = sum(1 for f in unresolved if f.severity == "High")
    med_cnt = sum(1 for f in unresolved if f.severity == "Medium")
    low_cnt = sum(1 for f in unresolved if f.severity == "Low")
    info_cnt = sum(1 for f in unresolved if f.severity == "Informational")

    if high_cnt > 0 or med_cnt > 0 or low_cnt > 0:
        overall_status = "Review Required"
    elif info_cnt > 0 and not uploaded_app_docs:
        overall_status = "Information Unavailable"
    else:
        overall_status = "No Issue Detected"

    check_row.overall_status = overall_status
    check_row.open_findings_count = len(unresolved)
    check_row.high_count = high_cnt
    check_row.medium_count = med_cnt
    check_row.low_count = low_cnt
    check_row.informational_count = info_cnt

    db.add(
        AuditLog(
            institution_id=actor.institution_id,
            actor_user_id=actor.user.user_id,
            actor_email=actor.user.email,
            actor_role=actor.role_key,
            event_type="INTEGRITY_CHECK_COMPLETED",
            entity_type="loan_application",
            entity_id=app.application_code,
            new_state_json={
                "check_id": check_row.check_id,
                "overall_status": overall_status,
                "open_findings": len(unresolved),
                "created": created_count,
                "updated": updated_count,
            },
            summary=f"Completed integrity check on {app.application_code}: {overall_status} ({len(unresolved)} open).",
            created_at=completed_at,
        )
    )
    await db.commit()

    return await get_application_integrity_summary(db, app_code=app.application_code, actor=actor)


async def get_application_integrity_summary(
    db: AsyncSession,
    *,
    app_code: str,
    actor: AuthenticatedActor,
    status_filter: str | None = None,
    severity_filter: str | None = None,
    category_filter: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    app, _prof = await _load_app_for_integrity(db, app_code)
    assert_application_read_access(actor, app)

    latest_check = (
        await db.execute(
            select(IntegrityCheck)
            .where(IntegrityCheck.application_id == app.application_id)
            .order_by(desc(IntegrityCheck.completed_at), desc(IntegrityCheck.check_id))
            .limit(1)
        )
    ).scalar_one_or_none()

    all_findings = list(
        (
            await db.execute(
                select(IntegrityFinding).where(IntegrityFinding.application_id == app.application_id)
            )
        ).scalars().all()
    )

    unresolved = [f for f in all_findings if f.status in UNRESOLVED_STATUSES]
    resolved_list = [f for f in all_findings if f.status in {"Resolved", "False Positive"}]
    by_sev = {
        "High": sum(1 for f in unresolved if f.severity == "High"),
        "Medium": sum(1 for f in unresolved if f.severity == "Medium"),
        "Low": sum(1 for f in unresolved if f.severity == "Low"),
        "Informational": sum(1 for f in unresolved if f.severity == "Informational"),
    }

    if latest_check is None:
        overall_status = "Check Not Performed"
    elif by_sev["High"] > 0 or by_sev["Medium"] > 0 or by_sev["Low"] > 0:
        overall_status = "Review Required"
    elif latest_check.overall_status == "Information Unavailable" and by_sev["Informational"] > 0:
        overall_status = "Information Unavailable"
    else:
        overall_status = "No Issue Detected"

    filtered = all_findings
    if status_filter:
        filtered = [f for f in filtered if f.status == status_filter]
    if severity_filter:
        filtered = [f for f in filtered if f.severity == severity_filter]
    if category_filter:
        filtered = [f for f in filtered if f.category == category_filter]

    serialized = await _serialize_findings(db, filtered, include_reviews=True)
    paginated = serialized[offset : offset + limit]

    return {
        "applicationId": app.application_code,
        "overallStatus": overall_status,
        "checkPerformed": latest_check is not None,
        "lastScanAt": ensure_utc(latest_check.completed_at).isoformat() if latest_check else None,
        "rulesEvaluated": int(latest_check.rules_evaluated_count) if latest_check else 0,
        "unavailableChecks": latest_check.unavailable_checks_json if latest_check else [],
        "counts": {
            "total": len(all_findings),
            "open": len(unresolved),
            "resolved": len(resolved_list),
            "unresolvedHighOrMedium": by_sev["High"] + by_sev["Medium"],
            "bySeverity": by_sev,
        },
        "findings": paginated,
        "totalFiltered": len(serialized),
    }


async def _load_finding_and_assert_access(
    db: AsyncSession, finding_id: int, actor: AuthenticatedActor, *, require_write: bool
) -> tuple[IntegrityFinding, LoanApplication]:
    row = (
        await db.execute(
            select(IntegrityFinding, LoanApplication)
            .join(LoanApplication, LoanApplication.application_id == IntegrityFinding.application_id)
            .where(
                IntegrityFinding.finding_id == finding_id,
                LoanApplication.deleted_at.is_(None),
            )
        )
    ).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Integrity finding not found.")
    finding, app = row
    assert_application_read_access(actor, app)
    if require_write:
        assert_application_write_access(actor, app, allowed_roles={"loan_officer", "manager"})
    return finding, app


async def get_integrity_finding_detail(
    db: AsyncSession, *, finding_id: int, actor: AuthenticatedActor
) -> dict[str, Any]:
    finding, _app = await _load_finding_and_assert_access(db, finding_id, actor, require_write=False)
    items = await _serialize_findings(db, [finding], include_reviews=True)
    return {"finding": items[0]}


async def review_integrity_finding(
    db: AsyncSession,
    *,
    finding_id: int,
    payload: IntegrityReviewRequest,
    actor: AuthenticatedActor,
) -> dict[str, Any]:
    finding, app = await _load_finding_and_assert_access(db, finding_id, actor, require_write=True)
    now = utc_now()
    prev_status = finding.status
    next_status = payload.status or ("Under Review" if finding.status == "Open" else finding.status)
    action = (
        "UNABLE_TO_VERIFY"
        if next_status == "Unable to Verify"
        else ("STATUS_UNDER_REVIEW" if next_status != prev_status else "REVIEW_COMMENT")
    )

    finding.status = next_status
    finding.reviewer_comments = payload.comment
    if payload.assign_to_me:
        finding.assigned_reviewer_user_id = actor.user.user_id
    finding.updated_at = now

    db.add(
        IntegrityReview(
            finding_id=finding.finding_id,
            application_id=app.application_id,
            action=action,
            previous_status=prev_status,
            new_status=next_status,
            comment=payload.comment,
            actor_user_id=actor.user.user_id,
            actor_name=actor.user.full_name,
            actor_role=actor.role_key,
            created_at=now,
        )
    )
    db.add(
        AuditLog(
            institution_id=actor.institution_id,
            actor_user_id=actor.user.user_id,
            actor_email=actor.user.email,
            actor_role=actor.role_key,
            event_type="INTEGRITY_FINDING_UPDATED",
            entity_type="integrity_finding",
            entity_id=finding.finding_code,
            previous_state_json={"status": prev_status},
            new_state_json={"status": next_status, "application_code": app.application_code},
            summary=f"Reviewed finding {finding.finding_code} on {app.application_code} ({prev_status} -> {next_status}).",
            created_at=now,
        )
    )
    await db.commit()
    return await get_integrity_finding_detail(db, finding_id=finding.finding_id, actor=actor)


async def resolve_integrity_finding(
    db: AsyncSession,
    *,
    finding_id: int,
    payload: IntegrityResolutionRequest,
    actor: AuthenticatedActor,
    as_false_positive: bool = False,
) -> dict[str, Any]:
    finding, app = await _load_finding_and_assert_access(db, finding_id, actor, require_write=True)
    now = utc_now()
    prev_status = finding.status
    next_status = "False Positive" if as_false_positive else "Resolved"

    finding.status = next_status
    finding.resolution_reason = payload.resolution_reason
    if payload.comment:
        finding.reviewer_comments = payload.comment.strip()
    finding.resolved_by_user_id = actor.user.user_id
    finding.resolved_at = now
    finding.updated_at = now

    db.add(
        IntegrityReview(
            finding_id=finding.finding_id,
            application_id=app.application_id,
            action="FALSE_POSITIVE" if as_false_positive else "RESOLVED",
            previous_status=prev_status,
            new_status=next_status,
            comment=payload.comment.strip() if payload.comment else None,
            resolution_reason=payload.resolution_reason,
            actor_user_id=actor.user.user_id,
            actor_name=actor.user.full_name,
            actor_role=actor.role_key,
            created_at=now,
        )
    )
    db.add(
        AuditLog(
            institution_id=actor.institution_id,
            actor_user_id=actor.user.user_id,
            actor_email=actor.user.email,
            actor_role=actor.role_key,
            event_type="INTEGRITY_FINDING_FALSE_POSITIVE" if as_false_positive else "INTEGRITY_FINDING_RESOLVED",
            entity_type="integrity_finding",
            entity_id=finding.finding_code,
            previous_state_json={"status": prev_status},
            new_state_json={
                "status": next_status,
                "application_code": app.application_code,
                "resolution_reason": payload.resolution_reason,
            },
            summary=f"Marked finding {finding.finding_code} on {app.application_code} as {next_status}.",
            created_at=now,
        )
    )
    await db.commit()
    return await get_integrity_finding_detail(db, finding_id=finding.finding_id, actor=actor)


async def reopen_integrity_finding(
    db: AsyncSession,
    *,
    finding_id: int,
    payload: IntegrityResolutionRequest,
    actor: AuthenticatedActor,
) -> dict[str, Any]:
    if actor.role_key != "manager":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Credit Managers can reopen resolved integrity findings.",
        )
    finding, app = await _load_finding_and_assert_access(db, finding_id, actor, require_write=True)
    now = utc_now()
    prev_status = finding.status
    finding.status = "Open"
    finding.reviewer_comments = payload.resolution_reason
    finding.resolved_at = None
    finding.resolved_by_user_id = None
    finding.updated_at = now

    db.add(
        IntegrityReview(
            finding_id=finding.finding_id,
            application_id=app.application_id,
            action="REOPENED",
            previous_status=prev_status,
            new_status="Open",
            comment=payload.comment.strip() if payload.comment else None,
            resolution_reason=payload.resolution_reason,
            actor_user_id=actor.user.user_id,
            actor_name=actor.user.full_name,
            actor_role=actor.role_key,
            created_at=now,
        )
    )
    db.add(
        AuditLog(
            institution_id=actor.institution_id,
            actor_user_id=actor.user.user_id,
            actor_email=actor.user.email,
            actor_role=actor.role_key,
            event_type="INTEGRITY_FINDING_REOPENED",
            entity_type="integrity_finding",
            entity_id=finding.finding_code,
            previous_state_json={"status": prev_status},
            new_state_json={"status": "Open", "application_code": app.application_code},
            summary=f"Manager reopened finding {finding.finding_code} on {app.application_code}.",
            created_at=now,
        )
    )
    await db.commit()
    return await get_integrity_finding_detail(db, finding_id=finding.finding_id, actor=actor)


async def list_integrity_rules(db: AsyncSession, *, actor: AuthenticatedActor) -> dict[str, Any]:
    if actor.role_key not in {"admin", "manager"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin or Manager access required.")
    cfgs = await _load_rule_configs(db, actor.institution_id)
    return {"items": list(cfgs.values())}


async def update_integrity_rule(
    db: AsyncSession,
    *,
    rule_id: str,
    payload: IntegrityRuleConfigUpdateRequest,
    actor: AuthenticatedActor,
) -> dict[str, Any]:
    if actor.role_key != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only System Admin may configure integrity rules.",
        )
    if rule_id not in RULE_CATALOG:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown integrity rule ID.")

    cfg = (
        await db.execute(
            select(IntegrityRuleConfig).where(
                IntegrityRuleConfig.institution_id == actor.institution_id,
                IntegrityRuleConfig.rule_id == rule_id,
            )
        )
    ).scalar_one_or_none()
    now = utc_now()
    if cfg is None:
        cfg = IntegrityRuleConfig(
            institution_id=actor.institution_id,
            rule_id=rule_id,
            is_enabled=payload.is_enabled if payload.is_enabled is not None else True,
            window_days=payload.window_days if payload.window_days is not None else RULE_CATALOG[rule_id]["default_window_days"],
            updated_by_user_id=actor.user.user_id,
            updated_at=now,
        )
        db.add(cfg)
    else:
        if payload.is_enabled is not None:
            cfg.is_enabled = payload.is_enabled
        if payload.window_days is not None:
            cfg.window_days = payload.window_days
        cfg.updated_by_user_id = actor.user.user_id
        cfg.updated_at = now

    db.add(
        AuditLog(
            institution_id=actor.institution_id,
            actor_user_id=actor.user.user_id,
            actor_email=actor.user.email,
            actor_role=actor.role_key,
            event_type="INTEGRITY_RULE_CONFIGURED",
            entity_type="integrity_rule_config",
            entity_id=rule_id,
            new_state_json={"is_enabled": cfg.is_enabled, "window_days": cfg.window_days},
            summary=f"Admin updated integrity rule {rule_id} (enabled={cfg.is_enabled}, window_days={cfg.window_days}).",
            created_at=now,
        )
    )
    await db.commit()
    cfgs = await _load_rule_configs(db, actor.institution_id)
    return {"rule": cfgs[rule_id]}


async def build_integrity_report(
    db: AsyncSession,
    *,
    actor: AuthenticatedActor,
    date_from: str | None = None,
    date_to: str | None = None,
    category: str | None = None,
    severity: str | None = None,
    status_filter: str | None = None,
) -> dict[str, Any]:
    """Authoritative MySQL 8 integrity analytics report scoped to actor permissions."""
    app_stmt = select(LoanApplication).where(
        LoanApplication.institution_id == actor.institution_id,
        LoanApplication.deleted_at.is_(None),
    )
    if actor.role_key == "loan_officer":
        app_stmt = app_stmt.where(LoanApplication.assigned_officer_id == actor.user.user_id)
    elif actor.role_key not in {"manager", "admin"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Staff role required.")

    apps = list((await db.execute(app_stmt)).scalars().all())
    allowed_app_ids = {a.application_id for a in apps}

    if not allowed_app_ids:
        return {
            "summary": {
                "totalChecks": 0,
                "openFindings": 0,
                "resolvedFindings": 0,
                "falsePositives": 0,
                "applicationsAwaitingReview": 0,
            },
            "bySeverity": {"High": 0, "Medium": 0, "Low": 0, "Informational": 0},
            "byCategory": {},
            "findings": [],
        }

    checks_stmt = select(IntegrityCheck).where(IntegrityCheck.application_id.in_(allowed_app_ids))
    findings_stmt = select(IntegrityFinding).where(IntegrityFinding.application_id.in_(allowed_app_ids))

    if date_from:
        dt_from = datetime.fromisoformat(f"{date_from}T00:00:00+00:00")
        checks_stmt = checks_stmt.where(IntegrityCheck.completed_at >= dt_from)
        findings_stmt = findings_stmt.where(IntegrityFinding.detected_at >= dt_from)
    if date_to:
        dt_to = datetime.fromisoformat(f"{date_to}T23:59:59+00:00")
        checks_stmt = checks_stmt.where(IntegrityCheck.completed_at <= dt_to)
        findings_stmt = findings_stmt.where(IntegrityFinding.detected_at <= dt_to)
    if category:
        findings_stmt = findings_stmt.where(IntegrityFinding.category == category)
    if severity:
        findings_stmt = findings_stmt.where(IntegrityFinding.severity == severity)
    if status_filter:
        findings_stmt = findings_stmt.where(IntegrityFinding.status == status_filter)

    checks = list((await db.execute(checks_stmt)).scalars().all())
    findings = list((await db.execute(findings_stmt)).scalars().all())

    open_findings = [f for f in findings if f.status in UNRESOLVED_STATUSES]
    resolved_findings = [f for f in findings if f.status == "Resolved"]
    false_positives = [f for f in findings if f.status == "False Positive"]
    awaiting_app_ids = {f.application_id for f in open_findings if f.severity != "Informational"}

    by_severity = {
        "High": sum(1 for f in findings if f.severity == "High"),
        "Medium": sum(1 for f in findings if f.severity == "Medium"),
        "Low": sum(1 for f in findings if f.severity == "Low"),
        "Informational": sum(1 for f in findings if f.severity == "Informational"),
    }
    by_category: dict[str, int] = {}
    for f in findings:
        by_category[f.category] = by_category.get(f.category, 0) + 1

    serialized = await _serialize_findings(db, findings, include_reviews=False)
    return {
        "summary": {
            "totalChecks": len(checks),
            "openFindings": len(open_findings),
            "resolvedFindings": len(resolved_findings),
            "falsePositives": len(false_positives),
            "applicationsAwaitingReview": len(awaiting_app_ids),
        },
        "bySeverity": by_severity,
        "byCategory": by_category,
        "findings": serialized,
    }


def render_integrity_csv(report: dict[str, Any]) -> str:
    buf = StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "Finding Code",
            "Application ID",
            "Applicant Name",
            "Category",
            "Rule ID",
            "Classification",
            "Severity",
            "Status",
            "Title",
            "Detected At (UTC)",
            "Resolution Reason",
        ]
    )
    for f in report.get("findings", []):
        writer.writerow(
            [
                _sanitize_csv_cell(f.get("findingCode")),
                _sanitize_csv_cell(f.get("applicationId")),
                _sanitize_csv_cell(f.get("applicantName")),
                _sanitize_csv_cell(f.get("category")),
                _sanitize_csv_cell(f.get("ruleId")),
                _sanitize_csv_cell(f.get("classification")),
                _sanitize_csv_cell(f.get("severity")),
                _sanitize_csv_cell(f.get("status")),
                _sanitize_csv_cell(f.get("title")),
                _sanitize_csv_cell(f.get("detectedAt")),
                _sanitize_csv_cell(f.get("resolutionReason")),
            ]
        )
    return buf.getvalue()

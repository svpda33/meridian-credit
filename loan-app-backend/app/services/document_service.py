"""Secure document upload, verification tracking (for Maker-Checker), and authorized download."""

from __future__ import annotations

import hashlib
from pathlib import Path
import uuid

from fastapi import HTTPException, Response, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import utc_now
from app.core.rbac import (
    AuthenticatedActor,
    assert_application_read_access,
    assert_application_write_access,
)
from app.models.applications import ApplicationDocument, ApplicationDocumentBlob, LoanApplication
from app.models.governance import ApplicationStatusHistory, AuditLog
from app.services.application_service import serialize_applications

MAX_DOCUMENT_BYTES = 10 * 1024 * 1024  # 10 MB

ALLOWED_MIME_TYPES = {
    "application/pdf": ".pdf",
    "image/png": ".png",
    "image/jpeg": ".jpg",
}


def _detect_magic_mime(header: bytes) -> str | None:
    if header.startswith(b"%PDF-"):
        return "application/pdf"
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if header.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    return None


async def upload_application_document(
    db: AsyncSession,
    *,
    app_code: str,
    document_id: int,
    file: UploadFile,
    actor: AuthenticatedActor,
    settings: Settings | None = None,
) -> dict:
    cfg = settings or get_settings()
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
    assert_application_write_access(actor, app, allowed_roles={"loan_officer", "manager"})

    doc = (
        await db.execute(
            select(ApplicationDocument).where(
                ApplicationDocument.document_id == document_id,
                ApplicationDocument.application_id == app.application_id,
                ApplicationDocument.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document checklist item not found.")

    raw_bytes = await file.read(MAX_DOCUMENT_BYTES + 1)
    if len(raw_bytes) == 0:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Uploaded file is empty.")
    if len(raw_bytes) > MAX_DOCUMENT_BYTES:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="File exceeds 10 MB limit.")

    detected_mime = _detect_magic_mime(raw_bytes[:16])
    if detected_mime not in ALLOWED_MIME_TYPES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Only verified PDF, PNG, or JPEG files are permitted.",
        )

    ext = ALLOWED_MIME_TYPES[detected_mime]
    storage_key = f"db:{app.application_code}_{doc.document_id}_{uuid.uuid4().hex}{ext}"

    digest = hashlib.sha256(raw_bytes).hexdigest()
    now = utc_now()
    existing_blob = (
        await db.execute(
            select(ApplicationDocumentBlob).where(
                ApplicationDocumentBlob.document_id == doc.document_id
            )
        )
    ).scalar_one_or_none()
    if existing_blob is None:
        db.add(
            ApplicationDocumentBlob(
                document_id=doc.document_id,
                content_bytes=raw_bytes,
                created_at=now,
                updated_at=now,
            )
        )
    else:
        existing_blob.content_bytes = raw_bytes
        existing_blob.updated_at = now

    doc.storage_key = storage_key
    doc.original_filename = Path(file.filename or f"document{ext}").name[:255]
    doc.mime_type = detected_mime
    doc.file_size_bytes = len(raw_bytes)
    doc.sha256_checksum = digest
    doc.uploaded_by_user_id = actor.user.user_id
    doc.updated_at = now
    if doc.verification_status == "Missing":
        doc.verification_status = "Pending"

    db.add(
        AuditLog(
            institution_id=actor.institution_id,
            actor_user_id=actor.user.user_id,
            actor_email=actor.user.email,
            actor_role=actor.role_key,
            event_type="DOCUMENT_UPLOADED",
            entity_type="application_document",
            entity_id=str(doc.document_id),
            new_state_json={
                "application_code": app.application_code,
                "document_name": doc.document_name,
                "sha256": digest,
                "size_bytes": len(raw_bytes),
            },
            summary=f"Uploaded file for '{doc.document_name}' on {app.application_code}.",
            created_at=now,
        )
    )
    await db.commit()
    return (await serialize_applications(db, [app], include_internal_notes=True))[0]


async def get_document_download(
    db: AsyncSession,
    *,
    app_code: str,
    document_id: int,
    actor: AuthenticatedActor,
    settings: Settings | None = None,
) -> Response:
    cfg = settings or get_settings()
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
    assert_application_read_access(actor, app)

    doc = (
        await db.execute(
            select(ApplicationDocument).where(
                ApplicationDocument.document_id == document_id,
                ApplicationDocument.application_id == app.application_id,
                ApplicationDocument.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if doc is None or not doc.storage_key:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Uploaded document file not found.")

    blob = (
        await db.execute(
            select(ApplicationDocumentBlob).where(
                ApplicationDocumentBlob.document_id == doc.document_id
            )
        )
    ).scalar_one_or_none()
    safe_filename = (doc.original_filename or doc.storage_key).replace('"', "").replace("\r", "").replace("\n", "")
    if blob is not None:
        return Response(
            content=blob.content_bytes,
            media_type=doc.mime_type or "application/octet-stream",
            headers={
                "Content-Disposition": f'attachment; filename="{safe_filename}"',
                "X-Content-Type-Options": "nosniff",
            },
        )

    # Backward-compatible fallback for pre-existing local filesystem dev uploads
    storage_dir = Path(cfg.upload_storage_dir).resolve()
    file_path = (storage_dir / doc.storage_key).resolve()
    if file_path.parent != storage_dir or not file_path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Stored document file unavailable.")

    return FileResponse(
        path=str(file_path),
        media_type=doc.mime_type or "application/octet-stream",
        filename=safe_filename,
        headers={"X-Content-Type-Options": "nosniff"},
    )


async def update_document_verification(
    db: AsyncSession,
    *,
    app_code: str,
    document_id: int,
    verification_status: str,
    actor: AuthenticatedActor,
) -> dict:
    app = (
        await db.execute(
            select(LoanApplication)
            .where(LoanApplication.application_code == app_code, LoanApplication.deleted_at.is_(None))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if app is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found.")
    assert_application_write_access(actor, app, allowed_roles={"manager", "loan_officer"})

    if app.status in {"Approved", "Rejected"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Finalized application ({app.status}) documents are locked.",
        )

    doc = (
        await db.execute(
            select(ApplicationDocument).where(
                ApplicationDocument.document_id == document_id,
                ApplicationDocument.application_id == app.application_id,
                ApplicationDocument.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document item not found.")

    prev = doc.verification_status
    now = utc_now()
    doc.verification_status = verification_status
    doc.verified_by_user_id = actor.user.user_id if verification_status == "Verified" else None
    doc.verified_by_label = actor.user.full_name
    doc.verified_at = now if verification_status == "Verified" else None
    doc.updated_at = now

    db.add(
        ApplicationStatusHistory(
            application_id=app.application_id,
            previous_status=app.status,
            new_status=app.status,
            changed_by_user_id=actor.user.user_id,
            changed_by_actor=actor.user.full_name,
            changed_by_role=actor.role_key,
            change_action="Document Verification",
            change_reason=f"Updated '{doc.document_name}' from {prev} to {verification_status}.",
            created_at=now,
        )
    )
    db.add(
        AuditLog(
            institution_id=actor.institution_id,
            actor_user_id=actor.user.user_id,
            actor_email=actor.user.email,
            actor_role=actor.role_key,
            event_type="DOCUMENT_VERIFICATION_UPDATED",
            entity_type="application_document",
            entity_id=str(doc.document_id),
            previous_state_json={"verification_status": prev},
            new_state_json={
                "verification_status": verification_status,
                "verified_by_user_id": doc.verified_by_user_id,
            },
            summary=f"Document '{doc.document_name}' on {app.application_code}: {prev} -> {verification_status}.",
            created_at=now,
        )
    )
    await db.commit()
    return (await serialize_applications(db, [app]))[0]


async def soft_delete_document(
    db: AsyncSession,
    *,
    app_code: str,
    document_id: int,
    actor: AuthenticatedActor,
) -> dict:
    """Soft-delete optional or uploaded checklist document (`DELETE` audited operation)."""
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
    assert_application_write_access(actor, app, allowed_roles={"manager", "loan_officer"})
    if app.status in {"Approved", "Rejected"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot delete documents on a finalized application.",
        )

    doc = (
        await db.execute(
            select(ApplicationDocument).where(
                ApplicationDocument.document_id == document_id,
                ApplicationDocument.application_id == app.application_id,
                ApplicationDocument.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")

    now = utc_now()
    doc.deleted_at = now
    doc.updated_at = now

    db.add(
        AuditLog(
            institution_id=actor.institution_id,
            actor_user_id=actor.user.user_id,
            actor_email=actor.user.email,
            actor_role=actor.role_key,
            event_type="DOCUMENT_DELETED",
            entity_type="application_document",
            entity_id=str(doc.document_id),
            previous_state_json={
                "application_code": app.application_code,
                "document_name": doc.document_name,
                "verification_status": doc.verification_status,
            },
            new_state_json={"deleted_at": now.isoformat()},
            summary=f"Soft-deleted document '{doc.document_name}' on {app.application_code}.",
            created_at=now,
        )
    )
    await db.commit()
    return (await serialize_applications(db, [app]))[0]

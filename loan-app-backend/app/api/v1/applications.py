"""FastAPI Applications, Workflow, Notes, and Secure Document Endpoints (Phase 5.4)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Query, UploadFile, status
from fastapi.responses import FileResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session, utc_now
from app.core.rbac import AuthenticatedActor, get_current_actor
from app.models.governance import AuditLog
from app.schemas.domain import (
    AddNoteRequest,
    AssignOfficerRequest,
    CreateApplicationRequest,
    UpdateFinancialProfileRequest,
    UpdateWorkflowStatusRequest,
    VerifyDocumentRequest,
)
from app.services.application_form_service import (
    generate_blank_excel_template,
    generate_blank_pdf_template,
    generate_completed_excel,
    generate_completed_pdf,
    handle_excel_upload_preview,
)
from app.services.application_service import (
    add_internal_note,
    assign_application_officer,
    create_application,
    get_application_detail,
    list_applications,
    update_financial_profile,
    update_operational_status,
)
from app.services.document_service import (
    get_document_download,
    soft_delete_document,
    update_document_verification,
    upload_application_document,
)

router = APIRouter(prefix="/applications", tags=["Applications & Documents"])


@router.get("")
async def get_applications(
    search: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    officer_id: int | None = Query(default=None),
    loan_type: str | None = Query(default=None),
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> dict:
    items = await list_applications(
        db,
        actor=actor,
        search=search,
        status_filter=status_filter,
        officer_id=officer_id,
        loan_type=loan_type,
        date_from=date_from,
        date_to=date_to,
    )
    return {"items": items, "total": len(items)}


@router.post("", status_code=status.HTTP_201_CREATED)
async def post_application(
    payload: CreateApplicationRequest,
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> dict:
    app_dto = await create_application(db, payload=payload, actor=actor)
    return {"application": app_dto}


@router.get("/templates/blank.xlsx")
async def download_blank_excel_template(
    _actor: AuthenticatedActor = Depends(get_current_actor),
) -> Response:
    content = generate_blank_excel_template()
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": 'attachment; filename="Meridian_Credit_Blank_Loan_Application.xlsx"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/templates/blank.pdf")
async def download_blank_pdf_template(
    _actor: AuthenticatedActor = Depends(get_current_actor),
) -> Response:
    content = generate_blank_pdf_template()
    return Response(
        content=content,
        media_type="application/pdf",
        headers={
            "Content-Disposition": 'attachment; filename="Meridian_Credit_Blank_Loan_Application.pdf"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/import-excel")
async def post_import_excel_form(
    file: UploadFile = File(...),
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> dict:
    return await handle_excel_upload_preview(db, file=file, actor=actor)


@router.get("/{app_code}/export.xlsx")
async def export_completed_application_excel(
    app_code: str,
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> Response:
    app_dto = await get_application_detail(db, app_code=app_code, actor=actor)
    content = generate_completed_excel(app_dto)
    db.add(
        AuditLog(
            institution_id=actor.institution_id,
            actor_user_id=actor.user.user_id,
            actor_email=actor.user.email,
            actor_role=actor.role_key,
            event_type="APPLICATION_EXPORTED_EXCEL",
            entity_type="loan_application",
            entity_id=app_dto["id"],
            summary=f"Exported completed Excel application record for {app_dto['id']}.",
            created_at=utc_now(),
        )
    )
    await db.commit()
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="Meridian_Credit_{app_dto["id"]}.xlsx"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/{app_code}/export.pdf")
async def export_completed_application_pdf(
    app_code: str,
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> Response:
    app_dto = await get_application_detail(db, app_code=app_code, actor=actor)
    content = generate_completed_pdf(app_dto)
    db.add(
        AuditLog(
            institution_id=actor.institution_id,
            actor_user_id=actor.user.user_id,
            actor_email=actor.user.email,
            actor_role=actor.role_key,
            event_type="APPLICATION_EXPORTED_PDF",
            entity_type="loan_application",
            entity_id=app_dto["id"],
            summary=f"Exported printable PDF application record for {app_dto['id']}.",
            created_at=utc_now(),
        )
    )
    await db.commit()
    return Response(
        content=content,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="Meridian_Credit_{app_dto["id"]}.pdf"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/{app_code}")
async def get_application(
    app_code: str,
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> dict:
    app_dto = await get_application_detail(db, app_code=app_code, actor=actor)
    return {"application": app_dto}


@router.patch("/{app_code}/assignment")
async def patch_assignment(
    app_code: str,
    payload: AssignOfficerRequest,
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> dict:
    app_dto = await assign_application_officer(
        db, app_code=app_code, payload=payload, actor=actor
    )
    return {"application": app_dto}


@router.patch("/{app_code}/status")
async def patch_status(
    app_code: str,
    payload: UpdateWorkflowStatusRequest,
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> dict:
    app_dto = await update_operational_status(
        db, app_code=app_code, payload=payload, actor=actor
    )
    return {"application": app_dto}


@router.post("/{app_code}/notes", status_code=status.HTTP_201_CREATED)
async def post_note(
    app_code: str,
    payload: AddNoteRequest,
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> dict:
    app_dto = await add_internal_note(db, app_code=app_code, payload=payload, actor=actor)
    return {"application": app_dto}


@router.post("/{app_code}/documents/{document_id}/upload")
async def post_document_upload(
    app_code: str,
    document_id: int,
    file: UploadFile = File(...),
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> dict:
    app_dto = await upload_application_document(
        db, app_code=app_code, document_id=document_id, file=file, actor=actor
    )
    return {"application": app_dto}


@router.get("/{app_code}/documents/{document_id}/download")
async def download_document(
    app_code: str,
    document_id: int,
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> FileResponse:
    return await get_document_download(
        db, app_code=app_code, document_id=document_id, actor=actor
    )


@router.patch("/{app_code}/financial-profile")
async def patch_financial_profile(
    app_code: str,
    payload: UpdateFinancialProfileRequest,
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> dict:
    app_dto = await update_financial_profile(
        db, app_code=app_code, payload=payload, actor=actor
    )
    return {"application": app_dto}


@router.patch("/{app_code}/documents/{document_id}")
async def patch_document_verification(
    app_code: str,
    document_id: int,
    payload: VerifyDocumentRequest,
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> dict:
    app_dto = await update_document_verification(
        db,
        app_code=app_code,
        document_id=document_id,
        verification_status=payload.verification_status,
        actor=actor,
    )
    return {"application": app_dto}


@router.delete("/{app_code}/documents/{document_id}")
async def delete_document(
    app_code: str,
    document_id: int,
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db_session),
) -> dict:
    app_dto = await soft_delete_document(
        db, app_code=app_code, document_id=document_id, actor=actor
    )
    return {"application": app_dto}

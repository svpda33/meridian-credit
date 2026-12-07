"""Export all 17 MySQL 8 SQLAlchemy ORM models so Alembic detects full schema metadata."""

from app.core.database import Base
from app.models.applications import (
    ApplicantFinancialProfile,
    ApplicationAssignment,
    ApplicationDocument,
    ApplicationDocumentBlob,
    InternalNote,
    LoanApplication,
)
from app.models.governance import (
    ApplicationStatusHistory,
    AuditLog,
    ManagerDecision,
    ModelPrediction,
    Notification,
    OverviewPortfolioSnapshot,
)
from app.models.identity import (
    Institution,
    Permission,
    Role,
    RolePermission,
    User,
    UserSession,
)
from app.models.integrity import (
    IntegrityCheck,
    IntegrityFinding,
    IntegrityReview,
    IntegrityRuleConfig,
)

__all__ = [
    "Base",
    "Institution",
    "Role",
    "Permission",
    "RolePermission",
    "User",
    "UserSession",
    "LoanApplication",
    "ApplicantFinancialProfile",
    "ApplicationDocument",
    "ApplicationDocumentBlob",
    "ApplicationAssignment",
    "InternalNote",
    "ModelPrediction",
    "ManagerDecision",
    "ApplicationStatusHistory",
    "Notification",
    "AuditLog",
    "OverviewPortfolioSnapshot",
    "IntegrityCheck",
    "IntegrityFinding",
    "IntegrityReview",
    "IntegrityRuleConfig",
]

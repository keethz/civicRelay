from pydantic import BaseModel, ConfigDict, Field
from typing import Optional
from datetime import datetime


# ── Report ────────────────────────────────────────────────────────────────────

class ReportCreate(BaseModel):
    description: str = Field(..., min_length=5, max_length=2000)
    latitude: float = Field(..., ge=-90, le=90)
    longitude: float = Field(..., ge=-180, le=180)


class ReportOut(BaseModel):
    id: int
    description: str
    photo_path: Optional[str] = None
    latitude: float
    longitude: float
    category: Optional[str] = None
    agency: Optional[str] = None
    status: str
    urgency: Optional[str] = None
    ai_reason: Optional[str] = None
    ai_confidence: Optional[float] = None
    is_emergency: bool
    held_for_review: bool
    supporter_count: int
    canonical_id: Optional[int] = None
    after_check_passed: Optional[bool] = None
    after_check_reason: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


# ── WorkOrder ─────────────────────────────────────────────────────────────────

class WorkOrderOut(BaseModel):
    id: int
    report_id: int
    agency: str
    status: str
    notes: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class WorkOrderStatusUpdate(BaseModel):
    status: str
    notes: Optional[str] = None


# ── Triage ────────────────────────────────────────────────────────────────────

class TriageResult(BaseModel):
    category: str
    urgency: str          # low | medium | high | emergency
    reason: str
    confidence: float
    is_emergency: bool
    routed_to: str


# ── Area alerts ───────────────────────────────────────────────────────────────

class AreaAlertCreate(BaseModel):
    latitude: float = Field(..., ge=-90, le=90)
    longitude: float = Field(..., ge=-180, le=180)
    radius_meters: float = Field(default=500.0, ge=50, le=10000)


class AreaAlertOut(BaseModel):
    id: int
    subscriber_token: str
    latitude: float
    longitude: float
    radius_meters: float
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class AlertNotificationOut(BaseModel):
    id: int
    report_id: int
    seen: bool
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


# ── After-photo verification ──────────────────────────────────────────────────

class AfterCheckResult(BaseModel):
    passed: bool
    reason: str


class DisputeRequest(BaseModel):
    reason: str = Field(..., min_length=10, max_length=1000)


# ── Auth ──────────────────────────────────────────────────────────────────────

class UserRegister(BaseModel):
    username: str = Field(..., min_length=3, max_length=50, pattern=r"^[a-zA-Z0-9_-]+$")
    password: str = Field(..., min_length=8)
    role: str = Field(default="agency_staff")
    agency: Optional[str] = None


class UserOut(BaseModel):
    id: int
    username: str
    role: str
    agency: Optional[str] = None
    is_active: bool
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    role: str
    agency: Optional[str] = None


# ── Public vs agency report view ──────────────────────────────────────────────

class ReportPublicOut(BaseModel):
    """Subset returned to unauthenticated callers — exact location is fuzzed."""
    id: int
    description: str
    photo_path: Optional[str] = None
    # Fuzzed to ~100 m — set by the endpoint, not the ORM model
    latitude: float
    longitude: float
    category: Optional[str] = None
    status: str
    urgency: Optional[str] = None
    supporter_count: int
    canonical_id: Optional[int] = None
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


# ── Pagination ────────────────────────────────────────────────────────────────

class PaginatedReports(BaseModel):
    total: int
    skip: int
    limit: int
    items: list[ReportPublicOut]

from sqlalchemy import (
    Column, Integer, String, Float, DateTime, Text, Boolean, ForeignKey, Enum
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
import enum
from app.database import Base


class ReportStatus(str, enum.Enum):
    new = "new"
    pending_review = "pending_review"   # safety / low-confidence hold
    accepted = "accepted"
    in_progress = "in_progress"
    resolved = "resolved"
    disputed = "disputed"
    duplicate = "duplicate"


class Category(str, enum.Enum):
    waste = "waste"
    roads = "roads"
    power = "power"
    safety = "safety"
    unsure = "unsure"


class Agency(str, enum.Enum):
    waste_disposal = "waste_disposal"
    public_works = "public_works"
    electric_utility = "electric_utility"
    police = "police"
    dispatcher = "dispatcher"


CATEGORY_AGENCY_MAP: dict[str, Agency] = {
    Category.waste: Agency.waste_disposal,
    Category.roads: Agency.public_works,
    Category.power: Agency.electric_utility,
    Category.safety: Agency.police,
    Category.unsure: Agency.dispatcher,
}


class Report(Base):
    __tablename__ = "reports"

    id = Column(Integer, primary_key=True, index=True)
    description = Column(Text, nullable=False)
    photo_path = Column(String, nullable=True)
    photo_blurred = Column(Boolean, default=False)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    category = Column(String, nullable=True)
    agency = Column(String, nullable=True)
    status = Column(String, default=ReportStatus.new)
    urgency = Column(String, nullable=True)        # low / medium / high / emergency
    ai_reason = Column(Text, nullable=True)
    ai_confidence = Column(Float, nullable=True)
    is_emergency = Column(Boolean, default=False)
    held_for_review = Column(Boolean, default=False)
    supporter_count = Column(Integer, default=1)
    canonical_id = Column(Integer, ForeignKey("reports.id"), nullable=True)  # duplicate → canonical
    after_photo_path = Column(String, nullable=True)
    after_check_passed = Column(Boolean, nullable=True)
    after_check_reason = Column(Text, nullable=True)
    # AI priority scoring (computed after triage)
    priority_score = Column(Float, nullable=True)      # 0–100
    priority_reason = Column(Text, nullable=True)      # natural-language explanation
    is_accessibility = Column(Boolean, default=False)  # touches accessible infrastructure
    is_recurring = Column(Boolean, default=False)      # flagged as recurring issue
    # Policy grounding (rules extracted from city documents by Docling)
    policy_ref = Column(Text, nullable=True)           # e.g. "§3.1 Potholes … — respond within 120 h"
    policy_sla_hours = Column(Integer, nullable=True)  # response target for this report
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    # relationships
    work_orders = relationship("WorkOrder", back_populates="report", cascade="all, delete-orphan")
    duplicates = relationship("Report", foreign_keys=[canonical_id])
    supporters = relationship("ReportSupporter", back_populates="report", cascade="all, delete-orphan")
    verifications = relationship("CommunityVerification", back_populates="report", cascade="all, delete-orphan")


class WorkOrder(Base):
    __tablename__ = "work_orders"

    id = Column(Integer, primary_key=True, index=True)
    report_id = Column(Integer, ForeignKey("reports.id"), nullable=False)
    agency = Column(String, nullable=False)
    status = Column(String, default=ReportStatus.new)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    report = relationship("Report", back_populates="work_orders")


class AreaAlert(Base):
    __tablename__ = "area_alerts"

    id = Column(Integer, primary_key=True, index=True)
    subscriber_token = Column(String, nullable=False, index=True)   # anonymous token
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    radius_meters = Column(Float, default=500.0)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    notifications = relationship("AlertNotification", back_populates="area_alert", cascade="all, delete-orphan")


class AlertNotification(Base):
    __tablename__ = "alert_notifications"

    id = Column(Integer, primary_key=True, index=True)
    area_alert_id = Column(Integer, ForeignKey("area_alerts.id"), nullable=False)
    report_id = Column(Integer, ForeignKey("reports.id"), nullable=False)
    seen = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    area_alert = relationship("AreaAlert", back_populates="notifications")
    report = relationship("Report")


class ReportSupporter(Base):
    __tablename__ = "report_supporters"

    id = Column(Integer, primary_key=True, index=True)
    report_id = Column(Integer, ForeignKey("reports.id"), nullable=False)
    supporter_token = Column(String, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    report = relationship("Report", back_populates="supporters")


class AgencyUser(Base):
    """Login account for agency staff, dispatchers, and admins."""
    __tablename__ = "agency_users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String, unique=True, nullable=False, index=True)
    hashed_password = Column(String, nullable=False)
    role = Column(String, nullable=False, default="agency_staff")  # agency_staff | dispatcher | admin
    agency = Column(String, nullable=True)   # e.g. "waste_disposal"; null for dispatcher/admin
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class CommunityVerification(Base):
    """
    Resident verification of a resolved report.
    Options: fixed | still_problem | partially_fixed | wrong_location | unsafe_to_verify
    One verification per anonymous token per report.
    """
    __tablename__ = "community_verifications"

    CHOICES = ("fixed", "still_problem", "partially_fixed", "wrong_location", "unsafe_to_verify")

    id = Column(Integer, primary_key=True, index=True)
    report_id = Column(Integer, ForeignKey("reports.id"), nullable=False, index=True)
    verifier_token = Column(String, nullable=False)   # anonymous, localStorage UUID
    verdict = Column(String, nullable=False)          # one of CHOICES
    comment = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    report = relationship("Report", back_populates="verifications")


class AuditLog(Base):
    """Immutable record of every status change, triage decision, review action, and dispute."""
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    report_id = Column(Integer, ForeignKey("reports.id"), nullable=True, index=True)
    actor = Column(String, nullable=False)          # "ai", "human", "system"
    action = Column(String, nullable=False)         # "triage", "status_change", "review", "dispute", "support"
    before_value = Column(Text, nullable=True)      # JSON string of old state
    after_value = Column(Text, nullable=True)       # JSON string of new state
    detail = Column(Text, nullable=True)            # human-readable summary
    created_at = Column(DateTime(timezone=True), server_default=func.now())

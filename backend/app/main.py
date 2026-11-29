"""
CivicRelay FastAPI application.
"""
import os
import uuid
import time
import random
import logging
from pathlib import Path
from typing import List, Optional

from fastapi import (
    FastAPI, Depends, HTTPException, Request, UploadFile, File, Form,
    BackgroundTasks, Query, status as http_status,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import OAuth2PasswordRequestForm
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

import json as _json

from app.database import get_db, init_db
from app import models, schemas
from app.models import (
    Report, WorkOrder, AreaAlert, AlertNotification,
    ReportSupporter, AuditLog, AgencyUser, CommunityVerification,
)
from app.triage import run_triage, CONFIDENCE_THRESHOLD, _keyword_emergency
from app.dedup import find_canonical, merge_as_duplicate
from app.alerts import fanout_alerts
from app.image_utils import process_upload
from app.auth import (
    hash_password, verify_password, create_access_token,
    get_current_user, require_role,
)
from app.accountability import router as accountability_router
from app.priority import compute_priority
from app.impact import router as impact_router

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", "uploads"))
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

RATE_LIMIT: dict[str, list[float]] = {}   # ip -> list of epoch seconds (sliding window)
RATE_LIMIT_MAX = int(os.getenv("RATE_LIMIT_MAX", "10"))   # max reports per hour per IP
RATE_LIMIT_WINDOW = 3600  # seconds

# Allowed image magic bytes: JPEG, PNG, GIF, WebP
_IMAGE_MAGIC: list[tuple[bytes, str]] = [
    (b'\xff\xd8\xff', 'JPEG'),
    (b'\x89PNG\r\n\x1a\n', 'PNG'),
    (b'GIF87a', 'GIF'),
    (b'GIF89a', 'GIF'),
    (b'RIFF', 'WebP'),  # followed by WEBP at offset 8, checked separately
]


def _check_rate_limit(ip: str) -> None:
    """Raise HTTP 429 if the IP has exceeded RATE_LIMIT_MAX reports in the last hour."""
    now = time.time()
    window_start = now - RATE_LIMIT_WINDOW
    timestamps = RATE_LIMIT.get(ip, [])
    # Drop entries outside the window
    timestamps = [t for t in timestamps if t > window_start]
    if len(timestamps) >= RATE_LIMIT_MAX:
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit exceeded: max {RATE_LIMIT_MAX} reports per hour."
        )
    timestamps.append(now)
    RATE_LIMIT[ip] = timestamps


def _validate_image_bytes(data: bytes) -> None:
    """Raise HTTP 400 if bytes don't look like a supported image type."""
    for magic, name in _IMAGE_MAGIC:
        if data[:len(magic)] == magic:
            if name == 'WebP' and data[8:12] != b'WEBP':
                continue
            return  # valid
    raise HTTPException(
        status_code=400,
        detail="Uploaded file is not a supported image (JPEG, PNG, GIF, WebP)."
    )

# ── CORS ──────────────────────────────────────────────────────────────────────
# Default to localhost dev origins; override with ALLOWED_ORIGINS in production.
# Example: ALLOWED_ORIGINS="https://civicrelay.example.com,https://app.civicrelay.com"
_raw_origins = os.getenv("ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
ALLOWED_ORIGINS: list[str] = [o.strip() for o in _raw_origins.split(",") if o.strip()]

app = FastAPI(title="CivicRelay API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def on_startup():
    init_db()
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    app.mount("/uploads", StaticFiles(directory=str(UPLOAD_DIR)), name="uploads")

app.include_router(accountability_router)
app.include_router(impact_router)


# ── Audit helper ───────────────────────────────────────────────────────────────

def _audit(
    db: Session,
    *,
    report_id: Optional[int],
    actor: str,
    action: str,
    before: Optional[dict] = None,
    after: Optional[dict] = None,
    detail: Optional[str] = None,
) -> None:
    """Write a single audit log entry. Never raises — log errors are non-fatal."""
    try:
        entry = AuditLog(
            report_id=report_id,
            actor=actor,
            action=action,
            before_value=_json.dumps(before) if before is not None else None,
            after_value=_json.dumps(after) if after is not None else None,
            detail=detail,
        )
        db.add(entry)
        db.commit()
    except Exception as e:
        logger.warning("Audit log write failed: %s", e)


# ── Location privacy ──────────────────────────────────────────────────────────
# Public API fuzz precision: ±~100 m (roughly 0.001 degrees).
_FUZZ_DEG = 0.001


def _fuzz_location(lat: float, lng: float) -> tuple[float, float]:
    """Randomly offset lat/lng by up to ±_FUZZ_DEG (~100 m) for public display."""
    return (
        round(lat + random.uniform(-_FUZZ_DEG, _FUZZ_DEG), 5),
        round(lng + random.uniform(-_FUZZ_DEG, _FUZZ_DEG), 5),
    )


def _public_report(r: Report) -> schemas.ReportPublicOut:
    flat, flng = _fuzz_location(r.latitude, r.longitude)
    return schemas.ReportPublicOut(
        id=r.id,
        description=r.description,
        photo_path=r.photo_path,
        latitude=flat,
        longitude=flng,
        category=r.category,
        status=r.status,
        urgency=r.urgency,
        supporter_count=r.supporter_count,
        canonical_id=r.canonical_id,
        policy_ref=r.policy_ref,
        policy_sla_hours=r.policy_sla_hours,
        created_at=r.created_at,
    )


# ── Auth routes ───────────────────────────────────────────────────────────────

@app.post("/auth/token", response_model=schemas.TokenOut)
def login(
    form: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
):
    user = db.query(AgencyUser).filter(AgencyUser.username == form.username).first()
    if not user or not user.is_active or not verify_password(form.password, user.hashed_password):
        raise HTTPException(
            status_code=http_status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    token = create_access_token(user.username, user.role, user.agency)
    return schemas.TokenOut(access_token=token, token_type="bearer", role=user.role, agency=user.agency)


@app.post("/auth/register", response_model=schemas.UserOut, status_code=201)
def register(
    body: schemas.UserRegister,
    db: Session = Depends(get_db),
    caller: Optional[AgencyUser] = Depends(get_current_user),
):
    """
    Create an agency user. In production restrict to admins; in dev (no admin
    exists yet) the first registration is always allowed.
    """
    admin_exists = db.query(AgencyUser).filter(AgencyUser.role == "admin").first()
    if admin_exists and (caller is None or caller.role != "admin"):
        raise HTTPException(403, "Only admins can register new users")
    if body.role not in ("agency_staff", "dispatcher", "admin"):
        raise HTTPException(422, f"Invalid role '{body.role}'")
    if body.role == "agency_staff" and not body.agency:
        raise HTTPException(422, "agency_staff accounts must specify an agency")
    if db.query(AgencyUser).filter(AgencyUser.username == body.username).first():
        raise HTTPException(409, "Username already taken")
    user = AgencyUser(
        username=body.username,
        hashed_password=hash_password(body.password),
        role=body.role,
        agency=body.agency,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@app.get("/auth/me", response_model=schemas.UserOut)
def me(user: AgencyUser = Depends(require_role())):
    return user


# ── Health ─────────────────────────────────────────────────────────────────────
@app.get("/health")
def health():
    from app.triage import watsonx_configured, GRANITE_MODEL, GRANITE_VISION_MODEL
    return {
        "status": "ok",
        "ai_provider": "watsonx" if watsonx_configured() else "keyword-fallback",
        "text_model": GRANITE_MODEL if watsonx_configured() else None,
        "vision_model": GRANITE_VISION_MODEL if watsonx_configured() else None,
        "policy_rules": len(__import__("app.policy", fromlist=["rules"]).rules()),
    }


# ── Reports ────────────────────────────────────────────────────────────────────

@app.post("/reports", response_model=schemas.ReportOut, status_code=201)
async def create_report(
    request: Request,
    background_tasks: BackgroundTasks,
    description: str = Form(..., min_length=5, max_length=2000),
    latitude: float = Form(...),
    longitude: float = Form(...),
    photo: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    # --- rate limit ---------------------------------------------------------
    client_ip = request.client.host if request.client else "unknown"
    _check_rate_limit(client_ip)

    # --- save photo ---------------------------------------------------------
    photo_path: Optional[str] = None
    if photo and photo.filename:
        contents = await photo.read()
        _validate_image_bytes(contents)
        ext = Path(photo.filename).suffix or ".jpg"
        raw_name = f"{uuid.uuid4().hex}_raw{ext}"
        clean_name = f"{uuid.uuid4().hex}{ext}"
        raw_path = UPLOAD_DIR / raw_name
        clean_path = UPLOAD_DIR / clean_name

        with open(raw_path, "wb") as f:
            f.write(contents)

        try:
            process_upload(str(raw_path), str(clean_path))
            photo_path = str(clean_path)
        except Exception as e:
            logger.warning("Image processing failed, keeping raw: %s", e)
            photo_path = str(raw_path)
        finally:
            if raw_path.exists() and str(raw_path) != photo_path:
                raw_path.unlink(missing_ok=True)

    # --- keyword emergency check --------------------------------------------
    is_emergency = _keyword_emergency(description)

    # --- create DB row -------------------------------------------------------
    report = Report(
        description=description,
        latitude=latitude,
        longitude=longitude,
        photo_path=photo_path,
        is_emergency=is_emergency,
        held_for_review=is_emergency,   # safety: hold until human reviews
        status=models.ReportStatus.pending_review if is_emergency else models.ReportStatus.new,
    )
    db.add(report)
    db.commit()
    db.refresh(report)

    # --- background triage ---------------------------------------------------
    background_tasks.add_task(_triage_and_route, report.id)

    return report


def _triage_and_route(report_id: int):
    """Run AI triage, route to agency, check for duplicates, fanout alerts."""
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        report = db.get(Report, report_id)
        if not report:
            return

        result = run_triage(report.description, report.photo_path)

        old_status = report.status
        report.category = result.category
        report.urgency = result.urgency
        report.ai_reason = result.reason
        report.ai_confidence = result.confidence
        report.is_emergency = result.is_emergency
        report.agency = result.routed_to
        report.policy_ref = result.policy_ref
        report.policy_sla_hours = result.policy_sla_hours

        # Granite Guardian: hold harmful / identifying text for a human
        from app.triage import guardian_screen
        guardian_flag = guardian_screen(report.description)
        if guardian_flag:
            report.ai_reason = f"{result.reason} {guardian_flag}."

        # Safety / low-confidence / Guardian-flagged: hold for human review
        should_hold = (result.is_emergency or result.confidence < CONFIDENCE_THRESHOLD
                       or guardian_flag is not None)
        report.held_for_review = should_hold
        if report.status == models.ReportStatus.new and should_hold:
            report.status = models.ReportStatus.pending_review

        # ── Priority scoring ──────────────────────────────────────────────────
        from datetime import datetime, timezone as _tz
        created = report.created_at
        if created is None:
            created = datetime.now(_tz.utc)
        if created.tzinfo is None:
            created = created.replace(tzinfo=_tz.utc)
        age_hours = (datetime.now(_tz.utc) - created).total_seconds() / 3600
        dup_count = len(report.duplicates) if report.duplicates else 0
        priority = compute_priority(
            description=report.description,
            category=str(result.category) if result.category else None,
            urgency=result.urgency,
            agency=str(result.routed_to) if result.routed_to else None,
            supporter_count=report.supporter_count or 1,
            age_hours=age_hours,
            duplicate_count=dup_count,
            sla_hours=result.policy_sla_hours,
        )
        report.priority_score = priority["score"]
        report.priority_reason = priority["reason"]
        report.is_accessibility = priority["is_accessibility"]
        report.is_recurring = priority["is_recurring"]

        db.commit()
        db.refresh(report)

        _audit(db, report_id=report.id, actor="ai", action="triage",
               before={"status": old_status},
               after={"category": str(result.category), "urgency": result.urgency,
                      "confidence": result.confidence, "agency": str(result.routed_to),
                      "held": should_hold, "status": report.status,
                      "priority_score": priority["score"],
                      "policy": result.policy_ref, "guardian": guardian_flag},
               detail=result.reason)

        # Create work order if not held and not already a duplicate
        if not should_hold and report.status != models.ReportStatus.duplicate:
            canonical = find_canonical(db, report)
            if canonical:
                merge_as_duplicate(db, report, canonical)
                _audit(db, report_id=report.id, actor="system", action="duplicate",
                       after={"canonical_id": canonical.id},
                       detail=f"Merged as duplicate of report #{canonical.id}")
            else:
                wo = WorkOrder(report_id=report.id, agency=result.routed_to)
                db.add(wo)
                db.commit()
                fanout_alerts(db, report)
    finally:
        db.close()


@app.get("/reports", response_model=schemas.PaginatedReports)
def list_reports(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    status: Optional[str] = None,
    agency: Optional[str] = None,
    # Geospatial bounding-box filter (WGS-84 degrees)
    min_lat: Optional[float] = Query(None, ge=-90, le=90),
    max_lat: Optional[float] = Query(None, ge=-90, le=90),
    min_lng: Optional[float] = Query(None, ge=-180, le=180),
    max_lng: Optional[float] = Query(None, ge=-180, le=180),
    db: Session = Depends(get_db),
    caller: Optional[AgencyUser] = Depends(get_current_user),
):
    q = db.query(Report).filter(Report.status != models.ReportStatus.duplicate)
    if status:
        q = q.filter(Report.status == status)
    if agency:
        q = q.filter(Report.agency == agency)
    # Bbox filter
    if min_lat is not None:
        q = q.filter(Report.latitude >= min_lat)
    if max_lat is not None:
        q = q.filter(Report.latitude <= max_lat)
    if min_lng is not None:
        q = q.filter(Report.longitude >= min_lng)
    if max_lng is not None:
        q = q.filter(Report.longitude <= max_lng)
    # Public callers don't see held safety reports
    if caller is None or caller.role not in ("agency_staff", "dispatcher", "admin"):
        q = q.filter(Report.held_for_review == False)  # noqa: E712

    total = q.count()
    rows = q.order_by(Report.created_at.desc()).offset(skip).limit(limit).all()

    is_agency = caller is not None and caller.role in ("agency_staff", "dispatcher", "admin")
    items = [
        schemas.ReportOut.model_validate(r) if is_agency else _public_report(r)
        for r in rows
    ]
    return schemas.PaginatedReports(total=total, skip=skip, limit=limit, items=items)


@app.get("/reports/{report_id}")
def get_report(
    report_id: int,
    db: Session = Depends(get_db),
    caller: Optional[AgencyUser] = Depends(get_current_user),
):
    report = db.get(Report, report_id)
    if not report:
        raise HTTPException(404, "Report not found")
    # Public callers get fuzzed location
    if caller is None or caller.role not in ("agency_staff", "dispatcher", "admin"):
        return _public_report(report)
    return schemas.ReportOut.model_validate(report)


# ── Human review (approve / reject held reports) ─────────────────────────────

@app.post("/reports/{report_id}/review")
def review_report(
    report_id: int,
    approve: bool = Query(...),
    db: Session = Depends(get_db),
    reviewer: AgencyUser = Depends(require_role("dispatcher", "admin")),
):
    report = db.get(Report, report_id)
    if not report:
        raise HTTPException(404)
    if not report.held_for_review:
        raise HTTPException(400, "Report is not pending review")

    old_status = report.status
    if approve:
        report.held_for_review = False
        report.status = models.ReportStatus.accepted
        # Create work order now
        if not db.query(WorkOrder).filter(WorkOrder.report_id == report_id).first():
            wo = WorkOrder(report_id=report.id, agency=report.agency or models.Agency.dispatcher)
            db.add(wo)
        db.commit()
        fanout_alerts(db, report)
        _audit(db, report_id=report_id, actor=reviewer.username, action="review",
               before={"status": old_status}, after={"status": report.status},
               detail=f"Approved by {reviewer.username} ({reviewer.role})")
    else:
        report.status = models.ReportStatus.disputed
        db.commit()
        _audit(db, report_id=report_id, actor=reviewer.username, action="review",
               before={"status": old_status}, after={"status": report.status},
               detail=f"Rejected by {reviewer.username} ({reviewer.role})")

    return {"ok": True}


# ── After-photo verification ──────────────────────────────────────────────────

@app.post("/reports/{report_id}/after-photo", response_model=schemas.AfterCheckResult)
async def upload_after_photo(
    report_id: int,
    photo: UploadFile = File(...),
    db: Session = Depends(get_db),
    uploader: AgencyUser = Depends(require_role("agency_staff", "dispatcher", "admin")),
):
    report = db.get(Report, report_id)
    if not report:
        raise HTTPException(404)
    if report.status not in (models.ReportStatus.in_progress, models.ReportStatus.accepted):
        raise HTTPException(400, "Report is not in progress")
    # agency_staff may only upload for their own agency's reports
    if uploader.role == "agency_staff" and report.agency != uploader.agency:
        raise HTTPException(403, "This report belongs to a different agency")

    contents = await photo.read()
    _validate_image_bytes(contents)  # magic-byte check

    ext = Path(photo.filename).suffix or ".jpg"
    raw_path = UPLOAD_DIR / f"{uuid.uuid4().hex}_after_raw{ext}"
    clean_path = UPLOAD_DIR / f"{uuid.uuid4().hex}_after{ext}"
    with open(raw_path, "wb") as f:
        f.write(contents)

    # Privacy pipeline: EXIF strip + face/plate blur (same as before-photo)
    try:
        process_upload(str(raw_path), str(clean_path))
        after_path = str(clean_path)
    except Exception as e:
        logger.warning("After-photo processing failed, keeping raw: %s", e)
        after_path = str(raw_path)
    finally:
        if raw_path.exists() and str(raw_path) != after_path:
            raw_path.unlink(missing_ok=True)

    result = _compare_before_after(report.photo_path, after_path, report.description)
    old_status = report.status
    report.after_photo_path = after_path
    report.after_check_passed = result.passed
    report.after_check_reason = result.reason
    if result.passed:
        report.status = models.ReportStatus.resolved
    db.commit()
    _audit(db, report_id=report_id, actor=uploader.username, action="after_photo",
           before={"status": old_status}, after={"status": report.status, "passed": result.passed},
           detail=result.reason)
    return result


def _compare_before_after(before_path: Optional[str], after_path: str, description: str) -> schemas.AfterCheckResult:
    """
    Use AI to compare before/after photos.
    Tries watsonx (multi-image chat) → Ollama (multi-image generate) → auto-pass fallback.
    """
    import base64
    import re
    import json as _json
    from app.triage import (
        watsonx_chat, OLLAMA_URL, OLLAMA_MODEL,
    )
    import requests as _req

    prompt_text = (
        f"This civic report is about: '{description}'.\n"
        "You are shown the BEFORE photo first, then the AFTER photo.\n"
        "Has the problem been resolved?\n"
        "Respond with ONLY valid JSON in this exact format:\n"
        "{\"passed\": true, \"reason\": \"one sentence\"}\n"
        "Do not add any other text."
    )

    # Encode available photos
    photos_b64: list[str] = []
    for path in [before_path, after_path]:
        if path and os.path.exists(path):
            with open(path, "rb") as f:
                photos_b64.append(base64.b64encode(f.read()).decode())

    def _parse(text: str) -> Optional[schemas.AfterCheckResult]:
        m = re.search(r'\{[^{}]+\}', text, re.DOTALL)
        if not m:
            return None
        try:
            d = _json.loads(m.group())
            if "passed" not in d:
                return None
            return schemas.AfterCheckResult(
                passed=bool(d["passed"]),
                reason=str(d.get("reason", "AI comparison completed.")),
            )
        except Exception:
            return None

    # ── Try watsonx ──────────────────────────────────────────────────────────
    if photos_b64:
        raw = watsonx_chat(prompt_text, photos_b64, max_tokens=150)
        if raw is None and len(photos_b64) > 1:
            # Granite Vision takes one image per request: judge the AFTER photo alone.
            after_only = (
                f"This civic report was about: '{description}'.\n"
                "This photo was taken AFTER the repair. Is the problem still visible?\n"
                "Respond with ONLY valid JSON: {\"passed\": true, \"reason\": \"one sentence\"} "
                "where passed=true means the problem is no longer visible."
            )
            raw = watsonx_chat(after_only, [photos_b64[-1]], max_tokens=150)
        result = _parse(raw) if raw else None
        if result:
            logger.info("After-photo watsonx comparison: passed=%s", result.passed)
            return result

    # ── Try Ollama ───────────────────────────────────────────────────────────
    if photos_b64:
        payload_ollama: dict = {
            "model": OLLAMA_MODEL,
            "prompt": prompt_text,
            "images": photos_b64,
            "stream": False,
        }
        try:
            resp = _req.post(f"{OLLAMA_URL}/api/generate", json=payload_ollama, timeout=30)
            resp.raise_for_status()
            raw = resp.json().get("response", "")
            result = _parse(raw)
            if result:
                logger.info("After-photo Ollama comparison: passed=%s", result.passed)
                return result
        except Exception as e:
            logger.debug("Ollama after-photo comparison unavailable: %s", e)

    # ── Fallback: no model available — auto-pass, reporter can dispute ───────
    logger.info("After-photo: no AI model available, auto-passing for reporter dispute.")
    return schemas.AfterCheckResult(
        passed=True,
        reason="No AI model available. Issue marked resolved — reporter may dispute if not fixed.",
    )


@app.post("/reports/{report_id}/dispute")
def dispute_resolution(
    report_id: int,
    body: schemas.DisputeRequest,
    db: Session = Depends(get_db),
):
    report = db.get(Report, report_id)
    if not report:
        raise HTTPException(404)
    old_status = report.status
    report.status = models.ReportStatus.disputed
    report.after_check_reason = f"Disputed by reporter: {body.reason}"
    db.commit()
    _audit(db, report_id=report_id, actor="human", action="dispute",
           before={"status": old_status}, after={"status": report.status},
           detail=f"Reporter dispute: {body.reason[:200]}")
    return {"ok": True}


# ── Work orders (agency dashboard) ───────────────────────────────────────────

@app.get("/work-orders", response_model=List[schemas.WorkOrderOut])
def list_work_orders(
    agency: Optional[str] = None,
    status: Optional[str] = None,
    db: Session = Depends(get_db),
):
    q = db.query(WorkOrder)
    if agency:
        q = q.filter(WorkOrder.agency == agency)
    if status:
        q = q.filter(WorkOrder.status == status)
    return q.all()


@app.patch("/work-orders/{wo_id}", response_model=schemas.WorkOrderOut)
def update_work_order(
    wo_id: int,
    body: schemas.WorkOrderStatusUpdate,
    db: Session = Depends(get_db),
    caller: AgencyUser = Depends(require_role("agency_staff", "dispatcher", "admin")),
):
    wo = db.get(WorkOrder, wo_id)
    if not wo:
        raise HTTPException(404)
    # agency_staff can only update their own agency's work orders
    if caller.role == "agency_staff" and wo.agency != caller.agency:
        raise HTTPException(403, "This work order belongs to a different agency")
    old_status = wo.status
    wo.status = body.status
    if body.notes:
        wo.notes = body.notes
    # Sync report status
    if body.status == models.ReportStatus.in_progress:
        wo.report.status = models.ReportStatus.in_progress
    elif body.status == models.ReportStatus.resolved:
        wo.report.status = models.ReportStatus.resolved
    db.commit()
    db.refresh(wo)
    _audit(db, report_id=wo.report_id, actor=caller.username, action="status_change",
           before={"wo_status": old_status},
           after={"wo_status": body.status, "notes": body.notes},
           detail=f"WO #{wo_id} → {body.status} by {caller.username}")
    return wo


# ── Area alerts / subscriptions ───────────────────────────────────────────────

@app.post("/alerts/subscribe", response_model=schemas.AreaAlertOut, status_code=201)
def subscribe(body: schemas.AreaAlertCreate, db: Session = Depends(get_db)):
    token = uuid.uuid4().hex
    sub = AreaAlert(
        subscriber_token=token,
        latitude=body.latitude,
        longitude=body.longitude,
        radius_meters=body.radius_meters,
    )
    db.add(sub)
    db.commit()
    db.refresh(sub)
    return sub


@app.get("/alerts/{token}", response_model=List[schemas.AlertNotificationOut])
def get_alerts(token: str, db: Session = Depends(get_db)):
    sub = db.query(AreaAlert).filter(AreaAlert.subscriber_token == token).first()
    if not sub:
        raise HTTPException(404)
    return sub.notifications


@app.post("/alerts/{token}/{notif_id}/seen")
def mark_seen(token: str, notif_id: int, db: Session = Depends(get_db)):
    sub = db.query(AreaAlert).filter(AreaAlert.subscriber_token == token).first()
    if not sub:
        raise HTTPException(404)
    notif = db.get(AlertNotification, notif_id)
    if not notif or notif.area_alert_id != sub.id:
        raise HTTPException(404)
    notif.seen = True
    db.commit()
    return {"ok": True}


# ── Supporters (upvote / "me too") ────────────────────────────────────────────

@app.post("/reports/{report_id}/support")
def support_report(report_id: int, token: str = Query(...), db: Session = Depends(get_db)):
    report = db.get(Report, report_id)
    if not report:
        raise HTTPException(404)
    # Redirect duplicates to canonical
    target = db.get(Report, report.canonical_id) if report.canonical_id else report
    existing = (
        db.query(ReportSupporter)
        .filter(ReportSupporter.report_id == target.id, ReportSupporter.supporter_token == token)
        .first()
    )
    if existing:
        raise HTTPException(409, "Already supported")
    db.add(ReportSupporter(report_id=target.id, supporter_token=token))
    target.supporter_count = (target.supporter_count or 1) + 1
    db.commit()
    _audit(db, report_id=target.id, actor="human", action="support",
           after={"supporter_count": target.supporter_count},
           detail="Supporter added")
    return {"supporter_count": target.supporter_count}


# ── Community verification ────────────────────────────────────────────────────

@app.post("/reports/{report_id}/verify", response_model=schemas.VerificationSummary)
def community_verify(
    report_id: int,
    body: schemas.CommunityVerifyRequest,
    db: Session = Depends(get_db),
):
    """
    Nearby residents confirm whether a resolved (or open) report reflects reality.
    One verdict per anonymous token per report.
    If majority say still_problem or partially_fixed, the report is re-opened.
    """
    if body.verdict not in schemas.VERIFICATION_CHOICES:
        raise HTTPException(422, f"verdict must be one of: {', '.join(schemas.VERIFICATION_CHOICES)}")

    report = db.get(Report, report_id)
    if not report:
        raise HTTPException(404)

    # One vote per token per report
    existing = (
        db.query(CommunityVerification)
        .filter(
            CommunityVerification.report_id == report_id,
            CommunityVerification.verifier_token == body.token,
        )
        .first()
    )
    if existing:
        raise HTTPException(409, "You have already verified this report")

    db.add(CommunityVerification(
        report_id=report_id,
        verifier_token=body.token,
        verdict=body.verdict,
        comment=body.comment,
    ))
    db.commit()

    # Aggregate all verifications for this report
    all_v = (
        db.query(CommunityVerification)
        .filter(CommunityVerification.report_id == report_id)
        .all()
    )
    counts: dict[str, int] = {c: 0 for c in schemas.VERIFICATION_CHOICES}
    for v in all_v:
        counts[v.verdict] = counts.get(v.verdict, 0) + 1
    total = len(all_v)

    # Community verdict logic (requires at least 3 verifications)
    reopened = False
    if total >= 3:
        problem_votes = counts["still_problem"] + counts["partially_fixed"]
        fixed_votes = counts["fixed"]
        if problem_votes > fixed_votes and report.status == models.ReportStatus.resolved:
            # Reopen the report
            report.status = models.ReportStatus.in_progress
            report.after_check_passed = False
            report.after_check_reason = (
                f"Community re-opened: {problem_votes}/{total} say issue persists."
            )
            db.commit()
            reopened = True
            _audit(db, report_id=report_id, actor="community", action="reopen",
                   before={"status": "resolved"},
                   after={"status": "in_progress"},
                   detail=f"Community verification: {problem_votes} problem votes vs {fixed_votes} fixed")
        community_verdict = (
            "confirmed_fixed" if fixed_votes >= problem_votes and fixed_votes > 0
            else "needs_attention" if problem_votes > 0
            else "insufficient_data"
        )
    else:
        community_verdict = "insufficient_data"

    return schemas.VerificationSummary(
        report_id=report_id,
        total=total,
        fixed=counts["fixed"],
        still_problem=counts["still_problem"],
        partially_fixed=counts["partially_fixed"],
        wrong_location=counts["wrong_location"],
        unsafe_to_verify=counts["unsafe_to_verify"],
        community_verdict=community_verdict,
        reopened=reopened,
    )


@app.get("/reports/{report_id}/verify", response_model=schemas.VerificationSummary)
def get_verification_summary(report_id: int, db: Session = Depends(get_db)):
    """Get the current community verification tally for a report."""
    if not db.get(Report, report_id):
        raise HTTPException(404)
    all_v = (
        db.query(CommunityVerification)
        .filter(CommunityVerification.report_id == report_id)
        .all()
    )
    counts: dict[str, int] = {c: 0 for c in schemas.VERIFICATION_CHOICES}
    for v in all_v:
        counts[v.verdict] = counts.get(v.verdict, 0) + 1
    total = len(all_v)
    problem_votes = counts["still_problem"] + counts["partially_fixed"]
    fixed_votes = counts["fixed"]
    if total >= 3:
        community_verdict = (
            "confirmed_fixed" if fixed_votes >= problem_votes and fixed_votes > 0
            else "needs_attention" if problem_votes > 0
            else "insufficient_data"
        )
    else:
        community_verdict = "insufficient_data"
    return schemas.VerificationSummary(
        report_id=report_id, total=total,
        fixed=fixed_votes, still_problem=counts["still_problem"],
        partially_fixed=counts["partially_fixed"], wrong_location=counts["wrong_location"],
        unsafe_to_verify=counts["unsafe_to_verify"],
        community_verdict=community_verdict, reopened=False,
    )


# ── Audit log (read-only) ─────────────────────────────────────────────────────

@app.get("/reports/{report_id}/audit")
def get_audit_log(report_id: int, db: Session = Depends(get_db)):
    """Return the full audit trail for a report, oldest first."""
    if not db.get(Report, report_id):
        raise HTTPException(404, "Report not found")
    entries = (
        db.query(AuditLog)
        .filter(AuditLog.report_id == report_id)
        .order_by(AuditLog.created_at)
        .all()
    )
    return [
        {
            "id": e.id,
            "actor": e.actor,
            "action": e.action,
            "before": _json.loads(e.before_value) if e.before_value else None,
            "after": _json.loads(e.after_value) if e.after_value else None,
            "detail": e.detail,
            "created_at": e.created_at.isoformat() if e.created_at else None,
        }
        for e in entries
    ]


# ── Triage endpoint (direct, for testing) ─────────────────────────────────────

@app.post("/triage", response_model=schemas.TriageResult)
async def triage_only(
    description: str = Form(...),
    photo: Optional[UploadFile] = File(None),
):
    photo_path = None
    if photo and photo.filename:
        ext = Path(photo.filename).suffix or ".jpg"
        tmp = UPLOAD_DIR / f"{uuid.uuid4().hex}_triage{ext}"
        with open(tmp, "wb") as f:
            f.write(await photo.read())
        photo_path = str(tmp)
    result = run_triage(description, photo_path)
    if photo_path and os.path.exists(photo_path):
        os.remove(photo_path)
    return result

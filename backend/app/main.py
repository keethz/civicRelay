"""
CivicRelay FastAPI application.
"""
import os
import uuid
import time
import logging
from pathlib import Path
from typing import List, Optional

from fastapi import (
    FastAPI, Depends, HTTPException, Request, UploadFile, File, Form, BackgroundTasks, Query
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

import json as _json

from app.database import get_db, init_db
from app import models, schemas
from app.models import Report, WorkOrder, AreaAlert, AlertNotification, ReportSupporter, AuditLog
from app.triage import run_triage, CONFIDENCE_THRESHOLD, _keyword_emergency
from app.dedup import find_canonical, merge_as_duplicate
from app.alerts import fanout_alerts
from app.image_utils import process_upload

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

app = FastAPI(title="CivicRelay API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def on_startup():
    init_db()
    # Mount uploads directory after DB init (directory must exist first)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    app.mount("/uploads", StaticFiles(directory=str(UPLOAD_DIR)), name="uploads")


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


# ── Health ─────────────────────────────────────────────────────────────────────
@app.get("/health")
def health():
    return {"status": "ok"}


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

        # Safety / low-confidence: hold for human review
        should_hold = result.is_emergency or result.confidence < CONFIDENCE_THRESHOLD
        report.held_for_review = should_hold
        if report.status == models.ReportStatus.new and should_hold:
            report.status = models.ReportStatus.pending_review

        db.commit()
        db.refresh(report)

        _audit(db, report_id=report.id, actor="ai", action="triage",
               before={"status": old_status},
               after={"category": str(result.category), "urgency": result.urgency,
                      "confidence": result.confidence, "agency": str(result.routed_to),
                      "held": should_hold, "status": report.status},
               detail=result.reason)

        # Create work order if not held and not already a duplicate
        if not should_hold and report.status != models.ReportStatus.duplicate:
            # Check duplicates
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


@app.get("/reports", response_model=List[schemas.ReportOut])
def list_reports(
    skip: int = 0,
    limit: int = 100,
    status: Optional[str] = None,
    agency: Optional[str] = None,
    db: Session = Depends(get_db),
):
    q = db.query(Report)
    if status:
        q = q.filter(Report.status == status)
    if agency:
        q = q.filter(Report.agency == agency)
    return q.offset(skip).limit(limit).all()


@app.get("/reports/{report_id}", response_model=schemas.ReportOut)
def get_report(report_id: int, db: Session = Depends(get_db)):
    report = db.get(Report, report_id)
    if not report:
        raise HTTPException(404, "Report not found")
    return report


# ── Human review (approve / reject held reports) ─────────────────────────────

@app.post("/reports/{report_id}/review")
def review_report(
    report_id: int,
    approve: bool = Query(...),
    db: Session = Depends(get_db),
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
        _audit(db, report_id=report_id, actor="human", action="review",
               before={"status": old_status}, after={"status": report.status},
               detail="Human reviewer approved report")
    else:
        report.status = models.ReportStatus.disputed
        db.commit()
        _audit(db, report_id=report_id, actor="human", action="review",
               before={"status": old_status}, after={"status": report.status},
               detail="Human reviewer rejected report")

    return {"ok": True}


# ── After-photo verification ──────────────────────────────────────────────────

@app.post("/reports/{report_id}/after-photo", response_model=schemas.AfterCheckResult)
async def upload_after_photo(
    report_id: int,
    photo: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    report = db.get(Report, report_id)
    if not report:
        raise HTTPException(404)
    if report.status not in (models.ReportStatus.in_progress, models.ReportStatus.accepted):
        raise HTTPException(400, "Report is not in progress")

    ext = Path(photo.filename).suffix or ".jpg"
    after_path = UPLOAD_DIR / f"{uuid.uuid4().hex}_after{ext}"
    contents = await photo.read()
    with open(after_path, "wb") as f:
        f.write(contents)

    # Compare using AI if available, otherwise auto-pass
    result = _compare_before_after(report.photo_path, str(after_path), report.description)
    report.after_photo_path = str(after_path)
    report.after_check_passed = result.passed
    report.after_check_reason = result.reason
    if result.passed:
        report.status = models.ReportStatus.resolved
    db.commit()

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
        _get_watsonx_token, WATSONX_URL, WATSONX_PROJECT_ID, GRANITE_MODEL,
        OLLAMA_URL, OLLAMA_MODEL,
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
    token = _get_watsonx_token()
    if token and WATSONX_PROJECT_ID and photos_b64:
        content: list[dict] = [{"type": "text", "text": prompt_text}]
        for b64 in photos_b64:
            content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}})
        payload = {
            "model_id": GRANITE_MODEL,
            "project_id": WATSONX_PROJECT_ID,
            "messages": [{"role": "user", "content": content}],
            "parameters": {"max_new_tokens": 150, "temperature": 0.1},
        }
        try:
            resp = _req.post(
                f"{WATSONX_URL}/ml/v1/text/chat?version=2024-05-31",
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                json=payload,
                timeout=30,
            )
            resp.raise_for_status()
            raw = resp.json()["choices"][0]["message"]["content"]
            result = _parse(raw)
            if result:
                logger.info("After-photo watsonx comparison: passed=%s", result.passed)
                return result
        except Exception as e:
            logger.warning("Watsonx after-photo comparison failed: %s", e)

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
):
    wo = db.get(WorkOrder, wo_id)
    if not wo:
        raise HTTPException(404)
    old_status = wo.status
    wo.status = body.status
    if body.notes:
        wo.notes = body.notes
    # Sync report status
    if body.status == models.ReportStatus.in_progress:
        wo.report.status = models.ReportStatus.in_progress
    db.commit()
    db.refresh(wo)
    _audit(db, report_id=wo.report_id, actor="human", action="status_change",
           before={"wo_status": old_status},
           after={"wo_status": body.status, "notes": body.notes},
           detail=f"Work order #{wo_id} moved to {body.status}")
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

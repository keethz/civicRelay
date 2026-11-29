"""
Duplicate detection: same category, within 50 m, similar description.
Uses Levenshtein ratio from difflib (no extra deps).
"""
import math
from difflib import SequenceMatcher
from typing import Optional

from sqlalchemy.orm import Session

from app.models import Report, ReportStatus


DUPLICATE_RADIUS_METERS = 50.0
DESCRIPTION_SIMILARITY_THRESHOLD = 0.5


def _haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Return distance in metres between two lat/lon points."""
    R = 6_371_000  # Earth radius in metres
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def _text_similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, a.lower(), b.lower()).ratio()


def find_canonical(db: Session, report: Report) -> Optional[Report]:
    """
    Look for an existing non-duplicate report with the same category,
    within DUPLICATE_RADIUS_METERS and sufficiently similar description.
    Returns the canonical report if found.
    """
    if not report.category:
        return None

    candidates = (
        db.query(Report)
        .filter(
            Report.id != report.id,
            Report.category == report.category,
            Report.canonical_id.is_(None),          # only canonical reports
            Report.status != ReportStatus.duplicate,
        )
        .all()
    )

    for candidate in candidates:
        dist = _haversine(report.latitude, report.longitude, candidate.latitude, candidate.longitude)
        if dist > DUPLICATE_RADIUS_METERS:
            continue
        sim = _text_similarity(report.description, candidate.description)
        if sim >= DESCRIPTION_SIMILARITY_THRESHOLD:
            return candidate

    return None


def merge_as_duplicate(db: Session, report: Report, canonical: Report) -> None:
    """Mark report as a duplicate of canonical and increment supporter count."""
    report.canonical_id = canonical.id
    report.status = ReportStatus.duplicate
    canonical.supporter_count = (canonical.supporter_count or 1) + 1
    db.commit()

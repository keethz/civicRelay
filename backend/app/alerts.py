"""
Alert fanout: after a report passes review, notify subscribers whose area
overlaps the report location.
"""
import math
from sqlalchemy.orm import Session

from app.models import AreaAlert, AlertNotification, Report


def _haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    R = 6_371_000
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def fanout_alerts(db: Session, report: Report) -> int:
    """
    Create AlertNotification rows for every AreaAlert whose circle
    contains the report's location.
    Returns the number of notifications created.
    """
    subscriptions = db.query(AreaAlert).all()
    created = 0
    for sub in subscriptions:
        dist = _haversine(report.latitude, report.longitude, sub.latitude, sub.longitude)
        if dist <= sub.radius_meters:
            notif = AlertNotification(area_alert_id=sub.id, report_id=report.id)
            db.add(notif)
            created += 1
    if created:
        db.commit()
    return created

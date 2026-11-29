"""
Public Accountability API — /accountability

Returns pre-aggregated metrics from Reports, WorkOrders, and AuditLogs.
Everything is computed server-side so the frontend stays lightweight.

Metrics returned
─────────────────
agency_stats[]       Per-agency: response_time_hours, resolution_time_hours,
                     total, resolved, overdue, resolution_rate,
                     dispute_rate, sla_met_rate
overall              City-wide summary totals
category_breakdown[] Reports per category
trend_weekly[]       Submissions + resolutions per ISO week (last 12 weeks)
overdue_reports[]    Reports past SLA target, fuzzed location
neighbourhood_grid[] Lat/lng buckets with unresolved count (heatmap data)
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Report, WorkOrder, AuditLog, ReportStatus

router = APIRouter(prefix="/accountability", tags=["accountability"])

# ── Service-level targets (hours) ────────────────────────────────────────────
# Realistic municipal targets — overdue when exceeded.
SLA_HOURS: dict[str, int] = {
    "waste_disposal":  72,   # 3 days
    "public_works":    120,  # 5 days
    "electric_utility": 24,  # 1 day  (utility outages)
    "police":           4,   # 4 hours (non-emergency safety)
    "dispatcher":      48,   # 2 days
}
DEFAULT_SLA = 72

# Fuzz precision for public heatmap: ~500 m grid buckets
_GRID_DEG = 0.005


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _hours(delta: Optional[timedelta]) -> Optional[float]:
    if delta is None:
        return None
    return round(delta.total_seconds() / 3600, 1)


def _iso_week(dt: datetime) -> str:
    """Return 'YYYY-Www' string."""
    iso = dt.isocalendar()
    return f"{iso[0]}-W{iso[1]:02d}"


def _snap(coord: float, grid: float) -> float:
    """Snap coordinate to nearest grid bucket."""
    return round(math.floor(coord / grid) * grid, 6)


# ── Main endpoint ─────────────────────────────────────────────────────────────

@router.get("")
def get_accountability(db: Session = Depends(get_db)):
    now = _now()

    # Fetch all canonical, non-hidden reports
    all_reports: list[Report] = (
        db.query(Report)
        .filter(
            Report.canonical_id.is_(None),
            Report.status != ReportStatus.duplicate,
        )
        .all()
    )

    # Fetch all work orders
    all_wos: list[WorkOrder] = db.query(WorkOrder).all()
    wo_by_report: dict[int, WorkOrder] = {wo.report_id: wo for wo in all_wos}

    # Fetch dispute audit entries
    dispute_report_ids: set[int] = set(
        row.report_id
        for row in db.query(AuditLog.report_id)
        .filter(AuditLog.action == "dispute", AuditLog.report_id.isnot(None))
        .all()
    )

    # ── Per-agency accumulators ───────────────────────────────────────────────
    agencies = list(SLA_HOURS.keys())
    acc: dict[str, dict] = {
        a: dict(
            response_times=[], resolution_times=[],
            total=0, resolved=0, overdue=0, disputed=0,
            sla_met=0, sla_applicable=0,
        )
        for a in agencies
    }

    overall = dict(
        total=0, resolved=0, in_progress=0, pending=0,
        disputed=0, overdue=0,
    )

    category_counts: dict[str, int] = {}
    neighbourhood: dict[tuple[float, float], dict] = {}

    # 12-week trend: { iso_week -> {submitted, resolved} }
    cutoff = now - timedelta(weeks=12)
    trend: dict[str, dict] = {}

    overdue_list: list[dict] = []

    for r in all_reports:
        created = r.created_at
        if created is None:
            continue
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)

        agency_key = r.agency or "dispatcher"
        a = acc.get(agency_key)

        # Overall counters
        overall["total"] += 1
        cat = r.category or "unsure"
        category_counts[cat] = category_counts.get(cat, 0) + 1

        # Trend
        if created >= cutoff:
            wk = _iso_week(created)
            if wk not in trend:
                trend[wk] = {"week": wk, "submitted": 0, "resolved": 0}
            trend[wk]["submitted"] += 1
            if r.status == ReportStatus.resolved:
                trend[wk]["resolved"] += 1

        # Status
        if r.status == ReportStatus.resolved:
            overall["resolved"] += 1
        elif r.status == ReportStatus.in_progress:
            overall["in_progress"] += 1
        elif r.status in (ReportStatus.new, ReportStatus.pending_review, ReportStatus.accepted):
            overall["pending"] += 1
        if r.status == ReportStatus.disputed:
            overall["disputed"] += 1

        if a is None:
            continue

        a["total"] += 1

        wo = wo_by_report.get(r.id)
        sla_target = SLA_HOURS.get(agency_key, DEFAULT_SLA)

        # Response time = time from report created → work order created
        if wo and wo.created_at:
            wo_created = wo.created_at
            if wo_created.tzinfo is None:
                wo_created = wo_created.replace(tzinfo=timezone.utc)
            a["response_times"].append(wo_created - created)

        # Resolution time = time from report created → resolved
        resolved_at: Optional[datetime] = None
        if r.status == ReportStatus.resolved and r.updated_at:
            resolved_at = r.updated_at
            if resolved_at.tzinfo is None:
                resolved_at = resolved_at.replace(tzinfo=timezone.utc)
            delta = resolved_at - created
            a["resolution_times"].append(delta)
            a["resolved"] += 1
            # SLA met?
            a["sla_applicable"] += 1
            if delta.total_seconds() / 3600 <= sla_target:
                a["sla_met"] += 1

        # Overdue: open + past SLA
        age_hours = (now - created).total_seconds() / 3600
        is_open = r.status not in (ReportStatus.resolved, ReportStatus.duplicate)
        if is_open and age_hours > sla_target:
            a["overdue"] += 1
            overall["overdue"] += 1
            overdue_list.append({
                "id": r.id,
                "description": r.description[:80],
                "category": r.category,
                "agency": agency_key,
                "urgency": r.urgency,
                "age_hours": round(age_hours, 1),
                "sla_hours": sla_target,
                "latitude": _snap(r.latitude, _GRID_DEG),
                "longitude": _snap(r.longitude, _GRID_DEG),
                "created_at": created.isoformat(),
            })

        # Disputes
        if r.id in dispute_report_ids:
            a["disputed"] += 1

        # Neighbourhood heatmap (unresolved only)
        if r.status not in (ReportStatus.resolved, ReportStatus.duplicate):
            bucket = (_snap(r.latitude, _GRID_DEG), _snap(r.longitude, _GRID_DEG))
            if bucket not in neighbourhood:
                neighbourhood[bucket] = {"lat": bucket[0], "lng": bucket[1], "count": 0, "categories": {}}
            neighbourhood[bucket]["count"] += 1
            neighbourhood[bucket]["categories"][cat] = neighbourhood[bucket]["categories"].get(cat, 0) + 1

    # ── Serialise per-agency stats ────────────────────────────────────────────
    agency_stats = []
    for agency_key, a in acc.items():
        n = a["total"]
        resolved = a["resolved"]
        resp_times = a["response_times"]
        res_times = a["resolution_times"]
        disputed = a["disputed"]
        sla_app = a["sla_applicable"]
        sla_met = a["sla_met"]

        avg_response = _hours(
            sum(resp_times, timedelta()) / len(resp_times) if resp_times else None
        )
        avg_resolution = _hours(
            sum(res_times, timedelta()) / len(res_times) if res_times else None
        )

        agency_stats.append({
            "agency": agency_key,
            "total_reports": n,
            "resolved": resolved,
            "overdue": a["overdue"],
            "disputed": disputed,
            "avg_response_hours": avg_response,
            "avg_resolution_hours": avg_resolution,
            "resolution_rate": round(resolved / n, 3) if n else 0,
            "dispute_rate": round(disputed / n, 3) if n else 0,
            "sla_met_rate": round(sla_met / sla_app, 3) if sla_app else None,
            "sla_target_hours": SLA_HOURS.get(agency_key, DEFAULT_SLA),
        })

    # Sort overdue by age descending
    overdue_list.sort(key=lambda x: x["age_hours"], reverse=True)

    # Trend: fill missing weeks with zeros and sort
    all_weeks = sorted(trend.keys())
    trend_list = [trend[w] for w in all_weeks]

    # Neighbourhood: top 100 hotspots
    hotspots = sorted(neighbourhood.values(), key=lambda x: x["count"], reverse=True)[:100]

    overall["resolution_rate"] = (
        round(overall["resolved"] / overall["total"], 3) if overall["total"] else 0
    )
    overall["dispute_rate"] = (
        round(overall["disputed"] / overall["total"], 3) if overall["total"] else 0
    )
    overall["overdue_rate"] = (
        round(overall["overdue"] / overall["total"], 3) if overall["total"] else 0
    )

    return {
        "generated_at": now.isoformat(),
        "overall": overall,
        "agency_stats": agency_stats,
        "category_breakdown": [
            {"category": k, "count": v}
            for k, v in sorted(category_counts.items(), key=lambda x: -x[1])
        ],
        "trend_weekly": trend_list,
        "overdue_reports": overdue_list[:50],  # max 50 for payload size
        "neighbourhood_hotspots": hotspots,
        "sla_targets": SLA_HOURS,
    }

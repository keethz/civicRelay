"""
Civic Impact Dashboard API — /impact

A richer, public-facing endpoint that extends /accountability with:
- Community supporters total
- Accessibility-related issues count + list
- Recurring issues
- Priority score distribution
- Community verification summary
- Top-priority open reports
"""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Report, WorkOrder, ReportSupporter, CommunityVerification, AuditLog, ReportStatus
from app.accountability import SLA_HOURS, DEFAULT_SLA, sla_for, _snap, _iso_week, _now, _hours

router = APIRouter(prefix="/impact", tags=["impact"])

_GRID_DEG = 0.005


@router.get("")
def get_impact(db: Session = Depends(get_db)):
    now = _now()

    # All canonical, non-duplicate reports
    all_reports: list[Report] = (
        db.query(Report)
        .filter(
            Report.canonical_id.is_(None),
            Report.status != ReportStatus.duplicate,
        )
        .all()
    )

    all_wos: list[WorkOrder] = db.query(WorkOrder).all()
    wo_by_report: dict[int, WorkOrder] = {wo.report_id: wo for wo in all_wos}

    # Total community supporters (all ReportSupporters across all reports)
    total_supporters = db.query(ReportSupporter).count()

    # Dispute/reopen audit entries
    dispute_ids: set[int] = set(
        r for (r,) in db.query(AuditLog.report_id)
        .filter(AuditLog.action.in_(["dispute", "reopen"]), AuditLog.report_id.isnot(None))
        .all()
    )

    # ── Accumulators ─────────────────────────────────────────────────────────
    total = open_count = resolved_count = 0
    response_times: list[timedelta] = []
    resolution_times: list[timedelta] = []
    overdue_count = 0
    agency_counts: dict[str, dict] = defaultdict(lambda: {"total": 0, "resolved": 0, "overdue": 0})
    category_counts: dict[str, int] = defaultdict(int)
    neighbourhood: dict[tuple, dict] = {}
    dispute_count = 0
    accessibility_count = 0
    recurring_count = 0
    priority_buckets = {"critical": 0, "high": 0, "medium": 0, "low": 0, "unscored": 0}
    top_priority: list[dict] = []
    cutoff = now - timedelta(weeks=12)
    trend: dict[str, dict] = {}

    for r in all_reports:
        created = r.created_at
        if created is None:
            continue
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)

        total += 1
        cat = r.category or "unsure"
        category_counts[cat] += 1
        agency_key = r.agency or "dispatcher"
        sla = sla_for(agency_key, r.policy_sla_hours)
        age_hours = (now - created).total_seconds() / 3600

        # Status
        is_open = r.status not in (ReportStatus.resolved, ReportStatus.duplicate)
        if is_open:
            open_count += 1
        else:
            resolved_count += 1

        agency_counts[agency_key]["total"] += 1

        # Response time
        wo = wo_by_report.get(r.id)
        if wo and wo.created_at:
            woc = wo.created_at
            if woc.tzinfo is None:
                woc = woc.replace(tzinfo=timezone.utc)
            response_times.append(woc - created)

        # Resolution time
        if r.status == ReportStatus.resolved and r.updated_at:
            upd = r.updated_at
            if upd.tzinfo is None:
                upd = upd.replace(tzinfo=timezone.utc)
            resolution_times.append(upd - created)
            agency_counts[agency_key]["resolved"] += 1

        # Overdue
        if is_open and age_hours > sla:
            overdue_count += 1
            agency_counts[agency_key]["overdue"] += 1

        # Disputes
        if r.id in dispute_ids:
            dispute_count += 1

        # Accessibility & recurring
        if getattr(r, "is_accessibility", False):
            accessibility_count += 1
        if getattr(r, "is_recurring", False):
            recurring_count += 1

        # Priority buckets
        ps = getattr(r, "priority_score", None)
        if ps is None:
            priority_buckets["unscored"] += 1
        elif ps >= 75:
            priority_buckets["critical"] += 1
        elif ps >= 50:
            priority_buckets["high"] += 1
        elif ps >= 30:
            priority_buckets["medium"] += 1
        else:
            priority_buckets["low"] += 1

        # Top priority open reports
        if is_open and ps is not None and ps >= 50:
            top_priority.append({
                "id": r.id,
                "description": r.description[:100],
                "category": r.category,
                "agency": agency_key,
                "urgency": r.urgency,
                "priority_score": ps,
                "priority_reason": getattr(r, "priority_reason", None),
                "supporter_count": r.supporter_count,
                "is_accessibility": getattr(r, "is_accessibility", False),
                "is_recurring": getattr(r, "is_recurring", False),
                "age_hours": round(age_hours, 1),
                "latitude": _snap(r.latitude, _GRID_DEG),
                "longitude": _snap(r.longitude, _GRID_DEG),
                "created_at": created.isoformat(),
            })

        # Neighbourhood heatmap (open only)
        if is_open:
            bucket = (_snap(r.latitude, _GRID_DEG), _snap(r.longitude, _GRID_DEG))
            if bucket not in neighbourhood:
                neighbourhood[bucket] = {
                    "lat": bucket[0], "lng": bucket[1],
                    "count": 0, "categories": {},
                    "max_priority": 0.0,
                }
            neighbourhood[bucket]["count"] += 1
            neighbourhood[bucket]["categories"][cat] = neighbourhood[bucket]["categories"].get(cat, 0) + 1
            if ps and ps > neighbourhood[bucket]["max_priority"]:
                neighbourhood[bucket]["max_priority"] = ps

        # Trend
        if created >= cutoff:
            wk = _iso_week(created)
            if wk not in trend:
                trend[wk] = {"week": wk, "submitted": 0, "resolved": 0, "accessibility": 0}
            trend[wk]["submitted"] += 1
            if r.status == ReportStatus.resolved:
                trend[wk]["resolved"] += 1
            if getattr(r, "is_accessibility", False):
                trend[wk]["accessibility"] += 1

    # Community verifications
    all_verifs = db.query(CommunityVerification).all()
    verif_by_verdict: dict[str, int] = defaultdict(int)
    for v in all_verifs:
        verif_by_verdict[v.verdict] += 1
    total_verifs = len(all_verifs)

    # Averages
    avg_resp = _hours(sum(response_times, timedelta()) / len(response_times)) if response_times else None
    avg_res = _hours(sum(resolution_times, timedelta()) / len(resolution_times)) if resolution_times else None

    # Agency stats
    agency_stats = [
        {
            "agency": k,
            "total": v["total"],
            "resolved": v["resolved"],
            "overdue": v["overdue"],
            "resolution_rate": round(v["resolved"] / v["total"], 3) if v["total"] else 0,
        }
        for k, v in sorted(agency_counts.items(), key=lambda x: -x[1]["total"])
    ]

    top_priority.sort(key=lambda x: -x["priority_score"])

    hotspots = sorted(neighbourhood.values(), key=lambda x: x["count"], reverse=True)[:100]
    trend_list = [trend[w] for w in sorted(trend.keys())]

    return {
        "generated_at": now.isoformat(),
        # Headline numbers
        "total_reports": total,
        "open_reports": open_count,
        "resolved_reports": resolved_count,
        "overdue_reports": overdue_count,
        "avg_response_hours": avg_resp,
        "avg_resolution_hours": avg_res,
        "resolution_rate": round(resolved_count / total, 3) if total else 0,
        "dispute_reopen_rate": round(dispute_count / total, 3) if total else 0,
        "dispute_count": dispute_count,
        # Community
        "total_community_supporters": total_supporters,
        "community_verifications": {
            "total": total_verifs,
            "by_verdict": dict(verif_by_verdict),
        },
        # Special issue types
        "accessibility_issues": accessibility_count,
        "recurring_issues": recurring_count,
        # Priority
        "priority_distribution": priority_buckets,
        "top_priority_reports": top_priority[:20],
        # Breakdowns
        "agency_stats": agency_stats,
        "category_breakdown": [
            {"category": k, "count": v}
            for k, v in sorted(category_counts.items(), key=lambda x: -x[1])
        ],
        "trend_weekly": trend_list,
        "neighbourhood_hotspots": hotspots,
        "sla_targets": SLA_HOURS,
    }

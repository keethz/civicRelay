"""
AI-assisted priority scoring for CivicRelay reports.

Produces a transparent 0–100 score and a natural-language explanation.

Score components (each normalised to 0–1 then weighted):
  safety_risk      30 pts  — urgency level + category
  community_signal 20 pts  — supporter count (log-scaled)
  overdue_pressure 20 pts  — age relative to SLA target
  accessibility    15 pts  — description mentions accessible infrastructure
  recurrence       10 pts  — description mentions "again", duplicates exist
  population_prox   5 pts  — keywords: school, hospital, transit, senior

The result also tags is_accessibility and is_recurring on the report.
"""
from __future__ import annotations

import math
import re
from typing import Optional

# ── Weights ───────────────────────────────────────────────────────────────────
W_SAFETY       = 30
W_COMMUNITY    = 20
W_OVERDUE      = 20
W_ACCESSIBILITY = 15
W_RECURRENCE   = 10
W_PROXIMITY    =  5

# ── Urgency levels → fraction ─────────────────────────────────────────────────
URGENCY_FRAC: dict[str, float] = {
    "emergency": 1.0,
    "high":      0.80,
    "medium":    0.50,
    "low":       0.20,
}

# ── SLA hours per agency ──────────────────────────────────────────────────────
SLA_HOURS: dict[str, int] = {
    "waste_disposal":   72,
    "public_works":    120,
    "electric_utility":  24,
    "police":             4,
    "dispatcher":        48,
}
DEFAULT_SLA = 72

# ── Accessibility keywords ────────────────────────────────────────────────────
_ACCESS_RE = re.compile(
    r"\b(sidewalk|pavement|kerb|curb|ramp|tactile|wheelchair|accessible|"
    r"blind|mobility|crutch|pram|stroller|pedestrian crossing|crosswalk|"
    r"bus stop|bus shelter|handrail|step|stairs|footpath|path)\b",
    re.IGNORECASE,
)

# ── Recurrence keywords ───────────────────────────────────────────────────────
_RECUR_RE = re.compile(
    r"\b(again|repeatedly|recurring|always|every week|every month|"
    r"months ago|weeks ago|still not fixed|never fixed|back again|third time|"
    r"second time|keeps happening|reported before)\b",
    re.IGNORECASE,
)

# ── Proximity / population keywords ──────────────────────────────────────────
_PROX_RE = re.compile(
    r"\b(school|hospital|clinic|pharmacy|bus stop|train station|metro|"
    r"transit|senior|elderly|care home|nursery|playground|park)\b",
    re.IGNORECASE,
)


# ── Main scoring function ─────────────────────────────────────────────────────

def compute_priority(
    description: str,
    category: Optional[str],
    urgency: Optional[str],
    agency: Optional[str],
    supporter_count: int,
    age_hours: float,
    duplicate_count: int = 0,     # number of duplicate reports merged into this one
) -> dict:
    """
    Returns {score: float, reason: str, is_accessibility: bool, is_recurring: bool}.
    score is 0–100 (higher = more urgent action needed).
    """
    reasons: list[str] = []

    # ── Safety / urgency component ────────────────────────────────────────────
    urg_frac = URGENCY_FRAC.get(urgency or "low", 0.2)
    # Safety category gets an extra boost
    if category == "safety":
        urg_frac = min(1.0, urg_frac + 0.2)
    safety_pts = urg_frac * W_SAFETY
    if urg_frac >= 0.8:
        reasons.append(f"{urgency} urgency safety risk")
    elif urg_frac >= 0.5:
        reasons.append(f"{urgency} urgency")

    # ── Community signal (log-scaled to diminish at large counts) ─────────────
    if supporter_count > 1:
        comm_frac = min(1.0, math.log10(supporter_count) / math.log10(200))
        comm_pts = comm_frac * W_COMMUNITY
        if supporter_count >= 10:
            reasons.append(f"{supporter_count} community supporters")
    else:
        comm_pts = 0.0

    if duplicate_count > 0:
        comm_pts = min(comm_pts + 5, W_COMMUNITY)
        reasons.append(f"reported by {duplicate_count + 1} people independently")

    # ── Overdue pressure ──────────────────────────────────────────────────────
    sla = SLA_HOURS.get(agency or "dispatcher", DEFAULT_SLA)
    if age_hours <= 0:
        overdue_frac = 0.0
    elif age_hours <= sla:
        overdue_frac = (age_hours / sla) * 0.5   # on-time: up to 50% credit
    else:
        # Past SLA: 50% base + scaled by how much past
        overdue_frac = min(1.0, 0.5 + ((age_hours - sla) / sla) * 0.5)
    overdue_pts = overdue_frac * W_OVERDUE
    if age_hours > sla:
        days_over = round((age_hours - sla) / 24, 1)
        reasons.append(f"{days_over}d past the {sla}h SLA deadline")
    elif age_hours > sla * 0.75:
        reasons.append("approaching SLA deadline")

    # ── Accessibility impact ──────────────────────────────────────────────────
    is_accessibility = bool(_ACCESS_RE.search(description))
    access_pts = W_ACCESSIBILITY if is_accessibility else 0.0
    if is_accessibility:
        reasons.append("affects accessible infrastructure")

    # ── Recurrence ────────────────────────────────────────────────────────────
    is_recurring = bool(_RECUR_RE.search(description))
    recur_pts = W_RECURRENCE if is_recurring else 0.0
    if is_recurring:
        reasons.append("recurring issue")

    # ── Population proximity ──────────────────────────────────────────────────
    prox_match = _PROX_RE.search(description)
    prox_pts = W_PROXIMITY if prox_match else 0.0
    if prox_match:
        facility = prox_match.group(0).lower()
        reasons.append(f"near {facility}")

    # ── Final score ────────────────────────────────────────────────────────────
    raw = safety_pts + comm_pts + overdue_pts + access_pts + recur_pts + prox_pts
    score = round(min(100.0, raw), 1)

    # ── Natural-language explanation ──────────────────────────────────────────
    if not reasons:
        reason_text = "Standard priority — no urgency, accessibility, or community signals detected."
    else:
        # Pick a tier label
        if score >= 75:
            tier = "Critical priority"
        elif score >= 50:
            tier = "High priority"
        elif score >= 30:
            tier = "Medium priority"
        else:
            tier = "Low priority"

        reason_text = f"{tier} because: {', '.join(reasons)}."

    return {
        "score": score,
        "reason": reason_text,
        "is_accessibility": is_accessibility,
        "is_recurring": is_recurring,
        # Component breakdown for transparency
        "breakdown": {
            "safety_pts": round(safety_pts, 1),
            "community_pts": round(comm_pts, 1),
            "overdue_pts": round(overdue_pts, 1),
            "accessibility_pts": access_pts,
            "recurrence_pts": recur_pts,
            "proximity_pts": prox_pts,
        },
    }

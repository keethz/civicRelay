#!/usr/bin/env python3
"""
seed_data.py — populate the CivicRelay database with realistic mock data.

Usage (from the backend/ directory):
    .venv/bin/python3.12 seed_data.py          # seed into civic_relay.db
    .venv/bin/python3.12 seed_data.py --reset  # wipe and re-seed

Creates:
  • 60 reports across all categories, statuses, urgencies, and the past 10 weeks
  • Work orders for every non-duplicate report
  • 2–8 supporters per report (random)
  • Community verifications on resolved reports
  • Audit log entries for triage, status changes, and disputes
  • Priority scores on every report
"""
import os, sys, random, math
from datetime import datetime, timedelta, timezone
from pathlib import Path

# ── Make imports work from either project root or backend/ ───────────────────
BACKEND = Path(__file__).parent
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DATABASE_URL", f"sqlite:///{BACKEND}/civic_relay.db")
os.environ.setdefault("UPLOAD_DIR", str(BACKEND / "uploads"))

from app.database import init_db, SessionLocal                     # noqa: E402
from app.models import (                                            # noqa: E402
    Report, WorkOrder, ReportSupporter, CommunityVerification,
    AuditLog, ReportStatus, AgencyUser,
)
from app.auth import hash_password                                  # noqa: E402
from app.priority import compute_priority                           # noqa: E402
from app import policy                                              # noqa: E402

# ── Reproducibility ──────────────────────────────────────────────────────────
random.seed(42)

# ── Reference data ───────────────────────────────────────────────────────────
NOW = datetime.now(timezone.utc)

AGENCY_FOR_CAT = {
    "waste":  "waste_disposal",
    "roads":  "public_works",
    "power":  "electric_utility",
    "safety": "police",
    "unsure": "dispatcher",
}

SLA_HOURS = {
    "waste_disposal":   72,
    "public_works":    120,
    "electric_utility":  24,
    "police":             4,
    "dispatcher":        48,
}

# (description, category, urgency, days_ago, final_status)
REPORTS = [
    # ── WASTE ────────────────────────────────────────────────────────────────
    ("Large pile of rubbish illegally dumped on Elm Street corner", "waste", "medium", 3, "in_progress"),
    ("Overflowing dumpster outside apartment block 12 — bin not emptied for two weeks", "waste", "low", 8, "resolved"),
    ("Fly-tipping on the green: old mattresses and bin bags left for days", "waste", "medium", 12, "new"),
    ("Dead animal lying near kerb on Oak Ave, needs urgent collection", "waste", "high", 1, "accepted"),
    ("Recycling bin overflowing at the park entrance again, third time this month", "waste", "low", 20, "resolved"),
    ("Household rubbish dumped on the verge outside number 44", "waste", "low", 5, "new"),
    ("Broken glass and food waste piled up near the school gate", "waste", "medium", 2, "in_progress"),
    ("Large pile of construction debris blocking the pavement on Bridge Road", "waste", "medium", 15, "resolved"),
    ("Litter and food packaging all around the bus stop on High Street", "waste", "low", 7, "new"),
    ("Someone dumped old car tyres in the alley behind the shops", "waste", "low", 30, "resolved"),
    ("Rubbish left on the footpath blocking wheelchair access — reported before", "waste", "medium", 4, "in_progress"),
    ("Commercial waste left on residential street every week repeatedly", "waste", "medium", 60, "disputed"),

    # ── ROADS ────────────────────────────────────────────────────────────────
    ("Deep pothole on Main Street near the bus stop, causing tyre damage", "roads", "high", 6, "in_progress"),
    ("Broken sidewalk outside the library — trip hazard for elderly pedestrians", "roads", "medium", 10, "resolved"),
    ("Street lamp out on Oak Avenue for three nights — safety concern at night", "roads", "medium", 4, "accepted"),
    ("Large crack across the road surface on Bridge Street, widening each day", "roads", "high", 9, "in_progress"),
    ("Pavement completely broken outside the community centre near the ramp", "roads", "medium", 14, "resolved"),
    ("Speed bump damaged and sticking up — caused tyre blowout on school run", "roads", "high", 2, "new"),
    ("Road markings completely faded on the pedestrian crossing — dangerous", "roads", "medium", 21, "resolved"),
    ("Drain cover missing on Elm Road — serious trip hazard near school crossing", "roads", "high", 3, "in_progress"),
    ("Flooding on the road due to blocked drain, been like this for weeks", "roads", "medium", 18, "resolved"),
    ("Guardrail bent and broken on the bridge — unsafe for pedestrians", "roads", "high", 5, "accepted"),
    ("Broken kerb stone sticking up near the school crossing on Cedar Street", "roads", "medium", 11, "new"),
    ("Footpath completely flooded again — wheelchair users cannot pass", "roads", "high", 7, "disputed"),

    # ── POWER ────────────────────────────────────────────────────────────────
    ("Power lines down across the road after the storm — dangerous", "power", "emergency", 1, "resolved"),
    ("Electricity outage affecting the whole east side since 6 AM", "power", "high", 2, "in_progress"),
    ("Transformer sparking outside my house — burning smell", "power", "emergency", 0, "pending_review"),
    ("Street lamps not working on Maple Avenue since yesterday", "power", "medium", 3, "in_progress"),
    ("Power cut affecting the community hall and senior centre", "power", "high", 5, "resolved"),
    ("Overhead cables hanging very low after a lorry hit them on the bridge", "power", "high", 4, "accepted"),
    ("Electric substation door left open and unlocked on Station Road", "power", "medium", 8, "resolved"),
    ("Traffic lights out at the high street crossroads — causing near-misses", "power", "high", 1, "in_progress"),
    ("Electrical hum and burning smell near the junction box on Oak Street", "power", "medium", 6, "resolved"),
    ("Utility pole leaning dangerously after the storm — may fall on the path", "power", "high", 2, "in_progress"),
    ("Fallen electricity wire in the road near the hospital entrance", "power", "emergency", 1, "resolved"),
    ("Generator running outside apartment building 24/7 — noise and fumes", "power", "low", 25, "new"),

    # ── SAFETY ───────────────────────────────────────────────────────────────
    ("Suspicious package left unattended in the park near the playground", "safety", "high", 0, "pending_review"),
    ("Graffiti and vandalism on the war memorial — third time this month", "safety", "medium", 5, "resolved"),
    ("Someone selling drugs near the playground, seen it repeatedly", "safety", "high", 2, "in_progress"),
    ("Group of people breaking into cars on Pine Street at night", "safety", "high", 1, "in_progress"),
    ("Aggressive individual threatening passersby outside the pub on Market St", "safety", "high", 0, "pending_review"),
    ("Broken window in community centre — possible break-in overnight", "safety", "medium", 3, "accepted"),
    ("Bike theft in progress outside the supermarket — repeated incidents", "safety", "high", 1, "new"),
    ("Weapon found near the school entrance — looks like a knife", "safety", "emergency", 0, "pending_review"),
    ("Spray paint vandalism on the bus shelter again — this keeps happening", "safety", "medium", 7, "resolved"),
    ("Harassment at the bus stop, group blocking passengers from boarding", "safety", "medium", 4, "in_progress"),
    ("Unknown vehicle parked with engine running outside the school for 2 hours", "safety", "medium", 2, "new"),
    ("Broken street lighting creating dark spots near the senior centre at night", "safety", "medium", 9, "resolved"),

    # ── UNSURE ───────────────────────────────────────────────────────────────
    ("Not sure what this is — strange liquid coming from beneath the pavement", "unsure", "medium", 6, "in_progress"),
    ("Something happening outside the community hall, not sure who to call", "unsure", "low", 10, "new"),
    ("Unusual rumbling noise from underground near the park for two days", "unsure", "medium", 4, "accepted"),
    ("Leaking from the building wall onto the pavement — could be dangerous", "unsure", "medium", 8, "resolved"),
    ("Chemical smell near the industrial estate — not sure if hazard", "unsure", "high", 3, "in_progress"),
    ("Strange marks on the road near the school crossing — oil or chemicals?", "unsure", "low", 5, "new"),
]

# Inland neighbourhood anchors (Lower/Midtown Manhattan + Downtown Brooklyn) near the
# map centre in MapPage.tsx. Small jitter (~150 m) keeps every pin on land, not in the rivers.
LAND_ANCHORS = [
    (40.7505, -73.9934), (40.7484, -73.9857), (40.7440, -73.9990), (40.7420, -73.9890),
    (40.7400, -73.9800), (40.7359, -73.9911), (40.7336, -74.0027), (40.7308, -73.9973),
    (40.7265, -73.9840), (40.7209, -73.9880), (40.7195, -74.0020), (40.7178, -74.0080),
    (40.7158, -73.9970), (40.7128, -74.0060), (40.7075, -74.0100), (40.6928, -73.9903),
    (40.6890, -73.9820), (40.7110, -73.9590), (40.7145, -73.9530),
]


def _coord():
    base_lat, base_lng = random.choice(LAND_ANCHORS)
    lat = base_lat + random.uniform(-0.0015, 0.0015)
    lng = base_lng + random.uniform(-0.0015, 0.0015)
    return round(lat, 6), round(lng, 6)


# ── Status resolution time helpers ───────────────────────────────────────────
def _resolved_at(created: datetime, days_ago: int) -> datetime | None:
    # Resolved between 1 and SLA window after creation
    return created + timedelta(hours=random.randint(2, min(72, days_ago * 24 // 2 + 4)))


def _seed(db):
    # ── Reports + work orders + supporters + audit ────────────────────────────
    all_reports: list[Report] = []
    tokens = [f"user_{i:04d}" for i in range(200)]

    for idx, (desc, cat, urgency, days_ago, status) in enumerate(REPORTS):
        created = NOW - timedelta(days=days_ago, hours=random.randint(0, 20), minutes=random.randint(0, 59))
        lat, lng = _coord()
        agency = AGENCY_FOR_CAT[cat]

        # Policy rule extracted from the city service standards (Docling)
        rule = policy.match(desc, cat)

        # Compute priority
        age_hours = days_ago * 24 + random.randint(0, 12)
        p = compute_priority(
            description=desc,
            category=cat,
            urgency=urgency,
            agency=agency,
            supporter_count=random.randint(1, 25),
            age_hours=age_hours,
            duplicate_count=0,
            sla_hours=rule["response_hours"] if rule else None,
        )

        supporter_count = random.randint(1, 25)

        r = Report(
            description=desc,
            latitude=lat,
            longitude=lng,
            category=cat,
            agency=agency,
            status=status,
            urgency=urgency,
            ai_reason=(f"Matches §{rule['section']} ({rule['issue']}) of the city service standards."
                       if rule else f"Keyword-based routing to {cat}."),
            policy_ref=policy.citation(rule) if rule else None,
            policy_sla_hours=rule["response_hours"] if rule else None,
            ai_confidence=round(random.uniform(0.65, 0.98), 2),
            is_emergency=(urgency == "emergency"),
            held_for_review=(status == "pending_review"),
            supporter_count=supporter_count,
            priority_score=p["score"],
            priority_reason=p["reason"],
            is_accessibility=p["is_accessibility"],
            is_recurring=p["is_recurring"],
        )
        # Manually set timestamps
        r.created_at = created
        if status in ("resolved", "in_progress", "accepted", "disputed"):
            r.updated_at = created + timedelta(hours=random.randint(1, min(96, days_ago * 24)))
        db.add(r)
        db.flush()   # get r.id

        all_reports.append(r)

        # ── Work order ────────────────────────────────────────────────────────
        wo_created = created + timedelta(hours=random.uniform(0.5, 6))
        wo_status = status if status not in ("pending_review", "new") else "new"
        wo = WorkOrder(
            report_id=r.id,
            agency=agency,
            status=wo_status,
            notes=f"Triaged automatically. Priority score: {p['score']:.0f}/100.",
        )
        wo.created_at = wo_created
        if wo_status in ("resolved",):
            wo.updated_at = wo_created + timedelta(hours=random.randint(4, 48))
        db.add(wo)

        # ── Supporters ────────────────────────────────────────────────────────
        supporter_tokens = random.sample(tokens, min(supporter_count, len(tokens)))
        for tok in supporter_tokens:
            db.add(ReportSupporter(report_id=r.id, supporter_token=tok))

        # ── Audit: triage ─────────────────────────────────────────────────────
        db.add(AuditLog(
            report_id=r.id,
            actor="ai",
            action="triage",
            before_value='{"status": "new"}',
            after_value=f'{{"category": "{cat}", "urgency": "{urgency}", "agency": "{agency}", "priority_score": {p["score"]}}}',
            detail=f"AI routed to {agency}. {p['reason']}",
        ))

        # ── Audit: status change ──────────────────────────────────────────────
        if status not in ("new", "pending_review"):
            db.add(AuditLog(
                report_id=r.id,
                actor=random.choice(["alice", "bob_dispatcher", "carol_works", "dave_waste"]),
                action="status_change",
                before_value='{"wo_status": "new"}',
                after_value=f'{{"wo_status": "{status}"}}',
                detail=f"Work order moved to {status}",
            ))

        # ── Community verifications for resolved reports ───────────────────────
        if status == "resolved":
            n_verifs = random.randint(2, 7)
            # Weight: mostly fixed, some partial
            weights = {"fixed": 0.6, "partially_fixed": 0.2, "still_problem": 0.1,
                       "wrong_location": 0.05, "unsafe_to_verify": 0.05}
            choices = list(weights.keys())
            probs = list(weights.values())
            verif_tokens = random.sample([t for t in tokens if t not in supporter_tokens[:5]], n_verifs)
            for vtok in verif_tokens:
                verdict = random.choices(choices, weights=probs)[0]
                db.add(CommunityVerification(
                    report_id=r.id,
                    verifier_token=vtok,
                    verdict=verdict,
                    comment=random.choice([None, None, None,
                        "Looks much better now", "Still some debris left",
                        "Fixed but left a mess", "Great job", "Road still rough"]),
                ))

        # ── Dispute audit for disputed reports ────────────────────────────────
        if status == "disputed":
            db.add(AuditLog(
                report_id=r.id,
                actor="reporter",
                action="dispute",
                before_value='{"status": "resolved"}',
                after_value='{"status": "disputed"}',
                detail="Reporter says the issue was not actually fixed.",
            ))

    db.commit()
    print(f"  ✓ Inserted {len(REPORTS)} reports with work orders, supporters, audit entries")

    # ── Summary ───────────────────────────────────────────────────────────────
    statuses = {}
    for r in all_reports:
        statuses[r.status] = statuses.get(r.status, 0) + 1
    for s, n in sorted(statuses.items()):
        print(f"      {s:20s} {n}")


# ── Demo agency accounts ──────────────────────────────────────────────────────
# Local demo logins only (shown as quick-pick buttons on the Agency Dashboard).
DEMO_PASSWORD = "civic-demo"
DEMO_USERS = [
    ("admin",        "admin",        None),
    ("dispatcher",   "dispatcher",   None),
    ("waste_staff",  "agency_staff", "waste_disposal"),
    ("works_staff",  "agency_staff", "public_works"),
    ("utility_staff","agency_staff", "electric_utility"),
    ("police_staff", "agency_staff", "police"),
]


def _ensure_demo_users(db):
    added = 0
    for username, role, agency in DEMO_USERS:
        if db.query(AgencyUser).filter(AgencyUser.username == username).first():
            continue
        db.add(AgencyUser(username=username, hashed_password=hash_password(DEMO_PASSWORD),
                          role=role, agency=agency))
        added += 1
    db.commit()
    print(f"  ✓ Demo agency users ready ({added} new) — password: {DEMO_PASSWORD}")


# ── Entry point ───────────────────────────────────────────────────────────────
def main():
    import argparse
    parser = argparse.ArgumentParser(description="Seed CivicRelay with mock data")
    parser.add_argument("--reset", action="store_true", help="Wipe existing reports before seeding")
    args = parser.parse_args()

    print("CivicRelay — seed script")
    print(f"Database: {os.environ['DATABASE_URL']}")

    init_db()
    db = SessionLocal()
    try:
        _ensure_demo_users(db)
        existing = db.query(Report).count()
        if existing > 0 and not args.reset:
            print(f"  ⚠ Database already has {existing} reports. Use --reset to wipe and re-seed.")
            return

        if args.reset:
            print("  Wiping existing data…")
            for model in [CommunityVerification, AuditLog, ReportSupporter, WorkOrder]:
                db.query(model).delete()
            db.query(Report).delete()
            db.commit()
            print("  ✓ Wiped")

        print("  Seeding…")
        _seed(db)
        print("\nDone. Start the server with:")
        print("  .venv/bin/uvicorn app.main:app --reload")
        print("Then open http://localhost:5173/impact")
    finally:
        db.close()


if __name__ == "__main__":
    main()

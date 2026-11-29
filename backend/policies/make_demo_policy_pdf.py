#!/usr/bin/env python3
"""
Generate the sample policy PDF that ingest_policies.py reads with Docling.

The document is FICTIONAL ("CivicRelay Demo City") and exists only to show
policy-grounded routing in the demo. Replace it with a real city's published
service-level standards to use CivicRelay for real.

Usage (from backend/):  .venv/bin/python policies/make_demo_policy_pdf.py
Needs: pip install reportlab
"""
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

OUT = Path(__file__).parent / "demo_city_service_standards.pdf"

# Section, issue type, responsible agency, response target (hours), keywords
RULES = [
    ("2.1", "Missed household waste collection", "Waste Disposal", 48, "bin, dumpster, overflowing, not collected, recycling"),
    ("2.2", "Illegal dumping and fly-tipping", "Waste Disposal", 72, "dumped, dumping, fly-tipping, mattress, tyres, debris, rubbish"),
    ("2.3", "Dead animal removal", "Waste Disposal", 24, "dead animal, carcass"),
    ("2.4", "Litter and hazardous sharps on public paths", "Waste Disposal", 24, "glass, litter, needles, sharps, food waste"),
    ("3.1", "Potholes and carriageway defects", "Public Works", 120, "pothole, crack, road surface, speed bump, tyre damage"),
    ("3.2", "Sidewalk, kerb and accessibility hazards", "Public Works", 48, "sidewalk, pavement, kerb, curb, ramp, wheelchair, trip hazard"),
    ("3.3", "Drainage, flooding and missing drain covers", "Public Works", 24, "drain, flooding, flooded, drain cover, manhole"),
    ("3.4", "Road markings, signs and guardrails", "Public Works", 168, "markings, crossing, sign, guardrail, barrier"),
    ("4.1", "Downed or low-hanging power lines", "Electric Utility", 2, "power line, cable, wire, downed, hanging, fallen"),
    ("4.2", "Area power outages", "Electric Utility", 8, "outage, power cut, electricity, no power"),
    ("4.3", "Street lights and traffic signals", "Electric Utility", 24, "street lamp, street light, traffic lights, signal, lamp"),
    ("4.4", "Damaged substations, transformers and poles", "Electric Utility", 4, "transformer, substation, sparking, junction box, pole"),
    ("5.1", "Suspicious items and weapons in public places", "Police", 1, "suspicious package, weapon, knife, unattended"),
    ("5.2", "Theft, vandalism and graffiti", "Police", 24, "theft, breaking into, vandalism, graffiti, spray paint, break-in"),
    ("5.3", "Harassment, intimidation and anti-social behaviour", "Police", 4, "harassment, threatening, aggressive, drugs, intimidation"),
    ("6.1", "Unclassified or multi-agency reports", "Dispatcher", 48, "not sure, unknown, strange, smell, leak, noise"),
]

SECTION_TEXT = {
    "2": ("Waste and Sanitation",
          "The Waste Disposal agency is responsible for household and commercial waste on public land. "
          "Reports that block a footpath or create a health hazard are prioritised within the stated target."),
    "3": ("Roads, Sidewalks and Drainage",
          "Public Works maintains carriageways, footways, kerbs and drainage. Defects affecting wheelchair "
          "users, ramps or school crossings are treated as accessibility hazards and must meet the shorter target."),
    "4": ("Electricity and Street Lighting",
          "The Electric Utility responds to supply faults and damaged equipment. Any downed line is treated as "
          "danger to life: residents are told to call 911 and keep clear before a report is filed."),
    "5": ("Community Safety (Non-Emergency)",
          "Non-emergency safety reports are reviewed by a human dispatcher before any public map pin or "
          "neighbour alert. Reports must not identify or accuse individuals."),
    "6": ("Dispatcher Review",
          "When the responsible agency is unclear, or the AI routing confidence is below 70%, the report is "
          "assigned to a human dispatcher, who must route it within the stated target."),
}


def build():
    styles = getSampleStyleSheet()
    doc = SimpleDocTemplate(str(OUT), pagesize=letter, leftMargin=0.7 * inch, rightMargin=0.7 * inch,
                            title="CivicRelay Demo City - Municipal Service Standards")
    story = [
        Paragraph("CivicRelay Demo City", styles["Title"]),
        Paragraph("Municipal Service Standards for Resident Reports", styles["Heading2"]),
        Paragraph("<i>Fictional sample document for demonstration purposes only. "
                  "Not the policy of any real city or agency.</i>", styles["Normal"]),
        Spacer(1, 10),
        Paragraph("1. Purpose", styles["Heading2"]),
        Paragraph("This document sets the responsible agency and the response target for each type of "
                  "resident report. The response target is measured from the time the report is received "
                  "until the work order is resolved.", styles["Normal"]),
    ]
    for key, (title, text) in SECTION_TEXT.items():
        story += [Spacer(1, 8), Paragraph(f"{key}. {title}", styles["Heading2"]), Paragraph(text, styles["Normal"])]

    story += [Spacer(1, 12), Paragraph("Appendix A. Response Targets", styles["Heading2"])]
    data = [["Section", "Issue type", "Responsible agency", "Target (hours)", "Keywords"]]
    data += [[s, i, a, str(h), Paragraph(k, styles["BodyText"])] for s, i, a, h, k in RULES]
    table = Table(data, colWidths=[0.55 * inch, 2.75 * inch, 1.45 * inch, 0.75 * inch, 1.6 * inch], repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f2937")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    story.append(table)
    doc.build(story)
    print(f"Wrote {OUT}")


if __name__ == "__main__":
    build()

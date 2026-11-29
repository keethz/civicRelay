#!/usr/bin/env python3
"""
ingest_policies.py — turn city policy documents into CivicRelay routing rules with Docling.

Docling converts each document (PDF, DOCX, HTML, Markdown) in backend/policies/
into structured data. From it we take:
  • the response-target table  → one rule per row (section, issue, agency, hours, keywords)
  • the numbered sections       → the policy text quoted alongside each rule

Output: backend/policies/policy_index.json, which the API loads at startup
(app/policy.py). The server itself does not need Docling installed.

Usage (from backend/):
    .venv/bin/python policies/ingest_policies.py
Needs: pip install docling
"""
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from docling.document_converter import DocumentConverter

HERE = Path(__file__).parent
OUT = HERE / "policy_index.json"
SOURCES = sorted(p for p in HERE.iterdir() if p.suffix.lower() in {".pdf", ".docx", ".html", ".md"})

# Agency names as written in policy documents → CivicRelay agency keys
AGENCY_KEYS = {
    "waste": "waste_disposal",
    "public works": "public_works",
    "electric": "electric_utility",
    "utility": "electric_utility",
    "police": "police",
    "dispatcher": "dispatcher",
}
AGENCY_CATEGORY = {
    "waste_disposal": "waste", "public_works": "roads", "electric_utility": "power",
    "police": "safety", "dispatcher": "unsure",
}


def _agency_key(name: str) -> str | None:
    low = name.lower()
    return next((key for word, key in AGENCY_KEYS.items() if word in low), None)


def _col(columns: list[str], *words: str) -> str | None:
    return next((c for c in columns if any(w in c.lower() for w in words)), None)


def _sections(markdown: str) -> dict[str, str]:
    """Map top-level section number ('2') → its heading and paragraph text."""
    out: dict[str, str] = {}
    for m in re.finditer(r"^#+\s*(\d+)\.\s*(.+?)\n+(.*?)(?=^#|\Z)", markdown, re.M | re.S):
        body = " ".join(m.group(3).split())
        out[m.group(1)] = f"{m.group(2).strip()}: {body}"
    return out


def ingest(path: Path, converter: DocumentConverter) -> list[dict]:
    doc = converter.convert(path).document
    sections = _sections(doc.export_to_markdown())
    rules: list[dict] = []
    for table in doc.tables:
        df = table.export_to_dataframe(doc=doc)
        cols = [str(c) for c in df.columns]
        c_sec, c_issue = _col(cols, "section"), _col(cols, "issue")
        c_agency, c_hours = _col(cols, "agency"), _col(cols, "hour", "target")
        c_kw = _col(cols, "keyword")
        if not (c_sec and c_issue and c_agency and c_hours):
            continue  # not a response-target table
        for _, row in df.iterrows():
            agency = _agency_key(str(row[c_agency]))
            hours = re.search(r"\d+", str(row[c_hours]))
            if not agency or not hours:
                continue
            section = str(row[c_sec]).strip()
            rules.append({
                "section": section,
                "issue": " ".join(str(row[c_issue]).split()),
                "agency": agency,
                "category": AGENCY_CATEGORY[agency],
                "response_hours": int(hours.group()),
                "keywords": [k.strip().lower() for k in str(row[c_kw] if c_kw else "").split(",") if k.strip()],
                "policy_text": sections.get(section.split(".")[0], ""),
                "source": path.name,
            })
    return rules


def main():
    if not SOURCES:
        raise SystemExit(f"No policy documents found in {HERE}")
    converter = DocumentConverter()
    rules: list[dict] = []
    for src in SOURCES:
        found = ingest(src, converter)
        print(f"  {src.name}: {len(found)} rules")
        rules += found

    # Agency default target = slowest rule for that agency (used for SLA dashboards)
    agency_sla: dict[str, int] = {}
    for r in rules:
        agency_sla[r["agency"]] = max(agency_sla.get(r["agency"], 0), r["response_hours"])

    OUT.write_text(json.dumps({
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "generated_by": "Docling",
        "sources": [s.name for s in SOURCES],
        "agency_sla_hours": agency_sla,
        "rules": rules,
    }, indent=2))
    print(f"Wrote {OUT} ({len(rules)} rules)")


if __name__ == "__main__":
    main()

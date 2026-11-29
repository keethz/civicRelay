"""
Policy-grounded routing rules.

Rules are extracted from city policy documents by Docling
(policies/ingest_policies.py → policies/policy_index.json) and loaded here.
Each rule ties an issue type to an agency, a response target in hours and the
policy section it comes from, so every routed report can cite its source.
"""
import json
import logging
import re
from functools import lru_cache
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

INDEX_PATH = Path(__file__).resolve().parent.parent / "policies" / "policy_index.json"

# Used only when no policy index exists.
FALLBACK_SLA_HOURS: dict[str, int] = {
    "waste_disposal": 72, "public_works": 120, "electric_utility": 24, "police": 4, "dispatcher": 48,
}
DEFAULT_SLA = 72


@lru_cache(maxsize=1)
def _index() -> dict:
    try:
        return json.loads(INDEX_PATH.read_text())
    except FileNotFoundError:
        logger.warning("No policy index at %s; using built-in SLA targets", INDEX_PATH)
        return {"rules": [], "agency_sla_hours": {}}


def rules() -> list[dict]:
    return _index().get("rules", [])


def agency_sla_hours() -> dict[str, int]:
    return {**FALLBACK_SLA_HOURS, **_index().get("agency_sla_hours", {})}


def sla_for(agency: Optional[str], policy_sla_hours: Optional[int] = None) -> int:
    """Report-specific target if a policy rule matched, else the agency default."""
    if policy_sla_hours:
        return int(policy_sla_hours)
    return agency_sla_hours().get(agency or "dispatcher", DEFAULT_SLA)


def _score(rule: dict, text: str) -> int:
    score = 0
    for kw in rule.get("keywords", []):
        if re.search(r"\b" + re.escape(kw) + r"\w*", text):
            score += 2 if " " in kw else 1   # multi-word phrases are stronger evidence
    return score


def match(description: str, category: Optional[str] = None) -> Optional[dict]:
    """
    Best-matching rule for a report. When the report already has a category,
    only that category's rules are considered, so the cited policy always
    belongs to the agency the report was routed to.
    """
    text = description.lower()
    pool = rules()
    if category and str(category) != "unsure":
        pool = [r for r in pool if r.get("category") == str(category)] or pool
    best, best_score = None, 0
    for rule in pool:
        s = _score(rule, text)
        if s > best_score:
            best, best_score = rule, s
    return best


def candidates(description: str, limit: int = 4) -> list[dict]:
    """Top rules to show the model as grounding context."""
    text = description.lower()
    scored = sorted(((_score(r, text), r) for r in rules()), key=lambda x: -x[0])
    return [r for s, r in scored[:limit] if s > 0]


def citation(rule: dict) -> str:
    return (f"§{rule['section']} {rule['issue']} — respond within {rule['response_hours']} h "
            f"({rule['source']})")

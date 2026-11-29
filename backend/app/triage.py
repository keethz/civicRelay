"""
Triage service: sends photo + description to an AI model (IBM Granite via
watsonx or a local Ollama endpoint) and returns structured routing data.

Falls back to keyword-based routing when the model is unavailable so the
app always works in a demo/offline environment.
"""
import os
import re
import json
import base64
import logging
from typing import Optional

import requests

from app.schemas import TriageResult
from app.models import Agency, Category, CATEGORY_AGENCY_MAP

logger = logging.getLogger(__name__)

# ── Watsonx / Granite config ─────────────────────────────────────────────────
WATSONX_URL = os.getenv("WATSONX_URL", "")
WATSONX_API_KEY = os.getenv("WATSONX_API_KEY", "")
WATSONX_PROJECT_ID = os.getenv("WATSONX_PROJECT_ID", "")
GRANITE_MODEL = os.getenv("GRANITE_MODEL", "ibm/granite-3-2-8b-instruct")

# Ollama (local) fallback
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "granite3.2")

# Confidence threshold below which the report goes to a human dispatcher
CONFIDENCE_THRESHOLD = float(os.getenv("TRIAGE_CONFIDENCE_THRESHOLD", "0.7"))

# ── Emergency keywords ───────────────────────────────────────────────────────
EMERGENCY_KEYWORDS = [
    r"\bfire\b", r"\bflames?\b", r"\bburning\b",
    r"\bpower.?line.?(down|fallen|downed)\b", r"\bdowned.?line\b",
    r"\bgas.?leak\b", r"\bexplosion\b",
    r"\bgunshots?\b", r"\bshooting\b", r"\bshots? fired\b",
    r"\bassault\b", r"\battack(ing)?\b",
    r"\baccident\b.*\binjur", r"\bblood(ing)?\b",
    r"\bpeople running\b", r"\brun(ning)? away\b",
    r"\bemergency\b",
    r"\b911\b",
]

# Keyword-to-category routing as a secondary signal (order matters: first match wins)
KEYWORD_CATEGORY: list[tuple[str, Category]] = [
    # Power/utility — check before roads because "lines" and "road" are ambiguous
    (r"\bpower.?lines?\b|\blines? (down|fallen|across)\b|\boutage\b|\belectr\w+\b|\btransformer\b|\bgenerator\b", Category.power),
    # Safety — explicit crime/danger words
    (r"\bsafe(ty)?\b|\btheft\b|\bvandal\w*\b|\bgraffiti\b|\bweapon\b|\bdrug\w*\b"
     r"|\bsuspicious\b|\bgunshot\b|\bshooting\b|\bassault\b|\bstab\b|\brobbery\b", Category.safety),
    # Waste
    (r"\btrash\b|\bgarbage\b|\bwaste\b|\bdump(ing)?\b|\blitter\b|\brubbish\b", Category.waste),
    # Roads / infrastructure
    (r"\bpothole\b|\bsidewalk\b|\broad\b|\bstreet\b|\bpavement\b|\bcurb\b|\bbuilding\b"
     r"|\bsign\b|\blight\b|\bstreetlight\b", Category.roads),
    # Power fallback (wire, line)
    (r"\bwire\b|\bpower\b|\bline\b", Category.power),
]


def _keyword_emergency(text: str) -> bool:
    lower = text.lower()
    for pattern in EMERGENCY_KEYWORDS:
        if re.search(pattern, lower):
            return True
    return False


def _keyword_category(text: str) -> Optional[Category]:
    lower = text.lower()
    for pattern, cat in KEYWORD_CATEGORY:
        if re.search(pattern, lower):
            return cat
    return None


# ── Per-category confidence priors ───────────────────────────────────────────
# Empirically calibrated on the eval set: how reliable keywords are per category.
# Keyword matches that land exactly in one clear category score higher;
# safety is kept below the 0.7 threshold to force human review by default.
_CATEGORY_PRIOR: dict[str, float] = {
    Category.waste:  0.72,
    Category.roads:  0.72,
    Category.power:  0.72,
    Category.safety: 0.65,  # intentionally below threshold → human review
    Category.unsure: 0.30,
}


# ── Fallback rule-based triage ────────────────────────────────────────────────
def _rule_based_triage(description: str) -> TriageResult:
    is_emergency = _keyword_emergency(description)
    if is_emergency:
        category = Category.safety
        urgency = "emergency"
        reason = "Emergency keywords detected."
        confidence = 0.9
    else:
        category = _keyword_category(description) or Category.unsure
        urgency = "medium" if category != Category.unsure else "low"
        reason = f"Keyword-based routing to {category.value}."
        confidence = _CATEGORY_PRIOR.get(category, 0.5)

    if confidence < CONFIDENCE_THRESHOLD:
        routed_to = Agency.dispatcher
    else:
        routed_to = CATEGORY_AGENCY_MAP.get(category, Agency.dispatcher)

    return TriageResult(
        category=category,
        urgency=urgency,
        reason=reason,
        confidence=confidence,
        is_emergency=is_emergency,
        routed_to=routed_to,
    )


# ── Watsonx call ──────────────────────────────────────────────────────────────
def _get_watsonx_token() -> Optional[str]:
    if not WATSONX_API_KEY:
        return None
    try:
        resp = requests.post(
            "https://iam.cloud.ibm.com/identity/token",
            data={"grant_type": "urn:ibm:params:oauth:grant-type:apikey", "apikey": WATSONX_API_KEY},
            timeout=10,
        )
        resp.raise_for_status()
        return resp.json().get("access_token")
    except Exception as e:
        logger.warning("Could not obtain watsonx IAM token: %s", e)
        return None


def _watsonx_triage(description: str, photo_b64: Optional[str]) -> Optional[dict]:
    token = _get_watsonx_token()
    if not token or not WATSONX_PROJECT_ID:
        return None

    prompt = _build_prompt(description)
    messages = [{"role": "user", "content": [{"type": "text", "text": prompt}]}]
    if photo_b64:
        messages[0]["content"].append(
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{photo_b64}"}}
        )

    payload = {
        "model_id": GRANITE_MODEL,
        "project_id": WATSONX_PROJECT_ID,
        "messages": messages,
        "parameters": {"max_new_tokens": 300, "temperature": 0.1},
    }
    try:
        resp = requests.post(
            f"{WATSONX_URL}/ml/v1/text/chat?version=2024-05-31",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json=payload,
            timeout=30,
        )
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]
        return _parse_model_output(content)
    except Exception as e:
        logger.warning("Watsonx triage failed: %s", e)
        return None


# ── Ollama call ───────────────────────────────────────────────────────────────
def _ollama_triage(description: str, photo_b64: Optional[str]) -> Optional[dict]:
    prompt = _build_prompt(description)
    payload: dict = {"model": OLLAMA_MODEL, "prompt": prompt, "stream": False}
    if photo_b64:
        payload["images"] = [photo_b64]
    try:
        resp = requests.post(f"{OLLAMA_URL}/api/generate", json=payload, timeout=30)
        resp.raise_for_status()
        content = resp.json().get("response", "")
        return _parse_model_output(content)
    except Exception as e:
        logger.debug("Ollama triage unavailable: %s", e)
        return None


# ── Shared prompt + parser ────────────────────────────────────────────────────
def _build_prompt(description: str) -> str:
    categories = ", ".join(c.value for c in Category)
    return f"""You are a civic issue triage assistant. Classify the following report.

Description: "{description}"

Respond with ONLY valid JSON in this exact format:
{{
  "category": "<one of: {categories}>",
  "urgency": "<one of: low, medium, high, emergency>",
  "reason": "<one sentence explaining the classification>",
  "confidence": <0.0 to 1.0>
}}

Do not include any other text."""


def _parse_model_output(text: str) -> Optional[dict]:
    # Try to find a JSON block in the response
    match = re.search(r'\{[^{}]+\}', text, re.DOTALL)
    if not match:
        return None
    try:
        data = json.loads(match.group())
        required = {"category", "urgency", "reason", "confidence"}
        if not required.issubset(data.keys()):
            return None
        # Validate values
        if data["category"] not in [c.value for c in Category]:
            data["category"] = Category.unsure.value
        if data["urgency"] not in ("low", "medium", "high", "emergency"):
            data["urgency"] = "medium"
        data["confidence"] = max(0.0, min(1.0, float(data["confidence"])))
        return data
    except Exception:
        return None


# ── Public entry point ────────────────────────────────────────────────────────
def run_triage(description: str, photo_path: Optional[str] = None) -> TriageResult:
    """
    Runs triage on a report. Attempts watsonx → Ollama → rule-based fallback.
    """
    # Always check keywords first for emergency override
    kw_emergency = _keyword_emergency(description)

    # Encode photo if available
    photo_b64: Optional[str] = None
    if photo_path and os.path.exists(photo_path):
        try:
            with open(photo_path, "rb") as f:
                photo_b64 = base64.b64encode(f.read()).decode()
        except Exception:
            pass

    # Try AI
    model_result = _watsonx_triage(description, photo_b64) or _ollama_triage(description, photo_b64)

    if model_result:
        category_val = model_result["category"]
        confidence = model_result["confidence"]
        urgency = model_result["urgency"]
        reason = model_result["reason"]
        # Safety override
        is_emergency = kw_emergency or urgency == "emergency"
        if is_emergency:
            urgency = "emergency"
            confidence = max(confidence, 0.9)

        category = Category(category_val)
        if confidence < CONFIDENCE_THRESHOLD:
            routed_to = Agency.dispatcher
        else:
            routed_to = CATEGORY_AGENCY_MAP.get(category, Agency.dispatcher)

        return TriageResult(
            category=category,
            urgency=urgency,
            reason=reason,
            confidence=confidence,
            is_emergency=is_emergency,
            routed_to=routed_to,
        )

    # Fallback
    result = _rule_based_triage(description)
    if kw_emergency:
        result.is_emergency = True
        result.urgency = "emergency"
    return result

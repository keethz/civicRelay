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
import time
from typing import Optional

import requests

from app.schemas import TriageResult
from app.models import Agency, Category, CATEGORY_AGENCY_MAP
from app import policy

logger = logging.getLogger(__name__)

# ── Watsonx / Granite config ─────────────────────────────────────────────────
WATSONX_URL = os.getenv("WATSONX_URL", "https://us-south.ml.cloud.ibm.com").rstrip("/")
WATSONX_API_KEY = os.getenv("WATSONX_API_KEY", "")
WATSONX_PROJECT_ID = os.getenv("WATSONX_PROJECT_ID", "")
WATSONX_API_VERSION = os.getenv("WATSONX_API_VERSION", "2024-10-08")
# Text-only model, and an image-capable model used whenever a photo is attached.
GRANITE_MODEL = os.getenv("GRANITE_MODEL", "ibm/granite-3-3-8b-instruct")
GRANITE_VISION_MODEL = os.getenv("GRANITE_VISION_MODEL", "ibm/granite-vision-3-2-2b")
# Granite Guardian screens public report text for harmful/abusive content.
GUARDIAN_ENABLED = os.getenv("GRANITE_GUARDIAN_ENABLED", "true").lower() == "true"
GUARDIAN_THRESHOLD = float(os.getenv("GRANITE_GUARDIAN_THRESHOLD", "0.6"))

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
_token_cache: dict = {"token": None, "expires": 0.0}


def watsonx_configured() -> bool:
    return bool(WATSONX_API_KEY and WATSONX_PROJECT_ID)


def _get_watsonx_token() -> Optional[str]:
    """IBM Cloud IAM token, cached until shortly before it expires (~60 min)."""
    if not WATSONX_API_KEY:
        return None
    if _token_cache["token"] and time.time() < _token_cache["expires"]:
        return _token_cache["token"]
    try:
        resp = requests.post(
            "https://iam.cloud.ibm.com/identity/token",
            data={"grant_type": "urn:ibm:params:oauth:grant-type:apikey", "apikey": WATSONX_API_KEY},
            timeout=10,
        )
        resp.raise_for_status()
        body = resp.json()
        _token_cache["token"] = body.get("access_token")
        _token_cache["expires"] = time.time() + int(body.get("expires_in", 3600)) - 300
        return _token_cache["token"]
    except Exception as e:
        logger.warning("Could not obtain watsonx IAM token: %s", e)
        return None


def _image_mime(b64: str) -> str:
    head = base64.b64decode(b64[:16] + "==")[:4] if b64 else b""
    if head.startswith(b"\x89PNG"):
        return "image/png"
    if head.startswith(b"RIFF"):
        return "image/webp"
    return "image/jpeg"


def watsonx_chat(prompt: str, images_b64: Optional[list[str]] = None, max_tokens: int = 300) -> Optional[str]:
    """
    Send one user turn (text + optional images) to the watsonx.ai chat API.
    Uses GRANITE_VISION_MODEL when images are attached, GRANITE_MODEL otherwise.
    Returns the assistant text, or None if watsonx is not configured or the call fails.
    """
    if not watsonx_configured():
        return None
    token = _get_watsonx_token()
    if not token:
        return None

    content: list[dict] = [{"type": "text", "text": prompt}]
    for b64 in images_b64 or []:
        content.append({"type": "image_url", "image_url": {"url": f"data:{_image_mime(b64)};base64,{b64}"}})
    model = GRANITE_VISION_MODEL if images_b64 else GRANITE_MODEL
    payload = {
        "model_id": model,
        "project_id": WATSONX_PROJECT_ID,
        "messages": [{"role": "user", "content": content}],
        "max_tokens": max_tokens,
        "temperature": 0.1,
    }
    try:
        resp = requests.post(
            f"{WATSONX_URL}/ml/v1/text/chat?version={WATSONX_API_VERSION}",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json=payload,
            timeout=45,
        )
        if not resp.ok:
            logger.warning("watsonx %s returned %s: %s", model, resp.status_code, resp.text[:300])
            return None
        return resp.json()["choices"][0]["message"]["content"]
    except Exception as e:
        logger.warning("watsonx call to %s failed: %s", model, e)
        return None


def _watsonx_triage(description: str, photo_b64: Optional[str]) -> Optional[dict]:
    text = watsonx_chat(_build_prompt(description), [photo_b64] if photo_b64 else None)
    if text is None and photo_b64:
        # Vision model unavailable in this project/region: classify from text alone.
        text = watsonx_chat(_build_prompt(description))
    return _parse_model_output(text) if text else None


# ── Granite Guardian screening ────────────────────────────────────────────────
def guardian_screen(text: str) -> Optional[str]:
    """
    Run the report text through Granite Guardian (watsonx.ai text detection API).
    Returns a short reason if the text is flagged (harm, abuse, PII, etc.), else None.
    Fails open (returns None) when watsonx is not configured or the call fails,
    because keyword-based emergency/safety holds still apply.
    """
    if not (GUARDIAN_ENABLED and watsonx_configured()):
        return None
    token = _get_watsonx_token()
    if not token:
        return None
    payload = {
        "input": text,
        "project_id": WATSONX_PROJECT_ID,
        "detectors": {
            "granite_guardian": {"threshold": GUARDIAN_THRESHOLD},
            "pii": {},
        },
    }
    try:
        resp = requests.post(
            f"{WATSONX_URL}/ml/v1/text/detection?version={WATSONX_API_VERSION}",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json=payload,
            timeout=20,
        )
        if not resp.ok:
            logger.warning("Granite Guardian returned %s: %s", resp.status_code, resp.text[:300])
            return None
        hits = resp.json().get("detections", [])
        if not hits:
            return None
        kinds = sorted({h.get("detection") or h.get("detection_type") or "risk" for h in hits})
        return "Granite Guardian flagged: " + ", ".join(kinds)
    except Exception as e:
        logger.warning("Granite Guardian call failed: %s", e)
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
    grounding = ""
    rules = policy.candidates(description)
    if rules:
        lines = "\n".join(
            f"- §{r['section']} {r['issue']} → category {r['category']}, respond within {r['response_hours']} h"
            for r in rules
        )
        grounding = f"""
Relevant city policy rules (extracted from the city's service standards):
{lines}
Prefer the category of the rule that best fits the report, and mention its section number in the reason.
"""
    return f"""You are a civic issue triage assistant. Classify the following report.

Description: "{description}"
{grounding}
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
    Runs triage on a report. Attempts watsonx → Ollama → rule-based fallback,
    then attaches the matching city policy rule (section + response target).
    """
    result = _run_triage(description, photo_path)
    rule = policy.match(description, result.category)
    if rule:
        result.policy_ref = policy.citation(rule)
        result.policy_sla_hours = rule["response_hours"]
    return result


def _run_triage(description: str, photo_path: Optional[str] = None) -> TriageResult:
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

    # Try AI: watsonx → Ollama → keyword rules
    provider = "watsonx"
    model_result = _watsonx_triage(description, photo_b64)
    if not model_result:
        provider = "ollama"
        model_result = _ollama_triage(description, photo_b64)

    if model_result:
        category_val = model_result["category"]
        confidence = model_result["confidence"]
        urgency = model_result["urgency"]
        reason = model_result["reason"]
        logger.info("Triage via %s: %s (%.2f)", provider, category_val, confidence)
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

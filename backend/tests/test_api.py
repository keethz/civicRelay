"""
Backend tests for CivicRelay.
Run with: pytest tests/ -v
"""
import io
import os
import pytest
from fastapi.testclient import TestClient

# conftest.py has already set DATABASE_URL and UPLOAD_DIR before this import
from app.main import app  # noqa: E402

client = TestClient(app)


@pytest.fixture(autouse=True)
def setup_and_teardown():
    """Create and drop tables around each test (in-memory SQLite)."""
    from app.database import Base, engine, init_db
    init_db()
    yield
    Base.metadata.drop_all(bind=engine)


# ── Health ─────────────────────────────────────────────────────────────────────

def test_health():
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


# ── Create report ─────────────────────────────────────────────────────────────

def test_create_report_basic():
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (10, 10), color=(0, 0, 255)).save(buf, format="JPEG")
    buf.seek(0)
    resp = client.post(
        "/reports",
        data={"description": "Pothole on main street", "latitude": "40.7128", "longitude": "-74.0060"},
        files={"photo": ("test.jpg", buf, "image/jpeg")},
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["id"] == 1
    assert data["description"] == "Pothole on main street"
    assert data["latitude"] == 40.7128
    assert data["longitude"] == -74.0060
    assert data["status"] in ("new", "pending_review")


def test_create_report_with_photo():
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (100, 100), color=(255, 0, 0)).save(buf, format="JPEG")
    buf.seek(0)

    resp = client.post(
        "/reports",
        data={"description": "Broken streetlight", "latitude": "40.71", "longitude": "-74.00"},
        files={"photo": ("test.jpg", buf, "image/jpeg")},
    )
    assert resp.status_code == 201


def test_create_report_validation_fails():
    # Description too short — still needs a photo because photo is required
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (10, 10)).save(buf, format="JPEG")
    buf.seek(0)
    resp = client.post(
        "/reports",
        data={"description": "hi", "latitude": "40.7128", "longitude": "-74.0060"},
        files={"photo": ("test.jpg", buf, "image/jpeg")},
    )
    assert resp.status_code == 422


# ── List reports ──────────────────────────────────────────────────────────────

def test_list_reports_empty():
    resp = client.get("/reports")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 0
    assert data["items"] == []


def test_list_reports_after_create():
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (10, 10)).save(buf, format="JPEG")
    buf.seek(0)
    client.post(
        "/reports",
        data={"description": "Garbage pile on Oak Ave", "latitude": "40.71", "longitude": "-74.00"},
        files={"photo": ("test.jpg", buf, "image/jpeg")},
    )
    resp = client.get("/reports")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 1
    assert len(data["items"]) == 1


def test_get_report_not_found():
    resp = client.get("/reports/9999")
    assert resp.status_code == 404


# ── Emergency detection ───────────────────────────────────────────────────────

def test_emergency_report_held_for_review():
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (10, 10)).save(buf, format="JPEG")
    buf.seek(0)
    resp = client.post(
        "/reports",
        data={
            "description": "There is a downed power line and it is on fire!",
            "latitude": "40.71",
            "longitude": "-74.00",
        },
        files={"photo": ("test.jpg", buf, "image/jpeg")},
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["is_emergency"] is True
    assert data["held_for_review"] is True
    assert data["status"] == "pending_review"


# ── Triage endpoint ───────────────────────────────────────────────────────────

def test_triage_endpoint_waste():
    resp = client.post("/triage", data={"description": "Big pile of trash and garbage dumped here"})
    assert resp.status_code == 200
    result = resp.json()
    assert "category" in result
    assert "confidence" in result
    assert "routed_to" in result
    assert result["category"] in ("waste", "unsure")


def test_triage_endpoint_road():
    resp = client.post("/triage", data={"description": "Deep pothole in the road near my house"})
    assert resp.status_code == 200
    result = resp.json()
    assert result["category"] in ("roads", "unsure")


# ── Work orders ───────────────────────────────────────────────────────────────

def test_list_work_orders_empty():
    resp = client.get("/work-orders")
    assert resp.status_code == 200
    assert resp.json() == []


# ── Area alerts ───────────────────────────────────────────────────────────────

def test_subscribe_and_get_alerts():
    sub_resp = client.post(
        "/alerts/subscribe",
        json={"latitude": 40.7128, "longitude": -74.0060, "radius_meters": 500},
    )
    assert sub_resp.status_code == 201
    token = sub_resp.json()["subscriber_token"]

    alert_resp = client.get(f"/alerts/{token}")
    assert alert_resp.status_code == 200
    assert alert_resp.json() == []


def test_get_alerts_invalid_token():
    resp = client.get("/alerts/nonexistenttoken")
    assert resp.status_code == 404


# ── Duplicate detection ───────────────────────────────────────────────────────

def test_dedup_haversine():
    from app.dedup import _haversine
    assert _haversine(0, 0, 0, 0) == 0
    dist = _haversine(0, 0, 1, 0)
    assert 110_000 < dist < 112_000


def test_dedup_text_similarity():
    from app.dedup import _text_similarity
    assert _text_similarity("hello world", "hello world") == 1.0
    assert _text_similarity("hello", "world") < 0.5


# ── Image utils ───────────────────────────────────────────────────────────────

def test_strip_exif():
    from app.image_utils import strip_exif_and_save
    from PIL import Image
    import tempfile

    with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as f:
        src = f.name
    with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as f:
        dst = f.name

    try:
        Image.new("RGB", (50, 50), color=(128, 128, 128)).save(src, format="JPEG")
        strip_exif_and_save(src, dst)
        assert os.path.exists(dst)
        with Image.open(dst) as img:
            assert img.size == (50, 50)
    finally:
        for p in (src, dst):
            if os.path.exists(p):
                os.remove(p)

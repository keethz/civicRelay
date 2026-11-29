"""
conftest.py – sets DATABASE_URL and UPLOAD_DIR before any app import.
Uses an in-memory SQLite database so there are no file-permission issues.
"""
import os
import tempfile

# In-memory SQLite: no file, always writable, isolated per process
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["UPLOAD_DIR"] = os.path.join(tempfile.gettempdir(), "civic_test_uploads")
os.makedirs(os.environ["UPLOAD_DIR"], exist_ok=True)

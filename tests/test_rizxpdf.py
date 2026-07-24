import io
import time

from fastapi.testclient import TestClient
from reportlab.lib.pagesizes import letter
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
from PIL import Image, ImageDraw

from rizxpdf.app import create_app
from rizxpdf.config import get_settings


def make_pdf() -> bytes:
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=letter)
    pdf.drawString(72, 720, "Hello from RizXPDF. Visit https://example.com/rizxpdf")
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def make_scanned_pdf() -> bytes:
    image = Image.new("RGB", (1400, 500), "white")
    draw = ImageDraw.Draw(image)
    draw.text((80, 160), "RizXPDF OCR SAMPLE TEXT 2026", fill="black")
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=letter)
    pdf.drawImage(ImageReader(image), 50, 430, width=500, height=180)
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def test_key_lifecycle_and_auth(tmp_path, monkeypatch):
    monkeypatch.setenv("RIZXPDF_DATABASE_PATH", str(tmp_path / "keys.sqlite3"))
    monkeypatch.setenv("RIZXPDF_ADMIN_TOKEN", "admin-test")
    monkeypatch.setenv("RIZXPDF_KEY_STORE", "sqlite")
    get_settings.cache_clear()
    client = TestClient(create_app())

    missing = client.post("/v1/extract", json={"url": "https://example.com/file.pdf"})
    assert missing.status_code == 401

    created = client.post(
        "/admin/api-keys",
        headers={"X-Admin-Token": "admin-test"},
        json={"name": "test"},
    )
    assert created.status_code == 200
    api_key = created.json()["api_key"]
    assert api_key.startswith("rxpdf_")

    disabled = client.post("/admin/api-keys/1/disable", headers={"X-Admin-Token": "admin-test"})
    assert disabled.status_code == 200
    assert disabled.json()["enabled"] is False

    forbidden = client.post(
        "/v1/extract",
        headers={"X-API-Key": api_key},
        json={"url": "https://example.com/file.pdf"},
    )
    assert forbidden.status_code == 403


def test_dashboard_and_admin_config(tmp_path, monkeypatch):
    monkeypatch.setenv("RIZXPDF_DATABASE_PATH", str(tmp_path / "keys.sqlite3"))
    monkeypatch.setenv("RIZXPDF_ADMIN_TOKEN", "admin-test")
    monkeypatch.setenv("RIZXPDF_KEY_STORE", "sqlite")
    get_settings.cache_clear()
    client = TestClient(create_app())

    dashboard = client.get("/dashboard")
    assert dashboard.status_code == 200
    assert "Generate Secure API Key" in dashboard.text

    config = client.get("/admin/config", headers={"X-Admin-Token": "admin-test"})
    assert config.status_code == 200
    assert config.json()["auth_header"] == "X-API-Key"

    console_config = client.get("/console/config")
    assert console_config.status_code == 401

    created = client.post(
        "/admin/api-keys",
        headers={"X-Admin-Token": "admin-test"},
        json={"name": "console-test-key"},
    )
    assert created.status_code == 200
    assert created.json()["api_key"].startswith("rxpdf_")


def test_extract_pdf(monkeypatch, tmp_path):
    from rizxpdf import extractor

    monkeypatch.setenv("RIZXPDF_DATABASE_PATH", str(tmp_path / "keys.sqlite3"))
    monkeypatch.setenv("RIZXPDF_ADMIN_TOKEN", "admin-test")
    monkeypatch.setenv("RIZXPDF_KEY_STORE", "sqlite")
    monkeypatch.setenv("RIZXPDF_ENABLE_OCR", "false")
    get_settings.cache_clear()

    async def fake_download_pdf(url: str, max_bytes: int, timeout_seconds: int):
        return extractor.DownloadedPdf(make_pdf(), url, "application/pdf")

    monkeypatch.setattr("rizxpdf.app.download_pdf", fake_download_pdf)
    client = TestClient(create_app())
    created = client.post(
        "/admin/api-keys",
        headers={"X-Admin-Token": "admin-test"},
        json={"name": "extract-test"},
    )
    api_key = created.json()["api_key"]

    response = client.post(
        "/v1/extract",
        headers={"X-API-Key": api_key},
        json={"url": "https://example.com/file.pdf", "include_ocr": False},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is True
    assert payload["data"]["page_count"] == 1
    assert "Hello from RizXPDF" in payload["data"]["text"]
    assert "https://example.com/rizxpdf" in payload["data"]["urls"]


def test_extract_job_flow(monkeypatch, tmp_path):
    from rizxpdf import extractor

    monkeypatch.setenv("RIZXPDF_DATABASE_PATH", str(tmp_path / "keys.sqlite3"))
    monkeypatch.setenv("RIZXPDF_ADMIN_TOKEN", "admin-test")
    monkeypatch.setenv("RIZXPDF_KEY_STORE", "sqlite")
    monkeypatch.setenv("RIZXPDF_ENABLE_OCR", "false")
    get_settings.cache_clear()

    async def fake_download_pdf(url: str, max_bytes: int, timeout_seconds: int):
        return extractor.DownloadedPdf(make_pdf(), url, "application/pdf")

    monkeypatch.setattr("rizxpdf.app.download_pdf", fake_download_pdf)
    client = TestClient(create_app())
    api_key = client.post(
        "/admin/api-keys",
        headers={"X-Admin-Token": "admin-test"},
        json={"name": "job-test"},
    ).json()["api_key"]

    created = client.post(
        "/v1/extract-jobs",
        headers={"X-API-Key": api_key},
        json={"url": "https://example.com/file.pdf", "include_ocr": False},
    )
    assert created.status_code == 200
    job_id = created.json()["job_id"]

    final_payload = None
    for _ in range(50):
        polled = client.get(f"/v1/extract-jobs/{job_id}", headers={"X-API-Key": api_key})
        assert polled.status_code == 200
        final_payload = polled.json()
        if final_payload["status"] == "succeeded":
            break
        time.sleep(0.1)

    assert final_payload["status"] == "succeeded"
    assert "Hello from RizXPDF" in final_payload["data"]["text"]


def test_scanned_pdf_ocr_when_engine_available():
    from rizxpdf.extractor import _load_ocr_engine, extract_pdf

    if _load_ocr_engine() is None:
        return

    payload = extract_pdf(
        make_scanned_pdf(),
        "memory://scanned.pdf",
        include_images=True,
        include_ocr=True,
        include_page_text=True,
        ocr_enabled=True,
    )
    assert payload["ocr"]["enabled"] is True
    assert payload["ocr"]["attempted_pages"] == 1
    assert "RizXPDF" in payload["text"] or "OCR" in payload["text"]

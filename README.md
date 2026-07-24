# RizXPDF

RizXPDF is a private Python API service for authenticated PDF extraction. You send it a PDF URL, and it downloads the PDF, extracts embedded text, page text, image metadata, OCR text when an OCR engine is installed, URLs, metadata, and useful stats.

The current live setup stores API keys, service config, and usage events in Convex production:

```text
https://dynamic-yak-345.convex.cloud
```

## Features

- API key authentication using `X-API-Key`
- Portal login with registration, password reset token flow, and admin approval
- Admin token for creating, listing, enabling, and disabling keys
- Convex production storage with SQLite fallback
- SHA-256 hashed API keys
- Usage event logging for extraction calls
- Per-key throttling
- Concurrent job limit to protect the server
- PDF size limit and request timeout
- Hybrid extraction:
  - embedded text with PyMuPDF
  - fallback text with pypdf
  - images with hashes, dimensions, extensions, and byte sizes
  - OCR through RapidOCR if installed, then pytesseract if installed
  - URLs from PDF link annotations and page text

## Setup

```powershell
cd "C:\Users\Ai User\Documents\Codex\2026-07-23\trying-to-build-something-which-is\outputs\RizXPDF"
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` and change:

```text
RIZXPDF_ADMIN_TOKEN=change-this-admin-token
```

If you already have RapidOCR installed globally and want it inside this virtual environment too:

```powershell
pip install rapidocr-onnxruntime
```

## Run The API

```powershell
uvicorn rizxpdf.app:app --host 127.0.0.1 --port 8000 --reload
```

Open the internal console:

```text
http://127.0.0.1:8000/dashboard
```

The dashboard lets you:

- log in before accessing the production console
- register new portal users into the admin approval queue
- approve or reject portal users from the admin-only approvals tab
- create API keys
- read key status and last-used timestamps
- enable and disable keys
- set the active extraction key
- copy ready-to-run cURL commands
- test PDF extraction from a URL
- view the current database backend, throttling, timeout, max PDF size, concurrency, and OCR settings
- inspect recent usage events stored in Convex
- inspect the latest JSON response

The dashboard does not save admin tokens or API keys to browser storage.
Portal sessions are stored in Convex and sent through an HTTP-only cookie.

Health check:

```bash
curl http://127.0.0.1:8000/health
```

## Portal Admin

Set these environment variables before starting the app. The admin account is seeded into Convex on startup and stored with a password hash, not plaintext:

```text
RIZXPDF_PORTAL_ADMIN_EMAIL=admin@example.com
RIZXPDF_PORTAL_ADMIN_PASSWORD=replace-with-a-strong-password
RIZXPDF_PORTAL_SESSION_DAYS=7
RIZXPDF_PORTAL_COOKIE_SECURE=false
```

Use `RIZXPDF_PORTAL_COOKIE_SECURE=true` on Render or any HTTPS production host.

## GitHub vs Render

GitHub stores and versions the RizXPDF source code. It does not run the FastAPI server for public traffic.

Render runs the Python web service from the GitHub repo and gives it a public URL. For Render use:

```text
Build Command: pip install -r requirements.txt
Start Command: uvicorn rizxpdf.app:app --host 0.0.0.0 --port $PORT
Health Check Path: /health
```

## Create An API Key

Admin API:

```bash
curl -X POST "http://127.0.0.1:8000/admin/api-keys" \
  -H "X-Admin-Token: change-this-admin-token" \
  -H "Content-Type: application/json" \
  -d "{\"name\":\"internal-test-key\"}"
```

CLI:

```powershell
python -m rizxpdf.cli create-key internal-test-key
python -m rizxpdf.cli list-keys
python -m rizxpdf.cli disable-key 1
python -m rizxpdf.cli enable-key 1
```

The full API key is shown only once when it is created.

## Extract A PDF

```bash
curl -X POST "http://127.0.0.1:8000/v1/extract" \
  -H "X-API-Key: rxpdf_your_real_key_here" \
  -H "Content-Type: application/json" \
  -d "{\"url\":\"https://example.com/sample.pdf\",\"include_images\":true,\"include_ocr\":true,\"include_page_text\":true}"
```

Request JSON:

```json
{
  "url": "https://example.com/sample.pdf",
  "include_images": true,
  "include_ocr": true,
  "include_page_text": true
}
```

Example response shape:

```json
{
  "ok": true,
  "rate_limit_remaining": 19,
  "data": {
    "source_url": "https://example.com/sample.pdf",
    "file_sha256": "a4f7...",
    "page_count": 2,
    "image_count": 1,
    "urls": ["https://rizx.example/docs"],
    "text": "Combined extracted text from the PDF...",
    "pages": [
      {
        "page": 1,
        "text": "Page text...",
        "fallback_text": null,
        "ocr_text": "Text detected inside images...",
        "urls": ["https://rizx.example/docs"],
        "images": [
          {
            "index": 1,
            "xref": 12,
            "extension": "png",
            "width": 600,
            "height": 200,
            "sha256": "9dd3...",
            "bytes": 12003,
            "ocr_text": "Text detected inside this image"
          }
        ]
      }
    ],
    "metadata": {
      "title": "Sample PDF",
      "author": "RizX"
    },
    "stats": {
      "characters": 2480,
      "words": 411,
      "top_words": [
        { "word": "invoice", "count": 8 }
      ]
    },
    "ocr": {
      "requested": true,
      "enabled": true,
      "engine": "rapidocr_onnxruntime"
    }
  }
}
```

## Security Notes

- Use HTTPS when deploying outside localhost.
- Keep `RIZXPDF_ADMIN_TOKEN` secret.
- API keys are stored as hashes, but the SQLite database should still be protected.
- Put this behind a reverse proxy such as Nginx, Caddy, or Traefik for production.
- Increase `RIZXPDF_MAX_CONCURRENT_JOBS` only after checking CPU and memory usage.

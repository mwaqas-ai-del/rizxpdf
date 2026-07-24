import asyncio
import secrets
from pathlib import Path
from typing import Annotated

import httpx
from fastapi import Cookie, Depends, FastAPI, Header, HTTPException, Request, Response, status
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from .config import Settings, get_settings
from .convex_store import ConvexApiKeyStore
from .extractor import download_pdf, extract_pdf
from .keys import ApiKeyRecord, ApiKeyStore
from .portal_store import ConvexPortalStore, PortalAuthError, PortalNotApprovedError
from .rate_limit import FixedWindowRateLimiter
from .schemas import (
    ApiKeyPublic,
    CreateApiKeyRequest,
    CreateApiKeyResponse,
    ExtractRequest,
    ForgotPasswordRequest,
    LoginRequest,
    RegisterRequest,
    ResetPasswordRequest,
)


def create_app() -> FastAPI:
    settings = get_settings()
    package_dir = Path(__file__).resolve().parent
    app = FastAPI(
        title="RizXPDF",
        version="0.1.0",
        description="Authenticated PDF extraction API with hybrid text, image, OCR, and URL extraction.",
    )
    app.state.settings = settings
    app.state.key_store = build_key_store(settings)
    app.state.portal_store = build_portal_store(settings)
    app.state.rate_limiter = FixedWindowRateLimiter(settings.rate_limit_per_minute)
    app.state.job_semaphore = asyncio.Semaphore(settings.max_concurrent_jobs)
    app.state.extract_jobs = {}
    app.mount("/static", StaticFiles(directory=package_dir / "static"), name="static")

    @app.on_event("startup")
    async def sync_config_to_store() -> None:
        if hasattr(app.state.key_store, "upsert_config"):
            app.state.key_store.upsert_config(
                {
                    "maxPdfMb": settings.max_pdf_mb,
                    "requestTimeoutSeconds": settings.request_timeout_seconds,
                    "rateLimitPerMinute": settings.rate_limit_per_minute,
                    "maxConcurrentJobs": settings.max_concurrent_jobs,
                    "enableOcr": settings.enable_ocr,
                    "updatedAt": _utc_now(),
                }
            )
        if settings.portal_admin_email and settings.portal_admin_password:
            try:
                app.state.portal_store.ensure_admin(settings.portal_admin_email, settings.portal_admin_password)
            except Exception:
                return None

    @app.exception_handler(ValueError)
    async def value_error_handler(_: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": "RizXPDF"}

    @app.get("/", include_in_schema=False)
    async def root() -> RedirectResponse:
        return RedirectResponse(url="/dashboard")

    @app.get("/dashboard", include_in_schema=False)
    async def dashboard() -> FileResponse:
        return FileResponse(package_dir / "static" / "dashboard.html")

    @app.get("/auth/session")
    async def auth_session(request: Request, rizxpdf_session: str | None = Cookie(default=None)) -> dict:
        user = request.app.state.portal_store.authenticate_session(rizxpdf_session)
        return {"authenticated": bool(user), "user": user}

    @app.post("/auth/register")
    async def register(payload: RegisterRequest, request: Request) -> dict:
        try:
            user = request.app.state.portal_store.register(
                email=payload.email,
                password=payload.password,
                full_name=payload.full_name,
                company=payload.company,
                purpose=payload.purpose,
            )
        except RuntimeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "ok": True,
            "status": "pending_approval",
            "message": "Registration received. An admin must approve this account before login.",
            "user": user,
        }

    @app.post("/auth/login")
    async def login(payload: LoginRequest, request: Request, response: Response, settings: Annotated[Settings, Depends(get_settings)]) -> dict:
        try:
            token, user = request.app.state.portal_store.login(
                payload.email,
                payload.password,
                session_days=settings.portal_session_days,
            )
        except PortalNotApprovedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except PortalAuthError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        response.set_cookie(
            "rizxpdf_session",
            token,
            max_age=settings.portal_session_days * 24 * 60 * 60,
            httponly=True,
            secure=settings.portal_cookie_secure,
            samesite="lax",
        )
        return {"ok": True, "user": user}

    @app.post("/auth/logout")
    async def logout(request: Request, response: Response, rizxpdf_session: str | None = Cookie(default=None)) -> dict:
        request.app.state.portal_store.logout(rizxpdf_session)
        response.delete_cookie("rizxpdf_session")
        return {"ok": True}

    @app.post("/auth/forgot-password")
    async def forgot_password(payload: ForgotPasswordRequest, request: Request) -> dict:
        result = request.app.state.portal_store.forgot_password(payload.email)
        response = {
            "ok": True,
            "message": "If that email exists, a reset token was created.",
        }
        if result.get("reset_token"):
            response["reset_token"] = result["reset_token"]
        return response

    @app.post("/auth/reset-password")
    async def reset_password(payload: ResetPasswordRequest, request: Request) -> dict:
        try:
            request.app.state.portal_store.reset_password(payload.token, payload.password)
        except RuntimeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, "message": "Password updated. You can sign in now."}

    @app.post("/v1/extract")
    async def extract_endpoint(
        payload: ExtractRequest,
        api_key_record: Annotated[ApiKeyRecord, Depends(require_api_key)],
        settings: Annotated[Settings, Depends(get_settings)],
        request: Request,
    ) -> dict:
        allowed, remaining = request.app.state.rate_limiter.allow(str(api_key_record.id))
        if not allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exceeded for this API key",
                headers={"Retry-After": "60"},
            )

        async with request.app.state.job_semaphore:
            try:
                downloaded = await _download_pdf_with_settings(str(payload.url), settings)
                result = extract_pdf(
                    downloaded.content,
                    str(payload.url),
                    include_images=payload.include_images,
                    include_ocr=payload.include_ocr,
                    include_page_text=payload.include_page_text,
                    ocr_enabled=settings.enable_ocr,
                    ocr_mode=payload.ocr_mode,
                    ocr_engine_name=payload.ocr_engine or settings.ocr_engine,
                    ocr_max_workers=settings.ocr_max_workers,
                )
            except httpx.HTTPStatusError as exc:
                _record_usage_safely(
                    request,
                    api_key_record,
                    source_url=str(payload.url),
                    page_count=None,
                    image_count=None,
                    characters=None,
                    ok=False,
                    error=f"HTTP {exc.response.status_code}",
                )
                raise HTTPException(
                    status_code=400,
                    detail=f"Could not download PDF: HTTP {exc.response.status_code}",
                ) from exc
            except httpx.HTTPError as exc:
                _record_usage_safely(
                    request,
                    api_key_record,
                    source_url=str(payload.url),
                    page_count=None,
                    image_count=None,
                    characters=None,
                    ok=False,
                    error=str(exc),
                )
                raise HTTPException(status_code=400, detail=f"Could not download PDF: {exc}") from exc

        _record_usage_safely(
            request,
            api_key_record,
            source_url=str(payload.url),
            page_count=result["page_count"],
            image_count=result["image_count"],
            characters=result["stats"]["characters"],
            ok=True,
            error=None,
        )
        return {
            "ok": True,
            "rate_limit_remaining": remaining,
            "data": result,
        }

    @app.post("/v1/extract-jobs")
    async def create_extract_job(
        payload: ExtractRequest,
        api_key_record: Annotated[ApiKeyRecord, Depends(require_api_key)],
        request: Request,
    ) -> dict:
        allowed, remaining = request.app.state.rate_limiter.allow(str(api_key_record.id))
        if not allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exceeded for this API key",
                headers={"Retry-After": "60"},
            )
        job_id = f"job_{secrets.token_urlsafe(18)}"
        request.app.state.extract_jobs[job_id] = {
            "ok": True,
            "job_id": job_id,
            "status": "queued",
            "message": "Queued for extraction",
            "api_key_id": api_key_record.id,
            "created_at": _utc_now(),
            "updated_at": _utc_now(),
            "data": None,
            "error": None,
            "rate_limit_remaining": remaining,
        }
        asyncio.create_task(_run_extract_job(request.app, job_id, payload, api_key_record))
        return request.app.state.extract_jobs[job_id]

    @app.get("/v1/extract-jobs/{job_id}")
    async def get_extract_job(
        job_id: str,
        api_key_record: Annotated[ApiKeyRecord, Depends(require_api_key)],
        request: Request,
    ) -> dict:
        job = request.app.state.extract_jobs.get(job_id)
        if job is None or job["api_key_id"] != api_key_record.id:
            raise HTTPException(status_code=404, detail="Extraction job was not found")
        return job

    @app.get("/admin/api-keys", response_model=list[ApiKeyPublic])
    async def list_api_keys(_: Annotated[None, Depends(require_admin)], request: Request) -> list[ApiKeyRecord]:
        return request.app.state.key_store.list_keys()

    @app.get("/console/api-keys", response_model=list[ApiKeyPublic])
    async def console_list_api_keys(_: Annotated[dict, Depends(require_portal_user)], request: Request) -> list[ApiKeyRecord]:
        return request.app.state.key_store.list_keys()

    @app.get("/admin/config")
    async def admin_config(
        _: Annotated[None, Depends(require_admin)],
        settings: Annotated[Settings, Depends(get_settings)],
    ) -> dict:
        return public_config(settings)

    @app.get("/console/config")
    async def console_config(_: Annotated[dict, Depends(require_portal_user)], settings: Annotated[Settings, Depends(get_settings)]) -> dict:
        return public_config(settings)

    @app.get("/admin/usage")
    async def recent_usage(_: Annotated[None, Depends(require_admin)], request: Request) -> dict:
        if not hasattr(request.app.state.key_store, "recent_usage"):
            return {"backend": "sqlite", "usage": []}
        return {"backend": "convex", "usage": request.app.state.key_store.recent_usage()}

    @app.get("/console/usage")
    async def console_recent_usage(_: Annotated[dict, Depends(require_portal_user)], request: Request) -> dict:
        if not hasattr(request.app.state.key_store, "recent_usage"):
            return {"backend": "sqlite", "usage": []}
        return {"backend": "convex", "usage": request.app.state.key_store.recent_usage()}

    @app.post("/admin/api-keys", response_model=CreateApiKeyResponse)
    async def create_api_key(
        payload: CreateApiKeyRequest,
        _: Annotated[None, Depends(require_admin)],
        request: Request,
    ) -> dict:
        api_key, record = request.app.state.key_store.create_key(payload.name)
        return {"api_key": api_key, "record": record}

    @app.post("/console/api-keys", response_model=CreateApiKeyResponse)
    async def console_create_api_key(payload: CreateApiKeyRequest, _: Annotated[dict, Depends(require_portal_user)], request: Request) -> dict:
        api_key, record = request.app.state.key_store.create_key(payload.name)
        return {"api_key": api_key, "record": record}

    @app.post("/admin/api-keys/{key_id}/enable", response_model=ApiKeyPublic)
    async def enable_api_key(
        key_id: str,
        _: Annotated[None, Depends(require_admin)],
        request: Request,
    ) -> ApiKeyRecord:
        return request.app.state.key_store.set_enabled(key_id, True)

    @app.post("/console/api-keys/{key_id}/enable", response_model=ApiKeyPublic)
    async def console_enable_api_key(key_id: str, _: Annotated[dict, Depends(require_portal_user)], request: Request) -> ApiKeyRecord:
        return request.app.state.key_store.set_enabled(key_id, True)

    @app.post("/admin/api-keys/{key_id}/disable", response_model=ApiKeyPublic)
    async def disable_api_key(
        key_id: str,
        _: Annotated[None, Depends(require_admin)],
        request: Request,
    ) -> ApiKeyRecord:
        return request.app.state.key_store.set_enabled(key_id, False)

    @app.post("/console/api-keys/{key_id}/disable", response_model=ApiKeyPublic)
    async def console_disable_api_key(key_id: str, _: Annotated[dict, Depends(require_portal_user)], request: Request) -> ApiKeyRecord:
        return request.app.state.key_store.set_enabled(key_id, False)

    @app.get("/console/approvals")
    async def console_approvals(_: Annotated[dict, Depends(require_portal_admin)], request: Request) -> dict:
        return {
            "pending": request.app.state.portal_store.list_pending(),
            "users": request.app.state.portal_store.list_users(),
        }

    @app.post("/console/approvals/{user_id}/approve")
    async def console_approve_user(user_id: str, admin: Annotated[dict, Depends(require_portal_admin)], request: Request) -> dict:
        return request.app.state.portal_store.approve(user_id, admin["id"])

    @app.post("/console/approvals/{user_id}/reject")
    async def console_reject_user(user_id: str, _: Annotated[dict, Depends(require_portal_admin)], request: Request) -> dict:
        return request.app.state.portal_store.reject(user_id)

    return app


def public_config(settings: Settings) -> dict:
        return {
            "service": "RizXPDF",
            "max_pdf_mb": settings.max_pdf_mb,
            "request_timeout_seconds": settings.request_timeout_seconds,
            "rate_limit_per_minute": settings.rate_limit_per_minute,
            "max_concurrent_jobs": settings.max_concurrent_jobs,
            "ocr_engine": settings.ocr_engine,
            "ocr_max_workers": settings.ocr_max_workers,
            "enable_ocr": settings.enable_ocr,
            "storage_backend": settings.key_store,
            "convex_url": settings.convex_url,
            "auth_header": "X-API-Key",
            "admin_header": "X-Admin-Token",
        }


async def require_api_key(
    request: Request,
    x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
) -> ApiKeyRecord:
    if not x_api_key:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing X-API-Key header")
    record = request.app.state.key_store.authenticate(x_api_key)
    if record is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid or disabled API key")
    return record


async def require_admin(
    settings: Annotated[Settings, Depends(get_settings)],
    x_admin_token: Annotated[str | None, Header(alias="X-Admin-Token")] = None,
) -> None:
    if not x_admin_token or x_admin_token != settings.admin_token:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid admin token")


async def require_portal_user(
    request: Request,
    rizxpdf_session: str | None = Cookie(default=None),
) -> dict:
    user = request.app.state.portal_store.authenticate_session(rizxpdf_session)
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Login required")
    return user


async def require_portal_admin(user: Annotated[dict, Depends(require_portal_user)]) -> dict:
    if user.get("role") != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin approval access required")
    return user


def build_key_store(settings: Settings) -> ApiKeyStore | ConvexApiKeyStore:
    if settings.key_store.lower() == "convex":
        if not settings.convex_url or not settings.convex_service_secret:
            raise RuntimeError("RIZXPDF_CONVEX_URL and RIZXPDF_CONVEX_SERVICE_SECRET are required for Convex storage")
        return ConvexApiKeyStore(settings.convex_url, settings.convex_service_secret)
    return ApiKeyStore(settings.database_path)


def build_portal_store(settings: Settings) -> ConvexPortalStore:
    if not settings.convex_url or not settings.convex_service_secret:
        raise RuntimeError("RIZXPDF_CONVEX_URL and RIZXPDF_CONVEX_SERVICE_SECRET are required for portal authentication")
    return ConvexPortalStore(settings.convex_url, settings.convex_service_secret)


def _utc_now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


def _record_usage_safely(
    request: Request,
    api_key_record: ApiKeyRecord,
    *,
    source_url: str | None,
    page_count: int | None,
    image_count: int | None,
    characters: int | None,
    ok: bool,
    error: str | None,
) -> None:
    try:
        request.app.state.key_store.record_usage(
            api_key_record,
            source_url=source_url,
            page_count=page_count,
            image_count=image_count,
            characters=characters,
            ok=ok,
            error=error,
        )
    except Exception:
        return None


async def _run_extract_job(app: FastAPI, job_id: str, payload: ExtractRequest, api_key_record: ApiKeyRecord) -> None:
    settings: Settings = app.state.settings
    job = app.state.extract_jobs[job_id]
    job.update(status="running", message="Downloading PDF", updated_at=_utc_now())
    async with app.state.job_semaphore:
        try:
            downloaded = await _download_pdf_with_settings(str(payload.url), settings)
            job.update(status="running", message="Extracting PDF content and OCR text", updated_at=_utc_now())
            result = await asyncio.to_thread(
                extract_pdf,
                downloaded.content,
                str(payload.url),
                include_images=payload.include_images,
                include_ocr=payload.include_ocr,
                include_page_text=payload.include_page_text,
                ocr_enabled=settings.enable_ocr,
                ocr_mode=payload.ocr_mode,
                ocr_engine_name=payload.ocr_engine or settings.ocr_engine,
                ocr_max_workers=settings.ocr_max_workers,
            )
            _record_usage_from_app_safely(
                app,
                api_key_record,
                source_url=str(payload.url),
                page_count=result["page_count"],
                image_count=result["image_count"],
                characters=result["stats"]["characters"],
                ok=True,
                error=None,
            )
            job.update(status="succeeded", message="Extraction complete", data=result, updated_at=_utc_now())
        except httpx.HTTPStatusError as exc:
            error = f"Could not download PDF: HTTP {exc.response.status_code}"
            _record_usage_from_app_safely(app, api_key_record, source_url=str(payload.url), page_count=None, image_count=None, characters=None, ok=False, error=error)
            job.update(status="failed", message="Extraction failed", error=error, updated_at=_utc_now())
        except Exception as exc:
            error = str(exc)
            _record_usage_from_app_safely(app, api_key_record, source_url=str(payload.url), page_count=None, image_count=None, characters=None, ok=False, error=error)
            job.update(status="failed", message="Extraction failed", error=error, updated_at=_utc_now())


def _record_usage_from_app_safely(
    app: FastAPI,
    api_key_record: ApiKeyRecord,
    *,
    source_url: str | None,
    page_count: int | None,
    image_count: int | None,
    characters: int | None,
    ok: bool,
    error: str | None,
) -> None:
    try:
        app.state.key_store.record_usage(
            api_key_record,
            source_url=source_url,
            page_count=page_count,
            image_count=image_count,
            characters=characters,
            ok=ok,
            error=error,
        )
    except Exception:
        return None


async def _download_pdf_with_settings(url: str, settings: Settings):
    try:
        return await download_pdf(
            url,
            max_bytes=settings.max_pdf_bytes,
            timeout_seconds=settings.request_timeout_seconds,
            user_agent=settings.download_user_agent,
        )
    except TypeError as exc:
        if "user_agent" not in str(exc):
            raise
        return await download_pdf(
            url,
            max_bytes=settings.max_pdf_bytes,
            timeout_seconds=settings.request_timeout_seconds,
        )


app = create_app()

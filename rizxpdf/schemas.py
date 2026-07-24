from typing import Literal

from pydantic import BaseModel, Field, HttpUrl


class ExtractRequest(BaseModel):
    url: HttpUrl
    include_images: bool = True
    include_ocr: bool = True
    include_page_text: bool = True
    ocr_mode: Literal["fast", "balanced", "quality"] = "balanced"
    ocr_engine: Literal[
        "auto",
        "rapidocr",
        "rapidocr_onnxruntime",
        "easyocr",
        "paddleocr",
        "pytesseract",
        "pymupdf_tesseract",
    ] = "auto"


class CreateApiKeyRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class ApiKeyPublic(BaseModel):
    id: str
    name: str
    key_prefix: str
    enabled: bool
    created_at: str
    last_used_at: str | None
    disabled_at: str | None = None
    total_calls: int = 0
    successful_calls: int = 0
    failed_calls: int = 0


class CreateApiKeyResponse(BaseModel):
    api_key: str
    record: ApiKeyPublic


class RegisterRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=10, max_length=256)
    full_name: str = Field(min_length=2, max_length=120)
    company: str = Field(min_length=2, max_length=160)
    purpose: str = Field(min_length=8, max_length=800)


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)


class ForgotPasswordRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=20, max_length=300)
    password: str = Field(min_length=10, max_length=256)

import io
import os
import re
import shutil
import threading
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

import fitz
import httpx
from PIL import Image
from pypdf import PdfReader


URL_RE = re.compile(r"https?://[^\s<>)\"']+", re.IGNORECASE)
OCR_DPI_BY_MODE = {
    "fast": 130,
    "balanced": 170,
    "quality": 200,
}
_OCR_ENGINE_LOCAL = threading.local()


@dataclass(frozen=True)
class DownloadedPdf:
    content: bytes
    source_url: str
    content_type: str | None


async def download_pdf(
    url: str,
    max_bytes: int,
    timeout_seconds: int,
    user_agent: str = "RizXPDF/0.1 (contact: local-development@example.invalid)",
) -> DownloadedPdf:
    timeout = httpx.Timeout(timeout_seconds)
    headers = {
        "Accept": "application/pdf,*/*",
        "User-Agent": user_agent,
    }
    async with httpx.AsyncClient(follow_redirects=True, timeout=timeout) as client:
        async with client.stream("GET", url, headers=headers) as response:
            response.raise_for_status()
            content_type = response.headers.get("content-type")
            content_length = response.headers.get("content-length")
            if content_length and int(content_length) > max_bytes:
                raise ValueError(f"PDF is larger than the configured limit of {max_bytes} bytes")

            chunks: list[bytes] = []
            total = 0
            async for chunk in response.aiter_bytes():
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError(f"PDF is larger than the configured limit of {max_bytes} bytes")
                chunks.append(chunk)

    content = b"".join(chunks)
    if not content.startswith(b"%PDF"):
        raise ValueError("Downloaded file does not look like a PDF")
    return DownloadedPdf(content=content, source_url=url, content_type=content_type)


def extract_pdf(
    pdf_bytes: bytes,
    source_url: str,
    *,
    include_images: bool,
    include_ocr: bool,
    include_page_text: bool,
    ocr_enabled: bool,
    ocr_mode: str = "balanced",
    ocr_engine_name: str = "auto",
    ocr_max_workers: int = 2,
) -> dict[str, Any]:
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    reader = PdfReader(io.BytesIO(pdf_bytes))
    pages: list[dict[str, Any]] = []
    all_text: list[str] = []
    all_urls: set[str] = set()
    image_count = 0
    ocr_engine = _load_ocr_engine(ocr_engine_name) if include_ocr and ocr_enabled else None
    ocr_attempted_pages = 0
    ocr_attempted_images = 0
    ocr_errors: list[str] = []
    page_ocr_tasks: list[dict[str, Any]] = []
    ocr_dpi = OCR_DPI_BY_MODE.get(ocr_mode, OCR_DPI_BY_MODE["balanced"])

    for page_index, page in enumerate(doc):
        page_number = page_index + 1
        text = page.get_text("text").strip()
        if text:
            all_text.append(text)
            all_urls.update(_extract_urls_from_text(text))

        links = _extract_page_links(page)
        all_urls.update(links)

        pypdf_text = ""
        if include_page_text and page_index < len(reader.pages):
            try:
                pypdf_text = (reader.pages[page_index].extract_text() or "").strip()
            except Exception:
                pypdf_text = ""

        page_has_text = bool(text or pypdf_text)
        page_needs_render_ocr = include_ocr and ocr_enabled and not page_has_text
        page_images = []
        page_ocr_chunks = []
        if include_images:
            for image_index, image_info in enumerate(page.get_images(full=True), start=1):
                xref = image_info[0]
                extracted = doc.extract_image(xref)
                image_bytes = extracted.get("image", b"")
                image_ext = extracted.get("ext", "bin")
                image_count += 1
                image_record = {
                    "index": image_index,
                    "xref": xref,
                    "extension": image_ext,
                    "width": extracted.get("width"),
                    "height": extracted.get("height"),
                    "sha256": sha256(image_bytes).hexdigest() if image_bytes else None,
                    "bytes": len(image_bytes),
                }
                should_ocr_image = (
                    ocr_engine
                    and image_bytes
                    and not page_needs_render_ocr
                    and _image_is_large_enough_for_ocr(extracted.get("width"), extracted.get("height"))
                )
                if should_ocr_image:
                    ocr_attempted_images += 1
                    ocr_text = _ocr_image(image_bytes, ocr_engine)
                    if ocr_text:
                        image_record["ocr_text"] = ocr_text
                        page_ocr_chunks.append(ocr_text)
                        all_text.append(ocr_text)
                        all_urls.update(_extract_urls_from_text(ocr_text))
                page_images.append(image_record)

        if page_needs_render_ocr:
            ocr_attempted_pages += 1
            if ocr_engine:
                if engine_supports_parallel_page_ocr(ocr_engine):
                    page_ocr_tasks.append(
                        {
                            "page_index": page_index,
                            "page_number": page_number,
                            "image_bytes": _render_page_for_ocr(page, dpi=ocr_dpi),
                            "engine_name": ocr_engine["name"],
                        }
                    )
                else:
                    ocr_text = _ocr_page_render(page, ocr_engine, dpi=ocr_dpi)
                    if ocr_text:
                        page_ocr_chunks.append(ocr_text)
                        all_text.append(ocr_text)
                        all_urls.update(_extract_urls_from_text(ocr_text))
            else:
                ocr_errors.append(f"Page {page_number}: OCR requested but no OCR engine is installed")

        pages.append(
            {
                "page": page_number,
                "text": text if include_page_text else None,
                "fallback_text": pypdf_text if pypdf_text and pypdf_text != text else None,
                "ocr_text": "\n".join(page_ocr_chunks).strip() or None,
                "urls": sorted(set(links) | _extract_urls_from_text(text) | _extract_urls_from_text(pypdf_text)),
                "images": page_images if include_images else [],
            }
        )

    if page_ocr_tasks:
        for result in _run_page_ocr_tasks(page_ocr_tasks, max_workers=ocr_max_workers):
            if result["error"]:
                ocr_errors.append(f"Page {result['page_number']}: {result['error']}")
                continue
            ocr_text = result["text"]
            if not ocr_text:
                continue
            page_record = pages[result["page_index"]]
            existing = page_record.get("ocr_text") or ""
            page_record["ocr_text"] = "\n".join(chunk for chunk in [existing, ocr_text] if chunk).strip()
            page_record["urls"] = sorted(set(page_record.get("urls") or []) | _extract_urls_from_text(ocr_text))
            all_text.append(ocr_text)
            all_urls.update(_extract_urls_from_text(ocr_text))

    merged_text = "\n\n".join(chunk for chunk in all_text if chunk).strip()
    warnings = _extraction_warnings(
        merged_text=merged_text,
        image_count=image_count,
        include_ocr=include_ocr,
        ocr_enabled=ocr_enabled,
        ocr_engine=ocr_engine,
        ocr_attempted_pages=ocr_attempted_pages,
    )
    return {
        "source_url": source_url,
        "file_sha256": sha256(pdf_bytes).hexdigest(),
        "page_count": len(doc),
        "image_count": image_count,
        "urls": sorted(all_urls),
        "text": merged_text,
        "pages": pages,
        "metadata": _clean_metadata(doc.metadata),
        "stats": {
            "characters": len(merged_text),
            "words": _word_count(merged_text),
            "top_words": _top_words(merged_text),
        },
        "warnings": warnings,
        "ocr": {
            "requested": include_ocr,
            "enabled": bool(ocr_engine),
            "engine": ocr_engine["name"] if ocr_engine else None,
            "requested_engine": ocr_engine_name,
            "mode": ocr_mode,
            "dpi": ocr_dpi,
            "max_workers": ocr_max_workers if page_ocr_tasks else 1,
            "attempted_pages": ocr_attempted_pages,
            "attempted_images": ocr_attempted_images,
            "errors": sorted(set(ocr_errors)),
        },
    }


def _extract_page_links(page: fitz.Page) -> set[str]:
    urls = set()
    for link in page.get_links():
        uri = link.get("uri")
        if uri:
            urls.add(uri)
    return urls


def _extract_urls_from_text(text: str) -> set[str]:
    return {match.rstrip(".,;:)]}") for match in URL_RE.findall(text or "")}


def _clean_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in metadata.items() if value}


def _word_count(text: str) -> int:
    return len(re.findall(r"\b[\w'-]+\b", text))


def _top_words(text: str) -> list[dict[str, Any]]:
    words = [word.lower() for word in re.findall(r"\b[a-zA-Z][a-zA-Z'-]{2,}\b", text)]
    ignored = {"the", "and", "for", "that", "with", "this", "from", "are", "was", "you", "your"}
    counts = Counter(word for word in words if word not in ignored)
    return [{"word": word, "count": count} for word, count in counts.most_common(20)]


def _extraction_warnings(
    *,
    merged_text: str,
    image_count: int,
    include_ocr: bool,
    ocr_enabled: bool,
    ocr_engine: dict[str, Any] | None,
    ocr_attempted_pages: int,
) -> list[str]:
    warnings = []
    if not merged_text and image_count:
        if not include_ocr or not ocr_enabled:
            warnings.append("No text found. This looks like a scanned/image PDF and OCR is disabled for this request.")
        elif not ocr_engine:
            warnings.append("No text found. This looks like a scanned/image PDF but no OCR engine is installed.")
        elif ocr_attempted_pages:
            warnings.append("OCR ran but no text was detected. The scan may be too low quality or rotated.")
    return warnings


def _image_is_large_enough_for_ocr(width: Any, height: Any) -> bool:
    if not isinstance(width, int) or not isinstance(height, int):
        return True
    return width * height >= 40_000


def _load_ocr_engine(preferred: str = "auto") -> dict[str, Any] | None:
    candidates = [preferred] if preferred != "auto" else [
        "rapidocr_onnxruntime",
        "rapidocr",
        "paddleocr",
        "easyocr",
        "pytesseract",
        "pymupdf_tesseract",
    ]
    for engine_name in candidates:
        try:
            engine = _load_named_ocr_engine(engine_name)
            if engine:
                return engine
        except Exception:
            continue
    return None


def engine_supports_parallel_page_ocr(engine: dict[str, Any]) -> bool:
    return engine["name"] in {"rapidocr", "rapidocr_onnxruntime", "pytesseract"}


def _load_named_ocr_engine(engine_name: str) -> dict[str, Any] | None:
    if engine_name == "rapidocr":
        from rapidocr import RapidOCR

        return {"name": "rapidocr", "callable": RapidOCR()}
    if engine_name == "rapidocr_onnxruntime":
        from rapidocr_onnxruntime import RapidOCR

        return {"name": "rapidocr_onnxruntime", "callable": RapidOCR()}
    if engine_name == "easyocr":
        import easyocr

        gpu = os.getenv("RIZXPDF_EASYOCR_GPU", "false").lower() in {"1", "true", "yes"}
        return {"name": "easyocr", "callable": easyocr.Reader(["en"], gpu=gpu)}
    if engine_name == "paddleocr":
        from paddleocr import PaddleOCR

        try:
            return {"name": "paddleocr", "callable": PaddleOCR(use_angle_cls=True, lang="en", show_log=False)}
        except TypeError:
            return {"name": "paddleocr", "callable": PaddleOCR(use_textline_orientation=True, lang="en")}
    if engine_name == "pytesseract":
        if not shutil.which("tesseract") and not os.getenv("TESSDATA_PREFIX"):
            return None
        import pytesseract

        return {"name": "pytesseract", "callable": pytesseract}
    if engine_name == "pymupdf_tesseract":
        if hasattr(fitz.Page, "get_textpage_ocr") and (shutil.which("tesseract") or os.getenv("TESSDATA_PREFIX")):
            return {"name": "pymupdf_tesseract", "callable": None}
    return None


def _thread_ocr_engine(engine_name: str) -> dict[str, Any] | None:
    engines = getattr(_OCR_ENGINE_LOCAL, "engines", None)
    if engines is None:
        engines = {}
        _OCR_ENGINE_LOCAL.engines = engines
    if engine_name not in engines:
        engines[engine_name] = _load_named_ocr_engine(engine_name)
    return engines[engine_name]


def _run_page_ocr_tasks(tasks: list[dict[str, Any]], max_workers: int) -> list[dict[str, Any]]:
    workers = max(1, min(max_workers, len(tasks)))
    if workers == 1:
        return [_ocr_page_task(task) for task in tasks]
    results: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = [executor.submit(_ocr_page_task, task) for task in tasks]
        for future in as_completed(futures):
            results.append(future.result())
    return sorted(results, key=lambda item: item["page_index"])


def _ocr_page_task(task: dict[str, Any]) -> dict[str, Any]:
    try:
        engine = _thread_ocr_engine(task["engine_name"])
        if not engine:
            return {**task, "text": "", "error": "OCR engine was not available in worker"}
        return {**task, "text": _ocr_image(task["image_bytes"], engine), "error": None}
    except Exception as exc:
        return {**task, "text": "", "error": str(exc)}


def _ocr_image(image_bytes: bytes, engine: dict[str, Any]) -> str:
    try:
        if engine["name"] in {"rapidocr", "rapidocr_onnxruntime"}:
            result = engine["callable"](image_bytes)
            if isinstance(result, tuple):
                result = result[0]
            if not result:
                return ""
            return "\n".join(_rapidocr_text(item) for item in result).strip()
        image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        if engine["name"] == "easyocr":
            import numpy as np

            result = engine["callable"].readtext(np.array(image))
            return "\n".join(_easyocr_text(item) for item in result).strip()
        if engine["name"] == "paddleocr":
            import numpy as np

            result = engine["callable"].ocr(np.array(image), cls=True)
            return "\n".join(_paddleocr_text(result)).strip()
        return engine["callable"].image_to_string(image).strip()
    except Exception:
        return ""


def _render_page_for_ocr(page: fitz.Page, *, dpi: int) -> bytes:
    scale = dpi / 72
    pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
    return pixmap.tobytes("png")


def _ocr_page_render(page: fitz.Page, engine: dict[str, Any], *, dpi: int = 140) -> str:
    if engine["name"] == "pymupdf_tesseract":
        try:
            textpage = page.get_textpage_ocr(full=True, dpi=dpi)
            return page.get_text(textpage=textpage).strip()
        except Exception:
            return ""

    return _ocr_image(_render_page_for_ocr(page, dpi=dpi), engine)


def _rapidocr_text(item: Any) -> str:
    if isinstance(item, str):
        return item
    if isinstance(item, dict):
        return str(item.get("text", ""))
    if isinstance(item, (list, tuple)) and len(item) > 1:
        return str(item[1])
    return ""


def _easyocr_text(item: Any) -> str:
    if isinstance(item, str):
        return item
    if isinstance(item, dict):
        return str(item.get("text", ""))
    if isinstance(item, (list, tuple)) and len(item) > 1:
        return str(item[1])
    return ""


def _paddleocr_text(result: Any) -> list[str]:
    texts: list[str] = []
    if isinstance(result, str):
        return [result]
    if isinstance(result, dict):
        text = result.get("text") or result.get("rec_text")
        return [str(text)] if text else []
    if isinstance(result, (list, tuple)):
        if len(result) == 2 and isinstance(result[1], (list, tuple)) and result[1]:
            texts.append(str(result[1][0]))
        else:
            for item in result:
                texts.extend(_paddleocr_text(item))
    return texts

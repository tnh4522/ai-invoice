"""FastAPI application, file inspection, workflow endpoints, and static UI serving."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import io
import json
import os
from pathlib import Path
import re
import time
from typing import Any

from fastapi import Body, FastAPI, File, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image, UnidentifiedImageError
import pymupdf

from .gemini_config import gemini_config
from .provider import ExtractionProvider, ExtractionResult, FixtureProvider, GeminiProvider, PROMPT_VERSION
from .schema import (
    ApproveRequest,
    ExtractRequest,
    ExportRequest,
    RecoverRequest,
    RejectRequest,
    ReviewRequest,
)
from .store import InvoiceStore, StoreError

MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MiB
MAX_PDF_PAGES = 10
MAX_IMAGE_PIXELS = 20_000_000
SAFE_REPORT_NAME = re.compile(r"^[A-Za-z0-9._-]+\.json$")


@dataclass(frozen=True)
class InspectedFile:
    """Validated binary inspection metadata for an uploaded document."""

    mime_type: str
    extension: str
    page_count: int
    width: int | None
    height: int | None
    sha256: str


def inspect_uploaded_bytes(file_bytes: bytes) -> InspectedFile:
    """Inspect real file magic bytes and decode structure without trusting extension/MIME."""
    if not file_bytes:
        raise StoreError(400, "empty_file", "Uploaded file is empty.")
    if len(file_bytes) > MAX_UPLOAD_BYTES:
        raise StoreError(
            413,
            "file_too_large",
            f"File size exceeds the {MAX_UPLOAD_BYTES // (1024 * 1024)} MiB limit.",
        )

    sha256 = hashlib.sha256(file_bytes).hexdigest()

    if file_bytes.startswith(b"%PDF-"):
        try:
            doc = pymupdf.open(stream=file_bytes, filetype="pdf")
            page_count = doc.page_count
            doc.close()
        except Exception as exc:
            raise StoreError(400, "corrupt_pdf", f"PDF file is corrupt or unreadable: {exc}") from exc

        if page_count < 1:
            raise StoreError(400, "empty_pdf", "PDF file contains no pages.")
        if page_count > MAX_PDF_PAGES:
            raise StoreError(
                400,
                "pdf_too_many_pages",
                f"PDF file has {page_count} pages, exceeding the {MAX_PDF_PAGES}-page limit.",
            )
        return InspectedFile(
            mime_type="application/pdf",
            extension=".pdf",
            page_count=page_count,
            width=None,
            height=None,
            sha256=sha256,
        )

    if file_bytes.startswith(b"\x89PNG\r\n\x1a\n") or file_bytes.startswith(b"\xff\xd8\xff"):
        previous_max = Image.MAX_IMAGE_PIXELS
        Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS * 2
        try:
            with Image.open(io.BytesIO(file_bytes)) as img:
                fmt = img.format
                width, height = img.size
                if fmt not in ("PNG", "JPEG"):
                    raise StoreError(
                        400,
                        "unsupported_file_type",
                        "Only PDF, PNG, or JPEG documents are supported.",
                    )
                if width <= 0 or height <= 0 or width * height > MAX_IMAGE_PIXELS:
                    raise StoreError(
                        400,
                        "image_too_many_pixels",
                        f"Image has {width * height:,} pixels, exceeding the {MAX_IMAGE_PIXELS:,}-pixel limit.",
                    )
                img.verify()
            with Image.open(io.BytesIO(file_bytes)) as img_load:
                img_load.load()
        except StoreError:
            raise
        except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError) as exc:
            raise StoreError(400, "corrupt_image", f"Image file is corrupt or invalid: {exc}") from exc
        finally:
            Image.MAX_IMAGE_PIXELS = previous_max

        mime_type = "image/png" if fmt == "PNG" else "image/jpeg"
        ext = ".png" if fmt == "PNG" else ".jpg"
        return InspectedFile(
            mime_type=mime_type,
            extension=ext,
            page_count=1,
            width=width,
            height=height,
            sha256=sha256,
        )

    raise StoreError(
        400,
        "unsupported_file_type",
        "Unsupported file format. Only valid PDF, PNG, or JPEG files are accepted.",
    )


async def _read_upload_bounded(upload: UploadFile) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await upload.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > MAX_UPLOAD_BYTES:
            raise StoreError(
                413,
                "file_too_large",
                f"File size exceeds the {MAX_UPLOAD_BYTES // (1024 * 1024)} MiB limit.",
            )
        chunks.append(chunk)
    return b"".join(chunks)


def _project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def create_app(
    *,
    db_path: Path | str | None = None,
    storage_dir: Path | str | None = None,
    default_provider: str | None = None,
    providers: dict[str, ExtractionProvider] | None = None,
    reports_dir: Path | str | None = None,
    demo_dir: Path | str | None = None,
) -> FastAPI:
    """Create a configured FastAPI application instance."""
    root = _project_root()
    data_dir = Path(os.environ.get("INVOICE_INTAKE_DATA_DIR", str(root / "data")))
    resolved_db = Path(db_path or os.environ.get("INVOICE_INTAKE_DB", str(data_dir / "invoice_intake.sqlite3")))
    resolved_storage = Path(storage_dir or os.environ.get("INVOICE_INTAKE_STORAGE_DIR", str(data_dir / "uploads")))
    resolved_reports = Path(reports_dir or root / "reports")
    resolved_demo = Path(demo_dir or root / "demo")
    static_dir = root / "static"

    store = InvoiceStore(db_path=resolved_db, storage_dir=resolved_storage)
    gemini_key, gemini_model = gemini_config(root)
    provider_map: dict[str, ExtractionProvider] = providers or {
        "fixture": FixtureProvider(),
        "gemini": GeminiProvider(api_key=gemini_key, model=gemini_model),
    }
    configured_default_provider = (
        default_provider or os.environ.get("INVOICE_INTAKE_PROVIDER", "fixture")
    ).strip().lower()

    app = FastAPI(
        title="AI Invoice Intake & Review",
        description="Purchase invoice intake, structured AI extraction, human review/approval, and local mock ERP draft creation.",
        version="1.0.0",
    )
    app.state.store = store
    app.state.providers = provider_map
    app.state.default_provider = configured_default_provider
    app.state.reports_dir = resolved_reports
    app.state.demo_dir = resolved_demo

    @app.exception_handler(StoreError)
    async def store_error_handler(_request: Request, exc: StoreError) -> JSONResponse:
        body: dict[str, Any] = {"detail": exc.detail, "code": exc.code}
        body.update(exc.extra)
        return JSONResponse(status_code=exc.status_code, content=body)

    if static_dir.exists():
        app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    async def index() -> HTMLResponse:
        index_path = static_dir / "index.html"
        if not index_path.exists():
            return HTMLResponse("<h1>AI Invoice Intake & Review</h1>", status_code=200)
        return HTMLResponse(index_path.read_text(encoding="utf-8"))

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        gemini_ready = bool(gemini_key and gemini_model)
        return {
            "status": "ok",
            "default_provider": app.state.default_provider,
            "available_providers": list(app.state.providers.keys()),
            "gemini_configured": gemini_ready,
            "gemini_model": gemini_model or None,
            "prompt_version": PROMPT_VERSION,
        }

    @app.post("/api/documents", status_code=201)
    async def upload_document(file: UploadFile = File(...)) -> JSONResponse:
        file_bytes = await _read_upload_bounded(file)
        inspected = inspect_uploaded_bytes(file_bytes)
        document, duplicate = store.register_upload(
            filename=file.filename or f"invoice{inspected.extension}",
            sha256=inspected.sha256,
            file_bytes=file_bytes,
            mime_type=inspected.mime_type,
            extension=inspected.extension,
            page_count=inspected.page_count,
            width=inspected.width,
            height=inspected.height,
        )
        return JSONResponse(
            status_code=201,
            content={"duplicate": duplicate, "document": document},
        )

    @app.get("/api/documents")
    async def list_documents(status: str | None = None) -> dict[str, Any]:
        docs = store.list_documents(status=status)
        return {"documents": docs, "total": len(docs)}

    @app.get("/api/documents/{document_id}")
    async def get_document(document_id: str) -> dict[str, Any]:
        return {"document": store.get_document(document_id)}

    @app.get("/api/documents/{document_id}/file")
    async def get_document_file(document_id: str) -> FileResponse:
        info = store.get_document_file_info(document_id)
        path = Path(info["storage_path"])
        if not path.exists():
            raise StoreError(404, "stored_file_missing", "Original stored file is missing on disk.")
        return FileResponse(
            path=path,
            media_type=info["mime_type"],
            filename=Path(info["filename"]).name,
            content_disposition_type="inline",
            headers={"X-Content-Type-Options": "nosniff"},
        )

    @app.post("/api/documents/{document_id}/extract")
    def extract_document(
        document_id: str,
        payload: ExtractRequest | None = Body(default=None),
    ) -> dict[str, Any]:
        req = payload or ExtractRequest()
        provider_name = (req.provider or app.state.default_provider).strip().lower()
        provider = app.state.providers.get(provider_name)
        if provider is None:
            raise StoreError(
                400,
                "unknown_provider",
                f"Provider '{provider_name}' does not exist.",
            )

        configured_model = req.model
        if provider_name == "gemini" and not configured_model:
            configured_model = gemini_model or None
        elif provider_name == "fixture" and not configured_model:
            configured_model = "fixture-sim-v1"

        attempt_token, claim_revision, doc_meta = store.claim_extraction(
            document_id,
            expected_revision=req.expected_revision,
            provider=provider_name,
            model=configured_model,
            prompt_version=PROMPT_VERSION,
            actor=req.actor,
        )
        # Complete the claimed attempt even when the file or provider fails unexpectedly.
        started = time.monotonic()

        def failure(code: str, message: str, attempts: int) -> ExtractionResult:
            return ExtractionResult(
                ok=False,
                provider=provider_name,
                model=configured_model,
                prompt_version=PROMPT_VERSION,
                data=None,
                raw_response=None,
                attempts=attempts,
                latency_ms=int((time.monotonic() - started) * 1000),
                error_code=code,
                error_message=message,
            )

        try:
            file_bytes = Path(doc_meta["storage_path"]).read_bytes()
        except OSError:
            result = failure("file_read_failed", "Unable to read source file. Check the file before retrying.", 0)
        else:
            try:
                result = provider.extract(
                    file_bytes=file_bytes,
                    mime_type=doc_meta["mime_type"],
                    filename=doc_meta["filename"],
                    sha256=doc_meta["sha256"],
                    model_override=req.model,
                )
            except Exception:
                result = failure("provider_exception", "Extraction provider failed with an unexpected error.", 1)
        updated_doc, discarded = store.finalize_extraction(
            document_id,
            attempt_token=attempt_token,
            claim_revision=claim_revision,
            result=result,
            actor=req.actor,
        )
        if discarded:
            raise StoreError(
                409,
                "attempt_discarded",
                "Processing attempt was recovered before the result returned; result was saved as discarded.",
                {"document": updated_doc},
            )
        return {"document": updated_doc}

    @app.patch("/api/documents/{document_id}/review")
    async def review_document(document_id: str, payload: ReviewRequest) -> dict[str, Any]:
        updated = store.save_review(
            document_id,
            expected_revision=payload.expected_revision,
            reason=payload.reason,
            data=payload.data,
            actor=payload.actor,
        )
        return {"document": updated}

    @app.post("/api/documents/{document_id}/approve")
    async def approve_document(document_id: str, payload: ApproveRequest) -> dict[str, Any]:
        updated = store.approve_document(
            document_id,
            expected_revision=payload.expected_revision,
            confirmed=payload.confirmed,
            reason=payload.reason,
            actor=payload.actor,
        )
        return {"document": updated}

    @app.post("/api/documents/{document_id}/reject")
    async def reject_document(document_id: str, payload: RejectRequest) -> dict[str, Any]:
        updated = store.reject_document(
            document_id,
            expected_revision=payload.expected_revision,
            reason=payload.reason,
            actor=payload.actor,
        )
        return {"document": updated}

    @app.post("/api/documents/{document_id}/recover")
    async def recover_document(document_id: str, payload: RecoverRequest) -> dict[str, Any]:
        updated = store.recover_document(
            document_id,
            expected_revision=payload.expected_revision,
            reason=payload.reason,
            actor=payload.actor,
        )
        return {"document": updated}

    @app.post("/api/documents/{document_id}/export")
    async def export_document(
        document_id: str,
        payload: ExportRequest | None = Body(default=None),
    ) -> dict[str, Any]:
        req = payload or ExportRequest()
        updated, draft, replayed = store.export_document(
            document_id,
            expected_revision=req.expected_revision,
            actor=req.actor,
        )
        return {"document": updated, "erp_draft": draft, "replayed": replayed}

    @app.get("/api/erp-drafts")
    async def list_erp_drafts() -> dict[str, Any]:
        drafts = store.list_erp_drafts()
        return {"erp_drafts": drafts, "total": len(drafts)}

    @app.get("/api/demo-samples")
    async def list_demo_samples() -> dict[str, Any]:
        samples: list[dict[str, Any]] = []
        manifest_path = app.state.demo_dir / "manifest.json"
        if manifest_path.exists():
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            for item in data.get("documents", []):
                samples.append(
                    {
                        "id": item["doc_id"],
                        "filename": item["filename"],
                        "mime_type": item["mime_type"],
                        "note": item.get("demo_note", ""),
                        "download_url": f"/api/demo-samples/{item['filename']}",
                    }
                )
        return {"samples": samples}

    @app.get("/api/demo-samples/{filename}")
    async def get_demo_sample_file(filename: str) -> FileResponse:
        safe = Path(filename).name
        if safe != filename or not re.fullmatch(r"[A-Za-z0-9._-]+\.(pdf|png|jpg|jpeg)", safe):
            raise StoreError(400, "invalid_sample_name", "Invalid demo sample filename.")
        path = app.state.demo_dir / safe
        if not path.exists():
            raise StoreError(404, "sample_not_found", f"Demo sample '{safe}' not found.")
        media = "application/pdf" if safe.endswith(".pdf") else "image/png"
        return FileResponse(path=path, media_type=media)

    @app.get("/api/reports")
    async def list_reports() -> dict[str, Any]:
        reports: list[dict[str, Any]] = []
        rdir: Path = app.state.reports_dir
        if rdir.exists():
            for path in sorted(rdir.glob("*.json")):
                reports.append({"name": path.name, "size": path.stat().st_size})
        return {"reports": reports}

    @app.get("/api/reports/{report_name}")
    async def get_report(report_name: str) -> JSONResponse:
        if ".." in report_name or not SAFE_REPORT_NAME.fullmatch(report_name):
            raise StoreError(400, "invalid_report_name", "Invalid report filename.")
        reports_root = app.state.reports_dir.resolve()
        path = (reports_root / report_name).resolve()
        if path.parent != reports_root:
            raise StoreError(400, "invalid_report_name", "Invalid report filename.")
        if not path.exists():
            raise StoreError(404, "report_not_found", f"Report '{report_name}' not found.")
        return JSONResponse(content=json.loads(path.read_text(encoding="utf-8")))

    return app


app = create_app()

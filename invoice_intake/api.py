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

from fastapi import Body, FastAPI, File, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from PIL import Image, UnidentifiedImageError
import pymupdf

from .config import (
    inspect_model_dir,
    list_available_models,
    load_local_ai_config,
    resolve_default_model_dir,
)
from .evaluate import compare_reports
from .inference_runtime import is_onnx_runtime_available
from .ingestion import RapidOcrEngine, render_page_png
from .provider import (
    ExtractionProvider,
    ExtractionResult,
    FixtureProvider,
    LocalAIProvider,
    PIPELINE_VERSION,
)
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
SAFE_REPORT_PATH = re.compile(r"^[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+){0,2}\.(?:json|md|html|png|svg)$")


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


def _resolve_safe_report_path(reports_dir: Path, report_name: str) -> Path:
    normalized = report_name.replace("\\", "/").strip("/")
    if ".." in normalized or not SAFE_REPORT_PATH.fullmatch(normalized):
        raise StoreError(400, "invalid_report_name", "Invalid report filename.")
    reports_root = reports_dir.resolve()
    path = (reports_root / normalized).resolve()
    try:
        path.relative_to(reports_root)
    except ValueError as exc:
        raise StoreError(400, "invalid_report_name", "Invalid report filename.") from exc
    if not path.is_file():
        raise StoreError(404, "report_not_found", f"Report '{normalized}' not found.")
    return path


def create_app(
    *,
    db_path: Path | str | None = None,
    storage_dir: Path | str | None = None,
    default_provider: str | None = None,
    providers: dict[str, ExtractionProvider] | None = None,
    reports_dir: Path | str | None = None,
    demo_dir: Path | str | None = None,
    models_dir: Path | str | None = None,
    model_dir: Path | str | None = None,
) -> FastAPI:
    """Create a configured FastAPI application instance."""
    root = _project_root()
    data_dir = Path(os.environ.get("INVOICE_INTAKE_DATA_DIR", str(root / "data")))
    resolved_db = Path(db_path or os.environ.get("INVOICE_INTAKE_DB", str(data_dir / "invoice_intake.sqlite3")))
    resolved_storage = Path(storage_dir or os.environ.get("INVOICE_INTAKE_STORAGE_DIR", str(data_dir / "uploads")))
    resolved_reports = Path(reports_dir or root / "reports")
    resolved_demo = Path(demo_dir or root / "demo")
    static_dir = root / "static"

    ai_cfg = load_local_ai_config(root, model_dir_override=model_dir)
    resolved_models_root = Path(models_dir) if models_dir else ai_cfg.models_root
    resolved_model_dir = Path(model_dir) if model_dir else resolve_default_model_dir(ai_cfg)

    store = InvoiceStore(db_path=resolved_db, storage_dir=resolved_storage)
    local_provider = LocalAIProvider(
        model_dir=resolved_model_dir,
        models_root=resolved_models_root,
        ocr_mode=ai_cfg.ocr_mode,
    )
    provider_map: dict[str, ExtractionProvider] = providers or {
        "fixture": FixtureProvider(),
        "local_ai": local_provider,
    }
    configured_default_provider = (
        default_provider or os.environ.get("INVOICE_INTAKE_PROVIDER", "fixture")
    ).strip().lower()

    app = FastAPI(
        title="AI Invoice Intake & Review (Pure-AI Local KIE)",
        description="Offline purchase invoice intake, self-trained ONNX Document AI extraction, Decimal validation, human review, and mock ERP draft creation.",
        version="2.0.0",
    )
    app.state.store = store
    app.state.providers = provider_map
    app.state.default_provider = configured_default_provider
    app.state.reports_dir = resolved_reports
    app.state.demo_dir = resolved_demo
    app.state.models_dir = resolved_models_root
    app.state.page_cache_dir = data_dir / "page_cache"
    app.state.ai_config = ai_cfg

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
        active_provider = app.state.providers.get("local_ai")
        local_ready = bool(
            active_provider is not None
            and hasattr(active_provider, "is_ready")
            and active_provider.is_ready()
            and (is_onnx_runtime_available() or getattr(active_provider, "_fixed_runner", None) is not None)
        )
        active_model_info = (
            inspect_model_dir(active_provider.model_dir)
            if isinstance(active_provider, LocalAIProvider) and active_provider.model_dir is not None
            else None
        )
        return {
            "status": "ok",
            "default_provider": app.state.default_provider,
            "available_providers": list(app.state.providers.keys()),
            "local_ai_ready": local_ready,
            "local_ai_model": getattr(active_provider, "model", None) if active_provider else None,
            "local_ai_architecture": active_model_info.get("architecture") if active_model_info else None,
            "local_ai_license": active_model_info.get("license") if active_model_info else None,
            "ocr_mode": ai_cfg.ocr_mode,
            "ocr_available": RapidOcrEngine.is_available(),
            "onnxruntime_available": is_onnx_runtime_available(),
            "confidence_threshold": ai_cfg.confidence_threshold,
            "pipeline_version": PIPELINE_VERSION,
        }

    @app.get("/api/models")
    async def list_models() -> dict[str, Any]:
        models = list_available_models(app.state.models_dir)
        active_provider = app.state.providers.get("local_ai")
        return {
            "active_model": getattr(active_provider, "model", None) if active_provider else None,
            "models": models,
            "total": len(models),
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

    @app.get("/api/documents/{document_id}/pages/{page}")
    def get_document_page_image(
        document_id: str,
        page: int,
        dpi: int = Query(default=150, ge=72, le=300),
    ) -> Response:
        info = store.get_document_file_info(document_id)
        doc_record = store.get_document(document_id)
        if page < 1 or page > int(doc_record["page_count"]):
            raise StoreError(404, "page_not_found", f"Page {page} does not exist for this document.")
        path = Path(info["storage_path"])
        if not path.exists():
            raise StoreError(404, "stored_file_missing", "Original stored file is missing on disk.")

        cache_dir: Path = app.state.page_cache_dir
        cache_file = cache_dir / f"{doc_record['sha256']}_p{page}_d{dpi}.png"
        if cache_file.is_file():
            png_bytes = cache_file.read_bytes()
        else:
            try:
                png_bytes, _, _ = render_page_png(path.read_bytes(), info["mime_type"], page, dpi=dpi)
                cache_dir.mkdir(parents=True, exist_ok=True)
                cache_file.write_bytes(png_bytes)
            except OSError as exc:
                raise StoreError(500, "page_render_failed", f"Unable to render page: {exc}") from exc
            except Exception as exc:
                raise StoreError(400, "page_render_failed", f"Unable to render page: {exc}") from exc

        return Response(
            content=png_bytes,
            media_type="image/png",
            headers={
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "private, max-age=3600",
            },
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
        if provider_name == "local_ai" and not configured_model:
            configured_model = getattr(provider, "model", None)
        elif provider_name == "fixture" and not configured_model:
            configured_model = "fixture-sim-v1"

        attempt_token, claim_revision, doc_meta = store.claim_extraction(
            document_id,
            expected_revision=req.expected_revision,
            provider=provider_name,
            model=configured_model,
            prompt_version=PIPELINE_VERSION,
            actor=req.actor,
        )
        started = time.monotonic()

        def failure(code: str, message: str, attempts: int) -> ExtractionResult:
            return ExtractionResult(
                ok=False,
                provider=provider_name,
                model=configured_model,
                prompt_version=PIPELINE_VERSION,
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
                extract_kwargs: dict[str, Any] = {
                    "file_bytes": file_bytes,
                    "mime_type": doc_meta["mime_type"],
                    "filename": doc_meta["filename"],
                    "sha256": doc_meta["sha256"],
                    "model_override": req.model,
                }
                if req.ocr_mode is not None:
                    extract_kwargs["ocr_mode"] = req.ocr_mode
                result = provider.extract(**extract_kwargs)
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
            for path in sorted(rdir.rglob("*.json")):
                rel = path.relative_to(rdir).as_posix()
                if not SAFE_REPORT_PATH.fullmatch(rel):
                    continue
                archived = rel.startswith("archived/")
                reports.append(
                    {
                        "name": rel,
                        "size": path.stat().st_size,
                        "archived": archived,
                    }
                )
        return {"reports": reports}

    @app.get("/api/reports/compare")
    async def compare_report_files(
        a: str = Query(..., description="Baseline report relative path under reports/"),
        b: str = Query(..., description="Candidate report relative path under reports/"),
    ) -> JSONResponse:
        path_a = _resolve_safe_report_path(app.state.reports_dir, a)
        path_b = _resolve_safe_report_path(app.state.reports_dir, b)
        if path_a.suffix != ".json" or path_b.suffix != ".json":
            raise StoreError(400, "invalid_report_name", "Only JSON evaluation reports can be compared.")
        data_a = json.loads(path_a.read_text(encoding="utf-8"))
        data_b = json.loads(path_b.read_text(encoding="utf-8"))
        if "metrics" not in data_a or "metrics" not in data_b:
            raise StoreError(400, "not_evaluation_report", "Both files must be evaluation reports with 'metrics'.")
        return JSONResponse(content=compare_reports(data_a, data_b))

    @app.get("/api/reports/{report_name:path}")
    async def get_report(report_name: str) -> Response:
        path = _resolve_safe_report_path(app.state.reports_dir, report_name)
        suffix = path.suffix.lower()
        if suffix == ".json":
            return JSONResponse(content=json.loads(path.read_text(encoding="utf-8")))
        media_map = {
            ".md": "text/markdown; charset=utf-8",
            ".html": "text/html; charset=utf-8",
            ".png": "image/png",
            ".svg": "image/svg+xml",
        }
        return FileResponse(
            path=path,
            media_type=media_map.get(suffix, "application/octet-stream"),
            headers={"X-Content-Type-Options": "nosniff"},
        )

    @app.post("/api/feedback/export")
    def export_feedback(edited_only: bool = Query(default=False)) -> dict[str, Any]:
        samples = store.export_feedback_samples(edited_only=edited_only)
        out_dir = data_dir / "feedback"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_file = out_dir / "approved_feedback.jsonl"
        lines = [json.dumps(item, ensure_ascii=False) for item in samples]
        out_file.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
        return {
            "count": len(samples),
            "edited_count": sum(1 for s in samples if s["was_edited"]),
            "output_path": str(out_file),
            "samples": samples,
        }

    return app


app = create_app()

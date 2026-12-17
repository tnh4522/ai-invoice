"""Extraction providers: deterministic offline FixtureProvider and local ONNX LocalAIProvider."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import threading
import time
from typing import Any, Callable, Protocol

from pydantic import ValidationError

from .inference_runtime import (
    LocalInferenceRunner,
    ModelArtifactError,
    RuntimeDependencyError,
    load_onnx_runner,
)
from .ingestion import OcrEngine, OcrUnavailableError, ingest_document
from .schema import InvoiceExtraction

PIPELINE_VERSION = "pure-ai-kie-v2.0"
# Kept as an alias so existing database/test callers using PROMPT_VERSION continue to import cleanly.
PROMPT_VERSION = PIPELINE_VERSION


@dataclass(frozen=True)
class ExtractionResult:
    """Normalized outcome and observability metadata from an extraction provider call."""

    ok: bool
    provider: str
    model: str | None
    prompt_version: str
    data: InvoiceExtraction | None
    raw_response: str | None
    attempts: int
    latency_ms: int
    input_tokens: int | None = None
    output_tokens: int | None = None
    usage_metadata: dict[str, Any] | None = None
    error_code: str | None = None
    error_message: str | None = None
    retry_usage: tuple[dict[str, Any], ...] = ()
    invalid_prediction: dict[str, Any] | None = None


class ExtractionProvider(Protocol):
    """Protocol implemented by FixtureProvider and LocalAIProvider."""

    name: str

    def extract(
        self,
        *,
        file_bytes: bytes,
        mime_type: str,
        filename: str,
        sha256: str,
        model_override: str | None = None,
        ocr_mode: str | None = None,
    ) -> ExtractionResult:
        ...


def _elapsed_ms(start_ns: int) -> int:
    return max(0, int((time.perf_counter_ns() - start_ns) / 1_000_000))


def _load_catalog_entries(paths: list[Path]) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    by_sha: dict[str, dict[str, Any]] = {}
    by_filename: dict[str, dict[str, Any]] = {}
    for path in paths:
        if not path.exists():
            continue
        payload = json.loads(path.read_text(encoding="utf-8"))
        entries = payload.get("entries", []) if isinstance(payload, dict) else payload
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            sha = entry.get("sha256")
            if isinstance(sha, str) and sha:
                by_sha[sha] = entry
            fname = entry.get("filename")
            if isinstance(fname, str) and fname:
                by_filename[fname] = entry
    return by_sha, by_filename


class FixtureProvider:
    """Offline simulated extraction provider backed by deterministic fixture predictions."""

    name = "fixture"

    def __init__(
        self,
        catalog_paths: list[Path | str] | None = None,
        *,
        entries_by_sha: dict[str, dict[str, Any]] | None = None,
        strict_catalog: bool = False,
        allow_filename_lookup: bool = True,
        prompt_version: str = PIPELINE_VERSION,
    ) -> None:
        if catalog_paths is None:
            root = Path(__file__).resolve().parent.parent
            resolved_paths = [
                root / "dataset" / "fixture_predictions.json",
                root / "demo" / "fixture_predictions.json",
            ]
        else:
            resolved_paths = [Path(p) for p in catalog_paths]

        by_sha, by_filename = _load_catalog_entries(resolved_paths)
        if entries_by_sha:
            by_sha.update(entries_by_sha)
        self.by_sha = by_sha
        self.by_filename = by_filename
        self.strict_catalog = strict_catalog
        self.allow_filename_lookup = allow_filename_lookup
        self.prompt_version = prompt_version

    def extract(
        self,
        *,
        file_bytes: bytes,
        mime_type: str,
        filename: str,
        sha256: str,
        model_override: str | None = None,
        ocr_mode: str | None = None,
    ) -> ExtractionResult:
        _ = (file_bytes, mime_type, ocr_mode)
        start_ns = time.perf_counter_ns()
        entry = self.by_sha.get(sha256)
        if entry is None and self.allow_filename_lookup:
            entry = self.by_filename.get(Path(filename).name)

        if entry is None:
            if self.strict_catalog:
                return ExtractionResult(
                    ok=False,
                    provider=self.name,
                    model=model_override or "fixture-sim-v1",
                    prompt_version=self.prompt_version,
                    data=None,
                    raw_response=None,
                    attempts=1,
                    latency_ms=_elapsed_ms(start_ns),
                    error_code="fixture_not_found",
                    error_message=f"No fixture prediction found for sha256={sha256}.",
                )
            entry = self._fallback_entry(filename=filename, sha256=sha256)

        model_name = str(entry.get("model") or model_override or "fixture-sim-v1")
        if entry.get("error_code"):
            return ExtractionResult(
                ok=False,
                provider=self.name,
                model=model_name,
                prompt_version=self.prompt_version,
                data=None,
                raw_response=entry.get("raw_response"),
                attempts=int(entry.get("attempts") or 1),
                latency_ms=int(entry.get("latency_ms") or _elapsed_ms(start_ns)),
                error_code=str(entry["error_code"]),
                error_message=str(entry.get("error_message") or "Fixture simulated extraction error."),
            )

        raw_prediction = entry.get("prediction")
        raw_text = entry.get("raw_response")
        if raw_text is None and raw_prediction is not None:
            raw_text = json.dumps(raw_prediction, ensure_ascii=False)

        if raw_prediction is None and isinstance(raw_text, str):
            try:
                raw_prediction = json.loads(raw_text)
            except json.JSONDecodeError as exc:
                return ExtractionResult(
                    ok=False,
                    provider=self.name,
                    model=model_name,
                    prompt_version=self.prompt_version,
                    data=None,
                    raw_response=raw_text,
                    attempts=1,
                    latency_ms=int(entry.get("latency_ms") or _elapsed_ms(start_ns)),
                    error_code="invalid_json",
                    error_message=f"Invalid fixture JSON: {exc}",
                )

        try:
            validated = InvoiceExtraction.model_validate(raw_prediction)
        except ValidationError as exc:
            return ExtractionResult(
                ok=False,
                provider=self.name,
                model=model_name,
                prompt_version=self.prompt_version,
                data=None,
                raw_response=raw_text,
                attempts=1,
                latency_ms=int(entry.get("latency_ms") or _elapsed_ms(start_ns)),
                error_code="schema_validation_failed",
                error_message=f"Data does not match strict schema: {exc.errors()}",
            )

        return ExtractionResult(
            ok=True,
            provider=self.name,
            model=model_name,
            prompt_version=self.prompt_version,
            data=validated,
            raw_response=raw_text,
            attempts=1,
            latency_ms=int(entry.get("latency_ms") or _elapsed_ms(start_ns)),
            input_tokens=entry.get("input_tokens"),
            output_tokens=entry.get("output_tokens"),
            usage_metadata=entry.get("usage_metadata"),
        )

    @staticmethod
    def _fallback_entry(*, filename: str, sha256: str) -> dict[str, Any]:
        invoice_suffix = sha256[:6].upper()
        prediction = {
            "document_type": "invoice",
            "supplier_name": "Demo Supply Studio",
            "supplier_tax_id": "DEMO-TAX-001",
            "invoice_number": f"SIM-{invoice_suffix}",
            "invoice_date": "2026-11-01",
            "due_date": "2026-11-30",
            "currency": "USD",
            "subtotal": "240.00",
            "tax_total": "24.00",
            "shipping_total": "10.00",
            "total": "274.00",
            "line_items": [
                {
                    "description": f"Simulated item from {Path(filename).name}",
                    "quantity": "2",
                    "unit_price": "75.00",
                    "line_discount": "0.00",
                    "line_total": "150.00",
                },
                {
                    "description": "Demo service B",
                    "quantity": "3",
                    "unit_price": "35.00",
                    "line_discount": "15.00",
                    "line_total": "90.00",
                },
            ],
            "evidence": [
                {"field": "total", "page": 1, "quote": "Total USD 274.00"},
            ],
        }
        return {"model": "fixture-sim-fallback", "prediction": prediction}


class LocalAIProvider:
    """100% offline extraction provider powered by PyMuPDF/RapidOCR + local ONNX KIE models.

    Never falls back silently to FixtureProvider when weights or OCR dependencies are missing.
    """

    name = "local_ai"

    def __init__(
        self,
        *,
        model_dir: Path | str | None = None,
        models_root: Path | str | None = None,
        ocr_mode: str = "auto",
        dpi: int = 150,
        pipeline_version: str = PIPELINE_VERSION,
        ocr_engine: OcrEngine | None = None,
        runner: LocalInferenceRunner | None = None,
        runner_loader: Callable[[Path | str], LocalInferenceRunner] = load_onnx_runner,
    ) -> None:
        self.model_dir = Path(model_dir) if model_dir else None
        self.models_root = Path(models_root) if models_root else None
        self.ocr_mode = ocr_mode
        self.dpi = dpi
        self.pipeline_version = pipeline_version
        self.prompt_version = pipeline_version
        self.ocr_engine = ocr_engine
        self._fixed_runner = runner
        self._runner_loader = runner_loader
        self._runner_cache: dict[str, LocalInferenceRunner] = {}
        self._lock = threading.Lock()
        self.model = runner.model_id if runner is not None else (self.model_dir.name if self.model_dir else None)

    def _resolve_model_dir(self, model_override: str | None) -> Path | None:
        if model_override:
            candidate = Path(model_override)
            if candidate.is_dir():
                return candidate
            if self.models_root is not None:
                # Prevent directory traversal outside models_root when given a model ID/dir name.
                root_resolved = self.models_root.resolve()
                named = (root_resolved / model_override).resolve()
                if named.parent == root_resolved and named.is_dir():
                    return named
            return candidate
        return self.model_dir

    def _get_runner(self, model_override: str | None) -> LocalInferenceRunner:
        if self._fixed_runner is not None and (not model_override or model_override == self._fixed_runner.model_id):
            return self._fixed_runner
        resolved = self._resolve_model_dir(model_override)
        if resolved is None:
            raise ModelArtifactError(
                "No local AI model configured. Set LOCAL_AI_MODEL_DIR or export a model under artifacts/models/."
            )
        key = str(resolved.resolve())
        with self._lock:
            cached = self._runner_cache.get(key)
            if cached is None:
                cached = self._runner_loader(resolved)
                self._runner_cache[key] = cached
            return cached

    def is_ready(self) -> bool:
        if self._fixed_runner is not None:
            return True
        if self.model_dir is None or not self.model_dir.is_dir():
            return False
        has_onnx = any(p.name != "row_head.onnx" for p in self.model_dir.glob("*.onnx"))
        return has_onnx and (self.model_dir / "config.json").is_file()

    def extract(
        self,
        *,
        file_bytes: bytes,
        mime_type: str,
        filename: str,
        sha256: str,
        model_override: str | None = None,
        ocr_mode: str | None = None,
    ) -> ExtractionResult:
        _ = (filename, sha256)
        start_ns = time.perf_counter_ns()
        effective_ocr = (ocr_mode or self.ocr_mode or "auto").strip().lower()
        requested_label = model_override or self.model

        def fail(code: str, message: str, *, model: str | None = None, attempts: int = 0) -> ExtractionResult:
            return ExtractionResult(
                ok=False,
                provider=self.name,
                model=model or requested_label,
                prompt_version=self.pipeline_version,
                data=None,
                raw_response=None,
                attempts=attempts,
                latency_ms=_elapsed_ms(start_ns),
                error_code=code,
                error_message=message,
            )

        try:
            runner = self._get_runner(model_override)
        except ModelArtifactError as exc:
            return fail("model_not_configured", str(exc), attempts=0)
        except RuntimeDependencyError as exc:
            return fail("runtime_dependency_missing", str(exc), attempts=0)
        except Exception as exc:
            return fail("model_load_failed", f"Failed to load local AI model: {exc}", attempts=0)

        try:
            ingested = ingest_document(
                file_bytes,
                mime_type,
                ocr_mode=effective_ocr,
                dpi=self.dpi,
                ocr_engine=self.ocr_engine,
            )
        except OcrUnavailableError as exc:
            return fail("ocr_engine_unavailable", str(exc), model=runner.model_id, attempts=1)
        except Exception as exc:
            return fail("ingestion_failed", f"Document ingestion failed: {exc}", model=runner.model_id, attempts=1)

        if ingested.total_tokens == 0:
            return fail(
                "empty_document_text",
                "No readable words were extracted from the document.",
                model=runner.model_id,
                attempts=1,
            )

        try:
            pred = runner.predict(ingested)
        except Exception as exc:
            return fail("inference_failed", f"Local AI inference failed: {exc}", model=runner.model_id, attempts=1)

        payload_dict = pred.extraction.model_dump()
        diagnostics: dict[str, Any] = {
            "engine": "onnxruntime",
            "architecture": pred.architecture,
            "model_id": pred.model_id,
            "model_sha256": pred.model_sha256,
            "quantization": pred.quantization,
            "row_grouping_mode": pred.row_grouping_mode,
            "ocr_mode": ingested.ocr_mode,
            "ocr_engine": ingested.ocr_engine,
            "page_sources": ingested.page_sources,
            "total_word_tokens": ingested.total_tokens,
            "stage_latency_ms": {
                "ingestion": ingested.ingestion_ms,
                "inference": pred.inference_ms,
                "postprocess": pred.postprocess_ms,
            },
            "document_type_probs": pred.document_type_probs,
            "field_confidences": pred.field_confidences,
            "mean_field_confidence": round(
                sum(pred.field_confidences.values()) / max(1, len(pred.field_confidences)), 4
            ),
            "min_field_confidence": round(
                min(pred.field_confidences.values()), 4
            ) if pred.field_confidences else None,
        }

        return ExtractionResult(
            ok=True,
            provider=self.name,
            model=pred.model_id,
            prompt_version=self.pipeline_version,
            data=pred.extraction,
            raw_response=json.dumps(payload_dict, ensure_ascii=False),
            attempts=1,
            latency_ms=_elapsed_ms(start_ns),
            input_tokens=ingested.total_tokens,
            output_tokens=sum(len(tags) for tags in pred.page_tag_ids),
            usage_metadata=diagnostics,
        )

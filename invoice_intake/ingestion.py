"""Hybrid document ingestion: PyMuPDF digital PDF words + RapidOCR for images/scans."""

from __future__ import annotations

from dataclasses import dataclass
import io
import re
import statistics
import time
from typing import Any, Literal, Protocol

from PIL import Image, ImageOps
import pymupdf

from .config import SUPPORTED_OCR_MODES

TokenSource = Literal["pdf_text", "ocr"]
MIN_DIGITAL_PDF_TOKENS = 5
DEFAULT_RENDER_DPI = 150


class OcrUnavailableError(RuntimeError):
    """Raised when OCR is required but no OCR engine (e.g. rapidocr-onnxruntime) is installed."""


@dataclass(frozen=True)
class WordToken:
    """Single word token with integer bounding box normalized to [0, 1000]."""

    text: str
    bbox: tuple[int, int, int, int]
    confidence: float
    source: TokenSource

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "bbox": list(self.bbox),
            "confidence": round(float(self.confidence), 4),
            "source": self.source,
        }


@dataclass(frozen=True)
class IngestedPage:
    """Normalized word tokens and pixel dimensions for one 1-based document page."""

    page: int
    width: int
    height: int
    tokens: list[WordToken]
    source: Literal["pdf_text", "ocr", "empty"]

    def to_dict(self) -> dict[str, Any]:
        return {
            "page": self.page,
            "width": self.width,
            "height": self.height,
            "source": self.source,
            "tokens": [tok.to_dict() for tok in self.tokens],
        }


@dataclass(frozen=True)
class IngestedDocument:
    """Complete multi-page ingestion result."""

    pages: list[IngestedPage]
    ocr_mode: str
    ocr_engine: str | None
    ingestion_ms: int
    dpi: int

    @property
    def total_tokens(self) -> int:
        return sum(len(p.tokens) for p in self.pages)

    @property
    def page_sources(self) -> list[str]:
        return [p.source for p in self.pages]


class OcrEngine(Protocol):
    """Protocol returning word-level tokens in normalized [0, 1000] coordinates from an RGB image."""

    name: str

    def recognize(self, image: Image.Image) -> list[WordToken]:
        ...


def normalize_bbox(
    x0: float, y0: float, x1: float, y1: float, width: float, height: float
) -> tuple[int, int, int, int]:
    """Clamp and scale pixel/point coordinates into integer [0, 1000] coordinates."""
    if width <= 0 or height <= 0:
        return (0, 0, 0, 0)
    nx0 = max(0, min(1000, int(round((x0 / width) * 1000.0))))
    ny0 = max(0, min(1000, int(round((y0 / height) * 1000.0))))
    nx1 = max(0, min(1000, int(round((x1 / width) * 1000.0))))
    ny1 = max(0, min(1000, int(round((y1 / height) * 1000.0))))
    if nx1 < nx0:
        nx0, nx1 = nx1, nx0
    if ny1 < ny0:
        ny0, ny1 = ny1, ny0
    return (nx0, ny0, nx1, ny1)


_OCR_FULLWIDTH_TABLE = str.maketrans(
    {
        "，": ",",
        "：": ":",
        "；": ";",
        "（": "(",
        "）": ")",
        "＄": "$",
        "－": "-",
        "\u00a0": " ",
    }
)
_OCR_MONTH_DAY_RE = re.compile(
    r"^(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec|"
    r"January|February|March|April|June|July|August|September|October|November|December)"
    r"(\d{1,2}(?:,|(?:\b.*))?)$"
)
_OCR_STREET_NUM_RE = re.compile(r"^(\d{1,5})([A-Z][a-z]{2,}.*)$")
_OCR_SPLIT_PATTERNS: tuple[re.Pattern[str], ...] = (
    # Colon followed by value (keep HH:MM timestamps intact).
    re.compile(r"(?<=[^0-9]:)(?=\S)"),
    re.compile(r"(?<=:)(?=[A-Za-z$€£¥])"),
    # Glued currency code + amount: USD233.15, USD0.00, USD$12.00
    re.compile(r"(?<=(?:USD|EUR|GBP|CAD|AUD|JPY|CHF|VND))(?=[$€£¥]?\d)"),
    # Glued label/word + currency symbol + amount: Total$233.15
    re.compile(r"(?<=[A-Za-z])(?=[$€£¥]\d)"),
    # Comma before 4-digit year or alphabetic token (preserves 1,250.00).
    re.compile(r"(?<=,)(?=(?:19|20)\d{2}\b)"),
    re.compile(r"(?<=,)(?=[A-Za-z])"),
    # CamelCase space drop from PP-OCRv4 on English words (preserves iPhone/McDonald/USB-C/NVMe).
    re.compile(r"(?<=[a-z]{2})(?=[A-Z])"),
)


def _split_ocr_segment_spans(segment: str, base_offset: int) -> list[tuple[int, int, str]]:
    """Split one whitespace-delimited OCR token at clear space-drop boundaries, preserving char spans."""
    spans: list[tuple[int, int, str]] = [(0, len(segment), segment)]
    for pattern in _OCR_SPLIT_PATTERNS:
        next_spans: list[tuple[int, int, str]] = []
        for s_start, s_end, s_text in spans:
            cuts = [m.start() for m in pattern.finditer(s_text) if 0 < m.start() < len(s_text)]
            if not cuts:
                next_spans.append((s_start, s_end, s_text))
                continue
            prev = 0
            for cut in cuts:
                piece = s_text[prev:cut]
                if piece:
                    next_spans.append((s_start + prev, s_start + cut, piece))
                prev = cut
            tail = s_text[prev:]
            if tail:
                next_spans.append((s_start + prev, s_end, tail))
        spans = next_spans

    # Variable-width prefix splits: Month+Day ("Nov03," -> "Nov", "03,") and StreetNum+Name ("88Pier" -> "88", "Pier")
    final_spans: list[tuple[int, int, str]] = []
    for s_start, s_end, s_text in spans:
        m = _OCR_MONTH_DAY_RE.match(s_text) or _OCR_STREET_NUM_RE.match(s_text)
        if m:
            split_at = len(m.group(1))
            final_spans.append((s_start, s_start + split_at, m.group(1)))
            final_spans.append((s_start + split_at, s_end, m.group(2)))
        else:
            final_spans.append((s_start, s_end, s_text))
    return [(base_offset + a, base_offset + b, txt) for a, b, txt in final_spans if txt]


def split_line_to_words(
    text: str,
    bbox_norm: tuple[int, int, int, int],
    confidence: float,
    source: TokenSource = "ocr",
) -> list[WordToken]:
    """Split a multi-word OCR/PDF line box proportionally by character offset into word boxes."""
    cleaned = text.translate(_OCR_FULLWIDTH_TABLE).strip() if source == "ocr" else text.strip()
    if not cleaned:
        return []

    raw_spans: list[tuple[int, int, str]] = []
    for match in re.finditer(r"\S+", cleaned):
        seg = match.group(0)
        if source == "ocr":
            raw_spans.extend(_split_ocr_segment_spans(seg, match.start()))
        else:
            raw_spans.append((match.start(), match.end(), seg))

    if len(raw_spans) == 1:
        return [WordToken(text=raw_spans[0][2], bbox=bbox_norm, confidence=confidence, source=source)]

    x0, y0, x1, y1 = bbox_norm
    span = max(0, x1 - x0)
    total_chars = max(1, len(cleaned))
    tokens: list[WordToken] = []
    for start_idx, end_idx, word in raw_spans:
        start_frac = start_idx / total_chars
        end_frac = end_idx / total_chars
        wx0 = max(x0, min(x1, int(round(x0 + start_frac * span))))
        wx1 = max(wx0, min(x1, int(round(x0 + end_frac * span))))
        tokens.append(WordToken(text=word, bbox=(wx0, y0, wx1, y1), confidence=confidence, source=source))
    return tokens


def sort_reading_order(tokens: list[WordToken]) -> list[WordToken]:
    """Sort tokens into visual top-to-bottom, left-to-right reading order using line clustering."""
    if len(tokens) <= 1:
        return list(tokens)
    heights = [max(1, tok.bbox[3] - tok.bbox[1]) for tok in tokens]
    line_tol = max(4.0, 0.55 * statistics.median(heights))

    indexed = sorted(
        tokens,
        key=lambda t: ((t.bbox[1] + t.bbox[3]) * 0.5, t.bbox[0]),
    )
    lines: list[tuple[float, list[WordToken]]] = []
    for tok in indexed:
        yc = (tok.bbox[1] + tok.bbox[3]) * 0.5
        if not lines or abs(yc - lines[-1][0]) > line_tol:
            lines.append((yc, [tok]))
        else:
            prev_yc, bucket = lines[-1]
            bucket.append(tok)
            new_yc = (prev_yc * (len(bucket) - 1) + yc) / len(bucket)
            lines[-1] = (new_yc, bucket)

    ordered: list[WordToken] = []
    for _, bucket in lines:
        bucket.sort(key=lambda t: (t.bbox[0], t.bbox[1]))
        ordered.extend(bucket)
    return ordered


class RapidOcrEngine:
    """Lazy wrapper around rapidocr-onnxruntime returning word-level normalized tokens."""

    name = "rapidocr-onnxruntime"

    def __init__(self) -> None:
        self._engine: Any = None

    def _ensure_loaded(self) -> Any:
        if self._engine is not None:
            return self._engine
        try:
            from rapidocr_onnxruntime import RapidOCR
        except ImportError as exc:
            raise OcrUnavailableError(
                "rapidocr-onnxruntime is not installed. Install with: pip install -r requirements-inference.txt"
            ) from exc
        self._engine = RapidOCR()
        return self._engine

    @staticmethod
    def is_available() -> bool:
        try:
            import importlib.util

            return importlib.util.find_spec("rapidocr_onnxruntime") is not None
        except Exception:
            return False

    def recognize(self, image: Image.Image) -> list[WordToken]:
        engine = self._ensure_loaded()
        try:
            import numpy as np
        except ImportError as exc:
            raise OcrUnavailableError("numpy is required for RapidOCR ingestion.") from exc

        rgb = image.convert("RGB")
        width, height = rgb.size
        result, _elapse = engine(np.array(rgb))
        if not result:
            return []

        tokens: list[WordToken] = []
        for item in result:
            if not item or len(item) < 3:
                continue
            polygon, text, score = item[0], item[1], item[2]
            if not isinstance(text, str) or not text.strip():
                continue
            try:
                xs = [float(pt[0]) for pt in polygon]
                ys = [float(pt[1]) for pt in polygon]
            except (TypeError, ValueError, IndexError):
                continue
            conf = float(score) if isinstance(score, (int, float)) else 0.0
            conf = max(0.0, min(1.0, conf))
            bbox_norm = normalize_bbox(min(xs), min(ys), max(xs), max(ys), width, height)
            tokens.extend(split_line_to_words(text, bbox_norm, conf, source="ocr"))
        return sort_reading_order(tokens)


_DEFAULT_OCR_ENGINE: RapidOcrEngine | None = None


def get_default_ocr_engine() -> RapidOcrEngine:
    global _DEFAULT_OCR_ENGINE
    if _DEFAULT_OCR_ENGINE is None:
        _DEFAULT_OCR_ENGINE = RapidOcrEngine()
    return _DEFAULT_OCR_ENGINE


def _pdf_page_to_pil(page: pymupdf.Page, dpi: int) -> Image.Image:
    zoom = dpi / 72.0
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def render_page_png(
    file_bytes: bytes,
    mime_type: str,
    page: int,
    *,
    dpi: int = DEFAULT_RENDER_DPI,
) -> tuple[bytes, int, int]:
    """Render a 1-based page from a PDF/PNG/JPEG into PNG bytes plus (width, height)."""
    if page < 1:
        raise ValueError("Page number must be >= 1.")
    if mime_type == "application/pdf":
        doc = pymupdf.open(stream=file_bytes, filetype="pdf")
        try:
            if page > doc.page_count:
                raise IndexError(f"Page {page} out of range (document has {doc.page_count} pages).")
            img = _pdf_page_to_pil(doc[page - 1], dpi=dpi)
        finally:
            doc.close()
    else:
        if page != 1:
            raise IndexError(f"Page {page} out of range (image document has 1 page).")
        with Image.open(io.BytesIO(file_bytes)) as opened:
            img = ImageOps.exif_transpose(opened).convert("RGB")

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue(), img.width, img.height


def _extract_pdf_digital_words(page: pymupdf.Page) -> list[WordToken]:
    rect = page.rect
    width, height = float(rect.width), float(rect.height)
    raw_words = page.get_text("words", sort=True)
    tokens: list[WordToken] = []
    for entry in raw_words:
        if len(entry) < 5:
            continue
        x0, y0, x1, y1, text = entry[0], entry[1], entry[2], entry[3], entry[4]
        if not isinstance(text, str) or not text.strip():
            continue
        bbox_norm = normalize_bbox(float(x0), float(y0), float(x1), float(y1), width, height)
        tokens.extend(split_line_to_words(text, bbox_norm, confidence=1.0, source="pdf_text"))
    return sort_reading_order(tokens)


def _has_meaningful_alnum_tokens(tokens: list[WordToken]) -> bool:
    alnum_count = sum(1 for tok in tokens if any(ch.isalnum() for ch in tok.text))
    return alnum_count >= MIN_DIGITAL_PDF_TOKENS


def ingest_document(
    file_bytes: bytes,
    mime_type: str,
    *,
    ocr_mode: str = "auto",
    dpi: int = DEFAULT_RENDER_DPI,
    ocr_engine: OcrEngine | None = None,
) -> IngestedDocument:
    """Extract normalized word tokens and bounding boxes from PDF, PNG, or JPEG bytes."""
    mode = ocr_mode.strip().lower()
    if mode not in SUPPORTED_OCR_MODES:
        raise ValueError(f"Unsupported ocr_mode '{ocr_mode}'.")

    started = time.perf_counter_ns()
    used_engine_name: str | None = None
    pages: list[IngestedPage] = []

    def run_ocr(img: Image.Image) -> list[WordToken]:
        nonlocal used_engine_name
        engine = ocr_engine if ocr_engine is not None else get_default_ocr_engine()
        used_engine_name = getattr(engine, "name", type(engine).__name__)
        return sort_reading_order(engine.recognize(img))

    if mime_type == "application/pdf":
        doc = pymupdf.open(stream=file_bytes, filetype="pdf")
        try:
            for idx in range(doc.page_count):
                pdf_page = doc[idx]
                page_num = idx + 1
                if mode == "auto":
                    digital_tokens = _extract_pdf_digital_words(pdf_page)
                    if _has_meaningful_alnum_tokens(digital_tokens):
                        pages.append(
                            IngestedPage(
                                page=page_num,
                                width=int(round(pdf_page.rect.width)),
                                height=int(round(pdf_page.rect.height)),
                                tokens=digital_tokens,
                                source="pdf_text",
                            )
                        )
                        continue
                img = _pdf_page_to_pil(pdf_page, dpi=dpi)
                ocr_tokens = run_ocr(img)
                pages.append(
                    IngestedPage(
                        page=page_num,
                        width=img.width,
                        height=img.height,
                        tokens=ocr_tokens,
                        source="ocr" if ocr_tokens else "empty",
                    )
                )
        finally:
            doc.close()
    else:
        with Image.open(io.BytesIO(file_bytes)) as opened:
            img = ImageOps.exif_transpose(opened).convert("RGB")
        ocr_tokens = run_ocr(img)
        pages.append(
            IngestedPage(
                page=1,
                width=img.width,
                height=img.height,
                tokens=ocr_tokens,
                source="ocr" if ocr_tokens else "empty",
            )
        )

    elapsed_ms = max(0, int((time.perf_counter_ns() - started) / 1_000_000))
    return IngestedDocument(
        pages=pages,
        ocr_mode=mode,
        ocr_engine=used_engine_name,
        ingestion_ms=elapsed_ms,
        dpi=dpi,
    )

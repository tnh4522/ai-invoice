"""Local runtime configuration loaded from process environment and optional .env file."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
from typing import Any

SUPPORTED_OCR_MODES = ("auto", "force")
ALLOWED_ENV_KEYS = frozenset(
    {
        "LOCAL_AI_MODEL_DIR",
        "LOCAL_AI_OCR_MODE",
        "LOCAL_AI_CONFIDENCE_THRESHOLD",
        "INVOICE_INTAKE_PROVIDER",
        "INVOICE_INTAKE_DATA_DIR",
        "INVOICE_INTAKE_MODELS_DIR",
        "INVOICE_INTAKE_HOST",
        "INVOICE_INTAKE_PORT",
    }
)


def _read_dotenv(root: Path) -> dict[str, str]:
    settings: dict[str, str] = {}
    env_file = root / ".env"
    if not env_file.is_file():
        return settings
    for line in env_file.read_text(encoding="utf-8-sig").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        name, _, value = stripped.partition("=")
        name = name.strip()
        if name in ALLOWED_ENV_KEYS:
            settings[name] = value.strip().strip("\"'")
    return settings


def _resolve_path(root: Path, raw: str) -> Path:
    path = Path(raw)
    return path if path.is_absolute() else (root / path)


@dataclass(frozen=True)
class LocalAIConfig:
    """Resolved settings for local ONNX Runtime invoice extraction."""

    model_dir: Path | None
    models_root: Path
    ocr_mode: str = "auto"
    confidence_threshold: float = 0.80


def load_local_ai_config(
    root: Path,
    *,
    model_dir_override: Path | str | None = None,
    ocr_mode_override: str | None = None,
    confidence_threshold_override: float | None = None,
) -> LocalAIConfig:
    """Load local AI configuration; process environment variables override .env."""
    dotenv = _read_dotenv(root)

    def get_val(key: str, default: str = "") -> str:
        return os.environ.get(key, dotenv.get(key, default)).strip()

    models_root = _resolve_path(root, get_val("INVOICE_INTAKE_MODELS_DIR", "artifacts/models"))

    raw_model_dir = str(model_dir_override).strip() if model_dir_override is not None else get_val(
        "LOCAL_AI_MODEL_DIR", ""
    )
    model_dir = _resolve_path(root, raw_model_dir) if raw_model_dir else None

    ocr_mode = (ocr_mode_override or get_val("LOCAL_AI_OCR_MODE", "auto")).strip().lower()
    if ocr_mode not in SUPPORTED_OCR_MODES:
        raise ValueError(
            f"Unsupported OCR mode '{ocr_mode}'. Choose one of: {', '.join(SUPPORTED_OCR_MODES)}."
        )

    if confidence_threshold_override is not None:
        threshold = float(confidence_threshold_override)
    else:
        raw_thresh = get_val("LOCAL_AI_CONFIDENCE_THRESHOLD", "0.80")
        try:
            threshold = float(raw_thresh) if raw_thresh else 0.80
        except ValueError as exc:
            raise ValueError("LOCAL_AI_CONFIDENCE_THRESHOLD must be a float between 0 and 1.") from exc
    if not (0.0 <= threshold <= 1.0):
        raise ValueError("LOCAL_AI_CONFIDENCE_THRESHOLD must be between 0.0 and 1.0.")

    return LocalAIConfig(
        model_dir=model_dir,
        models_root=models_root,
        ocr_mode=ocr_mode,
        confidence_threshold=threshold,
    )


def inspect_model_dir(model_dir: Path) -> dict[str, Any]:
    """Return metadata and readiness for one exported model directory."""
    card_path = model_dir / "model_card.json"
    config_path = model_dir / "config.json"
    onnx_files = sorted(p.name for p in model_dir.glob("*.onnx")) if model_dir.is_dir() else []
    card: dict[str, Any] = {}
    if card_path.is_file():
        try:
            parsed = json.loads(card_path.read_text(encoding="utf-8"))
            if isinstance(parsed, dict):
                card = parsed
        except (OSError, json.JSONDecodeError):
            card = {}
    config: dict[str, Any] = {}
    if config_path.is_file():
        try:
            parsed = json.loads(config_path.read_text(encoding="utf-8"))
            if isinstance(parsed, dict):
                config = parsed
        except (OSError, json.JSONDecodeError):
            config = {}

    has_weights = bool(onnx_files) or (model_dir / "model.pt").is_file()
    ready = model_dir.is_dir() and has_weights and (bool(config) or bool(card))
    return {
        "id": card.get("model_id") or model_dir.name,
        "dir_name": model_dir.name,
        "path": str(model_dir),
        "ready": ready,
        "has_weights": has_weights,
        "onnx_files": onnx_files,
        "architecture": card.get("architecture") or config.get("architecture"),
        "backbone": card.get("backbone") or config.get("backbone"),
        "license": card.get("license"),
        "commercial_safe": card.get("commercial_safe"),
        "model_card": card or None,
    }


def list_available_models(models_root: Path) -> list[dict[str, Any]]:
    """List subdirectories under models_root containing model artifacts or model cards."""
    if not models_root.is_dir():
        return []
    entries: list[dict[str, Any]] = []
    for child in sorted(models_root.iterdir()):
        if not child.is_dir() or child.name.startswith("."):
            continue
        info = inspect_model_dir(child)
        if info["has_weights"] or info["model_card"] is not None:
            entries.append(info)
    return entries


def resolve_default_model_dir(config: LocalAIConfig) -> Path | None:
    """Resolve the active model directory if explicitly configured or pick the highest-priority ready model."""
    if config.model_dir is not None:
        return config.model_dir
    active = config.models_root / "active"
    if active.is_dir() and inspect_model_dir(active)["ready"]:
        return active
    candidates = [c for c in list_available_models(config.models_root) if c["ready"]]
    if not candidates:
        return None

    def _priority(item: dict[str, Any]) -> tuple[int, int, str]:
        safe_rank = 0 if item.get("commercial_safe") is not False else 1
        arch = str(item.get("architecture") or "").lower()
        arch_rank = 0 if "lilt" in arch else (1 if "layoutlm" in arch else 2)
        return (safe_rank, arch_rank, str(item.get("dir_name") or ""))

    candidates.sort(key=_priority)
    return Path(candidates[0]["path"])

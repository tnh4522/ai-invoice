"""Select one Gemini credential without putting its value on the command line."""

import os
from pathlib import Path
import re


def gemini_config(
    root: Path, model_override: str | None = None, key_index: int | None = None,
) -> tuple[str, str]:
    settings = {}
    env_file = root / ".env"
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8-sig").splitlines():
            name, separator, value = line.partition("=")
            name = name.strip()
            if separator and re.fullmatch(r"GEMINI_(MODEL|KEY_INDEX|API_KEY(?:_[1-9][0-9]*)?)", name):
                settings[name] = value.strip().strip("\"'")

    def value_for(name: str) -> str:
        return os.environ.get(name, settings.get(name, "")).strip()

    index = str(key_index) if key_index is not None else value_for("GEMINI_KEY_INDEX")
    if index:
        if not re.fullmatch(r"[1-9][0-9]*", index):
            raise ValueError("GEMINI_KEY_INDEX must be a positive integer.")
        key = value_for("GEMINI_API_KEY_" + index)
    else:
        key = value_for("GEMINI_API_KEY")
        if not key and "GEMINI_API_KEY" not in os.environ:
            key = value_for("GEMINI_API_KEY_1")
    return key, (model_override or value_for("GEMINI_MODEL")).strip()

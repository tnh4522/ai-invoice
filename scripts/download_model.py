"""Download an exported ONNX model archive and verify its SHA-256 checksum."""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import sys
import urllib.request
import zipfile


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Download and verify a pre-exported ONNX model archive.")
    parser.add_argument("--url", type=str, required=True, help="Direct HTTPS URL to the model .zip archive.")
    parser.add_argument("--sha256", type=str, default=None, help="Expected SHA-256 hex digest of the .zip archive.")
    parser.add_argument("--dest", type=str, default=".", help="Extraction target directory (defaults to repo root).")
    args = parser.parse_args(argv)

    dest = Path(args.dest).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    tmp_zip = dest / ".model_download.zip"
    try:
        print(f"Downloading {args.url} ...", file=sys.stderr)
        urllib.request.urlretrieve(args.url, tmp_zip)
        digest = _sha256(tmp_zip)
        print(f"Downloaded SHA-256: {digest}", file=sys.stderr)
        if args.sha256 and digest.lower() != args.sha256.strip().lower():
            raise ValueError(f"Checksum mismatch: expected {args.sha256}, got {digest}")
        with zipfile.ZipFile(tmp_zip, "r") as zf:
            for member in zf.namelist():
                target = (dest / member).resolve()
                target.relative_to(dest)
            zf.extractall(dest)
        print(f"Extracted model archive into {dest}", file=sys.stderr)
    finally:
        if tmp_zip.exists():
            tmp_zip.unlink()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Run Playwright against a fixture-only server with a disposable database."""

import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    cli = ROOT / "node_modules" / "@playwright" / "test" / "cli.js"
    if not cli.is_file():
        sys.exit("Install the browser test dependencies first with npm ci.")

    with TemporaryDirectory(prefix="invoice-e2e-") as data_dir:
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]

        env = {
            **os.environ,
            "INVOICE_E2E_PYTHON": sys.executable,
            "INVOICE_INTAKE_HOST": "127.0.0.1",
            "INVOICE_INTAKE_PORT": str(port),
            "INVOICE_INTAKE_DATA_DIR": data_dir,
            "INVOICE_INTAKE_DB": str(Path(data_dir) / "invoice_intake.sqlite3"),
            "INVOICE_INTAKE_STORAGE_DIR": str(Path(data_dir) / "uploads"),
            "INVOICE_INTAKE_PROVIDER": "fixture",
            "GEMINI_API_KEY": "",
            "GEMINI_KEY_INDEX": "",
            "GEMINI_MODEL": "",
            "PYTHONIOENCODING": "utf-8",
        }
        return subprocess.run(
            ["node", str(cli), "test", *sys.argv[1:]], cwd=ROOT, env=env
        ).returncode


if __name__ == "__main__":
    sys.exit(main())

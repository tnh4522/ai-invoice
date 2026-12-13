"""CLI entrypoint for launching the AI Invoice Intake & Review server."""

from __future__ import annotations

import os

import uvicorn


def main() -> None:
    host = os.environ.get("INVOICE_INTAKE_HOST", "127.0.0.1")
    port = int(os.environ.get("INVOICE_INTAKE_PORT", "8000"))
    uvicorn.run("invoice_intake.api:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    main()

"""SQLite persistence, optimistic revision workflow, audit trail, and mock ERP drafts."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
from typing import Any, Iterator
from uuid import uuid4

from .provider import ExtractionResult
from .schema import InvoiceExtraction
from .validation import compute_business_key, validate_invoice


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class StoreError(Exception):
    """Domain/workflow error carrying HTTP status code and machine-readable code."""

    def __init__(
        self,
        status_code: int,
        code: str,
        detail: str,
        extra: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.code = code
        self.detail = detail
        self.extra = extra or {}


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    filename TEXT NOT NULL,
    sha256 TEXT NOT NULL UNIQUE,
    storage_path TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    byte_size INTEGER NOT NULL,
    page_count INTEGER NOT NULL,
    width INTEGER,
    height INTEGER,
    status TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1,
    active_attempt_id TEXT,
    active_processing_revision INTEGER,
    original_data_json TEXT,
    current_data_json TEXT,
    issues_json TEXT NOT NULL DEFAULT '[]',
    approved_business_key TEXT UNIQUE,
    approved_at TEXT,
    approved_by TEXT,
    rejected_reason TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS extraction_runs (
    id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES documents(id),
    attempt_token TEXT NOT NULL UNIQUE,
    claim_revision INTEGER NOT NULL,
    provider TEXT NOT NULL,
    model TEXT,
    prompt_version TEXT,
    status TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 1,
    latency_ms INTEGER,
    input_tokens INTEGER,
    output_tokens INTEGER,
    usage_metadata_json TEXT,
    extracted_data_json TEXT,
    raw_response TEXT,
    error_code TEXT,
    error_message TEXT,
    created_at TEXT NOT NULL,
    completed_at TEXT
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id TEXT NOT NULL REFERENCES documents(id),
    event TEXT NOT NULL,
    actor TEXT NOT NULL,
    reason TEXT,
    revision INTEGER NOT NULL,
    before_json TEXT,
    after_json TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS erp_drafts (
    id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL UNIQUE REFERENCES documents(id),
    business_key TEXT NOT NULL UNIQUE,
    export_revision INTEGER NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_documents_updated_at ON documents(updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_extraction_runs_doc ON extraction_runs(document_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_audit_log_doc ON audit_log(document_id, id ASC);
"""


class InvoiceStore:
    """SQLite store enforcing short BEGIN IMMEDIATE transactions and workflow invariants."""

    def __init__(self, db_path: Path | str, storage_dir: Path | str) -> None:
        self.db_path = Path(db_path)
        self.storage_dir = Path(storage_dir)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA busy_timeout = 5000")
        return conn

    @contextmanager
    def _write_tx(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.execute("COMMIT")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    @contextmanager
    def _read_conn(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        conn = self._connect()
        try:
            conn.executescript(SCHEMA_SQL)
        finally:
            conn.close()

    def _insert_audit_log(
        self,
        conn: sqlite3.Connection,
        *,
        document_id: str,
        event: str,
        actor: str,
        reason: str | None,
        revision: int,
        before_json: str | None = None,
        after_json: str | None = None,
        created_at: str | None = None,
    ) -> None:
        conn.execute(
            """
            INSERT INTO audit_log (
                document_id, event, actor, reason, revision, before_json, after_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                document_id,
                event,
                actor,
                reason,
                revision,
                before_json,
                after_json,
                created_at or _utc_now(),
            ),
        )

    @staticmethod
    def _parse_json_or_none(raw: str | None) -> Any:
        if raw is None:
            return None
        return json.loads(raw)

    def _row_to_document_dict(
        self,
        conn: sqlite3.Connection,
        row: sqlite3.Row,
        *,
        include_history: bool = True,
    ) -> dict[str, Any]:
        original_data = self._parse_json_or_none(row["original_data_json"])
        current_data = self._parse_json_or_none(row["current_data_json"])
        issues = self._parse_json_or_none(row["issues_json"]) or []

        business_key: str | None = row["approved_business_key"]
        if business_key is None and current_data is not None:
            try:
                parsed_current = InvoiceExtraction.model_validate(current_data)
                business_key = compute_business_key(parsed_current)
            except Exception:
                business_key = None

        if row["status"] == "needs_review" and business_key is not None:
            conflict_id = self._find_approved_conflict(
                conn,
                business_key=business_key,
                exclude_document_id=row["id"],
            )
            if conflict_id is not None and not any(
                i.get("code") == "duplicate_business_key" for i in issues
            ):
                issues = [
                    *issues,
                    {
                        "severity": "error",
                        "code": "duplicate_business_key",
                        "field": "invoice_number",
                        "message": (
                            f"Business key ({business_key}) conflicts with approved document {conflict_id}."
                        ),
                    },
                ]

        doc: dict[str, Any] = {
            "id": row["id"],
            "filename": row["filename"],
            "sha256": row["sha256"],
            "mime_type": row["mime_type"],
            "byte_size": row["byte_size"],
            "page_count": row["page_count"],
            "width": row["width"],
            "height": row["height"],
            "status": row["status"],
            "revision": row["revision"],
            "active_attempt_id": row["active_attempt_id"],
            "original_data": original_data,
            "current_data": current_data,
            "issues": issues,
            "blocking_error_count": sum(1 for i in issues if i.get("severity") == "error"),
            "warning_count": sum(1 for i in issues if i.get("severity") == "warning"),
            "business_key": business_key,
            "approved_business_key": row["approved_business_key"],
            "approved_at": row["approved_at"],
            "approved_by": row["approved_by"],
            "rejected_reason": row["rejected_reason"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

        if include_history:
            runs_rows = conn.execute(
                "SELECT * FROM extraction_runs WHERE document_id = ? ORDER BY created_at DESC",
                (row["id"],),
            ).fetchall()
            doc["extraction_runs"] = [
                {
                    "id": r["id"],
                    "attempt_token": r["attempt_token"],
                    "claim_revision": r["claim_revision"],
                    "provider": r["provider"],
                    "model": r["model"],
                    "prompt_version": r["prompt_version"],
                    "status": r["status"],
                    "attempts": r["attempts"],
                    "latency_ms": r["latency_ms"],
                    "input_tokens": r["input_tokens"],
                    "output_tokens": r["output_tokens"],
                    "usage_metadata": self._parse_json_or_none(r["usage_metadata_json"]),
                    "extracted_data": self._parse_json_or_none(r["extracted_data_json"]),
                    "raw_response": r["raw_response"],
                    "error_code": r["error_code"],
                    "error_message": r["error_message"],
                    "created_at": r["created_at"],
                    "completed_at": r["completed_at"],
                }
                for r in runs_rows
            ]

            audit_rows = conn.execute(
                "SELECT * FROM audit_log WHERE document_id = ? ORDER BY id ASC",
                (row["id"],),
            ).fetchall()
            doc["audit_log"] = [
                {
                    "id": a["id"],
                    "event": a["event"],
                    "actor": a["actor"],
                    "reason": a["reason"],
                    "revision": a["revision"],
                    "before": self._parse_json_or_none(a["before_json"]),
                    "after": self._parse_json_or_none(a["after_json"]),
                    "created_at": a["created_at"],
                }
                for a in audit_rows
            ]

            draft_row = conn.execute(
                "SELECT * FROM erp_drafts WHERE document_id = ?",
                (row["id"],),
            ).fetchone()
            doc["erp_draft"] = self._row_to_draft_dict(draft_row) if draft_row else None

        return doc

    def _row_to_draft_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "document_id": row["document_id"],
            "business_key": row["business_key"],
            "export_revision": row["export_revision"],
            "payload": json.loads(row["payload_json"]),
            "created_at": row["created_at"],
        }

    def _get_doc_row_or_404(self, conn: sqlite3.Connection, document_id: str) -> sqlite3.Row:
        row = conn.execute("SELECT * FROM documents WHERE id = ?", (document_id,)).fetchone()
        if row is None:
            raise StoreError(404, "document_not_found", f"Document '{document_id}' not found.")
        return row

    def _find_approved_conflict(
        self,
        conn: sqlite3.Connection,
        *,
        business_key: str | None,
        exclude_document_id: str,
    ) -> str | None:
        if not business_key:
            return None
        row = conn.execute(
            "SELECT id FROM documents WHERE approved_business_key = ? AND id != ?",
            (business_key, exclude_document_id),
        ).fetchone()
        return str(row["id"]) if row is not None else None

    def _persist_file_atomic(self, sha256: str, extension: str, file_bytes: bytes) -> Path:
        dest = self.storage_dir / f"{sha256}{extension}"
        if dest.exists():
            return dest
        tmp = self.storage_dir / f".tmp-{sha256}-{uuid4().hex[:8]}"
        tmp.write_bytes(file_bytes)
        try:
            os.replace(tmp, dest)
        except OSError:
            if dest.exists():
                tmp.unlink(missing_ok=True)
            else:
                raise
        return dest

    def register_upload(
        self,
        *,
        filename: str,
        sha256: str,
        file_bytes: bytes,
        mime_type: str,
        extension: str,
        page_count: int,
        width: int | None = None,
        height: int | None = None,
        actor: str = "reviewer",
    ) -> tuple[dict[str, Any], bool]:
        safe_filename = Path(filename or "upload").name
        stored_path = self._persist_file_atomic(sha256, extension, file_bytes)
        now = _utc_now()

        with self._write_tx() as conn:
            existing = conn.execute("SELECT * FROM documents WHERE sha256 = ?", (sha256,)).fetchone()
            if existing is not None:
                self._insert_audit_log(
                    conn,
                    document_id=existing["id"],
                    event="duplicate_upload_ignored",
                    actor=actor,
                    reason=f"Duplicate SHA-256 upload ({safe_filename}); kept existing status '{existing['status']}'.",
                    revision=existing["revision"],
                    after_json=json.dumps({"uploaded_filename": safe_filename, "sha256": sha256}),
                    created_at=now,
                )
                return self._row_to_document_dict(conn, existing, include_history=True), True

            doc_id = f"doc-{uuid4().hex[:12]}"
            conn.execute(
                """
                INSERT INTO documents (
                    id, filename, sha256, storage_path, mime_type, byte_size,
                    page_count, width, height, status, revision, issues_json,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'uploaded', 1, '[]', ?, ?)
                """,
                (
                    doc_id,
                    safe_filename,
                    sha256,
                    str(stored_path),
                    mime_type,
                    len(file_bytes),
                    page_count,
                    width,
                    height,
                    now,
                    now,
                ),
            )
            self._insert_audit_log(
                conn,
                document_id=doc_id,
                event="document_uploaded",
                actor=actor,
                reason=f"Uploaded document {safe_filename}",
                revision=1,
                after_json=json.dumps(
                    {
                        "filename": safe_filename,
                        "sha256": sha256,
                        "mime_type": mime_type,
                        "byte_size": len(file_bytes),
                        "page_count": page_count,
                    },
                    ensure_ascii=False,
                ),
                created_at=now,
            )
            created_row = self._get_doc_row_or_404(conn, doc_id)
            return self._row_to_document_dict(conn, created_row, include_history=True), False

    def list_documents(self, *, status: str | None = None) -> list[dict[str, Any]]:
        with self._read_conn() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM documents WHERE status = ? ORDER BY created_at DESC",
                    (status,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM documents ORDER BY created_at DESC").fetchall()
            return [self._row_to_document_dict(conn, r, include_history=False) for r in rows]

    def get_document(self, document_id: str) -> dict[str, Any]:
        with self._read_conn() as conn:
            row = self._get_doc_row_or_404(conn, document_id)
            return self._row_to_document_dict(conn, row, include_history=True)

    def get_document_file_info(self, document_id: str) -> dict[str, Any]:
        with self._read_conn() as conn:
            row = self._get_doc_row_or_404(conn, document_id)
            return {
                "id": row["id"],
                "filename": row["filename"],
                "mime_type": row["mime_type"],
                "storage_path": row["storage_path"],
            }

    def claim_extraction(
        self,
        document_id: str,
        *,
        expected_revision: int | None,
        provider: str,
        model: str | None,
        prompt_version: str,
        actor: str = "reviewer",
    ) -> tuple[str, int, dict[str, Any]]:
        now = _utc_now()
        with self._write_tx() as conn:
            row = self._get_doc_row_or_404(conn, document_id)
            if expected_revision is not None and row["revision"] != expected_revision:
                raise StoreError(
                    409,
                    "revision_conflict",
                    f"Revision conflict: expected {expected_revision}, current {row['revision']}.",
                    {"current_revision": row["revision"]},
                )
            if row["status"] not in ("uploaded", "failed"):
                raise StoreError(
                    409,
                    "invalid_state_transition",
                    f"Cannot extract while document is in '{row['status']}' status.",
                )

            new_revision = row["revision"] + 1
            attempt_token = uuid4().hex
            run_id = f"run-{uuid4().hex[:12]}"

            conn.execute(
                """
                UPDATE documents
                SET status = 'processing',
                    revision = ?,
                    active_attempt_id = ?,
                    active_processing_revision = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (new_revision, attempt_token, new_revision, now, document_id),
            )
            conn.execute(
                """
                INSERT INTO extraction_runs (
                    id, document_id, attempt_token, claim_revision,
                    provider, model, prompt_version, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'running', ?)
                """,
                (
                    run_id,
                    document_id,
                    attempt_token,
                    new_revision,
                    provider,
                    model,
                    prompt_version,
                    now,
                ),
            )
            self._insert_audit_log(
                conn,
                document_id=document_id,
                event="extraction_started",
                actor=actor,
                reason=f"Started extraction with provider '{provider}'",
                revision=new_revision,
                before_json=json.dumps({"status": row["status"], "revision": row["revision"]}),
                after_json=json.dumps(
                    {"status": "processing", "revision": new_revision, "attempt_token": attempt_token}
                ),
                created_at=now,
            )
            return attempt_token, new_revision, {
                "id": row["id"],
                "filename": row["filename"],
                "sha256": row["sha256"],
                "mime_type": row["mime_type"],
                "storage_path": row["storage_path"],
                "page_count": row["page_count"],
            }

    def finalize_extraction(
        self,
        document_id: str,
        *,
        attempt_token: str,
        claim_revision: int,
        result: ExtractionResult,
        actor: str = "reviewer",
    ) -> tuple[dict[str, Any], bool]:
        now = _utc_now()
        with self._write_tx() as conn:
            row = self._get_doc_row_or_404(conn, document_id)
            owns_attempt = (
                row["status"] == "processing"
                and row["active_attempt_id"] == attempt_token
                and row["revision"] == claim_revision
            )

            usage_json = (
                json.dumps(result.usage_metadata, ensure_ascii=False)
                if result.usage_metadata is not None
                else None
            )
            extracted_json = result.data.model_dump_json() if result.data is not None else None

            if not owns_attempt:
                conn.execute(
                    """
                    UPDATE extraction_runs
                    SET status = 'discarded',
                        model = ?,
                        prompt_version = ?,
                        attempts = ?,
                        latency_ms = ?,
                        input_tokens = ?,
                        output_tokens = ?,
                        usage_metadata_json = ?,
                        extracted_data_json = ?,
                        raw_response = ?,
                        error_code = ?,
                        error_message = ?,
                        completed_at = ?
                    WHERE attempt_token = ?
                    """,
                    (
                        result.model,
                        result.prompt_version,
                        result.attempts,
                        result.latency_ms,
                        result.input_tokens,
                        result.output_tokens,
                        usage_json,
                        extracted_json,
                        result.raw_response,
                        result.error_code or "superseded_by_recover",
                        result.error_message or "Result arrived late after the processing attempt was recovered.",
                        now,
                        attempt_token,
                    ),
                )
                self._insert_audit_log(
                    conn,
                    document_id=document_id,
                    event="extraction_discarded",
                    actor=actor,
                    reason=f"Result for attempt {attempt_token[:8]} arrived late and was saved as discarded.",
                    revision=row["revision"],
                    created_at=now,
                )
                updated_row = self._get_doc_row_or_404(conn, document_id)
                return self._row_to_document_dict(conn, updated_row, include_history=True), True

            new_revision = row["revision"] + 1
            if result.ok and result.data is not None:
                business_key = compute_business_key(result.data)
                conflict_id = self._find_approved_conflict(
                    conn,
                    business_key=business_key,
                    exclude_document_id=document_id,
                )
                validation = validate_invoice(
                    result.data,
                    page_count=row["page_count"],
                    existing_approved_doc_id=conflict_id,
                )
                issues_json = json.dumps(validation.issues_as_dicts(), ensure_ascii=False)

                conn.execute(
                    """
                    UPDATE documents
                    SET status = 'needs_review',
                        revision = ?,
                        active_attempt_id = NULL,
                        active_processing_revision = NULL,
                        original_data_json = ?,
                        current_data_json = ?,
                        issues_json = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (new_revision, extracted_json, extracted_json, issues_json, now, document_id),
                )
                conn.execute(
                    """
                    UPDATE extraction_runs
                    SET status = 'succeeded',
                        model = ?,
                        prompt_version = ?,
                        attempts = ?,
                        latency_ms = ?,
                        input_tokens = ?,
                        output_tokens = ?,
                        usage_metadata_json = ?,
                        extracted_data_json = ?,
                        raw_response = ?,
                        completed_at = ?
                    WHERE attempt_token = ?
                    """,
                    (
                        result.model,
                        result.prompt_version,
                        result.attempts,
                        result.latency_ms,
                        result.input_tokens,
                        result.output_tokens,
                        usage_json,
                        extracted_json,
                        result.raw_response,
                        now,
                        attempt_token,
                    ),
                )
                self._insert_audit_log(
                    conn,
                    document_id=document_id,
                    event="extraction_succeeded",
                    actor=actor,
                    reason=f"Extraction succeeded ({result.provider}/{result.model}); awaiting human review.",
                    revision=new_revision,
                    after_json=extracted_json,
                    created_at=now,
                )
            else:
                conn.execute(
                    """
                    UPDATE documents
                    SET status = 'failed',
                        revision = ?,
                        active_attempt_id = NULL,
                        active_processing_revision = NULL,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (new_revision, now, document_id),
                )
                conn.execute(
                    """
                    UPDATE extraction_runs
                    SET status = 'failed',
                        model = ?,
                        prompt_version = ?,
                        attempts = ?,
                        latency_ms = ?,
                        input_tokens = ?,
                        output_tokens = ?,
                        usage_metadata_json = ?,
                        raw_response = ?,
                        error_code = ?,
                        error_message = ?,
                        completed_at = ?
                    WHERE attempt_token = ?
                    """,
                    (
                        result.model,
                        result.prompt_version,
                        result.attempts,
                        result.latency_ms,
                        result.input_tokens,
                        result.output_tokens,
                        usage_json,
                        result.raw_response,
                        result.error_code,
                        result.error_message,
                        now,
                        attempt_token,
                    ),
                )
                self._insert_audit_log(
                    conn,
                    document_id=document_id,
                    event="extraction_failed",
                    actor=actor,
                    reason=result.error_message or result.error_code or "Extraction failed.",
                    revision=new_revision,
                    after_json=json.dumps({"error_code": result.error_code}, ensure_ascii=False),
                    created_at=now,
                )

            updated_row = self._get_doc_row_or_404(conn, document_id)
            return self._row_to_document_dict(conn, updated_row, include_history=True), False

    def save_review(
        self,
        document_id: str,
        *,
        expected_revision: int,
        reason: str,
        data: InvoiceExtraction,
        actor: str = "reviewer",
    ) -> dict[str, Any]:
        clean_reason = reason.strip()
        if not clean_reason:
            raise StoreError(400, "missing_reason", "Please enter a review reason before saving.")

        now = _utc_now()
        with self._write_tx() as conn:
            row = self._get_doc_row_or_404(conn, document_id)
            if row["revision"] != expected_revision:
                raise StoreError(
                    409,
                    "revision_conflict",
                    f"Revision conflict: expected {expected_revision}, current {row['revision']}. Reload the latest revision before continuing.",
                    {"current_revision": row["revision"]},
                )
            if row["status"] != "needs_review":
                raise StoreError(
                    409,
                    "invalid_state_transition",
                    f"Edits can only be saved in 'needs_review' status (current '{row['status']}').",
                )

            business_key = compute_business_key(data)
            conflict_id = self._find_approved_conflict(
                conn,
                business_key=business_key,
                exclude_document_id=document_id,
            )
            validation = validate_invoice(
                data,
                page_count=row["page_count"],
                existing_approved_doc_id=conflict_id,
            )
            after_json = data.model_dump_json()
            issues_json = json.dumps(validation.issues_as_dicts(), ensure_ascii=False)
            new_revision = row["revision"] + 1

            conn.execute(
                """
                UPDATE documents
                SET current_data_json = ?,
                    issues_json = ?,
                    revision = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (after_json, issues_json, new_revision, now, document_id),
            )
            self._insert_audit_log(
                conn,
                document_id=document_id,
                event="review_saved",
                actor=actor,
                reason=clean_reason,
                revision=new_revision,
                before_json=row["current_data_json"],
                after_json=after_json,
                created_at=now,
            )
            updated_row = self._get_doc_row_or_404(conn, document_id)
            return self._row_to_document_dict(conn, updated_row, include_history=True)

    def approve_document(
        self,
        document_id: str,
        *,
        expected_revision: int,
        confirmed: bool,
        reason: str | None = None,
        actor: str = "reviewer",
    ) -> dict[str, Any]:
        if confirmed is not True:
            raise StoreError(
                400,
                "confirmation_required",
                "Please confirm that you verified the form against the source document before approving.",
            )

        now = _utc_now()
        with self._write_tx() as conn:
            row = self._get_doc_row_or_404(conn, document_id)
            if row["revision"] != expected_revision:
                raise StoreError(
                    409,
                    "revision_conflict",
                    f"Revision conflict: expected {expected_revision}, current {row['revision']}.",
                    {"current_revision": row["revision"]},
                )
            if row["status"] != "needs_review":
                raise StoreError(
                    409,
                    "invalid_state_transition",
                    f"Documents can only be approved in 'needs_review' status (current '{row['status']}').",
                )
            if row["current_data_json"] is None:
                raise StoreError(409, "missing_current_data", "Document has no extracted data to approve.")

            current_data = InvoiceExtraction.model_validate_json(row["current_data_json"])
            business_key = compute_business_key(current_data)
            conflict_id = self._find_approved_conflict(
                conn,
                business_key=business_key,
                exclude_document_id=document_id,
            )
            validation = validate_invoice(
                current_data,
                page_count=row["page_count"],
                existing_approved_doc_id=conflict_id,
            )
            if conflict_id is not None:
                raise StoreError(
                    409,
                    "duplicate_business_key",
                    f"Business key ({business_key}) is already reserved by document {conflict_id}.",
                    {"conflicting_document_id": conflict_id, "business_key": business_key},
                )
            if not validation.is_valid:
                raise StoreError(
                    409,
                    "validation_blocking_errors",
                    "Document still has blocking validation errors; please fix and save before approving.",
                    {"issues": validation.issues_as_dicts()},
                )

            new_revision = row["revision"] + 1
            issues_json = json.dumps(validation.issues_as_dicts(), ensure_ascii=False)
            conn.execute(
                """
                UPDATE documents
                SET status = 'approved',
                    revision = ?,
                    issues_json = ?,
                    approved_business_key = ?,
                    approved_at = ?,
                    approved_by = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (new_revision, issues_json, business_key, now, actor, now, document_id),
            )
            self._insert_audit_log(
                conn,
                document_id=document_id,
                event="document_approved",
                actor=actor,
                reason=(reason or "").strip() or "Verified against source document and approved.",
                revision=new_revision,
                before_json=json.dumps({"status": "needs_review"}, ensure_ascii=False),
                after_json=json.dumps(
                    {"status": "approved", "business_key": business_key}, ensure_ascii=False
                ),
                created_at=now,
            )
            updated_row = self._get_doc_row_or_404(conn, document_id)
            return self._row_to_document_dict(conn, updated_row, include_history=True)

    def reject_document(
        self,
        document_id: str,
        *,
        expected_revision: int,
        reason: str,
        actor: str = "reviewer",
    ) -> dict[str, Any]:
        clean_reason = reason.strip()
        if not clean_reason:
            raise StoreError(400, "missing_reason", "Please enter a reason when rejecting a document.")

        now = _utc_now()
        with self._write_tx() as conn:
            row = self._get_doc_row_or_404(conn, document_id)
            if row["revision"] != expected_revision:
                raise StoreError(
                    409,
                    "revision_conflict",
                    f"Revision conflict: expected {expected_revision}, current {row['revision']}.",
                    {"current_revision": row["revision"]},
                )
            if row["status"] not in ("uploaded", "needs_review", "failed"):
                raise StoreError(
                    409,
                    "invalid_state_transition",
                    f"Cannot reject document in '{row['status']}' status.",
                )

            new_revision = row["revision"] + 1
            conn.execute(
                """
                UPDATE documents
                SET status = 'rejected',
                    rejected_reason = ?,
                    revision = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (clean_reason, new_revision, now, document_id),
            )
            self._insert_audit_log(
                conn,
                document_id=document_id,
                event="document_rejected",
                actor=actor,
                reason=clean_reason,
                revision=new_revision,
                before_json=json.dumps({"status": row["status"]}),
                after_json=json.dumps({"status": "rejected"}),
                created_at=now,
            )
            updated_row = self._get_doc_row_or_404(conn, document_id)
            return self._row_to_document_dict(conn, updated_row, include_history=True)

    def recover_document(
        self,
        document_id: str,
        *,
        expected_revision: int,
        reason: str = "Recover interrupted extraction attempt",
        actor: str = "reviewer",
    ) -> dict[str, Any]:
        clean_reason = reason.strip() or "Recover interrupted extraction attempt"
        now = _utc_now()
        with self._write_tx() as conn:
            row = self._get_doc_row_or_404(conn, document_id)
            if row["revision"] != expected_revision:
                raise StoreError(
                    409,
                    "revision_conflict",
                    f"Revision conflict: expected {expected_revision}, current {row['revision']}.",
                    {"current_revision": row["revision"]},
                )
            if row["status"] != "processing":
                raise StoreError(
                    409,
                    "invalid_state_transition",
                    f"Can only recover a document in 'processing' status (current '{row['status']}').",
                )

            attempt_id = row["active_attempt_id"]
            if attempt_id:
                conn.execute(
                    """
                    UPDATE extraction_runs
                    SET status = 'failed',
                        error_code = 'recovered',
                        error_message = ?,
                        completed_at = ?
                    WHERE attempt_token = ? AND status = 'running'
                    """,
                    (clean_reason, now, attempt_id),
                )

            new_revision = row["revision"] + 1
            conn.execute(
                """
                UPDATE documents
                SET status = 'failed',
                    revision = ?,
                    active_attempt_id = NULL,
                    active_processing_revision = NULL,
                    updated_at = ?
                WHERE id = ?
                """,
                (new_revision, now, document_id),
            )
            self._insert_audit_log(
                conn,
                document_id=document_id,
                event="processing_recovered",
                actor=actor,
                reason=clean_reason,
                revision=new_revision,
                before_json=json.dumps({"status": "processing", "attempt_token": attempt_id}),
                after_json=json.dumps({"status": "failed"}),
                created_at=now,
            )
            updated_row = self._get_doc_row_or_404(conn, document_id)
            return self._row_to_document_dict(conn, updated_row, include_history=True)

    def export_document(
        self,
        document_id: str,
        *,
        expected_revision: int | None = None,
        actor: str = "reviewer",
    ) -> tuple[dict[str, Any], dict[str, Any], bool]:
        now = _utc_now()
        with self._write_tx() as conn:
            row = self._get_doc_row_or_404(conn, document_id)
            if row["status"] == "exported":
                draft_row = conn.execute(
                    "SELECT * FROM erp_drafts WHERE document_id = ?",
                    (document_id,),
                ).fetchone()
                if draft_row is None:
                    raise StoreError(
                        500,
                        "missing_erp_draft",
                        f"Status is 'exported' but no ERP draft exists for '{document_id}'.",
                    )
                self._insert_audit_log(
                    conn,
                    document_id=document_id,
                    event="erp_draft_replayed",
                    actor=actor,
                    reason=f"Idempotent replay returned existing ERP draft {draft_row['id']}.",
                    revision=row["revision"],
                    created_at=now,
                )
                updated_row = self._get_doc_row_or_404(conn, document_id)
                return (
                    self._row_to_document_dict(conn, updated_row, include_history=True),
                    self._row_to_draft_dict(draft_row),
                    True,
                )

            if row["status"] != "approved":
                raise StoreError(
                    409,
                    "invalid_state_transition",
                    f"ERP export is only allowed in 'approved' status (current '{row['status']}').",
                )
            if expected_revision is not None and row["revision"] != expected_revision:
                raise StoreError(
                    409,
                    "revision_conflict",
                    f"Revision conflict: expected {expected_revision}, current {row['revision']}.",
                    {"current_revision": row["revision"]},
                )

            current_data = InvoiceExtraction.model_validate_json(row["current_data_json"])
            business_key = row["approved_business_key"] or compute_business_key(current_data)
            if not business_key:
                raise StoreError(409, "missing_business_key", "Missing business key required to create an ERP draft.")

            draft_id = f"ERP-{uuid4().hex[:10].upper()}"
            new_revision = row["revision"] + 1
            payload = {
                "draft_id": draft_id,
                "document_id": document_id,
                "sha256": row["sha256"],
                "business_key": business_key,
                "approved_revision": row["revision"],
                "approved_at": row["approved_at"],
                "approved_by": row["approved_by"],
                "exported_at": now,
                "exported_by": actor,
                "invoice": current_data.model_dump(),
            }
            payload_json = json.dumps(payload, ensure_ascii=False)

            conn.execute(
                """
                INSERT INTO erp_drafts (
                    id, document_id, business_key, export_revision, payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (draft_id, document_id, business_key, new_revision, payload_json, now),
            )
            conn.execute(
                """
                UPDATE documents
                SET status = 'exported',
                    revision = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (new_revision, now, document_id),
            )
            self._insert_audit_log(
                conn,
                document_id=document_id,
                event="erp_draft_exported",
                actor=actor,
                reason=f"Created local ERP draft {draft_id}",
                revision=new_revision,
                before_json=json.dumps({"status": "approved"}),
                after_json=payload_json,
                created_at=now,
            )
            draft_row = conn.execute("SELECT * FROM erp_drafts WHERE id = ?", (draft_id,)).fetchone()
            updated_row = self._get_doc_row_or_404(conn, document_id)
            return (
                self._row_to_document_dict(conn, updated_row, include_history=True),
                self._row_to_draft_dict(draft_row),
                False,
            )

    def list_erp_drafts(self) -> list[dict[str, Any]]:
        with self._read_conn() as conn:
            rows = conn.execute("SELECT * FROM erp_drafts ORDER BY created_at DESC").fetchall()
            return [self._row_to_draft_dict(r) for r in rows]

    def export_feedback_samples(self, *, edited_only: bool = False) -> list[dict[str, Any]]:
        """Export approved/exported documents (and original vs corrected JSON) for active learning."""
        with self._read_conn() as conn:
            rows = conn.execute(
                """
                SELECT id, filename, sha256, storage_path, mime_type, page_count, status,
                       original_data_json, current_data_json, approved_at, approved_by
                FROM documents
                WHERE status IN ('approved', 'exported')
                  AND current_data_json IS NOT NULL
                ORDER BY approved_at DESC, updated_at DESC
                """
            ).fetchall()
            samples: list[dict[str, Any]] = []
            for row in rows:
                original = json.loads(row["original_data_json"]) if row["original_data_json"] else None
                current = json.loads(row["current_data_json"])
                was_edited = original != current
                if edited_only and not was_edited:
                    continue
                samples.append(
                    {
                        "document_id": row["id"],
                        "filename": row["filename"],
                        "sha256": row["sha256"],
                        "storage_path": row["storage_path"],
                        "mime_type": row["mime_type"],
                        "page_count": row["page_count"],
                        "status": row["status"],
                        "was_edited": was_edited,
                        "approved_at": row["approved_at"],
                        "approved_by": row["approved_by"],
                        "original_prediction": original,
                        "verified_gold": current,
                    }
                )
            return samples

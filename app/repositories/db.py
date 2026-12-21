"""Unified database abstraction supporting Supabase PostgreSQL and SQLite test parity."""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_IDENT_RE = re.compile(r"^[a-z_][a-z0-9_]*$")
ALLOWED_TABLES = {
    "colleges",
    "admin_users",
    "batches",
    "students",
    "companies",
    "job_descriptions",
    "jd_versions",
    "placement_drives",
    "drive_batches",
    "drive_branches",
    "drive_eligibility",
    "resumes",
    "ai_workflow_executions",
    "resume_analyses",
    "applications",
    "ai_assessments",
    "drive_rounds",
    "drive_documents",
    "application_documents",
    "student_placements",
    "offer_history",
    "notifications",
    "announcements",
    "audit_logs",
    "background_jobs",
    "document_embeddings",
}


def _safe_table(table: str) -> str:
    if table not in ALLOWED_TABLES:
        raise ValueError(f"Invalid table name: {table}")
    return table


def _safe_ident(col: str) -> str:
    if not _IDENT_RE.match(col):
        raise ValueError(f"Invalid SQL identifier: {col}")
    return col

JSON_COLUMNS = {
    "settings",
    "skills",
    "projects",
    "certifications",
    "internships",
    "required_skills",
    "preferred_skills",
    "eligible_branches",
    "eligible_batch_ids",
    "required_documents",
    "deadline_selection_report",
    "snapshot",
    "ats_weights",
    "custom_rules",
    "section_checks",
    "issues_found",
    "missing_information",
    "grammar_recommendations",
    "project_suggestions",
    "actionable_feedback",
    "formatting_risks",
    "model_metadata",
    "eligibility_snapshot",
    "criterion_scores",
    "weights_used",
    "matching_skills",
    "missing_skills",
    "resume_evidence",
    "strengths",
    "weaknesses",
    "recommendations",
    "career_recommendations",
    "interview_prep",
    "schedule_history",
    "target_ids",
    "details",
    "metadata",
    "payload",
    "result",
    "embedding",
}


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def new_uuid() -> str:
    """Generate a UUIDv4 string."""
    return str(uuid.uuid4())


class DatabaseError(RuntimeError):
    """Raised on database operation or constraint errors."""


class DuplicateRecordError(DatabaseError):
    """Raised on unique constraint violation."""


class ForeignKeyConstraintError(DatabaseError):
    """Raised when a delete/update violates a foreign key constraint."""


class DatabaseStore:
    """Abstract interface for relational persistence."""

    backend_name: str = "base"

    def find_all(
        self,
        table: str,
        filters: dict[str, Any] | None = None,
        *,
        order_by: str | None = None,
        desc: bool = False,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        raise NotImplementedError

    def find_one(
        self, table: str, filters: dict[str, Any]
    ) -> dict[str, Any] | None:
        rows = self.find_all(table, filters, limit=1)
        return rows[0] if rows else None

    def count(self, table: str, filters: dict[str, Any] | None = None) -> int:
        raise NotImplementedError

    def insert(self, table: str, data: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    def update(
        self, table: str, filters: dict[str, Any], data: dict[str, Any]
    ) -> list[dict[str, Any]]:
        raise NotImplementedError

    def delete(self, table: str, filters: dict[str, Any]) -> int:
        raise NotImplementedError

    def health_check(self) -> dict[str, Any]:
        raise NotImplementedError


SQLITE_SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS colleges (
    id TEXT PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    domain TEXT DEFAULT '',
    settings TEXT NOT NULL DEFAULT '{}',
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS admin_users (
    id TEXT PRIMARY KEY,
    college_id TEXT NOT NULL REFERENCES colleges(id) ON DELETE RESTRICT,
    email TEXT NOT NULL,
    full_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'placement_admin',
    is_active INTEGER NOT NULL DEFAULT 1,
    last_login_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (college_id, email)
);

CREATE TABLE IF NOT EXISTS batches (
    id TEXT PRIMARY KEY,
    college_id TEXT NOT NULL REFERENCES colleges(id) ON DELETE RESTRICT,
    name TEXT NOT NULL,
    academic_year TEXT NOT NULL,
    graduation_year INTEGER NOT NULL,
    start_year INTEGER NOT NULL,
    end_year INTEGER NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
    created_by TEXT REFERENCES admin_users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (college_id, name)
);

CREATE TABLE IF NOT EXISTS students (
    id TEXT PRIMARY KEY,
    college_id TEXT NOT NULL REFERENCES colleges(id) ON DELETE RESTRICT,
    batch_id TEXT NOT NULL REFERENCES batches(id) ON DELETE RESTRICT,
    id_card_number TEXT NOT NULL,
    usn TEXT NOT NULL,
    full_name TEXT NOT NULL,
    email TEXT NOT NULL,
    dob TEXT NOT NULL,
    branch TEXT NOT NULL,
    graduation_year INTEGER NOT NULL,
    semester INTEGER,
    cgpa REAL NOT NULL DEFAULT 0.0,
    active_backlogs INTEGER NOT NULL DEFAULT 0,
    total_backlogs INTEGER NOT NULL DEFAULT 0,
    phone TEXT DEFAULT '',
    password_hash TEXT NOT NULL,
    is_activated INTEGER NOT NULL DEFAULT 1,
    activated_at TEXT,
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
    skills TEXT NOT NULL DEFAULT '[]',
    projects TEXT NOT NULL DEFAULT '[]',
    certifications TEXT NOT NULL DEFAULT '[]',
    internships TEXT NOT NULL DEFAULT '[]',
    bio TEXT DEFAULT '',
    linkedin_url TEXT DEFAULT '',
    github_url TEXT DEFAULT '',
    portfolio_url TEXT DEFAULT '',
    consent_accepted_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (college_id, id_card_number),
    UNIQUE (college_id, usn),
    UNIQUE (college_id, email)
);

CREATE TABLE IF NOT EXISTS companies (
    id TEXT PRIMARY KEY,
    college_id TEXT NOT NULL REFERENCES colleges(id) ON DELETE RESTRICT,
    name TEXT NOT NULL,
    website TEXT DEFAULT '',
    industry TEXT DEFAULT '',
    description TEXT DEFAULT '',
    location TEXT DEFAULT '',
    logo_path TEXT DEFAULT '',
    hr_name TEXT DEFAULT '',
    hr_email TEXT DEFAULT '',
    hr_phone TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
    created_by TEXT REFERENCES admin_users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (college_id, name)
);

CREATE TABLE IF NOT EXISTS job_descriptions (
    id TEXT PRIMARY KEY,
    college_id TEXT NOT NULL REFERENCES colleges(id) ON DELETE RESTRICT,
    company_id TEXT NOT NULL REFERENCES companies(id) ON DELETE RESTRICT,
    title TEXT NOT NULL,
    role_name TEXT NOT NULL,
    description_html TEXT NOT NULL DEFAULT '',
    description_text TEXT NOT NULL DEFAULT '',
    responsibilities TEXT NOT NULL DEFAULT '',
    required_skills TEXT NOT NULL DEFAULT '[]',
    preferred_skills TEXT NOT NULL DEFAULT '[]',
    educational_qualifications TEXT DEFAULT '',
    min_cgpa REAL NOT NULL DEFAULT 0.0,
    max_active_backlogs INTEGER NOT NULL DEFAULT 0,
    max_total_backlogs INTEGER,
    eligible_branches TEXT NOT NULL DEFAULT '[]',
    eligible_batch_ids TEXT NOT NULL DEFAULT '[]',
    graduation_year INTEGER,
    employment_type TEXT NOT NULL DEFAULT 'Full-time',
    opportunity_category TEXT NOT NULL DEFAULT 'Permanent job',
    package_ctc TEXT DEFAULT '',
    internship_stipend TEXT DEFAULT '',
    internship_duration TEXT DEFAULT '',
    additional_requirements TEXT DEFAULT '',
    required_documents TEXT NOT NULL DEFAULT '[]',
    submission_deadline TEXT,
    target_candidates_count INTEGER,
    min_ats_relevance_score REAL NOT NULL DEFAULT 50.0,
    jd_pdf_path TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'published', 'unpublished', 'archived')),
    current_version INTEGER NOT NULL DEFAULT 1,
    created_by TEXT REFERENCES admin_users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jd_versions (
    id TEXT PRIMARY KEY,
    college_id TEXT NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
    jd_id TEXT NOT NULL REFERENCES job_descriptions(id) ON DELETE CASCADE,
    version_number INTEGER NOT NULL,
    snapshot TEXT NOT NULL,
    change_summary TEXT DEFAULT '',
    changed_by TEXT REFERENCES admin_users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    UNIQUE (jd_id, version_number)
);

CREATE TABLE IF NOT EXISTS placement_drives (
    id TEXT PRIMARY KEY,
    college_id TEXT NOT NULL REFERENCES colleges(id) ON DELETE RESTRICT,
    company_id TEXT NOT NULL REFERENCES companies(id) ON DELETE RESTRICT,
    jd_id TEXT NOT NULL REFERENCES job_descriptions(id) ON DELETE RESTRICT,
    drive_name TEXT NOT NULL,
    reference_code TEXT DEFAULT '',
    min_cgpa REAL NOT NULL DEFAULT 0.0,
    max_active_backlogs INTEGER NOT NULL DEFAULT 0,
    max_total_backlogs INTEGER,
    other_eligibility TEXT DEFAULT '',
    openings_count INTEGER,
    application_open_at TEXT,
    application_deadline TEXT,
    drive_date TEXT,
    reporting_time TEXT DEFAULT '',
    venue_or_link TEXT DEFAULT '',
    instructions TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'draft',
    ats_weights TEXT NOT NULL DEFAULT '{"technical_skills":30,"project_relevance":25,"internship_relevance":15,"jd_contextual_match":15,"certifications":5,"relevant_experience":10}',
    required_documents TEXT NOT NULL DEFAULT '[]',
    min_ats_relevance_score REAL NOT NULL DEFAULT 50.0,
    auto_select_on_deadline INTEGER NOT NULL DEFAULT 1,
    deadline_processed_at TEXT,
    deadline_selection_report TEXT NOT NULL DEFAULT '{}',
    created_by TEXT REFERENCES admin_users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS drive_batches (
    id TEXT PRIMARY KEY,
    college_id TEXT NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
    drive_id TEXT NOT NULL REFERENCES placement_drives(id) ON DELETE CASCADE,
    batch_id TEXT NOT NULL REFERENCES batches(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    UNIQUE (drive_id, batch_id)
);

CREATE TABLE IF NOT EXISTS drive_branches (
    id TEXT PRIMARY KEY,
    college_id TEXT NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
    drive_id TEXT NOT NULL REFERENCES placement_drives(id) ON DELETE CASCADE,
    branch_name TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (drive_id, branch_name)
);

CREATE TABLE IF NOT EXISTS drive_eligibility (
    id TEXT PRIMARY KEY,
    college_id TEXT NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
    drive_id TEXT NOT NULL UNIQUE REFERENCES placement_drives(id) ON DELETE CASCADE,
    min_cgpa REAL NOT NULL DEFAULT 0.0,
    max_active_backlogs INTEGER NOT NULL DEFAULT 0,
    max_total_backlogs INTEGER,
    require_no_active_backlogs INTEGER NOT NULL DEFAULT 0,
    custom_rules TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS resumes (
    id TEXT PRIMARY KEY,
    college_id TEXT NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
    student_id TEXT NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    version_number INTEGER NOT NULL DEFAULT 1,
    file_name TEXT NOT NULL,
    storage_bucket TEXT NOT NULL DEFAULT 'resumes',
    storage_path TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    file_size_bytes INTEGER NOT NULL,
    sha256_hash TEXT NOT NULL,
    extracted_text TEXT NOT NULL DEFAULT '',
    ocr_required INTEGER NOT NULL DEFAULT 0,
    extraction_status TEXT NOT NULL DEFAULT 'completed',
    is_primary INTEGER NOT NULL DEFAULT 1,
    uploaded_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ai_workflow_executions (
    id TEXT PRIMARY KEY,
    college_id TEXT NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
    workflow_name TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    input_hash TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'queued',
    attempts INTEGER NOT NULL DEFAULT 0,
    error_message TEXT DEFAULT '',
    model_name TEXT DEFAULT '',
    metadata TEXT NOT NULL DEFAULT '{}',
    started_at TEXT,
    completed_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS resume_analyses (
    id TEXT PRIMARY KEY,
    college_id TEXT NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
    student_id TEXT NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    resume_id TEXT NOT NULL REFERENCES resumes(id) ON DELETE CASCADE,
    resume_sha256 TEXT NOT NULL,
    quality_score REAL NOT NULL DEFAULT 0,
    parsing_assessment TEXT NOT NULL DEFAULT '',
    section_checks TEXT NOT NULL DEFAULT '{}',
    issues_found TEXT NOT NULL DEFAULT '[]',
    missing_information TEXT NOT NULL DEFAULT '[]',
    grammar_recommendations TEXT NOT NULL DEFAULT '[]',
    project_suggestions TEXT NOT NULL DEFAULT '[]',
    actionable_feedback TEXT NOT NULL DEFAULT '[]',
    formatting_risks TEXT NOT NULL DEFAULT '[]',
    model_metadata TEXT NOT NULL DEFAULT '{}',
    workflow_execution_id TEXT REFERENCES ai_workflow_executions(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS applications (
    id TEXT PRIMARY KEY,
    college_id TEXT NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
    drive_id TEXT NOT NULL REFERENCES placement_drives(id) ON DELETE CASCADE,
    student_id TEXT NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    resume_id TEXT REFERENCES resumes(id) ON DELETE SET NULL,
    eligibility_snapshot TEXT NOT NULL DEFAULT '{}',
    is_eligible INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'applied',
    ai_recommended INTEGER NOT NULL DEFAULT 0,
    admin_override INTEGER NOT NULL DEFAULT 0,
    override_reason TEXT DEFAULT '',
    shortlisted_at TEXT,
    shortlisted_by TEXT REFERENCES admin_users(id) ON DELETE SET NULL,
    applied_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (drive_id, student_id)
);

CREATE TABLE IF NOT EXISTS ai_assessments (
    id TEXT PRIMARY KEY,
    college_id TEXT NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
    drive_id TEXT NOT NULL REFERENCES placement_drives(id) ON DELETE CASCADE,
    student_id TEXT NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    application_id TEXT REFERENCES applications(id) ON DELETE SET NULL,
    resume_id TEXT REFERENCES resumes(id) ON DELETE SET NULL,
    resume_sha256 TEXT NOT NULL DEFAULT '',
    jd_version INTEGER NOT NULL DEFAULT 1,
    ats_score REAL NOT NULL DEFAULT 0,
    criterion_scores TEXT NOT NULL DEFAULT '{}',
    weights_used TEXT NOT NULL DEFAULT '{}',
    matching_skills TEXT NOT NULL DEFAULT '[]',
    missing_skills TEXT NOT NULL DEFAULT '[]',
    resume_evidence TEXT NOT NULL DEFAULT '[]',
    strengths TEXT NOT NULL DEFAULT '[]',
    weaknesses TEXT NOT NULL DEFAULT '[]',
    recommendations TEXT NOT NULL DEFAULT '[]',
    career_recommendations TEXT NOT NULL DEFAULT '[]',
    interview_prep TEXT NOT NULL DEFAULT '{}',
    model_metadata TEXT NOT NULL DEFAULT '{}',
    workflow_execution_id TEXT REFERENCES ai_workflow_executions(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (drive_id, student_id)
);

CREATE TABLE IF NOT EXISTS drive_rounds (
    id TEXT PRIMARY KEY,
    college_id TEXT NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
    drive_id TEXT NOT NULL REFERENCES placement_drives(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    description TEXT DEFAULT '',
    round_date TEXT,
    start_time TEXT DEFAULT '',
    end_time TEXT DEFAULT '',
    venue TEXT DEFAULT '',
    instructions TEXT DEFAULT '',
    assessment_link TEXT DEFAULT '',
    document_path TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'draft',
    display_order INTEGER NOT NULL DEFAULT 1,
    schedule_history TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS drive_documents (
    id TEXT PRIMARY KEY,
    college_id TEXT NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
    drive_id TEXT NOT NULL REFERENCES placement_drives(id) ON DELETE CASCADE,
    round_id TEXT REFERENCES drive_rounds(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'general',
    file_name TEXT NOT NULL,
    storage_bucket TEXT NOT NULL DEFAULT 'drive-documents',
    storage_path TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    file_size_bytes INTEGER NOT NULL,
    uploaded_by TEXT REFERENCES admin_users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS student_placements (
    id TEXT PRIMARY KEY,
    college_id TEXT NOT NULL REFERENCES colleges(id) ON DELETE RESTRICT,
    student_id TEXT NOT NULL REFERENCES students(id) ON DELETE RESTRICT,
    drive_id TEXT REFERENCES placement_drives(id) ON DELETE SET NULL,
    company_id TEXT NOT NULL REFERENCES companies(id) ON DELETE RESTRICT,
    jd_id TEXT REFERENCES job_descriptions(id) ON DELETE SET NULL,
    job_role TEXT NOT NULL,
    employment_type TEXT NOT NULL DEFAULT 'Full-time',
    opportunity_category TEXT NOT NULL DEFAULT 'Permanent job',
    ctc_lpa REAL,
    stipend_monthly REAL,
    internship_duration TEXT DEFAULT '',
    selection_date TEXT,
    offer_date TEXT,
    joining_date TEXT,
    offer_status TEXT NOT NULL DEFAULT 'selected',
    remarks TEXT DEFAULT '',
    published_to_student INTEGER NOT NULL DEFAULT 1,
    created_by TEXT REFERENCES admin_users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS offer_history (
    id TEXT PRIMARY KEY,
    college_id TEXT NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
    placement_id TEXT NOT NULL REFERENCES student_placements(id) ON DELETE CASCADE,
    previous_status TEXT DEFAULT '',
    new_status TEXT NOT NULL,
    notes TEXT DEFAULT '',
    changed_by TEXT REFERENCES admin_users(id) ON DELETE SET NULL,
    changed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notifications (
    id TEXT PRIMARY KEY,
    college_id TEXT NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
    recipient_type TEXT NOT NULL,
    recipient_id TEXT NOT NULL,
    category TEXT NOT NULL,
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    link_url TEXT DEFAULT '',
    dedup_key TEXT DEFAULT '',
    is_read INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS announcements (
    id TEXT PRIMARY KEY,
    college_id TEXT NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    target_scope TEXT NOT NULL DEFAULT 'all',
    target_ids TEXT NOT NULL DEFAULT '[]',
    created_by TEXT REFERENCES admin_users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id TEXT PRIMARY KEY,
    college_id TEXT NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
    actor_type TEXT NOT NULL,
    actor_id TEXT,
    actor_email TEXT DEFAULT '',
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT DEFAULT '',
    details TEXT NOT NULL DEFAULT '{}',
    ip_address TEXT DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS background_jobs (
    id TEXT PRIMARY KEY,
    college_id TEXT NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
    job_type TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    payload TEXT NOT NULL DEFAULT '{}',
    result TEXT NOT NULL DEFAULT '{}',
    error_message TEXT DEFAULT '',
    idempotency_key TEXT DEFAULT '',
    attempts INTEGER NOT NULL DEFAULT 0,
    created_by TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS document_embeddings (
    id TEXT PRIMARY KEY,
    college_id TEXT NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    embedding TEXT NOT NULL,
    model_name TEXT NOT NULL DEFAULT 'gemini-embedding-001',
    created_at TEXT NOT NULL,
    UNIQUE (entity_type, entity_id)
);

CREATE TABLE IF NOT EXISTS application_documents (
    id TEXT PRIMARY KEY,
    college_id TEXT NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
    application_id TEXT NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
    drive_id TEXT NOT NULL REFERENCES placement_drives(id) ON DELETE CASCADE,
    student_id TEXT NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    field_name TEXT NOT NULL,
    expected_type TEXT NOT NULL CHECK (expected_type IN ('pdf', 'word', 'csv', 'image')),
    file_name TEXT NOT NULL,
    storage_bucket TEXT NOT NULL DEFAULT 'application-documents',
    storage_path TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    file_size_bytes INTEGER NOT NULL,
    sha256_hash TEXT NOT NULL,
    extracted_text TEXT NOT NULL DEFAULT '',
    uploaded_at TEXT NOT NULL,
    UNIQUE (application_id, field_name)
);
"""

BOOLEAN_COLUMNS = {
    "is_active",
    "is_activated",
    "ocr_required",
    "is_primary",
    "is_eligible",
    "ai_recommended",
    "admin_override",
    "require_no_active_backlogs",
    "auto_select_on_deadline",
    "published_to_student",
    "is_read",
}


class SQLiteStore(DatabaseStore):
    """Thread-safe SQLite store mirroring the normalized PostgreSQL schema."""

    backend_name = "sqlite"

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(SQLITE_SCHEMA_SQL)
            self._conn.commit()

    def _serialize_value(self, key: str, value: Any) -> Any:
        if key in JSON_COLUMNS and not isinstance(value, str):
            return json.dumps(value)
        if key in BOOLEAN_COLUMNS and isinstance(value, bool):
            return 1 if value else 0
        return value

    def _deserialize_row(self, row: sqlite3.Row) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key in row.keys():
            val = row[key]
            if key in JSON_COLUMNS and isinstance(val, str):
                try:
                    val = json.loads(val)
                except json.JSONDecodeError:
                    pass
            elif key in BOOLEAN_COLUMNS and val is not None:
                val = bool(val)
            result[key] = val
        return result

    def _build_where(
        self, filters: dict[str, Any] | None
    ) -> tuple[str, list[Any]]:
        if not filters:
            return "", []
        clauses: list[str] = []
        params: list[Any] = []
        for raw_key, value in filters.items():
            col = _safe_ident(raw_key)
            if value is None:
                clauses.append(f"{col} IS NULL")
            elif isinstance(value, (list, tuple, set)):
                seq = list(value)
                if not seq:
                    clauses.append("1 = 0")
                else:
                    placeholders = ", ".join("?" for _ in seq)
                    clauses.append(f"{col} IN ({placeholders})")
                    params.extend(seq)
            elif isinstance(value, bool):
                clauses.append(f"{col} = ?")
                params.append(1 if value else 0)
            else:
                clauses.append(f"{col} = ?")
                params.append(value)
        return " WHERE " + " AND ".join(clauses), params

    def find_all(
        self,
        table: str,
        filters: dict[str, Any] | None = None,
        *,
        order_by: str | None = None,
        desc: bool = False,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        tbl = _safe_table(table)
        where_sql, params = self._build_where(filters)
        sql = f"SELECT * FROM {tbl}{where_sql}"  # nosec B608
        if order_by:
            col = _safe_ident(order_by)
            direction = "DESC" if desc else "ASC"
            sql += f" ORDER BY {col} {direction}"
        if limit is not None:
            sql += f" LIMIT {int(limit)} OFFSET {int(offset)}"
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [self._deserialize_row(r) for r in rows]

    def count(self, table: str, filters: dict[str, Any] | None = None) -> int:
        tbl = _safe_table(table)
        where_sql, params = self._build_where(filters)
        sql = f"SELECT COUNT(*) AS cnt FROM {tbl}{where_sql}"  # nosec B608
        with self._lock:
            row = self._conn.execute(sql, params).fetchone()
        return int(row["cnt"]) if row else 0

    def insert(self, table: str, data: dict[str, Any]) -> dict[str, Any]:
        tbl = _safe_table(table)
        payload = dict(data)
        payload.setdefault("id", new_uuid())
        cols = [_safe_ident(k) for k in payload.keys()]
        placeholders = ", ".join("?" for _ in cols)
        values = [self._serialize_value(k, payload[k]) for k in cols]
        sql = f"INSERT INTO {tbl} ({', '.join(cols)}) VALUES ({placeholders})"  # nosec B608
        try:
            with self._lock:
                self._conn.execute(sql, values)
                self._conn.commit()
        except sqlite3.IntegrityError as exc:
            msg = str(exc)
            if "UNIQUE" in msg.upper():
                raise DuplicateRecordError(msg) from exc
            if "FOREIGN KEY" in msg.upper():
                raise ForeignKeyConstraintError(msg) from exc
            raise DatabaseError(msg) from exc
        row = self.find_one(table, {"id": payload["id"]})
        if row is None:
            raise DatabaseError(f"Inserted record missing in {table}")
        return row

    def update(
        self, table: str, filters: dict[str, Any], data: dict[str, Any]
    ) -> list[dict[str, Any]]:
        if not data:
            return self.find_all(table, filters)
        tbl = _safe_table(table)
        existing = self.find_all(tbl, filters)
        if not existing:
            return []
        cols = [_safe_ident(k) for k in data.keys()]
        sets = ", ".join(f"{k} = ?" for k in cols)
        values = [self._serialize_value(k, data[k]) for k in cols]
        where_sql, where_params = self._build_where(filters)
        sql = f"UPDATE {tbl} SET {sets}{where_sql}"  # nosec B608
        try:
            with self._lock:
                self._conn.execute(sql, values + where_params)
                self._conn.commit()
        except sqlite3.IntegrityError as exc:
            msg = str(exc)
            if "UNIQUE" in msg.upper():
                raise DuplicateRecordError(msg) from exc
            if "FOREIGN KEY" in msg.upper():
                raise ForeignKeyConstraintError(msg) from exc
            raise DatabaseError(msg) from exc
        ids = [r["id"] for r in existing if "id" in r]
        return self.find_all(tbl, {"id": ids}) if ids else []

    def delete(self, table: str, filters: dict[str, Any]) -> int:
        tbl = _safe_table(table)
        where_sql, params = self._build_where(filters)
        sql = f"DELETE FROM {tbl}{where_sql}"  # nosec B608
        try:
            with self._lock:
                cur = self._conn.execute(sql, params)
                self._conn.commit()
                return cur.rowcount
        except sqlite3.IntegrityError as exc:
            msg = str(exc)
            if "FOREIGN KEY" in msg.upper():
                raise ForeignKeyConstraintError(msg) from exc
            raise DatabaseError(msg) from exc

    def health_check(self) -> dict[str, Any]:
        with self._lock:
            self._conn.execute("SELECT 1").fetchone()
        return {"status": "ok", "backend": self.backend_name}


class SupabaseStore(DatabaseStore):
    """Production PostgreSQL store backed by Supabase PostgREST using service role."""

    backend_name = "supabase"

    def __init__(
        self, url: str, service_role_key: str, *, cache_ttl_seconds: float = 20.0
    ) -> None:
        from supabase import create_client

        self.client = create_client(url, service_role_key)
        self._cache_ttl = float(cache_ttl_seconds)
        self._cache_lock = threading.RLock()
        self._ttl_cache: dict[str, dict[Any, tuple[float, Any]]] = {}

    def _invalidate_table_cache(self, table: str) -> None:
        with self._cache_lock:
            self._ttl_cache.pop(table, None)

    @staticmethod
    def _make_key(
        op: str,
        filters: dict[str, Any] | None,
        order_by: str | None = None,
        desc: bool = False,
        limit: int | None = None,
        offset: int = 0,
    ) -> tuple[Any, ...]:
        norm_filters = tuple(
            sorted(
                (
                    k,
                    tuple(v) if isinstance(v, (list, tuple, set)) else v,
                )
                for k, v in (filters or {}).items()
            )
        )
        return (op, norm_filters, order_by, desc, limit, offset)

    def _apply_filters(self, query: Any, filters: dict[str, Any] | None) -> Any:
        if not filters:
            return query
        for key, value in filters.items():
            if value is None:
                query = query.is_(key, "null")
            elif isinstance(value, (list, tuple, set)):
                seq = list(value)
                if not seq:
                    query = query.eq(key, "__placemind_empty__")
                else:
                    query = query.in_(key, seq)
            else:
                query = query.eq(key, value)
        return query

    def prefetch(self, calls: list[tuple[str, dict[str, Any] | None]]) -> None:
        """Warm short-TTL cache for independent read tables concurrently."""
        if not calls:
            return
        with ThreadPoolExecutor(max_workers=min(6, len(calls))) as pool:
            futs = [
                pool.submit(self.find_all, tbl, flt, order_by=None)
                for tbl, flt in calls
            ]
            for f in futs:
                try:
                    f.result()
                except Exception:
                    pass

    def find_all(
        self,
        table: str,
        filters: dict[str, Any] | None = None,
        *,
        order_by: str | None = None,
        desc: bool = False,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        key = self._make_key("all", filters, order_by, desc, limit, offset)
        now = time.monotonic()
        with self._cache_lock:
            entry = self._ttl_cache.get(table, {}).get(key)
            if entry and (now - entry[0]) < self._cache_ttl:
                return [dict(r) for r in entry[1]]
        try:
            query = self.client.table(table).select("*")
            query = self._apply_filters(query, filters)
            if order_by:
                query = query.order(order_by, desc=desc)
            if limit is not None:
                query = query.range(offset, offset + limit - 1)
            resp = query.execute()
            rows = list(resp.data or [])
            with self._cache_lock:
                tbl_cache = self._ttl_cache.setdefault(table, {})
                if len(tbl_cache) >= 64:
                    expired_keys = [
                        k for k, (ts, _) in tbl_cache.items() if (time.monotonic() - ts) >= self._cache_ttl
                    ]
                    for k in expired_keys:
                        tbl_cache.pop(k, None)
                    if len(tbl_cache) >= 64:
                        tbl_cache.clear()
                tbl_cache[key] = (
                    time.monotonic(),
                    [dict(r) for r in rows],
                )
            return rows
        except Exception as exc:
            raise DatabaseError(f"Supabase read error on {table}: {exc}") from exc

    def count(self, table: str, filters: dict[str, Any] | None = None) -> int:
        key = self._make_key("count", filters)
        now = time.monotonic()
        with self._cache_lock:
            entry = self._ttl_cache.get(table, {}).get(key)
            if entry and (now - entry[0]) < self._cache_ttl:
                return int(entry[1])
        try:
            query = self.client.table(table).select("id", count="exact")
            query = self._apply_filters(query, filters)
            resp = query.limit(1).execute()
            cnt = int(resp.count or 0)
            with self._cache_lock:
                self._ttl_cache.setdefault(table, {})[key] = (
                    time.monotonic(),
                    cnt,
                )
            return cnt
        except Exception as exc:
            raise DatabaseError(f"Supabase count error on {table}: {exc}") from exc

    def insert(self, table: str, data: dict[str, Any]) -> dict[str, Any]:
        payload = dict(data)
        payload.setdefault("id", new_uuid())
        try:
            resp = self.client.table(table).insert(payload).execute()
            self._invalidate_table_cache(table)
            rows = resp.data or []
            if not rows:
                raise DatabaseError(f"Supabase insert returned no rows for {table}")
            return rows[0]
        except Exception as exc:
            msg = str(exc)
            if "23505" in msg or "duplicate key" in msg.lower():
                raise DuplicateRecordError(msg) from exc
            if "23503" in msg or "foreign key" in msg.lower():
                raise ForeignKeyConstraintError(msg) from exc
            raise DatabaseError(f"Supabase insert error on {table}: {msg}") from exc

    def update(
        self, table: str, filters: dict[str, Any], data: dict[str, Any]
    ) -> list[dict[str, Any]]:
        try:
            query = self.client.table(table).update(data)
            query = self._apply_filters(query, filters)
            resp = query.execute()
            self._invalidate_table_cache(table)
            return list(resp.data or [])
        except Exception as exc:
            msg = str(exc)
            if "23505" in msg or "duplicate key" in msg.lower():
                raise DuplicateRecordError(msg) from exc
            if "23503" in msg or "foreign key" in msg.lower():
                raise ForeignKeyConstraintError(msg) from exc
            raise DatabaseError(f"Supabase update error on {table}: {msg}") from exc

    def delete(self, table: str, filters: dict[str, Any]) -> int:
        try:
            query = self.client.table(table).delete()
            query = self._apply_filters(query, filters)
            resp = query.execute()
            self._invalidate_table_cache(table)
            return len(resp.data or [])
        except Exception as exc:
            msg = str(exc)
            if "23503" in msg or "foreign key" in msg.lower():
                raise ForeignKeyConstraintError(msg) from exc
            raise DatabaseError(f"Supabase delete error on {table}: {msg}") from exc

    def health_check(self) -> dict[str, Any]:
        self.client.table("colleges").select("id").limit(1).execute()
        return {"status": "ok", "backend": self.backend_name}


def create_database_store(config: Any) -> DatabaseStore:
    """Instantiate the configured database store."""
    if config.DB_BACKEND == "supabase":
        return SupabaseStore(config.SUPABASE_URL, config.SUPABASE_SERVICE_ROLE_KEY)
    return SQLiteStore(config.SQLITE_PATH)

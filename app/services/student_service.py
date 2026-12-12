"""Student management and multi-step Excel/CSV import service."""

from __future__ import annotations

import csv
import io
import re
from datetime import datetime
from typing import Any

from openpyxl import Workbook, load_workbook

from app.repositories import DuplicateRecordError, RepositoryRegistry, StorageStore
from app.services.batch_service import ServiceError

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
DATE_FORMATS = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d", "%m/%d/%Y")

STANDARD_STUDENT_FIELDS = [
    "usn",
    "full_name",
    "email",
    "dob",
    "branch",
    "graduation_year",
    "semester",
    "cgpa",
    "active_backlogs",
    "total_backlogs",
    "phone",
]

AUTO_MAPPING_SYNONYMS: dict[str, set[str]] = {
    "usn": {"usn", "student id", "student_id", "roll no", "roll_no", "university seat number"},
    "full_name": {"full name", "full_name", "name", "student name", "student_name"},
    "email": {"email", "institutional email", "college email", "email address", "email_id"},
    "dob": {"dob", "date of birth", "date_of_birth", "birth date", "birthdate"},
    "branch": {"branch", "department", "dept", "stream", "branch/department"},
    "graduation_year": {"graduation year", "graduation_year", "grad year", "passing year"},
    "semester": {"semester", "sem", "current semester"},
    "cgpa": {"cgpa", "gpa", "aggregate cgpa"},
    "active_backlogs": {"active backlogs", "active_backlogs", "current backlogs", "backlogs"},
    "total_backlogs": {"total backlogs", "total_backlogs", "backlog history"},
    "phone": {"phone", "phone number", "mobile", "mobile number", "contact"},
}


def normalize_dob(raw: Any) -> str:
    """Parse common spreadsheet date formats into YYYY-MM-DD."""
    if raw is None:
        raise ValueError("Date of birth is required.")
    if hasattr(raw, "strftime"):
        return raw.strftime("%Y-%m-%d")
    text = str(raw).strip()
    if not text:
        raise ValueError("Date of birth is required.")
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    raise ValueError(f"Invalid DOB format '{text}'. Use YYYY-MM-DD or DD/MM/YYYY.")


def parse_spreadsheet_rows(
    filename: str, content: bytes
) -> tuple[list[str], list[dict[str, Any]]]:
    """Parse .xlsx or .csv into (headers, row_dicts)."""
    lower = filename.lower()
    if lower.endswith(".csv"):
        text = content.decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(text))
        headers = [str(h).strip() for h in (reader.fieldnames or []) if h is not None]
        rows = []
        for raw_row in reader:
            cleaned = {str(k).strip(): v for k, v in raw_row.items() if k is not None}
            if any(str(v or "").strip() for v in cleaned.values()):
                rows.append(cleaned)
        return headers, rows

    wb = load_workbook(filename=io.BytesIO(content), read_only=True, data_only=True)
    ws = wb.active
    iterator = ws.iter_rows(values_only=True)
    try:
        raw_headers = next(iterator)
    except StopIteration:
        return [], []
    headers = [str(h).strip() if h is not None else f"Column_{i+1}" for i, h in enumerate(raw_headers)]
    rows = []
    for vals in iterator:
        if not any(v is not None and str(v).strip() != "" for v in vals):
            continue
        row_dict = {
            headers[i]: vals[i] if i < len(vals) else ""
            for i in range(len(headers))
        }
        rows.append(row_dict)
    return headers, rows


def suggest_column_mapping(headers: list[str]) -> dict[str, str]:
    """Suggest student-field -> Excel-column mappings from header names."""
    mapping: dict[str, str] = {}
    lowered = {h: h.strip().lower() for h in headers}
    for field, synonyms in AUTO_MAPPING_SYNONYMS.items():
        for header, hl in lowered.items():
            if hl in synonyms:
                mapping[field] = header
                break
    return mapping


class StudentService:
    """Placement-cell-controlled student CRUD, Excel import, filtering, and export."""

    def __init__(
        self, repos: RepositoryRegistry, storage: StorageStore | None = None
    ) -> None:
        self.repos = repos
        self.storage = storage

    def _validate_student_payload(
        self,
        college_id: str,
        payload: dict[str, Any],
        *,
        partial: bool = False,
    ) -> dict[str, Any]:
        cleaned: dict[str, Any] = {}

        if not partial or "batch_id" in payload:
            batch_id = str(payload.get("batch_id") or "").strip()
            if not batch_id:
                raise ServiceError("Batch selection is mandatory for every student.")
            batch = self.repos.batches.get(college_id, batch_id)
            if not batch:
                raise ServiceError("Selected batch does not exist.", 404)
            cleaned["batch_id"] = batch_id
            if "graduation_year" not in payload and not partial:
                cleaned["graduation_year"] = batch["graduation_year"]

        if not partial or "usn" in payload:
            usn = str(payload.get("usn") or "").strip().upper()
            if not usn:
                raise ServiceError("USN / Student ID is mandatory.")
            cleaned["usn"] = usn

        if not partial or "full_name" in payload:
            name = str(payload.get("full_name") or "").strip()
            if not name:
                raise ServiceError("Full name is mandatory.")
            cleaned["full_name"] = name

        if not partial or "email" in payload:
            email = str(payload.get("email") or "").strip().lower()
            if not email or not EMAIL_RE.match(email):
                raise ServiceError("A valid institutional email is required.")
            cleaned["email"] = email

        if not partial or "dob" in payload:
            try:
                cleaned["dob"] = normalize_dob(payload.get("dob"))
            except ValueError as exc:
                raise ServiceError(str(exc)) from exc

        if not partial or "branch" in payload:
            branch = str(payload.get("branch") or "").strip().upper()
            if not branch:
                raise ServiceError("Branch / department is mandatory.")
            cleaned["branch"] = branch

        if "graduation_year" in payload and payload.get("graduation_year") not in (None, ""):
            try:
                cleaned["graduation_year"] = int(payload["graduation_year"])
            except (TypeError, ValueError) as exc:
                raise ServiceError("Graduation year must be an integer.") from exc

        if "semester" in payload and payload.get("semester") not in (None, ""):
            try:
                sem = int(payload["semester"])
                if sem < 1 or sem > 12:
                    raise ServiceError("Semester must be between 1 and 12.")
                cleaned["semester"] = sem
            except (TypeError, ValueError) as exc:
                raise ServiceError("Semester must be an integer.") from exc

        if not partial or "cgpa" in payload:
            raw_cgpa = payload.get("cgpa", 0.0)
            try:
                cgpa = round(float(raw_cgpa), 2)
            except (TypeError, ValueError) as exc:
                raise ServiceError("CGPA must be a numeric value.") from exc
            if cgpa < 0.0 or cgpa > 10.0:
                raise ServiceError("CGPA must be between 0.0 and 10.0.")
            cleaned["cgpa"] = cgpa

        for bkey in ("active_backlogs", "total_backlogs"):
            if not partial or bkey in payload:
                raw_b = payload.get(bkey, 0)
                if raw_b in (None, ""):
                    val_b = 0
                else:
                    try:
                        val_b = int(raw_b)
                    except (TypeError, ValueError) as exc:
                        raise ServiceError(f"{bkey} must be an integer.") from exc
                if val_b < 0:
                    raise ServiceError(f"{bkey} cannot be negative.")
                cleaned[bkey] = val_b

        if "phone" in payload:
            cleaned["phone"] = str(payload.get("phone") or "").strip()[:30]

        if "status" in payload:
            status = str(payload["status"]).strip().lower()
            if status not in {"active", "archived"}:
                raise ServiceError("Student status must be 'active' or 'archived'.")
            cleaned["status"] = status
        elif not partial:
            cleaned["status"] = "active"

        return cleaned

    def create_student(
        self, college_id: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        cleaned = self._validate_student_payload(college_id, payload, partial=False)
        if cleaned.get("total_backlogs", 0) < cleaned.get("active_backlogs", 0):
            cleaned["total_backlogs"] = cleaned["active_backlogs"]
        try:
            student = self.repos.students.create(college_id, cleaned)
        except DuplicateRecordError as exc:
            raise ServiceError(
                "A student with the same USN or institutional email already exists.",
                409,
            ) from exc
        return self._sanitize_student(student)

    def update_student(
        self, college_id: str, student_id: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        existing = self.repos.students.get(college_id, student_id)
        if not existing:
            raise ServiceError("Student not found.", 404)
        cleaned = self._validate_student_payload(college_id, payload, partial=True)
        try:
            updated = self.repos.students.update_by_id(college_id, student_id, cleaned)
        except DuplicateRecordError as exc:
            raise ServiceError(
                "Another student already uses that USN or email.", 409
            ) from exc
        if not updated:
            raise ServiceError("Student not found.", 404)
        return self._sanitize_student(updated)

    def update_student_self_profile(
        self, college_id: str, student_id: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        """Allow students to update only non-academic permitted profile fields."""
        existing = self.repos.students.get(college_id, student_id)
        if not existing:
            raise ServiceError("Student not found.", 404)

        # Reject attempts to tamper with placement-cell-controlled academic fields
        forbidden = {
            "usn",
            "batch_id",
            "branch",
            "cgpa",
            "active_backlogs",
            "total_backlogs",
            "graduation_year",
            "semester",
            "dob",
            "email",
            "status",
        }
        attempted = forbidden.intersection(payload.keys())
        if attempted:
            raise ServiceError(
                f"Academic/identity fields cannot be modified by students: {', '.join(sorted(attempted))}.",
                403,
            )

        updates: dict[str, Any] = {}
        for text_key in ("phone", "bio", "linkedin_url", "github_url", "portfolio_url"):
            if text_key in payload:
                updates[text_key] = str(payload.get(text_key) or "").strip()[:1000]
        for list_key in ("skills", "projects", "certifications", "internships"):
            if list_key in payload:
                val = payload[list_key]
                if isinstance(val, str):
                    val = [s.strip() for s in val.split(",") if s.strip()]
                if not isinstance(val, list):
                    raise ServiceError(f"{list_key} must be a list.")
                updates[list_key] = val

        updated = self.repos.students.update_by_id(college_id, student_id, updates)
        return self._sanitize_student(updated or existing)

    def get_student(self, college_id: str, student_id: str) -> dict[str, Any]:
        student = self.repos.students.get(college_id, student_id)
        if not student:
            raise ServiceError("Student not found.", 404)
        batch = self.repos.batches.get(college_id, student["batch_id"])
        item = self._sanitize_student(student)
        item["batch_name"] = batch["name"] if batch else ""
        item["resumes"] = self.repos.resumes.list(
            college_id, {"student_id": student_id}, order_by="uploaded_at", desc=True
        )
        item["applications"] = self.repos.applications.list(
            college_id, {"student_id": student_id}, order_by="applied_at", desc=True
        )
        item["placements"] = self.repos.placements.list(
            college_id, {"student_id": student_id}, order_by="created_at", desc=True
        )
        return item

    def list_students(
        self,
        college_id: str,
        *,
        batch_id: str | None = None,
        branch: str | None = None,
        graduation_year: int | None = None,
        min_cgpa: float | None = None,
        max_active_backlogs: int | None = None,
        status: str | None = None,
        search: str = "",
    ) -> list[dict[str, Any]]:
        filters: dict[str, Any] = {}
        if batch_id:
            filters["batch_id"] = batch_id
        if branch:
            filters["branch"] = branch.strip().upper()
        if graduation_year is not None:
            filters["graduation_year"] = int(graduation_year)
        if status and status in {"active", "archived"}:
            filters["status"] = status

        students = self.repos.students.list(
            college_id, filters, order_by="usn", desc=False
        )
        batches = {
            b["id"]: b["name"]
            for b in self.repos.batches.list(college_id, order_by=None)
        }
        q = search.strip().lower()
        results: list[dict[str, Any]] = []
        for s in students:
            if min_cgpa is not None and float(s.get("cgpa", 0)) < float(min_cgpa):
                continue
            if (
                max_active_backlogs is not None
                and int(s.get("active_backlogs", 0)) > int(max_active_backlogs)
            ):
                continue
            if q and q not in (
                f"{s['usn']} {s['full_name']} {s['email']} {s['branch']} {batches.get(s['batch_id'], '')}"
            ).lower():
                continue
            item = self._sanitize_student(s)
            item["batch_name"] = batches.get(s["batch_id"], "")
            results.append(item)
        return results

    def validate_import_rows(
        self,
        college_id: str,
        *,
        batch_id: str,
        raw_rows: list[dict[str, Any]],
        mapping: dict[str, str],
    ) -> dict[str, Any]:
        """Validate Excel/CSV rows against DB duplicates, batch existence, and field rules."""
        batch = self.repos.batches.get(college_id, batch_id)
        if not batch:
            raise ServiceError("Selected batch does not exist.", 404)

        existing_students = self.repos.students.list(college_id, order_by=None)
        existing_usns = {s["usn"].strip().upper() for s in existing_students}
        existing_emails = {s["email"].strip().lower() for s in existing_students}

        seen_usns: set[str] = set()
        seen_emails: set[str] = set()
        valid_records: list[dict[str, Any]] = []
        invalid_rows: list[dict[str, Any]] = []

        for idx, raw in enumerate(raw_rows, start=2):
            mapped: dict[str, Any] = {"batch_id": batch_id}
            for field, col_name in mapping.items():
                if col_name and col_name in raw:
                    mapped[field] = raw[col_name]
            if not mapped.get("graduation_year"):
                mapped["graduation_year"] = batch["graduation_year"]

            reasons: list[str] = []
            try:
                cleaned = self._validate_student_payload(
                    college_id, mapped, partial=False
                )
            except ServiceError as exc:
                reasons.append(str(exc))
                cleaned = {}

            if cleaned:
                usn = cleaned["usn"]
                email = cleaned["email"]
                if usn in existing_usns:
                    reasons.append(f"Duplicate USN in database: {usn}")
                elif usn in seen_usns:
                    reasons.append(f"Duplicate USN within uploaded file: {usn}")
                if email in existing_emails:
                    reasons.append(f"Duplicate email in database: {email}")
                elif email in seen_emails:
                    reasons.append(f"Duplicate email within uploaded file: {email}")

                if not reasons:
                    seen_usns.add(usn)
                    seen_emails.add(email)
                    if cleaned.get("total_backlogs", 0) < cleaned.get("active_backlogs", 0):
                        cleaned["total_backlogs"] = cleaned["active_backlogs"]
                    valid_records.append({"row_number": idx, "data": cleaned})
                    continue

            invalid_rows.append(
                {
                    "row_number": idx,
                    "raw": {str(k): "" if v is None else str(v) for k, v in raw.items()},
                    "reasons": reasons or ["Validation failed."],
                }
            )

        return {
            "batch": batch,
            "total_rows": len(raw_rows),
            "valid_count": len(valid_records),
            "invalid_count": len(invalid_rows),
            "valid_records": valid_records,
            "invalid_rows": invalid_rows,
        }

    def commit_import(
        self,
        college_id: str,
        *,
        batch_id: str,
        raw_rows: list[dict[str, Any]],
        mapping: dict[str, str],
    ) -> dict[str, Any]:
        """Validate and persist valid rows into the selected batch."""
        preview = self.validate_import_rows(
            college_id, batch_id=batch_id, raw_rows=raw_rows, mapping=mapping
        )
        imported: list[dict[str, Any]] = []
        failed = list(preview["invalid_rows"])

        for item in preview["valid_records"]:
            try:
                created = self.repos.students.create(college_id, item["data"])
                imported.append(self._sanitize_student(created))
            except Exception as exc:
                failed.append(
                    {
                        "row_number": item["row_number"],
                        "raw": item["data"],
                        "reasons": [str(exc)],
                    }
                )

        return {
            "batch_id": batch_id,
            "batch_name": preview["batch"]["name"],
            "total_rows": preview["total_rows"],
            "imported_count": len(imported),
            "failed_count": len(failed),
            "imported": imported,
            "failed_rows": failed,
        }

    def build_error_report_csv(self, failed_rows: list[dict[str, Any]]) -> bytes:
        """Build a downloadable CSV report of rejected import rows and reasons."""
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["row_number", "reasons", "raw_data"])
        for row in failed_rows:
            writer.writerow(
                [
                    row.get("row_number", ""),
                    " | ".join(row.get("reasons", [])),
                    str(row.get("raw", {})),
                ]
            )
        return buf.getvalue().encode("utf-8")

    def export_students_xlsx(self, students: list[dict[str, Any]]) -> bytes:
        """Export filtered or batch-wise students as an Excel workbook."""
        wb = Workbook()
        ws = wb.active
        ws.title = "Students"
        headers = [
            "USN",
            "Full Name",
            "Email",
            "Batch",
            "Branch",
            "Graduation Year",
            "Semester",
            "CGPA",
            "Active Backlogs",
            "Total Backlogs",
            "Phone",
            "Activated",
            "Status",
        ]
        ws.append(headers)
        for s in students:
            ws.append(
                [
                    s.get("usn", ""),
                    s.get("full_name", ""),
                    s.get("email", ""),
                    s.get("batch_name", ""),
                    s.get("branch", ""),
                    s.get("graduation_year", ""),
                    s.get("semester", ""),
                    s.get("cgpa", 0),
                    s.get("active_backlogs", 0),
                    s.get("total_backlogs", 0),
                    s.get("phone", ""),
                    "Yes" if s.get("is_activated") else "No",
                    s.get("status", ""),
                ]
            )
        out = io.BytesIO()
        wb.save(out)
        return out.getvalue()

    @staticmethod
    def _sanitize_student(student: dict[str, Any]) -> dict[str, Any]:
        safe = dict(student)
        safe.pop("password_hash", None)
        return safe

"""Student management, Google Form generator, and multi-step Excel/CSV import service."""

from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime
from typing import Any

from openpyxl import Workbook, load_workbook

from app.repositories import (
    DuplicateRecordError,
    RepositoryRegistry,
    StorageStore,
    utc_now_iso,
)
from app.security import UnsafeURLError, hash_password, validate_external_url
from app.services.batch_service import ServiceError

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
DATE_FORMATS = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d", "%m/%d/%Y")

STANDARD_STUDENT_FIELDS = [
    "id_card_number",
    "usn",
    "full_name",
    "email",
    "dob",
    "batch",
    "branch",
    "graduation_year",
    "semester",
    "cgpa",
    "active_backlogs",
    "total_backlogs",
    "phone",
]

AUTO_MAPPING_SYNONYMS: dict[str, set[str]] = {
    "id_card_number": {
        "id card number",
        "id_card_number",
        "id card",
        "idcard number",
        "id number",
        "card number",
    },
    "usn": {
        "usn",
        "student id",
        "student_id",
        "roll no",
        "roll_no",
        "university seat number",
    },
    "full_name": {
        "full name",
        "full_name",
        "name",
        "student name",
        "student_name",
    },
    "email": {
        "email",
        "institutional email",
        "college email",
        "email address",
        "email_id",
    },
    "dob": {
        "dob",
        "date of birth",
        "date_of_birth",
        "birth date",
        "birthdate",
    },
    "batch": {
        "batch",
        "batch name",
        "academic batch",
        "select batch",
    },
    "branch": {
        "branch",
        "department",
        "dept",
        "stream",
        "branch/department",
    },
    "graduation_year": {
        "graduation year",
        "graduation_year",
        "grad year",
        "passing year",
    },
    "semester": {"semester", "sem", "current semester"},
    "cgpa": {"cgpa", "gpa", "aggregate cgpa", "current cgpa"},
    "active_backlogs": {
        "active backlogs",
        "active_backlogs",
        "current backlogs",
        "backlogs",
    },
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
    raise ValueError(
        f"Invalid DOB format '{text}'. Use YYYY-MM-DD or DD/MM/YYYY."
    )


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
    headers = [
        str(h).strip() if h is not None else f"Column_{i+1}"
        for i, h in enumerate(raw_headers)
    ]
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
    """Placement-cell-controlled student CRUD, Excel import, GForm generation, and export."""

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

        if not partial or "id_card_number" in payload or "usn" in payload:
            raw_card = str(payload.get("id_card_number") or "").strip().upper()
            raw_usn = str(payload.get("usn") or "").strip().upper()
            if not partial:
                id_card = raw_card or raw_usn
                usn = raw_usn or raw_card
                if not id_card:
                    raise ServiceError("ID card number is mandatory.")
                cleaned["id_card_number"] = id_card
                cleaned["usn"] = usn
                cleaned["password_hash"] = hash_password(id_card)
                cleaned["is_activated"] = True
                cleaned["activated_at"] = utc_now_iso()
            else:
                if "id_card_number" in payload:
                    if not raw_card:
                        raise ServiceError("ID card number cannot be empty.")
                    cleaned["id_card_number"] = raw_card
                    cleaned["password_hash"] = hash_password(raw_card)
                if "usn" in payload:
                    if not raw_usn:
                        raise ServiceError("USN cannot be empty.")
                    cleaned["usn"] = raw_usn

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

        if (
            "graduation_year" in payload
            and payload.get("graduation_year") not in (None, "")
        ):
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
                cgpa = round(float(raw_cgpa if raw_cgpa not in (None, "") else 0.0), 2)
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
                "A student with the same ID card number, USN, or email already exists.",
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
                "Another student already uses that ID card number, USN, or email.", 409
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

        forbidden = {
            "id_card_number",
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
        for text_key in (
            "phone",
            "bio",
            "linkedin_url",
            "github_url",
            "portfolio_url",
        ):
            if text_key in payload:
                val = str(payload.get(text_key) or "").strip()[:1000]
                if text_key in {"linkedin_url", "github_url", "portfolio_url"} and val:
                    try:
                        val = validate_external_url(val, field_name=text_key)
                    except UnsafeURLError as exc:
                        raise ServiceError(str(exc), 400) from exc
                updates[text_key] = val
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
                f"{s.get('id_card_number', '')} {s['usn']} {s['full_name']} {s['email']} {s['branch']} {batches.get(s['batch_id'], '')}"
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
        """Validate Excel/CSV rows against DB duplicates, batch rules, and mandatory fields."""
        default_batch = self.repos.batches.get(college_id, batch_id) if batch_id else None
        all_batches = self.repos.batches.list(college_id, order_by=None)
        batches_by_name = {b["name"].strip().lower(): b for b in all_batches}
        if not default_batch and "batch" not in mapping:
            raise ServiceError("Selected batch does not exist.", 404)

        existing_students = self.repos.students.list(college_id, order_by=None)
        existing_cards = {
            str(s.get("id_card_number", "")).strip().upper()
            for s in existing_students
            if s.get("id_card_number")
        }
        existing_usns = {s["usn"].strip().upper() for s in existing_students}
        existing_emails = {s["email"].strip().lower() for s in existing_students}

        seen_cards: set[str] = set()
        seen_usns: set[str] = set()
        seen_emails: set[str] = set()
        valid_records: list[dict[str, Any]] = []
        invalid_rows: list[dict[str, Any]] = []

        for idx, raw in enumerate(raw_rows, start=2):
            mapped: dict[str, Any] = {}
            for field, col_name in mapping.items():
                if col_name and col_name in raw:
                    mapped[field] = raw[col_name]

            reasons: list[str] = []
            row_batch = default_batch
            if mapped.get("batch"):
                b_name = str(mapped.pop("batch")).strip()
                matched_b = batches_by_name.get(b_name.lower())
                if not matched_b:
                    reasons.append(
                        f"Batch '{b_name}' not found in Admin Batch Management."
                    )
                else:
                    row_batch = matched_b

            if row_batch:
                mapped["batch_id"] = row_batch["id"]
                if not mapped.get("graduation_year"):
                    mapped["graduation_year"] = row_batch["graduation_year"]
            elif not reasons:
                reasons.append("Target batch is required.")

            cleaned: dict[str, Any] = {}
            if not reasons:
                try:
                    cleaned = self._validate_student_payload(
                        college_id, mapped, partial=False
                    )
                except ServiceError as exc:
                    reasons.append(str(exc))

            if cleaned and not reasons:
                card = cleaned["id_card_number"]
                usn = cleaned["usn"]
                email = cleaned["email"]
                if card in existing_cards:
                    reasons.append(f"Duplicate ID card number in database: {card}")
                elif card in seen_cards:
                    reasons.append(
                        f"Duplicate ID card number within uploaded file: {card}"
                    )
                if usn in existing_usns:
                    reasons.append(f"Duplicate USN in database: {usn}")
                elif usn in seen_usns:
                    reasons.append(f"Duplicate USN within uploaded file: {usn}")
                if email in existing_emails:
                    reasons.append(f"Duplicate email in database: {email}")
                elif email in seen_emails:
                    reasons.append(f"Duplicate email within uploaded file: {email}")

                if not reasons:
                    seen_cards.add(card)
                    seen_usns.add(usn)
                    seen_emails.add(email)
                    if cleaned.get("total_backlogs", 0) < cleaned.get(
                        "active_backlogs", 0
                    ):
                        cleaned["total_backlogs"] = cleaned["active_backlogs"]
                    valid_records.append({"row_number": idx, "data": cleaned})
                    continue

            invalid_rows.append(
                {
                    "row_number": idx,
                    "raw": {
                        str(k): "" if v is None else str(v) for k, v in raw.items()
                    },
                    "reasons": reasons or ["Validation failed."],
                }
            )

        return {
            "batch": default_batch,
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
        """Validate and persist valid rows into the selected or matched batches."""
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
                        "raw": {
                            k: v
                            for k, v in item["data"].items()
                            if k != "password_hash"
                        },
                        "reasons": [str(exc)],
                    }
                )

        return {
            "batch_id": batch_id,
            "batch_name": preview["batch"]["name"] if preview["batch"] else "",
            "total_rows": preview["total_rows"],
            "imported_count": len(imported),
            "failed_count": len(failed),
            "imported": imported,
            "failed_rows": failed,
        }

    def generate_google_form_script(
        self, college_id: str, *, api_batches_url: str = ""
    ) -> str:
        """Generate a Google Apps Script (.gs) dynamically populated with admin-created active batches."""
        active_batches = self.repos.batches.list(
            college_id,
            {"status": "active"},
            order_by="graduation_year",
            desc=True,
        )
        batch_names = [b["name"] for b in active_batches]
        if not batch_names:
            raise ServiceError(
                "Create at least one active batch in Batch Management before generating the Google Form script.",
                400,
            )

        batches_json = json.dumps(batch_names)
        url_literal = json.dumps(api_batches_url)
        return f"""/**
 * PlaceMind Student Registration Google Form Generator (Google Apps Script)
 * Generated dynamically from PlaceMind Batch Management.
 *
 * How to use:
 * 1. Go to https://script.google.com and create a New Project.
 * 2. Paste this entire script and save.
 * 3. Run createPlaceMindStudentForm() and authorize Google Forms & Sheets access.
 * 4. Share the generated Form URL with students.
 * 5. Export responses as Excel (.xlsx) from the linked Google Sheet and upload in PlaceMind -> Student Management -> Import Excel.
 */

const PLACEMIND_BATCHES_API_URL = {url_literal};
const DEFAULT_BATCH_OPTIONS = {batches_json};
const BRANCH_OPTIONS = ["CSE", "ISE", "AIML", "ECE", "EEE", "MECH", "CIVIL", "AIDS", "CSBS"];

function fetchLatestBatchOptions_() {{
  if (PLACEMIND_BATCHES_API_URL) {{
    try {{
      const resp = UrlFetchApp.fetch(PLACEMIND_BATCHES_API_URL, {{ muteHttpExceptions: true }});
      if (resp.getResponseCode() === 200) {{
        const parsed = JSON.parse(resp.getContentText());
        if (parsed.batches && parsed.batches.length > 0) {{
          return parsed.batches.map(function (b) {{ return b.name; }});
        }}
      }}
    }} catch (err) {{
      Logger.log("Using embedded batch list because API fetch failed: " + err);
    }}
  }}
  return DEFAULT_BATCH_OPTIONS;
}}

function createPlaceMindStudentForm() {{
  const batchChoices = fetchLatestBatchOptions_();
  const form = FormApp.create("PlaceMind — Student Placement Registration");
  form.setDescription(
    "Submit your verified academic details for PlaceMind Campus Placement Portal. " +
    "Your Institutional Email, Date of Birth, and ID Card Number will be used for portal login."
  );
  form.setCollectEmail(false);
  form.setAllowResponseEdits(false);

  form.addTextItem().setTitle("Full Name").setRequired(true);

  const emailItem = form.addTextItem().setTitle("Institutional Email").setRequired(true);
  emailItem.setValidation(FormApp.createTextValidation().requireTextIsEmail().build());

  form.addDateItem().setTitle("Date of Birth").setRequired(true);

  form.addTextItem()
    .setTitle("ID Card Number")
    .setHelpText("Primary institutional ID card number (used as your main PlaceMind login password).")
    .setRequired(true);

  form.addTextItem()
    .setTitle("USN")
    .setHelpText("University Seat Number (if same as ID Card Number, re-enter it).")
    .setRequired(false);

  const batchItem = form.addListItem().setTitle("Batch").setRequired(true);
  batchItem.setChoiceValues(batchChoices);

  const branchItem = form.addListItem().setTitle("Branch").setRequired(true);
  branchItem.setChoiceValues(BRANCH_OPTIONS);

  const semItem = form.addTextItem().setTitle("Semester").setRequired(false);
  semItem.setValidation(FormApp.createTextValidation().requireNumberBetween(1, 12).build());

  const cgpaItem = form.addTextItem().setTitle("CGPA").setRequired(true);
  cgpaItem.setValidation(FormApp.createTextValidation().requireNumberBetween(0, 10).build());

  const activeBl = form.addTextItem().setTitle("Active Backlogs").setRequired(true);
  activeBl.setValidation(FormApp.createTextValidation().requireWholeNumber().build());

  const totalBl = form.addTextItem().setTitle("Total Backlogs").setRequired(false);
  totalBl.setValidation(FormApp.createTextValidation().requireWholeNumber().build());

  form.addTextItem().setTitle("Phone Number").setRequired(false);

  const sheet = SpreadsheetApp.create("PlaceMind Student Responses");
  form.setDestination(FormApp.DestinationType.SPREADSHEET, sheet.getId());

  Logger.log("Form Published URL: " + form.getPublishedUrl());
  Logger.log("Form Edit URL: " + form.getEditUrl());
  Logger.log("Linked Spreadsheet URL: " + sheet.getUrl());
  return {{
    formUrl: form.getPublishedUrl(),
    editUrl: form.getEditUrl(),
    sheetUrl: sheet.getUrl(),
    batches: batchChoices
  }};
}}
"""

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
            "ID Card Number",
            "USN",
            "Full Name",
            "Email",
            "DOB",
            "Batch",
            "Branch",
            "Graduation Year",
            "Semester",
            "CGPA",
            "Active Backlogs",
            "Total Backlogs",
            "Phone",
            "Status",
        ]
        ws.append(headers)
        for s in students:
            ws.append(
                [
                    s.get("id_card_number", ""),
                    s.get("usn", ""),
                    s.get("full_name", ""),
                    s.get("email", ""),
                    s.get("dob", ""),
                    s.get("batch_name", ""),
                    s.get("branch", ""),
                    s.get("graduation_year", ""),
                    s.get("semester", ""),
                    s.get("cgpa", 0),
                    s.get("active_backlogs", 0),
                    s.get("total_backlogs", 0),
                    s.get("phone", ""),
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

"""Strict file upload validation using extension, MIME type, size, and magic bytes."""

from __future__ import annotations

import hashlib
import io
import zipfile
from dataclasses import dataclass

MAX_RESUME_BYTES = 10 * 1024 * 1024  # 10 MB
MAX_DOC_BYTES = 15 * 1024 * 1024  # 15 MB
MAX_LOGO_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_EXCEL_BYTES = 10 * 1024 * 1024  # 10 MB


class FileValidationError(ValueError):
    """Raised when an uploaded file fails security or format validation."""


@dataclass
class ValidatedFile:
    filename: str
    content: bytes
    mime_type: str
    size_bytes: int
    sha256: str


def _safe_filename(name: str) -> str:
    cleaned = "".join(c for c in (name or "upload") if c.isalnum() or c in "._- ")
    return cleaned.strip() or "upload"


def validate_resume_file(
    filename: str, content: bytes, declared_mime: str = ""
) -> ValidatedFile:
    """Validate uploaded PDF or DOCX resume by magic bytes, structure, and size."""
    safe_name = _safe_filename(filename)
    lower = safe_name.lower()
    if not content:
        raise FileValidationError("Uploaded resume file is empty.")
    if len(content) > MAX_RESUME_BYTES:
        raise FileValidationError("Resume exceeds maximum size of 10 MB.")

    sha = hashlib.sha256(content).hexdigest()
    if lower.endswith(".pdf"):
        if declared_mime and declared_mime not in {
            "application/pdf",
            "application/octet-stream",
            "application/x-pdf",
        }:
            raise FileValidationError("Invalid MIME type for PDF resume.")
        if not content.lstrip().startswith(b"%PDF-"):
            raise FileValidationError("File content is not a valid PDF header.")
        return ValidatedFile(
            filename=safe_name,
            content=content,
            mime_type="application/pdf",
            size_bytes=len(content),
            sha256=sha,
        )

    if lower.endswith(".docx"):
        allowed_docx = {
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "application/octet-stream",
            "application/zip",
        }
        if declared_mime and declared_mime not in allowed_docx:
            raise FileValidationError("Invalid MIME type for DOCX resume.")
        if not content.startswith(b"PK\x03\x04"):
            raise FileValidationError("File content is not a valid DOCX archive.")
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as zf:
                if "word/document.xml" not in zf.namelist():
                    raise FileValidationError(
                        "DOCX archive is missing word/document.xml."
                    )
        except zipfile.BadZipFile as exc:
            raise FileValidationError("Corrupted DOCX file.") from exc
        return ValidatedFile(
            filename=safe_name,
            content=content,
            mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            size_bytes=len(content),
            sha256=sha,
        )

    raise FileValidationError("Only PDF and DOCX resume files are supported.")


def validate_drive_document(
    filename: str, content: bytes, declared_mime: str = ""
) -> ValidatedFile:
    """Validate JD PDFs, presentations, or instruction documents."""
    safe_name = _safe_filename(filename)
    lower = safe_name.lower()
    if not content:
        raise FileValidationError("Uploaded document is empty.")
    if len(content) > MAX_DOC_BYTES:
        raise FileValidationError("Document exceeds maximum size of 15 MB.")
    sha = hashlib.sha256(content).hexdigest()

    if lower.endswith(".pdf"):
        if not content.lstrip().startswith(b"%PDF-"):
            raise FileValidationError("Invalid PDF document.")
        return ValidatedFile(
            safe_name, content, "application/pdf", len(content), sha
        )
    if lower.endswith(".docx"):
        if not content.startswith(b"PK\x03\x04"):
            raise FileValidationError("Invalid DOCX document.")
        return ValidatedFile(
            safe_name,
            content,
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            len(content),
            sha,
        )
    if lower.endswith(".pptx"):
        if not content.startswith(b"PK\x03\x04"):
            raise FileValidationError("Invalid PPTX document.")
        return ValidatedFile(
            safe_name,
            content,
            "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            len(content),
            sha,
        )
    if lower.endswith(".txt"):
        return ValidatedFile(safe_name, content, "text/plain", len(content), sha)
    raise FileValidationError("Supported document formats: PDF, DOCX, PPTX, TXT.")


def validate_logo_image(filename: str, content: bytes) -> ValidatedFile:
    """Validate PNG/JPEG/WEBP company logo uploads."""
    safe_name = _safe_filename(filename)
    if not content:
        raise FileValidationError("Image file is empty.")
    if len(content) > MAX_LOGO_BYTES:
        raise FileValidationError("Logo exceeds maximum size of 5 MB.")
    sha = hashlib.sha256(content).hexdigest()
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return ValidatedFile(safe_name, content, "image/png", len(content), sha)
    if content.startswith(b"\xff\xd8\xff"):
        return ValidatedFile(safe_name, content, "image/jpeg", len(content), sha)
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return ValidatedFile(safe_name, content, "image/webp", len(content), sha)
    raise FileValidationError("Only PNG, JPEG, or WEBP logo images are allowed.")


def validate_excel_file(filename: str, content: bytes) -> ValidatedFile:
    """Validate .xlsx or .csv student import spreadsheets."""
    safe_name = _safe_filename(filename)
    lower = safe_name.lower()
    if not content:
        raise FileValidationError("Uploaded spreadsheet is empty.")
    if len(content) > MAX_EXCEL_BYTES:
        raise FileValidationError("Spreadsheet exceeds maximum size of 10 MB.")
    sha = hashlib.sha256(content).hexdigest()
    if lower.endswith(".xlsx"):
        if not content.startswith(b"PK\x03\x04"):
            raise FileValidationError("Invalid .xlsx Excel archive.")
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as zf:
                if not any(n.startswith("xl/") for n in zf.namelist()):
                    raise FileValidationError("Invalid Excel workbook structure.")
        except zipfile.BadZipFile as exc:
            raise FileValidationError("Corrupted .xlsx file.") from exc
        return ValidatedFile(
            safe_name,
            content,
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            len(content),
            sha,
        )
    if lower.endswith(".csv"):
        try:
            content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise FileValidationError("CSV file must be UTF-8 encoded.") from exc
        return ValidatedFile(safe_name, content, "text/csv", len(content), sha)
    raise FileValidationError("Only .xlsx and .csv files are supported for import.")


def validate_typed_student_document(
    filename: str,
    content: bytes,
    expected_type: str,
    declared_mime: str = "",
) -> ValidatedFile:
    """Validate a student's dynamic JD document upload against expected_type (pdf|word|csv|image)."""
    t = str(expected_type or "").strip().lower()
    if not content:
        raise FileValidationError("Uploaded document is empty.")
    if len(content) > MAX_DOC_BYTES:
        raise FileValidationError("Document exceeds maximum size of 15 MB.")
    safe_name = _safe_filename(filename)
    lower = safe_name.lower()
    sha = hashlib.sha256(content).hexdigest()

    if t == "pdf":
        if not lower.endswith(".pdf") or not content.lstrip().startswith(b"%PDF-"):
            raise FileValidationError(f"Expected a valid PDF file for '{safe_name}'.")
        return ValidatedFile(safe_name, content, "application/pdf", len(content), sha)

    if t == "word":
        if lower.endswith(".docx"):
            return validate_resume_file(safe_name, content, declared_mime)
        if lower.endswith(".doc") and content.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
            return ValidatedFile(safe_name, content, "application/msword", len(content), sha)
        raise FileValidationError(
            f"Expected a valid Word (.docx or .doc) file for '{safe_name}'."
        )

    if t == "csv":
        if not lower.endswith(".csv"):
            raise FileValidationError(f"Expected a .csv file for '{safe_name}'.")
        try:
            decoded = content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise FileValidationError("CSV file must be UTF-8 encoded.") from exc
        if not decoded.strip():
            raise FileValidationError("Uploaded CSV file is empty.")
        return ValidatedFile(safe_name, content, "text/csv", len(content), sha)

    if t == "image":
        return validate_logo_image(safe_name, content)

    raise FileValidationError(f"Unsupported document type '{expected_type}'.")

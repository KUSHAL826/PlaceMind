"""Security package exports."""

from app.security.auth import (
    clear_authenticated_session,
    get_current_session_user,
    hash_password,
    record_audit_log,
    require_admin,
    require_auth,
    require_student,
    set_authenticated_session,
    sign_ats_score,
    verify_ats_score,
    verify_password,
)
from app.security.file_validation import (
    FileValidationError,
    ValidatedFile,
    validate_drive_document,
    validate_excel_file,
    validate_logo_image,
    validate_resume_file,
    validate_typed_student_document,
)
from app.security.headers import (
    ensure_csrf_token,
    register_security_hooks,
    verify_csrf_token,
)
from app.security.rate_limit import RateLimiter
from app.security.sanitizer import clean_text, html_to_plain_text, sanitize_html
from app.security.url_guard import (
    UnsafeURLError,
    sanitize_request_base_url,
    validate_external_url,
)

__all__ = [
    "FileValidationError",
    "RateLimiter",
    "UnsafeURLError",
    "ValidatedFile",
    "clean_text",
    "clear_authenticated_session",
    "ensure_csrf_token",
    "get_current_session_user",
    "hash_password",
    "html_to_plain_text",
    "record_audit_log",
    "register_security_hooks",
    "require_admin",
    "require_auth",
    "require_student",
    "sanitize_html",
    "sanitize_request_base_url",
    "set_authenticated_session",
    "sign_ats_score",
    "validate_drive_document",
    "validate_excel_file",
    "validate_external_url",
    "validate_logo_image",
    "validate_resume_file",
    "validate_typed_student_document",
    "verify_ats_score",
    "verify_csrf_token",
    "verify_password",
]

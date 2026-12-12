"""Security package exports."""

from app.security.auth import (
    clear_authenticated_session,
    generate_otp,
    get_current_session_user,
    hash_otp,
    hash_password,
    record_audit_log,
    require_admin,
    require_auth,
    require_student,
    set_authenticated_session,
    verify_password,
)
from app.security.file_validation import (
    FileValidationError,
    ValidatedFile,
    validate_drive_document,
    validate_excel_file,
    validate_logo_image,
    validate_resume_file,
)
from app.security.headers import (
    ensure_csrf_token,
    register_security_hooks,
    verify_csrf_token,
)
from app.security.rate_limit import RateLimiter
from app.security.sanitizer import clean_text, html_to_plain_text, sanitize_html

__all__ = [
    "FileValidationError",
    "RateLimiter",
    "ValidatedFile",
    "clean_text",
    "clear_authenticated_session",
    "ensure_csrf_token",
    "generate_otp",
    "get_current_session_user",
    "hash_otp",
    "hash_password",
    "html_to_plain_text",
    "record_audit_log",
    "register_security_hooks",
    "require_admin",
    "require_auth",
    "require_student",
    "sanitize_html",
    "set_authenticated_session",
    "validate_drive_document",
    "validate_excel_file",
    "validate_logo_image",
    "validate_resume_file",
    "verify_csrf_token",
    "verify_password",
]

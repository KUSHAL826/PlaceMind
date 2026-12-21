"""Session authentication, password hashing, and RBAC decorators."""

from __future__ import annotations

import functools
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from flask import current_app, g, jsonify, request, session
from werkzeug.security import check_password_hash, generate_password_hash


def hash_password(password: str) -> str:
    """Hash a password with Werkzeug's strong salted hash."""
    return generate_password_hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    """Verify a plaintext password against its stored hash."""
    if not password or not password_hash:
        return False
    return check_password_hash(password_hash, password)


def set_authenticated_session(
    *,
    role: str,
    user_id: str,
    college_id: str,
    email: str,
    full_name: str,
) -> None:
    """Create an authenticated session with explicit expiration timestamp."""
    csrf_token = session.get("_csrf_token") or secrets.token_urlsafe(32)
    session.clear()
    session.permanent = True
    lifetime_mins = int(current_app.config.get("SESSION_LIFETIME_MINUTES", 480))
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=lifetime_mins)
    session["_csrf_token"] = csrf_token
    session["role"] = role
    session["user_id"] = user_id
    session["college_id"] = college_id
    session["email"] = email
    session["full_name"] = full_name
    session["expires_at"] = expires_at.isoformat()


def clear_authenticated_session() -> None:
    """Log out user while retaining a fresh CSRF token."""
    session.clear()
    session["_csrf_token"] = secrets.token_urlsafe(32)


def get_current_session_user() -> dict[str, Any] | None:
    """Validate active session, expiry, and DB record."""
    role = session.get("role")
    user_id = session.get("user_id")
    college_id = session.get("college_id")
    expires_at_raw = session.get("expires_at")
    if not role or not user_id or not college_id or not expires_at_raw:
        return None
    try:
        expires_at = datetime.fromisoformat(str(expires_at_raw))
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
    except ValueError:
        clear_authenticated_session()
        return None

    if datetime.now(timezone.utc) >= expires_at:
        clear_authenticated_session()
        return None

    repos = current_app.extensions["repos"]
    if role == "admin":
        user = repos.admins.get(college_id, user_id)
        if not user or not user.get("is_active", True):
            clear_authenticated_session()
            return None
        return {
            "role": "admin",
            "user_id": user["id"],
            "college_id": user["college_id"],
            "email": user["email"],
            "full_name": user["full_name"],
            "admin_role": user.get("role", "placement_admin"),
        }

    if role == "student":
        student = repos.students.get(college_id, user_id)
        if not student or student.get("status") != "active":
            clear_authenticated_session()
            return None
        return {
            "role": "student",
            "user_id": student["id"],
            "college_id": student["college_id"],
            "email": student["email"],
            "full_name": student["full_name"],
            "id_card_number": student.get("id_card_number", ""),
            "usn": student["usn"],
            "batch_id": student["batch_id"],
            "branch": student["branch"],
        }

    clear_authenticated_session()
    return None


def require_auth(role: str | None = None) -> Callable:
    """Decorator enforcing authenticated session and optional exact role match."""

    def decorator(fn: Callable) -> Callable:
        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any):
            user = get_current_session_user()
            if not user:
                return (
                    jsonify(
                        {
                            "error": "Authentication required or session expired.",
                            "code": "unauthorized",
                        }
                    ),
                    401,
                )
            if role and user["role"] != role:
                return (
                    jsonify(
                        {
                            "error": "Forbidden: insufficient role permissions.",
                            "code": "forbidden",
                        }
                    ),
                    403,
                )
            g.current_user = user
            return fn(*args, **kwargs)

        return wrapper

    return decorator


require_admin = require_auth("admin")
require_student = require_auth("student")


def record_audit_log(
    *,
    college_id: str,
    actor_type: str,
    actor_id: str | None,
    actor_email: str,
    action: str,
    entity_type: str,
    entity_id: str = "",
    details: dict[str, Any] | None = None,
) -> None:
    """Persist an immutable audit log entry."""
    repos = current_app.extensions["repos"]
    ip_addr = request.headers.get("X-Forwarded-For", request.remote_addr or "")
    repos.audit_logs.create(
        college_id,
        {
            "actor_type": actor_type,
            "actor_id": actor_id,
            "actor_email": actor_email,
            "action": action,
            "entity_type": entity_type,
            "entity_id": str(entity_id),
            "details": details or {},
            "ip_address": ip_addr[:64],
        },
    )


def _ats_signing_key(secret_key: str | None = None) -> bytes:
    if secret_key:
        return str(secret_key).encode("utf-8")
    try:
        from flask import has_app_context

        if has_app_context():
            key = current_app.config.get("SECRET_KEY") or ""
            if key:
                return str(key).encode("utf-8")
    except Exception:
        pass
    import os

    return (
        os.environ.get("FLASK_SECRET_KEY")
        or "placemind-dev-ats-signing-key"
    ).encode("utf-8")


def sign_ats_score(
    *,
    college_id: str,
    drive_id: str,
    student_id: str,
    resume_sha256: str,
    jd_version: int,
    ats_score: float,
    secret_key: str | None = None,
) -> str:
    """Create an HMAC-SHA256 integrity signature for a precomputed ATS assessment."""
    payload = (
        f"{college_id}|{drive_id}|{student_id}|{resume_sha256}|"
        f"{int(jd_version)}|{round(float(ats_score), 2):.2f}"
    ).encode("utf-8")
    return hmac.new(_ats_signing_key(secret_key), payload, hashlib.sha256).hexdigest()


def verify_ats_score(
    assessment: dict[str, Any],
    *,
    college_id: str,
    secret_key: str | None = None,
) -> bool:
    """Verify HMAC-SHA256 integrity signature attached to an ATS assessment."""
    meta = assessment.get("model_metadata") or {}
    sig = str(meta.get("score_signature") or "").strip()
    if not sig:
        return False
    expected = sign_ats_score(
        college_id=college_id,
        drive_id=str(assessment.get("drive_id") or ""),
        student_id=str(assessment.get("student_id") or ""),
        resume_sha256=str(assessment.get("resume_sha256") or ""),
        jd_version=int(assessment.get("jd_version", 1)),
        ats_score=float(assessment.get("ats_score", 0.0)),
        secret_key=secret_key,
    )
    return hmac.compare_digest(sig, expected)

"""Authentication & session endpoints for Placement Admin (password-only) and Students."""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from flask import Blueprint, current_app, jsonify, request

from app.repositories import utc_now_iso
from app.security import (
    clear_authenticated_session,
    ensure_csrf_token,
    get_current_session_user,
    hash_otp,
    hash_password,
    record_audit_log,
    set_authenticated_session,
    verify_password,
)

auth_bp = Blueprint("auth", __name__, url_prefix="/api/auth")


def _default_college():
    repos = current_app.extensions["repos"]
    college = repos.colleges.get_by_code("BMSIT")
    if college:
        return college
    colleges = repos.colleges.list_active()
    return colleges[0] if colleges else None


@auth_bp.get("/csrf")
def get_csrf():
    return jsonify({"csrf_token": ensure_csrf_token()})


@auth_bp.get("/me")
def get_me():
    user = get_current_session_user()
    if not user:
        return jsonify({"authenticated": False, "csrf_token": ensure_csrf_token()})
    repos = current_app.extensions["repos"]
    college = repos.colleges.get_by_id(user["college_id"])
    return jsonify(
        {
            "authenticated": True,
            "user": user,
            "college": {
                "id": college["id"],
                "code": college["code"],
                "name": college["name"],
            }
            if college
            else None,
            "csrf_token": ensure_csrf_token(),
        }
    )


@auth_bp.post("/admin/login")
def admin_login():
    """Password-only Placement Admin login."""
    data = request.get_json(silent=True) or {}
    password = str(data.get("password") or "")
    college_code = str(data.get("college_code") or "").strip().upper()

    if not password:
        return jsonify({"error": "Admin password is required."}), 400

    limiter = current_app.extensions["rate_limiter"]
    ip = request.headers.get("X-Forwarded-For", request.remote_addr or "unknown")
    allowed, retry_after = limiter.is_allowed(
        f"admin_login:{ip}", max_requests=8, window_seconds=300
    )
    if not allowed:
        return (
            jsonify(
                {
                    "error": f"Too many login attempts. Try again in {retry_after} seconds."
                }
            ),
            429,
        )

    repos = current_app.extensions["repos"]
    college = (
        repos.colleges.get_by_code(college_code) if college_code else _default_college()
    )
    if not college:
        return jsonify({"error": "Institution not found."}), 404

    admins = repos.admins.list(college["id"], {"is_active": True}, order_by="created_at")
    matched_admin = next(
        (a for a in admins if verify_password(password, a.get("password_hash"))),
        None,
    )
    if not matched_admin:
        return jsonify({"error": "Invalid admin password."}), 401

    limiter.reset(f"admin_login:{ip}")
    repos.admins.update_by_id(
        college["id"], matched_admin["id"], {"last_login_at": utc_now_iso()}
    )
    set_authenticated_session(
        role="admin",
        user_id=matched_admin["id"],
        college_id=college["id"],
        email=matched_admin["email"],
        full_name=matched_admin["full_name"],
    )
    record_audit_log(
        college_id=college["id"],
        actor_type="admin",
        actor_id=matched_admin["id"],
        actor_email=matched_admin["email"],
        action="admin_login",
        entity_type="admin_user",
        entity_id=matched_admin["id"],
    )
    return jsonify(
        {
            "authenticated": True,
            "user": get_current_session_user(),
            "csrf_token": ensure_csrf_token(),
        }
    )


@auth_bp.post("/student/verify-identity")
def student_verify_identity():
    """Step 1 of student activation: verify institutional email + USN + DOB and issue activation token."""
    data = request.get_json(silent=True) or {}
    email = str(data.get("email") or "").strip().lower()
    usn = str(data.get("usn") or "").strip().upper()
    dob = str(data.get("dob") or "").strip()
    college_code = str(data.get("college_code") or "").strip().upper()

    if not email or not usn or not dob:
        return (
            jsonify({"error": "Institutional email, USN, and DOB are required."}),
            400,
        )

    limiter = current_app.extensions["rate_limiter"]
    ip = request.headers.get("X-Forwarded-For", request.remote_addr or "unknown")
    allowed, retry_after = limiter.is_allowed(
        f"student_verify:{ip}:{email}", max_requests=6, window_seconds=300
    )
    if not allowed:
        return (
            jsonify(
                {"error": f"Too many verification attempts. Retry in {retry_after} seconds."}
            ),
            429,
        )

    repos = current_app.extensions["repos"]
    college = (
        repos.colleges.get_by_code(college_code) if college_code else _default_college()
    )
    if not college:
        return jsonify({"error": "Institution not found."}), 404

    student = repos.students.find_one(
        college["id"], {"email": email, "usn": usn}
    )
    if (
        not student
        or student.get("status") != "active"
        or str(student.get("dob", "")) != dob
    ):
        return (
            jsonify(
                {
                    "error": "Verification failed. Check your institutional email, USN, and date of birth, or contact the placement cell."
                }
            ),
            401,
        )

    activation_token = secrets.token_urlsafe(24)
    expires_at = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
    repos.otp_tokens.create(
        college["id"],
        {
            "student_id": student["id"],
            "otp_hash": hash_otp(activation_token),
            "purpose": "activation",
            "expires_at": expires_at,
            "attempts": 0,
            "used_at": None,
        },
    )
    return jsonify(
        {
            "verified": True,
            "activation_token": activation_token,
            "expires_in_minutes": 10,
            "message": "Identity verified. Set your permanent password to complete activation.",
        }
    )


@auth_bp.post("/student/activate")
def student_activate():
    """Step 2 of student activation: verify one-time activation token and set permanent password."""
    data = request.get_json(silent=True) or {}
    email = str(data.get("email") or "").strip().lower()
    token = str(data.get("activation_token") or data.get("otp") or "").strip()
    password = str(data.get("password") or "")
    consent = bool(data.get("consent_accepted", True))
    college_code = str(data.get("college_code") or "").strip().upper()

    if not email or not token or not password:
        return (
            jsonify({"error": "Email, activation token, and new password are required."}),
            400,
        )
    if len(password) < 8:
        return jsonify({"error": "Password must be at least 8 characters long."}), 400
    if not consent:
        return (
            jsonify({"error": "You must accept the placement data consent policy."}),
            400,
        )

    repos = current_app.extensions["repos"]
    college = (
        repos.colleges.get_by_code(college_code) if college_code else _default_college()
    )
    if not college:
        return jsonify({"error": "Institution not found."}), 404

    student = repos.students.find_one(college["id"], {"email": email})
    if not student or student.get("status") != "active":
        return jsonify({"error": "Invalid activation request."}), 404

    tokens = repos.otp_tokens.list(
        college["id"],
        {"student_id": student["id"], "purpose": "activation"},
        order_by="created_at",
        desc=True,
        limit=1,
    )
    if not tokens:
        return jsonify({"error": "No active verification token found. Verify identity again."}), 400
    token_row = tokens[0]
    if token_row.get("used_at"):
        return jsonify({"error": "Verification token already used. Verify identity again."}), 400
    if int(token_row.get("attempts", 0)) >= 5:
        return jsonify({"error": "Maximum verification attempts exceeded."}), 429

    exp = datetime.fromisoformat(str(token_row["expires_at"]))
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) > exp:
        return jsonify({"error": "Verification token expired. Verify identity again."}), 400

    if hash_otp(token) != token_row["otp_hash"]:
        repos.otp_tokens.update_by_id(
            college["id"],
            token_row["id"],
            {"attempts": int(token_row.get("attempts", 0)) + 1},
        )
        return jsonify({"error": "Invalid activation token."}), 401

    now = utc_now_iso()
    repos.otp_tokens.update_by_id(college["id"], token_row["id"], {"used_at": now})
    repos.students.update_by_id(
        college["id"],
        student["id"],
        {
            "password_hash": hash_password(password),
            "is_activated": True,
            "activated_at": now,
            "consent_accepted_at": now,
        },
    )
    set_authenticated_session(
        role="student",
        user_id=student["id"],
        college_id=college["id"],
        email=student["email"],
        full_name=student["full_name"],
    )
    record_audit_log(
        college_id=college["id"],
        actor_type="student",
        actor_id=student["id"],
        actor_email=student["email"],
        action="student_activated",
        entity_type="student",
        entity_id=student["id"],
    )
    return jsonify(
        {
            "authenticated": True,
            "user": get_current_session_user(),
            "csrf_token": ensure_csrf_token(),
        }
    )


@auth_bp.post("/student/login")
def student_login():
    """Student login using permanent activated password (never USN/DOB)."""
    data = request.get_json(silent=True) or {}
    email = str(data.get("email") or "").strip().lower()
    password = str(data.get("password") or "")
    college_code = str(data.get("college_code") or "").strip().upper()

    if not email or not password:
        return jsonify({"error": "Email and password are required."}), 400

    limiter = current_app.extensions["rate_limiter"]
    ip = request.headers.get("X-Forwarded-For", request.remote_addr or "unknown")
    allowed, retry_after = limiter.is_allowed(
        f"student_login:{ip}:{email}", max_requests=8, window_seconds=300
    )
    if not allowed:
        return (
            jsonify(
                {"error": f"Too many login attempts. Retry in {retry_after} seconds."}
            ),
            429,
        )

    repos = current_app.extensions["repos"]
    college = (
        repos.colleges.get_by_code(college_code) if college_code else _default_college()
    )
    if not college:
        return jsonify({"error": "Institution not found."}), 404

    student = repos.students.find_one(college["id"], {"email": email})
    if not student or student.get("status") != "active":
        return jsonify({"error": "Invalid email or password."}), 401
    if not student.get("is_activated"):
        return (
            jsonify(
                {
                    "error": "Account not activated yet. Complete initial verification with USN & DOB first.",
                    "code": "not_activated",
                }
            ),
            403,
        )
    if not verify_password(password, student.get("password_hash")):
        return jsonify({"error": "Invalid email or password."}), 401

    limiter.reset(f"student_login:{ip}:{email}")
    set_authenticated_session(
        role="student",
        user_id=student["id"],
        college_id=college["id"],
        email=student["email"],
        full_name=student["full_name"],
    )
    return jsonify(
        {
            "authenticated": True,
            "user": get_current_session_user(),
            "csrf_token": ensure_csrf_token(),
        }
    )


@auth_bp.post("/logout")
def logout():
    user = get_current_session_user()
    if user:
        record_audit_log(
            college_id=user["college_id"],
            actor_type=user["role"],
            actor_id=user["user_id"],
            actor_email=user["email"],
            action="logout",
            entity_type=user["role"],
            entity_id=user["user_id"],
        )
    clear_authenticated_session()
    return jsonify({"authenticated": False, "csrf_token": ensure_csrf_token()})

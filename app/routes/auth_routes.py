"""Authentication & session endpoints for Placement Admin (password-only) and Students (Excel-based)."""

from __future__ import annotations

from flask import Blueprint, current_app, jsonify, request

from app.repositories import utc_now_iso
from app.security import (
    clear_authenticated_session,
    ensure_csrf_token,
    get_current_session_user,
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
            "college": {
                "id": college["id"],
                "code": college["code"],
                "name": college["name"],
            },
            "csrf_token": ensure_csrf_token(),
        }
    )


@auth_bp.post("/student/login")
def student_login():
    """Student login using admin-imported Excel record: email, dob, and id_card_number (main password)."""
    data = request.get_json(silent=True) or {}
    email = str(data.get("email") or "").strip().lower()
    dob = str(data.get("dob") or "").strip()
    id_card_raw = str(
        data.get("id_card_number") or data.get("password") or ""
    ).strip()
    college_code = str(data.get("college_code") or "").strip().upper()

    if not email or not dob or not id_card_raw:
        return (
            jsonify(
                {
                    "error": "Institutional email, date of birth, and ID card number are required."
                }
            ),
            400,
        )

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
        return jsonify({"error": "Invalid student credentials."}), 401

    if str(student.get("dob", "")) != dob:
        return jsonify({"error": "Invalid student credentials."}), 401

    normalized_card = id_card_raw.upper()
    if not (
        verify_password(normalized_card, student.get("password_hash"))
        or verify_password(id_card_raw, student.get("password_hash"))
    ):
        return jsonify({"error": "Invalid student credentials."}), 401

    limiter.reset(f"student_login:{ip}:{email}")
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
        action="student_login",
        entity_type="student",
        entity_id=student["id"],
    )
    return jsonify(
        {
            "authenticated": True,
            "user": get_current_session_user(),
            "college": {
                "id": college["id"],
                "code": college["code"],
                "name": college["name"],
            },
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

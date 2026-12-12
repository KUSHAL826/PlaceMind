"""Web page routes, public batch list for Google Form sync, and health check."""

from __future__ import annotations

from flask import Blueprint, current_app, jsonify, render_template, request

from app.security import ensure_csrf_token

web_bp = Blueprint("web", __name__)


@web_bp.get("/")
def index():
    return render_template("index.html", csrf_token=ensure_csrf_token())


@web_bp.get("/admin")
def admin_portal():
    return render_template("admin.html", csrf_token=ensure_csrf_token())


@web_bp.get("/student")
def student_portal():
    return render_template("student.html", csrf_token=ensure_csrf_token())


@web_bp.get("/api/public/batches")
def public_active_batches():
    """Return active batch names dynamically created by Admin for Google Form sync."""
    repos = current_app.extensions["repos"]
    code = str(request.args.get("college_code") or "BMSIT").strip().upper()
    college = repos.colleges.get_by_code(code)
    if not college:
        return jsonify({"batches": []})
    batches = repos.batches.list(
        college["id"], {"status": "active"}, order_by="graduation_year", desc=True
    )
    return jsonify(
        {
            "batches": [
                {"name": b["name"], "graduation_year": b["graduation_year"]}
                for b in batches
            ]
        }
    )


@web_bp.get("/api/health")
def health():
    db = current_app.extensions["db"]
    try:
        status = db.health_check()
        return jsonify({"status": "healthy", "database": status})
    except Exception as exc:
        return jsonify({"status": "degraded", "error": str(exc)}), 503

"""Web page routes and health check endpoint."""

from __future__ import annotations

from flask import Blueprint, current_app, jsonify, render_template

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


@web_bp.get("/api/health")
def health():
    db = current_app.extensions["db"]
    try:
        status = db.health_check()
        return jsonify({"status": "healthy", "database": status})
    except Exception as exc:
        return jsonify({"status": "degraded", "error": str(exc)}), 503

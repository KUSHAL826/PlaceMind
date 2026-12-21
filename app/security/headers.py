"""Security headers and CSRF middleware."""

from __future__ import annotations

import hmac
import secrets
from urllib.parse import urlparse

from flask import Flask, current_app, g, jsonify, request, session


def ensure_csrf_token() -> str:
    """Return or create the per-session CSRF token."""
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return str(token)


def verify_csrf_token() -> bool:
    """Verify CSRF token and same-origin Origin/Referer header for state-changing requests."""
    origin = request.headers.get("Origin")
    if origin:
        parsed_origin = urlparse(origin)
        parsed_host = urlparse(request.host_url)
        if (
            parsed_origin.scheme.lower() != parsed_host.scheme.lower()
            or parsed_origin.netloc.lower() != parsed_host.netloc.lower()
        ):
            return False
    else:
        referer = request.headers.get("Referer")
        if referer:
            parsed_ref = urlparse(referer)
            parsed_host = urlparse(request.host_url)
            if (
                parsed_ref.scheme.lower() != parsed_host.scheme.lower()
                or parsed_ref.netloc.lower() != parsed_host.netloc.lower()
            ):
                return False

    expected = session.get("_csrf_token")
    if not expected:
        return False
    provided = (
        request.headers.get("X-CSRF-Token")
        or request.form.get("_csrf_token")
        or ""
    )
    if not provided and request.is_json:
        body = request.get_json(silent=True) or {}
        if isinstance(body, dict):
            provided = str(body.get("_csrf_token", ""))
    return hmac.compare_digest(str(expected), str(provided))


def register_security_hooks(app: Flask) -> None:
    """Register CSRF enforcement and secure HTTP headers on the Flask app."""

    @app.before_request
    def _csrf_guard():
        g.csrf_token = ensure_csrf_token()
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            if not verify_csrf_token():
                return (
                    jsonify(
                        {
                            "error": "Invalid or missing CSRF token.",
                            "code": "csrf_failed",
                        }
                    ),
                    403,
                )

    @app.after_request
    def _apply_security_headers(response):
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = (
            "camera=(), microphone=(), geolocation=()"
        )
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        response.headers["X-Permitted-Cross-Domain-Policies"] = "none"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self' https://cdn.jsdelivr.net; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com; "
            "img-src 'self' data: blob:; "
            "connect-src 'self'; "
            "frame-ancestors 'none'; "
            "object-src 'none'; "
            "base-uri 'self'"
        )
        if current_app.config.get("APP_ENV") == "production" or request.is_secure:
            response.headers["Strict-Transport-Security"] = (
                "max-age=31536000; includeSubDomains"
            )
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
            response.headers["Pragma"] = "no-cache"
        return response

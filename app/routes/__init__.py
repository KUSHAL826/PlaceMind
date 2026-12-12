"""Blueprint exports."""

from app.routes.admin_routes import admin_bp
from app.routes.auth_routes import auth_bp
from app.routes.student_routes import student_bp
from app.routes.web_routes import web_bp

__all__ = ["admin_bp", "auth_bp", "student_bp", "web_bp"]

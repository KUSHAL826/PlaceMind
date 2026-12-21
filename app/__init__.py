"""Flask Application Factory for PlaceMind."""

from __future__ import annotations

import gzip
import threading
import time
from typing import Any

from flask import Flask, jsonify, request
from werkzeug.middleware.proxy_fix import ProxyFix

from app.ai.llm.gemini_client import GeminiLangChainGateway, LLMGateway
from app.config import Config, load_environment
from app.repositories import (
    RepositoryRegistry,
    create_database_store,
    create_storage_store,
)
from app.routes import admin_bp, auth_bp, student_bp, web_bp
from app.security import RateLimiter, hash_password, register_security_hooks
from app.services import (
    AnalyticsService,
    ApplicationService,
    BackgroundJobService,
    BatchService,
    CompanyService,
    DeadlineService,
    DriveService,
    JDService,
    NotificationService,
    PlacementService,
    RoundService,
    StudentService,
)
from app.services.ai_service import AIService
from app.services.resume_service import ResumeService

DEFAULT_COLLEGE_CODE = "BMSIT"
DEFAULT_COLLEGE_NAME = "BMS Institute of Technology & Management"


def bootstrap_institution_and_admin(
    repos: RepositoryRegistry, config: Config
) -> dict[str, Any]:
    """Ensure default institution exists and bootstrap password-only admin from ADMIN_PASSWORD."""
    college = repos.colleges.get_by_code(DEFAULT_COLLEGE_CODE)
    if not college:
        college = repos.colleges.create(
            {
                "code": DEFAULT_COLLEGE_CODE,
                "name": DEFAULT_COLLEGE_NAME,
                "domain": "",
                "settings": {"institution_name": DEFAULT_COLLEGE_NAME},
                "is_active": True,
            }
        )

    if config.ADMIN_PASSWORD:
        admins = repos.admins.list(college["id"], order_by="created_at")
        if not admins:
            repos.admins.create(
                college["id"],
                {
                    "email": "placement-admin",
                    "full_name": "Placement Administrator",
                    "password_hash": hash_password(config.ADMIN_PASSWORD),
                    "role": "super_admin",
                    "is_active": True,
                },
            )
    return college


def create_app(
    config_overrides: dict[str, Any] | None = None,
    *,
    llm_gateway: LLMGateway | None = None,
) -> Flask:
    """Build and wire the PlaceMind Flask application."""
    load_environment()
    cfg = Config(config_overrides)

    app = Flask(
        __name__,
        template_folder="templates",
        static_folder="static",
    )
    app.config.update(cfg.to_flask_mapping())
    if cfg.APP_ENV == "production":
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    if cfg.APP_ENV != "testing":
        app.config.setdefault("SEND_FILE_MAX_AGE_DEFAULT", 300)

    db = create_database_store(cfg)
    storage = create_storage_store(cfg)
    repos = RepositoryRegistry(db)

    bootstrap_institution_and_admin(repos, cfg)

    gateway: LLMGateway = llm_gateway or GeminiLangChainGateway(
        api_key=cfg.GEMINI_API_KEY,
        model_name=cfg.GEMINI_MODEL,
        embedding_model_name=cfg.GEMINI_EMBEDDING_MODEL,
    )
    # In production (Render Free Tier), rely solely on DB document_embeddings to eliminate FAISS RAM/disk overhead
    faiss_manager = None
    if cfg.APP_ENV != "production":
        from app.ai.vectorstore import FAISSVectorStoreManager

        faiss_manager = FAISSVectorStoreManager(
            index_dir=cfg.FAISS_INDEX_DIR,
            gateway=gateway,
        )

    notif_svc = NotificationService(repos)
    job_svc = BackgroundJobService(repos)
    batch_svc = BatchService(repos)
    student_svc = StudentService(repos, storage)
    company_svc = CompanyService(repos, storage)
    jd_svc = JDService(repos, storage, notif_svc, faiss_manager=faiss_manager)
    drive_svc = DriveService(repos, notif_svc)
    jd_svc.set_drive_service(drive_svc)
    round_svc = RoundService(repos, storage, notif_svc)
    app_svc = ApplicationService(
        repos, drive_svc, notif_svc, storage=storage, gateway=gateway
    )
    placement_svc = PlacementService(repos, notif_svc)
    analytics_svc = AnalyticsService(repos, drive_svc)
    resume_svc = ResumeService(
        repos, storage, faiss_manager=faiss_manager, gateway=gateway
    )
    ai_svc = AIService(
        repos,
        storage,
        gateway,
        drive_svc,
        job_svc,
        faiss_manager=faiss_manager,
    )
    app_svc.set_ai_service(ai_svc)
    deadline_svc = DeadlineService(repos, drive_svc, ai_svc, notif_svc)

    app.extensions["config_obj"] = cfg
    app.extensions["db"] = db
    app.extensions["storage"] = storage
    app.extensions["repos"] = repos
    app.extensions["faiss"] = faiss_manager
    app.extensions["rate_limiter"] = RateLimiter()
    app.extensions["services"] = {
        "notifications": notif_svc,
        "jobs": job_svc,
        "batches": batch_svc,
        "students": student_svc,
        "companies": company_svc,
        "jds": jd_svc,
        "drives": drive_svc,
        "rounds": round_svc,
        "applications": app_svc,
        "placements": placement_svc,
        "analytics": analytics_svc,
        "resumes": resume_svc,
        "ai": ai_svc,
        "deadlines": deadline_svc,
    }

    if cfg.APP_ENV != "testing":
        def _deadline_loop() -> None:
            while True:
                time.sleep(30)
                try:
                    deadline_svc.process_due_drives()
                except Exception:
                    pass

        threading.Thread(
            target=_deadline_loop,
            daemon=True,
            name="placemind-deadline-watcher",
        ).start()

    register_security_hooks(app)

    @app.after_request
    def _compress_text_responses(response):
        if (
            response.direct_passthrough
            or response.status_code < 200
            or response.status_code in (204, 304)
            or "Content-Encoding" in response.headers
        ):
            return response
        accept_enc = request.headers.get("Accept-Encoding", "")
        if "gzip" not in accept_enc.lower():
            return response
        ctype = response.headers.get("Content-Type", "")
        if not any(
            t in ctype
            for t in (
                "application/json",
                "text/html",
                "text/css",
                "application/javascript",
                "text/javascript",
            )
        ):
            return response
        body = response.get_data()
        if len(body) < 1024:
            return response
        compressed = gzip.compress(body, compresslevel=5)
        if len(compressed) >= len(body):
            return response
        response.set_data(compressed)
        response.headers["Content-Encoding"] = "gzip"
        response.headers["Content-Length"] = str(len(compressed))
        vary = response.headers.get("Vary", "")
        if "Accept-Encoding" not in vary:
            response.headers["Vary"] = f"{vary}, Accept-Encoding".strip(", ")
        return response

    app.register_blueprint(web_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(student_bp)

    @app.errorhandler(413)
    def _payload_too_large(_exc):
        return jsonify({"error": "Uploaded file exceeds maximum allowed size."}), 413

    @app.errorhandler(404)
    def _not_found(_exc):
        return jsonify({"error": "Resource not found."}), 404

    return app

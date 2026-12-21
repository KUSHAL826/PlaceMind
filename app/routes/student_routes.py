"""Student portal REST API blueprint (strictly scoped to current student)."""

from __future__ import annotations

import io
from flask import Blueprint, current_app, g, jsonify, request, send_file

from app.security import record_audit_log, require_student
from app.services.batch_service import ServiceError

student_bp = Blueprint("student", __name__, url_prefix="/api/student")


def _svcs():
    return current_app.extensions["services"]


def _repos():
    return current_app.extensions["repos"]


def _cid() -> str:
    return g.current_user["college_id"]


def _sid() -> str:
    return g.current_user["user_id"]


@student_bp.errorhandler(ServiceError)
def _handle_service_error(exc: ServiceError):
    return jsonify({"error": str(exc)}), exc.status_code


@student_bp.get("/dashboard")
@require_student
def student_dashboard():
    cid = _cid()
    sid = _sid()
    _svcs()["deadlines"].process_due_drives(cid, min_interval_seconds=15.0)
    prefetch = getattr(_repos().db, "prefetch", None)
    if callable(prefetch):
        prefetch(
            [
                ("resumes", {"college_id": cid, "student_id": sid}),
                ("applications", {"college_id": cid, "student_id": sid}),
                ("student_placements", {"college_id": cid, "student_id": sid}),
                ("notifications", {"college_id": cid, "recipient_type": "student", "recipient_id": sid}),
            ]
        )
    student = _svcs()["students"].get_student(cid, sid)
    eligible_drives = _svcs()["drives"].list_eligible_drives_for_student(cid, student)
    resumes = _svcs()["resumes"].list_student_resumes(cid, sid)
    offers = [
        p
        for p in _repos().placements.list(
            cid, {"student_id": sid, "published_to_student": True}, order_by="created_at", desc=True
        )
    ]
    companies = {c["id"]: c["name"] for c in _repos().companies.list(cid, order_by=None)}
    for o in offers:
        o["company_name"] = companies.get(o["company_id"], "")
    notifs = _repos().notifications.list(
        cid,
        {"recipient_type": "student", "recipient_id": sid},
        order_by="created_at",
        desc=True,
        limit=25,
    )
    latest_quality = next(
        (r["quality_analysis"] for r in resumes if r.get("quality_analysis")), None
    )
    return jsonify(
        {
            "student": student,
            "eligible_drives": eligible_drives,
            "resumes": resumes,
            "latest_quality_analysis": latest_quality,
            "offers": offers,
            "notifications": notifs,
        }
    )


@student_bp.get("/profile")
@require_student
def get_profile():
    return jsonify({"student": _svcs()["students"].get_student(_cid(), _sid())})


@student_bp.put("/profile")
@require_student
def update_profile():
    data = request.get_json(silent=True) or {}
    updated = _svcs()["students"].update_student_self_profile(_cid(), _sid(), data)
    return jsonify({"student": updated})


@student_bp.get("/resumes")
@require_student
def list_resumes():
    return jsonify({"resumes": _svcs()["resumes"].list_student_resumes(_cid(), _sid())})


@student_bp.post("/resumes")
@require_student
def upload_resume():
    file = request.files.get("file")
    if not file:
        return jsonify({"error": "Resume file (PDF or DOCX) is required."}), 400
    resume = _svcs()["resumes"].upload_resume(
        _cid(),
        _sid(),
        filename=file.filename or "resume.pdf",
        content=file.read(),
        declared_mime=file.mimetype or "",
    )
    record_audit_log(
        college_id=_cid(),
        actor_type="student",
        actor_id=_sid(),
        actor_email=g.current_user["email"],
        action="upload_resume",
        entity_type="resume",
        entity_id=resume["id"],
    )
    return jsonify({"resume": resume}), 201


@student_bp.get("/resumes/<resume_id>/download")
@require_student
def download_own_resume(resume_id: str):
    resume, data = _svcs()["resumes"].download_resume(
        _cid(), resume_id, requester_role="student", requester_id=_sid()
    )
    return send_file(
        io.BytesIO(data),
        mimetype=resume["mime_type"],
        as_attachment=True,
        download_name=resume["file_name"],
    )


@student_bp.post("/resumes/<resume_id>/analyze")
@require_student
def analyze_own_resume(resume_id: str):
    analysis = _svcs()["ai"].run_resume_quality(_cid(), _sid(), resume_id)
    return jsonify({"analysis": analysis})


@student_bp.get("/drives")
@require_student
def list_eligible_drives():
    student = _repos().students.get(_cid(), _sid())
    drives = _svcs()["drives"].list_eligible_drives_for_student(_cid(), student)
    return jsonify({"drives": drives})


@student_bp.get("/drives/<drive_id>")
@require_student
def get_eligible_drive_detail(drive_id: str):
    cid = _cid()
    sid = _sid()
    student = _repos().students.get(cid, sid)
    drive = _svcs()["drives"].get_drive(cid, drive_id)
    elig = _svcs()["drives"].evaluate_student_eligibility(cid, drive, student)
    app_row = _repos().applications.find_one(
        cid, {"drive_id": drive_id, "student_id": sid}
    )
    if not elig["eligible"] and not app_row:
        return jsonify({"error": "You are not eligible to view this drive."}), 403

    published_rounds = [
        r for r in drive.get("rounds", []) if r.get("status") == "published"
    ]
    drive["rounds"] = published_rounds
    drive["eligibility"] = elig
    drive["application"] = app_row
    drive["ai_assessment"] = _repos().ai_assessments.find_one(
        cid, {"drive_id": drive_id, "student_id": sid}
    )
    return jsonify({"drive": drive})


@student_bp.post("/drives/<drive_id>/apply")
@require_student
def apply_to_drive(drive_id: str):
    uploaded_files: dict[str, tuple[str, bytes, str]] = {}
    if request.files:
        for key, file_storage in request.files.items():
            if not file_storage or not file_storage.filename:
                continue
            field_name = key[4:] if key.startswith("doc_") else key
            uploaded_files[field_name] = (
                file_storage.filename,
                file_storage.read(),
                file_storage.mimetype or "",
            )
        resume_id = request.form.get("resume_id") or None
    else:
        data = request.get_json(silent=True) or {}
        resume_id = data.get("resume_id")

    app_row = _svcs()["applications"].apply_to_drive(
        _cid(),
        _sid(),
        drive_id,
        resume_id=resume_id,
        uploaded_files=uploaded_files,
    )
    record_audit_log(
        college_id=_cid(),
        actor_type="student",
        actor_id=_sid(),
        actor_email=g.current_user["email"],
        action="apply_drive",
        entity_type="application",
        entity_id=app_row["id"],
        details={"drive_id": drive_id},
    )
    return jsonify({"application": app_row}), 201


@student_bp.get("/application-documents/<doc_id>/download")
@require_student
def student_download_app_document(doc_id: str):
    doc, data = _svcs()["applications"].download_application_document(
        _cid(), doc_id, requester_role="student", requester_id=_sid()
    )
    return send_file(
        io.BytesIO(data),
        mimetype=doc["mime_type"],
        as_attachment=True,
        download_name=doc["file_name"],
    )


@student_bp.get("/applications")
@require_student
def list_own_applications():
    apps = _repos().applications.list(
        _cid(), {"student_id": _sid()}, order_by="applied_at", desc=True
    )
    drives = {d["id"]: d for d in _svcs()["drives"].list_drives(_cid())}
    assessments = {
        a["drive_id"]: a
        for a in _repos().ai_assessments.list(
            _cid(), {"student_id": _sid()}, order_by=None
        )
    }
    out = []
    for a in apps:
        dr = drives.get(a["drive_id"], {})
        rounds = _svcs()["rounds"].list_rounds(
            _cid(), a["drive_id"], published_only=True
        )
        out.append(
            {
                **a,
                "drive_name": dr.get("drive_name", ""),
                "company_name": dr.get("company_name", ""),
                "jd_title": dr.get("jd_title", ""),
                "drive_date": dr.get("drive_date"),
                "venue_or_link": dr.get("venue_or_link", ""),
                "rounds": rounds,
                "ai_assessment": assessments.get(a["drive_id"]),
            }
        )
    return jsonify({"applications": out})


@student_bp.get("/drives/<drive_id>/feedback")
@require_student
def drive_feedback(drive_id: str):
    fb = _svcs()["ai"].get_student_drive_feedback(_cid(), _sid(), drive_id)
    return jsonify(fb)


@student_bp.post("/drives/<drive_id>/interview-prep")
@require_student
def generate_interview_prep(drive_id: str):
    app_row = _repos().applications.find_one(
        _cid(), {"drive_id": drive_id, "student_id": _sid()}
    )
    if not app_row or app_row.get("status") not in {
        "admin_shortlisted",
        "selected",
        "offer_received",
        "offer_accepted",
        "joined",
    }:
        return (
            jsonify(
                {
                    "error": "Interview preparation plans are available once shortlisted by the placement cell."
                }
            ),
            403,
        )
    prep = _svcs()["ai"].run_interview_prep(_cid(), _sid(), drive_id)
    return jsonify({"interview_prep": prep})


@student_bp.get("/recommendations")
@require_student
def career_recommendations():
    recs = _svcs()["ai"].run_career_recommendations(_cid(), _sid())
    return jsonify({"recommendations": recs})


@student_bp.get("/documents/<doc_id>/download")
@require_student
def student_download_document(doc_id: str):
    cid = _cid()
    sid = _sid()
    doc = _repos().documents.get(cid, doc_id)
    if not doc:
        return jsonify({"error": "Document not found."}), 404
    student = _repos().students.get(cid, sid)
    drive = _svcs()["drives"].get_drive(cid, doc["drive_id"])
    elig = _svcs()["drives"].evaluate_student_eligibility(cid, drive, student)
    app_row = _repos().applications.find_one(
        cid, {"drive_id": doc["drive_id"], "student_id": sid}
    )
    if not elig["eligible"] and not app_row:
        return jsonify({"error": "Forbidden: document belongs to an ineligible drive."}), 403

    doc_meta, data = _svcs()["rounds"].download_document(cid, doc_id)
    return send_file(
        io.BytesIO(data),
        mimetype=doc_meta["mime_type"],
        as_attachment=True,
        download_name=doc_meta["file_name"],
    )


@student_bp.get("/offers")
@require_student
def list_offers():
    cid = _cid()
    offers = _repos().placements.list(
        cid,
        {"student_id": _sid(), "published_to_student": True},
        order_by="created_at",
        desc=True,
    )
    companies = {c["id"]: c["name"] for c in _repos().companies.list(cid, order_by=None)}
    for o in offers:
        o["company_name"] = companies.get(o["company_id"], "")
    return jsonify({"offers": offers})


@student_bp.get("/notifications")
@require_student
def list_notifications():
    _svcs()["deadlines"].process_due_drives(_cid(), min_interval_seconds=15.0)
    notifs = _repos().notifications.list(
        _cid(),
        {"recipient_type": "student", "recipient_id": _sid()},
        order_by="created_at",
        desc=True,
    )
    return jsonify({"notifications": notifs})


@student_bp.post("/notifications/<notif_id>/read")
@require_student
def mark_notification_read(notif_id: str):
    notif = _repos().notifications.get(_cid(), notif_id)
    if not notif or notif["recipient_id"] != _sid():
        return jsonify({"error": "Notification not found."}), 404
    updated = _repos().notifications.update_by_id(_cid(), notif_id, {"is_read": True})
    return jsonify({"notification": updated})

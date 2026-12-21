"""Admin portal REST API blueprint covering all 16 administrative modules."""

from __future__ import annotations

import io
from flask import Blueprint, current_app, g, jsonify, request, send_file

from app.security import (
    FileValidationError,
    record_audit_log,
    require_admin,
    sanitize_request_base_url,
    validate_excel_file,
)
from app.services.batch_service import ServiceError
from app.services.student_service import (
    STANDARD_STUDENT_FIELDS,
    parse_spreadsheet_rows,
    suggest_column_mapping,
)

admin_bp = Blueprint("admin", __name__, url_prefix="/api/admin")


def _svcs():
    return current_app.extensions["services"]


def _repos():
    return current_app.extensions["repos"]


def _cid() -> str:
    return g.current_user["college_id"]


def _uid() -> str:
    return g.current_user["user_id"]


def _audit(action: str, entity_type: str, entity_id: str = "", details: dict | None = None):
    record_audit_log(
        college_id=_cid(),
        actor_type="admin",
        actor_id=_uid(),
        actor_email=g.current_user["email"],
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        details=details or {},
    )


@admin_bp.errorhandler(ServiceError)
def _handle_service_error(exc: ServiceError):
    return jsonify({"error": str(exc)}), exc.status_code


# ---------------- 1. Dashboard & Global Filter Metadata ----------------

@admin_bp.get("/dashboard")
@require_admin
def dashboard():
    cid = _cid()
    _svcs()["deadlines"].process_due_drives(cid, min_interval_seconds=15.0)
    batch_id = request.args.get("batch_id") or None
    branch = request.args.get("branch") or None
    overview = _svcs()["analytics"].compute_overview(
        cid, batch_id=batch_id, branch=branch
    )
    batches = _svcs()["batches"].list_batches(cid)
    recent_drives = _svcs()["drives"].list_drives(cid, batch_id=batch_id)[:5]
    recent_logs = _repos().audit_logs.list(cid, order_by="created_at", desc=True, limit=10)
    return jsonify(
        {
            "analytics": overview,
            "batches": batches,
            "recent_drives": recent_drives,
            "recent_audit_logs": recent_logs,
        }
    )


@admin_bp.get("/filters")
@require_admin
def global_filters():
    cid = _cid()
    repos = _repos()
    prefetch = getattr(repos.db, "prefetch", None)
    if callable(prefetch):
        prefetch(
            [
                ("batches", {"college_id": cid}),
                ("students", {"college_id": cid}),
                ("companies", {"college_id": cid}),
                ("placement_drives", {"college_id": cid}),
            ]
        )
    batches = repos.batches.list(cid, order_by="graduation_year", desc=True)
    students = repos.students.list(cid, order_by=None)
    branches = sorted(
        {str(s["branch"]).strip().upper() for s in students if s.get("branch")}
    )
    grad_years = sorted(
        {int(s["graduation_year"]) for s in students if s.get("graduation_year")},
        reverse=True,
    )
    companies = repos.companies.list(cid, order_by="name", desc=False)
    comp_names = {c["id"]: c["name"] for c in companies}
    drives = repos.drives.list(cid, order_by="created_at", desc=True)
    for dr in drives:
        dr["company_name"] = comp_names.get(dr.get("company_id", ""), "")
    return jsonify(
        {
            "batches": batches,
            "branches": branches,
            "graduation_years": grad_years,
            "companies": companies,
            "drives": drives,
        }
    )


# ---------------- 2. Batch Management (Dynamic CRUD) ----------------

@admin_bp.get("/batches")
@require_admin
def list_batches():
    return jsonify(
        {
            "batches": _svcs()["batches"].list_batches(
                _cid(),
                status=request.args.get("status") or None,
                search=request.args.get("search", ""),
            )
        }
    )


@admin_bp.post("/batches")
@require_admin
def create_batch():
    data = request.get_json(silent=True) or {}
    batch = _svcs()["batches"].create_batch(_cid(), data, created_by=_uid())
    _audit("create_batch", "batch", batch["id"], {"name": batch["name"]})
    return jsonify({"batch": batch}), 201


@admin_bp.get("/batches/<batch_id>")
@require_admin
def get_batch(batch_id: str):
    return jsonify({"batch": _svcs()["batches"].get_batch(_cid(), batch_id)})


@admin_bp.put("/batches/<batch_id>")
@require_admin
def update_batch(batch_id: str):
    data = request.get_json(silent=True) or {}
    batch = _svcs()["batches"].update_batch(_cid(), batch_id, data)
    _audit("update_batch", "batch", batch_id, {"name": batch["name"]})
    return jsonify({"batch": batch})


@admin_bp.post("/batches/<batch_id>/status")
@require_admin
def set_batch_status(batch_id: str):
    data = request.get_json(silent=True) or {}
    batch = _svcs()["batches"].set_status(_cid(), batch_id, str(data.get("status", "")))
    _audit("batch_status_changed", "batch", batch_id, {"status": batch["status"]})
    return jsonify({"batch": batch})


@admin_bp.delete("/batches/<batch_id>")
@require_admin
def delete_batch(batch_id: str):
    _svcs()["batches"].delete_batch(_cid(), batch_id)
    _audit("delete_batch", "batch", batch_id)
    return jsonify({"deleted": True})


@admin_bp.get("/batches/<batch_id>/students")
@require_admin
def batch_students(batch_id: str):
    _svcs()["batches"].get_batch(_cid(), batch_id)
    students = _svcs()["students"].list_students(_cid(), batch_id=batch_id)
    return jsonify({"students": students})


@admin_bp.get("/batches/<batch_id>/export")
@require_admin
def export_batch_students(batch_id: str):
    batch = _svcs()["batches"].get_batch(_cid(), batch_id)
    students = _svcs()["students"].list_students(_cid(), batch_id=batch_id)
    content = _svcs()["students"].export_students_xlsx(students)
    return send_file(
        io.BytesIO(content),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name=f"students_{batch['name']}.xlsx",
    )


# ---------------- 3. Student Management & Excel Import ----------------

@admin_bp.get("/students")
@require_admin
def list_students():
    min_cgpa = request.args.get("min_cgpa")
    max_ab = request.args.get("max_active_backlogs")
    grad_yr = request.args.get("graduation_year")
    students = _svcs()["students"].list_students(
        _cid(),
        batch_id=request.args.get("batch_id") or None,
        branch=request.args.get("branch") or None,
        graduation_year=int(grad_yr) if grad_yr else None,
        min_cgpa=float(min_cgpa) if min_cgpa not in (None, "") else None,
        max_active_backlogs=int(max_ab) if max_ab not in (None, "") else None,
        status=request.args.get("status") or None,
        search=request.args.get("search", ""),
    )
    return jsonify({"students": students})


@admin_bp.post("/students")
@require_admin
def create_student():
    data = request.get_json(silent=True) or {}
    student = _svcs()["students"].create_student(_cid(), data)
    _audit("create_student", "student", student["id"], {"usn": student["usn"]})
    return jsonify({"student": student}), 201


@admin_bp.get("/students/<student_id>")
@require_admin
def get_student(student_id: str):
    return jsonify({"student": _svcs()["students"].get_student(_cid(), student_id)})


@admin_bp.put("/students/<student_id>")
@require_admin
def update_student(student_id: str):
    data = request.get_json(silent=True) or {}
    student = _svcs()["students"].update_student(_cid(), student_id, data)
    _audit("update_student", "student", student_id, {"usn": student["usn"]})
    return jsonify({"student": student})


@admin_bp.post("/students/<student_id>/archive")
@require_admin
def archive_student(student_id: str):
    data = request.get_json(silent=True) or {}
    status = str(data.get("status") or "archived")
    student = _svcs()["students"].update_student(_cid(), student_id, {"status": status})
    _audit("archive_student", "student", student_id, {"status": status})
    return jsonify({"student": student})


@admin_bp.get("/students/export")
@require_admin
def export_students():
    min_cgpa = request.args.get("min_cgpa")
    max_ab = request.args.get("max_active_backlogs")
    students = _svcs()["students"].list_students(
        _cid(),
        batch_id=request.args.get("batch_id") or None,
        branch=request.args.get("branch") or None,
        min_cgpa=float(min_cgpa) if min_cgpa not in (None, "") else None,
        max_active_backlogs=int(max_ab) if max_ab not in (None, "") else None,
        status=request.args.get("status") or None,
        search=request.args.get("search", ""),
    )
    content = _svcs()["students"].export_students_xlsx(students)
    return send_file(
        io.BytesIO(content),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name="students_export.xlsx",
    )


@admin_bp.get("/students/gform-script")
@require_admin
def get_student_gform_script():
    base_url = sanitize_request_base_url(request.host_url)
    api_url = f"{base_url}/api/public/batches" if base_url else ""
    script = _svcs()["students"].generate_google_form_script(
        _cid(), api_batches_url=api_url
    )
    if request.args.get("download") == "1":
        return send_file(
            io.BytesIO(script.encode("utf-8")),
            mimetype="text/plain; charset=utf-8",
            as_attachment=True,
            download_name="create_student_gform.gs",
        )
    return jsonify({"script": script})


@admin_bp.post("/students/import/parse")
@require_admin
def parse_student_import():
    file = request.files.get("file")
    if not file:
        return jsonify({"error": "Excel or CSV file is required."}), 400
    try:
        validated = validate_excel_file(file.filename or "import.xlsx", file.read())
        headers, rows = parse_spreadsheet_rows(validated.filename, validated.content)
    except FileValidationError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"error": f"Unable to read spreadsheet: {exc}"}), 400
    if not headers or not rows:
        return jsonify({"error": "Uploaded spreadsheet contains no rows."}), 400

    return jsonify(
        {
            "file_name": validated.filename,
            "headers": headers,
            "standard_fields": STANDARD_STUDENT_FIELDS,
            "suggested_mapping": suggest_column_mapping(headers),
            "total_rows": len(rows),
            "rows": rows,
        }
    )


@admin_bp.post("/students/import/validate")
@require_admin
def validate_student_import():
    data = request.get_json(silent=True) or {}
    batch_id = str(data.get("batch_id") or "")
    rows = data.get("rows") or []
    mapping = data.get("mapping") or {}
    result = _svcs()["students"].validate_import_rows(
        _cid(), batch_id=batch_id, raw_rows=rows, mapping=mapping
    )
    return jsonify(result)


@admin_bp.post("/students/import/commit")
@require_admin
def commit_student_import():
    data = request.get_json(silent=True) or {}
    batch_id = str(data.get("batch_id") or "")
    rows = data.get("rows") or []
    mapping = data.get("mapping") or {}
    result = _svcs()["students"].commit_import(
        _cid(), batch_id=batch_id, raw_rows=rows, mapping=mapping
    )
    _audit(
        "import_students",
        "batch",
        batch_id,
        {
            "imported_count": result["imported_count"],
            "failed_count": result["failed_count"],
        },
    )
    return jsonify(result), 201


@admin_bp.post("/students/import/error-report")
@require_admin
def download_import_error_report():
    data = request.get_json(silent=True) or {}
    failed_rows = data.get("failed_rows") or []
    csv_bytes = _svcs()["students"].build_error_report_csv(failed_rows)
    return send_file(
        io.BytesIO(csv_bytes),
        mimetype="text/csv",
        as_attachment=True,
        download_name="student_import_errors.csv",
    )


# ---------------- 4. Company Management ----------------

@admin_bp.get("/companies")
@require_admin
def list_companies():
    return jsonify(
        {
            "companies": _svcs()["companies"].list_companies(
                _cid(),
                status=request.args.get("status") or None,
                search=request.args.get("search", ""),
            )
        }
    )


@admin_bp.post("/companies")
@require_admin
def create_company():
    data = request.get_json(silent=True) or {}
    comp = _svcs()["companies"].create_company(_cid(), data, created_by=_uid())
    _audit("create_company", "company", comp["id"], {"name": comp["name"]})
    return jsonify({"company": comp}), 201


@admin_bp.get("/companies/<company_id>")
@require_admin
def get_company(company_id: str):
    return jsonify(
        {"company": _svcs()["companies"].get_company_detail(_cid(), company_id)}
    )


@admin_bp.put("/companies/<company_id>")
@require_admin
def update_company(company_id: str):
    data = request.get_json(silent=True) or {}
    comp = _svcs()["companies"].update_company(_cid(), company_id, data)
    _audit("update_company", "company", company_id, {"name": comp["name"]})
    return jsonify({"company": comp})


@admin_bp.post("/companies/<company_id>/archive")
@require_admin
def archive_company(company_id: str):
    data = request.get_json(silent=True) or {}
    status = str(data.get("status") or "archived")
    comp = _svcs()["companies"].update_company(_cid(), company_id, {"status": status})
    _audit("company_status_changed", "company", company_id, {"status": status})
    return jsonify({"company": comp})


@admin_bp.delete("/companies/<company_id>")
@require_admin
def delete_company(company_id: str):
    _svcs()["companies"].delete_company(_cid(), company_id)
    _audit("delete_company", "company", company_id)
    return jsonify({"deleted": True})


@admin_bp.post("/companies/<company_id>/logo")
@require_admin
def upload_company_logo(company_id: str):
    file = request.files.get("file")
    if not file:
        return jsonify({"error": "Logo image file is required."}), 400
    try:
        comp = _svcs()["companies"].upload_logo(
            _cid(), company_id, file.filename or "logo.png", file.read()
        )
    except FileValidationError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"company": comp})


# ---------------- 5. Job Description Management (Complete CRUD) ----------------

@admin_bp.get("/jds")
@require_admin
def list_jds():
    return jsonify(
        {
            "jds": _svcs()["jds"].list_jds(
                _cid(),
                company_id=request.args.get("company_id") or None,
                status=request.args.get("status") or None,
                batch_id=request.args.get("batch_id") or None,
                branch=request.args.get("branch") or None,
                employment_type=request.args.get("employment_type") or None,
                search=request.args.get("search", ""),
            )
        }
    )


@admin_bp.post("/jds")
@require_admin
def create_jd():
    data = request.get_json(silent=True) or {}
    jd = _svcs()["jds"].create_jd(_cid(), data, created_by=_uid())
    _audit("create_jd", "job_description", jd["id"], {"title": jd["title"]})
    return jsonify({"jd": jd}), 201


@admin_bp.get("/jds/<jd_id>")
@require_admin
def get_jd(jd_id: str):
    return jsonify({"jd": _svcs()["jds"].get_jd(_cid(), jd_id)})


@admin_bp.put("/jds/<jd_id>")
@require_admin
def update_jd(jd_id: str):
    data = request.get_json(silent=True) or {}
    summary = str(data.pop("change_summary", "Updated JD details"))
    jd = _svcs()["jds"].update_jd(
        _cid(), jd_id, data, changed_by=_uid(), change_summary=summary
    )
    _svcs()["deadlines"].invalidate(_cid())
    _audit(
        "update_jd",
        "job_description",
        jd_id,
        {"title": jd["title"], "version": jd["current_version"]},
    )
    return jsonify({"jd": jd})


@admin_bp.post("/jds/<jd_id>/status")
@require_admin
def set_jd_status(jd_id: str):
    data = request.get_json(silent=True) or {}
    jd = _svcs()["jds"].set_status(
        _cid(), jd_id, str(data.get("status") or ""), changed_by=_uid()
    )
    _audit("jd_status_changed", "job_description", jd_id, {"status": jd["status"]})
    return jsonify({"jd": jd})


@admin_bp.post("/jds/<jd_id>/duplicate")
@require_admin
def duplicate_jd(jd_id: str):
    jd = _svcs()["jds"].duplicate_jd(_cid(), jd_id, created_by=_uid())
    _audit("duplicate_jd", "job_description", jd["id"], {"source_id": jd_id})
    return jsonify({"jd": jd}), 201


@admin_bp.post("/jds/<jd_id>/pdf")
@require_admin
def upload_jd_pdf(jd_id: str):
    file = request.files.get("file")
    if not file:
        return jsonify({"error": "PDF file is required."}), 400
    try:
        jd = _svcs()["jds"].upload_jd_pdf(
            _cid(), jd_id, file.filename or "jd.pdf", file.read()
        )
    except FileValidationError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"jd": jd})


@admin_bp.delete("/jds/<jd_id>")
@require_admin
def delete_jd(jd_id: str):
    res = _svcs()["jds"].delete_jd(_cid(), jd_id, changed_by=_uid())
    _audit("delete_or_archive_jd", "job_description", jd_id, {"action": res["action"]})
    return jsonify(res)


@admin_bp.post("/jds/<jd_id>/sync-drive")
@require_admin
def sync_drive_from_jd(jd_id: str):
    jd = _svcs()["jds"].get_jd(_cid(), jd_id)
    drive = _svcs()["drives"].ensure_synced_drive_for_jd(
        _cid(), jd, created_by=_uid()
    )
    if not drive:
        return (
            jsonify(
                {
                    "error": "Select at least one eligible batch on the JD before creating a synchronized drive."
                }
            ),
            400,
        )
    _audit("sync_drive_from_jd", "placement_drive", drive["id"], {"jd_id": jd_id})
    return jsonify({"drive": drive})


# ---------------- 6. Placement Drives ----------------

@admin_bp.get("/drives")
@require_admin
def list_drives():
    _svcs()["deadlines"].process_due_drives(_cid(), min_interval_seconds=15.0)
    return jsonify(
        {
            "drives": _svcs()["drives"].list_drives(
                _cid(),
                batch_id=request.args.get("batch_id") or None,
                branch=request.args.get("branch") or None,
                company_id=request.args.get("company_id") or None,
                jd_id=request.args.get("jd_id") or None,
                status=request.args.get("status") or None,
                search=request.args.get("search", ""),
            )
        }
    )


@admin_bp.post("/drives")
@require_admin
def create_drive():
    data = request.get_json(silent=True) or {}
    drive = _svcs()["drives"].create_drive(_cid(), data, created_by=_uid())
    _svcs()["deadlines"].invalidate(_cid())
    _audit("create_drive", "placement_drive", drive["id"], {"drive_name": drive["drive_name"]})
    return jsonify({"drive": drive}), 201


@admin_bp.get("/drives/<drive_id>")
@require_admin
def get_drive(drive_id: str):
    return jsonify({"drive": _svcs()["drives"].get_drive(_cid(), drive_id)})


@admin_bp.put("/drives/<drive_id>")
@require_admin
def update_drive(drive_id: str):
    data = request.get_json(silent=True) or {}
    drive = _svcs()["drives"].update_drive(_cid(), drive_id, data)
    _svcs()["deadlines"].invalidate(_cid())
    _audit("update_drive", "placement_drive", drive_id, {"drive_name": drive["drive_name"]})
    return jsonify({"drive": drive})


@admin_bp.post("/drives/<drive_id>/status")
@require_admin
def set_drive_status(drive_id: str):
    data = request.get_json(silent=True) or {}
    drive = _svcs()["drives"].update_drive(
        _cid(), drive_id, {"status": str(data.get("status") or "")}
    )
    _svcs()["deadlines"].invalidate(_cid())
    _audit("drive_status_changed", "placement_drive", drive_id, {"status": drive["status"]})
    return jsonify({"drive": drive})


@admin_bp.post("/drives/<drive_id>/duplicate")
@require_admin
def duplicate_drive(drive_id: str):
    drive = _svcs()["drives"].duplicate_drive(_cid(), drive_id, created_by=_uid())
    _audit("duplicate_drive", "placement_drive", drive["id"], {"source_id": drive_id})
    return jsonify({"drive": drive}), 201


@admin_bp.post("/drives/<drive_id>/process-deadline")
@require_admin
def process_drive_deadline(drive_id: str):
    data = request.get_json(silent=True) or {}
    report = _svcs()["deadlines"].process_drive_deadline(
        _cid(),
        drive_id,
        force=bool(data.get("force", False)),
        admin_id=_uid(),
    )
    return jsonify({"report": report})


@admin_bp.post("/deadlines/process-due")
@require_admin
def process_due_deadlines():
    reports = _svcs()["deadlines"].process_due_drives(_cid())
    return jsonify({"processed_count": len(reports), "reports": reports})


@admin_bp.get("/application-documents/<doc_id>/download")
@require_admin
def admin_download_app_document(doc_id: str):
    doc, data = _svcs()["applications"].download_application_document(
        _cid(), doc_id, requester_role="admin", requester_id=_uid()
    )
    return send_file(
        io.BytesIO(data),
        mimetype=doc["mime_type"],
        as_attachment=True,
        download_name=doc["file_name"],
    )


# ---------------- 7-9. Applications, AI Screening & Shortlisting ----------------

@admin_bp.get("/applications")
@require_admin
def list_applications():
    min_cgpa = request.args.get("min_cgpa")
    return jsonify(
        {
            "applications": _svcs()["applications"].list_applications(
                _cid(),
                drive_id=request.args.get("drive_id") or None,
                batch_id=request.args.get("batch_id") or None,
                branch=request.args.get("branch") or None,
                status=request.args.get("status") or None,
                min_cgpa=float(min_cgpa) if min_cgpa not in (None, "") else None,
                search=request.args.get("search", ""),
            )
        }
    )


@admin_bp.post("/drives/<drive_id>/ai-screen")
@require_admin
def bulk_ai_screen(drive_id: str):
    data = request.get_json(silent=True) or {}
    run_sync = bool(data.get("sync", False))
    job = _svcs()["ai"].run_bulk_ats_screening(
        _cid(), drive_id=drive_id, admin_id=_uid(), run_sync=run_sync
    )
    _audit("bulk_ai_screen", "placement_drive", drive_id, {"job_id": job["id"]})
    return jsonify({"job": job}), 200 if job.get("status") == "completed" else 202


@admin_bp.post("/applications/<application_id>/ai-screen")
@require_admin
def screen_single_application(application_id: str):
    app_row = _repos().applications.get(_cid(), application_id)
    if not app_row:
        return jsonify({"error": "Application not found."}), 404
    assessment = _svcs()["ai"].run_ats_for_candidate(
        _cid(),
        drive_id=app_row["drive_id"],
        student_id=app_row["student_id"],
        application_id=application_id,
        resume_id=app_row.get("resume_id"),
    )
    return jsonify({"assessment": assessment})


@admin_bp.post("/ai/semantic-search")
@require_admin
def semantic_search_resumes():
    data = request.get_json(silent=True) or {}
    results = _svcs()["ai"].semantic_search_resumes(
        _cid(),
        query_text=str(data.get("query") or ""),
        jd_id=data.get("jd_id") or None,
        batch_id=data.get("batch_id") or None,
        branch=data.get("branch") or None,
        top_k=int(data.get("top_k") or 10),
    )
    return jsonify({"results": results})


def _compute_vector_stats(cid: str) -> dict[str, Any]:
    faiss_mgr = current_app.extensions.get("faiss")
    faiss_res = (
        faiss_mgr.stats(cid, "resume")
        if faiss_mgr
        else {"indexed_documents": 0, "total_vectors": 0}
    )
    faiss_jds = (
        faiss_mgr.stats(cid, "job_description")
        if faiss_mgr
        else {"indexed_documents": 0, "total_vectors": 0}
    )
    embs = _repos().embeddings.list(cid, order_by=None)
    db_res_count = sum(1 for e in embs if e.get("entity_type") == "resume")
    db_jd_count = sum(1 for e in embs if e.get("entity_type") == "job_description")
    return {
        "resumes": {
            "indexed_documents": max(faiss_res["indexed_documents"], db_res_count),
            "total_vectors": max(faiss_res["total_vectors"], db_res_count),
            "db_embeddings": db_res_count,
        },
        "job_descriptions": {
            "indexed_documents": max(faiss_jds["indexed_documents"], db_jd_count),
            "total_vectors": max(faiss_jds["total_vectors"], db_jd_count),
            "db_embeddings": db_jd_count,
        },
    }


@admin_bp.get("/ai/vector-stats")
@require_admin
def vector_store_stats():
    return jsonify(_compute_vector_stats(_cid()))


@admin_bp.get("/drives/<drive_id>/shortlist")
@require_admin
def shortlist_workspace(drive_id: str):
    top_n_raw = request.args.get("top_n")
    top_n = int(top_n_raw) if top_n_raw and top_n_raw.isdigit() else None
    ws = _svcs()["applications"].get_shortlist_workspace(
        _cid(), drive_id, top_n=top_n
    )
    return jsonify(ws)


@admin_bp.post("/drives/<drive_id>/shortlist/recommend")
@require_admin
def recommend_shortlist(drive_id: str):
    data = request.get_json(silent=True) or {}
    top_n = int(data.get("top_n") or 20)
    ws = _svcs()["applications"].get_shortlist_workspace(
        _cid(), drive_id, top_n=top_n
    )
    _audit("ai_recommend_shortlist", "placement_drive", drive_id, {"top_n": top_n})
    return jsonify(ws)


@admin_bp.put("/applications/<application_id>/shortlist")
@require_admin
def update_candidate_shortlist(application_id: str):
    data = request.get_json(silent=True) or {}
    updated = _svcs()["applications"].update_candidate_shortlist(
        _cid(),
        application_id,
        decision=str(data.get("decision") or ""),
        override_reason=str(data.get("override_reason") or ""),
        admin_id=_uid(),
    )
    _audit(
        "shortlist_override",
        "application",
        application_id,
        {"decision": updated["status"], "reason": updated.get("override_reason", "")},
    )
    return jsonify({"application": updated})


@admin_bp.post("/drives/<drive_id>/shortlist/publish")
@require_admin
def publish_shortlist(drive_id: str):
    data = request.get_json(silent=True) or {}
    ids = data.get("shortlisted_application_ids") or []
    reasons = data.get("override_reasons") or {}
    res = _svcs()["applications"].publish_shortlist(
        _cid(),
        drive_id,
        shortlisted_application_ids=ids,
        override_reasons=reasons,
        admin_id=_uid(),
    )
    _audit("publish_shortlist", "placement_drive", drive_id, res)
    return jsonify(res)


# ---------------- 10-11. Rounds & Documents ----------------

@admin_bp.get("/drives/<drive_id>/rounds")
@require_admin
def list_rounds(drive_id: str):
    return jsonify({"rounds": _svcs()["rounds"].list_rounds(_cid(), drive_id)})


@admin_bp.post("/drives/<drive_id>/rounds")
@require_admin
def create_round(drive_id: str):
    data = request.get_json(silent=True) or {}
    rnd = _svcs()["rounds"].create_round(_cid(), drive_id, data)
    _audit("create_round", "drive_round", rnd["id"], {"drive_id": drive_id})
    return jsonify({"round": rnd}), 201


@admin_bp.put("/rounds/<round_id>")
@require_admin
def update_round(round_id: str):
    data = request.get_json(silent=True) or {}
    rnd = _svcs()["rounds"].update_round(_cid(), round_id, data)
    _audit("update_round", "drive_round", round_id)
    return jsonify({"round": rnd})


@admin_bp.delete("/rounds/<round_id>")
@require_admin
def delete_round(round_id: str):
    _svcs()["rounds"].delete_round(_cid(), round_id)
    _audit("delete_round", "drive_round", round_id)
    return jsonify({"deleted": True})


@admin_bp.post("/drives/<drive_id>/rounds/reorder")
@require_admin
def reorder_rounds(drive_id: str):
    data = request.get_json(silent=True) or {}
    rounds = _svcs()["rounds"].reorder_rounds(
        _cid(), drive_id, data.get("round_ids") or []
    )
    return jsonify({"rounds": rounds})


@admin_bp.get("/drives/<drive_id>/documents")
@require_admin
def list_drive_documents(drive_id: str):
    docs = _repos().documents.list(
        _cid(), {"drive_id": drive_id}, order_by="created_at", desc=True
    )
    return jsonify({"documents": docs})


@admin_bp.post("/drives/<drive_id>/documents")
@require_admin
def upload_drive_document(drive_id: str):
    file = request.files.get("file")
    if not file:
        return jsonify({"error": "Document file is required."}), 400
    try:
        doc = _svcs()["rounds"].upload_document(
            _cid(),
            drive_id=drive_id,
            round_id=request.form.get("round_id") or None,
            title=request.form.get("title") or (file.filename or "Document"),
            category=request.form.get("category") or "general",
            filename=file.filename or "document.pdf",
            content=file.read(),
            declared_mime=file.mimetype or "",
            uploaded_by=_uid(),
        )
    except FileValidationError as exc:
        return jsonify({"error": str(exc)}), 400
    _audit("upload_drive_document", "drive_document", doc["id"], {"drive_id": drive_id})
    return jsonify({"document": doc}), 201


@admin_bp.get("/documents/<doc_id>/download")
@require_admin
def admin_download_document(doc_id: str):
    doc, data = _svcs()["rounds"].download_document(_cid(), doc_id)
    return send_file(
        io.BytesIO(data),
        mimetype=doc["mime_type"],
        as_attachment=True,
        download_name=doc["file_name"],
    )


@admin_bp.get("/resumes/<resume_id>/download")
@require_admin
def admin_download_resume(resume_id: str):
    resume, data = _svcs()["resumes"].download_resume(
        _cid(), resume_id, requester_role="admin", requester_id=_uid()
    )
    return send_file(
        io.BytesIO(data),
        mimetype=resume["mime_type"],
        as_attachment=True,
        download_name=resume["file_name"],
    )


# ---------------- 12. Student Selection & Offers ----------------

@admin_bp.get("/placements")
@require_admin
def list_placements():
    return jsonify(
        {
            "placements": _svcs()["placements"].list_placements(
                _cid(),
                batch_id=request.args.get("batch_id") or None,
                branch=request.args.get("branch") or None,
                company_id=request.args.get("company_id") or None,
                drive_id=request.args.get("drive_id") or None,
                offer_status=request.args.get("offer_status") or None,
                employment_type=request.args.get("employment_type") or None,
                search=request.args.get("search", ""),
            )
        }
    )


@admin_bp.post("/placements")
@require_admin
def create_placement():
    data = request.get_json(silent=True) or {}
    placement = _svcs()["placements"].record_selection(_cid(), data, admin_id=_uid())
    _audit(
        "record_selection",
        "student_placement",
        placement["id"],
        {"student_id": placement["student_id"], "status": placement["offer_status"]},
    )
    return jsonify({"placement": placement}), 201


@admin_bp.put("/placements/<placement_id>")
@require_admin
def update_placement(placement_id: str):
    data = request.get_json(silent=True) or {}
    placement = _svcs()["placements"].update_offer(
        _cid(), placement_id, data, admin_id=_uid()
    )
    _audit(
        "update_offer",
        "student_placement",
        placement_id,
        {"offer_status": placement["offer_status"]},
    )
    return jsonify({"placement": placement})


@admin_bp.get("/placements/<placement_id>/history")
@require_admin
def placement_history(placement_id: str):
    history = _repos().offer_history.list(
        _cid(), {"placement_id": placement_id}, order_by="changed_at", desc=True
    )
    return jsonify({"history": history})


# ---------------- 13. Analytics & Exports ----------------

@admin_bp.get("/analytics")
@require_admin
def get_analytics():
    overview = _svcs()["analytics"].compute_overview(
        _cid(),
        batch_id=request.args.get("batch_id") or None,
        branch=request.args.get("branch") or None,
        company_id=request.args.get("company_id") or None,
        drive_id=request.args.get("drive_id") or None,
    )
    return jsonify(overview)


@admin_bp.get("/analytics/export/excel")
@require_admin
def export_analytics_excel():
    overview = _svcs()["analytics"].compute_overview(
        _cid(),
        batch_id=request.args.get("batch_id") or None,
        branch=request.args.get("branch") or None,
        company_id=request.args.get("company_id") or None,
        drive_id=request.args.get("drive_id") or None,
    )
    content = _svcs()["analytics"].export_analytics_excel(overview)
    return send_file(
        io.BytesIO(content),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name="placemind_analytics.xlsx",
    )


@admin_bp.get("/analytics/export/pdf")
@require_admin
def export_analytics_pdf():
    college = _repos().colleges.get_by_id(_cid())
    overview = _svcs()["analytics"].compute_overview(
        _cid(),
        batch_id=request.args.get("batch_id") or None,
        branch=request.args.get("branch") or None,
        company_id=request.args.get("company_id") or None,
        drive_id=request.args.get("drive_id") or None,
    )
    content = _svcs()["analytics"].export_analytics_pdf(
        college["name"] if college else "BMSIT", overview
    )
    return send_file(
        io.BytesIO(content),
        mimetype="application/pdf",
        as_attachment=True,
        download_name="placemind_analytics.pdf",
    )


# ---------------- 14-16. Notifications, Audit Logs, Jobs, Settings ----------------

@admin_bp.get("/announcements")
@require_admin
def list_announcements():
    anns = _repos().announcements.list(_cid(), order_by="created_at", desc=True)
    return jsonify({"announcements": anns})


@admin_bp.post("/announcements")
@require_admin
def create_announcement():
    data = request.get_json(silent=True) or {}
    title = str(data.get("title") or "").strip()
    body = str(data.get("body") or "").strip()
    if not title or not body:
        return jsonify({"error": "Announcement title and message are required."}), 400
    ann = _svcs()["notifications"].broadcast_announcement(
        _cid(),
        title=title,
        body=body,
        target_scope=str(data.get("target_scope") or "all"),
        target_ids=data.get("target_ids") or [],
        created_by=_uid(),
    )
    _audit("broadcast_announcement", "announcement", ann["id"], {"scope": ann["target_scope"]})
    return jsonify({"announcement": ann}), 201


@admin_bp.get("/audit-logs")
@require_admin
def list_audit_logs():
    logs = _repos().audit_logs.list(_cid(), order_by="created_at", desc=True, limit=200)
    return jsonify({"audit_logs": logs})


def _clean_executions_for_college(cid: str) -> list[dict[str, Any]]:
    from datetime import datetime, timezone

    execs = _repos().ai_executions.list(cid, order_by="created_at", desc=True, limit=100)
    now = datetime.now(timezone.utc)
    active_futures = _svcs()["jobs"].futures
    has_active_worker = any(not f.done() for f in active_futures.values())
    cleaned_execs: list[dict[str, Any]] = []
    for ex in execs:
        if ex.get("status") == "running" and not has_active_worker:
            try:
                started = datetime.fromisoformat(
                    str(ex.get("started_at") or ex.get("created_at") or "").replace("Z", "+00:00")
                )
                if started.tzinfo is None:
                    started = started.replace(tzinfo=timezone.utc)
                stale = (now - started).total_seconds() > 60
            except Exception:
                stale = True
            if stale and not has_active_worker:
                _repos().ai_executions.delete_by_id(cid, ex["id"])
                continue
        cleaned_execs.append(ex)
    return cleaned_execs


def _clean_jobs_for_college(cid: str) -> list[dict[str, Any]]:
    jobs = _repos().jobs.list(cid, order_by="created_at", desc=True, limit=50)
    active_futures = _svcs()["jobs"].futures
    cleaned_jobs: list[dict[str, Any]] = []
    for j in jobs:
        if j.get("status") in {"queued", "running"}:
            fut = active_futures.get(j["id"])
            if not fut or fut.done():
                _repos().jobs.delete_by_id(cid, j["id"])
                continue
        cleaned_jobs.append(j)
    return cleaned_jobs


@admin_bp.get("/ai/overview")
@require_admin
def ai_overview():
    cid = _cid()
    prefetch = getattr(_repos().db, "prefetch", None)
    if callable(prefetch):
        prefetch(
            [
                ("ai_workflow_executions", {"college_id": cid}),
                ("background_jobs", {"college_id": cid}),
                ("document_embeddings", {"college_id": cid}),
            ]
        )
    return jsonify(
        {
            "executions": _clean_executions_for_college(cid),
            "jobs": _clean_jobs_for_college(cid),
            "vector_stats": _compute_vector_stats(cid),
        }
    )


@admin_bp.get("/ai/executions")
@require_admin
def list_ai_executions():
    return jsonify({"executions": _clean_executions_for_college(_cid())})


@admin_bp.get("/jobs")
@require_admin
def list_jobs():
    return jsonify({"jobs": _clean_jobs_for_college(_cid())})


@admin_bp.get("/jobs/<job_id>")
@require_admin
def get_job(job_id: str):
    job = _repos().jobs.get(_cid(), job_id)
    if not job:
        return jsonify({"error": "Background job not found."}), 404
    return jsonify({"job": job})


@admin_bp.get("/settings")
@require_admin
def get_settings():
    college = _repos().colleges.get_by_id(_cid())
    return jsonify(
        {
            "college": college,
            "db_backend": _repos().db.backend_name,
            "gemini_configured": bool(current_app.config.get("GEMINI_API_KEY")),
            "gemini_model": current_app.config.get("GEMINI_MODEL"),
        }
    )


@admin_bp.put("/settings")
@require_admin
def update_settings():
    data = request.get_json(silent=True) or {}
    college = _repos().colleges.get_by_id(_cid())
    merged = dict((college or {}).get("settings") or {})
    merged.update(data.get("settings") or {})
    updated = _repos().colleges.update_settings(_cid(), merged)
    _audit("update_college_settings", "college", _cid())
    return jsonify({"college": updated})

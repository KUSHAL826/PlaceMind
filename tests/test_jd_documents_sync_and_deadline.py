"""Tests for dynamic JD document fields, JD-Drive synchronization, and deadline auto-selection."""

from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone

import docx

from tests.conftest import CsrfClient, make_pdf_bytes


def _make_docx_bytes(text: str) -> bytes:
    d = docx.Document()
    d.add_paragraph(text)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _make_png_bytes() -> bytes:
    # Minimal valid PNG header + IHDR chunk (satisfies PNG magic-byte validator)
    return (
        b"\x89PNG\r\n\x1a\n"
        b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    )


def test_landing_header_layout_and_css(app_instance):
    client = app_instance.test_client()
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert 'class="landing-header"' in html
    css_resp = client.get("/static/css/styles.css")
    assert css_resp.status_code == 200
    css = css_resp.get_data(as_text=True)
    assert ".landing-header" in css


def test_dynamic_jd_documents_sync_drive_and_deadline_selection_with_relevance_warning(
    app_instance, admin_client
):
    # 1. Create batch + company
    batch_id = admin_client.post(
        "/api/admin/batches",
        json={
            "name": "2026-2027",
            "academic_year": "2026-2027",
            "graduation_year": 2027,
            "start_year": 2023,
            "end_year": 2027,
        },
    ).get_json()["batch"]["id"]

    company_id = admin_client.post(
        "/api/admin/companies",
        json={"name": "SyncTech AI", "industry": "AI"},
    ).get_json()["company"]["id"]

    # Create 12 students: 4 relevant (Python/SQL/Project/Intern -> ATS > 75%),
    # 8 irrelevant (no Python/Project/Intern -> ATS < 50%).
    students = []
    for idx in range(1, 13):
        usn = f"1BY23CS{idx:03d}"
        id_card = f"ID-{usn}"
        email = f"st{idx}@bmsit.ac.in"
        admin_client.post(
            "/api/admin/students",
            json={
                "batch_id": batch_id,
                "id_card_number": id_card,
                "usn": usn,
                "full_name": f"Student {idx}",
                "email": email,
                "dob": "2005-06-15",
                "branch": "CSE",
                "cgpa": round(9.0 - idx * 0.05, 2),
                "active_backlogs": 0,
            },
        )
        sc = CsrfClient(app_instance.test_client())
        assert (
            sc.post(
                "/api/auth/student/login",
                json={"email": email, "dob": "2005-06-15", "id_card_number": id_card},
            ).status_code
            == 200
        )
        students.append({"idx": idx, "usn": usn, "client": sc})

    # 2. Admin creates & publishes JD with dynamic document fields, future deadline,
    # target_candidates_count=10, min_ats_relevance_score=50, and sync_drive=True
    future_dl = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
    jd_resp = admin_client.post(
        "/api/admin/jds",
        json={
            "company_id": company_id,
            "title": "AI Backend Developer",
            "role_name": "AI Backend Developer",
            "description_text": "Python, SQL, Flask, LangGraph backend engineering.",
            "required_skills": ["Python", "SQL", "Flask"],
            "min_cgpa": 7.0,
            "max_active_backlogs": 0,
            "eligible_branches": ["CSE"],
            "eligible_batch_ids": [batch_id],
            "required_documents": [
                {"field_name": "Resume", "file_type": "pdf", "required": True},
                {"field_name": "Photo", "file_type": "image", "required": True},
                {"field_name": "MarksCSV", "file_type": "csv", "required": True},
                {"field_name": "CoverNote", "file_type": "word", "required": True},
            ],
            "submission_deadline": future_dl,
            "target_candidates_count": 10,
            "min_ats_relevance_score": 50.0,
            "status": "published",
            "sync_drive": True,
        },
    )
    assert jd_resp.status_code == 201
    jd = jd_resp.get_json()["jd"]
    assert len(jd["required_documents"]) == 4

    # Verify synchronized drive was automatically created and students were notified
    drives = admin_client.get(f"/api/admin/drives?jd_id={jd['id']}").get_json()["drives"]
    assert len(drives) == 1
    drive = drives[0]
    drive_id = drive["id"]
    assert drive["openings_count"] == 10
    assert len(drive["required_documents"]) == 4

    # Verify JD update automatically synchronizes to linked drive
    new_dl = (datetime.now(timezone.utc) + timedelta(hours=4)).isoformat()
    admin_client.put(
        f"/api/admin/jds/{jd['id']}",
        json={"submission_deadline": new_dl, "target_candidates_count": 10},
    )
    synced_drive = admin_client.get(f"/api/admin/drives/{drive_id}").get_json()["drive"]
    assert synced_drive["application_deadline"] == new_dl

    # Eligible student got notified about the drive
    st1_notifs = students[0]["client"].get("/api/student/notifications").get_json()["notifications"]
    assert any("New Eligible Drive" in n["title"] for n in st1_notifs)

    # 3. Validate dynamic document enforcement on student application
    # Missing documents -> 400
    missing_resp = students[0]["client"].post(
        f"/api/student/drives/{drive_id}/apply", json={}
    )
    assert missing_resp.status_code == 400

    # Wrong file type (uploading CSV bytes for PDF Resume field) -> 400
    wrong_type = students[0]["client"].post(
        f"/api/student/drives/{drive_id}/apply",
        data={
            "doc_Resume": (io.BytesIO(b"a,b\n1,2"), "resume.csv"),
            "doc_Photo": (io.BytesIO(_make_png_bytes()), "photo.png"),
            "doc_MarksCSV": (io.BytesIO(b"sem,gpa\n1,8.5"), "marks.csv"),
            "doc_CoverNote": (io.BytesIO(_make_docx_bytes("Cover note")), "cover.docx"),
        },
        content_type="multipart/form-data",
    )
    assert wrong_type.status_code == 400

    # 4. All 12 students apply with valid typed documents:
    # Students 1-4 have Python + SQL + Project + Intern -> high ATS (>75%)
    # Students 5-12 have generic non-matching text -> low ATS (<50%)
    first_app_doc_id = None
    for st in students:
        if st["idx"] <= 4:
            resume_txt = (
                f"Candidate {st['usn']} Python Flask SQL Backend Engineer "
                "Project: PlaceMind AI Platform Intern: Backend Intern"
            )
        else:
            resume_txt = (
                f"Candidate {st['usn']} General humanities essay writing and campus club coordinator role"
            )
        app_resp = st["client"].post(
            f"/api/student/drives/{drive_id}/apply",
            data={
                "doc_Resume": (io.BytesIO(make_pdf_bytes(resume_txt)), "resume.pdf"),
                "doc_Photo": (io.BytesIO(_make_png_bytes()), "photo.png"),
                "doc_MarksCSV": (io.BytesIO(b"sem,cgpa\n6,8.5"), "marks.csv"),
                "doc_CoverNote": (
                    io.BytesIO(_make_docx_bytes(f"Statement for {st['usn']}")),
                    "cover.docx",
                ),
            },
            content_type="multipart/form-data",
        )
        assert app_resp.status_code == 201
        if first_app_doc_id is None:
            first_app_doc_id = app_resp.get_json()["application"]["submitted_documents"][0]["id"]

    # Cross-student download of submitted application document blocked (403)
    assert (
        students[0]["client"]
        .get(f"/api/student/application-documents/{first_app_doc_id}/download")
        .status_code
        == 200
    )
    assert (
        students[1]["client"]
        .get(f"/api/student/application-documents/{first_app_doc_id}/download")
        .status_code
        == 403
    )

    # 5. Simulate deadline elapsed by setting JD/drive deadline to the past
    past_dl = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    admin_client.put(
        f"/api/admin/drives/{drive_id}",
        json={"application_deadline": past_dl},
    )

    # Trigger automatic deadline processing via student notifications check (lazy auto-trigger)
    st1_after = students[0]["client"].get("/api/student/notifications").get_json()["notifications"]
    assert any("Selected:" in n["title"] for n in st1_after)

    # Student 12 (lowest CGPA irrelevant) was NOT in top 10
    st12_after = students[11]["client"].get("/api/student/notifications").get_json()["notifications"]
    assert not any("Selected:" in n["title"] for n in st12_after)

    # 6. Admin sees exact relevance mismatch warning: 10 required -> 4 relevant, 6 irrelevant selected!
    drive_after = admin_client.get(f"/api/admin/drives/{drive_id}").get_json()["drive"]
    report = drive_after["deadline_selection_report"]
    assert report["target_count"] == 10
    assert report["selected_count"] == 10
    assert report["relevant_count"] == 4
    assert report["irrelevant_count"] == 6
    assert report["has_irrelevant_selections"] is True
    assert "4 relevant" in report["warning_message"]
    assert "6 irrelevant" in report["warning_message"]

    # 7. Admin adds drive date & time -> notifies ONLY selected candidates (NOT rejected student 12)
    sched_resp = admin_client.put(
        f"/api/admin/drives/{drive_id}",
        json={
            "drive_date": "2026-12-20",
            "reporting_time": "09:30 AM",
            "venue_or_link": "BMSIT Main Auditorium",
        },
    )
    assert sched_resp.status_code == 200
    st1_sched = students[0]["client"].get("/api/student/notifications").get_json()["notifications"]
    assert any("Drive Schedule Confirmed" in n["title"] for n in st1_sched)
    st12_sched = students[11]["client"].get("/api/student/notifications").get_json()["notifications"]
    assert not any("Drive Schedule Confirmed" in n["title"] for n in st12_sched)


def test_branch_targeting_use_for_ats_document_selection_and_branches_config(
    app_instance, admin_client
):
    client = app_instance.test_client()
    branches_js = client.get("/static/js/branches.js").get_data(as_text=True)
    for br in ("CSE", "ECE", "AIML", "CSBS", "EEE", "CIVIL", "MECH"):
        assert br in branches_js
    assert "/static/js/branches.js" in client.get("/admin").get_data(as_text=True)
    assert "/static/js/branches.js" in client.get("/student").get_data(as_text=True)

    batch_id = admin_client.post(
        "/api/admin/batches",
        json={
            "name": "2027-2028",
            "academic_year": "2027-2028",
            "graduation_year": 2028,
            "start_year": 2024,
            "end_year": 2028,
        },
    ).get_json()["batch"]["id"]

    company_id = admin_client.post(
        "/api/admin/companies",
        json={"name": "BranchCorp", "industry": "Cloud"},
    ).get_json()["company"]["id"]

    # Create one CSE student and one MECH student
    for usn, branch, email in (
        ("1BY24CS001", "CSE", "cse1@bmsit.ac.in"),
        ("1BY24ME001", "MECH", "mech1@bmsit.ac.in"),
    ):
        assert (
            admin_client.post(
                "/api/admin/students",
                json={
                    "batch_id": batch_id,
                    "id_card_number": f"ID-{usn}",
                    "usn": usn,
                    "full_name": f"Student {branch}",
                    "email": email,
                    "dob": "2006-05-10",
                    "branch": branch,
                    "cgpa": 8.9,
                    "active_backlogs": 0,
                },
            ).status_code
            == 201
        )

    cse_client = CsrfClient(app_instance.test_client())
    mech_client = CsrfClient(app_instance.test_client())
    assert (
        cse_client.post(
            "/api/auth/student/login",
            json={"email": "cse1@bmsit.ac.in", "dob": "2006-05-10", "id_card_number": "ID-1BY24CS001"},
        ).status_code
        == 200
    )
    assert (
        mech_client.post(
            "/api/auth/student/login",
            json={"email": "mech1@bmsit.ac.in", "dob": "2006-05-10", "id_card_number": "ID-1BY24ME001"},
        ).status_code
        == 200
    )

    # Admin creates & publishes JD targeting ONLY ["CSE", "AIML"] without specifying batches
    # (should auto-target active batches and appear ONLY in CSE/AIML student tabs, NOT MECH)
    future_dl = (datetime.now(timezone.utc) + timedelta(hours=3)).isoformat()
    jd_resp = admin_client.post(
        "/api/admin/jds",
        json={
            "company_id": company_id,
            "title": "Cloud Engineer",
            "role_name": "Cloud Engineer",
            "description_text": "Python, Flask, SQL microservices.",
            "required_skills": ["Python", "Flask", "SQL"],
            "min_cgpa": 7.0,
            "max_active_backlogs": 0,
            "eligible_branches": ["CSE", "AIML"],
            "required_documents": [
                {"field_name": "BioNote", "file_type": "pdf", "required": True, "use_for_ats": False},
                {"field_name": "TechDossier", "file_type": "pdf", "required": True, "use_for_ats": True},
            ],
            "submission_deadline": future_dl,
            "target_candidates_count": 1,
            "min_ats_relevance_score": 50.0,
            "status": "published",
            "sync_drive": True,
        },
    )
    assert jd_resp.status_code == 201
    jd = jd_resp.get_json()["jd"]

    # CSE sees the drive; MECH does NOT
    cse_drives = cse_client.get("/api/student/dashboard").get_json()["eligible_drives"]
    mech_drives = mech_client.get("/api/student/dashboard").get_json()["eligible_drives"]
    assert len(cse_drives) == 1
    assert mech_drives == []
    drive_id = cse_drives[0]["id"]

    # CSE student uploads BioNote (no matching skills, use_for_ats=False)
    # and TechDossier (matching Python/Flask/SQL/Project/Intern, use_for_ats=True)
    app_resp = cse_client.post(
        f"/api/student/drives/{drive_id}/apply",
        data={
            "doc_BioNote": (io.BytesIO(make_pdf_bytes("Sports club president and music")), "bio.pdf"),
            "doc_TechDossier": (
                io.BytesIO(
                    make_pdf_bytes(
                        "Python Flask SQL backend developer Project: CloudAPI Intern: SRE Intern"
                    )
                ),
                "tech.pdf",
            ),
        },
        content_type="multipart/form-data",
    )
    assert app_resp.status_code == 201

    # Trigger deadline selection -> uses TechDossier ONLY (so ATS score >= 50, relevant_count == 1)
    proc = admin_client.post(
        f"/api/admin/drives/{drive_id}/process-deadline",
        json={"force": True},
    )
    assert proc.status_code == 200
    report = proc.get_json()["report"]
    assert report["selected_count"] == 1
    assert report["relevant_count"] == 1
    assert report["irrelevant_count"] == 0


def test_job_specific_resume_required_on_apply_and_used_for_ats_selection(
    app_instance, admin_client
):
    batch_id = admin_client.post(
        "/api/admin/batches",
        json={
            "name": "2028-2029",
            "academic_year": "2028-2029",
            "graduation_year": 2029,
            "start_year": 2025,
            "end_year": 2029,
        },
    ).get_json()["batch"]["id"]

    company_id = admin_client.post(
        "/api/admin/companies",
        json={"name": "JobResumeTech", "industry": "Software"},
    ).get_json()["company"]["id"]

    admin_client.post(
        "/api/admin/students",
        json={
            "batch_id": batch_id,
            "id_card_number": "ID-1BY25CS001",
            "usn": "1BY25CS001",
            "full_name": "Riya Sharma",
            "email": "riya@bmsit.ac.in",
            "dob": "2006-03-20",
            "branch": "CSE",
            "cgpa": 9.1,
            "active_backlogs": 0,
        },
    )

    st_client = CsrfClient(app_instance.test_client())
    assert (
        st_client.post(
            "/api/auth/student/login",
            json={
                "email": "riya@bmsit.ac.in",
                "dob": "2006-03-20",
                "id_card_number": "ID-1BY25CS001",
            },
        ).status_code
        == 200
    )

    # Standard JD with NO custom required_documents listed
    jd_resp = admin_client.post(
        "/api/admin/jds",
        json={
            "company_id": company_id,
            "title": "Backend Engineer",
            "role_name": "Backend Engineer",
            "description_text": "Python, Flask, SQL microservices.",
            "required_skills": ["Python", "Flask", "SQL"],
            "min_cgpa": 7.0,
            "max_active_backlogs": 0,
            "eligible_branches": ["CSE"],
            "eligible_batch_ids": [batch_id],
            "target_candidates_count": 1,
            "min_ats_relevance_score": 50.0,
            "status": "published",
            "sync_drive": True,
        },
    )
    assert jd_resp.status_code == 201
    drive_id = st_client.get("/api/student/dashboard").get_json()["eligible_drives"][0]["id"]

    # 1. Applying without uploading a resume (nor having a profile resume) -> rejected (400)
    empty_apply = st_client.post(f"/api/student/drives/{drive_id}/apply", json={})
    assert empty_apply.status_code == 400
    assert "resume" in empty_apply.get_json()["error"].lower()

    # 2. Student uploads an unrelated non-technical profile resume first
    assert (
        st_client.post(
            "/api/student/resumes",
            data={"file": (io.BytesIO(make_pdf_bytes("Music club volunteer")), "general.pdf")},
            content_type="multipart/form-data",
        ).status_code
        == 201
    )

    # 3. Student applies to the job WITH a job-specific tailored Resume (Python/Flask/SQL/Project/Intern)
    apply_resp = st_client.post(
        f"/api/student/drives/{drive_id}/apply",
        data={
            "doc_Resume": (
                io.BytesIO(
                    make_pdf_bytes(
                        "Riya Sharma Python Flask SQL Developer Project: OrderAPI Intern: Backend Intern"
                    )
                ),
                "riya_backend_resume.pdf",
            )
        },
        content_type="multipart/form-data",
    )
    assert apply_resp.status_code == 201
    submitted = apply_resp.get_json()["application"]["submitted_documents"]
    assert len(submitted) == 1
    assert submitted[0]["field_name"] == "Resume"

    # 4. Run bulk ATS screening & deadline selection -> MUST score using the job-specific resume
    bulk = admin_client.post(
        f"/api/admin/drives/{drive_id}/ai-screen", json={"sync": True}
    )
    assert bulk.status_code == 200
    assert bulk.get_json()["job"]["result"]["succeeded"] == 1

    proc = admin_client.post(
        f"/api/admin/drives/{drive_id}/process-deadline", json={"force": True}
    )
    assert proc.status_code == 200
    report = proc.get_json()["report"]
    assert report["selected_count"] == 1
    assert report["relevant_count"] == 1
    assert report["irrelevant_count"] == 0

    # 5. Verify persistent student-side embedding, HMAC score signature, tamper detection,
    #    instant verified Admin shortlisting without re-running LLM, and DB semantic search
    repos = app_instance.extensions["repos"]
    from app.security import verify_ats_score

    apps_admin = admin_client.get(f"/api/admin/applications?drive_id={drive_id}").get_json()["applications"]
    assert len(apps_admin) == 1
    assert apps_admin[0]["score_verified"] is True
    assert apps_admin[0]["score_source"] == "student_application"
    assert apps_admin[0]["ats_score"] >= 75

    # Student's uploaded job resume embedding persisted in document_embeddings
    cid = apps_admin[0]["college_id"]
    embs = repos.embeddings.list(cid, {"entity_type": "resume"})
    assert len(embs) >= 1

    # Admin bulk ATS returns completed synchronously (0 LLM work) when all applicants are already verified
    instant_bulk = admin_client.post(f"/api/admin/drives/{drive_id}/ai-screen", json={"sync": False})
    assert instant_bulk.status_code == 200
    assert instant_bulk.get_json()["job"]["status"] == "completed"
    assert instant_bulk.get_json()["job"]["result"]["already_scored"] == 1

    # Admin semantic search reuses student-side persisted embeddings
    search_resp = admin_client.post(
        "/api/admin/ai/semantic-search",
        json={"query": "Python Flask SQL backend", "branch": "CSE", "top_k": 5},
    )
    assert search_resp.status_code == 200
    assert len(search_resp.get_json()["results"]) == 1
    assert search_resp.get_json()["results"][0]["metadata"]["usn"] == "1BY25CS001"

    # Combined AI overview endpoint returns vector_stats and jobs in 1 request (zero graph audit overhead)
    ov_resp = admin_client.get("/api/admin/ai/overview")
    assert ov_resp.status_code == 200
    ov = ov_resp.get_json()
    assert "jobs" in ov and "executions" not in ov and ov["vector_stats"]["resumes"]["indexed_documents"] >= 1

    # Tampered ATS score fails cryptographic verification
    assessment = repos.ai_assessments.find_one(cid, {"drive_id": drive_id})
    tampered = {**assessment, "ats_score": 99.99}
    assert verify_ats_score(tampered, college_id=cid, secret_key=app_instance.config["SECRET_KEY"]) is False

"""Full 24-step end-to-end campus placement lifecycle integration test."""

from __future__ import annotations

from tests.conftest import (
    CsrfClient,
    make_pdf_bytes,
    make_students_xlsx,
)


def test_complete_24_step_placement_lifecycle(app_instance, admin_client):
    # 0. Verify zero hardcoded batches exist initially
    r = admin_client.get("/api/admin/batches")
    assert r.status_code == 200
    assert r.get_json()["batches"] == []

    # 1-2. Admin creates dynamic batch 2026-2027 (and another batch 2025-2026)
    r = admin_client.post(
        "/api/admin/batches",
        json={
            "name": "2026-2027",
            "academic_year": "2026-2027",
            "graduation_year": 2027,
            "start_year": 2023,
            "end_year": 2027,
            "description": "BE Graduating Class of 2027",
        },
    )
    assert r.status_code == 201
    batch = r.get_json()["batch"]
    batch_id = batch["id"]

    # 3. Admin edits the batch name and verifies update persists
    r = admin_client.put(
        f"/api/admin/batches/{batch_id}",
        json={"name": "2026-2027-BE", "description": "Updated description"},
    )
    assert r.status_code == 200
    assert r.get_json()["batch"]["name"] == "2026-2027-BE"

    # Also create a second batch to test wrong-batch isolation
    other_batch_id = admin_client.post(
        "/api/admin/batches",
        json={
            "name": "2025-2026",
            "academic_year": "2025-2026",
            "graduation_year": 2026,
            "start_year": 2022,
            "end_year": 2026,
        },
    ).get_json()["batch"]["id"]

    # 4. Admin imports students via Excel into 2026-2027-BE
    xlsx_bytes = make_students_xlsx(
        [
            ["USN", "Full Name", "Institutional Email", "DOB", "Branch", "CGPA", "Active Backlogs"],
            ["1BY23CS001", "Asha Rao", "asha@bmsit.ac.in", "2005-05-10", "CSE", 8.9, 0],
            ["1BY23ME002", "Vikram M", "vikram@bmsit.ac.in", "2005-03-12", "MECH", 8.5, 0],
            ["1BY23CS001", "Duplicate USN", "dup@bmsit.ac.in", "2005-01-01", "CSE", 7.0, 0],
        ]
    )
    parse_resp = admin_client.post(
        "/api/admin/students/import/parse",
        data={"file": (io_bytes(xlsx_bytes), "students.xlsx")},
        content_type="multipart/form-data",
    )
    assert parse_resp.status_code == 200
    parsed = parse_resp.get_json()
    assert parsed["total_rows"] == 3

    commit_resp = admin_client.post(
        "/api/admin/students/import/commit",
        json={
            "batch_id": batch_id,
            "rows": parsed["rows"],
            "mapping": parsed["suggested_mapping"],
        },
    )
    assert commit_resp.status_code == 201
    imp = commit_resp.get_json()
    assert imp["imported_count"] == 2
    assert imp["failed_count"] == 1
    asha = next(s for s in imp["imported"] if s["usn"] == "1BY23CS001")

    # Add a student in the other batch to test batch targeting
    admin_client.post(
        "/api/admin/students",
        json={
            "batch_id": other_batch_id,
            "usn": "1BY22CS099",
            "full_name": "Senior Student",
            "email": "senior@bmsit.ac.in",
            "dob": "2004-02-02",
            "branch": "CSE",
            "cgpa": 9.1,
            "active_backlogs": 0,
        },
    )

    # 5. Admin creates Company X
    comp_resp = admin_client.post(
        "/api/admin/companies",
        json={
            "name": "Acme AI Labs",
            "industry": "Artificial Intelligence",
            "location": "Bengaluru",
            "hr_name": "Priya",
            "hr_email": "hr@acme.ai",
        },
    )
    assert comp_resp.status_code == 201
    company_id = comp_resp.get_json()["company"]["id"]

    # 6-7. Admin creates JD with detailed rich-text description (including XSS payload to verify sanitization)
    jd_resp = admin_client.post(
        "/api/admin/jds",
        json={
            "company_id": company_id,
            "title": "AI Engineer",
            "role_name": "AI Engineer",
            "description_html": "<p>Build LLM apps with Python.</p><script>alert('xss')</script>",
            "responsibilities": "Design LangGraph workflows",
            "required_skills": ["Python", "SQL", "Flask"],
            "preferred_skills": ["Docker"],
            "min_cgpa": 7.5,
            "max_active_backlogs": 0,
            "eligible_branches": ["CSE", "ISE"],
            "employment_type": "Full-time",
            "opportunity_category": "Permanent job",
            "package_ctc": "14 LPA",
            "status": "draft",
        },
    )
    assert jd_resp.status_code == 201
    jd = jd_resp.get_json()["jd"]
    jd_id = jd["id"]
    assert "<script>" not in jd["description_html"]
    assert "Build LLM apps with Python." in jd["description_text"]

    # 8-9. Admin reopens JD, edits description, updates in place (same ID, v2), and publishes
    edit_resp = admin_client.put(
        f"/api/admin/jds/{jd_id}",
        json={
            "description_html": "<p>Build production LLM &amp; RAG systems with Python and SQL.</p>",
            "status": "published",
            "change_summary": "Added RAG requirement and published",
        },
    )
    assert edit_resp.status_code == 200
    updated_jd = edit_resp.get_json()["jd"]
    assert updated_jd["id"] == jd_id
    assert updated_jd["current_version"] == 2
    assert updated_jd["status"] == "published"
    assert len(updated_jd["versions"]) == 2

    # 10-11. Admin creates placement drive using that JD and selects batch 2026-2027-BE + CSE/ISE
    drive_resp = admin_client.post(
        "/api/admin/drives",
        json={
            "company_id": company_id,
            "jd_id": jd_id,
            "drive_name": "Acme AI Campus Drive 2027",
            "batch_ids": [batch_id],
            "branches": ["CSE", "ISE"],
            "min_cgpa": 7.5,
            "max_active_backlogs": 0,
            "openings_count": 5,
            "status": "published",
        },
    )
    assert drive_resp.status_code == 201
    drive_id = drive_resp.get_json()["drive"]["id"]

    # 12-13. Student activates account via USN+DOB verification -> activation token -> password, logs in, and sees ONLY eligible drives
    st_client = CsrfClient(app_instance.test_client())
    v_resp = st_client.post(
        "/api/auth/student/verify-identity",
        json={"email": "asha@bmsit.ac.in", "usn": "1BY23CS001", "dob": "2005-05-10"},
    )
    assert v_resp.status_code == 200
    token = v_resp.get_json()["activation_token"]
    act_resp = st_client.post(
        "/api/auth/student/activate",
        json={
            "email": "asha@bmsit.ac.in",
            "activation_token": token,
            "password": "StudentSecurePassword!9",
            "consent_accepted": True,
        },
    )
    assert act_resp.status_code == 200

    drives_for_asha = st_client.get("/api/student/drives").get_json()["drives"]
    assert len(drives_for_asha) == 1
    assert drives_for_asha[0]["id"] == drive_id

    # Verify wrong-branch student (Vikram in MECH) sees 0 drives and cannot apply
    vikram_client = _activate_and_login_student(
        app_instance, "vikram@bmsit.ac.in", "1BY23ME002", "2005-03-12"
    )
    assert vikram_client.get("/api/student/drives").get_json()["drives"] == []
    assert vikram_client.post(f"/api/student/drives/{drive_id}/apply", json={}).status_code == 403

    # Verify wrong-batch student (Senior in 2025-2026) sees 0 drives and cannot apply
    senior_client = _activate_and_login_student(
        app_instance, "senior@bmsit.ac.in", "1BY22CS099", "2004-02-02"
    )
    assert senior_client.get("/api/student/drives").get_json()["drives"] == []
    assert senior_client.post(f"/api/student/drives/{drive_id}/apply", json={}).status_code == 403

    # 14-15. Asha uploads PDF resume and LangGraph performs Resume Quality Analysis
    pdf_bytes = make_pdf_bytes(
        "Asha Rao\nasha@bmsit.ac.in\nSkills: Python, Flask, SQL\n"
        "Project: Campus Placement AI System\nIntern: Backend Intern"
    )
    up_resp = st_client.post(
        "/api/student/resumes",
        data={"file": (io_bytes(pdf_bytes), "asha_resume.pdf")},
        content_type="multipart/form-data",
    )
    assert up_resp.status_code == 201
    resume_id = up_resp.get_json()["resume"]["id"]

    qa_resp = st_client.post(f"/api/student/resumes/{resume_id}/analyze")
    assert qa_resp.status_code == 200
    assert qa_resp.get_json()["analysis"]["quality_score"] == 84.5

    # Asha applies to the eligible drive
    app_resp = st_client.post(f"/api/student/drives/{drive_id}/apply", json={})
    assert app_resp.status_code == 201
    application_id = app_resp.get_json()["application"]["id"]

    # 16. LangGraph executes ATS screening (sync bulk job)
    screen_resp = admin_client.post(
        f"/api/admin/drives/{drive_id}/ai-screen", json={"sync": True}
    )
    assert screen_resp.status_code == 200
    job = screen_resp.get_json()["job"]
    assert job["status"] == "completed"
    assert job["result"]["succeeded"] == 1

    # 17-18. Admin reviews rankings, gets AI recommendation, and publishes approved shortlist
    rec_resp = admin_client.post(
        f"/api/admin/drives/{drive_id}/shortlist/recommend", json={"top_n": 10}
    )
    assert rec_resp.status_code == 200
    assert rec_resp.get_json()["candidates"][0]["ats_score"] > 70

    pub_resp = admin_client.post(
        f"/api/admin/drives/{drive_id}/shortlist/publish",
        json={"shortlisted_application_ids": [application_id]},
    )
    assert pub_resp.status_code == 200
    assert pub_resp.get_json()["shortlisted_count"] == 1

    # 19. Student receives feedback & generates interview prep + career recommendations
    fb = st_client.get(f"/api/student/drives/{drive_id}/feedback").get_json()
    assert fb["shortlisted"] is True
    assert fb["assessment"]["ats_score"] > 70

    prep = st_client.post(f"/api/student/drives/{drive_id}/interview-prep").get_json()
    assert len(prep["interview_prep"]["technical_questions"]) > 0

    recs = st_client.get("/api/student/recommendations").get_json()
    assert len(recs["recommendations"]) == 1

    # 20-21. Admin creates recruitment round & uploads document; student views schedule
    rnd_resp = admin_client.post(
        f"/api/admin/drives/{drive_id}/rounds",
        json={
            "title": "Technical Interview",
            "round_date": "2027-01-15",
            "start_time": "10:00 AM",
            "venue": "BMSIT Placement Block Room 204",
            "status": "published",
        },
    )
    assert rnd_resp.status_code == 201
    st_apps = st_client.get("/api/student/applications").get_json()["applications"]
    assert len(st_apps[0]["rounds"]) == 1
    assert st_apps[0]["rounds"][0]["title"] == "Technical Interview"

    # 22-23. Admin records official selection & offer; student views official placement status
    offer_resp = admin_client.post(
        "/api/admin/placements",
        json={
            "student_id": asha["id"],
            "company_id": company_id,
            "drive_id": drive_id,
            "job_role": "AI Engineer",
            "employment_type": "Full-time",
            "opportunity_category": "Permanent job",
            "ctc_lpa": 14.0,
            "offer_status": "offer_accepted",
        },
    )
    assert offer_resp.status_code == 201
    st_offers = st_client.get("/api/student/offers").get_json()["offers"]
    assert len(st_offers) == 1
    assert st_offers[0]["offer_status"] == "offer_accepted"

    # 24. Admin reviews batch-wise analytics (and exports Excel & PDF)
    an_resp = admin_client.get(f"/api/admin/analytics?batch_id={batch_id}")
    assert an_resp.status_code == 200
    an = an_resp.get_json()
    assert an["summary"]["registered_students"] == 2
    assert an["summary"]["selected_students"] == 1
    assert an["summary"]["placement_percentage"] == 50.0
    assert an["summary"]["highest_ctc_lpa"] == 14.0

    assert admin_client.get("/api/admin/analytics/export/excel").status_code == 200
    assert admin_client.get("/api/admin/analytics/export/pdf").status_code == 200


def io_bytes(data: bytes):
    import io

    return io.BytesIO(data)


def _activate_and_login_student(app_instance, email: str, usn: str, dob: str) -> CsrfClient:
    c = CsrfClient(app_instance.test_client())
    r1 = c.post(
        "/api/auth/student/verify-identity",
        json={"email": email, "usn": usn, "dob": dob},
    )
    assert r1.status_code == 200
    token = r1.get_json()["activation_token"]
    r2 = c.post(
        "/api/auth/student/activate",
        json={
            "email": email,
            "activation_token": token,
            "password": "StudentPassword!123",
            "consent_accepted": True,
        },
    )
    assert r2.status_code == 200
    return c

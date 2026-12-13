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

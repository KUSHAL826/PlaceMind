"""Security, negative validation, error handling, and edge-case tests."""

from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone

import pytest

from app.config import Config, ConfigurationError
from tests.conftest import (
    CsrfClient,
    DeterministicTestLLMGateway,
    make_pdf_bytes,
)


def _setup_batch_company_jd_drive(admin_client):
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
        json={"name": "Beta Systems", "industry": "Cloud"},
    ).get_json()["company"]["id"]

    jd_id = admin_client.post(
        "/api/admin/jds",
        json={
            "company_id": company_id,
            "title": "Backend Engineer",
            "role_name": "Backend Engineer",
            "description_text": "Python and SQL engineering role.",
            "required_skills": ["Python", "SQL"],
            "min_cgpa": 7.0,
            "max_active_backlogs": 0,
            "eligible_branches": ["CSE"],
            "status": "published",
        },
    ).get_json()["jd"]["id"]

    drive_id = admin_client.post(
        "/api/admin/drives",
        json={
            "company_id": company_id,
            "jd_id": jd_id,
            "drive_name": "Beta Drive 2027",
            "batch_ids": [batch_id],
            "branches": ["CSE"],
            "min_cgpa": 7.0,
            "max_active_backlogs": 0,
            "status": "published",
        },
    ).get_json()["drive"]["id"]
    return batch_id, company_id, jd_id, drive_id


def _create_and_login_student(app_instance, admin_client, batch_id, usn, email):
    id_card = f"CARD-{usn}"
    st_id = admin_client.post(
        "/api/admin/students",
        json={
            "batch_id": batch_id,
            "id_card_number": id_card,
            "usn": usn,
            "full_name": f"Student {usn}",
            "email": email,
            "dob": "2005-01-15",
            "branch": "CSE",
            "cgpa": 8.4,
            "active_backlogs": 0,
        },
    ).get_json()["student"]["id"]
    client = CsrfClient(app_instance.test_client())
    resp = client.post(
        "/api/auth/student/login",
        json={"email": email, "dob": "2005-01-15", "id_card_number": id_card},
    )
    assert resp.status_code == 200
    return st_id, client


def test_duplicate_batch_and_unsafe_delete_blocked(admin_client):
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

    dup = admin_client.post(
        "/api/admin/batches",
        json={
            "name": "2027-2028",
            "academic_year": "2027-2028",
            "graduation_year": 2028,
            "start_year": 2024,
            "end_year": 2028,
        },
    )
    assert dup.status_code == 409

    # Attach a student to the batch -> deletion must fail with 409
    admin_client.post(
        "/api/admin/students",
        json={
            "batch_id": batch_id,
            "usn": "1BY24CS001",
            "full_name": "Test Student",
            "email": "test24@bmsit.ac.in",
            "dob": "2006-01-01",
            "branch": "CSE",
            "cgpa": 8.0,
            "active_backlogs": 0,
        },
    )
    del_resp = admin_client.delete(f"/api/admin/batches/{batch_id}")
    assert del_resp.status_code == 409


def test_jd_archive_when_referenced_by_drive(admin_client):
    _, _, jd_id, _ = _setup_batch_company_jd_drive(admin_client)
    res = admin_client.delete(f"/api/admin/jds/{jd_id}")
    assert res.status_code == 200
    body = res.get_json()
    assert body["action"] == "archived"
    assert body["jd"]["status"] == "archived"


def test_unauthorized_admin_apis_and_csrf_protection(app_instance, admin_client):
    # Unauthenticated request to admin API
    anon = CsrfClient(app_instance.test_client())
    assert anon.get("/api/admin/batches").status_code == 401

    # Missing CSRF token on POST
    raw = app_instance.test_client()
    assert raw.post("/api/auth/admin/login", json={"password": "y"}).status_code == 403

    # Student attempting to call admin API -> 403
    batch_id, _, _, _ = _setup_batch_company_jd_drive(admin_client)
    _, st_client = _create_and_login_student(
        app_instance, admin_client, batch_id, "1BY23CS010", "s10@bmsit.ac.in"
    )
    assert st_client.get("/api/admin/batches").status_code == 403
    assert st_client.post("/api/admin/batches", json={"name": "hack"}).status_code == 403

    # Wrong DOB or wrong ID card number rejected on student login
    bad_client = CsrfClient(app_instance.test_client())
    assert bad_client.post(
        "/api/auth/student/login",
        json={"email": "s10@bmsit.ac.in", "dob": "2000-01-01", "id_card_number": "CARD-1BY23CS010"},
    ).status_code == 401
    assert bad_client.post(
        "/api/auth/student/login",
        json={"email": "s10@bmsit.ac.in", "dob": "2005-01-15", "id_card_number": "WRONG-CARD"},
    ).status_code == 401


def test_cross_student_resume_access_and_profile_tampering_blocked(app_instance, admin_client):
    batch_id, _, _, drive_id = _setup_batch_company_jd_drive(admin_client)
    _, st1 = _create_and_login_student(
        app_instance, admin_client, batch_id, "1BY23CS011", "s11@bmsit.ac.in"
    )
    _, st2 = _create_and_login_student(
        app_instance, admin_client, batch_id, "1BY23CS012", "s12@bmsit.ac.in"
    )

    # Student 1 uploads a resume
    up = st1.post(
        "/api/student/resumes",
        data={"file": (io.BytesIO(make_pdf_bytes("Python Developer Resume")), "r1.pdf")},
        content_type="multipart/form-data",
    )
    assert up.status_code == 201
    resume_id = up.get_json()["resume"]["id"]

    # Student 2 cannot download or analyze Student 1's resume
    assert st2.get(f"/api/student/resumes/{resume_id}/download").status_code == 403
    assert st2.post(f"/api/student/resumes/{resume_id}/analyze").status_code == 404

    # Student cannot tamper with academic CGPA or USN
    tamper = st1.put("/api/student/profile", json={"cgpa": 9.99})
    assert tamper.status_code == 403

    # Duplicate application blocked
    assert st1.post(f"/api/student/drives/{drive_id}/apply", json={}).status_code == 201
    assert st1.post(f"/api/student/drives/{drive_id}/apply", json={}).status_code == 409


def test_invalid_excel_invalid_pdf_and_scanned_pdf(app_instance, admin_client):
    batch_id, _, _, _ = _setup_batch_company_jd_drive(admin_client)
    _, st1 = _create_and_login_student(
        app_instance, admin_client, batch_id, "1BY23CS020", "s20@bmsit.ac.in"
    )

    # Invalid Excel upload
    bad_xl = admin_client.post(
        "/api/admin/students/import/parse",
        data={"file": (io.BytesIO(b"not-an-excel-file"), "bad.xlsx")},
        content_type="multipart/form-data",
    )
    assert bad_xl.status_code == 400

    # Invalid/spoofed PDF magic bytes
    bad_pdf = st1.post(
        "/api/student/resumes",
        data={"file": (io.BytesIO(b"not a pdf"), "fake.pdf")},
        content_type="multipart/form-data",
    )
    assert bad_pdf.status_code == 400

    # Scanned/blank PDF -> detected as ocr_required rather than fabricating text
    scanned_pdf_bytes = make_pdf_bytes("")
    scanned_up = st1.post(
        "/api/student/resumes",
        data={"file": (io.BytesIO(scanned_pdf_bytes), "scanned.pdf")},
        content_type="multipart/form-data",
    )
    assert scanned_up.status_code == 201
    res_obj = scanned_up.get_json()["resume"]
    assert res_obj["ocr_required"] is True
    assert res_obj["extraction_status"] == "ocr_required"

    qa = st1.post(f"/api/student/resumes/{res_obj['id']}/analyze")
    assert qa.status_code == 200
    assert qa.get_json()["analysis"]["quality_score"] == 0


def test_gemini_failure_isolation_in_bulk_screening(tmp_path):
    app = _build_failing_ai_app(tmp_path)
    admin = CsrfClient(app.test_client())
    admin.post(
        "/api/auth/admin/login",
        json={"password": "AdminStrongPassword!123"},
    )
    batch_id, _, _, drive_id = _setup_batch_company_jd_drive(admin)
    _, st_ok = _create_and_login_student(
        app, admin, batch_id, "1BY23CS030", "ok@bmsit.ac.in"
    )
    _, st_fail = _create_and_login_student(
        app, admin, batch_id, "1BY23CS031", "fail@bmsit.ac.in"
    )

    st_ok.post(
        "/api/student/resumes",
        data={
            "file": (
                io.BytesIO(
                    make_pdf_bytes(
                        "Experienced Python SQL Flask Backend Engineer with real campus projects"
                    )
                ),
                "ok.pdf",
            )
        },
        content_type="multipart/form-data",
    )
    st_fail.post(
        "/api/student/resumes",
        data={
            "file": (
                io.BytesIO(
                    make_pdf_bytes(
                        "TRIGGER_AI_FAILURE Experienced Python SQL Flask Backend Engineer with projects"
                    )
                ),
                "fail.pdf",
            )
        },
        content_type="multipart/form-data",
    )
    st_ok.post(f"/api/student/drives/{drive_id}/apply", json={})
    st_fail.post(f"/api/student/drives/{drive_id}/apply", json={})

    bulk = admin.post(f"/api/admin/drives/{drive_id}/ai-screen", json={"sync": True})
    assert bulk.status_code == 200
    job = bulk.get_json()["job"]
    assert job["result"]["succeeded"] == 1
    assert job["result"]["failed_count"] == 1


def _build_failing_ai_app(tmp_path):
    from app import create_app

    return create_app(
        config_overrides={
            "APP_ENV": "testing",
            "DB_BACKEND": "sqlite",
            "SQLITE_PATH": str(tmp_path / "fail_test.db"),
            "LOCAL_STORAGE_DIR": str(tmp_path / "fail_buckets"),
            "FAISS_INDEX_DIR": str(tmp_path / "fail_faiss"),
            "ADMIN_PASSWORD": "AdminStrongPassword!123",
            "FLASK_SECRET_KEY": "test-secret-key-for-placemind-testing",
        },
        llm_gateway=DeterministicTestLLMGateway(fail_on_substring="TRIGGER_AI_FAILURE"),
    )


def test_expired_session_rejected(app_instance, admin_client):
    with admin_client.raw.session_transaction() as sess:
        sess["expires_at"] = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    resp = admin_client.get("/api/admin/batches")
    assert resp.status_code == 401


def test_missing_production_env_vars_rejected():
    with pytest.raises(ConfigurationError):
        Config({"APP_ENV": "production", "FLASK_SECRET_KEY": "short"})
    with pytest.raises(ConfigurationError):
        Config(
            {
                "APP_ENV": "production",
                "FLASK_SECRET_KEY": "a_very_long_production_secret_key_value_12345",
                "DB_BACKEND": "supabase",
                "SUPABASE_URL": "",
            }
        )


def test_security_headers_present_on_web_and_api(app_instance, admin_client):
    web_resp = admin_client.get("/")
    assert web_resp.status_code == 200
    assert web_resp.headers["X-Frame-Options"] == "DENY"
    assert web_resp.headers["X-Content-Type-Options"] == "nosniff"
    assert web_resp.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert "camera=()" in web_resp.headers["Permissions-Policy"]
    assert web_resp.headers["Cross-Origin-Opener-Policy"] == "same-origin"
    assert web_resp.headers["Cross-Origin-Resource-Policy"] == "same-origin"
    assert web_resp.headers["X-Permitted-Cross-Domain-Policies"] == "none"
    assert "frame-ancestors 'none'" in web_resp.headers["Content-Security-Policy"]

    api_resp = admin_client.get("/api/admin/batches")
    assert api_resp.status_code == 200
    assert "no-store" in api_resp.headers["Cache-Control"]
    assert api_resp.headers["Pragma"] == "no-cache"

    https_resp = app_instance.test_client().get("/", base_url="https://placemind.example.com")
    assert "max-age=31536000" in https_resp.headers["Strict-Transport-Security"]


def test_csrf_blocks_missing_invalid_and_cross_origin(app_instance, admin_client):
    raw = app_instance.test_client()
    # Missing token
    r_missing = raw.post("/api/auth/admin/login", json={"password": "x"})
    assert r_missing.status_code == 403
    assert r_missing.get_json()["code"] == "csrf_failed"

    # Invalid token
    raw.get("/api/auth/csrf")
    r_bad = raw.post(
        "/api/auth/admin/login",
        json={"password": "x"},
        headers={"X-CSRF-Token": "tampered-token"},
    )
    assert r_bad.status_code == 403

    # Cross-origin request even with valid CSRF token
    r_origin = admin_client.post(
        "/api/admin/batches",
        json={
            "name": "2028-2029",
            "academic_year": "2028-2029",
            "graduation_year": 2029,
            "start_year": 2025,
            "end_year": 2029,
        },
        headers={"Origin": "https://evil.attacker.example"},
    )
    assert r_origin.status_code == 403


def test_ssrf_and_unsafe_url_validation(app_instance, admin_client):
    batch_id, _, _, drive_id = _setup_batch_company_jd_drive(admin_client)
    _, st_client = _create_and_login_student(
        app_instance, admin_client, batch_id, "1BY23CS088", "s88@bmsit.ac.in"
    )

    bad_urls = [
        "http://127.0.0.1:8080/internal",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/admin",
        "http://localhost:5000/api/admin",
        "javascript:alert(1)",
        "file:///etc/passwd",
        "https://user:pass@example.com/hook",
    ]
    for bad in bad_urls:
        r_comp = admin_client.post(
            "/api/admin/companies",
            json={"name": f"Comp-{bad[:12]}", "website": bad},
        )
        assert r_comp.status_code == 400, f"Expected 400 for company website {bad}"

        r_rnd = admin_client.post(
            f"/api/admin/drives/{drive_id}/rounds",
            json={"title": "Test Round", "assessment_link": bad},
        )
        assert r_rnd.status_code == 400, f"Expected 400 for assessment_link {bad}"

        r_prof = st_client.put(
            "/api/student/profile",
            json={"github_url": bad},
        )
        assert r_prof.status_code == 400, f"Expected 400 for student github_url {bad}"

    # Valid public HTTPS URL succeeds
    ok_comp = admin_client.post(
        "/api/admin/companies",
        json={"name": "Safe Corp", "website": "https://safecorp.example.com"},
    )
    assert ok_comp.status_code == 201

    # Host-header injection blocked in generated Google Form script
    spoofed = admin_client.get(
        "/api/admin/students/gform-script",
        headers={"Host": "evil.com/path?x=1"},
    )
    assert spoofed.status_code == 200
    assert "evil.com" not in spoofed.get_json()["script"]


def test_supabase_url_normalization():
    cfg = Config(
        {
            "APP_ENV": "testing",
            "SUPABASE_URL": ' "https://abcxyz.supabase.co/rest/v1/" ',
        }
    )
    assert cfg.SUPABASE_URL == "https://abcxyz.supabase.co"

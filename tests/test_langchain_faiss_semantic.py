"""Tests for LangChain chunking, embeddings, FAISS vector database, and semantic search."""

from __future__ import annotations

import io

from app.ai.chunking import DocumentChunker
from app.ai.vectorstore import FAISSVectorStoreManager
from tests.conftest import CsrfClient, DeterministicTestLLMGateway, make_pdf_bytes


def test_langchain_chunker_splits_with_metadata():
    chunker = DocumentChunker(chunk_size=120, chunk_overlap=25)
    long_text = (
        "Summary: Senior Python backend developer.\n\n"
        "Skills: Python, Flask, LangChain, LangGraph, PostgreSQL, FAISS.\n\n"
        "Projects: Built an AI campus placement engine using LangGraph and FAISS semantic search "
        "for BMSIT placement cell with multi-tenant PostgreSQL Row-Level Security.\n\n"
        "Internships: Software Engineering Intern building REST APIs and SQL pipelines."
    )
    docs = chunker.chunk_text(
        college_id="college-1",
        entity_type="resume",
        entity_id="res-1",
        text=long_text,
        extra_metadata={"branch": "CSE"},
    )
    assert len(docs) >= 2
    for idx, doc in enumerate(docs):
        assert doc.metadata["college_id"] == "college-1"
        assert doc.metadata["entity_type"] == "resume"
        assert doc.metadata["entity_id"] == "res-1"
        assert doc.metadata["branch"] == "CSE"
        assert doc.metadata["chunk_index"] == idx
        assert doc.metadata["total_chunks"] == len(docs)
        assert len(doc.page_content) <= 120


def test_faiss_vector_store_persistence_dedup_and_tenant_isolation(tmp_path):
    idx_dir = str(tmp_path / "faiss_unit")
    gw = DeterministicTestLLMGateway()
    mgr = FAISSVectorStoreManager(index_dir=idx_dir, gateway=gw, chunk_size=200, chunk_overlap=30)

    # Index two resumes in college A: one AI/Python/SQL, one Civil/AutoCAD
    r1 = mgr.index_document(
        college_id="college-a",
        entity_type="resume",
        entity_id="res-ai",
        text="Experienced in Python, Flask, LangChain, LangGraph, RAG, and PostgreSQL databases.",
        metadata={"branch": "CSE", "usn": "1BY23CS001"},
    )
    assert r1["indexed"] is True
    assert r1["chunks"] >= 1

    # Re-indexing identical content must skip via SHA-256 cache
    r1_dup = mgr.index_document(
        college_id="college-a",
        entity_type="resume",
        entity_id="res-ai",
        text="Experienced in Python, Flask, LangChain, LangGraph, RAG, and PostgreSQL databases.",
        metadata={"branch": "CSE", "usn": "1BY23CS001"},
    )
    assert r1_dup["indexed"] is False
    assert r1_dup["reason"] == "unchanged_cached"

    mgr.index_document(
        college_id="college-a",
        entity_type="resume",
        entity_id="res-civil",
        text="Civil structural engineering, AutoCAD drafting, concrete mix design and site surveying.",
        metadata={"branch": "CIVIL", "usn": "1BY23CV002"},
    )

    # Index a Python resume in college B to verify strict tenant isolation
    mgr.index_document(
        college_id="college-b",
        entity_type="resume",
        entity_id="res-other-college",
        text="Python LangGraph RAG specialist at another institution.",
        metadata={"branch": "CSE"},
    )

    # Reload from disk into a fresh manager instance to verify persistence
    mgr_reloaded = FAISSVectorStoreManager(index_dir=idx_dir, gateway=gw, chunk_size=200, chunk_overlap=30)
    hits = mgr_reloaded.semantic_search(
        college_id="college-a",
        entity_type="resume",
        query="Looking for Python Flask LangGraph RAG engineer with SQL experience",
        k=5,
    )
    assert len(hits) == 2
    assert hits[0]["entity_id"] == "res-ai"
    assert hits[0]["score"] > hits[1]["score"]
    assert all(h["entity_id"] != "res-other-college" for h in hits)

    # Metadata filtering
    cse_only = mgr_reloaded.semantic_search(
        college_id="college-a",
        entity_type="resume",
        query="Python SQL",
        k=5,
        metadata_filter={"branch": "CSE"},
    )
    assert len(cse_only) == 1
    assert cse_only[0]["entity_id"] == "res-ai"


def test_admin_semantic_search_api_end_to_end(app_instance, admin_client):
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

    # Create two students in different branches
    students_spec = [
        ("1BY23CS101", "ai@bmsit.ac.in", "CSE", "Built Python Flask LangChain LangGraph RAG agent with SQL database."),
        ("1BY23CV102", "civil@bmsit.ac.in", "CIVIL", "AutoCAD structural analysis and concrete testing laboratory intern."),
    ]
    for usn, email, branch, resume_txt in students_spec:
        admin_client.post(
            "/api/admin/students",
            json={
                "batch_id": batch_id,
                "usn": usn,
                "full_name": f"Student {usn}",
                "email": email,
                "dob": "2005-04-04",
                "branch": branch,
                "cgpa": 8.5,
                "active_backlogs": 0,
            },
        )
        sc = CsrfClient(app_instance.test_client())
        vr = sc.post(
            "/api/auth/student/verify-identity",
            json={"email": email, "usn": usn, "dob": "2005-04-04"},
        ).get_json()
        sc.post(
            "/api/auth/student/activate",
            json={
                "email": email,
                "activation_token": vr["activation_token"],
                "password": "StudentPassword!99",
                "consent_accepted": True,
            },
        )
        up = sc.post(
            "/api/student/resumes",
            data={"file": (io.BytesIO(make_pdf_bytes(resume_txt)), f"{usn}.pdf")},
            content_type="multipart/form-data",
        )
        assert up.status_code == 201

    stats = admin_client.get("/api/admin/ai/vector-stats").get_json()
    assert stats["resumes"]["indexed_documents"] == 2
    assert stats["resumes"]["total_vectors"] >= 2

    res = admin_client.post(
        "/api/admin/ai/semantic-search",
        json={"query": "Python LangGraph RAG SQL backend", "top_k": 5},
    )
    assert res.status_code == 200
    results = res.get_json()["results"]
    assert len(results) == 2
    assert results[0]["metadata"]["usn"] == "1BY23CS101"
    assert results[0]["score"] > results[1]["score"]

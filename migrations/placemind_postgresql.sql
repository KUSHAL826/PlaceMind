-- =============================================================================
-- PlaceMind Complete PostgreSQL / Supabase Database Setup (Single SQL File)
-- Includes:
--   1. Extensions (pgcrypto, vector/pgvector when available)
--   2. All 26 Normalized Multi-College SaaS Tables + Constraints + Indexes
--   3. Row-Level Security (RLS) Policies (safe for both Supabase & plain PostgreSQL)
--   4. Private Storage Buckets Setup (when running on Supabase Storage)
-- =============================================================================

CREATE EXTENSION IF NOT EXISTS pgcrypto;

DO $$
BEGIN
    CREATE EXTENSION IF NOT EXISTS vector;
EXCEPTION
    WHEN OTHERS THEN
        RAISE NOTICE 'pgvector extension not installed on this server; vector table will use JSONB/DOUBLE PRECISION fallback if needed.';
END $$;

-- 1. Colleges (Multi-tenant SaaS root)
CREATE TABLE IF NOT EXISTS colleges (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    domain TEXT DEFAULT '',
    settings JSONB NOT NULL DEFAULT '{}'::jsonb,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. Admin Users
CREATE TABLE IF NOT EXISTS admin_users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    college_id UUID NOT NULL REFERENCES colleges(id) ON DELETE RESTRICT,
    email TEXT NOT NULL DEFAULT 'placement-admin',
    full_name TEXT NOT NULL DEFAULT 'Placement Administrator',
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'placement_admin',
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    last_login_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (college_id, email)
);

-- 3. Batches (Strictly dynamic, admin-created; zero hardcoded defaults)
CREATE TABLE IF NOT EXISTS batches (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    college_id UUID NOT NULL REFERENCES colleges(id) ON DELETE RESTRICT,
    name TEXT NOT NULL,
    academic_year TEXT NOT NULL,
    graduation_year INTEGER NOT NULL,
    start_year INTEGER NOT NULL,
    end_year INTEGER NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
    created_by UUID REFERENCES admin_users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (college_id, name)
);
CREATE INDEX IF NOT EXISTS idx_batches_college_status ON batches(college_id, status);

-- 4. Students (Added by Placement Cell via Excel import / manual entry)
CREATE TABLE IF NOT EXISTS students (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    college_id UUID NOT NULL REFERENCES colleges(id) ON DELETE RESTRICT,
    batch_id UUID NOT NULL REFERENCES batches(id) ON DELETE RESTRICT,
    id_card_number TEXT NOT NULL,
    usn TEXT NOT NULL,
    full_name TEXT NOT NULL,
    email TEXT NOT NULL,
    dob DATE NOT NULL,
    branch TEXT NOT NULL,
    graduation_year INTEGER NOT NULL,
    semester INTEGER,
    cgpa NUMERIC(4,2) NOT NULL DEFAULT 0.00 CHECK (cgpa >= 0 AND cgpa <= 10),
    active_backlogs INTEGER NOT NULL DEFAULT 0 CHECK (active_backlogs >= 0),
    total_backlogs INTEGER NOT NULL DEFAULT 0 CHECK (total_backlogs >= 0),
    phone TEXT DEFAULT '',
    password_hash TEXT NOT NULL,
    is_activated BOOLEAN NOT NULL DEFAULT TRUE,
    activated_at TIMESTAMPTZ,
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
    skills JSONB NOT NULL DEFAULT '[]'::jsonb,
    projects JSONB NOT NULL DEFAULT '[]'::jsonb,
    certifications JSONB NOT NULL DEFAULT '[]'::jsonb,
    internships JSONB NOT NULL DEFAULT '[]'::jsonb,
    bio TEXT DEFAULT '',
    linkedin_url TEXT DEFAULT '',
    github_url TEXT DEFAULT '',
    portfolio_url TEXT DEFAULT '',
    consent_accepted_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (college_id, id_card_number),
    UNIQUE (college_id, usn),
    UNIQUE (college_id, email)
);
CREATE INDEX IF NOT EXISTS idx_students_college_batch ON students(college_id, batch_id);
CREATE INDEX IF NOT EXISTS idx_students_branch_cgpa ON students(college_id, branch, cgpa);

-- 5. Companies
CREATE TABLE IF NOT EXISTS companies (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    college_id UUID NOT NULL REFERENCES colleges(id) ON DELETE RESTRICT,
    name TEXT NOT NULL,
    website TEXT DEFAULT '',
    industry TEXT DEFAULT '',
    description TEXT DEFAULT '',
    location TEXT DEFAULT '',
    logo_path TEXT DEFAULT '',
    hr_name TEXT DEFAULT '',
    hr_email TEXT DEFAULT '',
    hr_phone TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
    created_by UUID REFERENCES admin_users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (college_id, name)
);
CREATE INDEX IF NOT EXISTS idx_companies_college_status ON companies(college_id, status);

-- 7. Job Descriptions
CREATE TABLE IF NOT EXISTS job_descriptions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    college_id UUID NOT NULL REFERENCES colleges(id) ON DELETE RESTRICT,
    company_id UUID NOT NULL REFERENCES companies(id) ON DELETE RESTRICT,
    title TEXT NOT NULL,
    role_name TEXT NOT NULL,
    description_html TEXT NOT NULL DEFAULT '',
    description_text TEXT NOT NULL DEFAULT '',
    responsibilities TEXT NOT NULL DEFAULT '',
    required_skills JSONB NOT NULL DEFAULT '[]'::jsonb,
    preferred_skills JSONB NOT NULL DEFAULT '[]'::jsonb,
    educational_qualifications TEXT DEFAULT '',
    min_cgpa NUMERIC(4,2) NOT NULL DEFAULT 0.00 CHECK (min_cgpa >= 0 AND min_cgpa <= 10),
    max_active_backlogs INTEGER NOT NULL DEFAULT 0 CHECK (max_active_backlogs >= 0),
    max_total_backlogs INTEGER CHECK (max_total_backlogs IS NULL OR max_total_backlogs >= 0),
    eligible_branches JSONB NOT NULL DEFAULT '[]'::jsonb,
    eligible_batch_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    graduation_year INTEGER,
    employment_type TEXT NOT NULL DEFAULT 'Full-time',
    opportunity_category TEXT NOT NULL DEFAULT 'Permanent job',
    package_ctc TEXT DEFAULT '',
    internship_stipend TEXT DEFAULT '',
    internship_duration TEXT DEFAULT '',
    additional_requirements TEXT DEFAULT '',
    required_documents JSONB NOT NULL DEFAULT '[]'::jsonb,
    submission_deadline TIMESTAMPTZ,
    target_candidates_count INTEGER,
    min_ats_relevance_score NUMERIC(5,2) NOT NULL DEFAULT 50.00,
    jd_pdf_path TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'published', 'unpublished', 'archived')),
    current_version INTEGER NOT NULL DEFAULT 1,
    created_by UUID REFERENCES admin_users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_jds_college_company_status ON job_descriptions(college_id, company_id, status);

-- 8. JD Version History
CREATE TABLE IF NOT EXISTS jd_versions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    college_id UUID NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
    jd_id UUID NOT NULL REFERENCES job_descriptions(id) ON DELETE CASCADE,
    version_number INTEGER NOT NULL,
    snapshot JSONB NOT NULL,
    change_summary TEXT DEFAULT '',
    changed_by UUID REFERENCES admin_users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (jd_id, version_number)
);

-- 9. Placement Drives
CREATE TABLE IF NOT EXISTS placement_drives (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    college_id UUID NOT NULL REFERENCES colleges(id) ON DELETE RESTRICT,
    company_id UUID NOT NULL REFERENCES companies(id) ON DELETE RESTRICT,
    jd_id UUID NOT NULL REFERENCES job_descriptions(id) ON DELETE RESTRICT,
    drive_name TEXT NOT NULL,
    reference_code TEXT DEFAULT '',
    min_cgpa NUMERIC(4,2) NOT NULL DEFAULT 0.00 CHECK (min_cgpa >= 0 AND min_cgpa <= 10),
    max_active_backlogs INTEGER NOT NULL DEFAULT 0 CHECK (max_active_backlogs >= 0),
    max_total_backlogs INTEGER,
    other_eligibility TEXT DEFAULT '',
    openings_count INTEGER,
    application_open_at TIMESTAMPTZ,
    application_deadline TIMESTAMPTZ,
    drive_date DATE,
    reporting_time TEXT DEFAULT '',
    venue_or_link TEXT DEFAULT '',
    instructions TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'draft' CHECK (
        status IN ('draft', 'published', 'unpublished', 'applications_closed', 'completed', 'cancelled', 'archived')
    ),
    ats_weights JSONB NOT NULL DEFAULT '{
        "technical_skills": 30,
        "project_relevance": 25,
        "internship_relevance": 15,
        "jd_contextual_match": 15,
        "certifications": 5,
        "relevant_experience": 10
    }'::jsonb,
    required_documents JSONB NOT NULL DEFAULT '[]'::jsonb,
    min_ats_relevance_score NUMERIC(5,2) NOT NULL DEFAULT 50.00,
    auto_select_on_deadline BOOLEAN NOT NULL DEFAULT TRUE,
    deadline_processed_at TIMESTAMPTZ,
    deadline_selection_report JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by UUID REFERENCES admin_users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_drives_college_status ON placement_drives(college_id, status);
CREATE INDEX IF NOT EXISTS idx_drives_jd ON placement_drives(jd_id);

-- 10. Drive <-> Batches
CREATE TABLE IF NOT EXISTS drive_batches (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    college_id UUID NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
    drive_id UUID NOT NULL REFERENCES placement_drives(id) ON DELETE CASCADE,
    batch_id UUID NOT NULL REFERENCES batches(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (drive_id, batch_id)
);
CREATE INDEX IF NOT EXISTS idx_drive_batches_batch ON drive_batches(batch_id);

-- 11. Drive <-> Branches
CREATE TABLE IF NOT EXISTS drive_branches (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    college_id UUID NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
    drive_id UUID NOT NULL REFERENCES placement_drives(id) ON DELETE CASCADE,
    branch_name TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (drive_id, branch_name)
);

-- 12. Drive Eligibility Details
CREATE TABLE IF NOT EXISTS drive_eligibility (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    college_id UUID NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
    drive_id UUID NOT NULL UNIQUE REFERENCES placement_drives(id) ON DELETE CASCADE,
    min_cgpa NUMERIC(4,2) NOT NULL DEFAULT 0.00,
    max_active_backlogs INTEGER NOT NULL DEFAULT 0,
    max_total_backlogs INTEGER,
    require_no_active_backlogs BOOLEAN NOT NULL DEFAULT FALSE,
    custom_rules JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 13. Resumes
CREATE TABLE IF NOT EXISTS resumes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    college_id UUID NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
    student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    version_number INTEGER NOT NULL DEFAULT 1,
    file_name TEXT NOT NULL,
    storage_bucket TEXT NOT NULL DEFAULT 'resumes',
    storage_path TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    file_size_bytes INTEGER NOT NULL,
    sha256_hash TEXT NOT NULL,
    extracted_text TEXT NOT NULL DEFAULT '',
    ocr_required BOOLEAN NOT NULL DEFAULT FALSE,
    extraction_status TEXT NOT NULL DEFAULT 'completed' CHECK (extraction_status IN ('pending', 'completed', 'ocr_required', 'failed')),
    is_primary BOOLEAN NOT NULL DEFAULT TRUE,
    uploaded_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_resumes_student ON resumes(student_id, uploaded_at DESC);

-- 14. AI Workflow Executions
CREATE TABLE IF NOT EXISTS ai_workflow_executions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    college_id UUID NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
    workflow_name TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id UUID NOT NULL,
    input_hash TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'completed', 'partial_failure', 'failed', 'skipped_cached')),
    attempts INTEGER NOT NULL DEFAULT 0,
    error_message TEXT DEFAULT '',
    model_name TEXT DEFAULT '',
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_ai_exec_entity ON ai_workflow_executions(college_id, workflow_name, entity_id);

-- 15. Resume Quality Analyses
CREATE TABLE IF NOT EXISTS resume_analyses (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    college_id UUID NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
    student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    resume_id UUID NOT NULL REFERENCES resumes(id) ON DELETE CASCADE,
    resume_sha256 TEXT NOT NULL,
    quality_score NUMERIC(5,2) NOT NULL DEFAULT 0,
    parsing_assessment TEXT NOT NULL DEFAULT '',
    section_checks JSONB NOT NULL DEFAULT '{}'::jsonb,
    issues_found JSONB NOT NULL DEFAULT '[]'::jsonb,
    missing_information JSONB NOT NULL DEFAULT '[]'::jsonb,
    grammar_recommendations JSONB NOT NULL DEFAULT '[]'::jsonb,
    project_suggestions JSONB NOT NULL DEFAULT '[]'::jsonb,
    actionable_feedback JSONB NOT NULL DEFAULT '[]'::jsonb,
    formatting_risks JSONB NOT NULL DEFAULT '[]'::jsonb,
    model_metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    workflow_execution_id UUID REFERENCES ai_workflow_executions(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_resume_analyses_student ON resume_analyses(student_id, created_at DESC);

-- 16. Applications
CREATE TABLE IF NOT EXISTS applications (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    college_id UUID NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
    drive_id UUID NOT NULL REFERENCES placement_drives(id) ON DELETE CASCADE,
    student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    resume_id UUID REFERENCES resumes(id) ON DELETE SET NULL,
    eligibility_snapshot JSONB NOT NULL DEFAULT '{}'::jsonb,
    is_eligible BOOLEAN NOT NULL DEFAULT TRUE,
    status TEXT NOT NULL DEFAULT 'applied' CHECK (
        status IN (
            'applied', 'under_screening', 'ai_shortlist_recommended',
            'admin_shortlisted', 'not_shortlisted', 'selected',
            'offer_received', 'offer_accepted', 'joined', 'withdrawn'
        )
    ),
    ai_recommended BOOLEAN NOT NULL DEFAULT FALSE,
    admin_override BOOLEAN NOT NULL DEFAULT FALSE,
    override_reason TEXT DEFAULT '',
    shortlisted_at TIMESTAMPTZ,
    shortlisted_by UUID REFERENCES admin_users(id) ON DELETE SET NULL,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (drive_id, student_id)
);
CREATE INDEX IF NOT EXISTS idx_applications_drive_status ON applications(drive_id, status);

-- 17. AI Assessments
CREATE TABLE IF NOT EXISTS ai_assessments (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    college_id UUID NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
    drive_id UUID NOT NULL REFERENCES placement_drives(id) ON DELETE CASCADE,
    student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    application_id UUID REFERENCES applications(id) ON DELETE SET NULL,
    resume_id UUID REFERENCES resumes(id) ON DELETE SET NULL,
    resume_sha256 TEXT NOT NULL DEFAULT '',
    jd_version INTEGER NOT NULL DEFAULT 1,
    ats_score NUMERIC(5,2) NOT NULL DEFAULT 0,
    criterion_scores JSONB NOT NULL DEFAULT '{}'::jsonb,
    weights_used JSONB NOT NULL DEFAULT '{}'::jsonb,
    matching_skills JSONB NOT NULL DEFAULT '[]'::jsonb,
    missing_skills JSONB NOT NULL DEFAULT '[]'::jsonb,
    resume_evidence JSONB NOT NULL DEFAULT '[]'::jsonb,
    strengths JSONB NOT NULL DEFAULT '[]'::jsonb,
    weaknesses JSONB NOT NULL DEFAULT '[]'::jsonb,
    recommendations JSONB NOT NULL DEFAULT '[]'::jsonb,
    career_recommendations JSONB NOT NULL DEFAULT '[]'::jsonb,
    interview_prep JSONB NOT NULL DEFAULT '{}'::jsonb,
    model_metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    workflow_execution_id UUID REFERENCES ai_workflow_executions(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (drive_id, student_id)
);
CREATE INDEX IF NOT EXISTS idx_ai_assessments_drive_score ON ai_assessments(drive_id, ats_score DESC);

-- 18. Drive Recruitment Rounds
CREATE TABLE IF NOT EXISTS drive_rounds (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    college_id UUID NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
    drive_id UUID NOT NULL REFERENCES placement_drives(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    description TEXT DEFAULT '',
    round_date DATE,
    start_time TEXT DEFAULT '',
    end_time TEXT DEFAULT '',
    venue TEXT DEFAULT '',
    instructions TEXT DEFAULT '',
    assessment_link TEXT DEFAULT '',
    document_path TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'published', 'completed', 'cancelled')),
    display_order INTEGER NOT NULL DEFAULT 1,
    schedule_history JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_drive_rounds_drive_order ON drive_rounds(drive_id, display_order);

-- 19. Drive Documents
CREATE TABLE IF NOT EXISTS drive_documents (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    college_id UUID NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
    drive_id UUID NOT NULL REFERENCES placement_drives(id) ON DELETE CASCADE,
    round_id UUID REFERENCES drive_rounds(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'general',
    file_name TEXT NOT NULL,
    storage_bucket TEXT NOT NULL DEFAULT 'drive-documents',
    storage_path TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    file_size_bytes INTEGER NOT NULL,
    uploaded_by UUID REFERENCES admin_users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 19b. Student Submitted Application Documents (Dynamic JD Fields)
CREATE TABLE IF NOT EXISTS application_documents (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    college_id UUID NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
    application_id UUID NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
    drive_id UUID NOT NULL REFERENCES placement_drives(id) ON DELETE CASCADE,
    student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    field_name TEXT NOT NULL,
    expected_type TEXT NOT NULL CHECK (expected_type IN ('pdf', 'word', 'csv', 'image')),
    file_name TEXT NOT NULL,
    storage_bucket TEXT NOT NULL DEFAULT 'application-documents',
    storage_path TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    file_size_bytes INTEGER NOT NULL,
    sha256_hash TEXT NOT NULL,
    extracted_text TEXT NOT NULL DEFAULT '',
    uploaded_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (application_id, field_name)
);
CREATE INDEX IF NOT EXISTS idx_app_docs_drive_student ON application_documents(drive_id, student_id);

-- 20. Student Placements & Offers
CREATE TABLE IF NOT EXISTS student_placements (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    college_id UUID NOT NULL REFERENCES colleges(id) ON DELETE RESTRICT,
    student_id UUID NOT NULL REFERENCES students(id) ON DELETE RESTRICT,
    drive_id UUID REFERENCES placement_drives(id) ON DELETE SET NULL,
    company_id UUID NOT NULL REFERENCES companies(id) ON DELETE RESTRICT,
    jd_id UUID REFERENCES job_descriptions(id) ON DELETE SET NULL,
    job_role TEXT NOT NULL,
    employment_type TEXT NOT NULL DEFAULT 'Full-time' CHECK (employment_type IN ('Full-time', 'Part-time', 'Internship', 'Contract')),
    opportunity_category TEXT NOT NULL DEFAULT 'Permanent job' CHECK (opportunity_category IN ('Permanent job', 'Internship', 'Internship + full-time conversion')),
    ctc_lpa NUMERIC(10,2),
    stipend_monthly NUMERIC(12,2),
    internship_duration TEXT DEFAULT '',
    selection_date DATE,
    offer_date DATE,
    joining_date DATE,
    offer_status TEXT NOT NULL DEFAULT 'selected' CHECK (
        offer_status IN ('selected', 'offer_received', 'offer_accepted', 'offer_declined', 'joined', 'withdrawn')
    ),
    remarks TEXT DEFAULT '',
    published_to_student BOOLEAN NOT NULL DEFAULT TRUE,
    created_by UUID REFERENCES admin_users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_placements_college_student ON student_placements(college_id, student_id);

-- 21. Offer History
CREATE TABLE IF NOT EXISTS offer_history (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    college_id UUID NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
    placement_id UUID NOT NULL REFERENCES student_placements(id) ON DELETE CASCADE,
    previous_status TEXT DEFAULT '',
    new_status TEXT NOT NULL,
    notes TEXT DEFAULT '',
    changed_by UUID REFERENCES admin_users(id) ON DELETE SET NULL,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 22. In-App Notifications
CREATE TABLE IF NOT EXISTS notifications (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    college_id UUID NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
    recipient_type TEXT NOT NULL CHECK (recipient_type IN ('student', 'admin')),
    recipient_id UUID NOT NULL,
    category TEXT NOT NULL,
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    link_url TEXT DEFAULT '',
    dedup_key TEXT DEFAULT '',
    is_read BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_notifications_recipient ON notifications(recipient_type, recipient_id, is_read);
CREATE UNIQUE INDEX IF NOT EXISTS idx_notifications_dedup ON notifications(college_id, recipient_id, dedup_key) WHERE dedup_key <> '';

-- 23. Announcements
CREATE TABLE IF NOT EXISTS announcements (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    college_id UUID NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    target_scope TEXT NOT NULL DEFAULT 'all' CHECK (target_scope IN ('all', 'batches', 'branches', 'drive')),
    target_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_by UUID REFERENCES admin_users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 24. Audit Logs
CREATE TABLE IF NOT EXISTS audit_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    college_id UUID NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
    actor_type TEXT NOT NULL,
    actor_id UUID,
    actor_email TEXT DEFAULT '',
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT DEFAULT '',
    details JSONB NOT NULL DEFAULT '{}'::jsonb,
    ip_address TEXT DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_audit_logs_college_time ON audit_logs(college_id, created_at DESC);

-- 25. Background Jobs
CREATE TABLE IF NOT EXISTS background_jobs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    college_id UUID NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
    job_type TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'completed', 'failed')),
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    result JSONB NOT NULL DEFAULT '{}'::jsonb,
    error_message TEXT DEFAULT '',
    idempotency_key TEXT DEFAULT '',
    attempts INTEGER NOT NULL DEFAULT 0,
    created_by UUID,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 26. Semantic Embeddings (pgvector 768 dims when pgvector is available, JSONB fallback otherwise)
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_type WHERE typname = 'vector') THEN
        CREATE TABLE IF NOT EXISTS document_embeddings (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            college_id UUID NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
            entity_type TEXT NOT NULL CHECK (entity_type IN ('resume', 'job_description')),
            entity_id UUID NOT NULL,
            content_hash TEXT NOT NULL,
            embedding vector(768) NOT NULL,
            model_name TEXT NOT NULL DEFAULT 'gemini-embedding-001',
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (entity_type, entity_id)
        );
        CREATE INDEX IF NOT EXISTS idx_embeddings_vector
            ON document_embeddings USING ivfflat (embedding vector_cosine_ops) WITH (lists = 50);
    ELSE
        CREATE TABLE IF NOT EXISTS document_embeddings (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            college_id UUID NOT NULL REFERENCES colleges(id) ON DELETE CASCADE,
            entity_type TEXT NOT NULL CHECK (entity_type IN ('resume', 'job_description')),
            entity_id UUID NOT NULL,
            content_hash TEXT NOT NULL,
            embedding JSONB NOT NULL,
            model_name TEXT NOT NULL DEFAULT 'gemini-embedding-001',
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (entity_type, entity_id)
        );
    END IF;
END $$;

-- =============================================================================
-- Row-Level Security (RLS) Policies
-- =============================================================================
DO $$
DECLARE
    tbl TEXT;
    has_anon BOOLEAN;
BEGIN
    SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') INTO has_anon;
    FOREACH tbl IN ARRAY ARRAY[
        'colleges', 'admin_users', 'batches', 'students',
        'companies', 'job_descriptions', 'jd_versions', 'placement_drives',
        'drive_batches', 'drive_branches', 'drive_eligibility', 'resumes',
        'resume_analyses', 'applications', 'ai_assessments', 'drive_rounds',
        'drive_documents', 'application_documents', 'student_placements', 'offer_history', 'notifications',
        'announcements', 'audit_logs', 'ai_workflow_executions', 'background_jobs',
        'document_embeddings'
    ]
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY;', tbl);
        IF has_anon THEN
            EXECUTE format('DROP POLICY IF EXISTS deny_anon_%I ON %I;', tbl, tbl);
            EXECUTE format(
                'CREATE POLICY deny_anon_%I ON %I FOR ALL TO anon, authenticated USING (false) WITH CHECK (false);',
                tbl, tbl
            );
        END IF;
    END LOOP;
END $$;

-- Grant backend service_role full privileges on public schema & tables
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
        GRANT USAGE ON SCHEMA public TO service_role;
        GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO service_role;
        GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public TO service_role;
        GRANT ALL PRIVILEGES ON ALL FUNCTIONS IN SCHEMA public TO service_role;
    END IF;
END $$;

-- =============================================================================
-- Supabase Private Storage Buckets (ignored on standard non-Supabase PostgreSQL)
-- =============================================================================
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.schemata WHERE schema_name = 'storage') THEN
        INSERT INTO storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
        VALUES
            (
                'resumes',
                'resumes',
                FALSE,
                10485760,
                ARRAY['application/pdf', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document']
            ),
            (
                'drive-documents',
                'drive-documents',
                FALSE,
                15728640,
                ARRAY['application/pdf', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', 'application/vnd.openxmlformats-officedocument.presentationml.presentation', 'text/plain']
            ),
            (
                'company-logos',
                'company-logos',
                FALSE,
                5242880,
                ARRAY['image/png', 'image/jpeg', 'image/webp']
            ),
            (
                'application-documents',
                'application-documents',
                FALSE,
                15728640,
                ARRAY['application/pdf', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', 'application/msword', 'text/csv', 'application/csv', 'image/png', 'image/jpeg', 'image/webp']
            )
        ON CONFLICT (id) DO UPDATE SET
            public = EXCLUDED.public,
            file_size_limit = EXCLUDED.file_size_limit,
            allowed_mime_types = EXCLUDED.allowed_mime_types;

        DROP POLICY IF EXISTS deny_public_storage_objects ON storage.objects;
        CREATE POLICY deny_public_storage_objects
            ON storage.objects
            FOR ALL
            TO anon, authenticated
            USING (FALSE)
            WITH CHECK (FALSE);
    END IF;
END $$;

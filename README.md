# PlaceMind — AI-Powered Campus Placement Management System

**PlaceMind** is an institutional campus placement management platform built for **BMS Institute of Technology & Management (BMSIT)** and architected for multi-college SaaS deployment.

## Architecture & Technology Stack
- **Frontend**: HTML5, CSS3, Vanilla JavaScript, Chart.js (responsive Admin Portal with 16 modules + Student Portal).
- **Backend**: Python 3.13, Flask Blueprints, REST APIs, Gunicorn.
- **Database & Storage**: PostgreSQL / Supabase (single normalized SQL schema in `migrations/placemind_postgresql.sql` with `college_id` tenant isolation, `pgvector`, and Row-Level Security) + Private Storage buckets (`resumes`, `drive-documents`, `company-logos`).
- **AI Stack**: Google Gemini API via LangChain (`ChatGoogleGenerativeAI`, `GoogleGenerativeAIEmbeddings`), `RecursiveCharacterTextSplitter` document chunking, `FAISS` (`faiss-cpu`) persistent tenant-isolated vector store & semantic search, modular LangGraph `StateGraph` workflows (Resume Quality, ATS Screening, Career Recommendations, Interview Preparation), Pydantic v2 structured validation, PyMuPDF (`fitz`), and `python-docx`.

## Local Setup (Virtual Environment)

```powershell
# 1. Create and activate virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install dependencies inside .venv
pip install -r requirements.txt

# 3. Configure environment variables
copy .env.example .env
# Edit .env with ADMIN_PASSWORD, SUPABASE_URL, SUPABASE_KEY, SUPABASE_SERVICE_ROLE_KEY, GEMINI_API_KEY

# 4. Run locally
python run.py
```

Open `http://127.0.0.1:5000` for the portal switcher, `/admin` for the password-protected Placement Admin Portal, and `/student` for the Student Portal.

## Running Automated Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\python.exe -m compileall -q app tests scripts run.py
.\.venv\Scripts\bandit.exe -r app scripts run.py -ll
```

## Production Deployment Guide

### 1. PostgreSQL / Supabase Setup
1. Create a PostgreSQL database or Supabase project.
2. Execute the single SQL script [`migrations/placemind_postgresql.sql`](migrations/placemind_postgresql.sql) in psql or the Supabase SQL Editor. It creates all 26 normalized tables, indexes, RLS policies, and (when running on Supabase) private storage buckets.
3. Set `SUPABASE_URL`, `SUPABASE_KEY`, and `SUPABASE_SERVICE_ROLE_KEY` in environment variables (service role key strictly backend-only).

### 2. Google Gemini API
1. Generate an API key from Google AI Studio.
2. Set `GEMINI_API_KEY`, `GEMINI_MODEL=gemini-2.5-flash`, and `GEMINI_EMBEDDING_MODEL=gemini-embedding-001`.

### 3. Render Deployment
1. Connect this GitHub repository to Render using `render.yaml`.
2. Configure environment secrets in Render (`FLASK_SECRET_KEY`, `ADMIN_PASSWORD`, `SUPABASE_URL`, `SUPABASE_KEY`, `SUPABASE_SERVICE_ROLE_KEY`, `GEMINI_API_KEY`, `APP_ENV=production`, `DB_BACKEND=supabase`).
3. Gunicorn starts with `gunicorn --bind 0.0.0.0:$PORT --workers 2 --threads 4 --timeout 120 run:app` and health checks `/api/health`.

### 4. Student Google Form & Excel Login
- Use [`scripts/create_student_gform.gs`](scripts/create_student_gform.gs) (or click **Generate Google Form** inside Admin -> Student Management) to create a Google Form whose **Batch** dropdown automatically pulls active batch names created in Batch Management.
- Export Google Form responses as `.xlsx` and upload via **Student Management -> Import Excel / CSV**.
- Students sign in on `/student` using their imported **Institutional Email**, **Date of Birth**, and **ID Card Number** (primary identifier & main password).

### 5. Admin Password CLI
To set or update the administrator password manually:
```powershell
.\.venv\Scripts\python.exe scripts\init_admin.py --password "StrongPassword!"
```

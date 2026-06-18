# Career-Ops Personal Dashboard MVP

This is a local-first phase-one MVP for a personal job-search dashboard built on top of `santifer/career-ops`.

The original development target is React + ASP.NET Core + EF Core + local database storage. The repository now includes:

- React + Vite + TypeScript frontend
- ASP.NET Core + EF Core + PostgreSQL backend scaffold in `backend-dotnet/`
- A Python local backend in `backend/` that remains useful as a fast reference implementation
- OpenAI-compatible translation adapter with manual prompt fallback
- Career-Ops CLI runner with manual prompt fallback

Both backends now use the local PostgreSQL database `MyCareerOSDB`. The Python MVP stores its tables in `public`; the ASP.NET Core backend stores its EF tables in `career_dotnet`. The ASP.NET Core backend exposes the full phase-one API surface through a `ICareerOpsService` adapter boundary for Career-Ops health checks, prompt generation, tracker/report/output sync, and material generation.

## Run

Current local MVP server:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python backend/server.py
```

Open:

```txt
http://127.0.0.1:8000
```

The backend serves `frontend/dist` when it exists. Build the React frontend with:

```bash
cd frontend
npm install
npm run build
```

For frontend-only development:

```bash
cd frontend
npm run dev
```

The local PostgreSQL database is:

```txt
MyCareerOSDB
```

Default Python DSN:

```txt
dbname=MyCareerOSDB user=happyfamily host=localhost port=5432
```

Override it with `MYCAREEROSDB_DSN`.

ASP.NET Core backend:

```bash
# The local SDK was installed with dotnet-install.sh into .dotnet/
.dotnet/dotnet run --project backend-dotnet/backend-dotnet.csproj --urls http://127.0.0.1:8144
```

Default ASP.NET Core connection string:

```txt
Host=localhost;Port=5432;Database=MyCareerOSDB;Username=happyfamily;Search Path=career_dotnet,public
```

Override it with `MYCAREEROSDB_CONNECTION`.

## Verify

Run the repeatable end-to-end smoke test:

```bash
.venv/bin/python scripts/smoke_test.py
```

The smoke test starts a temporary local server, registers a user, saves profile data, creates a resume and cover letter template, imports a job, evaluates it, generates a Career-Ops prompt, generates a cover letter draft, creates sample Career-Ops report/output files, syncs them back to the job, verifies the dashboard summary, and asserts the records exist in PostgreSQL `MyCareerOSDB`.

Run the ASP.NET Core backend smoke test:

```bash
.venv/bin/python scripts/smoke_test_dotnet.py
```

This test covers the formal phase-one backend contract: settings, Career-Ops health, profile/resume sync, resume/template CRUD, job import/edit/mark/status, local and Career-Ops fallback evaluation, prompt generation, CLI fallback, material generation and approval, batch operations, tracker sync, report/output sync, run logs, dashboard summary, and PostgreSQL `career_dotnet` table persistence.

Run the browser-level React UI test:

```bash
cd frontend
npm run test:e2e
```

The Playwright test clicks through registration, profile setup, resume/template creation, job import, local evaluation, translation fallback, prompt generation, material generation, Jobs, Batch Apply, and Dashboard.

## AI Translation

The Setup page supports an OpenAI-compatible chat completions adapter:

```txt
AI Provider: OpenAICompatible
AI API Base: https://api.openai.com/v1
AI API Key: your local key, or set OPENAI_API_KEY
AI Model: gpt-4o-mini
```

If no API key is configured, the translate action writes a manual translation prompt under:

```txt
career-ops/prompts/
```

The fallback keeps the workflow usable without pretending a real translation happened.

## Career-Ops CLI Runner

The Job Detail page has two Career-Ops paths:

- Generate Career-Ops Prompt: always writes a manual prompt.
- Run Career-Ops CLI: pipes the prompt into the configured CLI command from the Career-Ops root, then syncs tracker/reports/output.

If Career-Ops is not installed or the CLI command is not available, the runner returns to manual prompt fallback.

## Career-Ops Setup

The local Career-Ops folder defaults to:

```txt
career-ops/
```

Expected Career-Ops initialization:

```bash
cd career-ops
npm install
npx playwright install chromium
npm run doctor
```

If Career-Ops is missing, the Setup page and `/api/career-ops/health` show:

```txt
Career-Ops is not configured. Please set CareerOps:RootPath in appsettings.
```

## Implemented Phase-One Workflows

- Local auth with register/login/me.
- User profile, language preferences, target titles, target locations, core skills, career story, strengths, weaknesses, avoid roles, and search goal.
- Resume CRUD, default resume, and sync to Career-Ops `cv.md` with backup.
- Resume Import for PDF, DOCX, TXT, and Markdown, with extracted structured JSON, user review, explicit replace confirmation, and save into Resume Manager.
- Cover Letter template CRUD and default template.
- SEEK / LinkedIn search URL generation.
- Manual job URL/JD import.
- Job list ranked by match score.
- Job detail with original JD, translated JD field, summary, strengths, gaps, tags, status, materials, and prompt output.
- Local fallback JD translation placeholder.
- AI-backed JD translation when an OpenAI-compatible key is configured.
- Manual translation prompt fallback when no AI key is configured.
- Local fallback job evaluation based on profile keywords.
- Career-Ops manual prompt generation saved under `career-ops/prompts/`.
- Career-Ops CLI runner using configured command and arguments, with safe fallback.
- Career-Ops tracker sync from `career-ops/data/applications.md`.
- Career-Ops report sync from `career-ops/reports/**/*.md`, preserving raw report markdown and extracted summaries.
- Career-Ops output linking from `career-ops/output/**/*.{pdf,html,htm,md}`.
- MassApply / Priority / Skip tagging.
- Batch MassApply evaluation and cover-letter preparation.
- Priority role tailored CV notes.
- Dashboard summary and next actions.
- CareerOpsRun logging for health, sync, prompt, evaluation, and material generation operations.

## Next Resume Work

The Resumes module upgrade plan is documented in:

```txt
resume_next_phase_development_manual.md
```

The first confirmed and implemented resume template is:

```txt
Templates/Resumes/nz-ats-classic/
```

`NZ ATS Classic` is an A4, single-column, black-and-white, ATS-friendly template with no photo, icons, progress bars, complex sidebars, or complex tables. The Python backend can render saved resume data to HTML preview and export a selectable-text PDF via `POST /api/resume/generate`.

Resume Import is available at `/resume/import`. The first version extracts text from TXT/Markdown, PDF, and DOCX, parses it into structured resume JSON using the configured OpenAI-compatible AI service when available, falls back to local parsing when AI is not configured, requires user review before saving, and blocks silent overwrite of existing resume data. The saved structured data can be reviewed at `/resume/wizard`.

## Human-In-The-Loop Rules

This MVP intentionally does not:

- Log in to SEEK or LinkedIn.
- Submit applications automatically.
- Bypass captcha or anti-bot systems.
- Store third-party account passwords.
- Run large-scale scraping.
- Modify Career-Ops core source.

All application submission remains manual.

## Main Files

```txt
backend/server.py
backend-dotnet/Program.cs
backend-dotnet/backend-dotnet.csproj
frontend/package.json
frontend/vite.config.ts
frontend/src/main.tsx
frontend/src/App.tsx
frontend/styles.css
career_ops_dashboard_development_spec.html
```

## Rollback

This directory is not currently a git repository. To remove the generated MVP, delete:

```txt
backend/
backend-dotnet/
frontend/
data/
career-ops/
README.md
```

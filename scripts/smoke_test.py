#!/usr/bin/env python3
"""End-to-end smoke test for the local Career Dashboard MVP."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import psycopg
from pypdf import PdfReader


ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "backend" / "server.py"
POSTGRES_DSN = os.environ.get("MYCAREEROSDB_DSN", "dbname=MyCareerOSDB user=happyfamily host=localhost port=5432")


class Client:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = ""

    def request(self, path: str, method: str = "GET", data: dict | None = None) -> dict:
        body = json.dumps(data).encode("utf-8") if data is not None else None
        request = urllib.request.Request(f"{self.base_url}{path}", data=body, method=method)
        request.add_header("Content-Type", "application/json")
        if self.token:
            request.add_header("Authorization", f"Bearer {self.token}")
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.loads(response.read().decode("utf-8"))

    def upload_resume(self, file_name: str, content: str) -> dict:
        boundary = f"----MyCareerOS{int(time.time() * 1000)}"
        body = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{file_name}"\r\n'
            "Content-Type: text/markdown\r\n\r\n"
            f"{content}\r\n"
            f"--{boundary}--\r\n"
        ).encode("utf-8")
        request = urllib.request.Request(f"{self.base_url}/api/resume/import/upload", data=body, method="POST")
        request.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
        if self.token:
            request.add_header("Authorization", f"Bearer {self.token}")
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.loads(response.read().decode("utf-8"))

    def request_error(self, path: str, method: str = "GET", data: dict | None = None) -> tuple[int, dict]:
        try:
            self.request(path, method, data)
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))
        raise AssertionError(f"{method} {path} should have failed")


def wait_for_server(process: subprocess.Popen[str]) -> str:
    deadline = time.time() + 10
    while time.time() < deadline:
        line = process.stdout.readline() if process.stdout else ""
        if line:
            print(line.rstrip())
            match = re.search(r"http://127\.0\.0\.1:\d+", line)
            if match:
                return match.group(0)
        if process.poll() is not None:
            raise RuntimeError(f"Server exited early with code {process.returncode}")
    raise TimeoutError("Timed out waiting for server")


def assert_true(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def main() -> None:
    env = {
        **os.environ,
        "PORT": "8123",
        "PYTHONUNBUFFERED": "1",
        "MYCAREEROS_DISABLE_BACKGROUND_AI": "1",
    }
    process = subprocess.Popen(
        [sys.executable, str(SERVER)],
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        base_url = wait_for_server(process)
        client = Client(base_url)

        stamp = int(time.time())
        email = f"smoke{stamp}@example.com"
        company = f"Acme{stamp}"
        source_url = f"https://example.com/jobs/smoke-{stamp}"
        apply_url = f"https://example.com/apply/smoke-{stamp}"
        registered = client.request(
            "/api/auth/register",
            "POST",
            {"email": email, "password": "password123", "displayName": "Smoke Tester"},
        )
        client.token = registered["token"]
        me = client.request("/api/auth/me")
        assert_true(me["user"]["email"] == email, "auth/me should return the registered user")

        client.request(
            "/api/profile",
            "PUT",
            {
                "displayName": "Smoke Tester",
                "preferredLanguage": "zh-CN",
                "currentTitle": "Frontend Developer",
                "targetTitles": ["Frontend Developer", "Full Stack Developer"],
                "targetLocations": ["Auckland", "Remote"],
                "coreSkills": ["React", "TypeScript", "Python"],
                "careerStory": "Builds useful user-facing tools.",
                "jobSearchGoal": "Find a frontend role.",
            },
        )
        resume = client.request(
            "/api/resumes",
            "POST",
            {
                "name": "General Resume",
                "type": "General",
                "contentMarkdown": "\n".join(
                    [
                        "# Professional Summary",
                        "Frontend developer focused on accessible product dashboards for New Zealand teams.",
                        "",
                        "# Technical Skills",
                        "- React",
                        "- TypeScript",
                        "- Python",
                        "",
                        "# Work Experience",
                        "- Built customer-facing dashboards with React and TypeScript.",
                        "- Improved usability, accessibility, and delivery workflow.",
                        "",
                        "# Projects",
                        "- Career dashboard automation with PostgreSQL and AI-assisted workflows.",
                        "",
                        "# Education",
                        "- Bachelor of Computing",
                        "",
                        "# Certifications",
                        "- AWS Cloud Practitioner",
                    ]
                ),
                "isDefault": True,
            },
        )
        preview = client.request(
            "/api/resume/generate",
            "POST",
            {"templateKey": "nz-ats-classic", "resumeId": resume["id"], "jobId": None, "outputFormat": "html"},
        )
        assert_true("Frontend developer focused" in preview["html"], "resume HTML preview should contain summary text")
        assert_true("Technical Skills" in preview["html"], "resume HTML preview should contain ATS sections")
        exported = client.request(
            "/api/resume/generate",
            "POST",
            {"templateKey": "nz-ats-classic", "resumeId": resume["id"], "jobId": None, "outputFormat": "pdf"},
        )
        assert_true(exported["pdfUrl"].endswith(".pdf"), "resume PDF export should return a PDF URL")
        pdf_path = ROOT / "output" / "pdf" / "generated-resumes" / f"{exported['generatedResumeId']}.pdf"
        assert_true(pdf_path.exists(), "resume PDF should be written to disk")
        pdf_text = "\n".join(page.extract_text() or "" for page in PdfReader(str(pdf_path)).pages)
        assert_true("Smoke Tester" in pdf_text, "resume PDF text should be selectable")
        assert_true("React" in pdf_text and "WORK EXPERIENCE" in pdf_text, "resume PDF should include copied ATS content")

        imported_markdown = "\n".join(
            [
                "# Professional Summary",
                "Imported frontend engineer with React delivery experience.",
                "",
                "# Technical Skills",
                "- React, TypeScript, Python, PostgreSQL",
                "",
                "# Work Experience",
                "- Built imported dashboards with measurable delivery outcomes.",
                "- Improved onboarding and reporting workflow.",
                "",
                "# Projects",
                "- Resume Import workflow for MyCareerOS.",
                "",
                "# Education",
                "- Bachelor of Software Engineering",
                "",
                "# Certifications",
                "- Azure Fundamentals",
            ]
        )
        resume_import = client.upload_resume("imported-resume.md", imported_markdown)
        assert_true(resume_import["status"] == "Parsed", "resume import should parse Markdown uploads")
        assert_true("Imported frontend engineer" in resume_import["parsedJson"]["summary"], "resume import should return editable parsed JSON")
        status, error_data = client.request_error(
            f"/api/resume/import/{resume_import['importId']}/confirm",
            "POST",
            {"structuredData": resume_import["parsedJson"], "replaceExisting": False},
        )
        assert_true(status == 409 and "Existing resume data" in error_data["error"], "import confirm should protect existing resume data")
        imported = client.request(
            f"/api/resume/import/{resume_import['importId']}/confirm",
            "POST",
            {"structuredData": resume_import["parsedJson"], "replaceExisting": True},
        )
        assert_true(imported["resumeId"], "confirmed import should create a resume")
        imported_preview = client.request(
            "/api/resume/generate",
            "POST",
            {"templateKey": "nz-ats-classic", "resumeId": imported["resumeId"], "jobId": None, "outputFormat": "html"},
        )
        assert_true("Imported frontend engineer" in imported_preview["html"], "imported resume should generate HTML preview")
        imported_pdf = client.request(
            "/api/resume/generate",
            "POST",
            {"templateKey": "nz-ats-classic", "resumeId": imported["resumeId"], "jobId": None, "outputFormat": "pdf"},
        )
        imported_pdf_path = ROOT / "output" / "pdf" / "generated-resumes" / f"{imported_pdf['generatedResumeId']}.pdf"
        imported_pdf_text = "\n".join(page.extract_text() or "" for page in PdfReader(str(imported_pdf_path)).pages)
        assert_true("Imported frontend engineer" in imported_pdf_text, "imported resume PDF should remain selectable")

        cover = client.request(
            "/api/cover-letter-templates",
            "POST",
            {
                "name": "Default",
                "contentMarkdown": "Dear Hiring Team,\n\nI am interested in the {{title}} role at {{company}}.\n",
                "isDefault": True,
            },
        )
        assert_true(resume["is_default"] == 1, "resume should be default")
        assert_true(cover["is_default"] == 1, "cover template should be default")

        job = client.request(
            "/api/job-search/import-text",
            "POST",
            {
                "source": "Manual",
                "title": "Frontend Developer",
                "company": company,
                "location": "Auckland",
                "applyUrl": apply_url,
                "sourceUrl": source_url,
                "originalDescription": "We need React and TypeScript experience. Python is a bonus.",
            },
        )
        evaluated = client.request(f"/api/jobs/{job['id']}/evaluate-local", "POST", {})
        assert_true(evaluated["match_score"] > 0, "local evaluation should assign a match score")

        translated = client.request(f"/api/jobs/{job['id']}/translate", "POST", {"targetLanguage": "zh-CN"})
        assert_true(translated["mode"] in {"ai", "manualFallback"}, "translation should use AI or manual fallback")
        assert_true(translated["job"]["translation_language"] == "zh-CN", "translation language should be saved")
        if translated["mode"] == "manualFallback":
            assert_true(Path(translated["promptPath"]).exists(), "translation fallback prompt should be written")

        prompt = client.request(f"/api/jobs/{job['id']}/generate-career-ops-prompt", "POST", {})
        assert_true(Path(prompt["promptPath"]).exists(), "manual Career-Ops prompt should be written")

        cli = client.request(f"/api/jobs/{job['id']}/run-career-ops-cli", "POST", {})
        assert_true(cli["mode"] in {"cli", "manualFallback"}, "Career-Ops runner should run or provide fallback")
        if cli["mode"] == "manualFallback":
            assert_true(Path(cli["promptPath"]).exists(), "CLI fallback prompt should be written")

        material = client.request(f"/api/jobs/{job['id']}/generate-cover-career-ops", "POST", {})
        assert_true(material["status"] == "NeedsReview", "cover letter material should need review")

        reports = ROOT / "career-ops" / "reports"
        output = ROOT / "career-ops" / "output"
        reports.mkdir(parents=True, exist_ok=True)
        output.mkdir(parents=True, exist_ok=True)
        report_path = reports / f"smoke-{company.lower()}-{job['id'][:8]}.md"
        report_path.write_text(
            "\n".join(
                [
                    f"# Frontend Developer at {company}",
                    "",
                    f"Job URL: {source_url}",
                    "Score: 88",
                    "Grade: A",
                    "Recommendation: Priority",
                    "",
                    "## Summary",
                    "Strong match for React and TypeScript. Prepare a tailored CV before applying.",
                ]
            ),
            encoding="utf-8",
        )
        output_path = output / f"{company.lower()}-frontend-developer-cv.pdf"
        output_path.write_bytes(b"%PDF-1.4\n% smoke test placeholder\n")

        sync_result = client.request(f"/api/jobs/{job['id']}/sync-career-ops-result", "POST", {})
        assert_true(sync_result["reportsSynced"] >= 1, "report sync should import at least one report")
        synced_job = client.request(f"/api/jobs/{job['id']}")
        assert_true(synced_job["match_score"] == 88, "Career-Ops report score should update the job")
        assert_true(synced_job["match_grade"] == "A", "Career-Ops report grade should update the job")
        assert_true(synced_job["tag"] == "Priority", "Career-Ops recommendation should set default tag")
        assert_true(synced_job["career_ops_report_path"], "job should link the report path")
        assert_true(synced_job["latest_career_ops_report"]["content_markdown"], "raw report markdown should be preserved")

        dashboard = client.request("/api/dashboard/summary")
        assert_true(dashboard["counts"]["totalJobs"] >= 1, "dashboard should count jobs")
        assert_true(dashboard["counts"]["priorityJobs"] >= 1, "dashboard should count priority jobs")
        with psycopg.connect(POSTGRES_DSN) as pg:
            user_count = pg.execute("SELECT COUNT(*) FROM public.users WHERE email = %s", (email,)).fetchone()[0]
            job_count = pg.execute("SELECT COUNT(*) FROM public.jobs WHERE id = %s AND source_url = %s", (job["id"], source_url)).fetchone()[0]
        assert_true(user_count == 1, "PostgreSQL public.users should contain the smoke user")
        assert_true(job_count == 1, "PostgreSQL public.jobs should contain the smoke job")

        print(
            json.dumps(
                {
                    "baseUrl": base_url,
                    "database": "PostgreSQL/MyCareerOSDB",
                    "email": email,
                    "jobId": job["id"],
                    "score": synced_job["match_score"],
                    "report": synced_job["career_ops_report_path"],
                    "dashboard": dashboard["counts"],
                },
                indent=2,
            )
        )
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()


if __name__ == "__main__":
    main()

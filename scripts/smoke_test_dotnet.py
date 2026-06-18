#!/usr/bin/env python3
"""End-to-end smoke test for the ASP.NET Core backend."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import urllib.request
import urllib.error
from pathlib import Path

import psycopg


ROOT = Path(__file__).resolve().parents[1]
DOTNET = ROOT / ".dotnet" / "dotnet"
PROJECT = ROOT / "backend-dotnet" / "backend-dotnet.csproj"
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
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"{method} {path} failed with HTTP {exc.code}: {body}") from exc


def wait_for_server(process: subprocess.Popen[str]) -> str:
    deadline = time.time() + 25
    fallback = "http://127.0.0.1:8144"
    while time.time() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Server exited early with code {process.returncode}")
        try:
            urllib.request.urlopen(f"{fallback}/api/health", timeout=1).read()
            return fallback
        except Exception:
            pass
    raise TimeoutError("Timed out waiting for ASP.NET Core server")


def assert_true(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def main() -> None:
    env = {
        **os.environ,
        "ASPNETCORE_URLS": "http://127.0.0.1:8144",
        "DOTNET_ROOT": str(ROOT / ".dotnet"),
        "PATH": f"{ROOT / '.dotnet'}:{os.environ.get('PATH', '')}",
    }
    process = subprocess.Popen(
        [str(DOTNET), "run", "--project", str(PROJECT), "--no-build", "--urls", "http://127.0.0.1:8144"],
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
        email = f"dotnet{stamp}@example.com"
        company = f"DotnetAcme{stamp}"
        source_url = f"https://example.com/jobs/dotnet-{stamp}"

        registered = client.request(
            "/api/auth/register",
            "POST",
            {"email": email, "password": "password123", "displayName": "Dotnet Tester"},
        )
        client.token = registered["token"]
        me = client.request("/api/auth/me")
        assert_true(me["user"]["email"] == email, "auth/me should return the registered user")

        client.request(
            "/api/profile",
            "PUT",
            {
                "displayName": "Dotnet Tester",
                "preferredLanguage": "zh-CN",
                "currentTitle": "Frontend Developer",
                "targetTitles": ["Frontend Developer"],
                "targetLocations": ["Auckland"],
                "coreSkills": ["React", "TypeScript", "Python"],
                "careerStory": "Builds useful tools.",
                "jobSearchGoal": "Find a frontend role.",
            },
        )
        settings = client.request("/api/settings")
        assert_true("careerOpsRootPath" in settings, "settings should expose Career-Ops root path")
        client.request(
            "/api/settings",
            "PUT",
            {
                "careerOpsRootPath": str(ROOT / "career-ops"),
                "cliCommand": "claude",
                "defaultCvPath": "cv.md",
                "profilePath": "config/profile.yml",
            },
        )
        profile_sync = client.request("/api/career-ops/sync-profile", "POST", {})
        assert_true(Path(profile_sync["path"]).exists(), "profile sync should write profile.yml")
        resume = client.request(
            "/api/resumes",
            "POST",
            {"name": "General Resume", "type": "General", "contentMarkdown": "# Dotnet Tester", "isDefault": True},
        )
        resume_detail = client.request(f"/api/resumes/{resume['id']}")
        assert_true(resume_detail["name"] == "General Resume", "resume detail should return the resume")
        client.request(f"/api/resumes/{resume['id']}/set-default", "POST", {})
        client.request(f"/api/resumes/{resume['id']}/sync-to-career-ops", "POST", {})
        assert_true((ROOT / "career-ops" / "cv.md").exists(), "resume sync should write cv.md")
        edited_resume = client.request(
            f"/api/resumes/{resume['id']}",
            "PUT",
            {"name": "General Resume Edited", "type": "General", "contentMarkdown": "# Dotnet Tester\nReact", "isDefault": True},
        )
        assert_true(edited_resume["name"] == "General Resume Edited", "resume update should persist")
        temp_resume = client.request(
            "/api/resumes",
            "POST",
            {"name": "Temp Resume", "type": "Tailored", "contentMarkdown": "temp", "isDefault": False},
        )
        client.request(f"/api/resumes/{temp_resume['id']}", "DELETE")
        cover = client.request(
            "/api/cover-letter-templates",
            "POST",
            {
                "name": "Default",
                "contentMarkdown": "Dear Hiring Team,\n\nI am interested in the {{title}} role at {{company}}.",
                "isDefault": True,
            },
        )
        client.request(f"/api/cover-letter-templates/{cover['id']}/set-default", "POST", {})
        edited_cover = client.request(
            f"/api/cover-letter-templates/{cover['id']}",
            "PUT",
            {
                "name": "Default Edited",
                "contentMarkdown": "Dear Hiring Team,\n\nI am excited about {{title}} at {{company}} in {{location}}.",
                "isDefault": True,
            },
        )
        assert_true(edited_cover["name"] == "Default Edited", "cover template update should persist")
        temp_cover = client.request(
            "/api/cover-letter-templates",
            "POST",
            {"name": "Temp", "contentMarkdown": "temp", "isDefault": False},
        )
        client.request(f"/api/cover-letter-templates/{temp_cover['id']}", "DELETE")
        assert_true(resume["isDefault"] is True, "resume should be default")
        assert_true(cover["isDefault"] is True, "cover should be default")
        health = client.request("/api/career-ops/health")
        assert_true(health["configured"] is True, "Career-Ops health should see the local folder")

        job = client.request(
            "/api/job-search/import-text",
            "POST",
            {
                "source": "Manual",
                "title": "Frontend Developer",
                "company": company,
                "location": "Auckland",
                "sourceUrl": source_url,
                "applyUrl": f"https://example.com/apply/dotnet-{stamp}",
                "originalDescription": "We need React and TypeScript experience. Python is a bonus.",
            },
        )
        evaluated = client.request(f"/api/jobs/{job['id']}/evaluate-local", "POST", {})
        assert_true(evaluated["matchScore"] > 0, "local evaluation should score the job")
        marked = client.request(f"/api/jobs/{job['id']}/mark", "POST", {"tag": "MassApply"})
        assert_true(marked["tag"] == "MassApply", "job mark should update tag")
        statused = client.request(f"/api/jobs/{job['id']}/status", "POST", {"status": "Interviewing"})
        assert_true(statused["status"] == "Interviewing", "job status should update")
        edited_job = client.request(
            f"/api/jobs/{job['id']}",
            "PUT",
            {"title": "Frontend Developer", "company": company, "location": "Auckland CBD", "status": "Evaluated"},
        )
        assert_true(edited_job["location"] == "Auckland CBD", "job update should persist")
        translated = client.request(f"/api/jobs/{job['id']}/translate", "POST", {})
        assert_true(translated["mode"] == "manualFallback", "translation fallback should be available")
        career_ops_eval = client.request(f"/api/jobs/{job['id']}/evaluate-career-ops", "POST", {})
        assert_true(Path(career_ops_eval["promptPath"]).exists(), "Career-Ops evaluation should generate a prompt")
        prompt = client.request(f"/api/jobs/{job['id']}/generate-career-ops-prompt", "POST", {})
        assert_true(Path(prompt["promptPath"]).exists(), "Career-Ops prompt should be written")
        cli = client.request(f"/api/jobs/{job['id']}/run-career-ops-cli", "POST", {})
        assert_true(cli["mode"] == "manualFallback", "CLI route should safely fall back")
        material = client.request(f"/api/jobs/{job['id']}/generate-cover-career-ops", "POST", {})
        assert_true(material["status"] == "NeedsReview", "cover material should need review")
        tailored = client.request(f"/api/jobs/{job['id']}/generate-tailored-cv-career-ops", "POST", {})
        assert_true("Tailored CV Notes" in tailored["resumeDraftMarkdown"], "tailored CV notes should be generated")
        approved = client.request(f"/api/materials/{material['id']}/approve", "POST", {})
        assert_true(approved["status"] == "Approved", "material approval should persist")
        client.request(
            f"/api/materials/{tailored['id']}",
            "PUT",
            {"aiNotes": "Reviewed notes", "status": "NeedsReview"},
        )
        batch_eval = client.request("/api/jobs/batch-evaluate-career-ops", "POST", {"jobIds": [job["id"]]})
        assert_true(batch_eval["count"] >= 1, "batch evaluation should generate prompts")
        batch_cover = client.request("/api/jobs/batch-generate-cover-career-ops", "POST", {"jobIds": [job["id"]]})
        assert_true(batch_cover["count"] >= 1, "batch cover generation should create materials")

        reports = ROOT / "career-ops" / "reports"
        reports.mkdir(parents=True, exist_ok=True)
        output = ROOT / "career-ops" / "output"
        output.mkdir(parents=True, exist_ok=True)
        (output / f"{company.lower()}-frontend-developer.pdf").write_text("fake pdf placeholder", encoding="utf-8")
        report_path = reports / f"dotnet-{company.lower()}-{job['id'][:8]}.md"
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
                    "Strong match for React and TypeScript.",
                ]
            ),
            encoding="utf-8",
        )
        sync_result = client.request(f"/api/jobs/{job['id']}/sync-career-ops-result", "POST", {})
        assert_true(sync_result["reportsSynced"] >= 1, "report sync should import report")
        global_sync = client.request("/api/career-ops/sync-results", "POST", {})
        assert_true(global_sync["reportsSynced"] >= 1, "global result sync should scan reports")
        synced_job = client.request(f"/api/jobs/{job['id']}")
        assert_true(synced_job["matchScore"] == 88, "report should update score")
        assert_true(synced_job["matchGrade"] == "A", "report should update grade")
        assert_true(synced_job["tag"] == "Priority", "report should update tag")
        assert_true(synced_job["status"] == "ReadyToApply", "report sync should not downgrade ready-to-apply jobs")

        tracker = ROOT / "career-ops" / "data" / "applications.md"
        tracker.parent.mkdir(parents=True, exist_ok=True)
        tracker_company = f"TrackerCo{stamp}"
        tracker_url = f"https://example.com/jobs/tracker-{stamp}"
        tracker.write_text(
            "\n".join(
                [
                    f"## {tracker_company} - Frontend Developer",
                    f"URL: {tracker_url}",
                    "Status: Imported",
                    "Score: 76",
                    "Grade: B",
                ]
            ),
            encoding="utf-8",
        )
        tracker_sync = client.request("/api/career-ops/sync-tracker", "POST", {})
        assert_true(tracker_sync["imported"] >= 1 or tracker_sync["updated"] >= 1, "tracker sync should import or update jobs")
        tracker_import = client.request("/api/job-search/import-from-career-ops-tracker", "POST", {})
        assert_true(tracker_import["imported"] >= 0, "tracker import endpoint should return sync counts")
        runs = client.request("/api/career-ops/runs")
        assert_true(len(runs) >= 1, "runs endpoint should list Career-Ops runs")
        run_detail = client.request(f"/api/career-ops/runs/{runs[0]['id']}")
        assert_true(run_detail["id"] == runs[0]["id"], "run detail should be readable")

        throwaway = client.request(
            "/api/job-search/import-single",
            "POST",
            {
                "source": "Manual",
                "title": "Throwaway",
                "company": company,
                "sourceUrl": f"https://example.com/jobs/delete-{stamp}",
                "originalDescription": "Temporary job.",
            },
        )
        client.request(f"/api/jobs/{throwaway['id']}", "DELETE")

        dashboard = client.request("/api/dashboard/summary")
        assert_true(dashboard["counts"]["totalJobs"] >= 1, "dashboard should count jobs")
        assert_true(dashboard["counts"]["readyToApply"] >= 1, "dashboard should count ready-to-apply jobs")
        with psycopg.connect(POSTGRES_DSN) as pg:
            user_count = pg.execute('SELECT COUNT(*) FROM career_dotnet."Users" WHERE "Email" = %s', (email,)).fetchone()[0]
            job_count = pg.execute('SELECT COUNT(*) FROM career_dotnet."Jobs" WHERE "Id" = %s AND "SourceUrl" = %s', (job["id"], source_url)).fetchone()[0]
        assert_true(user_count == 1, "PostgreSQL career_dotnet.Users should contain the smoke user")
        assert_true(job_count == 1, "PostgreSQL career_dotnet.Jobs should contain the smoke job")
        print(
            json.dumps(
                {
                    "baseUrl": base_url,
                    "database": "PostgreSQL/MyCareerOSDB",
                    "email": email,
                    "jobId": job["id"],
                    "score": synced_job["matchScore"],
                    "dashboard": dashboard["counts"],
                },
                indent=2,
            )
        )
    finally:
        process.terminate()
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            process.kill()


if __name__ == "__main__":
    main()

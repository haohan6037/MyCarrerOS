#!/usr/bin/env python3
"""Career-Ops Personal Dashboard MVP backend.

This is a dependency-free implementation for local development. It keeps the
API surface close to the phase-one spec so the project can later be moved to
ASP.NET Core without changing the frontend workflow.
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import hmac
import html as html_lib
import io
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import textwrap
import threading
import traceback
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
import xml.etree.ElementTree as ET
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import psycopg
from psycopg import errors as pg_errors
from pypdf import PdfReader
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer


ROOT = Path(__file__).resolve().parents[1]
FRONTEND_ROOT = ROOT / "frontend"
FRONTEND_DIST_ROOT = FRONTEND_ROOT / "dist"
DATA_ROOT = ROOT / "data"
TEMPLATES_ROOT = ROOT / "Templates" / "Resumes"
GENERATED_RESUME_ROOT = ROOT / "output" / "pdf" / "generated-resumes"
RESUME_IMPORT_ROOT = ROOT / "data" / "resume-imports"
POSTGRES_DSN = os.environ.get(
    "MYCAREEROSDB_DSN",
    "dbname=MyCareerOSDB user=happyfamily host=localhost port=5432",
)
DEFAULT_CAREER_OPS = ROOT / "career-ops"
APP_SECRET = os.environ.get("CAREER_DASHBOARD_SECRET", "change-me-local-dev-secret")
BACKGROUND_AI_LOCK = threading.Lock()


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def new_id() -> str:
    return str(uuid.uuid4())


def json_dumps(data: Any) -> bytes:
    return json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")


def redact_dsn(dsn: str) -> str:
    return re.sub(r"(password|pwd)=\\S+", r"\\1=<redacted>", dsn, flags=re.I)


def slugify(value: str) -> str:
    text = re.sub(r"[^a-zA-Z0-9]+", "-", value.strip()).strip("-").lower()
    return text[:80] or "job"


def read_body(handler: SimpleHTTPRequestHandler) -> dict[str, Any]:
    length = int(handler.headers.get("content-length") or "0")
    if length == 0:
        return {}
    raw = handler.rfile.read(length).decode("utf-8")
    if not raw:
        return {}
    return json.loads(raw)


def hash_password(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return f"{salt}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt, digest = stored.split("$", 1)
    except ValueError:
        return False
    return hmac.compare_digest(hash_password(password, salt), f"{salt}${digest}")


def create_token(user_id: str) -> str:
    payload = {
        "uid": user_id,
        "exp": int((dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=14)).timestamp()),
    }
    payload_bytes = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    payload_part = base64.urlsafe_b64encode(payload_bytes).decode("ascii").rstrip("=")
    sig = hmac.new(APP_SECRET.encode("utf-8"), payload_part.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{payload_part}.{sig}"


def parse_token(token: str) -> str | None:
    try:
        payload_part, sig = token.split(".", 1)
        expected = hmac.new(APP_SECRET.encode("utf-8"), payload_part.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        padded = payload_part + "=" * (-len(payload_part) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
        if int(payload["exp"]) < int(dt.datetime.now(dt.timezone.utc).timestamp()):
            return None
        return str(payload["uid"])
    except Exception:
        return None


class PgRow:
    def __init__(self, columns: list[str], values: tuple[Any, ...]):
        self._columns = columns
        self._values = values
        self._data = dict(zip(columns, values, strict=False))

    def __getitem__(self, key: str | int) -> Any:
        if isinstance(key, int):
            return self._values[key]
        return self._data[key]

    def keys(self) -> list[str]:
        return self._columns


class PgCursor:
    def __init__(self, cursor: psycopg.Cursor[Any]):
        self._cursor = cursor

    def fetchone(self) -> PgRow | None:
        row = self._cursor.fetchone()
        if row is None:
            return None
        return PgRow([column.name for column in self._cursor.description or []], tuple(row))

    def fetchall(self) -> list[PgRow]:
        columns = [column.name for column in self._cursor.description or []]
        return [PgRow(columns, tuple(row)) for row in self._cursor.fetchall()]


class PgConnection:
    def __init__(self) -> None:
        self._conn = psycopg.connect(POSTGRES_DSN)

    def __enter__(self) -> "PgConnection":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if exc_type:
            self._conn.rollback()
        else:
            self._conn.commit()
        self._conn.close()

    def execute(self, sql: str, params: tuple[Any, ...] | list[Any] | None = None) -> PgCursor:
        translated = sql.replace("?", "%s")
        return PgCursor(self._conn.execute(translated, params))

    def executescript(self, script: str) -> None:
        self._conn.execute(script)

    def rollback(self) -> None:
        self._conn.rollback()

    def commit(self) -> None:
        self._conn.commit()


def db() -> PgConnection:
    return PgConnection()


def row_to_dict(row: PgRow | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {key: row[key] for key in row.keys()}


def rows_to_list(rows: list[PgRow]) -> list[dict[str, Any]]:
    return [row_to_dict(row) or {} for row in rows]


def init_db() -> None:
    with db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                display_name TEXT NOT NULL DEFAULT '',
                preferred_language TEXT NOT NULL DEFAULT 'zh-CN',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS user_profiles (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL UNIQUE,
                current_title TEXT NOT NULL DEFAULT '',
                target_titles_json TEXT NOT NULL DEFAULT '[]',
                target_locations_json TEXT NOT NULL DEFAULT '[]',
                core_skills_json TEXT NOT NULL DEFAULT '[]',
                career_story TEXT NOT NULL DEFAULT '',
                strengths TEXT NOT NULL DEFAULT '',
                weaknesses TEXT NOT NULL DEFAULT '',
                avoid_roles TEXT NOT NULL DEFAULT '',
                job_search_goal TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS settings (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                career_ops_root_path TEXT NOT NULL,
                cli_command TEXT NOT NULL DEFAULT 'claude',
                node_command TEXT NOT NULL DEFAULT 'node',
                npm_command TEXT NOT NULL DEFAULT 'npm',
                default_cv_path TEXT NOT NULL DEFAULT 'cv.md',
                profile_path TEXT NOT NULL DEFAULT 'config/profile.yml',
                tracker_path TEXT NOT NULL DEFAULT 'data/applications.md',
                reports_path TEXT NOT NULL DEFAULT 'reports',
                output_path TEXT NOT NULL DEFAULT 'output',
                ai_provider TEXT NOT NULL DEFAULT 'LocalFallback',
                ai_api_base TEXT NOT NULL DEFAULT 'https://api.openai.com/v1',
                ai_api_key TEXT NOT NULL DEFAULT '',
                ai_model TEXT NOT NULL DEFAULT 'manual',
                ai_job_match_model TEXT NOT NULL DEFAULT '',
                ai_jd_translation_model TEXT NOT NULL DEFAULT '',
                ai_job_url_model TEXT NOT NULL DEFAULT '',
                ai_resume_parser_model TEXT NOT NULL DEFAULT '',
                cli_arguments TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS resumes (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                name TEXT NOT NULL,
                type TEXT NOT NULL,
                content_markdown TEXT NOT NULL DEFAULT '',
                is_default INTEGER NOT NULL DEFAULT 0,
                synced_to_career_ops INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS cover_letter_templates (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                name TEXT NOT NULL,
                content_markdown TEXT NOT NULL DEFAULT '',
                is_default INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                source TEXT NOT NULL DEFAULT 'Manual',
                source_url TEXT NOT NULL DEFAULT '',
                apply_url TEXT NOT NULL DEFAULT '',
                title TEXT NOT NULL DEFAULT '',
                company TEXT NOT NULL DEFAULT '',
                location TEXT NOT NULL DEFAULT '',
                work_mode TEXT NOT NULL DEFAULT '',
                salary_text TEXT NOT NULL DEFAULT '',
                original_description TEXT NOT NULL DEFAULT '',
                translated_description TEXT NOT NULL DEFAULT '',
                translation_language TEXT NOT NULL DEFAULT '',
                translation_status TEXT NOT NULL DEFAULT 'NotStarted',
                translation_error TEXT NOT NULL DEFAULT '',
                translation_completed_at TEXT,
                match_score INTEGER NOT NULL DEFAULT 0,
                match_grade TEXT NOT NULL DEFAULT '',
                match_summary TEXT NOT NULL DEFAULT '',
                strengths_json TEXT NOT NULL DEFAULT '[]',
                gaps_json TEXT NOT NULL DEFAULT '[]',
                recommendation TEXT NOT NULL DEFAULT '',
                tag TEXT NOT NULL DEFAULT 'Unmarked',
                status TEXT NOT NULL DEFAULT 'Imported',
                career_ops_report_path TEXT NOT NULL DEFAULT '',
                career_ops_output_path TEXT NOT NULL DEFAULT '',
                career_ops_tracker_id TEXT NOT NULL DEFAULT '',
                found_at TEXT,
                evaluated_at TEXT,
                analysis_status TEXT NOT NULL DEFAULT 'NotStarted',
                analysis_error TEXT NOT NULL DEFAULT '',
                analysis_completed_at TEXT,
                auto_process_requested INTEGER NOT NULL DEFAULT 0,
                applied_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS materials (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                job_id TEXT NOT NULL,
                resume_id TEXT,
                resume_draft_markdown TEXT NOT NULL DEFAULT '',
                cover_letter_draft_markdown TEXT NOT NULL DEFAULT '',
                career_ops_cv_pdf_path TEXT NOT NULL DEFAULT '',
                career_ops_cover_letter_pdf_path TEXT NOT NULL DEFAULT '',
                ai_notes TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'Draft',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY(job_id) REFERENCES jobs(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS career_ops_runs (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                job_id TEXT,
                run_type TEXT NOT NULL,
                command TEXT NOT NULL DEFAULT '',
                arguments TEXT NOT NULL DEFAULT '',
                working_directory TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL,
                stdout TEXT NOT NULL DEFAULT '',
                stderr TEXT NOT NULL DEFAULT '',
                error_message TEXT NOT NULL DEFAULT '',
                started_at TEXT NOT NULL,
                completed_at TEXT,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS career_ops_reports (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                job_id TEXT,
                report_path TEXT NOT NULL,
                content_markdown TEXT NOT NULL DEFAULT '',
                summary TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(user_id, report_path),
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY(job_id) REFERENCES jobs(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS generated_resumes (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                resume_id TEXT NOT NULL,
                job_id TEXT,
                template_key TEXT NOT NULL,
                output_format TEXT NOT NULL,
                rendered_html TEXT NOT NULL DEFAULT '',
                pdf_path TEXT NOT NULL DEFAULT '',
                pdf_url TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'Generated',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY(resume_id) REFERENCES resumes(id) ON DELETE CASCADE,
                FOREIGN KEY(job_id) REFERENCES jobs(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS resume_imports (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                file_name TEXT NOT NULL,
                file_type TEXT NOT NULL,
                mime_type TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL,
                source_path TEXT NOT NULL DEFAULT '',
                extracted_text TEXT NOT NULL DEFAULT '',
                parsed_json TEXT NOT NULL DEFAULT '{}',
                error_message TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS resume_profiles (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                resume_id TEXT NOT NULL,
                import_id TEXT,
                full_name TEXT NOT NULL DEFAULT '',
                email TEXT NOT NULL DEFAULT '',
                phone TEXT NOT NULL DEFAULT '',
                location TEXT NOT NULL DEFAULT '',
                linked_in_url TEXT NOT NULL DEFAULT '',
                github_url TEXT NOT NULL DEFAULT '',
                portfolio_url TEXT NOT NULL DEFAULT '',
                professional_title TEXT NOT NULL DEFAULT '',
                summary TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY(resume_id) REFERENCES resumes(id) ON DELETE CASCADE,
                FOREIGN KEY(import_id) REFERENCES resume_imports(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS work_experiences (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                resume_id TEXT NOT NULL,
                company TEXT NOT NULL DEFAULT '',
                job_title TEXT NOT NULL DEFAULT '',
                location TEXT NOT NULL DEFAULT '',
                start_date TEXT NOT NULL DEFAULT '',
                end_date TEXT NOT NULL DEFAULT '',
                is_current INTEGER NOT NULL DEFAULT 0,
                description TEXT NOT NULL DEFAULT '',
                achievements_json TEXT NOT NULL DEFAULT '[]',
                tech_stack_json TEXT NOT NULL DEFAULT '[]',
                position INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY(resume_id) REFERENCES resumes(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS education_experiences (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                resume_id TEXT NOT NULL,
                institution TEXT NOT NULL DEFAULT '',
                degree TEXT NOT NULL DEFAULT '',
                field_of_study TEXT NOT NULL DEFAULT '',
                location TEXT NOT NULL DEFAULT '',
                start_date TEXT NOT NULL DEFAULT '',
                end_date TEXT NOT NULL DEFAULT '',
                description TEXT NOT NULL DEFAULT '',
                position INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY(resume_id) REFERENCES resumes(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS skill_groups (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                resume_id TEXT NOT NULL,
                name TEXT NOT NULL DEFAULT '',
                skills_json TEXT NOT NULL DEFAULT '[]',
                position INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY(resume_id) REFERENCES resumes(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS project_experiences (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                resume_id TEXT NOT NULL,
                name TEXT NOT NULL DEFAULT '',
                role TEXT NOT NULL DEFAULT '',
                description TEXT NOT NULL DEFAULT '',
                achievements_json TEXT NOT NULL DEFAULT '[]',
                tech_stack_json TEXT NOT NULL DEFAULT '[]',
                url TEXT NOT NULL DEFAULT '',
                position INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY(resume_id) REFERENCES resumes(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS certifications (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                resume_id TEXT NOT NULL,
                name TEXT NOT NULL DEFAULT '',
                issuer TEXT NOT NULL DEFAULT '',
                issue_date TEXT NOT NULL DEFAULT '',
                expiry_date TEXT NOT NULL DEFAULT '',
                credential_url TEXT NOT NULL DEFAULT '',
                position INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY(resume_id) REFERENCES resumes(id) ON DELETE CASCADE
            );
            """
        )
        conn.execute(
            """
            INSERT INTO settings (
                id, career_ops_root_path, updated_at
            ) VALUES (1, ?, ?)
            ON CONFLICT (id) DO NOTHING
            """,
            (str(DEFAULT_CAREER_OPS), utc_now()),
        )
        ensure_column(conn, "settings", "ai_api_base", "TEXT NOT NULL DEFAULT 'https://api.openai.com/v1'")
        ensure_column(conn, "settings", "ai_api_key", "TEXT NOT NULL DEFAULT ''")
        ensure_column(conn, "settings", "ai_job_match_model", "TEXT NOT NULL DEFAULT ''")
        ensure_column(conn, "settings", "ai_jd_translation_model", "TEXT NOT NULL DEFAULT ''")
        ensure_column(conn, "settings", "ai_job_url_model", "TEXT NOT NULL DEFAULT ''")
        ensure_column(conn, "settings", "ai_resume_parser_model", "TEXT NOT NULL DEFAULT ''")
        ensure_column(conn, "settings", "cli_arguments", "TEXT NOT NULL DEFAULT ''")
        ensure_column(conn, "jobs", "translation_status", "TEXT NOT NULL DEFAULT 'Pending'")
        ensure_column(conn, "jobs", "translation_error", "TEXT NOT NULL DEFAULT ''")
        ensure_column(conn, "jobs", "translation_completed_at", "TEXT")
        ensure_column(conn, "jobs", "analysis_status", "TEXT NOT NULL DEFAULT 'Pending'")
        ensure_column(conn, "jobs", "analysis_error", "TEXT NOT NULL DEFAULT ''")
        ensure_column(conn, "jobs", "analysis_completed_at", "TEXT")
        ensure_column(conn, "jobs", "auto_process_requested", "INTEGER NOT NULL DEFAULT 0")
        conn.execute(
            "UPDATE jobs SET translation_status = 'Completed', translation_completed_at = COALESCE(translation_completed_at, updated_at) WHERE translation_status = 'Pending' AND translated_description <> '' AND translated_description NOT LIKE '[Manual translation required:%'"
        )
        conn.execute(
            "UPDATE jobs SET translation_status = 'Failed' WHERE translation_status = 'Pending' AND translated_description LIKE '[Manual translation required:%'"
        )
        conn.execute(
            "UPDATE jobs SET analysis_status = 'Completed', analysis_completed_at = COALESCE(analysis_completed_at, evaluated_at, updated_at) WHERE analysis_status = 'Pending' AND (match_summary <> '' OR evaluated_at IS NOT NULL)"
        )
        conn.execute("UPDATE jobs SET translation_status = 'NotStarted' WHERE translation_status = 'Pending' AND auto_process_requested = 0")
        conn.execute("UPDATE jobs SET analysis_status = 'NotStarted' WHERE analysis_status = 'Pending' AND auto_process_requested = 0")
        conn.execute("UPDATE jobs SET translation_status = 'Pending' WHERE translation_status = 'Processing' AND auto_process_requested = 1")
        conn.execute("UPDATE jobs SET analysis_status = 'Pending' WHERE analysis_status = 'Processing' AND auto_process_requested = 1")


def ensure_column(conn: PgConnection, table: str, column: str, definition: str) -> None:
    existing = {
        row["column_name"]
        for row in conn.execute(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = ?
            """,
            (table,),
        ).fetchall()
    }
    if column not in existing:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def get_settings(conn: PgConnection) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM settings WHERE id = 1").fetchone()
    return row_to_dict(row) or {}


AI_FEATURE_MODEL_FIELDS = {
    "job_match": "ai_job_match_model",
    "jd_translation": "ai_jd_translation_model",
    "job_url_analysis": "ai_job_url_model",
    "resume_parser": "ai_resume_parser_model",
}


def resolve_ai_settings(settings: dict[str, Any], feature: str) -> dict[str, Any]:
    resolved = dict(settings)
    override_field = AI_FEATURE_MODEL_FIELDS.get(feature, "")
    override_model = clean_string(settings.get(override_field)) if override_field else ""
    resolved["ai_model"] = override_model or clean_string(settings.get("ai_model"))
    resolved["ai_feature"] = feature
    resolved["ai_model_source"] = override_field if override_model else "ai_model"
    return resolved


def get_feature_ai_settings(conn: PgConnection, feature: str) -> dict[str, Any]:
    return resolve_ai_settings(get_settings(conn), feature)


def settings_paths(conn: PgConnection) -> dict[str, Path]:
    settings = get_settings(conn)
    root = Path(settings["career_ops_root_path"]).expanduser()
    if not root.is_absolute():
        root = (ROOT / root).resolve()
    return {
        "root": root,
        "cv": root / settings["default_cv_path"],
        "profile": root / settings["profile_path"],
        "tracker": root / settings["tracker_path"],
        "reports": root / settings["reports_path"],
        "output": root / settings["output_path"],
        "prompts": root / "prompts",
    }


def require_user(handler: "Handler") -> str | None:
    auth = handler.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        user_id = parse_token(auth[7:].strip())
        if user_id:
            return user_id
    handler.send_json({"error": "Authentication required"}, 401)
    return None


def create_run(
    conn: PgConnection,
    user_id: str,
    run_type: str,
    status: str,
    job_id: str | None = None,
    command: str = "",
    arguments: str = "",
    working_directory: str = "",
    stdout: str = "",
    stderr: str = "",
    error_message: str = "",
) -> dict[str, Any]:
    run_id = new_id()
    now = utc_now()
    completed = now if status in {"Succeeded", "Failed"} else None
    conn.execute(
        """
        INSERT INTO career_ops_runs (
            id, user_id, job_id, run_type, command, arguments, working_directory,
            status, stdout, stderr, error_message, started_at, completed_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            run_id,
            user_id,
            job_id,
            run_type,
            command,
            arguments,
            working_directory,
            status,
            stdout,
            stderr,
            error_message,
            now,
            completed,
        ),
    )
    return row_to_dict(conn.execute("SELECT * FROM career_ops_runs WHERE id = ?", (run_id,)).fetchone()) or {}


def build_profile_yaml(profile: dict[str, Any], user: dict[str, Any]) -> str:
    def load_list(raw: str) -> list[str]:
        try:
            value = json.loads(raw or "[]")
            return value if isinstance(value, list) else []
        except json.JSONDecodeError:
            return []

    lines = [
        f"name: {user.get('display_name') or user.get('email')}",
        f"email: {user.get('email')}",
        f"preferred_language: {user.get('preferred_language', 'zh-CN')}",
        f"current_title: {profile.get('current_title', '')}",
        "target_titles:",
    ]
    lines.extend([f"  - {item}" for item in load_list(profile.get("target_titles_json", "[]"))])
    lines.append("target_locations:")
    lines.extend([f"  - {item}" for item in load_list(profile.get("target_locations_json", "[]"))])
    lines.append("core_skills:")
    lines.extend([f"  - {item}" for item in load_list(profile.get("core_skills_json", "[]"))])
    lines.extend(
        [
            "career_story: |",
            textwrap.indent(profile.get("career_story", ""), "  ") or "  ",
            "strengths: |",
            textwrap.indent(profile.get("strengths", ""), "  ") or "  ",
            "weaknesses: |",
            textwrap.indent(profile.get("weaknesses", ""), "  ") or "  ",
            "avoid_roles: |",
            textwrap.indent(profile.get("avoid_roles", ""), "  ") or "  ",
            "job_search_goal: |",
            textwrap.indent(profile.get("job_search_goal", ""), "  ") or "  ",
        ]
    )
    return "\n".join(lines) + "\n"


def backup_existing(path: Path) -> Path | None:
    if not path.exists():
        return None
    backup_root = ROOT / ".codex-backups" / dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_root.mkdir(parents=True, exist_ok=True)
    backup_path = backup_root / path.name
    shutil.copy2(path, backup_path)
    return backup_path


def generate_search_url(source: str, keywords: str, location: str) -> str:
    query = urllib.parse.quote_plus(keywords.strip())
    place = urllib.parse.quote_plus(location.strip())
    if source.lower() == "seek":
        parts = ["https://www.seek.co.nz"]
        if query:
            parts.append(f"/{query}-jobs")
        if place:
            parts.append(f"?where={place}")
        return "".join(parts)
    if source.lower() == "linkedin":
        params = urllib.parse.urlencode({"keywords": keywords, "location": location})
        return f"https://www.linkedin.com/jobs/search/?{params}"
    return ""


def local_evaluate(conn: PgConnection, user_id: str, job_id: str) -> dict[str, Any]:
    job = row_to_dict(conn.execute("SELECT * FROM jobs WHERE id = ? AND user_id = ?", (job_id, user_id)).fetchone())
    profile = row_to_dict(conn.execute("SELECT * FROM user_profiles WHERE user_id = ?", (user_id,)).fetchone()) or {}
    if not job:
        raise ValueError("Job not found")
    conn.execute(
        "UPDATE jobs SET analysis_status = 'Processing', analysis_error = '', updated_at = ? WHERE id = ? AND user_id = ?",
        (utc_now(), job_id, user_id),
    )
    conn.commit()

    resume = row_to_dict(
        conn.execute(
            "SELECT name, type, content_markdown FROM resumes WHERE user_id = ? ORDER BY is_default DESC, updated_at DESC LIMIT 1",
            (user_id,),
        ).fetchone()
    ) or {}
    ai_settings = get_feature_ai_settings(conn, "job_match")
    ai_error = ""
    if clean_string(ai_settings.get("ai_model")).lower() not in {"", "manual"}:
        system_prompt = """You are a precise resume-to-job matching evaluator. Compare only evidence in the supplied profile, resume, and job description. Return one strict JSON object. Do not invent experience or qualifications."""
        user_prompt = f"""Evaluate this candidate's fit for the job.

Return exactly these JSON fields:
- score: integer from 0 to 100
- summary: concise evidence-based assessment
- strengths: array of specific matched qualifications
- gaps: array of missing or weakly supported requirements
- recommendation: one of Priority, MassApply, Skip

Scoring guidance:
- 85-100: unusually strong evidence across core requirements
- 70-84: good fit with manageable gaps
- 55-69: partial fit suitable for broad application
- below 55: major gaps or poor alignment

USER PROFILE:
{json.dumps(profile, ensure_ascii=False)[:12000]}

DEFAULT RESUME:
{json.dumps(resume, ensure_ascii=False)[:24000]}

JOB:
{json.dumps({"title": job.get("title"), "company": job.get("company"), "location": job.get("location"), "description": job.get("original_description")}, ensure_ascii=False)[:24000]}
"""
        try:
            parsed = parse_strict_json_object(
                call_openai_compatible(
                    ai_settings,
                    system_prompt,
                    user_prompt,
                    structured_json=True,
                    disable_thinking=True,
                )
            )
            score = max(0, min(100, int(round(float(parsed.get("score", 0))))))
            grade = "A" if score >= 85 else "B" if score >= 72 else "C" if score >= 58 else "D" if score >= 40 else "F"
            recommendation = clean_string(parsed.get("recommendation"))
            if recommendation not in {"Priority", "MassApply", "Skip"}:
                recommendation = "Priority" if score >= 78 else "MassApply" if score >= 55 else "Skip"
            strengths = clean_list(parsed.get("strengths"))[:12]
            gaps = clean_list(parsed.get("gaps"))[:12]
            summary = clean_text_block(parsed.get("summary")) or f"AI match score {score}/100 ({grade})."
            now = utc_now()
            conn.execute(
                """
                UPDATE jobs
                SET match_score = ?, match_grade = ?, match_summary = ?, strengths_json = ?,
                    gaps_json = ?, recommendation = ?, tag = ?, status = 'Evaluated',
                    evaluated_at = ?, analysis_status = 'Completed', analysis_error = '',
                    analysis_completed_at = ?, updated_at = ?
                WHERE id = ? AND user_id = ?
                """,
                (
                    score, grade, summary, json.dumps(strengths, ensure_ascii=False),
                    json.dumps(gaps, ensure_ascii=False), recommendation, recommendation,
                    now, now, now, job_id, user_id,
                ),
            )
            evaluated = row_to_dict(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()) or {}
            evaluated["evaluation_mode"] = "ai"
            evaluated["evaluation_model"] = ai_settings.get("ai_model") or ""
            return evaluated
        except Exception as exc:
            ai_error = str(exc)

    description = " ".join([job["title"], job["original_description"], job["company"]]).lower()
    skills = []
    titles = []
    try:
        skills = [str(x).lower() for x in json.loads(profile.get("core_skills_json") or "[]")]
        titles = [str(x).lower() for x in json.loads(profile.get("target_titles_json") or "[]")]
    except json.JSONDecodeError:
        pass

    matched_skills = [skill for skill in skills if skill and skill in description]
    matched_titles = [title for title in titles if title and title in description]
    base = 35
    score = min(98, base + len(matched_skills) * 8 + len(matched_titles) * 12)
    if len(job["original_description"]) > 800:
        score = min(98, score + 8)
    if not job["original_description"].strip():
        score = 10

    grade = "A" if score >= 85 else "B" if score >= 72 else "C" if score >= 58 else "D" if score >= 40 else "F"
    recommendation = "Priority" if score >= 78 else "MassApply" if score >= 55 else "Skip"
    gaps = []
    if not matched_skills and skills:
        gaps.append("JD does not clearly mention your configured core skills.")
    if score < 60:
        gaps.append("Local fallback evaluation found weak overlap. Use Career-Ops for deeper assessment.")
    strengths = [f"Matched skill: {skill}" for skill in matched_skills[:8]]
    if matched_titles:
        strengths.extend([f"Matched target title: {title}" for title in matched_titles[:4]])

    summary = (
        f"Local fallback score {score}/100 ({grade}). "
        f"Recommendation: {recommendation}. "
        "This is a lightweight pre-screen used because AI matching was unavailable."
    )
    now = utc_now()
    conn.execute(
        """
        UPDATE jobs
        SET match_score = ?, match_grade = ?, match_summary = ?, strengths_json = ?,
            gaps_json = ?, recommendation = ?, tag = ?, status = 'Evaluated',
            evaluated_at = ?, analysis_status = 'Completed', analysis_error = ?,
            analysis_completed_at = ?, updated_at = ?
        WHERE id = ? AND user_id = ?
        """,
        (
            score,
            grade,
            summary,
            json.dumps(strengths, ensure_ascii=False),
            json.dumps(gaps, ensure_ascii=False),
            recommendation,
            recommendation,
            now,
            ai_error or "AI matching model is unavailable; rule fallback was used.",
            now,
            now,
            job_id,
            user_id,
        ),
    )
    evaluated = row_to_dict(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()) or {}
    evaluated["evaluation_mode"] = "ruleFallback"
    evaluated["evaluation_model"] = ai_settings.get("ai_model") or ""
    evaluated["evaluation_warning"] = ai_error or "AI matching model is not configured"
    return evaluated


def generate_career_ops_prompt(conn: PgConnection, user_id: str, job_id: str) -> dict[str, Any]:
    job = row_to_dict(conn.execute("SELECT * FROM jobs WHERE id = ? AND user_id = ?", (job_id, user_id)).fetchone())
    profile = row_to_dict(conn.execute("SELECT * FROM user_profiles WHERE user_id = ?", (user_id,)).fetchone()) or {}
    user = row_to_dict(conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()) or {}
    if not job:
        raise ValueError("Job not found")

    profile_text = json.dumps(
        {
            "displayName": user.get("display_name"),
            "preferredLanguage": user.get("preferred_language"),
            "currentTitle": profile.get("current_title"),
            "targetTitles": profile.get("target_titles_json"),
            "targetLocations": profile.get("target_locations_json"),
            "coreSkills": profile.get("core_skills_json"),
            "careerStory": profile.get("career_story"),
            "jobSearchGoal": profile.get("job_search_goal"),
        },
        ensure_ascii=False,
        indent=2,
    )
    prompt = f"""You are working inside the career-ops project.

Please evaluate the following job for my profile and CV.

Use the existing Career-Ops evaluation workflow.
Generate:
1. structured evaluation
2. fit score / grade
3. recommendation
4. tailored CV suggestions
5. cover letter draft if appropriate
6. tracker entry
7. report file

Important:
- Do not submit any application.
- I will review everything manually.
- If the role is weak, recommend skip.
- If the role is acceptable but not special, mark it as MassApply.
- If the role is highly aligned, mark it as Priority.

Job URL:
{job.get("source_url") or job.get("apply_url")}

Job Description:
{job.get("original_description")}

My target:
{profile_text}

Output should be saved into Career-Ops reports/output/tracker according to the project conventions.
"""
    paths = settings_paths(conn)
    paths["prompts"].mkdir(parents=True, exist_ok=True)
    file_name = f"evaluate-{slugify(job.get('company', 'company'))}-{slugify(job.get('title', 'job'))}-{job_id[:8]}.md"
    prompt_path = paths["prompts"] / file_name
    prompt_path.write_text(prompt, encoding="utf-8")
    create_run(
        conn,
        user_id,
        "GeneratePrompt",
        "Succeeded",
        job_id=job_id,
        command="manual",
        arguments=str(prompt_path),
        working_directory=str(paths["root"]),
        stdout=f"Prompt generated at {prompt_path}",
    )
    return {"prompt": prompt, "promptPath": str(prompt_path)}


def write_manual_prompt(conn: PgConnection, prefix: str, job_id: str, prompt: str) -> Path:
    paths = settings_paths(conn)
    paths["prompts"].mkdir(parents=True, exist_ok=True)
    prompt_path = paths["prompts"] / f"{prefix}-{job_id[:8]}.md"
    prompt_path.write_text(prompt, encoding="utf-8")
    return prompt_path


def call_openai_compatible(
    settings: dict[str, Any],
    system_prompt: str,
    user_prompt: str,
    *,
    structured_json: bool = False,
    disable_thinking: bool = False,
) -> str:
    api_key = (settings.get("ai_api_key") or os.environ.get("OPENAI_API_KEY") or "").strip()
    api_base = (settings.get("ai_api_base") or "https://api.openai.com/v1").rstrip("/")
    model = settings.get("ai_model") or "gpt-4o-mini"
    is_local = urllib.parse.urlparse(api_base).hostname in {"127.0.0.1", "localhost", "::1"}
    if not api_key and not is_local:
        raise RuntimeError("AI API key is not configured")
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.2,
    }
    if structured_json:
        payload["response_format"] = {"type": "json_object"}
    if disable_thinking and (settings.get("ai_provider") or "").strip().lower() == "omlx":
        payload["chat_template_kwargs"] = {"enable_thinking": False}
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    request = urllib.request.Request(
        f"{api_base}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers=headers,
    )
    with urllib.request.urlopen(request) as response:
        data = json.loads(response.read().decode("utf-8"))
    try:
        return data["choices"][0]["message"]["content"].strip()
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError(f"Unexpected AI response shape: {data}") from exc


JOB_PAGE_MAX_BYTES = 2_000_000
JOB_AI_CONTEXT_CHARS = 24_000


class JobPageParser(HTMLParser):
    ignored_tags = {"script", "style", "noscript", "svg", "canvas", "nav", "header", "footer", "aside", "form"}
    block_tags = {"address", "article", "blockquote", "br", "div", "h1", "h2", "h3", "h4", "h5", "li", "main", "p", "section", "table", "td", "th", "tr"}
    void_tags = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.text_parts: list[str] = []
        self.main_parts: list[str] = []
        self.title_parts: list[str] = []
        self.json_ld_blocks: list[str] = []
        self.meta: dict[str, str] = {}
        self.canonical_url = ""
        self.ignore_depth = 0
        self.main_depth = 0
        self.in_title = False
        self.in_json_ld = False
        self.json_ld_parts: list[str] = []

    def _append_break(self) -> None:
        self.text_parts.append("\n")
        if self.main_depth:
            self.main_parts.append("\n")

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        attributes = {str(key).lower(): str(value or "") for key, value in attrs}
        if self.ignore_depth:
            if tag not in self.void_tags:
                self.ignore_depth += 1
            return
        if tag == "script" and "ld+json" in attributes.get("type", "").lower():
            self.in_json_ld = True
            self.json_ld_parts = []
            return
        if tag in self.ignored_tags:
            if tag not in self.void_tags:
                self.ignore_depth = 1
            return
        if tag in {"main", "article"}:
            self.main_depth += 1
        if tag == "title":
            self.in_title = True
        if tag == "meta":
            key = (attributes.get("property") or attributes.get("name") or "").lower()
            value = attributes.get("content", "").strip()
            if key and value:
                self.meta[key] = value
        if tag == "link" and "canonical" in attributes.get("rel", "").lower():
            self.canonical_url = attributes.get("href", "").strip()
        if tag in self.block_tags:
            self._append_break()

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if self.ignore_depth:
            self.ignore_depth -= 1
            return
        if tag == "script" and self.in_json_ld:
            self.in_json_ld = False
            block = "".join(self.json_ld_parts).strip()
            if block:
                self.json_ld_blocks.append(block)
            self.json_ld_parts = []
            return
        if tag == "title":
            self.in_title = False
        if tag in self.block_tags:
            self._append_break()
        if tag in {"main", "article"} and self.main_depth:
            self.main_depth -= 1

    def handle_data(self, data: str) -> None:
        if self.in_json_ld:
            self.json_ld_parts.append(data)
            return
        if self.ignore_depth:
            return
        value = data.strip()
        if not value:
            return
        self.text_parts.append(value)
        if self.main_depth:
            self.main_parts.append(value)
        if self.in_title:
            self.title_parts.append(value)


def validate_job_page_url(value: str) -> str:
    value = clean_string(value)
    if not value:
        raise ValueError("Job URL is required")
    if "://" not in value:
        value = f"https://{value}"
    parsed = urllib.parse.urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Job URL must use http or https")
    if parsed.username or parsed.password:
        raise ValueError("Job URL must not contain credentials")
    if os.environ.get("MYCAREEROS_ALLOW_PRIVATE_JOB_FETCH") == "1":
        return value
    try:
        addresses = {item[4][0] for item in socket.getaddrinfo(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)}
    except socket.gaierror as exc:
        raise ValueError(f"Could not resolve job site: {parsed.hostname}") from exc
    if not addresses:
        raise ValueError("Job site did not resolve to an address")
    for address in addresses:
        ip = ipaddress.ip_address(address)
        if not ip.is_global:
            raise ValueError("Private, local, and reserved network addresses are not allowed")
    return value


def resolve_job_fetch_url(value: str) -> str:
    safe_url = validate_job_page_url(value)
    parsed = urllib.parse.urlparse(safe_url)
    host = (parsed.hostname or "").lower()
    query = urllib.parse.parse_qs(parsed.query)
    selected_job_id = clean_string((query.get("jobId") or [""])[0])
    if (host == "seek.com" or host.endswith(".seek.com")) and re.fullmatch(r"\d+", selected_job_id):
        detail_query = urllib.parse.urlencode({"type": query["type"][0]}) if query.get("type") else ""
        return urllib.parse.urlunparse((parsed.scheme, parsed.netloc, f"/job/{selected_job_id}", "", detail_query, ""))
    return urllib.parse.urlunparse((parsed.scheme, parsed.netloc, parsed.path, parsed.params, parsed.query, ""))


class SafeJobRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: urllib.request.Request, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> urllib.request.Request | None:
        validate_job_page_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_job_page(url: str) -> tuple[str, str, str]:
    safe_url = resolve_job_fetch_url(url)
    request = urllib.request.Request(
        safe_url,
        headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/124 Safari/537.36 MyCareerOS/1.0",
            "Accept": "text/html,application/xhtml+xml,text/plain;q=0.8",
            "Accept-Language": "en-NZ,en;q=0.9",
        },
    )
    try:
        with urllib.request.build_opener(SafeJobRedirectHandler()).open(request, timeout=30) as response:
            final_url = validate_job_page_url(response.geturl())
            content_type = (response.headers.get_content_type() or "").lower()
            if content_type not in {"text/html", "application/xhtml+xml", "text/plain"}:
                raise ValueError(f"Job URL returned unsupported content type: {content_type}")
            raw = response.read(JOB_PAGE_MAX_BYTES + 1)
            if len(raw) > JOB_PAGE_MAX_BYTES:
                raise ValueError("Job page is larger than the 2 MB safety limit")
            charset = response.headers.get_content_charset() or "utf-8"
            return raw.decode(charset, errors="replace"), final_url, content_type
    except urllib.error.HTTPError as exc:
        raise ValueError(f"Job site returned HTTP {exc.code}. The site may block automated access.") from exc
    except urllib.error.URLError as exc:
        raise ValueError(f"Could not fetch job page: {exc.reason}") from exc


def find_job_posting(value: Any) -> dict[str, Any] | None:
    if isinstance(value, list):
        for item in value:
            found = find_job_posting(item)
            if found:
                return found
    if isinstance(value, dict):
        item_type = value.get("@type")
        types = item_type if isinstance(item_type, list) else [item_type]
        if any(str(name).lower() == "jobposting" for name in types):
            return value
        for key in ("@graph", "mainEntity", "itemListElement"):
            found = find_job_posting(value.get(key))
            if found:
                return found
    return None


def clean_job_page_lines(parts: list[str]) -> str:
    noise = re.compile(
        r"^(accept|reject|manage) (all )?(cookies?|preferences)|^(sign in|log in|register|menu|share|save job|apply now)$|privacy policy|terms of (use|service)|cookie policy|all rights reserved",
        re.I,
    )
    lines: list[str] = []
    seen: set[str] = set()
    for raw_line in " ".join(parts).splitlines():
        line = re.sub(r"\s+", " ", html_lib.unescape(raw_line)).strip(" \t-|•")
        fingerprint = line.lower()
        if len(line) < 2 or len(line) > 2_000 or noise.search(line) or fingerprint in seen:
            continue
        seen.add(fingerprint)
        lines.append(line)
    return "\n".join(lines).strip()


def json_ld_text(value: Any) -> str:
    if isinstance(value, str):
        parser = JobPageParser()
        parser.feed(value)
        return clean_job_page_lines(parser.text_parts)
    return clean_string(value)


def dynamic_dict_value(data: Any, prefix: str) -> Any:
    if not isinstance(data, dict):
        return None
    for key, value in data.items():
        if key == prefix or key.startswith(f"{prefix}("):
            return value
    return None


def find_seek_job_details(value: Any) -> dict[str, Any] | None:
    if isinstance(value, dict):
        if value.get("__typename") == "JobDetails" and isinstance(value.get("job"), dict):
            return value
        for item in value.values():
            found = find_seek_job_details(item)
            if found:
                return found
    elif isinstance(value, list):
        for item in value:
            found = find_seek_job_details(item)
            if found:
                return found
    return None


def extract_seek_embedded_job(html_text: str) -> dict[str, Any]:
    marker = re.search(r"window\.SEEK_APOLLO_DATA\s*=\s*", html_text)
    if not marker:
        return {}
    try:
        state, _ = json.JSONDecoder().raw_decode(html_text, marker.end())
    except (json.JSONDecodeError, TypeError):
        return {}
    details = find_seek_job_details(state)
    if not details:
        return {}
    job = details["job"]
    description = json_ld_text(dynamic_dict_value(job, "content2") or job.get("abstract"))
    location = dynamic_dict_value(job.get("location"), "label")
    work_types = dynamic_dict_value(job.get("workTypes"), "label")
    arrangements = dynamic_dict_value(details, "workArrangements")
    arrangement_items = arrangements.get("arrangements", []) if isinstance(arrangements, dict) else []
    work_mode = ", ".join(
        clean_string(item.get("label") or item.get("type"))
        for item in arrangement_items
        if isinstance(item, dict) and clean_string(item.get("label") or item.get("type"))
    )
    advertiser = job.get("advertiser") if isinstance(job.get("advertiser"), dict) else {}
    salary = job.get("salary") if isinstance(job.get("salary"), dict) else {}
    return {
        "title": clean_string(job.get("title")),
        "company": clean_string(dynamic_dict_value(advertiser, "name")),
        "location": clean_string(location),
        "workMode": work_mode or clean_string(work_types),
        "salaryText": clean_string(salary.get("label")),
        "description": description,
    }


def extract_job_page_content(html_text: str, final_url: str) -> dict[str, Any]:
    parser = JobPageParser()
    parser.feed(html_text)
    posting: dict[str, Any] = {}
    for block in parser.json_ld_blocks:
        try:
            posting = find_job_posting(json.loads(block)) or posting
        except (json.JSONDecodeError, TypeError):
            continue
        if posting:
            break
    seek_job = extract_seek_embedded_job(html_text)
    visible = clean_job_page_lines(parser.main_parts if len(" ".join(parser.main_parts)) > 300 else parser.text_parts)
    structured_description = json_ld_text(posting.get("description")) if posting else ""
    embedded_description = clean_text_block(seek_job.get("description"))
    cleaned = "\n".join(part for part in (structured_description, embedded_description, visible) if part).strip()
    cleaned = clean_job_page_lines([cleaned])[:JOB_AI_CONTEXT_CHARS]

    organization = posting.get("hiringOrganization") if isinstance(posting.get("hiringOrganization"), dict) else {}
    location_value = posting.get("jobLocation")
    if isinstance(location_value, list):
        location_value = location_value[0] if location_value else {}
    location_value = location_value if isinstance(location_value, dict) else {}
    address = location_value.get("address") if isinstance(location_value.get("address"), dict) else {}
    location = ", ".join(clean_string(address.get(key)) for key in ("addressLocality", "addressRegion", "addressCountry") if clean_string(address.get(key)))
    base_salary = posting.get("baseSalary") if isinstance(posting.get("baseSalary"), dict) else {}
    salary_value = base_salary.get("value") if isinstance(base_salary.get("value"), dict) else {}
    salary_parts = [clean_string(salary_value.get(key)) for key in ("minValue", "maxValue", "unitText") if clean_string(salary_value.get(key))]
    salary_text = " - ".join(salary_parts[:2])
    if len(salary_parts) > 2:
        salary_text = f"{salary_text} {salary_parts[2]}".strip()
    title = clean_string(posting.get("title") or seek_job.get("title") or parser.meta.get("og:title") or " ".join(parser.title_parts))
    return {
        "title": title,
        "company": clean_string(organization.get("name") or seek_job.get("company") or parser.meta.get("og:site_name")),
        "location": location or clean_string(seek_job.get("location")),
        "workMode": clean_string(posting.get("jobLocationType") or seek_job.get("workMode")),
        "salaryText": salary_text or clean_string(seek_job.get("salaryText")),
        "originalDescription": structured_description or embedded_description or cleaned,
        "cleanedText": cleaned,
        "canonicalUrl": urllib.parse.urljoin(final_url, parser.canonical_url) if parser.canonical_url else final_url,
        "pageTitle": clean_string(" ".join(parser.title_parts)),
        "rawChars": len(html_text),
        "cleanedChars": len(cleaned),
        "hasJobPostingJsonLd": bool(posting),
        "hasEmbeddedJobData": bool(seek_job),
    }


def infer_job_source(url: str) -> str:
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    if "seek." in host:
        return "SEEK"
    if "linkedin." in host:
        return "LinkedIn"
    if "indeed." in host:
        return "Indeed"
    return "Website"


def analyze_job_url(conn: PgConnection, url: str) -> dict[str, Any]:
    html_text, final_url, _ = fetch_job_page(url)
    page = extract_job_page_content(html_text, final_url)
    if len(page["cleanedText"]) < 80:
        raise ValueError("The page did not expose enough job text. It may require login or client-side rendering.")
    settings = get_feature_ai_settings(conn, "job_url_analysis")
    source = infer_job_source(final_url)
    seed = {
        "source": source,
        "sourceUrl": final_url,
        "applyUrl": page["canonicalUrl"],
        "title": page["title"],
        "company": page["company"],
        "location": page["location"],
        "workMode": page["workMode"],
        "salaryText": page["salaryText"],
        "originalDescription": page["originalDescription"],
    }
    system_prompt = """You extract job advertisements into strict JSON for a job-search dashboard. Use only facts present in the supplied page metadata and cleaned page text. Do not invent missing details. Return one JSON object only."""
    user_prompt = f"""Extract this job advertisement into exactly these fields:
{json.dumps(seed, ensure_ascii=False, indent=2)}

Rules:
- Keep sourceUrl and applyUrl unchanged.
- title is the advertised role title, not a browser page title or navigation label.
- company is the hiring company, not the job board.
- originalDescription must preserve the useful responsibilities, requirements, benefits, and application information while excluding navigation, cookie text, and repeated boilerplate.
- Use empty strings for missing values.
- Return JSON only.

CLEANED JOB PAGE:
{page['cleanedText']}
"""
    parser_mode = "metadata"
    warning = ""
    try:
        parsed = parse_strict_json_object(
            call_openai_compatible(settings, system_prompt, user_prompt, structured_json=True, disable_thinking=True)
        )
        parser_mode = "ai"
    except Exception as exc:
        parsed = {}
        warning = f"AI analysis was unavailable; metadata extraction was used: {exc}"
    result = {
        "source": source,
        "sourceUrl": final_url,
        "applyUrl": clean_string(parsed.get("applyUrl") or seed["applyUrl"]),
        "title": clean_string(parsed.get("title") or seed["title"]),
        "company": clean_string(parsed.get("company") or seed["company"]),
        "location": clean_string(parsed.get("location") or seed["location"]),
        "workMode": clean_string(parsed.get("workMode") or seed["workMode"]),
        "salaryText": clean_string(parsed.get("salaryText") or seed["salaryText"]),
        "originalDescription": clean_text_block(seed["originalDescription"] or page["cleanedText"] or parsed.get("originalDescription")),
    }
    if not result["title"]:
        raise ValueError("Could not identify a job title from this page")
    result["analysis"] = {
        "parserMode": parser_mode,
        "rawChars": page["rawChars"],
        "cleanedChars": page["cleanedChars"],
        "contextChars": min(page["cleanedChars"], JOB_AI_CONTEXT_CHARS),
        "discardedPercent": round(max(0, 1 - page["cleanedChars"] / max(page["rawChars"], 1)) * 100),
        "hasJobPostingJsonLd": page["hasJobPostingJsonLd"],
        "hasEmbeddedJobData": page["hasEmbeddedJobData"],
        "warning": warning,
    }
    return result


def translate_job_description(conn: PgConnection, user_id: str, job_id: str, target_language: str) -> dict[str, Any]:
    settings = get_feature_ai_settings(conn, "jd_translation")
    job = row_to_dict(conn.execute("SELECT * FROM jobs WHERE id = ? AND user_id = ?", (job_id, user_id)).fetchone())
    if not job:
        raise ValueError("Job not found")
    conn.execute(
        "UPDATE jobs SET translation_status = 'Processing', translation_error = '', updated_at = ? WHERE id = ? AND user_id = ?",
        (utc_now(), job_id, user_id),
    )
    conn.commit()
    system_prompt = "You are a precise job-description translator for a personal job-search dashboard."
    user_prompt = f"""Translate this job description into {target_language}.

Rules:
- Keep technical terms in English.
- Keep company names unchanged.
- Do not summarize.
- Preserve bullet structure.

JD:
{job['original_description']}
"""
    try:
        translated = call_openai_compatible(settings, system_prompt, user_prompt)
        mode = "ai"
        prompt_path = ""
        status = "Succeeded"
        stdout = "AI translation completed"
        error_message = ""
    except Exception as exc:
        prompt_path_obj = write_manual_prompt(conn, "translate-jd", job_id, user_prompt)
        translated = (
            f"[Manual translation required: {target_language}]\n"
            f"Prompt saved at: {prompt_path_obj}\n\n"
            f"{user_prompt}"
        )
        mode = "manualFallback"
        prompt_path = str(prompt_path_obj)
        status = "Failed"
        stdout = f"Manual translation prompt generated at {prompt_path}"
        error_message = str(exc)

    now = utc_now()
    conn.execute(
        """
        UPDATE jobs SET translated_description = ?, translation_language = ?,
            translation_status = ?, translation_error = ?, translation_completed_at = ?, updated_at = ?
        WHERE id = ? AND user_id = ?
        """,
        (
            translated,
            target_language,
            "Completed" if mode == "ai" else "Failed",
            error_message,
            now if mode == "ai" else None,
            now,
            job_id,
            user_id,
        ),
    )
    run = create_run(
        conn,
        user_id,
        "TranslateJobDescription",
        status,
        job_id=job_id,
        command=settings.get("ai_provider") or "LocalFallback",
        arguments=settings.get("ai_model") or "",
        stdout=stdout,
        error_message=error_message,
    )
    updated_job = row_to_dict(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()) or {}
    return {"job": updated_job, "mode": mode, "promptPath": prompt_path, "run": run}


def mark_background_job_failed(user_id: str, job_id: str, task: str, error: str) -> None:
    status_field = "translation_status" if task == "translation" else "analysis_status"
    error_field = "translation_error" if task == "translation" else "analysis_error"
    with db() as conn:
        conn.execute(
            f"UPDATE jobs SET {status_field} = 'Failed', {error_field} = ?, updated_at = ? WHERE id = ? AND user_id = ?",
            (error[:2000], utc_now(), job_id, user_id),
        )


def start_background_job_processing(user_id: str, job_id: str) -> None:
    if os.environ.get("MYCAREEROS_DISABLE_BACKGROUND_AI") == "1":
        return

    def worker() -> None:
        with BACKGROUND_AI_LOCK:
            try:
                with db() as conn:
                    current = row_to_dict(conn.execute("SELECT translation_status FROM jobs WHERE id = ? AND user_id = ?", (job_id, user_id)).fetchone()) or {}
                    if current.get("translation_status") not in {"Completed", "Failed"}:
                        user = row_to_dict(conn.execute("SELECT preferred_language FROM users WHERE id = ?", (user_id,)).fetchone()) or {}
                        translate_job_description(conn, user_id, job_id, user.get("preferred_language") or "zh-CN")
            except Exception as exc:
                mark_background_job_failed(user_id, job_id, "translation", str(exc))

            try:
                with db() as conn:
                    current = row_to_dict(conn.execute("SELECT analysis_status FROM jobs WHERE id = ? AND user_id = ?", (job_id, user_id)).fetchone()) or {}
                    if current.get("analysis_status") not in {"Completed", "Failed"}:
                        job = local_evaluate(conn, user_id, job_id)
                        create_run(
                            conn,
                            user_id,
                            "EvaluateJobMatch",
                            "Succeeded",
                            job_id=job_id,
                            command=job.get("evaluation_mode") or "unknown",
                            arguments=job.get("evaluation_model") or "",
                            stdout=job.get("match_summary") or "",
                            stderr=job.get("evaluation_warning") or "",
                        )
            except Exception as exc:
                mark_background_job_failed(user_id, job_id, "analysis", str(exc))

    threading.Thread(target=worker, name=f"job-ai-{job_id[:8]}", daemon=True).start()


def resume_pending_job_processing() -> None:
    if os.environ.get("MYCAREEROS_DISABLE_BACKGROUND_AI") == "1":
        return
    with db() as conn:
        pending = rows_to_list(
            conn.execute(
                """
                SELECT id, user_id FROM jobs
                WHERE auto_process_requested = 1
                  AND (translation_status IN ('Pending', 'Processing')
                   OR analysis_status IN ('Pending', 'Processing'))
                ORDER BY created_at
                """
            ).fetchall()
        )
    for job in pending:
        start_background_job_processing(job["user_id"], job["id"])


def run_career_ops_cli(conn: PgConnection, user_id: str, job_id: str) -> dict[str, Any]:
    settings = get_settings(conn)
    paths = settings_paths(conn)
    prompt_result = generate_career_ops_prompt(conn, user_id, job_id)
    command = settings.get("cli_command") or ""
    cli_args = [arg for arg in (settings.get("cli_arguments") or "").split(" ") if arg]

    if not paths["root"].exists() or not (paths["root"] / "package.json").exists():
        return {
            "mode": "manualFallback",
            "reason": "Career-Ops root is missing or package.json was not found.",
            **prompt_result,
        }
    if not command or shutil.which(command) is None:
        return {
            "mode": "manualFallback",
            "reason": f"CLI command is not available: {command}",
            **prompt_result,
        }

    started = utc_now()
    try:
        result = subprocess.run(
            [command, *cli_args],
            cwd=paths["root"],
            input=prompt_result["prompt"],
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
        status = "Succeeded" if result.returncode == 0 else "Failed"
        run = create_run(
            conn,
            user_id,
            "RunCareerOpsCli",
            status,
            job_id=job_id,
            command=command,
            arguments=" ".join(cli_args),
            working_directory=str(paths["root"]),
            stdout=result.stdout[-8000:],
            stderr=result.stderr[-8000:],
            error_message="" if result.returncode == 0 else f"CLI exited with code {result.returncode}",
        )
        sync_result = sync_career_ops_results(conn, user_id, target_job_id=job_id)
        return {
            "mode": "cli",
            "startedAt": started,
            "exitCode": result.returncode,
            "promptPath": prompt_result["promptPath"],
            "stdout": result.stdout[-8000:],
            "stderr": result.stderr[-8000:],
            "run": run,
            "sync": sync_result,
        }
    except Exception as exc:
        run = create_run(
            conn,
            user_id,
            "RunCareerOpsCli",
            "Failed",
            job_id=job_id,
            command=command,
            arguments=" ".join(cli_args),
            working_directory=str(paths["root"]),
            error_message=str(exc),
        )
        return {"mode": "manualFallback", "reason": str(exc), **prompt_result, "run": run}


def parse_tracker_markdown(content: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    blocks = re.split(r"\n(?=##+ |\|)", content)
    for block in blocks:
        title_match = re.search(r"##+\s+(.+)", block)
        url_match = re.search(r"https?://[^\s)]+", block)
        score_match = re.search(r"(?:score|match)\D+(\d{1,3})", block, flags=re.I)
        grade_match = re.search(r"\bgrade\D+([A-F])\b", block, flags=re.I)
        status_match = re.search(r"\b(status|stage)\D+([A-Za-z ]{3,30})", block, flags=re.I)
        if title_match or url_match:
            title = title_match.group(1).strip() if title_match else "Career-Ops imported job"
            company = ""
            if " at " in title:
                title, company = title.split(" at ", 1)
            items.append(
                {
                    "title": title.strip(),
                    "company": company.strip(),
                    "url": url_match.group(0) if url_match else "",
                    "score": int(score_match.group(1)) if score_match else 0,
                    "grade": grade_match.group(1).upper() if grade_match else "",
                    "status": status_match.group(2).strip() if status_match else "Imported",
                    "notes": block.strip()[:2000],
                }
            )
    return items


def extract_score_grade_recommendation(text: str) -> tuple[int, str, str]:
    score_match = re.search(r"(?im)^\s*(?:score|match|fit)\s*[:=-]\s*(\d{1,3})\b", text)
    grade_match = re.search(r"(?im)^\s*grade\s*[:=-]\s*([A-F])\b", text)
    recommendation_match = re.search(r"(?im)^\s*recommendation\s*[:=-]\s*(MassApply|Mass Apply|Priority|Skip)\b", text)
    score = int(score_match.group(1)) if score_match else 0
    score = max(0, min(100, score))
    grade = grade_match.group(1).upper() if grade_match else ""
    recommendation = ""
    if recommendation_match:
        recommendation = recommendation_match.group(1).replace(" ", "")
        recommendation = recommendation[0].upper() + recommendation[1:]
    return score, grade, recommendation


def summarize_report(content: str) -> str:
    lines = [line.strip() for line in content.splitlines()]
    summary_lines: list[str] = []
    in_summary = False
    for line in lines:
        if re.match(r"#+\s+(summary|recommendation|evaluation|fit)", line, flags=re.I):
            in_summary = True
            continue
        if in_summary and line.startswith("#"):
            break
        if in_summary and line:
            summary_lines.append(line)
        if len(" ".join(summary_lines)) > 900:
            break
    if not summary_lines:
        summary_lines = [line for line in lines if line and not line.startswith("#")][:8]
    return "\n".join(summary_lines)[:1200]


def find_matching_job(
    conn: PgConnection,
    user_id: str,
    text: str,
    target_job_id: str | None = None,
) -> dict[str, Any] | None:
    if target_job_id:
        target = row_to_dict(
            conn.execute("SELECT * FROM jobs WHERE id = ? AND user_id = ?", (target_job_id, user_id)).fetchone()
        )
        if not target:
            return None
        haystack = text.lower()
        signals = [
            target.get("id", ""),
            target.get("source_url", ""),
            target.get("apply_url", ""),
            target.get("career_ops_tracker_id", ""),
            target.get("title", ""),
            target.get("company", ""),
        ]
        strong_match = any(signal and signal.lower() in haystack for signal in signals[:4])
        title = (target.get("title") or "").lower()
        company = (target.get("company") or "").lower()
        name_match = bool(title and title in haystack and (not company or company in haystack))
        return target if strong_match or name_match else None

    urls = re.findall(r"https?://[^\s)>\]]+", text)
    for url in urls:
        row = conn.execute(
            """
            SELECT * FROM jobs
            WHERE user_id = ? AND (
                source_url = ? OR apply_url = ? OR career_ops_tracker_id = ?
            )
            LIMIT 1
            """,
            (user_id, url, url, url),
        ).fetchone()
        if row:
            return row_to_dict(row)

    jobs = rows_to_list(conn.execute("SELECT * FROM jobs WHERE user_id = ?", (user_id,)).fetchall())
    haystack = text.lower()
    best: tuple[int, dict[str, Any] | None] = (0, None)
    for job in jobs:
        score = 0
        title = (job.get("title") or "").lower()
        company = (job.get("company") or "").lower()
        if title and title in haystack:
            score += 2
        if company and company in haystack:
            score += 2
        for token in re.findall(r"[a-zA-Z0-9+#.]{3,}", title):
            if token.lower() in haystack:
                score += 1
        if score > best[0]:
            best = (score, job)
    return best[1] if best[0] >= 2 else None


def upsert_career_ops_report(
    conn: PgConnection,
    user_id: str,
    report_path: Path,
    content: str,
    summary: str,
    job_id: str | None,
) -> None:
    now = utc_now()
    existing = conn.execute(
        "SELECT id FROM career_ops_reports WHERE user_id = ? AND report_path = ?",
        (user_id, str(report_path)),
    ).fetchone()
    if existing:
        conn.execute(
            """
            UPDATE career_ops_reports
            SET job_id = ?, content_markdown = ?, summary = ?, updated_at = ?
            WHERE id = ?
            """,
            (job_id, content, summary, now, existing["id"]),
        )
    else:
        conn.execute(
            """
            INSERT INTO career_ops_reports (
                id, user_id, job_id, report_path, content_markdown, summary, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (new_id(), user_id, job_id, str(report_path), content, summary, now, now),
        )


def sync_reports_and_outputs(
    conn: PgConnection,
    user_id: str,
    target_job_id: str | None = None,
) -> dict[str, Any]:
    paths = settings_paths(conn)
    reports_synced = 0
    outputs_linked = 0
    errors: list[str] = []
    now = utc_now()

    if paths["reports"].exists():
        for report_path in sorted(paths["reports"].rglob("*.md")):
            try:
                content = report_path.read_text(encoding="utf-8", errors="replace")
                job = find_matching_job(conn, user_id, f"{report_path.name}\n{content}", target_job_id)
                if target_job_id and (not job or job["id"] != target_job_id):
                    continue
                summary = summarize_report(content)
                score, grade, recommendation = extract_score_grade_recommendation(content)
                job_id = job["id"] if job else None
                upsert_career_ops_report(conn, user_id, report_path, content, summary, job_id)
                if job_id:
                    conn.execute(
                        """
                        UPDATE jobs
                        SET career_ops_report_path = ?,
                            match_summary = COALESCE(NULLIF(?, ''), match_summary),
                            match_score = CASE WHEN ? > 0 THEN ? ELSE match_score END,
                            match_grade = COALESCE(NULLIF(?, ''), match_grade),
                            recommendation = COALESCE(NULLIF(?, ''), recommendation),
                            tag = CASE WHEN ? != '' THEN ? ELSE tag END,
                            status = CASE WHEN status IN ('Found', 'Imported') THEN 'Evaluated' ELSE status END,
                            evaluated_at = COALESCE(evaluated_at, ?),
                            updated_at = ?
                        WHERE id = ? AND user_id = ?
                        """,
                        (
                            str(report_path),
                            summary,
                            score,
                            score,
                            grade,
                            recommendation,
                            recommendation,
                            recommendation,
                            now,
                            now,
                            job_id,
                            user_id,
                        ),
                    )
                reports_synced += 1
            except Exception as exc:
                errors.append(f"{report_path}: {exc}")

    if paths["output"].exists():
        output_files = [
            path
            for path in paths["output"].rglob("*")
            if path.is_file() and path.suffix.lower() in {".pdf", ".html", ".htm", ".md"}
        ]
        jobs = rows_to_list(conn.execute("SELECT * FROM jobs WHERE user_id = ?", (user_id,)).fetchall())
        for output_path in sorted(output_files):
            try:
                matched = None
                haystack = output_path.name.lower()
                if target_job_id:
                    target = row_to_dict(
                        conn.execute("SELECT * FROM jobs WHERE id = ? AND user_id = ?", (target_job_id, user_id)).fetchone()
                    )
                    if target:
                        title_slug = slugify(target.get("title") or "").replace("-", "")
                        company_slug = slugify(target.get("company") or "").replace("-", "")
                        compact_name = re.sub(r"[^a-z0-9]+", "", haystack)
                        if (
                            target["id"][:8].lower() in haystack
                            or (title_slug and title_slug in compact_name)
                            or (company_slug and company_slug in compact_name)
                        ):
                            matched = target
                else:
                    for job in jobs:
                        title_slug = slugify(job.get("title") or "").replace("-", "")
                        company_slug = slugify(job.get("company") or "").replace("-", "")
                        compact_name = re.sub(r"[^a-z0-9]+", "", haystack)
                        if title_slug and title_slug in compact_name:
                            matched = job
                            break
                        if company_slug and company_slug in compact_name:
                            matched = job
                            break
                if matched:
                    conn.execute(
                        """
                        UPDATE jobs
                        SET career_ops_output_path = ?, updated_at = ?
                        WHERE id = ? AND user_id = ?
                        """,
                        (str(output_path), now, matched["id"], user_id),
                    )
                    outputs_linked += 1
            except Exception as exc:
                errors.append(f"{output_path}: {exc}")

    return {"reportsSynced": reports_synced, "outputsLinked": outputs_linked, "errors": errors}


def sync_career_ops_results(
    conn: PgConnection,
    user_id: str,
    target_job_id: str | None = None,
) -> dict[str, Any]:
    tracker_result = sync_tracker(conn, user_id, include_reports=False)
    file_result = sync_reports_and_outputs(conn, user_id, target_job_id=target_job_id)
    errors = [*tracker_result.get("errors", []), *file_result.get("errors", [])]
    paths = settings_paths(conn)
    run = create_run(
        conn,
        user_id,
        "SyncResults",
        "Succeeded" if not errors else "Failed",
        job_id=target_job_id,
        working_directory=str(paths["root"]),
        stdout=(
            f"Tracker imported {tracker_result.get('imported', 0)}, updated {tracker_result.get('updated', 0)}; "
            f"reports {file_result['reportsSynced']}; outputs {file_result['outputsLinked']}"
        ),
        error_message="\n".join(errors),
    )
    return {**tracker_result, **file_result, "errors": errors, "run": run}


def sync_tracker(conn: PgConnection, user_id: str, include_reports: bool = True) -> dict[str, Any]:
    paths = settings_paths(conn)
    tracker = paths["tracker"]
    if not tracker.exists():
        run = create_run(
            conn,
            user_id,
            "SyncTracker",
            "Failed",
            working_directory=str(paths["root"]),
            error_message=f"Tracker not found: {tracker}",
        )
        return {"imported": 0, "updated": 0, "errors": [run["error_message"]], "run": run}

    content = tracker.read_text(encoding="utf-8", errors="replace")
    parsed = parse_tracker_markdown(content)
    imported = 0
    updated = 0
    errors: list[str] = []
    now = utc_now()
    for item in parsed:
        try:
            existing = None
            if item["url"]:
                existing = conn.execute(
                    "SELECT id FROM jobs WHERE user_id = ? AND (source_url = ? OR apply_url = ?)",
                    (user_id, item["url"], item["url"]),
                ).fetchone()
            if existing:
                conn.execute(
                    """
                    UPDATE jobs
                    SET title = COALESCE(NULLIF(?, ''), title),
                        company = COALESCE(NULLIF(?, ''), company),
                        match_score = CASE WHEN ? > 0 THEN ? ELSE match_score END,
                        match_grade = COALESCE(NULLIF(?, ''), match_grade),
                        match_summary = COALESCE(NULLIF(?, ''), match_summary),
                        career_ops_tracker_id = ?,
                        status = CASE WHEN status = 'Imported' THEN 'Evaluated' ELSE status END,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        item["title"],
                        item["company"],
                        item["score"],
                        item["score"],
                        item["grade"],
                        item["notes"],
                        item["url"] or item["title"],
                        now,
                        existing["id"],
                    ),
                )
                updated += 1
            else:
                conn.execute(
                    """
                    INSERT INTO jobs (
                        id, user_id, source, source_url, apply_url, title, company,
                        original_description, match_score, match_grade, match_summary,
                        recommendation, tag, status, career_ops_tracker_id,
                        found_at, created_at, updated_at
                    ) VALUES (?, ?, 'CareerOpsScanner', ?, ?, ?, ?, ?, ?, ?, ?, '', 'Unmarked',
                        'Evaluated', ?, ?, ?, ?)
                    """,
                    (
                        new_id(),
                        user_id,
                        item["url"],
                        item["url"],
                        item["title"],
                        item["company"],
                        item["notes"],
                        item["score"],
                        item["grade"],
                        item["notes"],
                        item["url"] or item["title"],
                        now,
                        now,
                        now,
                    ),
                )
                imported += 1
        except Exception as exc:
            errors.append(str(exc))
    file_result = sync_reports_and_outputs(conn, user_id) if include_reports else {"reportsSynced": 0, "outputsLinked": 0, "errors": []}
    errors.extend(file_result["errors"])
    run = create_run(
        conn,
        user_id,
        "SyncTracker",
        "Succeeded" if not errors else "Failed",
        working_directory=str(paths["root"]),
        stdout=(
            f"Imported {imported}, updated {updated}; "
            f"reports {file_result['reportsSynced']}; outputs {file_result['outputsLinked']}"
        ),
        error_message="\n".join(errors),
    )
    return {"imported": imported, "updated": updated, **file_result, "errors": errors, "run": run}


def make_cover_letter(conn: PgConnection, user_id: str, job_id: str) -> dict[str, Any]:
    job = row_to_dict(conn.execute("SELECT * FROM jobs WHERE id = ? AND user_id = ?", (job_id, user_id)).fetchone())
    if not job:
        raise ValueError("Job not found")
    template = row_to_dict(
        conn.execute(
            "SELECT * FROM cover_letter_templates WHERE user_id = ? ORDER BY is_default DESC, updated_at DESC LIMIT 1",
            (user_id,),
        ).fetchone()
    )
    resume = row_to_dict(
        conn.execute(
            "SELECT * FROM resumes WHERE user_id = ? ORDER BY is_default DESC, updated_at DESC LIMIT 1",
            (user_id,),
        ).fetchone()
    )
    body = template["content_markdown"] if template else ""
    if not body:
        body = (
            "Dear Hiring Team,\n\n"
            "I am interested in the {{title}} role at {{company}}. "
            "My background aligns with the role, and I would welcome the chance to contribute.\n\n"
            "Kind regards,\n"
        )
    draft = (
        body.replace("{{title}}", job["title"] or "open role")
        .replace("{{company}}", job["company"] or "your company")
        .replace("{{location}}", job["location"])
    )
    notes = "Generated locally from the default cover letter template. Review manually before applying."
    now = utc_now()
    material_id = new_id()
    conn.execute(
        """
        INSERT INTO materials (
            id, user_id, job_id, resume_id, cover_letter_draft_markdown,
            resume_draft_markdown, ai_notes, status, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, 'NeedsReview', ?, ?)
        """,
        (
            material_id,
            user_id,
            job_id,
            resume["id"] if resume else None,
            draft,
            resume["content_markdown"] if resume else "",
            notes,
            now,
            now,
        ),
    )
    conn.execute("UPDATE jobs SET status = 'ReadyToApply', updated_at = ? WHERE id = ?", (now, job_id))
    return row_to_dict(conn.execute("SELECT * FROM materials WHERE id = ?", (material_id,)).fetchone()) or {}


def empty_resume_import_data() -> dict[str, Any]:
    return {
        "basicInfo": {
            "fullName": "",
            "email": "",
            "phone": "",
            "location": "",
            "linkedInUrl": "",
            "githubUrl": "",
            "portfolioUrl": "",
            "professionalTitle": "",
        },
        "summary": "",
        "workExperiences": [],
        "education": [],
        "skillGroups": [],
        "projects": [],
        "certifications": [],
    }


def clean_string(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip())


def clean_text_block(value: Any) -> str:
    return re.sub(r"\n{3,}", "\n\n", str(value or "").strip())


def clean_list(value: Any) -> list[str]:
    if isinstance(value, str):
        value = re.split(r"[\n,;]+", value)
    if not isinstance(value, list):
        return []
    return [clean_string(item) for item in value if clean_string(item)]


def normalize_resume_import_data(raw: dict[str, Any] | None) -> dict[str, Any]:
    raw = raw or {}
    base = empty_resume_import_data()
    basic = raw.get("basicInfo") if isinstance(raw.get("basicInfo"), dict) else {}
    base["basicInfo"] = {
        "fullName": clean_string(basic.get("fullName") or basic.get("name")),
        "email": clean_string(basic.get("email")),
        "phone": clean_string(basic.get("phone")),
        "location": clean_string(basic.get("location")),
        "linkedInUrl": clean_string(basic.get("linkedInUrl") or basic.get("linkedin") or basic.get("linkedIn")),
        "githubUrl": clean_string(basic.get("githubUrl") or basic.get("github")),
        "portfolioUrl": clean_string(basic.get("portfolioUrl") or basic.get("portfolio") or basic.get("website")),
        "professionalTitle": clean_string(basic.get("professionalTitle") or basic.get("title")),
    }
    base["summary"] = clean_text_block(raw.get("summary") or raw.get("professionalSummary"))

    for item in raw.get("workExperiences") or raw.get("workExperience") or []:
        if not isinstance(item, dict):
            continue
        base["workExperiences"].append(
            {
                "company": clean_string(item.get("company")),
                "jobTitle": clean_string(item.get("jobTitle") or item.get("title") or item.get("role")),
                "location": clean_string(item.get("location")),
                "startDate": clean_string(item.get("startDate")),
                "endDate": clean_string(item.get("endDate")),
                "isCurrent": bool(item.get("isCurrent")),
                "description": clean_text_block(item.get("description")),
                "achievements": clean_list(item.get("achievements") or item.get("bullets")),
                "techStack": clean_list(item.get("techStack")),
            }
        )

    for item in raw.get("education") or []:
        if isinstance(item, str):
            base["education"].append(
                {
                    "institution": clean_string(item),
                    "degree": "",
                    "fieldOfStudy": "",
                    "location": "",
                    "startDate": "",
                    "endDate": "",
                    "description": "",
                }
            )
            continue
        if not isinstance(item, dict):
            continue
        base["education"].append(
            {
                "institution": clean_string(item.get("institution") or item.get("school")),
                "degree": clean_string(item.get("degree")),
                "fieldOfStudy": clean_string(item.get("fieldOfStudy") or item.get("field")),
                "location": clean_string(item.get("location")),
                "startDate": clean_string(item.get("startDate")),
                "endDate": clean_string(item.get("endDate")),
                "description": clean_text_block(item.get("description")),
            }
        )

    skill_groups = raw.get("skillGroups")
    if not skill_groups and isinstance(raw.get("skills"), list):
        skill_groups = [{"name": "Skills", "skills": raw.get("skills")}]
    for item in skill_groups or []:
        if not isinstance(item, dict):
            continue
        base["skillGroups"].append({"name": clean_string(item.get("name") or "Skills"), "skills": clean_list(item.get("skills"))})

    for item in raw.get("projects") or []:
        if not isinstance(item, dict):
            continue
        base["projects"].append(
            {
                "name": clean_string(item.get("name") or item.get("title")),
                "role": clean_string(item.get("role")),
                "description": clean_text_block(item.get("description")),
                "achievements": clean_list(item.get("achievements") or item.get("bullets")),
                "techStack": clean_list(item.get("techStack")),
                "url": clean_string(item.get("url")),
            }
        )

    for item in raw.get("certifications") or raw.get("certificates") or []:
        if isinstance(item, str):
            base["certifications"].append({"name": clean_string(item), "issuer": "", "issueDate": "", "expiryDate": "", "credentialUrl": ""})
            continue
        if not isinstance(item, dict):
            continue
        base["certifications"].append(
            {
                "name": clean_string(item.get("name")),
                "issuer": clean_string(item.get("issuer")),
                "issueDate": clean_string(item.get("issueDate")),
                "expiryDate": clean_string(item.get("expiryDate")),
                "credentialUrl": clean_string(item.get("credentialUrl") or item.get("url")),
            }
        )
    return base


def parse_strict_json_object(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.S | re.I)
    if fenced:
        cleaned = fenced.group(1)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start >= 0 and end > start:
        cleaned = cleaned[start : end + 1]
    data = json.loads(cleaned)
    if not isinstance(data, dict):
        raise ValueError("AI parser did not return a JSON object")
    return data


def extract_resume_text(file_name: str, raw: bytes) -> tuple[str, str]:
    suffix = Path(file_name).suffix.lower()
    if suffix in {".txt", ".md", ".markdown"}:
        try:
            return raw.decode("utf-8"), "text"
        except UnicodeDecodeError:
            return raw.decode("latin-1"), "text"
    if suffix == ".pdf":
        try:
            reader = PdfReader(io.BytesIO(raw))
            text = "\n".join(page.extract_text() or "" for page in reader.pages).strip()
        except Exception as exc:
            raise ValueError(f"Could not extract text from PDF: {exc}") from exc
        if not text:
            raise ValueError("Could not extract text from PDF. The file may be scanned or image-only.")
        return text, "pdf"
    if suffix == ".docx":
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as docx:
                xml = docx.read("word/document.xml")
            root = ET.fromstring(xml)
            namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
            paragraphs: list[str] = []
            for paragraph_node in root.iter(f"{namespace}p"):
                texts = [node.text or "" for node in paragraph_node.iter(f"{namespace}t")]
                line = "".join(texts).strip()
                if line:
                    paragraphs.append(line)
            text = "\n".join(paragraphs).strip()
        except Exception as exc:
            raise ValueError(f"Could not extract text from DOCX: {exc}") from exc
        if not text:
            raise ValueError("Could not extract text from DOCX.")
        return text, "docx"
    raise ValueError("Unsupported file type. Please upload PDF, DOCX, TXT, Markdown, or MD.")


def split_resume_import_sections(text: str) -> dict[str, list[str]]:
    aliases = {
        "summary": "summary",
        "professional summary": "summary",
        "profile": "summary",
        "skills": "skills",
        "technical skills": "skills",
        "work experience": "work",
        "experience": "work",
        "employment": "work",
        "projects": "projects",
        "project experience": "projects",
        "education": "education",
        "certifications": "certifications",
        "certificates": "certifications",
    }
    sections: dict[str, list[str]] = {"header": []}
    current = "header"
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        markdown_heading = re.match(r"^#{1,4}\s+(.+)$", line)
        title = markdown_heading.group(1).strip() if markdown_heading else line.rstrip(":").strip()
        key = aliases.get(title.lower())
        if key and (markdown_heading or len(line) < 40):
            current = key
            sections.setdefault(current, [])
            continue
        sections.setdefault(current, []).append(line)
    return sections


def group_skills(skills: list[str]) -> list[dict[str, Any]]:
    categories = {
        "Frontend": {"react", "vue", "angular", "typescript", "javascript", "css", "html"},
        "Backend": {"python", "java", "node", "node.js", "c#", ".net", "fastapi", "django", "express"},
        "Database": {"postgresql", "postgres", "mysql", "sqlite", "mongodb", "sql"},
        "Cloud": {"aws", "azure", "gcp", "cloud"},
        "AI": {"ai", "ml", "machine learning", "llm", "openai"},
        "BI/Data": {"power bi", "tableau", "excel", "pandas", "analytics", "data"},
        "DevOps": {"docker", "kubernetes", "github actions", "ci/cd", "terraform"},
    }
    grouped: dict[str, list[str]] = {}
    for skill in skills:
        lowered = skill.lower()
        group = "Other"
        for name, keywords in categories.items():
            if any(keyword in lowered for keyword in keywords):
                group = name
                break
        grouped.setdefault(group, []).append(skill)
    return [{"name": name, "skills": values} for name, values in grouped.items()]


def local_parse_resume_text(text: str) -> dict[str, Any]:
    sections = split_resume_import_sections(text)
    data = empty_resume_import_data()
    all_lines = [line.strip() for line in text.splitlines() if line.strip()]
    header = sections.get("header") or all_lines[:8]
    heading_names = {"summary", "professional summary", "profile", "skills", "technical skills", "work experience", "experience", "projects", "education", "certifications"}
    first_plain = next(
        (
            line
            for line in header
            if not line.startswith("#")
            and line.rstrip(":").strip().lower() not in heading_names
            and "@" not in line
            and not re.search(r"https?://|linkedin|github", line, re.I)
        ),
        "",
    )
    data["basicInfo"]["fullName"] = first_plain if first_plain and len(first_plain.split()) <= 5 else ""
    email = re.search(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", text)
    if email:
        data["basicInfo"]["email"] = email.group(0)
    phone = re.search(r"(?:(?:\+?\d{1,3})[\s.-]?)?(?:\(?\d{2,4}\)?[\s.-]?)?\d{3,4}[\s.-]?\d{3,4}", text)
    if phone:
        data["basicInfo"]["phone"] = phone.group(0).strip()
    links = re.findall(r"https?://[^\s)>,]+", text)
    for link in links:
        lowered = link.lower()
        if "linkedin" in lowered:
            data["basicInfo"]["linkedInUrl"] = link
        elif "github" in lowered:
            data["basicInfo"]["githubUrl"] = link
        elif not data["basicInfo"]["portfolioUrl"]:
            data["basicInfo"]["portfolioUrl"] = link

    summary_lines = sections.get("summary") or []
    data["summary"] = "\n".join(summary_lines[:5])

    skills = lines_from_text("\n".join(sections.get("skills") or []))
    expanded_skills: list[str] = []
    for item in skills:
        expanded_skills.extend(clean_list(item))
    data["skillGroups"] = group_skills(expanded_skills)

    work_lines = lines_from_text("\n".join(sections.get("work") or []))
    if work_lines:
        data["workExperiences"].append(
            {
                "company": "",
                "jobTitle": "",
                "location": "",
                "startDate": "",
                "endDate": "",
                "isCurrent": False,
                "description": "",
                "achievements": work_lines,
                "techStack": [],
            }
        )
    project_lines = lines_from_text("\n".join(sections.get("projects") or []))
    if project_lines:
        data["projects"].append({"name": "Projects", "role": "", "description": "", "achievements": project_lines, "techStack": [], "url": ""})
    for line in lines_from_text("\n".join(sections.get("education") or [])):
        data["education"].append(
            {
                "institution": line,
                "degree": "",
                "fieldOfStudy": "",
                "location": "",
                "startDate": "",
                "endDate": "",
                "description": "",
            }
        )
    for line in lines_from_text("\n".join(sections.get("certifications") or [])):
        data["certifications"].append({"name": line, "issuer": "", "issueDate": "", "expiryDate": "", "credentialUrl": ""})
    return normalize_resume_import_data(data)


def parse_resume_import_text(conn: PgConnection, text: str) -> tuple[dict[str, Any], str]:
    settings = get_feature_ai_settings(conn, "resume_parser")
    model = (settings.get("ai_model") or "").strip()
    api_base = (settings.get("ai_api_base") or "").strip()
    api_key = (settings.get("ai_api_key") or os.environ.get("OPENAI_API_KEY") or "").strip()
    ai_configured = bool(api_base and model and model.lower() != "manual" and (api_key or urllib.parse.urlparse(api_base).hostname in {"127.0.0.1", "localhost", "::1"}))
    if not ai_configured:
        return local_parse_resume_text(text), "local"

    system_prompt = """You are a resume data extraction engine. Extract only facts explicitly supported by the source resume. Return one valid JSON object matching the supplied schema exactly. Never return Markdown, commentary, or invented data. Preserve the source language and wording. When DOCX extraction joins a job title and company name without spacing, infer the boundary from context but do not invent either value."""
    user_prompt = f"""TASK
Map the complete resume into the JSON template below.

REQUIRED MAPPING RULES
1. Keep every role as a separate workExperiences item in source order.
2. Map Responsibility and Key Work text into description.
3. Map each Achievement into achievements as a clean bullet string without the bullet symbol or label.
4. Split each role heading into jobTitle and company. Company descriptions may remain in description if useful.
5. Keep date text as written when exact YYYY-MM values are unavailable.
6. Convert skills into meaningful skillGroups. Put technology names in skills; do not put explanatory prose there.
7. Put degrees into education and results or grades into education.description.
8. Use empty strings, false, or empty arrays for unsupported fields.
9. Do not omit supported content and do not add claims.
10. Return JSON only, matching all keys and value types in the template.

JSON TEMPLATE

{json.dumps(empty_resume_import_data(), ensure_ascii=False, indent=2)}

SOURCE RESUME
{text}
"""
    try:
        parsed = parse_strict_json_object(
            call_openai_compatible(
                settings,
                system_prompt,
                user_prompt,
                structured_json=True,
                disable_thinking=True,
            )
        )
        return normalize_resume_import_data(parsed), "ai"
    except Exception as exc:
        raise ValueError(f"AI resume parsing failed: {exc}") from exc


def parse_multipart_upload(handler: SimpleHTTPRequestHandler) -> tuple[str, str, bytes]:
    content_type = handler.headers.get("content-type") or ""
    if "multipart/form-data" not in content_type:
        raise ValueError("Upload must use multipart/form-data")
    length = int(handler.headers.get("content-length") or "0")
    raw = handler.rfile.read(length)
    message = BytesParser(policy=policy.default).parsebytes(
        f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("utf-8") + raw
    )
    for part in message.iter_parts():
        disposition = part.get_content_disposition()
        filename = part.get_filename()
        if disposition == "form-data" and filename:
            payload = part.get_payload(decode=True) or b""
            if not payload:
                raise ValueError("Uploaded file is empty")
            return Path(filename).name, part.get_content_type(), payload
    raise ValueError("No file field found in upload")


def has_existing_resume_data(conn: PgConnection, user_id: str) -> bool:
    resume_count = conn.execute("SELECT COUNT(*) AS count FROM resumes WHERE user_id = ?", (user_id,)).fetchone()
    profile = row_to_dict(conn.execute("SELECT * FROM user_profiles WHERE user_id = ?", (user_id,)).fetchone()) or {}
    profile_has_data = any(
        clean_string(profile.get(key))
        for key in ["current_title", "career_story", "job_search_goal", "core_skills_json"]
        if profile.get(key) not in {"[]", ""}
    )
    return bool((resume_count and resume_count["count"]) or profile_has_data)


def render_import_resume_markdown(data: dict[str, Any]) -> str:
    parts: list[str] = []
    summary = data.get("summary") or ""
    if summary:
        parts.extend(["# Professional Summary", summary, ""])
    skills = []
    for group in data.get("skillGroups") or []:
        name = group.get("name") or "Skills"
        values = group.get("skills") or []
        if values:
            skills.append(f"- {name}: {', '.join(values)}")
    if skills:
        parts.extend(["# Technical Skills", *skills, ""])
    work_lines: list[str] = []
    for item in data.get("workExperiences") or []:
        title = " | ".join(part for part in [item.get("jobTitle"), item.get("company"), item.get("location")] if part)
        dates = " - ".join(part for part in [item.get("startDate"), item.get("endDate") or ("Present" if item.get("isCurrent") else "")] if part)
        if title or dates:
            work_lines.append(f"- {title}{f' ({dates})' if dates else ''}")
        if item.get("description"):
            work_lines.append(f"- {item['description']}")
        work_lines.extend(f"- {achievement}" for achievement in item.get("achievements") or [])
    if work_lines:
        parts.extend(["# Work Experience", *work_lines, ""])
    project_lines: list[str] = []
    for item in data.get("projects") or []:
        if item.get("name"):
            project_lines.append(f"- {item['name']}{f' - {item.get('role')}' if item.get('role') else ''}")
        if item.get("description"):
            project_lines.append(f"- {item['description']}")
        project_lines.extend(f"- {achievement}" for achievement in item.get("achievements") or [])
    if project_lines:
        parts.extend(["# Projects", *project_lines, ""])
    education_lines = []
    for item in data.get("education") or []:
        education_lines.append(
            "- "
            + " | ".join(
                part
                for part in [item.get("degree"), item.get("fieldOfStudy"), item.get("institution"), item.get("location")]
                if part
            )
        )
    if education_lines:
        parts.extend(["# Education", *education_lines, ""])
    cert_lines = []
    for item in data.get("certifications") or []:
        cert_lines.append("- " + " | ".join(part for part in [item.get("name"), item.get("issuer"), item.get("issueDate")] if part))
    if cert_lines:
        parts.extend(["# Certifications", *cert_lines, ""])
    return "\n".join(parts).strip()


def save_imported_resume(conn: PgConnection, user_id: str, import_id: str, data: dict[str, Any], replace_existing: bool) -> dict[str, Any]:
    data = normalize_resume_import_data(data)
    if has_existing_resume_data(conn, user_id) and not replace_existing:
        raise PermissionError("Existing resume data found. Choose Replace existing resume data or Cancel.")
    now = utc_now()
    if replace_existing:
        conn.execute("DELETE FROM resumes WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM resume_profiles WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM work_experiences WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM education_experiences WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM skill_groups WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM project_experiences WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM certifications WHERE user_id = ?", (user_id,))
    basic = data["basicInfo"]
    resume_id = new_id()
    resume_name = f"{basic.get('fullName') or 'Imported'} Resume"
    conn.execute(
        """
        INSERT INTO resumes (id, user_id, name, type, content_markdown, is_default, created_at, updated_at)
        VALUES (?, ?, ?, 'General', ?, 1, ?, ?)
        """,
        (resume_id, user_id, resume_name, json.dumps(data, ensure_ascii=False, indent=2), now, now),
    )
    conn.execute(
        """
        UPDATE user_profiles SET current_title = ?, target_locations_json = ?, core_skills_json = ?,
            career_story = ?, job_search_goal = ?, updated_at = ?
        WHERE user_id = ?
        """,
        (
            basic.get("professionalTitle") or "",
            json.dumps([basic.get("location")] if basic.get("location") else [], ensure_ascii=False),
            json.dumps([skill for group in data.get("skillGroups") or [] for skill in group.get("skills") or []], ensure_ascii=False),
            data.get("summary") or "",
            data.get("summary") or "",
            now,
            user_id,
        ),
    )
    conn.execute(
        """
        INSERT INTO resume_profiles (
            id, user_id, resume_id, import_id, full_name, email, phone, location,
            linked_in_url, github_url, portfolio_url, professional_title, summary, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            new_id(),
            user_id,
            resume_id,
            import_id,
            basic.get("fullName") or "",
            basic.get("email") or "",
            basic.get("phone") or "",
            basic.get("location") or "",
            basic.get("linkedInUrl") or "",
            basic.get("githubUrl") or "",
            basic.get("portfolioUrl") or "",
            basic.get("professionalTitle") or "",
            data.get("summary") or "",
            now,
            now,
        ),
    )
    for position, item in enumerate(data.get("workExperiences") or []):
        conn.execute(
            """
            INSERT INTO work_experiences (
                id, user_id, resume_id, company, job_title, location, start_date, end_date,
                is_current, description, achievements_json, tech_stack_json, position, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_id(),
                user_id,
                resume_id,
                item.get("company") or "",
                item.get("jobTitle") or "",
                item.get("location") or "",
                item.get("startDate") or "",
                item.get("endDate") or "",
                1 if item.get("isCurrent") else 0,
                item.get("description") or "",
                json.dumps(item.get("achievements") or [], ensure_ascii=False),
                json.dumps(item.get("techStack") or [], ensure_ascii=False),
                position,
                now,
                now,
            ),
        )
    for position, item in enumerate(data.get("education") or []):
        conn.execute(
            """
            INSERT INTO education_experiences (
                id, user_id, resume_id, institution, degree, field_of_study, location,
                start_date, end_date, description, position, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_id(),
                user_id,
                resume_id,
                item.get("institution") or "",
                item.get("degree") or "",
                item.get("fieldOfStudy") or "",
                item.get("location") or "",
                item.get("startDate") or "",
                item.get("endDate") or "",
                item.get("description") or "",
                position,
                now,
                now,
            ),
        )
    for position, item in enumerate(data.get("skillGroups") or []):
        conn.execute(
            "INSERT INTO skill_groups (id, user_id, resume_id, name, skills_json, position, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (new_id(), user_id, resume_id, item.get("name") or "", json.dumps(item.get("skills") or [], ensure_ascii=False), position, now, now),
        )
    for position, item in enumerate(data.get("projects") or []):
        conn.execute(
            """
            INSERT INTO project_experiences (
                id, user_id, resume_id, name, role, description, achievements_json,
                tech_stack_json, url, position, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_id(),
                user_id,
                resume_id,
                item.get("name") or "",
                item.get("role") or "",
                item.get("description") or "",
                json.dumps(item.get("achievements") or [], ensure_ascii=False),
                json.dumps(item.get("techStack") or [], ensure_ascii=False),
                item.get("url") or "",
                position,
                now,
                now,
            ),
        )
    for position, item in enumerate(data.get("certifications") or []):
        conn.execute(
            """
            INSERT INTO certifications (
                id, user_id, resume_id, name, issuer, issue_date, expiry_date,
                credential_url, position, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_id(),
                user_id,
                resume_id,
                item.get("name") or "",
                item.get("issuer") or "",
                item.get("issueDate") or "",
                item.get("expiryDate") or "",
                item.get("credentialUrl") or "",
                position,
                now,
                now,
            ),
        )
    conn.execute("UPDATE resume_imports SET status = 'Confirmed', parsed_json = ?, updated_at = ? WHERE id = ? AND user_id = ?", (json.dumps(data, ensure_ascii=False), now, import_id, user_id))
    return row_to_dict(conn.execute("SELECT * FROM resumes WHERE id = ? AND user_id = ?", (resume_id, user_id)).fetchone()) or {}


def sync_structured_resume_rows(conn: PgConnection, user_id: str, resume_id: str, raw: dict[str, Any]) -> dict[str, Any]:
    data = normalize_resume_import_data(raw)
    now = utc_now()
    existing_profile = conn.execute(
        "SELECT import_id, created_at FROM resume_profiles WHERE resume_id = ? AND user_id = ? ORDER BY created_at LIMIT 1",
        (resume_id, user_id),
    ).fetchone()
    import_id = existing_profile["import_id"] if existing_profile else None
    created_at = existing_profile["created_at"] if existing_profile else now

    for table in ("resume_profiles", "work_experiences", "education_experiences", "skill_groups", "project_experiences", "certifications"):
        conn.execute(f"DELETE FROM {table} WHERE resume_id = ? AND user_id = ?", (resume_id, user_id))

    basic = data["basicInfo"]
    conn.execute(
        """
        INSERT INTO resume_profiles (
            id, user_id, resume_id, import_id, full_name, email, phone, location,
            linked_in_url, github_url, portfolio_url, professional_title, summary, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            new_id(), user_id, resume_id, import_id, basic.get("fullName") or "", basic.get("email") or "",
            basic.get("phone") or "", basic.get("location") or "", basic.get("linkedInUrl") or "",
            basic.get("githubUrl") or "", basic.get("portfolioUrl") or "", basic.get("professionalTitle") or "",
            data.get("summary") or "", created_at, now,
        ),
    )
    conn.execute(
        """
        UPDATE user_profiles SET current_title = ?, target_locations_json = ?, core_skills_json = ?,
            career_story = ?, updated_at = ? WHERE user_id = ?
        """,
        (
            basic.get("professionalTitle") or "",
            json.dumps([basic.get("location")] if basic.get("location") else [], ensure_ascii=False),
            json.dumps([skill for group in data.get("skillGroups") or [] for skill in group.get("skills") or []], ensure_ascii=False),
            data.get("summary") or "",
            now,
            user_id,
        ),
    )

    for position, item in enumerate(data.get("workExperiences") or []):
        conn.execute(
            """
            INSERT INTO work_experiences (
                id, user_id, resume_id, company, job_title, location, start_date, end_date,
                is_current, description, achievements_json, tech_stack_json, position, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_id(), user_id, resume_id, item.get("company") or "", item.get("jobTitle") or "",
                item.get("location") or "", item.get("startDate") or "", item.get("endDate") or "",
                1 if item.get("isCurrent") else 0, item.get("description") or "",
                json.dumps(item.get("achievements") or [], ensure_ascii=False),
                json.dumps(item.get("techStack") or [], ensure_ascii=False), position, now, now,
            ),
        )
    for position, item in enumerate(data.get("education") or []):
        conn.execute(
            """
            INSERT INTO education_experiences (
                id, user_id, resume_id, institution, degree, field_of_study, location,
                start_date, end_date, description, position, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_id(), user_id, resume_id, item.get("institution") or "", item.get("degree") or "",
                item.get("fieldOfStudy") or "", item.get("location") or "", item.get("startDate") or "",
                item.get("endDate") or "", item.get("description") or "", position, now, now,
            ),
        )
    for position, item in enumerate(data.get("skillGroups") or []):
        conn.execute(
            "INSERT INTO skill_groups (id, user_id, resume_id, name, skills_json, position, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (new_id(), user_id, resume_id, item.get("name") or "", json.dumps(item.get("skills") or [], ensure_ascii=False), position, now, now),
        )
    for position, item in enumerate(data.get("projects") or []):
        conn.execute(
            """
            INSERT INTO project_experiences (
                id, user_id, resume_id, name, role, description, achievements_json,
                tech_stack_json, url, position, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_id(), user_id, resume_id, item.get("name") or "", item.get("role") or "",
                item.get("description") or "", json.dumps(item.get("achievements") or [], ensure_ascii=False),
                json.dumps(item.get("techStack") or [], ensure_ascii=False), item.get("url") or "", position, now, now,
            ),
        )
    for position, item in enumerate(data.get("certifications") or []):
        conn.execute(
            """
            INSERT INTO certifications (
                id, user_id, resume_id, name, issuer, issue_date, expiry_date,
                credential_url, position, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_id(), user_id, resume_id, item.get("name") or "", item.get("issuer") or "",
                item.get("issueDate") or "", item.get("expiryDate") or "", item.get("credentialUrl") or "",
                position, now, now,
            ),
        )
    return data


def load_resume_template(template_key: str) -> dict[str, Any]:
    template_dir = TEMPLATES_ROOT / template_key
    manifest_path = template_dir / "template.json"
    html_path = template_dir / "template.html"
    style_path = template_dir / "style.css"
    if not manifest_path.exists() or not html_path.exists() or not style_path.exists():
        raise ValueError(f"Resume template not found: {template_key}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    return {
        "manifest": manifest,
        "html": html_path.read_text(encoding="utf-8"),
        "style": style_path.read_text(encoding="utf-8"),
    }


def parse_json_list(raw: str | None) -> list[str]:
    try:
        value = json.loads(raw or "[]")
        return [str(item) for item in value] if isinstance(value, list) else []
    except json.JSONDecodeError:
        return []


def split_markdown_sections(markdown: str) -> dict[str, str]:
    sections: dict[str, list[str]] = {"body": []}
    current = "body"
    for line in markdown.splitlines():
        match = re.match(r"^\s{0,3}#{1,3}\s+(.+?)\s*$", line)
        if match:
            title = re.sub(r"[^a-z0-9]+", "-", match.group(1).strip().lower()).strip("-")
            current = title
            sections.setdefault(current, [])
            continue
        sections.setdefault(current, []).append(line)
    return {key: "\n".join(value).strip() for key, value in sections.items()}


def lines_from_text(text: str) -> list[str]:
    items: list[str] = []
    for line in text.splitlines():
        clean = re.sub(r"^\s*[-*]\s+", "", line).strip()
        if clean:
            items.append(clean)
    return items


def parse_resume_content(content: str) -> dict[str, Any]:
    stripped = (content or "").strip()
    if stripped.startswith("{"):
        try:
            parsed = json.loads(stripped)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
    sections = split_markdown_sections(content or "")
    summary = (
        sections.get("professional-summary")
        or sections.get("summary")
        or sections.get("profile")
        or sections.get("body")
        or ""
    )
    skills_text = sections.get("technical-skills") or sections.get("skills") or ""
    experience_text = sections.get("work-experience") or sections.get("experience") or ""
    projects_text = sections.get("projects") or ""
    education_text = sections.get("education") or ""
    certifications_text = sections.get("certifications") or sections.get("certificates") or ""
    return {
        "summary": " ".join(lines_from_text(summary)),
        "skills": lines_from_text(skills_text),
        "workExperience": [{"title": "Experience", "bullets": lines_from_text(experience_text)}] if experience_text else [],
        "projects": [{"name": "Projects", "bullets": lines_from_text(projects_text)}] if projects_text else [],
        "education": lines_from_text(education_text),
        "certifications": lines_from_text(certifications_text),
    }


def normalize_resume_data(conn: PgConnection, user_id: str, resume_id: str | None, job_id: str | None = None) -> dict[str, Any]:
    if resume_id:
        resume = row_to_dict(conn.execute("SELECT * FROM resumes WHERE id = ? AND user_id = ?", (resume_id, user_id)).fetchone())
    else:
        resume = row_to_dict(
            conn.execute(
                "SELECT * FROM resumes WHERE user_id = ? ORDER BY is_default DESC, updated_at DESC LIMIT 1",
                (user_id,),
            ).fetchone()
        )
    if not resume:
        raise ValueError("Resume not found")
    user = row_to_dict(conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()) or {}
    profile = row_to_dict(conn.execute("SELECT * FROM user_profiles WHERE user_id = ?", (user_id,)).fetchone()) or {}
    job = row_to_dict(conn.execute("SELECT * FROM jobs WHERE id = ? AND user_id = ?", (job_id, user_id)).fetchone()) if job_id else None
    parsed = parse_resume_content(resume.get("content_markdown") or "")
    basic = parsed.get("basicInfo") if isinstance(parsed.get("basicInfo"), dict) else {}
    skills = parsed.get("skills") if isinstance(parsed.get("skills"), list) else []
    if not skills and isinstance(parsed.get("skillGroups"), list):
        skills = [skill for group in parsed.get("skillGroups") or [] if isinstance(group, dict) for skill in group.get("skills") or []]
    profile_skills = parse_json_list(profile.get("core_skills_json"))
    target_locations = parse_json_list(profile.get("target_locations_json"))
    summary = parsed.get("summary") or parsed.get("professionalSummary") or profile.get("career_story") or profile.get("job_search_goal") or ""
    work_items = []
    if isinstance(parsed.get("workExperience"), list):
        work_items = parsed.get("workExperience")
    elif isinstance(parsed.get("workExperiences"), list):
        work_items = parsed.get("workExperiences")
    project_items = parsed.get("projects") if isinstance(parsed.get("projects"), list) else []
    education = parsed.get("education") if isinstance(parsed.get("education"), list) else []
    certifications = parsed.get("certifications") if isinstance(parsed.get("certifications"), list) else []
    links = basic.get("links") if isinstance(basic.get("links"), list) else []
    links = [*links, basic.get("linkedInUrl"), basic.get("githubUrl"), basic.get("portfolioUrl")]
    return {
        "resume": resume,
        "job": job,
        "basicInfo": {
            "name": basic.get("name") or basic.get("fullName") or user.get("display_name") or user.get("email") or "Candidate",
            "title": basic.get("title") or basic.get("professionalTitle") or profile.get("current_title") or (job or {}).get("title") or "",
            "email": basic.get("email") or user.get("email") or "",
            "phone": basic.get("phone") or "",
            "location": basic.get("location") or (target_locations[0] if target_locations else ""),
            "links": [str(link) for link in links if link],
        },
        "professionalSummary": summary,
        "technicalSkills": [str(item) for item in (skills or profile_skills)],
        "workExperience": work_items,
        "projects": project_items,
        "education": education,
        "certifications": certifications,
    }


def esc(value: Any) -> str:
    return html_lib.escape(str(value or ""), quote=True)


def format_resume_dict_line(item: dict[str, Any]) -> str:
    if item.get("institution") or item.get("degree"):
        return " | ".join(
            part
            for part in [
                item.get("degree"),
                item.get("fieldOfStudy"),
                item.get("institution"),
                item.get("location"),
                " - ".join(part for part in [item.get("startDate"), item.get("endDate")] if part),
                item.get("description"),
            ]
            if part
        )
    if item.get("issuer") or item.get("credentialUrl"):
        return " | ".join(
            part for part in [item.get("name"), item.get("issuer"), item.get("issueDate"), item.get("expiryDate"), item.get("credentialUrl")] if part
        )
    return " | ".join(str(value) for value in item.values() if isinstance(value, str) and value.strip())


def render_bullets(items: list[Any]) -> str:
    bullets = [item if isinstance(item, str) else format_resume_dict_line(item) if isinstance(item, dict) else "" for item in items]
    bullets = [esc(item) for item in bullets if str(item or "").strip()]
    return f"<ul class=\"resume-list\">{''.join(f'<li>{item}</li>' for item in bullets)}</ul>" if bullets else ""


def render_item_list(items: list[Any], kind: str) -> str:
    html_parts: list[str] = []
    for item in items:
        if isinstance(item, str):
            html_parts.append(f"<div class=\"resume-item\"><p>{esc(item)}</p></div>")
            continue
        title = item.get("title") or item.get("jobTitle") or item.get("role") or item.get("name") or kind
        org = item.get("company") or item.get("organisation") or item.get("organization") or ""
        dates = item.get("dates") or item.get("period") or " - ".join(part for part in [item.get("startDate"), item.get("endDate") or ("Present" if item.get("isCurrent") else "")] if part)
        location = item.get("location") or ""
        meta = " | ".join(part for part in [org, location] if part)
        bullets = item.get("bullets") if isinstance(item.get("bullets"), list) else []
        if not bullets and isinstance(item.get("achievements"), list):
            bullets = item.get("achievements")
        if item.get("description"):
            bullets = [item.get("description"), *bullets]
        if item.get("techStack"):
            bullets = [*bullets, f"Tech: {', '.join(item.get('techStack') or [])}"]
        html_parts.append(
            "<div class=\"resume-item\">"
            f"<div class=\"resume-item-title\"><span>{esc(title)}</span><span>{esc(dates)}</span></div>"
            f"{f'<div class=\"resume-item-meta\">{esc(meta)}</div>' if meta else ''}"
            f"{render_bullets(bullets)}"
            "</div>"
        )
    return "".join(html_parts)


def render_resume_html(data: dict[str, Any], template_key: str) -> str:
    template = load_resume_template(template_key)
    basic = data["basicInfo"]
    contact_parts = [basic.get("email"), basic.get("phone"), basic.get("location"), *basic.get("links", [])]
    contact = " | ".join(esc(part) for part in contact_parts if part)
    skills = data.get("technicalSkills") or []
    skill_lines = ""
    if skills:
        skill_lines = "<p class=\"skills-line\"><span class=\"skills-label\">Core skills:</span> " + esc(", ".join(skills)) + "</p>"
    body = f"""
<main class="resume-page">
  <header class="resume-header">
    <h1 class="resume-name">{esc(basic.get("name"))}</h1>
    {f'<div class="resume-contact">{contact}</div>' if contact else ''}
    {f'<div class="resume-contact">{esc(basic.get("title"))}</div>' if basic.get("title") else ''}
  </header>
  <section class="resume-section">
    <h2>Professional Summary</h2>
    <p>{esc(data.get("professionalSummary"))}</p>
  </section>
  <section class="resume-section">
    <h2>Technical Skills</h2>
    {skill_lines or '<p>Available on request.</p>'}
  </section>
  <section class="resume-section">
    <h2>Work Experience</h2>
    {render_item_list(data.get("workExperience") or [], "Experience") or '<p>Work experience details available on request.</p>'}
  </section>
  <section class="resume-section">
    <h2>Projects</h2>
    {render_item_list(data.get("projects") or [], "Project") or '<p>Project details available on request.</p>'}
  </section>
  <section class="resume-section">
    <h2>Education</h2>
    {render_bullets(data.get("education") or []) or '<p>Education details available on request.</p>'}
  </section>
  <section class="resume-section">
    <h2>Certifications</h2>
    {render_bullets(data.get("certifications") or []) or '<p>Certifications available on request.</p>'}
  </section>
</main>
"""
    title = f"{basic.get('name') or 'Candidate'} - Resume"
    return template["html"].replace("{{title}}", esc(title)).replace("{{style}}", template["style"]).replace("{{body}}", body)


def plain_text(value: Any) -> str:
    return re.sub(r"<[^>]+>", "", str(value or "")).strip()


def paragraph(text: str, style: ParagraphStyle) -> Paragraph:
    return Paragraph(esc(plain_text(text)).replace("\n", "<br/>"), style)


def build_pdf_story(data: dict[str, Any]) -> list[Any]:
    styles = getSampleStyleSheet()
    normal = ParagraphStyle("ResumeNormal", parent=styles["Normal"], fontName="Helvetica", fontSize=9.5, leading=12, spaceAfter=3)
    name_style = ParagraphStyle("ResumeName", parent=styles["Heading1"], fontName="Helvetica-Bold", fontSize=18, leading=21, spaceAfter=3, textColor=colors.black)
    heading = ParagraphStyle("ResumeHeading", parent=styles["Heading2"], fontName="Helvetica-Bold", fontSize=10.5, leading=13, spaceBefore=7, spaceAfter=3, textColor=colors.black)
    item_title = ParagraphStyle("ResumeItemTitle", parent=normal, fontName="Helvetica-Bold", spaceBefore=3)
    basic = data["basicInfo"]
    contact_parts = [basic.get("email"), basic.get("phone"), basic.get("location"), *basic.get("links", [])]
    story: list[Any] = [
        paragraph(basic.get("name") or "Candidate", name_style),
        paragraph(" | ".join(str(part) for part in contact_parts if part), normal),
    ]
    if basic.get("title"):
        story.append(paragraph(basic["title"], normal))
    story.extend([Spacer(1, 3), HRFlowable(width="100%", thickness=0.6, color=colors.black), Spacer(1, 5)])

    def add_plain_bullets(items: list[Any]) -> None:
        for item in items:
            line = item if isinstance(item, str) else format_resume_dict_line(item) if isinstance(item, dict) else ""
            if line:
                story.append(paragraph(f"- {line}", normal))

    def add_section(title: str, content: Any) -> None:
        story.append(paragraph(title.upper(), heading))
        if isinstance(content, str):
            story.append(paragraph(content or "Available on request.", normal))
        elif isinstance(content, list):
            if not content:
                story.append(paragraph("Available on request.", normal))
            else:
                add_plain_bullets(content)

    add_section("Professional Summary", data.get("professionalSummary") or "")
    add_section("Technical Skills", [", ".join(data.get("technicalSkills") or [])] if data.get("technicalSkills") else [])
    story.append(paragraph("WORK EXPERIENCE", heading))
    work = data.get("workExperience") or []
    if work:
        for item in work:
            if isinstance(item, str):
                story.append(paragraph(item, normal))
                continue
            title = item.get("title") or item.get("jobTitle") or item.get("role") or "Experience"
            company = item.get("company") or ""
            dates = item.get("dates") or item.get("period") or " - ".join(part for part in [item.get("startDate"), item.get("endDate") or ("Present" if item.get("isCurrent") else "")] if part)
            story.append(paragraph(" | ".join(part for part in [title, company, dates] if part), item_title))
            bullets = item.get("bullets") if isinstance(item.get("bullets"), list) else []
            if not bullets and isinstance(item.get("achievements"), list):
                bullets = item.get("achievements")
            if item.get("description"):
                bullets = [item.get("description"), *bullets]
            if item.get("techStack"):
                bullets = [*bullets, f"Tech: {', '.join(item.get('techStack') or [])}"]
            if bullets:
                add_plain_bullets(bullets)
    else:
        story.append(paragraph("Work experience details available on request.", normal))
    story.append(paragraph("PROJECTS", heading))
    projects = data.get("projects") or []
    if projects:
        for item in projects:
            if isinstance(item, str):
                story.append(paragraph(item, normal))
                continue
            story.append(paragraph(item.get("name") or item.get("title") or "Project", item_title))
            bullets = item.get("bullets") if isinstance(item.get("bullets"), list) else []
            if not bullets and isinstance(item.get("achievements"), list):
                bullets = item.get("achievements")
            if item.get("description"):
                bullets = [item.get("description"), *bullets]
            if item.get("techStack"):
                bullets = [*bullets, f"Tech: {', '.join(item.get('techStack') or [])}"]
            if bullets:
                add_plain_bullets(bullets)
    else:
        story.append(paragraph("Project details available on request.", normal))
    add_section("Education", data.get("education") or [])
    add_section("Certifications", data.get("certifications") or [])
    return story


def export_resume_pdf(data: dict[str, Any], output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=A4,
        rightMargin=17 * mm,
        leftMargin=17 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=f"{data['basicInfo'].get('name') or 'Candidate'} Resume",
        author=data["basicInfo"].get("name") or "",
    )
    doc.build(build_pdf_story(data))


def generate_resume_document(conn: PgConnection, user_id: str, body: dict[str, Any]) -> dict[str, Any]:
    template_key = body.get("templateKey") or "nz-ats-classic"
    output_format = body.get("outputFormat") or "html"
    if template_key != "nz-ats-classic":
        raise ValueError("Only nz-ats-classic is currently supported")
    if output_format not in {"html", "pdf"}:
        raise ValueError("outputFormat must be html or pdf")
    resume_id = body.get("resumeId") or body.get("resume_id")
    job_id = body.get("jobId") or body.get("job_id")
    data = normalize_resume_data(conn, user_id, resume_id, job_id)
    html = render_resume_html(data, template_key)
    generated_id = new_id()
    pdf_path = ""
    pdf_url = ""
    if output_format == "pdf":
        pdf_file = GENERATED_RESUME_ROOT / f"{generated_id}.pdf"
        export_resume_pdf(data, pdf_file)
        pdf_path = str(pdf_file)
        pdf_url = f"/generated-resumes/{generated_id}.pdf"
    now = utc_now()
    conn.execute(
        """
        INSERT INTO generated_resumes (
            id, user_id, resume_id, job_id, template_key, output_format,
            rendered_html, pdf_path, pdf_url, status, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'Generated', ?, ?)
        """,
        (
            generated_id,
            user_id,
            data["resume"]["id"],
            job_id,
            template_key,
            output_format,
            html,
            pdf_path,
            pdf_url,
            now,
            now,
        ),
    )
    return {"generatedResumeId": generated_id, "html": html, "pdfUrl": pdf_url}


class Handler(SimpleHTTPRequestHandler):
    server_version = "CareerDashboardMVP/0.1"

    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stderr.write("[%s] %s\n" % (self.log_date_time_string(), fmt % args))

    def send_json(self, data: Any, status: int = 200) -> None:
        raw = json_dumps(data)
        self.send_response(status)
        self.send_header("content-type", "application/json; charset=utf-8")
        self.send_header("access-control-allow-origin", "*")
        self.send_header("access-control-allow-headers", "content-type, authorization")
        self.send_header("access-control-allow-methods", "GET, POST, PUT, DELETE, OPTIONS")
        self.send_header("content-length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def send_error_json(self, message: str, status: int = 400) -> None:
        self.send_json({"error": message}, status)

    def do_OPTIONS(self) -> None:
        self.send_json({"ok": True})

    def do_GET(self) -> None:
        try:
            if self.path.startswith("/api/"):
                return self.handle_api("GET")
            if self.path.startswith("/generated-resumes/"):
                return self.serve_generated_resume()
            return self.serve_static()
        except Exception as exc:
            traceback.print_exc()
            self.send_error_json(str(exc), 500)

    def do_POST(self) -> None:
        try:
            return self.handle_api("POST")
        except Exception as exc:
            traceback.print_exc()
            self.send_error_json(str(exc), 500)

    def do_PUT(self) -> None:
        try:
            return self.handle_api("PUT")
        except Exception as exc:
            traceback.print_exc()
            self.send_error_json(str(exc), 500)

    def do_DELETE(self) -> None:
        try:
            return self.handle_api("DELETE")
        except Exception as exc:
            traceback.print_exc()
            self.send_error_json(str(exc), 500)

    def serve_static(self) -> None:
        static_root = FRONTEND_DIST_ROOT if FRONTEND_DIST_ROOT.exists() else FRONTEND_ROOT
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if path == "/":
            path = "/index.html"
        target = (static_root / path.lstrip("/")).resolve()
        if not str(target).startswith(str(static_root.resolve())) or not target.exists():
            target = static_root / "index.html"
        content_type = "text/html; charset=utf-8"
        if target.suffix == ".js":
            content_type = "text/javascript; charset=utf-8"
        elif target.suffix == ".css":
            content_type = "text/css; charset=utf-8"
        raw = target.read_bytes()
        self.send_response(200)
        self.send_header("content-type", content_type)
        self.send_header("content-length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def serve_generated_resume(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        name = Path(parsed.path).name
        if not re.fullmatch(r"[a-f0-9-]+\.pdf", name):
            return self.send_error_json("Generated resume not found", 404)
        target = (GENERATED_RESUME_ROOT / name).resolve()
        if not str(target).startswith(str(GENERATED_RESUME_ROOT.resolve())) or not target.exists():
            return self.send_error_json("Generated resume not found", 404)
        raw = target.read_bytes()
        self.send_response(200)
        self.send_header("content-type", "application/pdf")
        self.send_header("content-disposition", f"attachment; filename={name}")
        self.send_header("content-length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def handle_api(self, method: str) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        query = urllib.parse.parse_qs(parsed.query)
        content_type = self.headers.get("content-type") or ""
        is_multipart = content_type.lower().startswith("multipart/form-data")
        body = read_body(self) if method in {"POST", "PUT"} and not is_multipart else {}

        if path == "/api/health" and method == "GET":
            with db() as conn:
                health_settings = get_settings(conn)
                health_settings["ai_api_key"] = ""
                return self.send_json({"ok": True, "database": "PostgreSQL/MyCareerOSDB", "dsn": redact_dsn(POSTGRES_DSN), "settings": health_settings})

        if path == "/api/auth/register" and method == "POST":
            return self.auth_register(body)
        if path == "/api/auth/login" and method == "POST":
            return self.auth_login(body)

        user_id = require_user(self)
        if not user_id:
            return

        with db() as conn:
            if path == "/api/auth/me" and method == "GET":
                return self.auth_me(conn, user_id)
            if path == "/api/settings":
                if method == "GET":
                    return self.send_json(get_settings(conn))
                if method == "PUT":
                    return self.update_settings(conn, body)
            if path == "/api/profile":
                if method == "GET":
                    return self.get_profile(conn, user_id)
                if method == "PUT":
                    return self.update_profile(conn, user_id, body)
            if path == "/api/resume/import/upload" and method == "POST":
                return self.upload_resume_import(conn, user_id)
            if path.startswith("/api/resume/import/"):
                return self.resume_import_route(conn, user_id, method, path, body)
            if path == "/api/resume/generate" and method == "POST":
                return self.send_json(generate_resume_document(conn, user_id, body))
            if path.startswith("/api/resume/generated/") and method == "GET":
                generated_id = path.rsplit("/", 1)[-1]
                row = conn.execute(
                    "SELECT * FROM generated_resumes WHERE id = ? AND user_id = ?",
                    (generated_id, user_id),
                ).fetchone()
                return self.send_json(row_to_dict(row) or {}, 200 if row else 404)
            if path == "/api/career-ops/health" and method == "GET":
                return self.career_ops_health(conn, user_id, run_doctor=query.get("runDoctor") == ["true"])
            if path == "/api/career-ops/sync-profile" and method == "POST":
                return self.sync_profile(conn, user_id)
            if path.startswith("/api/career-ops/sync-resume/") and method == "POST":
                return self.sync_resume(conn, user_id, path.rsplit("/", 1)[-1])
            if path == "/api/career-ops/sync-tracker" and method == "POST":
                return self.send_json(sync_tracker(conn, user_id))
            if path == "/api/career-ops/sync-results" and method == "POST":
                return self.send_json(sync_career_ops_results(conn, user_id))
            if path == "/api/career-ops/runs" and method == "GET":
                rows = conn.execute(
                    "SELECT * FROM career_ops_runs WHERE user_id = ? ORDER BY started_at DESC LIMIT 100", (user_id,)
                ).fetchall()
                return self.send_json(rows_to_list(rows))
            if path.startswith("/api/career-ops/runs/") and method == "GET":
                run_id = path.rsplit("/", 1)[-1]
                row = conn.execute("SELECT * FROM career_ops_runs WHERE id = ? AND user_id = ?", (run_id, user_id)).fetchone()
                return self.send_json(row_to_dict(row) or {}, 200 if row else 404)

            if path == "/api/resumes":
                if method == "GET":
                    rows = conn.execute("SELECT * FROM resumes WHERE user_id = ? ORDER BY updated_at DESC", (user_id,)).fetchall()
                    return self.send_json(rows_to_list(rows))
                if method == "POST":
                    return self.create_resume(conn, user_id, body)
            if path.startswith("/api/resumes/"):
                return self.resume_route(conn, user_id, method, path, body)

            if path == "/api/cover-letter-templates":
                if method == "GET":
                    rows = conn.execute(
                        "SELECT * FROM cover_letter_templates WHERE user_id = ? ORDER BY is_default DESC, updated_at DESC",
                        (user_id,),
                    ).fetchall()
                    return self.send_json(rows_to_list(rows))
                if method == "POST":
                    return self.create_cover_template(conn, user_id, body)
            if path.startswith("/api/cover-letter-templates/"):
                return self.cover_template_route(conn, user_id, method, path, body)

            if path == "/api/job-search/generate-url" and method == "POST":
                return self.send_json(
                    {"url": generate_search_url(body.get("source", ""), body.get("keywords", ""), body.get("location", ""))}
                )
            if path == "/api/job-search/analyze-url" and method == "POST":
                try:
                    return self.send_json(analyze_job_url(conn, body.get("url") or body.get("sourceUrl") or ""))
                except ValueError as exc:
                    return self.send_error_json(str(exc), 400)
            if path == "/api/job-search/import-single" and method == "POST":
                return self.create_job(conn, user_id, body)
            if path == "/api/job-search/import-text" and method == "POST":
                return self.create_job(conn, user_id, {**body, "source": body.get("source") or "Manual"})
            if path == "/api/job-search/import-from-career-ops-tracker" and method == "POST":
                return self.send_json(sync_tracker(conn, user_id))

            if path == "/api/jobs":
                if method == "GET":
                    rows = conn.execute(
                        "SELECT * FROM jobs WHERE user_id = ? ORDER BY match_score DESC, updated_at DESC", (user_id,)
                    ).fetchall()
                    return self.send_json(rows_to_list(rows))
                if method == "POST":
                    return self.create_job(conn, user_id, body)
            if path.startswith("/api/jobs/batch-") and method == "POST":
                return self.batch_route(conn, user_id, path, body)
            if path.startswith("/api/jobs/"):
                return self.job_route(conn, user_id, method, path, body)

            if path.startswith("/api/materials/"):
                return self.material_route(conn, user_id, method, path, body)
            if path == "/api/dashboard/summary" and method == "GET":
                return self.dashboard(conn, user_id)

        self.send_error_json(f"No route for {method} {path}", 404)

    def auth_register(self, body: dict[str, Any]) -> None:
        email = (body.get("email") or "").strip().lower()
        password = body.get("password") or ""
        display = (body.get("displayName") or email.split("@")[0]).strip()
        if not email or not password:
            return self.send_error_json("Email and password are required", 400)
        user_id = new_id()
        now = utc_now()
        try:
            with db() as conn:
                conn.execute(
                    """
                    INSERT INTO users (id, email, password_hash, display_name, preferred_language, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (user_id, email, hash_password(password), display, body.get("preferredLanguage") or "zh-CN", now, now),
                )
                conn.execute(
                    "INSERT INTO user_profiles (id, user_id, updated_at) VALUES (?, ?, ?)",
                    (new_id(), user_id, now),
                )
        except pg_errors.UniqueViolation:
            return self.send_error_json("Email is already registered", 409)
        self.send_json({"token": create_token(user_id), "user": {"id": user_id, "email": email, "display_name": display}})

    def auth_login(self, body: dict[str, Any]) -> None:
        email = (body.get("email") or "").strip().lower()
        password = body.get("password") or ""
        with db() as conn:
            user = row_to_dict(conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone())
        if not user or not verify_password(password, user["password_hash"]):
            return self.send_error_json("Invalid email or password", 401)
        self.send_json({"token": create_token(user["id"]), "user": user})

    def auth_me(self, conn: PgConnection, user_id: str) -> None:
        user = row_to_dict(conn.execute("SELECT id, email, display_name, preferred_language, created_at, updated_at FROM users WHERE id = ?", (user_id,)).fetchone())
        profile = row_to_dict(conn.execute("SELECT * FROM user_profiles WHERE user_id = ?", (user_id,)).fetchone())
        self.send_json({"user": user, "profile": profile})

    def update_settings(self, conn: PgConnection, body: dict[str, Any]) -> None:
        current = get_settings(conn)
        data = {**current, **body, "updated_at": utc_now()}
        if not body.get("ai_api_key") and current.get("ai_api_key"):
            data["ai_api_key"] = current["ai_api_key"]
        conn.execute(
            """
            UPDATE settings SET career_ops_root_path = ?, cli_command = ?, node_command = ?,
                npm_command = ?, default_cv_path = ?, profile_path = ?, tracker_path = ?,
                reports_path = ?, output_path = ?, ai_provider = ?, ai_api_base = ?,
                ai_api_key = ?, ai_model = ?, ai_job_match_model = ?,
                ai_jd_translation_model = ?, ai_job_url_model = ?, ai_resume_parser_model = ?,
                cli_arguments = ?, updated_at = ?
            WHERE id = 1
            """,
            (
                data["career_ops_root_path"],
                data["cli_command"],
                data["node_command"],
                data["npm_command"],
                data["default_cv_path"],
                data["profile_path"],
                data["tracker_path"],
                data["reports_path"],
                data["output_path"],
                data["ai_provider"],
                data["ai_api_base"],
                data["ai_api_key"],
                data["ai_model"],
                data.get("ai_job_match_model") or "",
                data.get("ai_jd_translation_model") or "",
                data.get("ai_job_url_model") or "",
                data.get("ai_resume_parser_model") or "",
                data["cli_arguments"],
                data["updated_at"],
            ),
        )
        self.send_json(get_settings(conn))

    def get_profile(self, conn: PgConnection, user_id: str) -> None:
        profile = row_to_dict(conn.execute("SELECT * FROM user_profiles WHERE user_id = ?", (user_id,)).fetchone())
        self.send_json(profile or {})

    def update_profile(self, conn: PgConnection, user_id: str, body: dict[str, Any]) -> None:
        user_fields = []
        user_values: list[Any] = []
        if "display_name" in body or "displayName" in body:
            user_fields.append("display_name = ?")
            user_values.append(body.get("display_name") or body.get("displayName") or "")
        if "preferred_language" in body or "preferredLanguage" in body:
            user_fields.append("preferred_language = ?")
            user_values.append(body.get("preferred_language") or body.get("preferredLanguage") or "zh-CN")
        if user_fields:
            user_values.extend([utc_now(), user_id])
            conn.execute(f"UPDATE users SET {', '.join(user_fields)}, updated_at = ? WHERE id = ?", user_values)

        def j(key: str) -> str:
            value = body.get(key)
            if isinstance(value, str):
                return value
            return json.dumps(value or [], ensure_ascii=False)

        conn.execute(
            """
            UPDATE user_profiles SET current_title = ?, target_titles_json = ?,
                target_locations_json = ?, core_skills_json = ?, career_story = ?,
                strengths = ?, weaknesses = ?, avoid_roles = ?, job_search_goal = ?,
                updated_at = ?
            WHERE user_id = ?
            """,
            (
                body.get("current_title") or body.get("currentTitle") or "",
                j("target_titles_json") if "target_titles_json" in body else j("targetTitles"),
                j("target_locations_json") if "target_locations_json" in body else j("targetLocations"),
                j("core_skills_json") if "core_skills_json" in body else j("coreSkills"),
                body.get("career_story") or body.get("careerStory") or "",
                body.get("strengths") or "",
                body.get("weaknesses") or "",
                body.get("avoid_roles") or body.get("avoidRoles") or "",
                body.get("job_search_goal") or body.get("jobSearchGoal") or "",
                utc_now(),
                user_id,
            ),
        )
        self.auth_me(conn, user_id)

    def resume_import_payload(self, conn: PgConnection, user_id: str, row: PgRow | dict[str, Any] | None) -> dict[str, Any]:
        data = row_to_dict(row) if isinstance(row, PgRow) else row
        if not data:
            return {}
        try:
            parsed_json = json.loads(data.get("parsed_json") or "{}")
        except json.JSONDecodeError:
            parsed_json = empty_resume_import_data()
        return {
            "importId": data["id"],
            "fileName": data.get("file_name") or "",
            "fileType": data.get("file_type") or "",
            "mimeType": data.get("mime_type") or "",
            "status": data.get("status") or "",
            "errorMessage": data.get("error_message") or "",
            "extractedText": data.get("extracted_text") or "",
            "parsedJson": normalize_resume_import_data(parsed_json),
            "hasExistingResumeData": has_existing_resume_data(conn, user_id),
            "createdAt": data.get("created_at") or "",
            "updatedAt": data.get("updated_at") or "",
        }

    def upload_resume_import(self, conn: PgConnection, user_id: str) -> None:
        import_id = new_id()
        now = utc_now()
        try:
            file_name, mime_type, raw = parse_multipart_upload(self)
            extracted_text, file_type = extract_resume_text(file_name, raw)
            parsed_json, parser_mode = parse_resume_import_text(conn, extracted_text)
            user_dir = RESUME_IMPORT_ROOT / user_id
            user_dir.mkdir(parents=True, exist_ok=True)
            source_path = user_dir / f"{import_id}-{Path(file_name).name}"
            source_path.write_bytes(raw)
            conn.execute(
                """
                INSERT INTO resume_imports (
                    id, user_id, file_name, file_type, mime_type, status, source_path,
                    extracted_text, parsed_json, error_message, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'Parsed', ?, ?, ?, ?, ?, ?)
                """,
                (
                    import_id,
                    user_id,
                    file_name,
                    file_type,
                    mime_type,
                    str(source_path),
                    extracted_text,
                    json.dumps(parsed_json, ensure_ascii=False),
                    f"Parsed with {parser_mode} parser.",
                    now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM resume_imports WHERE id = ? AND user_id = ?", (import_id, user_id)).fetchone()
            return self.send_json(self.resume_import_payload(conn, user_id, row), 201)
        except ValueError as exc:
            return self.send_error_json(str(exc), 400)

    def resume_import_route(self, conn: PgConnection, user_id: str, method: str, path: str, body: dict[str, Any]) -> None:
        parts = path.split("/")
        if len(parts) < 5:
            return self.send_error_json("Resume import id is required", 404)
        import_id = parts[4]
        row = conn.execute("SELECT * FROM resume_imports WHERE id = ? AND user_id = ?", (import_id, user_id)).fetchone()
        if not row:
            return self.send_error_json("Resume import not found", 404)
        if len(parts) == 5 and method == "GET":
            return self.send_json(self.resume_import_payload(conn, user_id, row))
        if len(parts) == 5 and method == "DELETE":
            conn.execute("UPDATE resume_imports SET status = 'Canceled', updated_at = ? WHERE id = ? AND user_id = ?", (utc_now(), import_id, user_id))
            return self.send_json({"ok": True, "status": "Canceled"})
        if len(parts) == 6 and parts[5] == "confirm" and method == "POST":
            try:
                current = row_to_dict(row) or {}
                parsed = body.get("structuredData") if isinstance(body.get("structuredData"), dict) else json.loads(current.get("parsed_json") or "{}")
                resume = save_imported_resume(conn, user_id, import_id, parsed, bool(body.get("replaceExisting")))
                return self.send_json({"ok": True, "resume": resume, "resumeId": resume.get("id")})
            except PermissionError as exc:
                return self.send_error_json(str(exc), 409)
        self.send_error_json("Unsupported resume import route", 404)

    def career_ops_health(self, conn: PgConnection, user_id: str, run_doctor: bool = False) -> None:
        settings = get_settings(conn)
        paths = settings_paths(conn)
        checks = {
            "rootExists": paths["root"].exists(),
            "packageJsonExists": (paths["root"] / "package.json").exists(),
            "cvExists": paths["cv"].exists(),
            "profileExists": paths["profile"].exists(),
            "trackerExists": paths["tracker"].exists(),
            "reportsExists": paths["reports"].exists(),
            "outputExists": paths["output"].exists(),
            "nodeAvailable": shutil.which(settings["node_command"]) is not None,
            "npmAvailable": shutil.which(settings["npm_command"]) is not None,
            "cliAvailable": shutil.which(settings["cli_command"]) is not None if settings.get("cli_command") else False,
            "aiApiKeyConfigured": bool((settings.get("ai_api_key") or os.environ.get("OPENAI_API_KEY") or "").strip()),
            "playwrightLikelyInstalled": (paths["root"] / "node_modules" / "playwright").exists(),
        }
        doctor = None
        if run_doctor and checks["rootExists"] and checks["npmAvailable"]:
            try:
                result = subprocess.run(
                    [settings["npm_command"], "run", "doctor"],
                    cwd=paths["root"],
                    capture_output=True,
                    text=True,
                    timeout=60,
                    check=False,
                )
                doctor = {"exitCode": result.returncode, "stdout": result.stdout[-4000:], "stderr": result.stderr[-4000:]}
                create_run(
                    conn,
                    user_id,
                    "HealthCheck",
                    "Succeeded" if result.returncode == 0 else "Failed",
                    command=settings["npm_command"],
                    arguments="run doctor",
                    working_directory=str(paths["root"]),
                    stdout=result.stdout[-4000:],
                    stderr=result.stderr[-4000:],
                    error_message="" if result.returncode == 0 else "npm run doctor failed",
                )
            except Exception as exc:
                doctor = {"exitCode": -1, "stdout": "", "stderr": str(exc)}
        configured = checks["rootExists"] and checks["packageJsonExists"]
        self.send_json(
            {
                "configured": configured,
                "message": "Career-Ops is configured." if configured else "Career-Ops is not configured. Please set CareerOps:RootPath in appsettings.",
                "rootPath": str(paths["root"]),
                "checks": checks,
                "doctor": doctor,
            }
        )

    def sync_profile(self, conn: PgConnection, user_id: str) -> None:
        paths = settings_paths(conn)
        user = row_to_dict(conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()) or {}
        profile = row_to_dict(conn.execute("SELECT * FROM user_profiles WHERE user_id = ?", (user_id,)).fetchone()) or {}
        paths["profile"].parent.mkdir(parents=True, exist_ok=True)
        backup = backup_existing(paths["profile"])
        paths["profile"].write_text(build_profile_yaml(profile, user), encoding="utf-8")
        run = create_run(
            conn,
            user_id,
            "SyncProfile",
            "Succeeded",
            working_directory=str(paths["root"]),
            stdout=f"Profile synced to {paths['profile']}",
        )
        self.send_json({"path": str(paths["profile"]), "backup": str(backup) if backup else "", "run": run})

    def sync_resume(self, conn: PgConnection, user_id: str, resume_id: str) -> None:
        resume = row_to_dict(conn.execute("SELECT * FROM resumes WHERE id = ? AND user_id = ?", (resume_id, user_id)).fetchone())
        if not resume:
            return self.send_error_json("Resume not found", 404)
        paths = settings_paths(conn)
        paths["cv"].parent.mkdir(parents=True, exist_ok=True)
        backup = backup_existing(paths["cv"])
        paths["cv"].write_text(resume["content_markdown"], encoding="utf-8")
        now = utc_now()
        conn.execute("UPDATE resumes SET synced_to_career_ops = 1, updated_at = ? WHERE id = ?", (now, resume_id))
        run = create_run(
            conn,
            user_id,
            "SyncResume",
            "Succeeded",
            working_directory=str(paths["root"]),
            stdout=f"Resume synced to {paths['cv']}",
        )
        self.send_json({"path": str(paths["cv"]), "backup": str(backup) if backup else "", "run": run})

    def create_resume(self, conn: PgConnection, user_id: str, body: dict[str, Any]) -> None:
        resume_id = new_id()
        now = utc_now()
        if body.get("is_default") or body.get("isDefault"):
            conn.execute("UPDATE resumes SET is_default = 0 WHERE user_id = ?", (user_id,))
        conn.execute(
            """
            INSERT INTO resumes (id, user_id, name, type, content_markdown, is_default, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                resume_id,
                user_id,
                body.get("name") or "Untitled Resume",
                body.get("type") or "General",
                body.get("content_markdown") or body.get("contentMarkdown") or "",
                1 if (body.get("is_default") or body.get("isDefault")) else 0,
                now,
                now,
            ),
        )
        self.send_json(row_to_dict(conn.execute("SELECT * FROM resumes WHERE id = ?", (resume_id,)).fetchone()), 201)

    def resume_route(self, conn: PgConnection, user_id: str, method: str, path: str, body: dict[str, Any]) -> None:
        parts = path.split("/")
        resume_id = parts[3]
        if len(parts) > 4 and parts[4] == "set-default" and method == "POST":
            conn.execute("UPDATE resumes SET is_default = 0 WHERE user_id = ?", (user_id,))
            conn.execute("UPDATE resumes SET is_default = 1, updated_at = ? WHERE id = ? AND user_id = ?", (utc_now(), resume_id, user_id))
            return self.send_json({"ok": True})
        if len(parts) > 4 and parts[4] == "sync-to-career-ops" and method == "POST":
            return self.sync_resume(conn, user_id, resume_id)
        if method == "GET":
            row = conn.execute("SELECT * FROM resumes WHERE id = ? AND user_id = ?", (resume_id, user_id)).fetchone()
            return self.send_json(row_to_dict(row) or {}, 200 if row else 404)
        if method == "PUT":
            existing = conn.execute("SELECT * FROM resumes WHERE id = ? AND user_id = ?", (resume_id, user_id)).fetchone()
            if not existing:
                return self.send_error_json("Resume not found", 404)
            if body.get("is_default") or body.get("isDefault"):
                conn.execute("UPDATE resumes SET is_default = 0 WHERE user_id = ?", (user_id,))
            structured_data = body.get("structuredData")
            if isinstance(structured_data, dict):
                structured_data = sync_structured_resume_rows(conn, user_id, resume_id, structured_data)
                content = json.dumps(structured_data, ensure_ascii=False, indent=2)
            else:
                content = body.get("content_markdown") or body.get("contentMarkdown") or ""
            conn.execute(
                """
                UPDATE resumes SET name = ?, type = ?, content_markdown = ?, is_default = ?,
                    synced_to_career_ops = 0, updated_at = ?
                WHERE id = ? AND user_id = ?
                """,
                (
                    body.get("name") or "Untitled Resume",
                    body.get("type") or "General",
                    content,
                    1 if (body.get("is_default") or body.get("isDefault")) else 0,
                    utc_now(),
                    resume_id,
                    user_id,
                ),
            )
            row = conn.execute("SELECT * FROM resumes WHERE id = ? AND user_id = ?", (resume_id, user_id)).fetchone()
            return self.send_json(row_to_dict(row) or {})
        if method == "DELETE":
            conn.execute("DELETE FROM resumes WHERE id = ? AND user_id = ?", (resume_id, user_id))
            return self.send_json({"ok": True})
        self.send_error_json("Unsupported resume route", 404)

    def create_cover_template(self, conn: PgConnection, user_id: str, body: dict[str, Any]) -> None:
        template_id = new_id()
        now = utc_now()
        if body.get("is_default") or body.get("isDefault"):
            conn.execute("UPDATE cover_letter_templates SET is_default = 0 WHERE user_id = ?", (user_id,))
        conn.execute(
            """
            INSERT INTO cover_letter_templates (id, user_id, name, content_markdown, is_default, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                template_id,
                user_id,
                body.get("name") or "Default Cover Letter",
                body.get("content_markdown") or body.get("contentMarkdown") or "",
                1 if (body.get("is_default") or body.get("isDefault")) else 0,
                now,
                now,
            ),
        )
        self.send_json(row_to_dict(conn.execute("SELECT * FROM cover_letter_templates WHERE id = ?", (template_id,)).fetchone()), 201)

    def cover_template_route(self, conn: PgConnection, user_id: str, method: str, path: str, body: dict[str, Any]) -> None:
        parts = path.split("/")
        template_id = parts[3]
        if len(parts) > 4 and parts[4] == "set-default" and method == "POST":
            conn.execute("UPDATE cover_letter_templates SET is_default = 0 WHERE user_id = ?", (user_id,))
            conn.execute(
                "UPDATE cover_letter_templates SET is_default = 1, updated_at = ? WHERE id = ? AND user_id = ?",
                (utc_now(), template_id, user_id),
            )
            return self.send_json({"ok": True})
        if method == "PUT":
            if body.get("is_default") or body.get("isDefault"):
                conn.execute("UPDATE cover_letter_templates SET is_default = 0 WHERE user_id = ?", (user_id,))
            conn.execute(
                """
                UPDATE cover_letter_templates SET name = ?, content_markdown = ?,
                    is_default = ?, updated_at = ? WHERE id = ? AND user_id = ?
                """,
                (
                    body.get("name") or "Default Cover Letter",
                    body.get("content_markdown") or body.get("contentMarkdown") or "",
                    1 if (body.get("is_default") or body.get("isDefault")) else 0,
                    utc_now(),
                    template_id,
                    user_id,
                ),
            )
            row = conn.execute("SELECT * FROM cover_letter_templates WHERE id = ? AND user_id = ?", (template_id, user_id)).fetchone()
            return self.send_json(row_to_dict(row) or {})
        if method == "DELETE":
            conn.execute("DELETE FROM cover_letter_templates WHERE id = ? AND user_id = ?", (template_id, user_id))
            return self.send_json({"ok": True})
        self.send_error_json("Unsupported cover template route", 404)

    def create_job(self, conn: PgConnection, user_id: str, body: dict[str, Any]) -> None:
        job_id = new_id()
        now = utc_now()
        conn.execute(
            """
            INSERT INTO jobs (
                id, user_id, source, source_url, apply_url, title, company, location,
                work_mode, salary_text, original_description, status, found_at,
                translation_status, analysis_status, auto_process_requested, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Imported', ?, 'Pending', 'Pending', 1, ?, ?)
            """,
            (
                job_id,
                user_id,
                body.get("source") or "Manual",
                body.get("source_url") or body.get("sourceUrl") or body.get("url") or "",
                body.get("apply_url") or body.get("applyUrl") or body.get("url") or "",
                body.get("title") or "Untitled Job",
                body.get("company") or "",
                body.get("location") or "",
                body.get("work_mode") or body.get("workMode") or "",
                body.get("salary_text") or body.get("salaryText") or "",
                body.get("original_description") or body.get("originalDescription") or body.get("description") or "",
                now,
                now,
                now,
            ),
        )
        job = row_to_dict(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()) or {}
        conn.commit()
        self.send_json(job, 201)
        start_background_job_processing(user_id, job_id)

    def job_route(self, conn: PgConnection, user_id: str, method: str, path: str, body: dict[str, Any]) -> None:
        parts = path.split("/")
        job_id = parts[3]
        action = parts[4] if len(parts) > 4 else ""
        if action == "translate" and method == "POST":
            return self.translate_job(conn, user_id, job_id, body)
        if action == "evaluate-local" and method == "POST":
            job = local_evaluate(conn, user_id, job_id)
            create_run(
                conn,
                user_id,
                "EvaluateJobMatch",
                "Succeeded",
                job_id=job_id,
                command=job.get("evaluation_mode") or "unknown",
                arguments=job.get("evaluation_model") or "",
                stdout=job["match_summary"],
                stderr=job.get("evaluation_warning") or "",
            )
            return self.send_json(job)
        if action == "evaluate-career-ops" and method == "POST":
            prompt = generate_career_ops_prompt(conn, user_id, job_id)
            return self.send_json({"mode": "manualFallback", **prompt})
        if action == "run-career-ops-cli" and method == "POST":
            return self.send_json(run_career_ops_cli(conn, user_id, job_id))
        if action == "generate-career-ops-prompt" and method == "POST":
            return self.send_json(generate_career_ops_prompt(conn, user_id, job_id))
        if action == "sync-career-ops-result" and method == "POST":
            return self.send_json(sync_career_ops_results(conn, user_id, target_job_id=job_id))
        if action == "mark" and method == "POST":
            tag = body.get("tag") or "Unmarked"
            conn.execute("UPDATE jobs SET tag = ?, recommendation = ?, updated_at = ? WHERE id = ? AND user_id = ?", (tag, tag, utc_now(), job_id, user_id))
            row = conn.execute("SELECT * FROM jobs WHERE id = ? AND user_id = ?", (job_id, user_id)).fetchone()
            return self.send_json(row_to_dict(row) or {})
        if action == "status" and method == "POST":
            status = body.get("status") or "Imported"
            applied = utc_now() if status == "Applied" else None
            conn.execute(
                """
                UPDATE jobs SET status = ?, applied_at = COALESCE(?, applied_at), updated_at = ?
                WHERE id = ? AND user_id = ?
                """,
                (status, applied, utc_now(), job_id, user_id),
            )
            row = conn.execute("SELECT * FROM jobs WHERE id = ? AND user_id = ?", (job_id, user_id)).fetchone()
            return self.send_json(row_to_dict(row) or {})
        if action == "generate-cover-career-ops" and method == "POST":
            material = make_cover_letter(conn, user_id, job_id)
            create_run(conn, user_id, "GenerateCoverLetter", "Succeeded", job_id=job_id, stdout="Local fallback cover letter generated")
            return self.send_json(material)
        if action == "generate-tailored-cv-career-ops" and method == "POST":
            return self.generate_tailored_cv(conn, user_id, job_id)
        if action == "materials" and method == "GET":
            rows = conn.execute("SELECT * FROM materials WHERE job_id = ? AND user_id = ? ORDER BY updated_at DESC", (job_id, user_id)).fetchall()
            return self.send_json(rows_to_list(rows))
        if not action:
            if method == "GET":
                row = conn.execute("SELECT * FROM jobs WHERE id = ? AND user_id = ?", (job_id, user_id)).fetchone()
                job = row_to_dict(row)
                if job:
                    report = row_to_dict(
                        conn.execute(
                            """
                            SELECT * FROM career_ops_reports
                            WHERE job_id = ? AND user_id = ?
                            ORDER BY updated_at DESC
                            LIMIT 1
                            """,
                            (job_id, user_id),
                        ).fetchone()
                    )
                    job["latest_career_ops_report"] = report
                return self.send_json(job or {}, 200 if row else 404)
            if method == "PUT":
                return self.update_job(conn, user_id, job_id, body)
            if method == "DELETE":
                conn.execute("DELETE FROM jobs WHERE id = ? AND user_id = ?", (job_id, user_id))
                return self.send_json({"ok": True})
        self.send_error_json("Unsupported job route", 404)

    def update_job(self, conn: PgConnection, user_id: str, job_id: str, body: dict[str, Any]) -> None:
        current = row_to_dict(conn.execute("SELECT * FROM jobs WHERE id = ? AND user_id = ?", (job_id, user_id)).fetchone())
        if not current:
            return self.send_error_json("Job not found", 404)
        data = {**current, **body}
        conn.execute(
            """
            UPDATE jobs SET source = ?, source_url = ?, apply_url = ?, title = ?,
                company = ?, location = ?, work_mode = ?, salary_text = ?,
                original_description = ?, updated_at = ?
            WHERE id = ? AND user_id = ?
            """,
            (
                data.get("source") or "Manual",
                data.get("source_url") or data.get("sourceUrl") or "",
                data.get("apply_url") or data.get("applyUrl") or "",
                data.get("title") or "Untitled Job",
                data.get("company") or "",
                data.get("location") or "",
                data.get("work_mode") or data.get("workMode") or "",
                data.get("salary_text") or data.get("salaryText") or "",
                data.get("original_description") or data.get("originalDescription") or "",
                utc_now(),
                job_id,
                user_id,
            ),
        )
        row = conn.execute("SELECT * FROM jobs WHERE id = ? AND user_id = ?", (job_id, user_id)).fetchone()
        self.send_json(row_to_dict(row) or {})

    def translate_job(self, conn: PgConnection, user_id: str, job_id: str, body: dict[str, Any]) -> None:
        user = row_to_dict(conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()) or {}
        target = body.get("targetLanguage") or user.get("preferred_language") or "zh-CN"
        try:
            self.send_json(translate_job_description(conn, user_id, job_id, target))
        except ValueError as exc:
            self.send_error_json(str(exc), 404)

    def generate_tailored_cv(self, conn: PgConnection, user_id: str, job_id: str) -> None:
        job = row_to_dict(conn.execute("SELECT * FROM jobs WHERE id = ? AND user_id = ?", (job_id, user_id)).fetchone())
        resume = row_to_dict(
            conn.execute(
                "SELECT * FROM resumes WHERE user_id = ? ORDER BY is_default DESC, updated_at DESC LIMIT 1",
                (user_id,),
            ).fetchone()
        )
        if not job:
            return self.send_error_json("Job not found", 404)
        draft = resume["content_markdown"] if resume else ""
        draft += (
            "\n\n## Tailoring Notes\n"
            f"- Target role: {job['title']} at {job['company']}.\n"
            "- Emphasize experiences that match the JD keywords.\n"
            "- Keep final CV in English unless the target role requires another language.\n"
        )
        now = utc_now()
        material_id = new_id()
        conn.execute(
            """
            INSERT INTO materials (
                id, user_id, job_id, resume_id, resume_draft_markdown, ai_notes,
                status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'NeedsReview', ?, ?)
            """,
            (
                material_id,
                user_id,
                job_id,
                resume["id"] if resume else None,
                draft,
                "Local fallback tailored CV notes generated. Run Career-Ops for deep tailoring.",
                now,
                now,
            ),
        )
        create_run(conn, user_id, "GenerateTailoredCv", "Succeeded", job_id=job_id, stdout="Local fallback tailored CV generated")
        self.send_json(row_to_dict(conn.execute("SELECT * FROM materials WHERE id = ?", (material_id,)).fetchone()) or {})

    def batch_route(self, conn: PgConnection, user_id: str, path: str, body: dict[str, Any]) -> None:
        job_ids = body.get("jobIds") or body.get("job_ids") or []
        if not job_ids:
            rows = conn.execute(
                "SELECT id FROM jobs WHERE user_id = ? AND tag = 'MassApply' AND status != 'Applied'",
                (user_id,),
            ).fetchall()
            job_ids = [row["id"] for row in rows]
        results = []
        if path.endswith("batch-generate-cover-career-ops"):
            for job_id in job_ids:
                try:
                    results.append(make_cover_letter(conn, user_id, job_id))
                except Exception as exc:
                    results.append({"jobId": job_id, "error": str(exc)})
            create_run(conn, user_id, "BatchGenerateCoverLetters", "Succeeded", stdout=f"Generated {len(results)} materials")
            return self.send_json({"results": results})
        if path.endswith("batch-evaluate-career-ops"):
            for job_id in job_ids:
                try:
                    results.append(local_evaluate(conn, user_id, job_id))
                except Exception as exc:
                    results.append({"jobId": job_id, "error": str(exc)})
            create_run(conn, user_id, "BatchEvaluate", "Succeeded", stdout=f"Evaluated {len(results)} jobs")
            return self.send_json({"results": results})
        self.send_error_json("Unsupported batch route", 404)

    def material_route(self, conn: PgConnection, user_id: str, method: str, path: str, body: dict[str, Any]) -> None:
        parts = path.split("/")
        material_id = parts[3]
        if len(parts) > 4 and parts[4] == "approve" and method == "POST":
            conn.execute(
                "UPDATE materials SET status = 'Approved', updated_at = ? WHERE id = ? AND user_id = ?",
                (utc_now(), material_id, user_id),
            )
            row = conn.execute("SELECT * FROM materials WHERE id = ? AND user_id = ?", (material_id, user_id)).fetchone()
            return self.send_json(row_to_dict(row) or {})
        if method == "PUT":
            current = row_to_dict(conn.execute("SELECT * FROM materials WHERE id = ? AND user_id = ?", (material_id, user_id)).fetchone())
            if not current:
                return self.send_error_json("Material not found", 404)
            data = {**current, **body}
            conn.execute(
                """
                UPDATE materials SET resume_draft_markdown = ?, cover_letter_draft_markdown = ?,
                    ai_notes = ?, status = ?, updated_at = ? WHERE id = ? AND user_id = ?
                """,
                (
                    data.get("resume_draft_markdown") or data.get("resumeDraftMarkdown") or "",
                    data.get("cover_letter_draft_markdown") or data.get("coverLetterDraftMarkdown") or "",
                    data.get("ai_notes") or data.get("aiNotes") or "",
                    data.get("status") or "Draft",
                    utc_now(),
                    material_id,
                    user_id,
                ),
            )
            row = conn.execute("SELECT * FROM materials WHERE id = ? AND user_id = ?", (material_id, user_id)).fetchone()
            return self.send_json(row_to_dict(row) or {})
        self.send_error_json("Unsupported material route", 404)

    def dashboard(self, conn: PgConnection, user_id: str) -> None:
        counts = {}
        for key, sql in {
            "totalJobs": "SELECT COUNT(*) FROM jobs WHERE user_id = ?",
            "evaluatedJobs": "SELECT COUNT(*) FROM jobs WHERE user_id = ? AND status IN ('Evaluated','ReadyToApply','Applied','Interviewing','Rejected','Offer')",
            "highScoreJobs": "SELECT COUNT(*) FROM jobs WHERE user_id = ? AND match_score >= 75",
            "massApplyJobs": "SELECT COUNT(*) FROM jobs WHERE user_id = ? AND tag = 'MassApply'",
            "priorityJobs": "SELECT COUNT(*) FROM jobs WHERE user_id = ? AND tag = 'Priority'",
            "readyToApply": "SELECT COUNT(*) FROM jobs WHERE user_id = ? AND status = 'ReadyToApply'",
            "appliedJobs": "SELECT COUNT(*) FROM jobs WHERE user_id = ? AND status = 'Applied'",
        }.items():
            counts[key] = conn.execute(sql, (user_id,)).fetchone()[0]
        top_jobs = rows_to_list(
            conn.execute(
                "SELECT id, title, company, match_score, tag, status FROM jobs WHERE user_id = ? ORDER BY match_score DESC, updated_at DESC LIMIT 5",
                (user_id,),
            ).fetchall()
        )
        next_actions = []
        if counts["readyToApply"]:
            next_actions.append(f"Review and manually submit {counts['readyToApply']} ready-to-apply jobs.")
        if counts["priorityJobs"]:
            next_actions.append("Open Priority roles and generate tailored CV notes before applying.")
        if counts["totalJobs"] == 0:
            next_actions.append("Start by generating SEEK or LinkedIn search URLs and importing the first JD.")
        if not next_actions:
            next_actions.append("Import more jobs or run local/Career-Ops evaluations to build your ranked pipeline.")
        self.send_json(
            {
                "counts": counts,
                "topJobs": top_jobs,
                "weeklyAdvice": "Focus on Priority jobs first, then batch prepare MassApply cover letters.",
                "bestFitSummary": "Best-fit roles are inferred from match score and your configured target skills.",
                "nextActions": next_actions,
            }
        )


def main() -> None:
    init_db()
    resume_pending_job_processing()
    requested_port = int(os.environ.get("PORT", "8000"))
    server = None
    port = requested_port
    for candidate in range(requested_port, requested_port + 20):
        try:
            server = ThreadingHTTPServer(("127.0.0.1", candidate), Handler)
            port = candidate
            break
        except OSError as exc:
            if exc.errno not in {48, 98, 10048}:
                raise
    if server is None:
        raise OSError(f"No available local port found from {requested_port} to {requested_port + 19}")
    print(f"Career Dashboard MVP running at http://127.0.0.1:{port}", flush=True)
    print(f"PostgreSQL database: {redact_dsn(POSTGRES_DSN)}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping server")


if __name__ == "__main__":
    main()

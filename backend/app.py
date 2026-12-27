from __future__ import annotations

import base64
import json
import os
import re
import sqlite3
import uuid
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
DATA_DIR = Path(os.getenv("EXAMIFY_DATA_DIR", str(ROOT / "data"))).resolve()
UPLOAD_DIR = DATA_DIR / "uploads"
DB_PATH = DATA_DIR / "examify.sqlite3"
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
ALLOWED_EXTENSIONS = {".pdf", ".txt", ".csv", ".docx"}

SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS records (
 id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('exam','scholarship')),
 name TEXT NOT NULL, date TEXT NOT NULL, time TEXT, timezone TEXT, source_url TEXT,
 notes TEXT NOT NULL DEFAULT '', entered_by TEXT NOT NULL CHECK(entered_by IN ('manual','ai')),
 verified_at TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS mock_tests (
 id INTEGER PRIMARY KEY, name TEXT NOT NULL, date TEXT NOT NULL, subject TEXT NOT NULL DEFAULT '',
 total_questions INTEGER NOT NULL, attempted INTEGER NOT NULL, correct INTEGER NOT NULL,
 incorrect INTEGER NOT NULL, skipped INTEGER NOT NULL, score REAL, duration_minutes INTEGER NOT NULL,
 notes TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS attachments (
 id INTEGER PRIMARY KEY, mock_test_id INTEGER REFERENCES mock_tests(id) ON DELETE SET NULL,
 kind TEXT NOT NULL CHECK(kind IN ('file','url')), name TEXT NOT NULL, relative_path TEXT,
 external_url TEXT, media_type TEXT NOT NULL, size_bytes INTEGER NOT NULL DEFAULT 0,
 created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reminders (
 id INTEGER PRIMARY KEY, title TEXT NOT NULL, due_at TEXT NOT NULL,
 related_exam_id INTEGER REFERENCES records(id) ON DELETE SET NULL,
 completed INTEGER NOT NULL DEFAULT 0 CHECK(completed IN (0,1)),
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS focus_sessions (
 id INTEGER PRIMARY KEY, client_id TEXT NOT NULL UNIQUE, started_at TEXT NOT NULL,
 ended_at TEXT NOT NULL, duration_minutes INTEGER NOT NULL, activity_date TEXT NOT NULL,
 subject TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS records_date_idx ON records(kind, date);
CREATE INDEX IF NOT EXISTS mock_tests_date_idx ON mock_tests(date);
CREATE INDEX IF NOT EXISTS reminders_due_idx ON reminders(due_at);
"""


def connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def initialize() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)


@asynccontextmanager
async def lifespan(_: FastAPI):
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    initialize()
    yield


app = FastAPI(title="Examify local API", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type"],
)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


def clean_text(value: str, field: str, max_length: int, required: bool = False) -> str:
    value = value.strip()
    if (required and not value) or len(value) > max_length:
        raise ValueError(f"{field} must be non-empty and at most {max_length} characters")
    return value


def safe_filename(value: str) -> str:
    name = Path(value.replace("\\", "/")).name
    if not name or len(name) > 255 or any(ord(char) < 32 for char in name):
        raise ValueError("Filename must be a plain name of at most 255 characters")
    return name


def validate_http_url(value: str | None) -> str | None:
    if value is None or value == "":
        return None
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("URL must start with http:// or https://")
    return value


class RecordInput(StrictModel):
    kind: Literal["exam", "scholarship"]
    name: str = Field(min_length=1, max_length=160)
    date: date
    time: str | None = None
    timezone: str | None = Field(default=None, max_length=64)
    source_url: str | None = Field(default=None, max_length=1000)
    notes: str = Field(default="", max_length=4000)
    entered_by: Literal["manual", "ai"] = "manual"
    verified_at: date | None = None

    @field_validator("name")
    @classmethod
    def name_valid(cls, value: str) -> str:
        return clean_text(value, "Name", 160, True)

    @field_validator("time")
    @classmethod
    def time_valid(cls, value: str | None) -> str | None:
        if value is not None and value and not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
            raise ValueError("Time must use HH:MM (24-hour) format")
        return value or None

    @field_validator("timezone")
    @classmethod
    def timezone_valid(cls, value: str | None) -> str | None:
        if value:
            try:
                ZoneInfo(value)
            except ZoneInfoNotFoundError as exc:
                raise ValueError("Timezone must be a valid IANA timezone, e.g. Asia/Kolkata") from exc
        return value

    @field_validator("source_url")
    @classmethod
    def source_valid(cls, value: str | None) -> str | None:
        return validate_http_url(value)

    @field_validator("notes")
    @classmethod
    def notes_valid(cls, value: str) -> str:
        return value.strip()

    @model_validator(mode="after")
    def verification_is_not_future(self):
        if self.verified_at and self.verified_at > date.today():
            raise ValueError("Last verified date cannot be in the future")
        return self


class TestInput(StrictModel):
    name: str = Field(min_length=1, max_length=160)
    date: date
    subject: str = Field(default="", max_length=120)
    total_questions: int = Field(ge=1, le=100000)
    attempted: int = Field(ge=0, le=100000)
    correct: int = Field(ge=0, le=100000)
    incorrect: int = Field(ge=0, le=100000)
    skipped: int = Field(ge=0, le=100000)
    score: float | None = Field(default=None, ge=0, le=100)
    duration_minutes: int = Field(ge=0, le=10080)
    notes: str = Field(default="", max_length=4000)

    @field_validator("name")
    @classmethod
    def test_name_valid(cls, value: str) -> str:
        return clean_text(value, "Test name", 160, True)

    @model_validator(mode="after")
    def counts_match(self):
        if self.date > date.today():
            raise ValueError("Mock-test date cannot be in the future")
        if self.attempted != self.correct + self.incorrect:
            raise ValueError("Attempted must equal correct plus incorrect")
        if self.total_questions != self.attempted + self.skipped:
            raise ValueError("Total questions must equal attempted plus skipped")
        if self.score is not None and abs(self.score - (self.correct / self.total_questions * 100)) > 0.51:
            raise ValueError("Score must match the correct-answer percentage (correct / total questions × 100)")
        return self


class ReminderInput(StrictModel):
    title: str = Field(min_length=1, max_length=200)
    due_at: datetime
    related_exam_id: int | None = Field(default=None, gt=0)
    completed: bool = False

    @field_validator("title")
    @classmethod
    def title_valid(cls, value: str) -> str:
        return clean_text(value, "Title", 200, True)

    @field_validator("due_at")
    @classmethod
    def due_time_has_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Due date and time must include a timezone")
        return value


class FocusInput(StrictModel):
    client_id: str = Field(min_length=1, max_length=80)
    started_at: datetime
    ended_at: datetime
    duration_minutes: int = Field(ge=1, le=180)
    activity_date: date
    subject: str = Field(default="", max_length=120)
    notes: str = Field(default="", max_length=1000)

    @model_validator(mode="after")
    def times_are_consistent(self):
        if (self.started_at.tzinfo is None or self.ended_at.tzinfo is None or
                self.started_at.utcoffset() is None or self.ended_at.utcoffset() is None):
            raise ValueError("Focus timestamps must include a timezone")
        elapsed = (self.ended_at - self.started_at).total_seconds() / 60
        if elapsed < 0 or abs(elapsed - self.duration_minutes) > 2:
            raise ValueError("Duration must match the session start and end times")
        if self.ended_at.astimezone(timezone.utc) > datetime.now(timezone.utc):
            raise ValueError("Focus session end time cannot be in the future")
        if self.activity_date > date.today():
            raise ValueError("Focus activity date cannot be in the future")
        return self


class ChatInput(StrictModel):
    message: str = Field(min_length=1, max_length=4000)
    mode: Literal["ai", "friendify"] = "ai"

    @field_validator("message")
    @classmethod
    def message_valid(cls, value: str) -> str:
        return clean_text(value, "Message", 4000, True)


def as_dict(row: sqlite3.Row) -> dict:
    return dict(row)


def get_record_or_404(conn: sqlite3.Connection, table: str, record_id: int) -> sqlite3.Row:
    row = conn.execute(f"SELECT * FROM {table} WHERE id = ?", (record_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Record not found")
    return row


def record_payload(data: RecordInput) -> tuple:
    return (data.kind, data.name, data.date.isoformat(), data.time, data.timezone,
            data.source_url, data.notes, data.entered_by,
            data.verified_at.isoformat() if data.verified_at else None)


@app.get("/api/health")
def health():
    return {"ok": True, "ai_configured": bool(os.getenv("GEMINI_API_KEY"))}


@app.get("/api/records")
def list_records(kind: Literal["exam", "scholarship"] | None = None):
    with connect() as conn:
        if kind:
            rows = conn.execute("SELECT * FROM records WHERE kind=? ORDER BY date, name", (kind,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM records ORDER BY date, name").fetchall()
    return [as_dict(row) for row in rows]


@app.post("/api/records", status_code=201)
def create_record(data: RecordInput):
    now = datetime.now(timezone.utc).isoformat()
    with connect() as conn:
        cursor = conn.execute(
            """INSERT INTO records(kind,name,date,time,timezone,source_url,notes,entered_by,verified_at,created_at,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?)""", (*record_payload(data), now, now))
        return as_dict(get_record_or_404(conn, "records", cursor.lastrowid))


@app.put("/api/records/{record_id}")
def update_record(record_id: int, data: RecordInput):
    now = datetime.now(timezone.utc).isoformat()
    with connect() as conn:
        get_record_or_404(conn, "records", record_id)
        conn.execute("""UPDATE records SET kind=?,name=?,date=?,time=?,timezone=?,source_url=?,notes=?,
                     entered_by=?,verified_at=?,updated_at=? WHERE id=?""",
                     (*record_payload(data), now, record_id))
        return as_dict(get_record_or_404(conn, "records", record_id))


@app.delete("/api/records/{record_id}", status_code=204)
def delete_record(record_id: int):
    with connect() as conn:
        get_record_or_404(conn, "records", record_id)
        conn.execute("DELETE FROM records WHERE id=?", (record_id,))
    return None


def test_payload(data: TestInput) -> tuple:
    return (data.name, data.date.isoformat(), data.subject, data.total_questions, data.attempted,
            data.correct, data.incorrect, data.skipped, data.score, data.duration_minutes, data.notes)


@app.get("/api/tests")
def list_tests():
    with connect() as conn:
        rows = conn.execute("SELECT * FROM mock_tests ORDER BY date DESC, id DESC").fetchall()
    return [as_dict(row) for row in rows]


@app.post("/api/tests", status_code=201)
def create_test(data: TestInput):
    now = datetime.now(timezone.utc).isoformat()
    with connect() as conn:
        cursor = conn.execute("""INSERT INTO mock_tests(name,date,subject,total_questions,attempted,correct,incorrect,
            skipped,score,duration_minutes,notes,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (*test_payload(data), now, now))
        return as_dict(get_record_or_404(conn, "mock_tests", cursor.lastrowid))


@app.put("/api/tests/{test_id}")
def update_test(test_id: int, data: TestInput):
    now = datetime.now(timezone.utc).isoformat()
    with connect() as conn:
        get_record_or_404(conn, "mock_tests", test_id)
        conn.execute("""UPDATE mock_tests SET name=?,date=?,subject=?,total_questions=?,attempted=?,correct=?,incorrect=?,
            skipped=?,score=?,duration_minutes=?,notes=?,updated_at=? WHERE id=?""",
            (*test_payload(data), now, test_id))
        return as_dict(get_record_or_404(conn, "mock_tests", test_id))


@app.delete("/api/tests/{test_id}", status_code=204)
def delete_test(test_id: int):
    with connect() as conn:
        get_record_or_404(conn, "mock_tests", test_id)
        conn.execute("DELETE FROM mock_tests WHERE id=?", (test_id,))
    return None


@app.get("/api/files")
def list_files():
    with connect() as conn:
        rows = conn.execute("SELECT * FROM attachments ORDER BY created_at DESC").fetchall()
    return [as_dict(row) for row in rows]


def attachment_create(mock_test_id: int | None, kind: str, name: str, path: str | None,
                      url: str | None, media_type: str, size: int) -> dict:
    now = datetime.now(timezone.utc).isoformat()
    with connect() as conn:
        if mock_test_id is not None:
            get_record_or_404(conn, "mock_tests", mock_test_id)
        cur = conn.execute("""INSERT INTO attachments(mock_test_id,kind,name,relative_path,external_url,media_type,size_bytes,created_at)
            VALUES(?,?,?,?,?,?,?,?)""", (mock_test_id, kind, name, path, url, media_type, size, now))
        return as_dict(get_record_or_404(conn, "attachments", cur.lastrowid))


@app.post("/api/files/upload", status_code=201)
async def upload_file(file: UploadFile = File(...), mock_test_id: int | None = Form(default=None)):
    try:
        original = safe_filename(file.filename or "")
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    extension = Path(original).suffix.lower()
    if extension not in ALLOWED_EXTENSIONS:
        raise HTTPException(415, "Supported files are PDF, TXT, CSV, and DOCX")
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if not content:
        raise HTTPException(400, "The selected file is empty")
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "File exceeds the 20 MB limit")
    signatures = {".pdf": content.startswith(b"%PDF-"), ".txt": b"\x00" not in content,
                  ".csv": b"\x00" not in content, ".docx": content.startswith(b"PK\x03\x04")}
    if not signatures[extension]:
        raise HTTPException(415, "File content does not match its extension")
    if mock_test_id is not None:
        with connect() as conn:
            get_record_or_404(conn, "mock_tests", mock_test_id)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    safe_name = f"{uuid.uuid4().hex}{extension}"
    target = (UPLOAD_DIR / safe_name).resolve()
    if UPLOAD_DIR.resolve() not in target.parents:
        raise HTTPException(400, "Invalid file path")
    target.write_bytes(content)
    mime = {".pdf": "application/pdf", ".txt": "text/plain", ".csv": "text/csv",
            ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}[extension]
    try:
        return attachment_create(mock_test_id, "file", original, f"uploads/{safe_name}", None, mime, len(content))
    except Exception:
        target.unlink(missing_ok=True)
        raise


class UrlAttachment(StrictModel):
    url: str = Field(max_length=2000)
    mock_test_id: int | None = Field(default=None, gt=0)

    @field_validator("url")
    @classmethod
    def url_valid(cls, value: str) -> str:
        return validate_http_url(value) or ""


@app.post("/api/files/url", status_code=201)
def save_external_url(data: UrlAttachment):
    hostname = urlparse(data.url).hostname or data.url
    return attachment_create(data.mock_test_id, "url", hostname, None, data.url, "text/uri-list", 0)


@app.get("/api/files/{file_id}/open")
def open_file(file_id: int):
    with connect() as conn:
        item = conn.execute("SELECT * FROM attachments WHERE id=?", (file_id,)).fetchone()
    if item is None:
        raise HTTPException(404, "Attachment not found")
    if item["kind"] == "url":
        url = validate_http_url(item["external_url"])
        if not url:
            raise HTTPException(500, "External link is missing")
        return RedirectResponse(url, status_code=303)
    relative = Path(item["relative_path"] or "")
    target = (DATA_DIR / relative).resolve()
    if UPLOAD_DIR.resolve() not in target.parents or not target.is_file():
        raise HTTPException(404, "Stored file is missing")
    return FileResponse(target, media_type=item["media_type"], filename=item["name"], content_disposition_type="attachment")


@app.delete("/api/files/{file_id}", status_code=204)
def delete_file(file_id: int):
    with connect() as conn:
        item = conn.execute("SELECT * FROM attachments WHERE id=?", (file_id,)).fetchone()
        if item is None:
            raise HTTPException(404, "Attachment not found")
        conn.execute("DELETE FROM attachments WHERE id=?", (file_id,))
    if item["kind"] == "file" and item["relative_path"]:
        target = (DATA_DIR / item["relative_path"]).resolve()
        if UPLOAD_DIR.resolve() in target.parents and target.is_file():
            target.unlink()
    return None


@app.get("/api/reminders")
def list_reminders():
    with connect() as conn:
        rows = conn.execute("""SELECT r.*, e.name AS related_exam_name FROM reminders r
            LEFT JOIN records e ON e.id=r.related_exam_id ORDER BY r.completed, r.due_at""").fetchall()
    return [reminder_dict(row) for row in rows]


def reminder_dict(row: sqlite3.Row) -> dict:
    result = as_dict(row)
    result["completed"] = bool(result["completed"])
    return result


@app.post("/api/reminders", status_code=201)
def create_reminder(data: ReminderInput):
    now = datetime.now(timezone.utc).isoformat()
    with connect() as conn:
        if data.related_exam_id is not None:
            row = conn.execute("SELECT kind FROM records WHERE id=?", (data.related_exam_id,)).fetchone()
            if row is None or row["kind"] != "exam":
                raise HTTPException(422, "Related record must be a saved exam")
        cur = conn.execute("INSERT INTO reminders(title,due_at,related_exam_id,completed,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                           (data.title, data.due_at.isoformat(), data.related_exam_id, int(data.completed), now, now))
        return reminder_dict(get_record_or_404(conn, "reminders", cur.lastrowid))


@app.put("/api/reminders/{reminder_id}")
def update_reminder(reminder_id: int, data: ReminderInput):
    now = datetime.now(timezone.utc).isoformat()
    with connect() as conn:
        get_record_or_404(conn, "reminders", reminder_id)
        if data.related_exam_id is not None:
            row = conn.execute("SELECT kind FROM records WHERE id=?", (data.related_exam_id,)).fetchone()
            if row is None or row["kind"] != "exam":
                raise HTTPException(422, "Related record must be a saved exam")
        conn.execute("UPDATE reminders SET title=?,due_at=?,related_exam_id=?,completed=?,updated_at=? WHERE id=?",
                     (data.title, data.due_at.isoformat(), data.related_exam_id, int(data.completed), now, reminder_id))
        return reminder_dict(get_record_or_404(conn, "reminders", reminder_id))


@app.delete("/api/reminders/{reminder_id}", status_code=204)
def delete_reminder(reminder_id: int):
    with connect() as conn:
        get_record_or_404(conn, "reminders", reminder_id)
        conn.execute("DELETE FROM reminders WHERE id=?", (reminder_id,))
    return None


@app.get("/api/focus")
def list_focus():
    with connect() as conn:
        rows = conn.execute("SELECT * FROM focus_sessions ORDER BY ended_at DESC").fetchall()
    return [as_dict(row) for row in rows]


@app.post("/api/focus", status_code=201)
def create_focus(data: FocusInput):
    now = datetime.now(timezone.utc).isoformat()
    with connect() as conn:
        conn.execute("""INSERT OR IGNORE INTO focus_sessions(client_id,started_at,ended_at,duration_minutes,
            activity_date,subject,notes,created_at) VALUES(?,?,?,?,?,?,?,?)""",
            (data.client_id, data.started_at.isoformat(), data.ended_at.isoformat(), data.duration_minutes,
             data.activity_date.isoformat(), data.subject, data.notes, now))
        row = conn.execute("SELECT * FROM focus_sessions WHERE client_id=?", (data.client_id,)).fetchone()
    return as_dict(row)


def streak_days(days: list[str], today: date) -> int:
    active = set(days)
    cursor = today if today.isoformat() in active else today - timedelta(days=1)
    count = 0
    while cursor.isoformat() in active:
        count += 1
        cursor -= timedelta(days=1)
    return count


@app.get("/api/dashboard")
def dashboard():
    today = date.today()
    with connect() as conn:
        records = [as_dict(r) for r in conn.execute("SELECT * FROM records ORDER BY date, name")]
        tests = [as_dict(r) for r in conn.execute("SELECT * FROM mock_tests ORDER BY date DESC, id DESC")]
        focus = [as_dict(r) for r in conn.execute("SELECT * FROM focus_sessions ORDER BY ended_at DESC")]
        reminders = [as_dict(r) for r in conn.execute("""SELECT r.*,e.name AS related_exam_name FROM reminders r
            LEFT JOIN records e ON e.id=r.related_exam_id WHERE r.completed=0 ORDER BY r.due_at LIMIT 5""")]
    active_days = [row["date"] for row in tests] + [row["activity_date"] for row in focus]
    upcoming = [r for r in records if r["date"] >= today.isoformat()]
    activity = ([{"type": "mock_test", "date": t["date"], "title": t["name"],
                  "detail": f'{t["attempted"]} attempted · {t["correct"]} correct'} for t in tests] +
                [{"type": "focus", "date": f["activity_date"], "title": "Focus session",
                  "detail": f'{f["duration_minutes"]} minutes' + (f' · {f["subject"]}' if f["subject"] else "")}
                 for f in focus])
    activity.sort(key=lambda x: (x["date"], x["title"]), reverse=True)
    return {
        "counts": {"upcoming_exams": sum(r["kind"] == "exam" for r in upcoming),
                   "open_scholarships": sum(r["kind"] == "scholarship" for r in upcoming),
                   "mock_tests": len(tests), "study_streak_days": streak_days(active_days, today),
                   "questions_attempted": sum(t["attempted"] for t in tests),
                   "focus_minutes": sum(f["duration_minutes"] for f in focus)},
        "upcoming": upcoming[:8], "reminders": reminders, "activity": activity[:12],
        "streak_definition": "Consecutive local calendar dates with a completed test or focus session; today counts if active, otherwise the streak continues from yesterday. At most one active day is counted per date."
    }


def gemini_call(prompt: str, use_search: bool) -> dict:
    key = os.getenv("GEMINI_API_KEY")
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    if not key:
        raise HTTPException(503, "Gemini is not configured. Add GEMINI_API_KEY to the backend .env file and restart the app.")
    endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload: dict = {"contents": [{"parts": [{"text": prompt}]}],
                     "generationConfig": {"temperature": 0.2, "maxOutputTokens": 1200}}
    if use_search:
        payload["tools"] = [{"google_search": {}}]
    try:
        response = httpx.post(endpoint, params={"key": key}, json=payload, timeout=45)
    except httpx.TimeoutException as exc:
        raise HTTPException(504, "Gemini request timed out. Please try again.") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(502, "Could not reach Gemini. Check your internet connection and try again.") from exc
    if response.status_code == 429:
        raise HTTPException(429, "Gemini rate limit reached. Wait a moment and try again.")
    if response.status_code in {401, 403}:
        raise HTTPException(503, "Gemini rejected the configured key or its permissions.")
    if response.status_code >= 400:
        raise HTTPException(502, f"Gemini service returned an error ({response.status_code}).")
    try:
        body = response.json()
        candidate = body["candidates"][0]
        text = "".join(part.get("text", "") for part in candidate["content"]["parts"]).strip()
        metadata = candidate.get("groundingMetadata", {})
        citations = []
        for chunk in metadata.get("groundingChunks", []):
            web = chunk.get("web", {})
            if web.get("uri"):
                citations.append({"title": web.get("title") or web["uri"], "url": web["uri"]})
        return {"text": text, "citations": citations, "grounded": bool(citations)}
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise HTTPException(502, "Gemini returned an empty or unreadable response.") from exc


@app.post("/api/ai/suggest-date")
def suggest_date(data: ChatInput):
    result = gemini_call(
        "Find the current official date for this exam or scholarship: " + data.message +
        ". Prefer the administering organization's official website. Return the date only if verified by an official source; "
        "otherwise say uncertain. Start with DATE: YYYY-MM-DD or DATE: UNCERTAIN. Include the official source URL in your answer, "
        "and do not guess.",
        use_search=True)
    if not result["citations"]:
        result["text"] += "\n\nNo web-search citations were returned; treat this suggestion as unverified. Please check the official organization website."
    return result


@app.post("/api/ai/chat")
def chat(data: ChatInput):
    tone = "Answer directly and concisely." if data.mode == "ai" else "Answer warmly and conversationally while remaining accurate."
    current_info = re.search(
        r"\b(current|latest|today|this year|date|deadline|registration|application closes|when is|schedule|notification|cutoff)\b",
        data.message.lower(),
    ) is not None
    result = gemini_call(
        f"{tone} Cite source URLs when available. For current exam or scholarship facts, use web search, prefer official sources, "
        "and clearly state when unverified. "
        f"Never invent dates or citations. User question: {data.message}",
        use_search=current_info)
    if current_info and not result["citations"]:
        result["text"] += "\n\nI could not verify this with a cited source. Please confirm it with the official exam or scholarship authority."
    return result


def export_data() -> dict:
    initialize()
    with connect() as conn:
        result = {}
        for table in ("records", "mock_tests", "attachments", "reminders", "focus_sessions"):
            result[table] = [as_dict(r) for r in conn.execute(f"SELECT * FROM {table}")]
    for item in result["attachments"]:
        if item["kind"] == "file" and item["relative_path"]:
            target = (DATA_DIR / item["relative_path"]).resolve()
            if UPLOAD_DIR.resolve() not in target.parents or not target.is_file():
                raise HTTPException(500, f"Attached file {item['name']} is missing; backup cannot be completed.")
            item["content_base64"] = base64.b64encode(target.read_bytes()).decode("ascii")
    return {"format": "examify-backup-v1", "exported_at": datetime.now(timezone.utc).isoformat(), "data": result}


@app.get("/api/backup")
def download_backup():
    return export_data()


@app.post("/api/backup")
def import_backup(body: dict):
    if body.get("format") != "examify-backup-v1" or not isinstance(body.get("data"), dict):
        raise HTTPException(422, "This is not a supported Examify backup.")
    payload = body["data"]
    required = ("records", "mock_tests", "attachments", "reminders", "focus_sessions")
    if any(not isinstance(payload.get(key), list) for key in required):
        raise HTTPException(422, "Backup is missing one or more data collections.")
    for key in required:
        if len(payload[key]) > 10000:
            raise HTTPException(413, "Backup contains too many records.")
    created_paths: list[Path] = []
    with connect() as conn:
        old_uploads = [row["relative_path"] for row in conn.execute("SELECT relative_path FROM attachments WHERE kind='file'")]
    try:
        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        with connect() as conn:
            conn.execute("BEGIN")
            for table in ("reminders", "attachments", "focus_sessions", "mock_tests", "records"):
                conn.execute(f"DELETE FROM {table}")
            for row in payload["records"]:
                data = RecordInput.model_validate({k: row[k] for k in ("kind","name","date","time","timezone","source_url","notes","entered_by","verified_at")})
                conn.execute("""INSERT INTO records(id,kind,name,date,time,timezone,source_url,notes,entered_by,verified_at,created_at,updated_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (int(row["id"]), *record_payload(data), row["created_at"], row["updated_at"]))
            for row in payload["mock_tests"]:
                data = TestInput.model_validate({k: row[k] for k in ("name","date","subject","total_questions","attempted","correct","incorrect","skipped","score","duration_minutes","notes")})
                conn.execute("""INSERT INTO mock_tests(id,name,date,subject,total_questions,attempted,correct,incorrect,skipped,score,duration_minutes,notes,created_at,updated_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (int(row["id"]), *test_payload(data), row["created_at"], row["updated_at"]))
            for row in payload["attachments"]:
                relative = None
                if row["kind"] == "file":
                    raw = base64.b64decode(row.get("content_base64", ""), validate=True)
                    if len(raw) > MAX_UPLOAD_BYTES:
                        raise ValueError("An attached file in the backup exceeds the 20 MB limit.")
                    display_name = safe_filename(row["name"])
                    ext = Path(display_name).suffix.lower()
                    if ext not in ALLOWED_EXTENSIONS:
                        raise ValueError("Backup includes an unsupported attached file.")
                    signatures = {".pdf": raw.startswith(b"%PDF-"), ".txt": b"\x00" not in raw,
                                  ".csv": b"\x00" not in raw, ".docx": raw.startswith(b"PK\x03\x04")}
                    if not raw or not signatures[ext]:
                        raise ValueError(f"Attached file {display_name} has invalid file content.")
                    stored = f"{uuid.uuid4().hex}{ext}"
                    target = (UPLOAD_DIR / stored).resolve()
                    if UPLOAD_DIR.resolve() not in target.parents:
                        raise ValueError("Invalid backup file path.")
                    target.write_bytes(raw)
                    created_paths.append(target)
                    relative = f"uploads/{stored}"
                    row["name"] = display_name
                    row["size_bytes"] = len(raw)
                else:
                    if row["kind"] != "url" or not validate_http_url(row.get("external_url")):
                        raise ValueError("Backup contains an invalid external link.")
                    row["name"] = safe_filename(row["name"])
                conn.execute("""INSERT INTO attachments(id,mock_test_id,kind,name,relative_path,external_url,media_type,size_bytes,created_at)
                    VALUES(?,?,?,?,?,?,?,?,?)""",
                    (int(row["id"]), row.get("mock_test_id"), row["kind"], row["name"], relative,
                     row.get("external_url"), row["media_type"], row["size_bytes"], row["created_at"]))
            for row in payload["reminders"]:
                data = ReminderInput.model_validate({k: row[k] for k in ("title","due_at","related_exam_id","completed")})
                conn.execute("""INSERT INTO reminders(id,title,due_at,related_exam_id,completed,created_at,updated_at)
                    VALUES(?,?,?,?,?,?,?)""", (int(row["id"]), data.title, data.due_at.isoformat(), data.related_exam_id,
                    int(data.completed), row["created_at"], row["updated_at"]))
            for row in payload["focus_sessions"]:
                data = FocusInput.model_validate({k: row[k] for k in ("client_id","started_at","ended_at","duration_minutes","activity_date","subject","notes")})
                conn.execute("""INSERT INTO focus_sessions(id,client_id,started_at,ended_at,duration_minutes,activity_date,subject,notes,created_at)
                    VALUES(?,?,?,?,?,?,?,?,?)""", (int(row["id"]), data.client_id, data.started_at.isoformat(),
                    data.ended_at.isoformat(), data.duration_minutes, data.activity_date.isoformat(), data.subject, data.notes, row["created_at"]))
        for old_path in old_uploads:
            if old_path:
                target = (DATA_DIR / old_path).resolve()
                if UPLOAD_DIR.resolve() in target.parents and target.is_file():
                    target.unlink()
        return {"imported": {key: len(payload[key]) for key in required}}
    except HTTPException:
        for path in created_paths:
            path.unlink(missing_ok=True)
        raise
    except (ValueError, KeyError, TypeError, sqlite3.IntegrityError) as exc:
        for path in created_paths:
            path.unlink(missing_ok=True)
        raise HTTPException(422, f"Backup validation failed: {exc}") from exc


@app.delete("/api/backup", status_code=204)
def delete_all_data():
    with connect() as conn:
        paths = [row["relative_path"] for row in conn.execute("SELECT relative_path FROM attachments WHERE kind='file'")]
        for table in ("reminders", "attachments", "focus_sessions", "mock_tests", "records"):
            conn.execute(f"DELETE FROM {table}")
    for relative in paths:
        if relative:
            target = (DATA_DIR / relative).resolve()
            if UPLOAD_DIR.resolve() in target.parents and target.is_file():
                target.unlink()
    return None


@app.get("/", include_in_schema=False)
def frontend_index():
    return FileResponse(ROOT / "index.html", media_type="text/html")


@app.get("/favicon.ico", include_in_schema=False)
def frontend_favicon():
    return FileResponse(ROOT / "css" / "examify.svg", media_type="image/svg+xml")


@app.get("/{asset_path:path}", include_in_schema=False)
def frontend_assets(asset_path: str):
    allowed_directories = {"css", "js", "pages", "component"}
    allowed_root_files = {"index.html", "manifest.json", "robots.txt", "sitemap.xml"}
    if "\\" in asset_path or asset_path.startswith("."):
        raise HTTPException(404, "Not found")
    pieces = Path(asset_path).parts
    if not pieces or any(piece in {"", ".", ".."} or piece.startswith(".") for piece in pieces):
        raise HTTPException(404, "Not found")
    if len(pieces) == 1 and pieces[0] in allowed_root_files:
        target = ROOT / pieces[0]
    elif pieces[0] in allowed_directories:
        target = ROOT.joinpath(*pieces).resolve()
        if ROOT.resolve() not in target.parents:
            raise HTTPException(404, "Not found")
        if target.suffix.lower() not in {".css", ".js", ".html", ".json", ".svg", ".png", ".jpg", ".jpeg", ".woff", ".woff2", ".ttf"}:
            raise HTTPException(404, "Not found")
    else:
        raise HTTPException(404, "Not found")
    if not target.is_file():
        raise HTTPException(404, "Not found")
    return FileResponse(target)

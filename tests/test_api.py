from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse

import pytest
from fastapi.testclient import TestClient

from backend import app as examify


@pytest.fixture
def client(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    monkeypatch.setattr(examify, "DATA_DIR", data_dir)
    monkeypatch.setattr(examify, "UPLOAD_DIR", data_dir / "uploads")
    monkeypatch.setattr(examify, "DB_PATH", data_dir / "test.sqlite3")
    with TestClient(examify.app) as test_client:
        yield test_client


def new_exam_payload():
    return {
        "kind": "exam",
        "name": "Local test exam",
        "date": (date.today() + timedelta(days=60)).isoformat(),
        "time": "09:30",
        "timezone": "Asia/Kolkata",
        "source_url": "https://example.org/exam-dates",
        "notes": "Check the official notice",
        "entered_by": "manual",
        "verified_at": date.today().isoformat(),
    }


def test_record_crud_and_dashboard_uses_saved_records(client):
    created = client.post("/api/records", json=new_exam_payload())
    assert created.status_code == 201
    record = created.json()
    assert record["entered_by"] == "manual"
    assert client.get("/api/records?kind=exam").json()[0]["source_url"] == "https://example.org/exam-dates"

    updated = new_exam_payload() | {"name": "Updated exam", "date": (date.today() + timedelta(days=90)).isoformat()}
    assert client.put(f"/api/records/{record['id']}", json=updated).json()["name"] == "Updated exam"
    dashboard = client.get("/api/dashboard").json()
    assert dashboard["counts"]["upcoming_exams"] == 1
    assert dashboard["counts"]["mock_tests"] == 0
    assert client.delete(f"/api/records/{record['id']}").status_code == 204
    assert client.get("/api/dashboard").json()["counts"]["upcoming_exams"] == 0


def test_record_rejects_bad_timezone_or_url(client):
    payload = new_exam_payload() | {"timezone": "Not/A_Timezone"}
    assert client.post("/api/records", json=payload).status_code == 422
    payload = new_exam_payload() | {"source_url": "javascript:alert(1)"}
    assert client.post("/api/records", json=payload).status_code == 422


def test_mock_test_validation_and_question_summary(client):
    payload = {
        "name": "Physics mock", "date": date.today().isoformat(), "subject": "Physics",
        "total_questions": 10, "attempted": 8, "correct": 5, "incorrect": 3,
        "skipped": 2, "score": 50, "duration_minutes": 30, "notes": "",
    }
    assert client.post("/api/tests", json=payload | {"attempted": 7}).status_code == 422
    assert client.post("/api/tests", json=payload | {"score": 80}).status_code == 422
    created = client.post("/api/tests", json=payload)
    assert created.status_code == 201
    summary = client.get("/api/dashboard").json()["counts"]
    assert summary["questions_attempted"] == 8
    assert summary["mock_tests"] == 1
    assert client.put(f"/api/tests/{created.json()['id']}", json=payload | {"correct": 6, "incorrect": 2, "score": 60}).status_code == 200


def test_upload_safe_storage_retrieval_and_delete(client):
    pdf = b"%PDF-1.4\nExamify test file\n%%EOF"
    response = client.post(
        "/api/files/upload",
        files={"file": ("..\\..\\outside.pdf", pdf, "application/pdf")},
    )
    assert response.status_code == 201
    item = response.json()
    assert Path(item["relative_path"]).name != "..\\..\\outside.pdf"
    assert item["relative_path"].startswith("uploads/")
    opened = client.get(f"/api/files/{item['id']}/open")
    assert opened.content == pdf
    path = examify.DATA_DIR / item["relative_path"]
    assert path.is_file()
    assert client.delete(f"/api/files/{item['id']}").status_code == 204
    assert not path.exists()


def test_upload_rejects_type_and_oversize(client):
    bad_type = client.post("/api/files/upload", files={"file": ("malware.exe", b"no", "application/octet-stream")})
    assert bad_type.status_code == 415
    bad_content = client.post("/api/files/upload", files={"file": ("invalid.pdf", b"not a pdf", "application/pdf")})
    assert bad_content.status_code == 415
    too_big = client.post("/api/files/upload", files={"file": ("large.txt", b"a" * (examify.MAX_UPLOAD_BYTES + 1), "text/plain")})
    assert too_big.status_code == 413


def test_reminders_and_completed_focus_drive_streak(client):
    exam = client.post("/api/records", json=new_exam_payload()).json()
    reminder = client.post("/api/reminders", json={
        "title": "Review official notice", "due_at": datetime.now(timezone.utc).isoformat(),
        "related_exam_id": exam["id"], "completed": False,
    })
    assert reminder.status_code == 201
    reminder_id = reminder.json()["id"]
    done = client.put(f"/api/reminders/{reminder_id}", json={
        "title": "Review official notice", "due_at": datetime.now(timezone.utc).isoformat(),
        "related_exam_id": exam["id"], "completed": True,
    })
    assert done.json()["completed"] is True
    assert client.delete(f"/api/reminders/{reminder_id}").status_code == 204

    start = (datetime.now(timezone.utc) - timedelta(minutes=25)).replace(second=0, microsecond=0)
    body = {
        "client_id": "test-focus-unique",
        "started_at": start.isoformat(),
        "ended_at": (start + timedelta(minutes=25)).isoformat(),
        "duration_minutes": 25,
        "activity_date": date.today().isoformat(),
        "subject": "Chemistry",
        "notes": "",
    }
    assert client.post("/api/focus", json=body).status_code == 201
    assert client.post("/api/focus", json=body).status_code == 201
    data = client.get("/api/dashboard").json()
    assert data["counts"]["study_streak_days"] == 1
    assert data["counts"]["focus_minutes"] == 25
    assert len(client.get("/api/focus").json()) == 1


def test_backup_includes_files_and_restores_data(client):
    client.post("/api/records", json=new_exam_payload())
    client.post("/api/files/upload", files={"file": ("notes.txt", b"my notes", "text/plain")})
    backup = client.get("/api/backup").json()
    assert backup["format"] == "examify-backup-v1"
    assert backup["data"]["attachments"][0]["content_base64"]
    assert client.delete("/api/backup").status_code == 204
    restored = client.post("/api/backup", json=backup)
    assert restored.status_code == 200
    assert restored.json()["imported"]["records"] == 1
    assert restored.json()["imported"]["attachments"] == 1
    assert client.get("/api/files").json()[0]["name"] == "notes.txt"


def test_backup_rejects_untrusted_shape_without_changing_data(client):
    client.post("/api/records", json=new_exam_payload())
    response = client.post("/api/backup", json={"format": "unknown", "data": {}})
    assert response.status_code == 422
    assert len(client.get("/api/records").json()) == 1


def test_frontend_serves_assets_without_exposing_backend_or_local_data(client):
    assert client.get("/").status_code == 200
    assert client.get("/js/app.js").status_code == 200
    assert client.get("/favicon.ico").status_code == 200
    assert client.get("/robots.txt").status_code == 200
    assert client.get("/sitemap.xml").status_code == 200
    assert client.get("/backend/app.py").status_code == 404
    assert client.get("/data/examify.sqlite3").status_code == 404
    assert client.get("/.env").status_code == 404


def test_local_preview_origin_can_call_api_with_post_and_put(client):
    origin = "http://127.0.0.1:5500"
    preflight = client.options(
        "/api/records",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-origin"] == origin
    assert "POST" in preflight.headers["access-control-allow-methods"]

    created = client.post("/api/records", json=new_exam_payload(), headers={"Origin": origin})
    assert created.status_code == 201
    updated = client.put(
        f"/api/records/{created.json()['id']}",
        json=new_exam_payload() | {"name": "Preview origin edit"},
        headers={"Origin": origin},
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "Preview origin edit"


def test_local_html_links_and_assets_resolve_without_404(client):
    class LocalReferences(HTMLParser):
        def __init__(self):
            super().__init__()
            self.urls = []

        def handle_starttag(self, tag, attrs):
            values = dict(attrs)
            for name in ("href", "src"):
                value = values.get(name, "")
                if value:
                    self.urls.append(value)

    root = Path(examify.ROOT)
    failures = []
    for html_path in [root / "index.html", *(root / "pages").glob("*.html"), root / "component" / "mobile-nav.html"]:
        parser = LocalReferences()
        parser.feed(html_path.read_text(encoding="utf-8"))
        source_path = html_path.relative_to(root).as_posix()
        source_url = "/" + source_path
        if source_path == "index.html":
            source_url = "/"
        for reference in parser.urls:
            target = urlparse(urljoin(f"http://examify.local{source_url}", reference))
            if target.netloc != "examify.local" or not target.path or target.path == "/":
                continue
            response = client.get(target.path)
            if response.status_code != 200:
                failures.append(f"{source_path}: {reference} -> {response.status_code}")
    assert not failures, "\n".join(failures)


def test_ai_reports_missing_key(client, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    response = client.post("/api/ai/chat", json={"message": "Help me study", "mode": "ai"})
    assert response.status_code == 503
    assert ".env" in response.json()["detail"]
    suggestion = client.post("/api/ai/suggest-date", json={"message": "JEE Main", "mode": "ai"})
    assert suggestion.status_code == 503


def test_ai_date_suggestion_returns_grounded_citations(client, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")

    class Response:
        status_code = 200

        @staticmethod
        def json():
            return {
                "candidates": [{
                    "content": {"parts": [{"text": "DATE: 2027-01-24, according to the official notice."}]},
                    "groundingMetadata": {"groundingChunks": [{"web": {
                        "title": "Official exam authority", "uri": "https://example.org/official"
                    }}]},
                }]
            }

    def fake_post(url, *, params, json, timeout):
        assert params["key"] == "test-key"
        assert json["tools"] == [{"google_search": {}}]
        assert timeout == 45
        return Response()

    monkeypatch.setattr(examify.httpx, "post", fake_post)
    result = client.post("/api/ai/suggest-date", json={"message": "JEE Main", "mode": "ai"})
    assert result.status_code == 200
    assert result.json()["grounded"] is True
    assert result.json()["citations"][0]["url"] == "https://example.org/official"


def test_ai_chat_only_searches_current_fact_requests(client, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    calls = []

    class Response:
        status_code = 200

        @staticmethod
        def json():
            return {"candidates": [{"content": {"parts": [{"text": "Study response"}]}}]}

    def fake_post(url, *, params, json, timeout):
        calls.append(json)
        return Response()

    monkeypatch.setattr(examify.httpx, "post", fake_post)
    assert client.post("/api/ai/chat", json={"message": "Explain vectors", "mode": "ai"}).status_code == 200
    assert "tools" not in calls[-1]
    answer = client.post("/api/ai/chat", json={"message": "What is the current exam date?", "mode": "friendify"})
    assert answer.status_code == 200
    assert calls[-1]["tools"] == [{"google_search": {}}]
    assert "could not verify" in answer.json()["text"].lower()

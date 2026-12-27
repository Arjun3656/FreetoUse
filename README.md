# Examify local-first study dashboard

Examify is a plain HTML/CSS/JavaScript dashboard served by a small FastAPI app. Student records live in SQLite at `data\examify.sqlite3`; uploaded files live in `data\uploads`. No account or authentication is configured: run it on a trusted computer and do not expose the server to a network you do not trust.

## Windows setup

From the project folder in PowerShell:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
# Optional: edit .env and set GEMINI_API_KEY=your-key
notepad .env
python -m uvicorn backend.app:app --reload --host 127.0.0.1 --port 8000
```

Open <http://127.0.0.1:8000>. The API and frontend are served from the same local server. If using VS Code Live Server, keep it on a loopback address and leave the FastAPI server running; the dashboard directs API calls to port 8000 and the backend allows browser requests only from localhost/127.0.0.1 origins. To enable Gemini date lookup and chat, put your key in `.env` as `GEMINI_API_KEY=your-key` (optionally set `GEMINI_MODEL`) and restart the server. The key stays on the backend; AI features report a setup or service error when unavailable. Gemini search grounding/citations depend on model and API support and are suggestions, not authoritative exam dates.

Stop the server with Ctrl+C. Data is kept in the project `data` directory. Back up or delete data using the dashboard controls. The app binds to loopback by default and has no authentication; do not change the host to a public interface without adding appropriate access controls.

## Features and data behavior

- Exams and scholarships are only counted when saved. Dates may be entered manually or copied from an AI suggestion for explicit review and save. Official source URL and verification date are stored separately.
- Mock-test attempts require `attempted = correct + incorrect` and `total questions = attempted + skipped`. Score is percent correct (`correct / total × 100`) and is validated against those counts.
- The streak is computed from distinct local calendar dates with a saved mock-test attempt or completed focus session. If today has activity, the current streak counts back from today; otherwise it counts back from yesterday. There is at most one active day per date.
- The timer state is held in the current browser tab's session storage and can resume after refresh. A focus session is stored only when Finish & save is selected. Repeated submissions use an idempotency ID.
- Files are stored outside SQLite with generated safe names. Accepted uploads: PDF, TXT, CSV, DOCX, up to 20 MB. Links are saved as URLs and are never downloaded.
- Chat history is not persisted. Browser speech synthesis is optional and available only in Friendify mode.
- Browser notifications can be enabled after a user action and are best-effort while the dashboard is open; reminders are not delivered reliably while the app/browser is closed.
- Backups are JSON and include attached files as base64 data. Import replaces local records and asks for confirmation in the UI.

## Database schema

The SQLite schema is initialized by `backend\app.py`:

- `records`: exams and scholarships, date/time/timezone, source, verification and entry method.
- `mock_tests`: attempts and score/question counts.
- `attachments`: file metadata/safe relative path or external URL, optionally linked to a mock test.
- `reminders`: due time, optional exam reference, completion state.
- `focus_sessions`: completed focus activities with unique client submission ID.

All database queries use SQLite parameters except the fixed, application-controlled table names used for table iteration. Foreign keys are enabled. Uploaded files are constrained to the local uploads directory.

## API outline

FastAPI docs are available at <http://127.0.0.1:8000/docs>.

- `GET /api/dashboard`, `/api/health`
- `GET/POST /api/records`, `PUT/DELETE /api/records/{id}`
- `GET/POST /api/tests`, `PUT/DELETE /api/tests/{id}`
- `GET /api/files`, `POST /api/files/upload`, `POST /api/files/url`, `GET /api/files/{id}/open`, `DELETE /api/files/{id}`
- `GET/POST /api/reminders`, `PUT/DELETE /api/reminders/{id}`
- `GET/POST /api/focus`
- `POST /api/ai/chat`, `POST /api/ai/suggest-date`
- `GET/POST/DELETE /api/backup`

## Tests

```powershell
.\.venv\Scripts\Activate.ps1
python -m pip install pytest
python -m pytest -q
```

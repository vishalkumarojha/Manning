# Personalized Manning — local-first personal operating system
Standalone project, not Placement Desk. FastAPI serves the chat-first browser UI and a persistent SQLite workspace on your own machine. No cloud database or account credentials are bundled. Vercel is suitable only as a shell preview until a separately authorized cloud database/secure backend is configured; do not deploy this local service as an Internet-exposed personal data endpoint.

## Run (Windows)
1. Extract the project, open PowerShell in its folder.
2. Run:
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```
Open http://127.0.0.1:8000. API docs: http://127.0.0.1:8000/docs.
Alternatively run start-manning.ps1 if your local policy allows scripts. Linux/macOS: bash start-manning.sh.
Data persists under data/ in SQLite plus private files. Keep this directory out of Git and make backups while the service is stopped. This is a single-user loopback service, not a multi-user hosted auth system.

## Local model
Install Ollama yourself from the official site; use a model supported by your hardware (default qwen2.5:7b):
```powershell
ollama pull qwen2.5:7b
ollama serve
```
If Ollama is already running you do not need to run serve again.
Or use your existing local OpenAI-compatible provider, e.g. OmniRoute, by setting the **actual** host and model in the same terminal before starting FastAPI:
```powershell
$env:MANNING_LLM_BASE = "http://127.0.0.1:11434/v1"
$env:MANNING_LLM_MODEL = "qwen2.5:7b"
```
Set MANNING_LLM_KEY in your terminal if the provider requires it; never commit secrets. A remote model endpoint requires HTTPS and MANNING_ALLOW_REMOTE_MODEL=1; personal context will then leave your device. Default is local only. Settings shows live model availability. When the model is offline, chat truthfully identifies the local-rule fallback and draft generation is unavailable. This is persistent context and retrieval, not fine-tuning or training a new model.

## Account integrations
The ChatGPT account connections are not portable OAuth tokens. In Google Cloud enable Gmail API and Calendar API, create a desktop OAuth client, configure consent/test user, save the downloaded file as local/credentials.json (ignored by Git). Run:
```powershell
.\.venv\Scripts\python.exe -m pip install -r local/requirements.txt
.\.venv\Scripts\python.exe local/sync.py --google
```
Authorize read-only scopes in Google's browser prompt. This writes a local snapshot and token; you can import the snapshot in Connections and subsequently click Sync now or enable 15-minute background sync. The app imports bounded recent job-related email text and upcoming events from selected calendars. Revoke access in Google and delete token locally to disconnect. OAuth is not preconfigured, and a live account sync has not been tested here.
Official guides: https://developers.google.com/workspace/gmail/api/quickstart/python and https://developers.google.com/workspace/calendar/api/quickstart/python.

Add a company's public Greenhouse or Lever board in Connections, scan and rank results. Enable optional 15-minute scans while the local server runs. Authenticated job portals (LinkedIn, Wellfound, Hiretist, etc.) are not scraped: import authorized alerts or known job listings. Phone integration currently supports selected message import, not a native Android companion. Optional browser microphone recognition may send audio to the browser speech provider, so it requires explicit consent; speech recognition and synthesis support varies. No full duplex voice/video calling.

## Agent workflow
- Chat accesses bounded local profile, approved memory, chats, job descriptions, message metadata, tasks, events and vault metadata.
- Model or local fallback produces validated action proposals; unsupported actions are ignored. Task/event/memory/app preparation mutate data only after approval. Application draft can use live LLM and selected facts; inspect generated text. No automatic resume PDF rewriting.
- A job only becomes Approved after user approval, and Applied only when the user provides a real receipt. Actual external job-form filling/submitting is not implemented; original employer links are shown.
- Feedback adjusts job ranking and is persisted. Ranking is heuristic, not a validated ATS/eligibility score.
- Smart inbox classifies messages and proposes next steps; it does not infer calendar times or silently update application status.
- Document vault writes files to local disk; original documents are kept intact.
- User owns the local workspace. No info is sent to Vercel by the local backend.

## Tests
```sh
python -m unittest discover -s tests -p 'test_backend.py' -v
npm run build
npm test
python tests/http_flow.py
```
Backend API tests cover DB persistence, integration imports, inbox, model protocol (mock), model offline fallback, approval gates, submission evidence, ranking feedback, public board scans (fixture), upload/download and origin protection. The socket-level flow starts a local Uvicorn server and a mock OpenAI-compatible server. Neither fixture is a live LLM or live OAuth account.

## Git/Vercel
Existing static preview is not this backend. The complete service must be run locally. Source repository: https://github.com/vishalkumarojha/Manning . No credentials, user records, private models or database files belong in source control.

# v0.3 upgrade — mobile workflows and Supabase
This version adds a focused Today view, bottom mobile navigation, installable PWA manifest, approval-driven automation, meeting links, appointment type/location, calendar .ics downloads, optional Google Calendar publication, and employer email application sending (only after review and explicit Send). Browser service worker caches public UI assets only; private API data is never cached.

## Mobile and cloud setup (optional, sends personal records to your own Supabase project)
1. Create/connect a free Supabase project. Run `supabase/migrations/001_manning.sql` in the project's SQL Editor. It creates a private per-user workspace protected by row-level policies, and a private document bucket.
2. Create your email/password user under Supabase Authentication → Users. Do not enable public signups for a personal deployment unless you intend them.
3. Set Vercel project environment variables:
   - `MANNING_MODE=supabase`
   - `SUPABASE_URL=https://YOUR-PROJECT.supabase.co`
   - `SUPABASE_PUBLISHABLE_KEY=sb_publishable_...` (or legacy anon key; never service-role/secret key).
4. Select FastAPI framework, Python 3.12, root directory and no static output directory/build override. The root app.py entrypoint refuses to expose local SQLite when unconfigured. Redeploy.
5. Open the HTTPS application on Android or iOS. Sign in with the same Supabase user as desktop. Use the browser menu → Install app/Add to Home screen. The result is a PWA, not a native APK. Private information lives in Supabase when cloud mode is enabled.
6. Local SQLite does not migrate automatically. Export and review your data; use manual JSON import for jobs/events/messages. Do not upload credentials or local tokens.

Auth uses Secure, HttpOnly, SameSite=Strict cookies, Supabase user verification and RLS. Compare-and-set revisions prevent overwriting concurrent writes. No privileged Supabase key is used. Cloud connector tests use an HTTP fixture and simulated account separation; live database setup and RLS policy validation require your connected Supabase account. Auth must be HTTPS. Cloud app model defaults to offline unless an explicitly opted-in reachable HTTPS OpenAI-compatible provider is configured. Local model inference still works when running locally.

## Automatic workflow
Configure public Greenhouse/Lever sources, optional minimum match threshold, preference feedback and automation settings. Run workflow builds a ranked, deduplicated review queue. Inbox interview/assessment notices create task proposals or event proposals when source explicitly supplies a structured time. Calendar schedules, meeting links and tasks become records after approval. If no date is explicit, the workflow proposes a review task, not an invented appointment. Optional LLM drafts use your profile and approved facts. Without a live model, the draft is a checklist and not AI-written application answers. Local service runs opted-in automation every 15 minutes; hosted serverless deployment does not run a continuous background loop.

## External application send and Google appointment publishing
For employers that explicitly accept email applications, enter their verified application email in the job record. Prepare and approve packet with actual documents, propose exact email, review/approve, then click Send. The Gmail adapter sends only that exact recipient and approved attachments and records returned Gmail message ID. Sent is not a confirmation of employer receipt. Failed or interrupted sends are marked unknown and never automatically retried. No arbitrary portal automation: employer websites with required login/assessment/CAPTCHA remain manual, and public board APIs are used for discovery, not unauthorized application submission.
Authorize separate optional local scopes (only when intended):
```powershell
python -m pip install -r local/requirements.txt
python local/google_write.py mail
python local/google_write.py calendar
```
Calendar publication creates your event with no attendee notifications; join link is included in description, no new video conference is created. An .ics download can be imported in other calendar apps without OAuth.

## Background cloud bridge (use your PC with the mobile PWA)
Run the local worker with your Supabase project URL and publishable key set in the terminal. It prompts for your Manning email/password (not saved in Git), maintains a session in the process, imports public board jobs and optionally authorized Google messages/events. It processes explicitly queued external actions only when the optional write flags and scoped OAuth tokens are present.
```powershell
python local/cloud_worker.py --app https://YOUR-MANNING-DEPLOYMENT --google --send --calendar-write
```
The app can queue approved emails or calendar publishes from your phone; the worker claims a specific action once, invokes the authorized Google service and reports confirmation or uncertainty. Keep your PC on; this does not run an always-on agent on Vercel. The phone notification ingestion remains manual; a native Android companion with notification permission and secure pairing is not implemented. Google OAuth, live external delivery, actual model inference, and physical-device install are not exercised by the fixture tests.

## Run expanded tests
```sh
python -m unittest discover -s tests -p 'test_*.py' -v
python tests/http_flow.py
npm run build
npm test
```

# v0.4 — Adaptive planner
Open **Planner** from the desktop or mobile navigation. Generate a draft from the current local tasks, relevant imported Gmail messages, and calendar availability. The deterministic scheduling engine works without a model. It uses Asia/Kolkata, earliest-deadline-first, uninterrupted blocks, 30-minute assessment preparation, 15-minute submission buffers, and configurable daily hours/horizon. An invitation's validity period is distinct from a countdown that begins when opened. Date-only or relative deadlines are estimates, missing deadlines need review, and conflicting/newer mail signals require verification. It never follows assessment links. Approve selected task groups to create local events; an approved plan has a multi-event ICS export with reminders. For Google calendar, separately publish individual approved events using the existing write connector; don't also import the ICS. Existing approved events remain fixed; if new information conflicts with them, the planner flags the conflict instead of silently moving them. Unapproved drafts can be regenerated, and the optional auto-draft setting refreshes drafts on changed imports/sync. No automated calendar writes.

Google integration now reads bounded text message bodies (not attachments) and selected calendars, including busy/free status, updates and reported cancellations; authorization remains on your device. The parser is conservative and heuristic: review ambiguous wording, exact dates, durations, status and source timezones. Unrecognized formats need confirmation. Model and cloud OAuth are still optional; live Gmail/Google Calendar reads/writes require your own OAuth. Google snapshots are not a guarantee of global real-time availability; refresh before approving/publishing. Calendar planning data stays within the same authenticated workspace when Supabase is configured.

Tests: `python -m unittest discover -s tests -p 'test*.py' -v`, `npm run build`, `npm test`, `python tests/http_flow.py`. GitHub Actions runs all tests on every branch push and PR, on two Python versions; v* tag releases are gated by the full test matrix. Manual Vercel deployment is gated on tests and configured repository secrets. Configure required checks/branch protection and the Vercel production environment in GitHub. Do not enable ungated Vercel auto-deploys if strict gating is needed. Source releases intentionally exclude the user's private migration or SQLite data.

### Résumé template tailoring
From a job's Prepare application dialog, select an existing one-page PDF from the private vault and choose the text spans to revise. The server preserves the source, reuses original fonts where possible, rejects changed numeric facts or overflow, checks unaffected text and pixels, renders a preview and saves a separate job-linked document only after approval. Keyword overlap is a diagnostic, not an ATS score. The editor does not automatically rewrite content or send it to external providers; verify all factual wording yourself. Scanned or complex PDFs, missing font glyphs, and overlapping spans may be rejected rather than silently reflowed. Select the saved document separately when approving an application.

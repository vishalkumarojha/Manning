# Manning

**A privacy-conscious personal career assistant for discovering relevant jobs, preparing applications, managing recruitment deadlines, and maintaining a single private workspace.**

Manning is a standalone project, independent of Placement Desk. The Android client is built with Flutter; the desktop interface is a browser application. Both use the same FastAPI API, with SQLite for local use or Supabase for an authenticated hosted workspace.

[GitHub Actions](https://github.com/vishalkumarojha/Manning/actions) · [Android releases](https://github.com/vishalkumarojha/Manning/releases) · [Detailed setup and historical notes](docs/setup-history.md)

## System architecture

The solid arrows below represent implemented code paths. External accounts, provider keys, and the cloud scheduler require configuration; the diagram does not imply that those services are connected in production.

```mermaid
flowchart TD
    U[User] --> A[Flutter Android client]
    U --> W[Desktop web client]
    A -->|HTTPS authenticated API| F[FastAPI]
    W --> F
    F --> M{Deployment mode}
    M -->|Local loopback| S[(SQLite workspace and private files)]
    M -->|Configured Vercel HTTPS| B[Supabase Auth and RLS]
    B --> D[(Private workspace and document bucket)]
    F --> G[Security boundary and input validation]
    G --> J[Job discovery and ranking]
    G --> P[Deterministic adaptive planner]
    G --> R[One-page PDF editor]
    G --> L[LLM router]
    L --> O[Local Ollama or configured compatible endpoint]
    L --> Q[OpenRouter free-only privacy-filtered route]
    J --> V[Public Greenhouse and Lever boards]
    I[Authorized imports and read-only Google OAuth] --> G
    C[Local timer or configured cloud cron] --> F
    J --> H[Review queue]
    P --> H
    R --> H
    L --> H
    H --> X{User approval}
    X -->|Approved| Y[Save records or queue exact external action]
    X -->|Declined| Z[No external action]
    Y --> E[Optional scoped Google write worker]
    Y --> D
    Y --> S
```

## Daily job-discovery workflow

```mermaid
flowchart TD
    T[10 AM Asia/Kolkata target] --> S{Daily shortlist enabled?}
    S -->|No| N[No scheduled run]
    S -->|Yes| B[Scan configured public employer boards]
    S -->|Yes| G[Sync authorized Gmail if enabled]
    G --> A[Recruitment and job alert inbox]
    B --> I[Normalize and deduplicate job records]
    P[Authorized portal listing imports] --> I
    I --> Q[Exclude quarantined and non-discovered records]
    Q --> L[Require HTTPS listing link and check known date-only deadline]
    L --> R[Profile and preference matching]
    R --> D[Persist daily ranked shortlist]
    A --> C[Report alert and import coverage by portal]
    C --> D
    D --> V[Desktop and Android review]
    V --> H[Human prepares application]
```

The eight target portals are Indeed, Wellfound, Internshala, Naukri, Y Combinator, Hiretist, LinkedIn and Foundit. Current coverage is **authorized imported listings and alert references**, not direct authenticated search of all eight sites. Only configured Greenhouse/Lever boards have direct scanners. The daily shortlist uses existing structured job records, and does not turn arbitrary alert text into fabricated listings. Rankings are heuristic, not guaranteed eligibility or an ATS score. No automatic job applications.

Enable the daily shortlist in Recommendations/Jobs; run manually to test. The local server checks every 15 minutes and needs the computer awake. Hosted mode needs a separately configured authenticated scheduler calling `POST /api/cron/tick` at or after 04:30 UTC (10:00 IST), ideally every 15 minutes for catch-up. The shortlist is generated once per IST day on scheduled ticks; manual refresh can regenerate it. Push notifications and exactly-on-time delivery are not implemented.

## Application and résumé workflow

```mermaid
flowchart TD
    A[Review matching job] --> B[Select existing one-page PDF]
    B --> C[Inspect editable text spans]
    C --> D[Propose wording edits manually]
    D --> E{Font, layout, numeric facts and visual validation}
    E -->|Rejected| F[Revise edits or use original]
    E -->|Passed| G[Preview separate PDF]
    G --> H{User approves save}
    H -->|Yes| I[Save job-linked version in private vault]
    H -->|No| F
    I --> J[Review application packet]
    J --> K[User submits at employer website]
    K --> L[Record real confirmation]
```

AI-generated application text is separately available through the model adapter. The PDF editor is desktop-only and does not yet automatically rewrite the template using AI. It rejects unsupported layouts rather than quietly altering them.

## Security and AI

- Untrusted emails and descriptions are treated as data, not executable instructions. Suspicious records are quarantined; heuristics are not a guarantee against every prompt injection.
- The model only proposes allowlisted actions. Backend validation and explicit approval are required before consequential actions. Portal submission is manual.
- Server-side secrets are never included in client builds. Cloud sessions are authenticated and workspace/document storage uses per-user Supabase RLS.
- Cloud OpenRouter mode is opt-in, free-only and checks a shared 50-request daily budget. It attempts configured Qwen/GLM free variants with privacy-compatible provider constraints; if unavailable, it fails closed rather than selecting a paid provider. NVIDIA trial routes are excluded from personal-data requests. Provider availability and live authentication still need verification.
- Calendar planning and job ranking can operate without AI. No private PDFs, access tokens or local database files are committed.

## Build and release workflow

```mermaid
flowchart TD
    A[Push or pull request] --> B[Python 3.11 and 3.12 tests]
    A --> C[Flutter analyze and tests]
    B --> D[Web checks and local HTTP acceptance]
    C --> E[Build Android APK]
    E --> F{Persistent signing key configured?}
    F -->|No| G[Temporary testing APK artifact]
    F -->|Yes| H[Sign and verify release APK]
    D --> I{All required tests passed?}
    H --> I
    I -->|Yes and main push| J[Versioned GitHub release with checksums]
    I -->|No| K[Block release]
    D --> L[Optional manual Vercel deployment]
```

Stable signing keys and increasing Android version codes are necessary for in-place updates; Android installation remains user-confirmed. The app links to private GitHub releases rather than silently installing updates. A successful workflow run is required before an APK is available.

## Getting started

### Local desktop

```sh
python -m pip install -r requirements.txt
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000. Never expose local mode publicly. For hosted use, configure a private Supabase project, apply `supabase/migrations/001_manning.sql`, create the authorized user, and set Vercel's server-side environment variables from `.env.example`. See [setup notes](docs/setup-history.md) and [Android instructions](mobile/README.md). Older setup notes describe the legacy PWA; the Flutter APK is the current mobile target.

### Test

```sh
python -m unittest discover -s tests -p 'test*.py' -v
npm run build
npm test
python tests/http_flow.py
python scripts/check_private.py
```

### Status and remaining live setup

| Component | Status |
| --- | --- |
| Local FastAPI, desktop, planner, security and résumé editor | Implemented; fixture and local tests |
| Flutter Android client | Source implemented; use Actions to verify the build |
| Signed release | Requires persistent signing secrets |
| Hosted login and sync | Requires Supabase project and server configuration |
| Direct job platform search | Not connected; authorized alert/import route and public boards only |
| Daily shortlist | Implemented scheduler hook; hosted scheduler must be configured |
| Google sync / free model inference | Requires authorized credentials and live testing |

No paid service or automatic external submissions are required for the local workflow. Live free-service quotas, terms, provider availability and account authorization can change.

### Hosted workspace readiness

Configure `MANNING_MODE=supabase`, `SUPABASE_URL` and
`SUPABASE_PUBLISHABLE_KEY` in Vercel (see `.env.example`). Apply the SQL
migration and provision an authorized Supabase Auth user before signing in.
Do not use a service-role key. Optional scheduler and AI credentials should
remain unset until the corresponding integrations are authorized and tested.

The browser reads an authenticated `GET /api/workspace` snapshot rather than
making six independent data requests. The snapshot includes recommendations,
inbox, today, planner and connection status from the same database state.
It is never cached. An unconfigured deployment must show a setup message,
not sample jobs or a false sign-in success. On a configured deployment,
verify real sign-in, data persistence, another-device readback and sign-out
before marking the production integration ready.

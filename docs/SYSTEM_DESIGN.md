# Habitly system design

## Scope

Habitly is a single-person health journal and installable web application. It combines meal and workout records, imported glucose samples, InBody assessments, English speech transcription, Antigravity chat, and scheduled browser notifications. It does not provide treatment or insulin dosing recommendations.

## Architecture

```mermaid
flowchart TD
    Browser[Browser / installed PWA] -->|HTTPS| Edge[HTTPS reverse proxy or Cloudflare Tunnel]
    Edge --> Gateway[Python HTTP gateway :18965]
    Gateway --> Records[Record API :8765]
    Gateway --> Voice[English transcription :18966]
    Gateway --> ChatDB[(Chat queue and audit SQLite)]
    Gateway --> InBodyDB[(InBody SQLite and report files)]
    Gateway --> PushDB[(Notification settings and delivery SQLite)]
    Records --> Meals[(Meals / workouts / glucose SQLite)]
    ChatWorker[Chat worker] --> ChatDB
    ChatWorker -->|Validated record operations| Records
    InBodyWorker[InBody import worker] --> InBodyDB
    Analysis[Meal / workout analysis worker] --> Meals
    ChatWorker --> AGY[Antigravity CLI and configured model]
    InBodyWorker --> AGY
    Analysis --> AGY
    Scheduler[Notification scheduler] --> Meals
    Scheduler --> PushDB
    Scheduler -->|Encrypted Web Push| Push[Browser push service]
    Push --> Browser
    Nightscout[Optional Nightscout bridge] --> Meals
```

Only the gateway is published. Other containers communicate on the private Compose network. The original host deployment can also use loopback services and systemd. Docker packaging does not move or replace an existing host deployment automatically.

## Services and configuration

| Service | Responsibility | Persistence |
| --- | --- | --- |
| `web` | Frontend, same-origin API gateway, chat/InBody/notification APIs | App state volume |
| `backend` | Record validation, CRUD, barcode lookup, glucose reports, CSV export | Meal data volume |
| `notifications` | Evaluate schedule, avoid duplicate sends, send Web Push | App state plus read access to meal data |
| `chat-worker` | Execute queued conversations and validated changes | Chat queue and audit |
| `inbody-worker` | Read uploaded report images/PDFs with Antigravity | Import queue, original uploads, assessment history |
| `analysis-worker` | Drain pending nutrition analysis and workout drafts | Meal database, photos, draft queue |
| `voice` | Tiny English live transcription; base English final pass | Public model cache only; no audio files |
| `nightscout-sync` | Optional HTTPS read from an existing Nightscout instance | Imported samples in meal database |
| `cloudflared` | Optional temporary HTTPS tunnel | No application records |

The `.env.example` file lists deployment configuration with placeholders. Real URLs, email addresses, tokens, VAPID keys and local credential paths belong in an ignored `.env`. Antigravity credentials are an external runtime mount, never an image layer. Time calculations use `HABITLY_TIMEZONE` with an IANA zone; configure `Africa/Cairo` for Cairo schedules. UTC timestamps remain suitable for storage and cross-service comparison.

## Data model

The record database is `/data/meals/meals.sqlite3` in Docker. Its principal tables are `meals`, `meal_parts`, `meal_components`, their photo associations, `daily_targets`, `nightscout_readings`, `workout_sessions`, `workouts` and `workout_presets`. UUIDs identify editable records. Cascading foreign keys keep associated records consistent. Glucose records contain source IDs, UTC sample times and mg/dL values. `meal-log.csv` is an export, not the primary source of truth.

App state under `/data/state` contains separate SQLite stores for conversations, InBody history, and notifications. Chat jobs retain status, idempotency IDs, mutation-started state, replies and before/after receipts. InBody imports retain content hashes, processing state and source uploads; assessments retain extracted metrics and dates. Notification state retains subscriptions, preferences and send/deduplication state. Runtime source files define the exact schema and migration behavior.

## Important flows

### Meal creation and analysis

1. The browser submits a meal with text, optional pictures and/or barcode components.
2. The record API validates and saves it immediately.
3. The analysis worker detects pending work and asks Antigravity for schema-constrained nutrition data.
4. Python validates the response and writes supported fields. CSV export is refreshed.
5. Browser polling updates the visible meal. Explicit user edits remain part of normal record validation.

### Chat and database changes

The gateway enqueues one active request per conversation and deduplicates client IDs. The worker supplies recent context and a bounded record snapshot. Additional model-requested SQL is restricted to read-only queries with limits. Proposed writes pass field/type/range validation and supported APIs; the model has no general shell or database-write tool. Applied changes produce receipts. A job that may have begun mutations is not offered for automatic retry, preventing accidental replay after uncertain failures.

### InBody report import

Uploaded reports enter a persistent import queue. The worker converts supported pages/images and asks Antigravity to extract supported fields. Values are validated before an assessment is saved. History, metric trends and interactive body-region views use stored assessments; unavailable measurements remain unavailable rather than invented.

### Voice

The browser captures microphone audio after permission is granted and sends bounded, mono PCM WAV clips to the gateway. Live and final modes use separate inference locks and English models. Audio is processed in memory and is not persisted. The model cache contains public weights. The interface provides visible listening/transcribing states, cancellation and recoverable errors.

### Scheduled notifications

The schedule is evaluated in the configured local timezone. Weekly summaries are due Saturday at 12:00 and describe the previous seven days of recorded glucose ranges. Daily missing-meal reminders are due at 12:00 for breakfast, 19:00 for lunch and 23:00 for dinner. A reminder is suppressed when a corresponding meal is already recorded in its configured meal window. Settings, opt-in permission, duplicate suppression, expired-subscription handling and an in-app history are part of the notification implementation. The precise meal windows and delivery grace policy are defined in `docs/NOTIFICATIONS.md` and the scheduler source.

Delivery requires a registered browser subscription, valid VAPID configuration, HTTPS and browser/OS support. Scheduling a push request is distinct from the operating system displaying it immediately. On iOS, web push requires installation to the Home Screen and notification permission from a user action.

## External integrations

Antigravity remains the authenticated AI provider. Its executable must match the Docker host architecture and be compatible with the image runtime. The same writable authentication directory must not be shared concurrently between host and container agents unless the CLI supports that arrangement; use a dedicated authenticated Docker directory. If Antigravity attaches to a separate host agent process, its workspace paths must also be visible to that process. Validate a text and image request before enabling production workers.

Nightscout integration is optional and reads an existing HTTPS instance through `/api/v1/entries.json`. The generic bridge imports at most 10,000 current samples per fetch, skips duplicate source IDs, validates glucose bounds and refreshes meal/workout glucose associations. It does not provision LibreLinkUp, import account credentials, or guarantee historical backfill beyond the source response. Existing host synchronization is independent.

Barcode lookup can call Open Food Facts / Open Products Facts. Web Push uses the subscription's browser push endpoint. Model downloads fetch public faster-whisper weights on first voice startup. These services require outbound network access.

## Security and operational boundaries

The app currently follows the requested single-user, password-free deployment model. Anyone who can reach its public address can access exposed records and mutation endpoints. A private GitHub repository does not change runtime access. Same-origin write checks, explicit API validation, restricted model tooling and CSP provide additional boundaries; they are not user authentication.

Secrets, reports, databases, audio, screenshots and local development environments are excluded from Git and the Docker build context. Public fonts and barcode assets retain their licenses. Containers run as UID 1000 without extra capabilities. Persistent storage and credentials should be readable only by the deployment owner, and host backups should be encrypted.

SQLite supports this single-user, low-concurrency design. Workers use persistent queues and bounded processing rather than long-running browser HTTP requests. The gateway is threaded; services can restart independently. Do not start duplicate workers against the same queue unless their claiming/recovery behavior has been reviewed for that topology.

## Backups and recovery

Back up both meal and app-state volumes together, including photos and InBody uploads. Use SQLite's online backup API or stop writers before copying database files; copying a live database without its WAL is unsafe. Treat exports as supplementary. Restore into a separate Compose project and verify sample counts, meal/photo links, assessments, targets, notification settings and chat audit history before switching traffic. Rotate subscriptions and VAPID credentials deliberately: replacing a VAPID key pair can require users to subscribe again.

## Testing and known limits

The application checks live under `checks/`; Docker checks use an isolated Compose project and synthetic data. Existing test reports are historical evidence for the exact revision they describe. Authentication to a real Antigravity account, live Web Push display, physical iPhone microphone/camera permissions and a complete health-data migration require environment-specific validation. See `docs/DOCKER.md` for reproducible deployment and container checks.

## Ingredient and recipe nutrition

The Antigravity nutrition skill now uses a pinned Nutri-MCP build with three read-only food tools: name search, normalized food macros and quantity-aware recipe totals. Meal descriptions and foods identified from photos feed the ingredient lookup. Only food queries/IDs and quantities go to food providers. The runtime exposes these tools through an eager workspace allowlist while preserving command, file-write and unrelated MCP restrictions. USDA credentials are runtime-only; limited demo access is unsuitable for normal operation. See [nutrition integration](NUTRI_MCP.md) for source provenance, upstream corrections and setup.

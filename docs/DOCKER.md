# Docker deployment

## Prerequisites

Use Docker Engine with Compose v2 on a Linux host. The default stack needs no existing health data or AI account to start. Antigravity workers require a compatible authenticated CLI; voice uses public model downloads. Configure a real HTTPS address for browser microphones and Web Push.

```bash
cp .env.example .env
chmod 600 .env
# Edit the deployment URL, timezone, VAPID settings and any optional integrations.
docker compose build
docker compose up -d backend web notifications
docker compose ps
```

The gateway binds to `127.0.0.1:18965` by default. Change `HABITLY_HTTP_PORT` if another deployment uses that port. Never check a populated `.env` into Git. The base image contains source and libraries, not saved meals, reports, credentials or speech models.

### Notification setup

Leave the VAPID key overrides blank to generate a key pair in the persistent `state` volume. The scheduler writes the private key with owner-only permissions, and the gateway exposes the public key for browser subscription. Alternatively supply a matching key pair at runtime; use base64 DER for the private-key environment value, or mount a PEM file and provide its container path. Set `HABITLY_VAPID_SUBJECT` to a real contact URL or `mailto:` address in your private `.env`.

Open Habitly over HTTPS, use the notifications control and opt in from each device. On iOS, add the app to the Home Screen before enabling push. Without an active push subscription, scheduled messages remain available in the in-app inbox. [Notification behavior](NOTIFICATIONS.md) explains local schedules, meal classification and delivery limits.

### Antigravity

Install and authenticate the Antigravity CLI separately, using a dedicated directory for this deployment. Set `ANTIGRAVITY_BIN_PATH` to the executable and `ANTIGRAVITY_AUTH_PATH` to its `.gemini` directory in `.env`. The executable must match the host CPU architecture and be compatible with Debian bookworm. Both paths must exist; Compose deliberately refuses to create missing bind paths. The container runs as UID/GID 1000, which must be able to use the authentication directory. Credentials may need to be writable for token refresh.

```bash
docker compose --profile ai run --rm --no-deps chat-worker /usr/local/bin/agy --version
docker compose --profile ai up -d chat-worker inbody-worker analysis-worker
```

A successful version check does not prove authentication or image access. Validate a harmless text request and an isolated sample report before connecting production records. Some CLI installations attach to a host agent; ensure that process can see the same workspace paths, or configure an independent container agent. Do not silently share a running host agent's credential/session files.

### English voice

```bash
docker compose --profile voice build voice
docker compose --profile voice up -d voice
```

The first start downloads `tiny.en` and `base.en` faster-whisper weights into the persistent `models` volume. Startup can take several minutes. Later starts reuse the cache. Audio remains in memory. Check container health before using the microphone. `HABITLY_MODEL_DIR=/data/models` and `HABITLY_VOICE_HOST=0.0.0.0` are set by Compose.

### Glucose source

An existing Nightscout deployment can be connected without copying its account files. Set `NIGHTSCOUT_URL` to the HTTPS instance and `NIGHTSCOUT_API_TOKEN` to an API access token when needed.

```bash
docker compose --profile nightscout up -d nightscout-sync
```

The bridge fetches the source's latest 10,000 entries on the configured interval and skips duplicates. It is not a LibreLinkUp account connector or a full-history migration tool. The source token is passed only at runtime. Logs omit source URLs and records.

### Temporary HTTPS tunnel

```bash
docker compose --profile tunnel up -d cloudflared
docker compose logs cloudflared
```

Cloudflare prints a temporary `trycloudflare.com` URL. Set `HABITLY_PUBLIC_URL` to the resulting URL and recreate `web` and `notifications`. A new tunnel may receive a new address. Existing browser permissions and push subscriptions are tied to an origin and may need renewal when it changes. For a permanent address, configure an owned domain and managed tunnel/reverse proxy separately.

## Persistence and backup

Compose creates project-scoped `meals`, `state` and `models` volumes. `meals` contains the record database, CSV export, photos and temporary AI workspaces. `state` contains conversation/audit state, InBody uploads/history and notification state. `models` contains replaceable public weights. `docker compose down` retains volumes; `down -v` deletes them.

Before migrating existing data, stop writers or use SQLite's backup API, preserve permissions, copy associated images and app state, and validate the restored copy. This repository does not automatically import a host's personal database. Backups contain health information and subscription endpoints; protect them accordingly.

## Development and hot reload

The production Compose stack disables automatic source reload. For local development, bind-mount source intentionally and set `HABITLY_HOT_RELOAD=1`; retain persistent volumes and avoid including credentials in the source mount. The frontend hot-reload helper preserves supported drafts and selected navigation. Existing host deployments can continue running independently.

## Container checks

Run `python3 checks/test_docker.py` from the repository root after building `habitly:local`. The test uses a uniquely named Compose project, an unused loopback port and fresh volumes, checks the real gateway and record API, recreates a container to verify persistence, and cleans up only its own resources. It never migrates or tests against the production database. Environment-specific voice downloads, AI authentication and real push delivery need separate validation.

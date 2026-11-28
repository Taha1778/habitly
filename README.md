# Habitly

A personal health web app for glucose reports, meals, activity, InBody history and Antigravity chat. Includes a dark interface, expanding icon navigation, live English dictation, report uploads and interactive charts.

## Run with Docker

```sh
cp .env.example .env
# Set deployment settings and credentials locally in .env.
docker compose up --build -d
```

Open [Habitly locally](http://localhost:18965). Persistent Docker volumes hold records, uploads, notification subscriptions and encryption keys. The repository contains application source and synthetic test fixtures; it does not contain personal health records or credentials.

The base stack runs the web gateway, records backend and notifications worker. Optional profiles enable Antigravity workers, local speech transcription, Nightscout glucose sync and Cloudflare hosting. See [Docker setup](docs/DOCKER.md) for profiles, platform requirements, volumes, backups and deployment instructions. Antigravity requires a separately installed executable and authenticated account; neither is included in the image.

## Notifications

Weekly time in glucose ranges is scheduled for Saturday at noon. Missing-meal reminders are scheduled for breakfast at noon, lunch at 7 PM and dinner at 11 PM in `HABITLY_TIMEZONE`. Explicit meal categories override time-based classification. Enable notifications from the bell panel. On iPhone, install the app on the Home Screen first.

See [notification setup and behavior](docs/NOTIFICATIONS.md). Browser permission and a supported push service are required for background delivery.

## Configuration and privacy

Use `.env` for deployment URLs, timezone, data locations, AI configuration and credentials. `.env.example` contains placeholders only. Runtime records, photos, model files, credentials and test artifacts are excluded from Git and Docker build context. The public frontend receives only the configured timezone and public push key.

This app has no login, as requested. Anyone with its deployed URL can read and change its records. Deploy only at an address whose access model suits your use.

The service worker caches the offline page and application icons; health records and photos are not cached for offline use.

## Documentation

- [System design](docs/SYSTEM_DESIGN.md)
- [Interface design](docs/DESIGN.md)
- [Docker deployment](docs/DOCKER.md)
- [Notifications](docs/NOTIFICATIONS.md)
- [Antigravity nutrition skill and Nutri-MCP](docs/NUTRI_MCP.md)
- [Chat camera and barcode scanning](docs/CHAT_CAPTURE.md)
- [System test report](checks/TEST_REPORT.md)

## Development and checks

Run `python3 server.py` with an existing backend configured by `HABITLY_BACKEND_URL`. Source hot reload is enabled by default outside Docker; Docker production mode disables it. The UI uses buildless HTML, CSS and JavaScript, with self-hosted fonts and barcode vendor assets.

Checks live in `checks/`. Browser checks use Playwright; install its browser runtime separately. Use isolated databases for tests. Set `HABITLY_URL` to select a deployment; `HABITLY_BROWSER_IP` optionally supplies a browser-only DNS override. Docker checks run an isolated stack and do not migrate live records. Test reports distinguish fixtures from real AI and transcription calls.

# Docker validation

Validated on Linux ARM64 with Docker Engine 29.1.3 and Compose 2.40.3. Tests used a fresh project, random loopback port, synthetic meals and disposable named volumes. The running personal deployment and its records were not used or moved.

## Actual builds

- Runtime image: built successfully from Python 3.12 / Debian bookworm.
- Voice image: built successfully with faster-whisper and native inference dependencies.
- Externally mounted native Antigravity CLI: `agy --version` returned `1.5.18` inside the runtime image. This checks runtime compatibility, not authenticated AI processing.

## Integration checks: 18/18 passed

1. Complete Compose configuration validates.
2. Runtime image defaults to a non-root user.
3. Image excludes populated `.env`, speech models and SQLite records.
4. Gateway and record API start and become healthy.
5. Gateway serves Habitly UI.
6. Security headers and CSP remain present.
7. PWA manifest is served.
8. Fresh isolated record store is empty.
9. Synthetic meal creation crosses gateway and backend.
10. Created meal is readable through the gateway.
11. Meal persists after forced backend container recreation.
12. Writes without an Origin header are rejected.
13. Meal deletion crosses gateway and empties the test store.
14. Targets API is accessible across the container network.
15. Bundled backend and Antigravity helpers import correctly.
16. Notification scheduler creates persistent VAPID keys; private key permissions are 0600.
17. Notification scheduler stays running without a restart.
18. Redistributed font and barcode licenses are present.

Reproduce with `python3 checks/test_docker.py` after building `habitly:local`. The test removes only its own project and volumes in a `finally` block.

## Additional voice container checks

Started the built voice image against a read-only mount of the public model cache. `/health` returned `{"ready":true}`. A real PCM WAV silence request to `/transcribe` returned an empty transcript as expected. The temporary container was removed. No microphone audio or health records were mounted.

## Limits

These checks do not claim authenticated Antigravity inference from Docker, real Web Push arrival on a phone, downloading voice weights into an empty cache, migration of existing health records, or physical microphone/camera validation. Those integrations require deployment-specific checks. Existing application test reports describe their own scopes and revisions.

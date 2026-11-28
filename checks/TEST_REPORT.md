# Habitly system checks

**128/128 checks passed** across the original 11 areas, with at least 10 named checks per area. This original run predates notification and Docker packaging; additional verification is listed below.

| Area | Passed |
| --- | ---: |
| Meal database and nutrition analysis | 10 |
| Activity and nutrition targets | 10 |
| Chat and Antigravity database changes | 10 |
| API validation and access controls | 10 |
| InBody charts, forms and hot reload | 12 |
| InBody record storage | 12 |
| InBody report imports and extraction | 19 |
| English voice dictation | 12 |
| Meal composer, photos and barcode flows | 12 |
| Navigation, typography, themes and PWA | 11 |
| Glucose reports | 10 |

## Evidence

- `checks/test_system_records.py`: 50 isolated database/API/browser checks, including real Antigravity chat create/read/update/delete and meal analysis.
- `checks/test_inbody_backend.py --real-ocr`: 31 record/import checks including real extraction of a clear fictional report and review of an ambiguous image.
- `checks/test_voice_navigation.py`: 35 published HTTPS browser checks.
- `checks/test_glucose_reports.py`: 10 published HTTPS browser checks with synthetic glucose fixtures.
- `checks/test_inbody_hot_reload.py`: 2 published HTTPS checks preserving active InBody work.

Detailed machine-readable results and screenshots are in `.impeccable/review/system`, `.impeccable/review/inbody` and `.impeccable/review/glucose`.

## What the checks establish

Actual Antigravity calls extracted the correct current assessment while ignoring an older history entry, left an unreadable report for review, created/read/edited/deleted an isolated InBody assessment, and saved nutrition for an isolated meal. Browser tests exercised interactive graphs, body segments, date/metric selectors, validation, retry, permission denial, cancellation and persistence through the real HTTP gateway where applicable.

Testing found and fixed meal Enter submitting before dictation finished, concurrent InBody edits losing fields, deleted-record resurrection, original-report cleanup, and form/upload hot reload interruptions.

## Practical limits

All record-changing checks used isolated databases and fictional reports. Glucose chart edge cases, barcode lookup errors and some device failures use explicit browser fixtures. Voice tests used real local transcription with prerecorded English speech and simulated Chromium microphone hardware. Physical iPhone microphones/cameras and live package barcode scanning were not available for these checks. Manufacturer app algorithms and sensor hardware were not tested.

## Run the checks

```sh
cd /path/to/habitly
python3 checks/test_system_records.py
.inbody-venv/bin/python checks/test_inbody_backend.py --real-ocr
python3 checks/test_voice_navigation.py
python3 checks/test_glucose_reports.py
python3 checks/test_inbody_hot_reload.py
```

Public browser checks use `HABITLY_URL` and optional `HABITLY_BROWSER_IP` from local environment settings. Update those settings if the tunnel address changes. Isolated system checks require local ports 18967 and 18969 to be free.

## Notification, configuration and Docker verification

- [Notifications](NOTIFICATION_TEST_REPORT.md): 81 passing checks across storage, scheduling, delivery, browser UI and service worker.
- `test_notification_gateway.py`: 15 isolated HTTP integration checks passed.
- `test_chat_meal_types.py`: 11 isolated chat and meal category checks passed.
- `test_configuration.py`: 14 environment and privacy checks passed.
- [Docker](DOCKER_REPORT.md): 18 isolated container checks passed; actual runtime and voice images built.
- Glucose browser suite: 10 checks passed again after runtime timezone configuration changes.
- InBody hot reload suite: 2 checks passed again after configuration changes.

The new independent feature suites add **139 passing checks**. Repeated glucose and hot reload runs are regression reruns, not additional unique checks. Physical-device push receipt remains unverified; use the app’s explicit test button on the intended device.

## Compact InBody upload control

`test_inbody_upload_action.py`: **11/11 checks passed** against the published source with isolated API fixtures, including real file chooser activation, multiple reports, upload failure recovery, manual entry, responsive layouts and source hot reload. Mobile and desktop screenshots were visually inspected. No personal records were modified.

## Food and recipe nutrition skill

[Nutri-MCP verification](NUTRI_MCP_REPORT.md): 13 runner/configuration checks, 28 adapter/MCP checks and a real Antigravity ordinary-food scenario. USDA demo rate limits are documented; the private USDA key has been configured and validated for regular food lookups.

## Chat camera and barcode capture

[Chat capture verification](CHAT_CAPTURE_REPORT.md): 39 media/API checks, 27 browser checks, 10 new exact product lookup checks and two actual Antigravity smoke scenarios passed. All record-changing tests used isolated data. Physical phone camera optics remain unverified.

# Notification checks

## Results

| Area | Checks | Result | Method |
| --- | ---: | --- | --- |
| Storage and validation | 18 | Passed | Temporary notification database; synthetic subscriptions and meal labels |
| Schedule and glucose summary | 22 | Passed | Frozen timezone-aware times; isolated synthetic meal/CGM database |
| Delivery queue and retry behavior | 12 | Passed | Fake push provider; no outbound push requests |
| Browser interface | 19 | Passed | Chromium with deterministic API and browser-permission fixtures |
| Service worker | 10 | Passed | Push/click event harness with fake browser clients |
| **Total** | **81** | **Passed** | No saved personal health records modified |

Commands:

```sh
python checks/test_notifications_backend.py
python checks/test_notifications_scheduler.py
python checks/test_notifications_browser.py
node checks/test_notifications_sw.js
```

The browser suite requires Playwright and installed Chromium. Its default `https://habitly.test` origin is served entirely by intercepted fixture routes; no DNS or external deployment is required. Screenshots are generated locally at mobile 390×844 and desktop 1280×900 dimensions and were inspected for layout, overflow, readability, existing navigation, and control accessibility.

## Behaviors covered

- Saturday noon, daily noon/7 PM/11 PM, timezone conversion, before/after boundaries, catch-up windows, and restart idempotency.
- Main meal labels, automatic classification, snacks, previous-day exclusion, and newly saved meals cancelling pending reminders.
- Five glucose ranges, trailing-seven-day boundaries, no-data copy, and percentages based only on recorded samples.
- Per-device inbox separation, mark-read scoping, schema validation, allowed push provider endpoints, key validation, and test rate limiting.
- Preferences preserving subscriptions, pause/resume behavior, explicit permission gesture, denied/unsupported browsers, iPhone Home Screen help, and error recovery.
- Push expiry, retry backoff, bounded attempts, provider 410 cleanup, disabling preferences after enqueue, and avoiding repeated sends after success.
- Service worker display/click behavior, existing-window focus, cold opening, safe same-origin routing, escaped notification text, and meal composer preselection.

## Limits

These checks prove the application’s scheduling, storage, interface, and push payload handling under controlled conditions. They do not establish delivery by Apple/Google/Mozilla on a physical device or exercise an actual Web Push subscription. OS permission prompts, locked-screen delivery, Focus mode, background restrictions, and physical iPhone installation require an explicit user-enabled **Send a test** on the intended device. The report does not claim a hardware end-to-end push test.

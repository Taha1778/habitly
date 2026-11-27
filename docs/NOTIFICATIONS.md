# Notifications

Open the bell in Habitly’s header to view the inbox and change this device’s preferences. Scheduled notifications are saved in the inbox even when browser push is disabled. The five navigation tabs retain their existing behavior.

## Schedule

All times use `HABITLY_TIMEZONE`. The deployed instance uses `Africa/Cairo`; a fresh deployment defaults to `UTC`. Configure an IANA zone in the private `.env` file before starting the workers.

| Notification | Local time | Condition |
| --- | --- | --- |
| Weekly glucose summary | Saturday, 12:00 PM | Weekly summaries enabled on this device |
| Breakfast reminder | Daily, 12:00 PM | Meal reminders enabled and breakfast absent |
| Lunch reminder | Daily, 7:00 PM | Meal reminders enabled and lunch absent |
| Dinner reminder | Daily, 11:00 PM | Meal reminders enabled and dinner absent |

A meal’s explicit type takes priority. With **Automatic by time**, the worker classifies the saved meal timestamp into breakfast before noon, lunch from noon to 7:00 PM, and dinner from 7:00 PM until midnight. **Snack** does not satisfy a main-meal reminder. Choose a type when adding or editing a meal when its time differs from this routine.

Weekly summaries use the trailing seven days ending at the scheduled Saturday noon. Time-in-range percentages describe available glucose readings; gaps are not estimated. The summary distinguishes available readings from complete coverage and does not provide treatment advice.

The scheduler checks approximately once per minute. Daily reminders have a 15-minute catch-up window; weekly summaries have a two-hour catch-up window. A prolonged outage does not produce a backlog of stale reminders. A persistent per-device, per-kind, per-day key prevents duplicates when the worker restarts. Delivery itself depends on the device and push provider.

## Enable notifications on a device

1. Open Habitly over HTTPS and tap the header bell.
2. Select **Enable device notifications** and allow the browser’s permission request.
3. Select **Send a test** to verify this device.

Permission is requested only after this explicit action. **Pause device notifications** stops push for that device; its inbox remains available. Weekly summaries and meal reminders can each be switched off separately for that device. Clearing browser storage creates a new device identity; preferences are not tied to a login.

On iPhone and iPad, open Habitly in Safari, choose **Share → Add to Home Screen**, open that installed app, then enable notifications. Web Push requires a supporting iOS/iPadOS version and an installed Home Screen web app. A normal browser tab or an embedded browser may not offer push. The interface displays installation instructions, permission denial recovery, and an inbox fallback when push is unavailable.

## Storage and delivery

The private state directory contains `notifications.sqlite3`, VAPID keys, subscription endpoints, and notification text. These are runtime data, not repository files. Keep them in a persistent volume with restrictive file permissions. Configure the VAPID contact through private environment configuration. Only the public VAPID key is exposed to the browser.

The gateway validates subscriptions and stores preferences. The notification worker reads glucose and meal records, queues matching notifications, and sends encrypted Web Push. Push payloads contain a notification title, body, destination, and stable identifier. The service worker displays the notification; clicking one focuses an existing Habitly window or opens the application. Meal reminders open the appropriate meal composer, and the weekly summary opens the time-in-range report. Cross-origin destinations are rejected.

Sensitive health APIs, photos, and notification inbox responses are not cached by the service worker. Its offline cache contains only public offline assets and app icons.

## Checks and limitations

- `python checks/test_notifications_backend.py`: isolated storage, input validation, device isolation, read state, rate limits, and preference persistence.
- `python checks/test_notifications_scheduler.py`: isolated records and frozen schedule times.
- `python checks/test_notifications_browser.py`: browser integration with fixture APIs and simulated browser permission/subscription behavior.
- `node checks/test_notifications_sw.js`: service-worker push and click event fixtures.

The browser checks do not send actual notifications to a personal device. Real iPhone hardware, OS delivery while the app is closed, Focus mode, and battery-management behavior require **Send a test** on the intended device after permission has been granted. Schedule and persistence checks do not establish delivery guarantees from Apple, Google, Mozilla, or the network.

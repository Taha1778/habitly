# Habitly interface design

## Product intent

Present glucose, meals, activity and body composition as a calm personal journal. The interface prioritizes the current reading, the next useful action and changes over time. Data entry should require few decisions and preserve drafts when work is interrupted.

## Visual foundation

- **Appearance:** night mode only, with navy surfaces, soft blue/violet accents, restrained borders and clear text contrast.
- **Typography:** locally served DM Sans. Use consistent sans-serif headings and compact labels; avoid decorative type and excessive weight changes.
- **Layout:** cards group related records, generous spacing separates sections, and dense measurements align on predictable baselines. Long labels and values wrap without obscuring actions.
- **Icons:** one consistent SVG vocabulary. Camera means photos, barcode shape means scanner, microphone means speech, and an upward arrow means send. Provide accessible names for icon-only controls.
- **Brand:** Habitly app icon and name. Keep redundant slogans, privacy badges and explanatory boilerplate out of the main navigation.

The actual CSS and SVGs in `public/` are the source of truth for colors, sizes and icon geometry. This document describes the intended system rather than creating a second token registry that can drift.

## Navigation and hierarchy

A persistent bottom navigation follows the established iOS-style pattern. Inactive tabs are recognizable icons; the selected tab expands and reveals its label. Selection is indicated through shape, color and text. Keep touch targets comfortable, account for the device's safe area, and ensure content and composer controls remain above the bar.

The sections are meals, glucose reports, workouts, Antigravity chat and InBody. Notification controls belong in an explicit settings/reminders surface rather than an extra primary navigation destination. Preserve the selected section across appropriate reloads.

## Data entry

The new-meal composer supports text, live English dictation, images and barcodes as complementary inputs. Date/time, portion and optional entered dose remain understandable. Show recording, upload, analysis and save states near the action that caused them. Errors state how to recover and retain useful input.

Chat uses a simple chronological conversation, a persistent draft and a composer. Model responses use readable plain text. Database changes appear as explicit saved-change receipts; failed or uncertain work must not imply success. Retry is offered only when replay is safe.

InBody starts with a report photo or screenshot, with manual editing available for corrections. History is chronological. Import states and uncertain/unavailable metrics stay visible. Interactive body maps and charts should point to stored assessments rather than introduce unsupported medical conclusions.

## Charts

Glucose reports use familiar daily pattern, time-in-ranges and historical comparisons, excluding sensor usage. Show units, selected dates, meaningful axes and a clear selected state. Interactions support tapping/hovering to inspect values, changing ranges and navigating dates. Do not use color as the only way to distinguish low, in-range and high readings.

Body composition graphs allow comparison over time and by metric/body region. Missing observations remain gaps or unavailable states. Units must remain consistent when switching views; a decorative silhouette must not obscure actual measurements.

## Motion

Use short, consistent transitions for tab expansion, selected states, dialog entry and small feedback. Preserve continuity and avoid content jumping. Respect `prefers-reduced-motion`; provide immediate usable states when motion is reduced. A pending AI request should communicate progress without theatrical or indefinite animation.

## Notifications

Notification enrollment starts with a user action and clear permission feedback. Present scheduled local times, enabled state and delivery history in the app. Weekly summaries describe available recorded data; missing-data states must be honest. Reminders should disappear from consideration when the matching meal has already been logged. Browser push display is not guaranteed solely by permission being granted.

## Responsive and accessible behavior

- Support narrow phones and wide desktop layouts without horizontal page overflow.
- Keep keyboard focus visible and prevent dialogs/composers from trapping essential controls.
- Use semantic buttons, labels and status regions; loading and errors should be announced appropriately.
- Do not place important values solely inside a hover interaction.
- Maintain readable contrast, minimum touch sizes and safe-area spacing.
- Handle empty history, sparse glucose samples, upload failures, rejected permissions, network loss and long content explicitly.

## Review checklist

Inspect the real published page at phone and desktop sizes. Review navigation, dialogs, input focus, dictation states, chart selection, empty/loading/error states and long values. Verify keyboard access and reduced motion. Use synthetic records for mutation tests; never create visual-test health records in a person's live database. Record what was actually tested, and distinguish simulated input from physical device validation.

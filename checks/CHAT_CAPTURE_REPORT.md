# Chat capture verification

| Suite | Passed | Scope |
| --- | ---: | --- |
| Chat media backend | 39 | Decoder/storage/guards 23; isolated HTTP 16 |
| Chat capture browser | 27 | Camera/photos 12; scanner/barcodes 12; layout/JS 3 |
| Exact product lookup | 10 | Additional Nutri-MCP barcode protocol fixtures |
| Real Antigravity smoke | 2 | Image attachment reading and scanned product lookup |

Commands:

```sh
.inbody-venv/bin/python checks/test_chat_media.py
python3 checks/test_chat_meal_types.py
python3 checks/test_nutri_mcp.py
node checks/test_food_nutrition.mjs
python3 checks/test_chat_capture_browser.py
.inbody-venv/bin/python checks/test_chat_media_real.py
```

The browser suite requires Playwright/Chromium; use the configured browser environment. Media fixtures require Pillow and pillow-heif from the existing InBody environment. The optional real smoke test requires authenticated Antigravity and internet access.

## Evidence

- Normalized JPEG, PNG, WebP and HEIF input, EXIF stripping and orientation, resize limits, four-photo acceptance, invalid image rejection, UUID names and private file permissions.
- JSON backwards compatibility, multipart uploads, GET/HEAD no-store photo access, bounds and MIME validation, traversal rejection, deduplicated retries and rollback of files after write/commit failure.
- A photo-only question cannot cause a model-generated record mutation. An explicit logging request retains the validated action path.
- Real file chooser activation, previews, removals, failed-send retention, changed-content deduplication, safe history rendering and preserved microphone access.
- Native and ZXing scanner event fixtures, EAN/UPC validation, leading zeroes, manual fallback and stream cleanup.
- Mobile 390×844 and desktop 1280×900 screenshots were visually inspected.
- A real Antigravity run read the word POMEGRANATE from a fictional generated image delivered through the normalized chat attachment path. Another real run identified a public sample scanned product through Nutri-MCP. Both used isolated chat state, blocked health APIs and saved no meal changes.

Existing chat meal-type regressions passed 11/11. The ordinary-food and product lookup suite passed 38/38, including the ten new barcode checks. Nutrition runner/permission checks passed 13/13.

## Limits

Camera permission and optical scanning were simulated in browser fixtures; physical iPhone camera hardware and real package lighting were not available. The real image test establishes image delivery and reading, not exact food recognition or portion estimation. No personal health data was changed by these checks.

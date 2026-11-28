# Chat camera and barcode scanning

Chat has camera, barcode and microphone controls below the message field.

## Photos

Tap the camera icon. Compatible phones can take a photo using the system camera; other browsers offer their image picker. Attach up to four JPEG, PNG, WebP or HEIC/HEIF images, totaling less than 12 MB. Preview or remove attachments before sending. Send a photo alone to ask about it, or include a message such as “Log this lunch, about 250 g.”

Photos are decoded, oriented, resized to at most 1800 pixels on the longest edge and stored as JPEG. EXIF metadata and original filenames are discarded. Stored files use UUID names and permissions 0600 inside the persistent private state volume. History displays the normalized photos through no-store HTTP responses.

A photo-only message is read-only: the server blocks model-generated database actions for that default question. Explicit requests to log, edit or delete records retain the existing validated action flow. Uncertain food identification and portions remain estimates.

## Barcodes

Tap the barcode icon to open the scanner. Allow camera access, center the product barcode, or enter its digits manually. EAN-8, UPC-A and EAN-13 checksums are validated; leading zeroes are preserved. The scanner uses native BarcodeDetector when available, otherwise the included ZXing reader. Camera tracks stop on close, navigation or a hidden page.

A successful scan adds the code to the draft. Sending it asks Antigravity to use the exact `lookupProductBarcode` Nutri-MCP tool, which returns Open Food Facts product macros per 100 g. Scanning does not save a meal. Include your consumed portion and an explicit logging request when you want a record created. Missing products or incomplete labels remain explicit limitations.

## Requests and persistence

The existing JSON chat endpoint is unchanged. Photos use multipart POST `/api/chat` fields `conversation_id`, `client_id`, `message` and repeated `photos`. The history response adds a `photos` array with `{id,url}`. New private photo metadata is linked to its chat job. Existing chat databases receive additive schema updates; existing records are preserved.

Failed uploads keep the browser draft and previews. Retries reuse the client ID for the same text and photo content to avoid duplicate jobs. File-write and transaction failures clean up newly created files. Hot reload waits while attachments, media work or the scanner are active. Unsent image files are not stored in localStorage and will not survive a manual browser refresh.

## Validation

See [chat capture checks](../checks/CHAT_CAPTURE_REPORT.md). Physical phone camera optics and OS permission behavior still require checking on the intended device. Browser permission-denial and scanner lifecycle paths were exercised with fixtures.

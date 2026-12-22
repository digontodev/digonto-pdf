# Digonto PDF for Android

Scan pages with the camera into a PDF, turn pictures into a PDF, open and share PDFs. Offline: the app has no
internet permission. Android 10 or newer.

- **Scan:** take as many pages as you like; each page is found and straightened by itself (move the corners if
  needed), then cleaned up: paper white, text dark, logos / stamps / photos keep their real colours
  (same rules as the desktop app). Black & white and Original are there too.
- **Saved to** Documents › Digonto PDF (no storage permission needed). Share or save a copy anywhere.
- **Open** any PDF (from the app, the Files app or "Open with"); tap a page to zoom.

Code: `app/src/main/java/dev/digonto/pdf/` - `Processing.kt` (page finding, clean-up) and `PdfWriter.kt` are plain
Kotlin with unit tests in `app/src/test`. Built on GitHub (`.github/workflows/phone.yml`, and the APK in Release);
the APK is signed with the release key from the GitHub secrets, or the shared Digonto debug key.

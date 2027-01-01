# To do - Digonto Pdf

- [x] 4.6.0: reader: find in the PDF, select + copy text, highlight / underline / strike out, links, page number in the tool bar;
      tools panel: nothing cut off any more, arrows on drop-downs, tidy Sign panel (pdf_reader.py, tests/test_reader.py)
- [x] 4.6.0: sign on the trackpad by touch (Mac: whole trackpad; Windows, Linux: Space key), tablet pen with pressure (pdf_signpad.py);
      colours: saving never changes print colours (CMYK) or special profiles, scans are in colour, red "no scanner" message
- [ ] Try on a real MacBook trackpad, a real pen tablet and a real scanner
- [ ] Next: fill in forms, notes / comments, bookmarks list, continuous scrolling

Updated 22 Dec 2026. Tick items off (`- [x]`) or remove them when done.

- [x] 4.4.0: Scan from scanner (network eSCL / AirScan, Linux SANE, Windows WIA) or camera (page corners, straightened) -> PDF + OCR
- [x] 4.4.0: Clean up scans keeps colours (logos, photos, stamps); only paper and grey text are cleaned
- [ ] Scan: test with real scanners (HP, Canon, Epson, Brother) and on Mac/Windows; macOS USB scanners (ImageCaptureCore)

- [ ] OCR: test on real scans (German, English, Bengali) on Mac and Windows
- [ ] Acrobat-like additions still open: compare documents side by side, redaction review, form designer
- [ ] Night Sky theme: check every area the app paints itself (not style sheets) and use the theme colours (frame SOLID/FIELD/LINE, theme_colour())
- [ ] Test on a real Mac (Apple chip + Intel) and Windows (x64 + ARM) after each release; DigontoOS for the theme switch

## Phone apps (android/, ios/)
- [ ] Android: Play Store listing + release key in GitHub secrets (ANDROID_KEYSTORE_B64 ...)
- [ ] iOS: sign with the Apple Developer account, TestFlight / App Store in the workflow
- [ ] Phones: OCR (text you can search), merge / split / reorder pages of existing PDFs


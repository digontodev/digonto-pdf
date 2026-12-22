# PROJECT NOTES – Digonto PDF

Updated 22 Dec 2026. Context and rules: [CONTEXT.md](CONTEXT.md).

## Status
- Version in `digonto-app.json`: **4.3.13**
- Newest published release: **v4.3.10 (2026-12-19)**
- Builds: Linux amd64 + arm64 (.deb), Windows (.exe), macOS Intel + M chip (.dmg).
- Shipped in DigontoOS through the apt repo (digonto-os-update).

## Last changes
- 4.3.13 (22 Dec): Digonto OS themes reach every colour of the style sheets and the palette (work areas, fields, lines; other purples move to the theme's hue), not only the accents.
- 4.3.12 (22 Dec): liquid glass - shiny glass buttons, calm glass scroll bars with round arrow buttons, glass-ball window buttons; on Digonto OS the window glass, colours and the app's logo follow the theme (Dusk / Night Sky) and the program restarts itself in the new theme (not while there are unsaved changes)
- 4.3.11 (22 Dec): macOS: no more dark square corners (no own shadow ring there, macOS draws the shadow); the same 3-row dotted resize corner in every program; dialogs can never crash the glass painting
- 4.3.11 (22 Dec): Change text after OCR no longer closes the program on macOS (a dialog field named 'font' broke the glass painting); glass painting can never crash a program
- 4.3.10 (19 Dec): Digonto Logo removed from the shared help texts (Logo was dropped; it lives inside Vector)
- 4.3.9 (19 Dec): faster – no Python filter on every event any more (menus, dialogs and drop-downs are set up once through the style; the resize arrow filter only while the arrow shows), same look; the macOS file-open filter only on macOS
- 3dc7c80 Release 4.3.7: glass rim on windows (4 px, 2 px on small ones), menus and dialogs in our glass
- 94f7b82 Release 4.3.6: no black square around the window, scroll bars 22 px clear of the corners
- b1b2a5d Release 4.3.5: scroll bars clear of the rounded corners
- e58abdb Release 4.3.4: resize arrow only on the border, blur off by default
- f779b4c Release 4.3.3

## Open
- **Every button must work** – full check of all buttons, menus and dialogs (this is the next job in the apps chat).
- Store screenshots: 1 in `assets/screenshots/` – add up to 4.
- Real menus in the DigontoOS top bar (global menu) for this app, like macOS.

## Next steps
1. Button/menu check and fixes (apps chat), then release with a higher version.
3. Keep `digonto_ui.py` / `digonto_frame.py` in step with the other apps.

## Where work happens
Razaur works in 3 chats of the Claude project "Digonto": **DigontoOS and PC**, **apps** (this repo's changes), and one more.
Project docs: `claude/digonto-apps-handoff.md`, `claude/digonto-next-chat-2026-12-16.md`.

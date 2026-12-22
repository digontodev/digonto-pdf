# Digonto PDF

Create, shrink, organize, sign and edit PDF files

This program is also inside [Digonto Studio](https://github.com/digontodev/digonto-studio), the download with every Digonto program.

**New in 4.4:** *Scan from …* - scan straight into a PDF from a network scanner (no driver needed for most
printers with a scanner), a USB scanner (Linux / Windows) or a camera, with searchable text (OCR). *Clean up scans*
now keeps the colours of logos, photos and stamps.

Part of the **Digonto** programs - [digonto.dev](https://digonto.dev). Works completely offline: no account, no internet, no tracking.

## Download

Get the newest version from the **[Releases page](https://github.com/digontodev/digonto-pdf/releases/latest)**:

| System | File |
|---|---|
| Windows 10 / 11 (64-bit) | `digonto-pdf-windows.exe` |
| macOS 13 or newer, Apple chip (M1 and newer) | `digonto-pdf-macos-mchip.dmg` |
| macOS 13 or newer, Intel | `digonto-pdf-macos-intel.dmg` |
| Ubuntu 24.04+ / Debian 13+ (64-bit) | `digonto-pdf-linux.deb` |

- **Windows:** run the setup file. Windows may show "Windows protected your PC": click *More info* > *Run anyway* (the program is not signed yet).
- **macOS:** open the .dmg and drag the program into Applications, then open it. The first time, macOS says it cannot verify the program (it is not signed with an Apple developer account yet): open **System Settings > Privacy & Security**, scroll down and click **Open Anyway**, then open the program again. This is needed only once.
- **Ubuntu / Debian:** `sudo apt install ./digonto-pdf-linux.deb`

## Build it yourself

The installers are made by GitHub Actions (`.github/workflows/release.yml`) on Linux, macOS and Windows.
To build on your own computer: install the libraries in `requirements.txt` and PyInstaller, then run
`python packaging/build.py --root .. --apps digonto-pdf`.

To run from source: `pip install --require-hashes -r requirements.txt` then `python digonto_pdf.py`.

## Licence

GNU Affero General Public License v3.0 or later - see [LICENSE](LICENSE). Copyright (C) Digonto.

## Contributing

Bug reports, ideas and pull requests are welcome. Please read [CONTRIBUTING.md](CONTRIBUTING.md); every commit needs a DCO sign-off (`git commit -s`).

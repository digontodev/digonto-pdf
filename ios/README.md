# Digonto PDF for iPhone and iPad

Same app as Android: scan with Apple's on-device document camera (finds and straightens pages), clean-up keeping
colours (`Processing.swift`, same rules as Android and desktop), PDFs saved in Files › On My iPhone › Digonto PDF,
viewer and sharing. No internet. iOS 17 or newer.

The Xcode project is made from `project.yml` with XcodeGen: `brew install xcodegen && xcodegen && open DigontoPDF.xcodeproj`.
GitHub builds it on every change (`.github/workflows/phone.yml`). It is not signed yet: installing on an iPhone and
the App Store need the Apple Developer account (then: signing + TestFlight in the workflow).

#!/bin/bash
# runs inside the emulator job: install each app, open its screens, take screenshots
set -x
mkdir -p store
adb root; sleep 3
adb shell settings put system screen_off_timeout 600000
adb shell svc power stayon true
adb shell cmd uimode night no
adb push apk/*.mp3 /sdcard/Music/ ; adb shell am broadcast -a android.intent.action.MEDIA_SCANNER_SCAN_FILE -d file:///sdcard/Music/morning.mp3
adb shell content call --uri content://media/external/file --method scan_volume --arg external_primary 2>/dev/null || true
shot() { sleep "${2:-5}"; adb exec-out screencap -p > "store/$1.png"; }
for f in apk/*.apk; do
  a=$(basename "$f" | sed 's/digonto-\(.*\)-android.apk/\1/'); p=dev.digonto.$a
  adb install -r -g "$f" || continue
  for perm in CAMERA RECORD_AUDIO POST_NOTIFICATIONS READ_MEDIA_AUDIO READ_MEDIA_VIDEO READ_MEDIA_IMAGES; do adb shell pm grant $p android.permission.$perm 2>/dev/null; done
  adb shell monkey -p $p -c android.intent.category.LAUNCHER 1 >/dev/null
  shot "$a-1" 7
  case $a in
    pdf) adb shell am start -n $p/.ToolsActivity ;;
    qr) adb shell am start -n $p/.CreateActivity ;;
    notes) adb shell input keyevent BACK; adb shell monkey -p $p -c android.intent.category.LAUNCHER 1 >/dev/null; sleep 3; adb shell am start -n $p/.NoteActivity ;;
    write) adb shell am start -n $p/.EditActivity ;;
    sheets) adb shell am start -n $p/.BookActivity ;;
    mail) adb shell am start -n $p/.AccountActivity ;;
    ssh) adb shell am start -n $p/.HostActivity ;;
    video) adb shell am start -n $p/.LiveActivity ;;
    qr) ;;
    *) adb shell input tap 540 1200 ;;
  esac
  shot "$a-2" 5
  adb shell am force-stop $p
done
ls -la store

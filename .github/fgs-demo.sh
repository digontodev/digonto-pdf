#!/bin/bash
# runs inside the emulator job: short screen videos that show why Audio, Player and Sync need a foreground service
set -x
mkdir -p store
adb root; sleep 3
adb shell settings put system screen_off_timeout 600000
adb shell svc power stayon true
adb push apk/*.mp3 /sdcard/Music/
adb shell content call --uri content://media/external/file --method scan_volume --arg external_primary 2>/dev/null || true
tap_text() { # tap the first view whose text contains $1
  adb shell uiautomator dump /sdcard/ui.xml >/dev/null; adb pull -q /sdcard/ui.xml ui.xml
  b=$(python3 - "$1" <<'PY'
import re,sys
x=open('ui.xml',encoding='utf-8').read()
for m in re.finditer(r'<node [^>]*>',x):
    n=m.group(0)
    t=re.search(r' text="([^"]*)"',n); d=re.search(r'content-desc="([^"]*)"',n); rid=re.search(r'resource-id="([^"]*)"',n)
    if sys.argv[1] in ((t.group(1) if t else '')+'|'+(d.group(1) if d else '')+'|'+(rid.group(1) if rid else '')):
        a,b,c,e=map(int,re.search(r'bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"',n).groups()); print((a+c)//2,(b+e)//2); break
PY
)
  [ -n "$b" ] && adb shell input tap $b || echo "not found: $1"
}
demo() { # app, then the steps
  a=$1; p=dev.digonto.$a; shift
  adb install -r -g apk/digonto-$a-android.apk || return
  for perm in RECORD_AUDIO POST_NOTIFICATIONS READ_MEDIA_AUDIO READ_MEDIA_VIDEO READ_EXTERNAL_STORAGE; do adb shell pm grant $p android.permission.$perm 2>/dev/null; done
  adb shell screenrecord --time-limit ${REC:-40} --bit-rate 4000000 /sdcard/demo.mp4 & rec=$!
  sleep 1
  adb shell monkey -p $p -c android.intent.category.LAUNCHER 1 >/dev/null; sleep 6
  "$@"
  sleep 4; adb shell input keyevent HOME; sleep 5
  adb shell cmd statusbar expand-notifications; sleep 8
  adb shell cmd statusbar collapse; sleep 3
  adb shell monkey -p $p -c android.intent.category.LAUNCHER 1 >/dev/null; sleep 6
  wait $rec
  adb pull /sdcard/demo.mp4 store/$a-foreground-service.mp4
  adb shell rm /sdcard/demo.mp4; adb shell am force-stop $p
}
audio_steps() { tap_text "●"; sleep 2; adb shell input keyevent HOME 2>/dev/null; adb shell monkey -p dev.digonto.audio -c android.intent.category.LAUNCHER 1 >/dev/null; sleep 5; }
player_steps() { tap_text "Morning"; sleep 6; }
sync_steps() { # join the test hub that runs on the CI machine (10.0.2.2 from the emulator)
  tap_text "Home server address"; sleep 1; adb reverse tcp:8090 tcp:8090; adb reverse tcp:8091 tcp:8091; adb reverse tcp:22000 tcp:22000; adb shell input text 127.0.0.1; adb shell input keyevent BACK; sleep 1
  tap_text "join_button"; sleep 15; }

REC=60 demo sync sync_steps


ls -la store

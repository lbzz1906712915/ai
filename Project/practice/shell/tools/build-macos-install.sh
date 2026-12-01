#!/bin/zsh
# 在 macOS 构建并通过无线 ADB 自动发现设备、安装 Practice 壳。
# PRACTICE_INSTALL_TARGET: tablet（默认）| phone | all
set -euo pipefail

ROOT="${0:A:h:h}"
APP_ROOT="$ROOT/app"
BUILD_HOME="${BUILD_HOME:-/tmp/practice-shell-build-macos}"
# SDK 版本目录由 assets/runtime/runtime.json 登记（升级换目录时脚本不用跟着改）。
# 表里的 bin 是相对 AI 根目录的路径，这里补成绝对路径。
AI_ROOT="${AI_ROOT:-$HOME/AI}"
RUNTIME_JSON="$AI_ROOT/assets/runtime/runtime.json"
SDK_ADB="$(python3 - "$RUNTIME_JSON" <<'PY'
import json, sys
data = json.load(open(sys.argv[1], encoding='utf-8'))
for item in data.get('runtimes', []):
    if item.get('kind') == 'android-sdk' and item.get('bin'):
        print(item['bin'])
        break
PY
)"
[[ "$SDK_ADB" == /* ]] || SDK_ADB="$AI_ROOT/$SDK_ADB"
ANDROID_HOME="${ANDROID_HOME:-${SDK_ADB:h:h}}"
JAVA_HOME="${JAVA_HOME:-$HOME/AI/assets/runtime/jdk/temurin-17.0.21+9/Contents/Home}"
BUILD_TOOLS="$ANDROID_HOME/build-tools/34.0.0"
ANDROID_JAR="$ANDROID_HOME/platforms/android-34/android.jar"
ADB="${ADB:-$SDK_ADB}"
INSTALL_TARGET="${PRACTICE_INSTALL_TARGET:-tablet}"
OUTPUT="$ROOT/PracticeShell.apk"

case "$INSTALL_TARGET" in
  tablet|phone|all|none) ;;
  *) print -u2 "PRACTICE_INSTALL_TARGET 只能是 tablet、phone、all 或 none"; exit 2 ;;
esac

export JAVA_HOME PATH="$JAVA_HOME/bin:$BUILD_TOOLS:$PATH"
rm -rf "$BUILD_HOME"
mkdir -p "$BUILD_HOME"/{compiled,generated,verify,dex}

"$BUILD_TOOLS/aapt2" compile --dir "$APP_ROOT/src/main/res" -o "$BUILD_HOME/compiled"
flats=("$BUILD_HOME/compiled"/*.flat)
"$BUILD_TOOLS/aapt2" link --manifest "$APP_ROOT/src/main/AndroidManifest.xml" -I "$ANDROID_JAR" \
  --java "$BUILD_HOME/generated" --min-sdk-version 23 --target-sdk-version 35 \
  --version-code 13 --version-name "1.5.4-mac" -o "$BUILD_HOME/dex/res.apk" "${flats[@]}"

sources=("$BUILD_HOME/generated/com/practice/exam/R.java" "$APP_ROOT/src/main/java/com/practice/exam/MainActivity.java" "$APP_ROOT/src/main/java/com/practice/exam/PracticeBootstrap.java")
"$JAVA_HOME/bin/javac" -encoding UTF-8 -source 8 -target 8 -bootclasspath "$ANDROID_JAR" -d "$BUILD_HOME/verify" "${sources[@]}"
"$JAVA_HOME/bin/jar" cf "$BUILD_HOME/classes.jar" -C "$BUILD_HOME/verify" .
"$BUILD_TOOLS/d8" --min-api 23 --lib "$ANDROID_JAR" --output "$BUILD_HOME/dex" "$BUILD_HOME/classes.jar"

python3 - "$BUILD_HOME/dex" "$BUILD_HOME/pending.apk" <<'PY'
import glob, os, sys, zipfile
folder, output = sys.argv[1:]
with zipfile.ZipFile(os.path.join(folder, "res.apk")) as src, zipfile.ZipFile(output, "w") as out:
    for path in sorted(glob.glob(os.path.join(folder, "classes*.dex"))):
        out.write(path, os.path.basename(path))
    for item in src.infolist():
        if not item.filename.startswith("META-INF/"):
            out.writestr(item, src.read(item.filename))
PY

"$BUILD_TOOLS/zipalign" -f -p 4 "$BUILD_HOME/pending.apk" "$BUILD_HOME/aligned.apk"
KEYSTORE="$HOME/.android/debug.keystore"
mkdir -p "${KEYSTORE:h}"
[[ -f "$KEYSTORE" ]] || "$JAVA_HOME/bin/keytool" -genkey -v -keystore "$KEYSTORE" -alias androiddebugkey -keyalg RSA -keysize 2048 -validity 10000 -dname "CN=Android Debug,O=Android,C=US" -storepass android -keypass android
"$BUILD_TOOLS/apksigner" sign --ks "$KEYSTORE" --ks-pass pass:android --key-pass pass:android --out "$OUTPUT" "$BUILD_HOME/aligned.apk"
"$BUILD_TOOLS/apksigner" verify --verbose "$OUTPUT" >/dev/null

"$ADB" start-server >/dev/null

# Android 无线调试通过 mDNS 广播动态地址。先让 adb 连接所有发现到的
# _adb-tls-connect 服务，再按设备自身属性区分手机和平板，不保存 IP 或端口。
while IFS= read -r endpoint; do
  [[ -n "$endpoint" ]] && "$ADB" connect "$endpoint" >/dev/null 2>&1 || true
done < <("$ADB" mdns services 2>/dev/null | awk '/_adb-tls-connect\._tcp/{print $NF}')

devices=("${(@f)$("$ADB" devices | awk 'NR>1 && $2=="device"{print $1}')}")
selected=()
typeset -A seen_serials
for device in "${devices[@]}"; do
  [[ -z "$device" ]] && continue
  serial=$("$ADB" -s "$device" shell getprop ro.serialno 2>/dev/null | tr -d '\r')
  [[ -n "$serial" && -n "${seen_serials[$serial]:-}" ]] && continue
  [[ -n "$serial" ]] && seen_serials[$serial]=1
  characteristics=$("$ADB" -s "$device" shell getprop ro.build.characteristics 2>/dev/null | tr -d '\r')
  kind=phone
  [[ ",$characteristics," == *,tablet,* ]] && kind=tablet
  if [[ "$INSTALL_TARGET" == all || "$INSTALL_TARGET" == "$kind" ]]; then
    selected+=("$device")
  fi
done

if [[ "$INSTALL_TARGET" == none ]]; then
  exit 0
fi

if (( ${#selected[@]} == 0 )); then
  print -u2 "没有发现在线的${INSTALL_TARGET/tablet/平板}${INSTALL_TARGET/phone/手机}。请确认设备与 Mac 在同一局域网，并已开启无线调试。"
  print -u2 "当前 adb 设备："
  "$ADB" devices -l >&2
  exit 1
fi

for device in "${selected[@]}"; do
  model=$("$ADB" -s "$device" shell getprop ro.product.model | tr -d '\r')
  ip=$("$ADB" -s "$device" shell ip route get 1.1.1.1 2>/dev/null | sed -n 's/.* src \([^ ]*\).*/\1/p' | head -1)
  print "正在安装到：$model${ip:+（$ip，动态发现）}"
  # 保留现有用户数据；同签名版本升级无需卸载。
  "$ADB" -s "$device" install -r "$OUTPUT" >/dev/null
  "$ADB" -s "$device" push "$OUTPUT" /storage/emulated/0/Download/PracticeShell-latest.apk >/dev/null
  "$ADB" -s "$device" shell dumpsys package com.practice.exam | grep -E 'versionCode|versionName' | head -2
done

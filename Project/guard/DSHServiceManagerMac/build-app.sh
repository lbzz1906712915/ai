#!/bin/bash
# 构建并打包 DSHServiceManagerMac.app，然后启动
set -e
cd "$(dirname "$0")"
swift build -c release
BIN=".build/release/DSHServiceManagerMac"
APP="DSHServiceManagerMac.app"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$BIN" "$APP/Contents/MacOS/DSHServiceManagerMac"
cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleExecutable</key><string>DSHServiceManagerMac</string>
    <key>CFBundleIdentifier</key><string>com.dsh.servicemanager.mac</string>
    <key>CFBundleName</key><string>守护</string>
    <key>CFBundleDisplayName</key><string>守护</string>
    <key>CFBundlePackageType</key><string>APPL</string>
    <key>CFBundleShortVersionString</key><string>1.0.0</string>
    <key>CFBundleVersion</key><string>1</string>
    <key>LSMinimumSystemVersion</key><string>14.0</string>
    <key>NSHighResolutionCapable</key><true/>
    <key>NSAppTransportSecurity</key>
    <dict><key>NSAllowsArbitraryLoads</key><true/></dict>
</dict>
</plist>
PLIST
echo "APPL????" > "$APP/Contents/PkgInfo"
codesign --force --sign - "$APP" 2>/dev/null || echo "codesign 跳过（本机运行不受影响）"
echo "已生成 $APP"
[ "${1:-}" = "--run" ] && open "$APP"

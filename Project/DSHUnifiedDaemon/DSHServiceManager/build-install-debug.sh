#!/usr/bin/env zsh
# 独立 Android 构建工具：不依赖 AI。
# 默认构建并静默安装到已授权设备，安装后不启动应用。
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
APK="$PROJECT_DIR/app/build/outputs/apk/debug/app-debug.apk"
REQUESTED_SERIAL=""
INSTALL=1

ADB="${ADB:-/opt/homebrew/bin/adb}"
JAVA_HOME="${JAVA_HOME:-/opt/homebrew/opt/temurin-17.jdk/Contents/Home}"
ANDROID_HOME="${ANDROID_HOME:-/opt/homebrew/share/android-commandlinetools}"

usage() {
  cat <<'EOF'
用法：
  ./build-install-debug.sh                    构建并静默安装到已授权设备
  ./build-install-debug.sh --install          构建并安装到所有已授权设备
  ./build-install-debug.sh --install SERIAL   构建并安装到指定设备
  ./build-install-debug.sh --no-install       只构建 debug APK
  ./build-install-debug.sh --help             显示帮助

环境变量：
  JAVA_HOME、ANDROID_HOME、ADB 可覆盖默认路径。
EOF
}

while (( $# > 0 )); do
  case "$1" in
    --install) INSTALL=1; shift; if (( $# > 0 )) && [[ "$1" != --* ]]; then REQUESTED_SERIAL="$1"; shift; fi ;;
    --no-install) INSTALL=0; shift ;;
    --help|-h) usage; exit 0 ;;
    *) print -u2 "未知参数：$1"; usage >&2; exit 2 ;;
  esac
done

require_executable() {
  local path="$1" label="$2"
  if [[ ! -x "$path" ]]; then
    print -u2 "$label 不存在：$path"
    print -u2 "可用环境变量：JAVA_HOME、ANDROID_HOME、ADB"
    exit 4
  fi
}

require_executable "$JAVA_HOME/bin/java" Java
if [[ ! -d "$ANDROID_HOME/platforms/android-34" ]]; then
  print -u2 "Android SDK platform android-34 不存在：$ANDROID_HOME"
  exit 6
fi

export JAVA_HOME ANDROID_HOME ANDROID_SDK_ROOT="$ANDROID_HOME"
export PATH="$JAVA_HOME/bin:$PATH"

cd "$PROJECT_DIR"
print "==> 构建 DSH 服务管理器"
./gradlew :app:testDebugUnitTest :app:assembleDebug --console=plain
print "==> APK：$APK"

if (( ! INSTALL )); then
  exit 0
fi

require_executable "$ADB" ADB
typeset -a devices
if [[ -n "$REQUESTED_SERIAL" ]]; then
  if ! "$ADB" devices | awk 'NR > 1 && $2 == "device" { print $1 }' | grep -Fxq "$REQUESTED_SERIAL"; then
    print -u2 "设备未连接或未授权：$REQUESTED_SERIAL"
    exit 3
  fi
  devices=("$REQUESTED_SERIAL")
else
  devices=(${(@f)$($ADB devices | awk 'NR > 1 && $2 == "device" { print $1 }')})
  if (( ${#devices[@]} == 0 )); then
    print -u2 "没有已授权的 Android 设备；仅构建请不要使用 --install"
    exit 3
  fi
fi

for serial in "${devices[@]}"; do
  print "==> 安装到 $serial"
  # 仅停止本应用并覆盖安装；不写入任何 Android 系统设置（包括自动旋转）。
  "$ADB" -s "$serial" shell am force-stop com.lbzz.servicemanager >/dev/null
  "$ADB" -s "$serial" install -r "$APK" >/dev/null
  installed="$($ADB -s "$serial" shell pm path com.lbzz.servicemanager 2>/dev/null || true)"
  [[ "$installed" == package:* ]] || { print -u2 "安装校验失败：$serial"; exit 5; }
  print "已安装，未启动应用：$serial"
done

#!/bin/zsh
# 编译设备侧 harness，产出 assets/runtime/camscanner/ 下的两个 dex。
#
# 真正的构建逻辑在 `Core/guard/scan_harness/build.sh`（它和源码放一起，改源码时就在旁边）。
# 这里只负责：编译 → 重写 manifest.json → 可选推到设备。
#
# 为什么是两个 dex（别再合回一个）：
#   launcher.dex 只含 boot.Launcher，必须挂在 CLASSPATH（system loader）上；
#   helper.dex 含我们的桥 + com.m 空壳，只出现在 DexClassLoader 的 classpath 上。
#   合成一个的话，so 会被 system loader 加载，而扫描王的类来自 DexClassLoader，
#   JNI 查找直接 `UnsatisfiedLinkError: No implementation found ... is the library loaded?`
#
# 用法：`Core/scripts/build_scan_harness.sh [目标设备…]`
#   给设备名就直接把 dex 推到它的 /data/local/tmp/guard-scan/（so 与 APK 由端口层按需推，
#   它们几百 MB，不适合每次构建都全量重推）。
set -eu
ROOT=/Users/mac/AI
OUT=$ROOT/assets/runtime/camscanner
ADB=$ROOT/assets/runtime/android-sdk/16111833/platform-tools/adb
PY=$ROOT/assets/runtime/python/cpython-3.14.10/bin/python3.14

"$ROOT/Core/guard/scan_harness/build.sh"

# manifest.json 的 sha256 必须跟着重写，否则 ensure_deployed 会按旧尺寸判断而漏推。
"$PY" "$ROOT/Core/guard/scan_harness/update_manifest.py"

for DEV in "$@"; do
  if "$ADB" -s "$DEV" get-state >/dev/null 2>&1; then
    "$ADB" -s "$DEV" shell 'mkdir -p /data/local/tmp/guard-scan/lib /data/local/tmp/guard-scan/io /data/local/tmp/guard-scan/ctx' >/dev/null
    for F in launcher.dex helper.dex; do
      "$ADB" -s "$DEV" push "$OUT/$F" "/data/local/tmp/guard-scan/$F" >/dev/null
    done
    echo "dex pushed -> $DEV"
  else
    echo "跳过 $DEV（未授权或不在线）" >&2
  fi
done

#!/bin/zsh
# 自动发现无线 ADB 设备并安装 Practice Android 壳。
# 用法：
#   ./shell/tools/install-macos.sh                 # 默认安装到平板
#   ./shell/tools/install-macos.sh tablet         # 安装到平板
#   ./shell/tools/install-macos.sh phone          # 安装到手机
#   ./shell/tools/install-macos.sh all            # 手机和平板都安装
set -euo pipefail

ROOT="${0:A:h:h}"
TARGET="${1:-tablet}"

case "$TARGET" in
  tablet|phone|all) ;;
  *) print -u2 "用法：$0 [tablet|phone|all]"; exit 2 ;;
esac

export PRACTICE_INSTALL_TARGET="$TARGET"
exec "$ROOT/tools/build-macos-install.sh"

#!/bin/bash
# 卸载：停掉并移除 com.guard.daemon 的开机自启配置。程序包本身不动，删掉「方寸.app」即可。
# 会把之前 install 备份的旧配置放回原位（如果有）。
set -uo pipefail

LABEL="com.guard.daemon"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
UID_NUM="$(id -u)"

launchctl bootout "gui/$UID_NUM/$LABEL" 2>/dev/null
if [ -f "$PLIST" ]; then
    rm -f "$PLIST"
    echo "已移除 $PLIST"
fi

LATEST="$(ls -1t "$PLIST".bak-* 2>/dev/null | head -1)"
if [ -n "${LATEST:-}" ]; then
    cp "$LATEST" "$PLIST"
    echo "已还原旧配置：$LATEST（重新登录后生效；要立刻生效执行 launchctl bootstrap gui/$UID_NUM $PLIST）"
fi

echo "方寸已停止。程序包仍在原处，可直接删除。"

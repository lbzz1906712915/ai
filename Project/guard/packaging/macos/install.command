#!/bin/bash
# 把「方寸.app」装成开机自启的后台服务（LaunchAgent: com.guard.daemon）。
# 用法：双击本文件；或终端里 `bash "<App 路径>/Contents/Resources/install.command"`。
# 装上之后守护与旧版共用同一个标签 com.guard.daemon，App 里的「启动/停止/重启」按钮照常可用。
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"      # <App>/Contents/Resources
APP="$(cd "$HERE/../.." && pwd)"                          # <App>
EXE="$APP/Contents/MacOS/fangcun"
LABEL="com.guard.daemon"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
LOG="$HOME/Library/Logs/guard-daemon.log"
PORT="${GUARD_CONTROL_PORT:-8888}"

if [ ! -x "$EXE" ]; then
    echo "启动器不存在或没有执行权限：$EXE" >&2
    exit 1
fi

mkdir -p "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"
if [ -f "$PLIST" ]; then
    BACKUP="$PLIST.bak-$(date +%Y%m%d-%H%M%S)"
    cp "$PLIST" "$BACKUP"
    echo "旧配置已备份：$BACKUP"
fi

cat > "$PLIST" <<PLIST_END
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
	<key>Label</key>
	<string>$LABEL</string>
	<key>ProgramArguments</key>
	<array>
		<string>$EXE</string>
	</array>
	<key>RunAtLoad</key>
	<true/>
	<key>KeepAlive</key>
	<true/>
	<key>ThrottleInterval</key>
	<integer>5</integer>
	<key>StandardOutPath</key>
	<string>$LOG</string>
	<key>StandardErrorPath</key>
	<string>$LOG</string>
</dict>
</plist>
PLIST_END

UID_NUM="$(id -u)"
launchctl bootout "gui/$UID_NUM/$LABEL" 2>/dev/null
launchctl bootstrap "gui/$UID_NUM" "$PLIST" || {
    echo "注册开机自启失败，配置留在 $PLIST" >&2
    exit 1
}
launchctl kickstart -k "gui/$UID_NUM/$LABEL"

for _ in 1 2 3 4 5 6 7 8 9 10 11 12; do
    sleep 1
    if curl -s -m 2 -o /dev/null "http://127.0.0.1:$PORT/status"; then
        echo "已启动。管理面：http://127.0.0.1:$PORT/help"
        echo "日志：$LOG"
        exit 0
    fi
done

echo "已注册，但 12 秒内没等到 /status 应答；看日志：$LOG" >&2
exit 1

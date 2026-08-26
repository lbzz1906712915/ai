#!/bin/sh
set -eu
cd /Users/mac/Documents/dsh
export DSH_TOOL_SERVICE_HOST="${DSH_TOOL_SERVICE_HOST:-127.0.0.1}"
export DSH_TOOL_SERVICE_PORT="${DSH_TOOL_SERVICE_PORT:-18883}"
exec /opt/homebrew/bin/node /Users/mac/Documents/dsh/tool-service.js

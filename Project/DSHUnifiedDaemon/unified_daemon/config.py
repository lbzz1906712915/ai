"""全局配置：环境变量优先，未设置时用本机默认值。

约定：
- 可迁移路径（机器无关）走 `DSH_*` 环境变量，未设置时回落到本机默认值；
- 本模块只放常量与顶层目录初始化，不产生业务行为；
- 所有其他模块通过 `from . import config` 引用。
"""
import os
import pathlib


def _env_dir(name, default):
    value = os.environ.get(name)
    return pathlib.Path(value) if value else pathlib.Path(default)


# ---- 基础路径（DSH_* 可覆盖） ----
BASE = _env_dir('DSH_BASE_DIR', '/Users/mac/Documents')
STATE_DIR = _env_dir('DSH_STATE_DIR', '/Users/mac/.dsh')          # 守护运行时状态（日志/锁/签到）
PRACTICE_ROOT = BASE / 'practice' / 'practice-back'
RUNTIME = PRACTICE_ROOT / 'runtime'
LOGS = RUNTIME / 'logs'
LOGS.mkdir(parents=True, exist_ok=True)
API_LOGS = _env_dir('DSH_API_LOGS_DIR', str(STATE_DIR / 'api-logs'))
API_LOGS.mkdir(parents=True, exist_ok=True)

# ---- 88FRP 面板（https://88frp.com/）：签到与流量额度查询 ----
PANEL_BASE = 'https://api.88frp.com/api'
PANEL_ACCOUNT_FILE = pathlib.Path(os.environ.get(
    'DSH_PANEL_ACCOUNT_FILE', '/Users/mac/Documents/Secrets/secrets/88frp-account.json'))
PANEL_AUTH = {'token': None}
# 面板没有"是否已签到"的查询接口（官方网页靠浏览器本地存储），把当天签到结果落盘记忆。
CHECKIN_STATE_FILE = STATE_DIR / '88frp-checkin-state.json'

# ---- 兜底临时目录（守护程序每天 0 点清理 7 天前的条目） ----
TMP_DIR = _env_dir('DSH_TMP_DIR', '/Users/mac/Documents/practice/.tmp')
TMP_MAX_AGE_DAYS = int(os.environ.get('DSH_TMP_MAX_AGE_DAYS', '7'))

# ---- 控制面 ----
CONTROL_HOST = '0.0.0.0'
CONTROL_PORT = int(os.environ.get('DSH_CONTROL_PORT', '8888'))

# ---- Harness / 隧道 ----
HARNESS_SCRIPT = pathlib.Path(os.environ.get(
    'DSH_HARNESS_SCRIPT', '/Users/mac/.dsh/deepseek-daemon.sh'))
FRPC_CONFIG = pathlib.Path(os.environ.get(
    'DSH_FRPC_CONFIG', '/Users/mac/.openclaw/service-env/frpc-mac.toml'))
# Harness 本体由 3080 提供，局域网客户端必须走 dsh-bridge 的 3082 代理；
# 3080 只绑定 127.0.0.1，不能直接下发给 Android 壳。
HARNESS_LAN_PORT = int(os.environ.get('HARNESS_LAN_PORT', '3082'))
HARNESS_TUNNEL_HOST = os.environ.get('HARNESS_TUNNEL_HOST', '8.137.213.214')
# Harness FRP 公网入口：服务端已分配 10585，对应本机 3082。
HARNESS_TUNNEL_PORT = int(os.environ.get('HARNESS_TUNNEL_PORT', '10585'))
TOOL_SERVICE_SCRIPT = pathlib.Path(os.environ.get(
    'DSH_TOOL_SERVICE_SCRIPT', '/Users/mac/Documents/dsh/tool-service-start.sh'))

# ---- 受管服务 ----
COMMANDS = {
    'practice': ['/usr/bin/python3', str(PRACTICE_ROOT / 'runtime' / 'practice_backend.py')],
    'harness': ['/bin/sh', str(HARNESS_SCRIPT)],
    'practice-front': ['/bin/true'],
    'tool-service': ['/bin/sh', str(TOOL_SERVICE_SCRIPT)],
    'tunnel': ['/opt/homebrew/bin/frpc', '-c', str(FRPC_CONFIG)],
}
# 这四项是管理器的稳定服务槽位：即使进程停止或尚未监听，也必须返回。
FIXED_SERVICES = {
    # Practice 前后端目前由同一个 HTTP 进程提供，但在管理器中分别展示各自入口状态。
    'practice-front': {'name': 'Practice 前端', 'port': 19531, 'process': 'python3', 'health_path': '/'},
    'practice': {'name': 'Practice 后端', 'port': 19531, 'process': 'python3', 'health_path': '/api/v1/health'},
    'harness': {'name': 'Harness 本体', 'port': 3080, 'process': 'node', 'health_path': '/'},
    'tool-service': {'name': 'Harness 工具服务', 'port': 18883, 'process': 'node', 'health_path': '/health'},
    'tunnel': {'name': '隧道', 'port': HARNESS_TUNNEL_PORT, 'process': 'frpc', 'health_path': '/',
               'health_url': f'http://{HARNESS_TUNNEL_HOST}:{HARNESS_TUNNEL_PORT}/', 'listener_only': True},
}
# 管理界面/客户端可能用运行时别名请求控制，统一映射到真实服务 id。
CONTROL_IDS = {
    'practice-front': 'practice', 'practice': 'practice', 'python3-19531': 'practice',
    'harness': 'harness', 'harness-core': 'harness', 'node-3080': 'harness', 'node-3082': 'harness',
    'tool-service': 'tool-service', 'node-18883': 'tool-service',
    'tunnel': 'tunnel',
}

# ---- 运行时文件（DSH_STATE_DIR 下） ----
INSTANCE_LOCK_PATH = STATE_DIR / 'unified-daemon.lock'
DEVICE_ALLOWLIST_PATH = STATE_DIR / 'practice-device-allowlist'

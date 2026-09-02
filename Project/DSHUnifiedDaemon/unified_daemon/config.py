"""全局配置：环境变量优先，未设置时用本机默认值。

约定：
- 可迁移路径（机器无关）走 `DSH_*` 环境变量，未设置时回落到本机默认值；
- 本模块只放常量与顶层目录初始化，不产生业务行为；
- 所有其他模块通过 `from . import config` 引用。
"""
import json
import os
import pathlib


def _env_dir(name, default):
    value = os.environ.get(name)
    return pathlib.Path(value) if value else pathlib.Path(default)


def _declared(root):
    """读取被管项目自己声明的 service.json。

    守护只登记项目根，不写死对方内部布局：入口文件、解释器、日志目录、
    健康检查路径都由被管项目声明。读不到时回落到本机当前值，保证服务不因此起不来。
    """
    try:
        data = json.loads((root / 'service.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


# ---- 基础路径（DSH_* 可覆盖） ----
BASE = _env_dir('DSH_BASE_DIR', '/Users/mac/Documents')
STATE_DIR = _env_dir('DSH_STATE_DIR', '/Users/mac/.dsh')          # 守护运行时状态（日志/锁/签到）
# 允许从公网读取文件的设备清单：与 Practice 共用同一份，登记一次两边都认。
DEVICE_ALLOWLIST = _env_dir('DSH_DEVICE_ALLOWLIST', str(STATE_DIR / 'practice-device-allowlist'))
PRACTICE_ROOT = _env_dir('DSH_PRACTICE_ROOT', str(BASE / 'practice' / 'practice-back'))
PRACTICE_DECL = _declared(PRACTICE_ROOT)
RUNTIME = PRACTICE_ROOT / PRACTICE_DECL.get('runtime_dir', 'runtime')
LOGS = PRACTICE_ROOT / PRACTICE_DECL.get('logs_dir', 'runtime/logs')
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

# ---- 兜底临时目录（守护程序每天 0 点清理 2 天前的条目） ----
TMP_DIR = _env_dir('DSH_TMP_DIR', '/Users/mac/Documents/ai/.tmp')
TMP_MAX_AGE_DAYS = int(os.environ.get('DSH_TMP_MAX_AGE_DAYS', '2'))

# ---- 项目内资产（契约与脚本随实现同项目，不寄居 Harness 安装目录） ----
PROJECT_ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPTS_DIR = PROJECT_ROOT / 'scripts'
MARKET_SCRIPTS = SCRIPTS_DIR / 'market'
GIT_SYNC_SCRIPT = SCRIPTS_DIR / 'git' / 'asset-sync.py'      # Git 资产盘点/推送脚本
UPDATE_SCRIPT = SCRIPTS_DIR / 'update-dsh.js'
CONTRACT_VALIDATOR = SCRIPTS_DIR / 'validate-contract.py'
TOOLPLANE_DIR = PROJECT_ROOT / 'toolplane'                  # 工具面契约所在
TOOLPLANE_OPENAPI = TOOLPLANE_DIR / 'openapi.yaml'

# ---- 服务身份（一个进程、两个监听面共用） ----
GATEWAY_NAME = 'dsh-gateway'
GATEWAY_VERSION = '2.0.0'

# ---- 控制面 ----
CONTROL_HOST = '0.0.0.0'
CONTROL_PORT = int(os.environ.get('DSH_CONTROL_PORT', '8888'))

# ---- 工具面（原独立 tool-service.js 已并入本进程） ----
TOOL_HOST = os.environ.get('DSH_TOOL_SERVICE_HOST', '127.0.0.1')
TOOL_PORT = int(os.environ.get('DSH_TOOL_SERVICE_PORT', '18883'))

# ---- 构建工具链（同一份 homebrew 前缀派生，换机/换版本只需覆盖一个变量） ----
HOMEBREW_PREFIX = os.environ.get('DSH_HOMEBREW_PREFIX', '/opt/homebrew')
NODE_BIN = os.environ.get('DSH_NODE_BIN', HOMEBREW_PREFIX + '/bin/node')
ADB_BIN = os.environ.get('DSH_ADB_BIN', HOMEBREW_PREFIX + '/bin/adb')
GRADLE_BIN = os.environ.get('DSH_GRADLE_BIN', HOMEBREW_PREFIX + '/opt/gradle-8.13/bin/gradle')
JAVA_HOME_DEFAULT = os.environ.get('DSH_JAVA_HOME', HOMEBREW_PREFIX + '/opt/temurin-17.jdk/Contents/Home')
ANDROID_HOME_DEFAULT = os.environ.get('DSH_ANDROID_HOME', HOMEBREW_PREFIX + '/share/android-commandlinetools')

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

# ---- 被管服务端口（唯一来源：控制面自述、进程环境、服务表都从这里取） ----
PRACTICE_PORT = int(os.environ.get('DSH_PRACTICE_PORT', '19531'))
PRACTICE_TUNNEL_PORT = int(os.environ.get('DSH_PRACTICE_TUNNEL_PORT', '13981'))
HARNESS_LOCAL_PORT = int(os.environ.get('DSH_HARNESS_PORT', '3080'))

# ---- 受管服务 ----
# harness 的生死由 LaunchAgent com.dsh.harness 直接保活（launchd），守护不拥有它：
# 不 spawn、不停止、退出时不杀；只做端口探测展示状态，启停控制透传 launchctl。
# tool-service（工具面 18883）已并入守护进程本体（BUILTIN_SERVICES）：
# 不再有独立子进程，随守护启停；对其 start/stop/restart 做内置化应答。
# 这样守护程序崩溃/升级重启都不会波及 Harness 本体。
MANAGED_SERVICES = ('practice', 'tunnel')
EXTERNAL_SERVICES = ('harness',)
BUILTIN_SERVICES = ('tool-service',)
HARNESS_LAUNCHD_LABEL = 'com.dsh.harness'
HARNESS_LAUNCHD_PLIST = pathlib.Path.home() / 'Library' / 'LaunchAgents' / 'com.dsh.harness.plist'
COMMANDS = {
    'practice': [PRACTICE_DECL.get('interpreter', '/usr/bin/python3'),
                 str(PRACTICE_ROOT / PRACTICE_DECL.get('entry', 'runtime/practice_backend.py'))],
    'practice-front': ['/bin/true'],
    'tunnel': ['/opt/homebrew/bin/frpc', '-c', str(FRPC_CONFIG)],
}
# 这四项是管理器的稳定服务槽位：即使进程停止或尚未监听，也必须返回。
FIXED_SERVICES = {
    # Practice 前后端目前由同一个 HTTP 进程提供，但在管理器中分别展示各自入口状态。
    'practice-front': {'name': 'Practice 前端', 'port': PRACTICE_PORT, 'process': 'python3', 'health_path': '/',
                       'health_skip': True},  # 与后端同一进程：不单独探测根路径，复用 practice 槽位结果
    'practice': {'name': 'Practice 后端', 'port': PRACTICE_PORT, 'process': 'python3',
               'health_path': PRACTICE_DECL.get('health_path', '/api/v1/health')},
    'harness': {'name': 'Harness 本体', 'port': HARNESS_LOCAL_PORT, 'process': 'node', 'health_path': '/'},
    'tool-service': {'name': 'DSH Gateway 工具面', 'port': TOOL_PORT, 'process': 'python3', 'health_path': '/health'},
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
# 并跑演练（临时端口起新实例）时用 DSH_INSTANCE_LOCK 覆盖锁路径，避免与真守护互斥。
INSTANCE_LOCK_PATH = pathlib.Path(os.environ.get(
    'DSH_INSTANCE_LOCK', str(STATE_DIR / 'unified-daemon.lock')))
DEVICE_ALLOWLIST_PATH = STATE_DIR / 'practice-device-allowlist'

# ---- Agent 插件预设根 ----
# 默认写线上预设；演练/测试写插件时用 DSH_PRESET_ROOT 指到临时目录，产物不污染真实预设。
PRESET_ROOT = pathlib.Path(os.environ.get(
    'DSH_PRESET_ROOT', str(pathlib.Path.home() / '.dsh' / '.agent-presets')))

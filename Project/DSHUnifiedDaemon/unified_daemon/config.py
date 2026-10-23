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
BASE = _env_dir('DSH_BASE_DIR', str(pathlib.Path.home() / 'Documents'))
# Harness 安装本体目录（2026-09-19 从文稿迁出：文稿受 macOS 隐私保护，
# 后台自启的 /bin/sh 读不到，服务会静默崩溃重启）
DSH_INSTALL_DIR = _env_dir('DSH_INSTALL_DIR', str(pathlib.Path.home() / 'Library/Application Support/DeepSeekHarness/dsh'))
STATE_DIR = _env_dir('DSH_STATE_DIR', str(pathlib.Path.home() / '.dsh'))  # 守护运行时状态（日志/锁/签到）
# 允许从公网读取文件的设备清单：与 Practice 共用同一份，登记一次两边都认。
DEVICE_ALLOWLIST = _env_dir('DSH_DEVICE_ALLOWLIST', str(STATE_DIR / 'practice-device-allowlist'))
PRACTICE_ROOT = _env_dir('DSH_PRACTICE_ROOT', str(pathlib.Path(__file__).resolve().parent.parent.parent / 'practice' / 'practice-back'))
PRACTICE_DECL = _declared(PRACTICE_ROOT)
RUNTIME = PRACTICE_ROOT / PRACTICE_DECL.get('runtime_dir', 'runtime')
LOGS = PRACTICE_ROOT / PRACTICE_DECL.get('logs_dir', 'runtime/logs')
LOGS.mkdir(parents=True, exist_ok=True)
API_LOGS = _env_dir('DSH_API_LOGS_DIR', str(STATE_DIR / 'api-logs'))
API_LOGS.mkdir(parents=True, exist_ok=True)

# VAULT_FILE / 凭据读取函数见文末「配置库（vault）只读回落」一节。
TOKENHUB_API_BASE = os.environ.get('DSH_TOKENHUB_API_BASE', 'https://tokenhub.cash')
# b.ai 只放行推理路径与 /v1/balance，其余 /v1/* 一律 403：额度走 API Key 直读，不用网页账号密码。
BAI_API_BASE = os.environ.get('DSH_BAI_API_BASE', 'https://api.b.ai')
# 额度页里 api.b.ai 手机直连不到（2026-09-18 实测：DNS 被投毒成 Facebook/Twitter 段地址，三档 IP 全部 TLS 握手失败），
# 必须借这台 Mac 上 Clash Verge 的混合端口。守护把代理地址随凭证一起下发，App 只对这几家走代理，其余仍直连。
QUOTA_PROXY_PORT = int(os.environ.get('DSH_QUOTA_PROXY_PORT', '7897'))
QUOTA_PROXY_PROVIDERS = ('bai',)
# 额度页 b.ai 的定向转发口（见 quota_relay.py）：守护常驻监听，只放行 api.b.ai:443 的 CONNECT
# 转给上面的 QUOTA_PROXY_PORT。存在理由不是替代 Clash，而是不再赌 Clash Verge 那个会被它自己
# 写回 false 的 allow-lan——Clash 只留环回也行，手机连的是守护这一口。
QUOTA_RELAY_PORT = int(os.environ.get('DSH_QUOTA_RELAY_PORT', '8899'))
# 单条隧道字节上限与同时在途隧道数：转发口对局域网开着，这两条把蹭出口的空间压掉
QUOTA_RELAY_MAX_BYTES = int(os.environ.get('DSH_QUOTA_RELAY_MAX_BYTES', str(8 * 1024 * 1024)))
QUOTA_RELAY_MAX_TUNNELS = int(os.environ.get('DSH_QUOTA_RELAY_MAX_TUNNELS', '4'))

# ---- 配置库（vault）只读回落（2026-09-14 审计：三处硬编码副本收敛） ----
# 旧写法三家凭据各抄一份 Path.home()/'.dsh' 硬路径：无视 DSH_STATE_DIR/DSH_VAULT_FILE
# 覆盖（演练指向临时目录仍会读真实密钥库），且 import 时快照一次，vault 改了要重启才生效。
# 现在路径只定义一次、调用时读。唯一写入口是工具面 /v1/secret（tools 持锁原子写），本模块只读。
VAULT_FILE = _env_dir('DSH_VAULT_FILE', str(STATE_DIR / 'config-vault.json'))


def vault_data():
    """整档 vault JSON；文件缺失或损坏返回空文档，由调用方决定回落。"""
    try:
        data = json.loads(VAULT_FILE.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _provider_entries(data):
    """按"顶层 llm.providers → 历史 categories.llm.data.providers"顺序给出条目。"""
    sections = []
    top = data.get('llm')
    if isinstance(top, dict):
        sections.append(top)
    cats = data.get('categories')
    entry = cats.get('llm') if isinstance(cats, dict) else None
    legacy = entry.get('data') if isinstance(entry, dict) else None
    if isinstance(legacy, dict):
        sections.append(legacy)
    for section in sections:
        for p in section.get('providers', []):
            if isinstance(p, dict):
                yield p


def provider_api_key(provider_id):
    """LLM 供应商密钥：环境变量最高，其次 vault（现结构→历史 categories 兜底）。

    环境变量名以 vault 条目自带的 apiKeyEnv 为准，写死的映射只兜没有该字段的旧条目：
    后加供应商（如 b.ai）不必回来改这张表。
    """
    entries = [p for p in _provider_entries(vault_data()) if p.get('id') == provider_id]
    legacy_env = {'tokenhub': 'TOKENHUB_API_KEY', 'deepseek': 'DEEPSEEK_API_KEY', 'bai': 'BAI_API_KEY'}
    env_name = next((p.get('apiKeyEnv') for p in entries if isinstance(p.get('apiKeyEnv'), str) and p['apiKeyEnv']),
                    legacy_env.get(provider_id))
    if env_name and os.environ.get(env_name):
        return os.environ[env_name]
    for p in entries:
        key = p.get('apiKey')
        if isinstance(key, str) and key:
            return key
    return ''


def meta_console():
    """元衡控制台凭据：逐字段 环境变量 > vault 顶层 metaConsole > 历史 categories.metaConsole.data。

    返回 {base, username, password}；password 允许为空（未配置时由调用方报缺凭据）。
    """
    data = vault_data()
    top = data.get('metaConsole')
    top = top if isinstance(top, dict) else {}
    cats = data.get('categories')
    entry = cats.get('metaConsole') if isinstance(cats, dict) else None
    legacy = entry.get('data') if isinstance(entry, dict) else None
    legacy = legacy if isinstance(legacy, dict) else {}

    def field(env_name, key, default=''):
        env = os.environ.get(env_name)
        if env:
            return env
        for src in (top, legacy):
            value = src.get(key)
            if isinstance(value, str) and value:
                return value
        return default

    return {'base': field('DSH_META_CONSOLE_BASE', 'baseURL', 'https://cn.meta-api.vip'),
            'username': field('DSH_META_USERNAME', 'username', 'lbzz1906@qq.com'),
            'password': field('DSH_META_PASSWORD', 'password', '')}


# ---- 88FRP 面板（https://88frp.com/）：签到与流量额度查询 ----
PANEL_BASE = 'https://api.88frp.com/api'
PANEL_ACCOUNT_FILE = pathlib.Path(os.environ.get(
    'DSH_PANEL_ACCOUNT_FILE', str(STATE_DIR / '88frp-account.json')))
# 面板 token 缓存已迁往 frp88.PANEL_AUTH：config 只放常量，运行态归属主模块（2026-09-14 审计）。
# 面板没有"是否已签到"的查询接口（官方网页靠浏览器本地存储），把当天签到结果落盘记忆。
CHECKIN_STATE_FILE = STATE_DIR / '88frp-checkin-state.json'
# 官方总用量只有两位小数；锚定（官方值+当日字节增量）推算精确用量，锚点落盘跨重启。
TUNNEL_USED_ANCHOR_FILE = STATE_DIR / '88frp-used-anchor.json'

# b.ai 上游只给余额、没有"今日用量"（/v1/* 除推理路径与 /v1/balance 一律 403），今日消耗只能做差值：
# 每天 0 点记一次余额当基线，App 读到的当前余额减基线就是今天花的（见 bai_quota.py）。
BAI_BASELINE_FILE = _env_dir('DSH_BAI_BASELINE_FILE', str(STATE_DIR / 'bai-quota-baseline.json'))
BAI_BASELINE_TIME = os.environ.get('DSH_BAI_BASELINE_TIME', '00:00')

# ---- 兜底临时目录（每天 0 点后清掉隔夜未动的条目；单位是自然日，1 = 只留当天） ----
TMP_DIR = _env_dir('DSH_TMP_DIR', str(pathlib.Path.home() / 'Library' / 'Application Support' / 'DeepSeekHarness' / 'ai' / '.tmp'))
TMP_MAX_AGE_DAYS = int(os.environ.get('DSH_TMP_MAX_AGE_DAYS', '1'))

# ---- 长期记忆真相源（engramory 管辖；工具面 /v1/memory 只读检索） ----
MEMORY_ROOT = _env_dir('DSH_MEMORY_DIR', str(pathlib.Path.home() / 'Library' / 'Application Support' / 'DeepSeekHarness' / 'ai' / 'memory'))

# ---- 归档链路（/v1/archive：清单/正文/提炼台账/批量删除；/v1/memory 的 verify/dupcheck 在 memory.py） ----
# 会话正文与提炼台账的默认落点；台账是"哪些会话已提炼出哪些记忆文件"的唯一事实源。
SESSIONS_ROOT = _env_dir('DSH_SESSIONS_DIR', str(STATE_DIR / 'sessions'))
ARCHIVE_LEDGER_FILE = _env_dir('DSH_ARCHIVE_LEDGER',
                               str(pathlib.Path.home() / 'Library' / 'Application Support' / 'DeepSeekHarness' / 'ai' / 'memory' / 'archive-ledger.json'))
# Harness 本地 RPC（/api/<namespace>/<method>）鉴权：从凭据文件 browser-session 记录自签短时令牌。
HARNESS_CREDENTIALS_FILE = _env_dir('DSH_CREDENTIALS_FILE', str(pathlib.Path.home() / '.dsh' / '.credentials.yaml'))
# Harness 工作区台账（侧边栏分组的唯一事实源）。建会话点名 workspaceId 才会挂进分组；
# 不点名时 cwd 落到 Harness 进程工作目录、不挂任何工作区，侧边栏就多一条「未分组」会话。
WORKSPACES_FILE = _env_dir('DSH_WORKSPACES_FILE', str(STATE_DIR / 'storages' / 'workspace.json'))
# 会话正文是 zstd 压缩的 JSONL；解压工具固定走 Homebrew 真身（CommandLineTools 无 zstd）。
ZSTD_BIN = os.environ.get('DSH_ZSTD_BIN', '/opt/homebrew/bin/zstd')
# 每日自动提炼（只读版调度）：只往守护自建的专用会话发提示词，绝不注入既有会话。
LEARNER_ENABLED = os.environ.get('DSH_LEARNER_ENABLED', '1') == '1'
LEARNER_TIME = os.environ.get('DSH_LEARNER_TIME', '03:00')
LEARNER_STATE_FILE = _env_dir('DSH_LEARNER_STATE', str(STATE_DIR / 'archive-learner-state.json'))
# 专用提炼会话跑哪个 Agent 预设。必须点名工具面完整的内置预设：会话的组合在第一条消息之后
# 就被 Harness 锁死（agent-preset/locked），建会话时不点名就是"当时的部署默认"，一旦那个组合
# 挂载失败，这个会话就被永久钉在残缺工具面上——2026-10-04 实录：老专用会话只剩 19 个插件工具，
# 没有 bash/read/skill/run_code，每晚照投递、每晚一步活也干不了。默认 standard（纯内置组合：
# bash/文件/skill/todo/web 齐全，不依赖用户本地预设插件）；置空串=不点名，交回部署默认。
LEARNER_AGENT_PRESET = os.environ.get('DSH_LEARNER_AGENT_PRESET', 'standard').strip()

# ---- 定时任务统一调度（schedule.py：任务清单、开关、触发时刻与运行记录的唯一真相源）----
# 环境变量只给默认值；守护 App 改过的开关/点分落在 SCHEDULE_STATE_PATH，优先级高于环境变量，
# 改完即时生效（调度线程被唤醒重算，不等守护重启）。测试用 DSH_SCHEDULE_STATE_PATH 指到临时文件。
SCHEDULE_STATE_PATH = _env_dir('DSH_SCHEDULE_STATE_PATH', str(STATE_DIR / 'schedule-state.json'))
SENTIMENT_TIME = os.environ.get('DSH_SENTIMENT_TIME', '15:30')
CLEANUP_TIME = os.environ.get('DSH_CLEANUP_TIME', '00:01')
CHECKIN_TIME = os.environ.get('DSH_CHECKIN_TIME', '00:05')

# ---- Harness / 隧道 ----

# ---- 项目内资产（契约与脚本随实现同项目，不寄居 Harness 安装目录） ----
PROJECT_ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPTS_DIR = PROJECT_ROOT / 'scripts'
MARKET_SCRIPTS = SCRIPTS_DIR / 'market'
BILI_SCRIPTS = SCRIPTS_DIR / 'bili'                          # B 站视频内容提取脚本
BILI_SCRIPT = BILI_SCRIPTS / 'bili_extract.py'
GIT_SYNC_SCRIPT = SCRIPTS_DIR / 'git' / 'asset-sync.py'      # Git 资产盘点/推送脚本
UPDATE_SCRIPT = SCRIPTS_DIR / 'update-dsh.js'
CONTRACT_VALIDATOR = SCRIPTS_DIR / 'validate-contract.py'
TOOLPLANE_DIR = PROJECT_ROOT / 'toolplane'                  # 工具面契约所在

# ---- 服务身份（一个进程、两个监听面共用） ----
GATEWAY_NAME = 'dsh-gateway'
GATEWAY_VERSION = '2.0.0'

# ---- 控制面 ----
CONTROL_HOST = '0.0.0.0'
CONTROL_PORT = int(os.environ.get('DSH_CONTROL_PORT', '8888'))

# ---- 工具面（原独立 tool-service.js 已并入本进程；2026-09-06 起与管理面共用 8888 单监听，
#      /v1/* 工具路由仅本机回环可调，见 tools.GatewayHandler） ----
# 单监听下不存在第二个端口：自述与访问日志的端口真相只有 CONTROL_PORT。
# 双监听时代遗留的 DSH_TOOL_SERVICE_PORT 旋钮已删除——它曾让 /help、/health、访问日志
# 报出一个从未监听的幽灵端口（2026-09-14 审计）。
TOOL_PORT = CONTROL_PORT

# ---- 构建工具链（同一份 homebrew 前缀派生，换机/换版本只需覆盖一个变量） ----
HOMEBREW_PREFIX = os.environ.get('DSH_HOMEBREW_PREFIX', '/opt/homebrew')
NODE_BIN = os.environ.get('DSH_NODE_BIN', HOMEBREW_PREFIX + '/bin/node')
ADB_BIN = os.environ.get('DSH_ADB_BIN', HOMEBREW_PREFIX + '/bin/adb')
GRADLE_BIN = os.environ.get('DSH_GRADLE_BIN', HOMEBREW_PREFIX + '/opt/gradle-8.13/bin/gradle')
JAVA_HOME_DEFAULT = os.environ.get('DSH_JAVA_HOME', HOMEBREW_PREFIX + '/opt/temurin-17.jdk/Contents/Home')
ANDROID_HOME_DEFAULT = os.environ.get('DSH_ANDROID_HOME', HOMEBREW_PREFIX + '/share/android-commandlinetools')

# ---- Python 解释器（唯一真身，禁用 /usr/bin/python3 的 xcode 壳）----
# macOS 自带的 /usr/bin/python3 是 xcode-select 壳，TCC 完整磁盘访问授权不稳定（今天守护读不了
# ~/Documents 的根因）。项目内所有 Python 统一走 CommandLineTools 框架的真身二进制：
# 授权目标 = 启动器 = 责任进程 三者一致，一次授权覆盖整个守护进程树，杜绝"换版本/换路径后就失效"。
PYTHON_BIN = os.environ.get('DSH_PYTHON_BIN',
    '/Library/Developer/CommandLineTools/Library/Frameworks/Python3.framework/Versions/3.9/Resources/Python.app/Contents/MacOS/Python')

# ---- Harness / 隧道 ----
FRPC_CONFIG = pathlib.Path(os.environ.get(
    'DSH_FRPC_CONFIG', str(pathlib.Path.home() / 'Library' / 'Application Support' / 'DeepSeekHarness' / 'ai' / 'Project' / 'DSHUnifiedDaemon' / 'config' / 'frpc-mac.toml')))
# frpc 运行时配置必须落在 Documents 之外：launchd 环境里 frpc 自己打开 Documents 内的文件
# 会撞 TCC 同意墙（弹窗无法送达，open 永久挂起，2026-09-05 实测根因）。
# 源配置仍在项目 config/ 下，守护拉起隧道前渲染成本文件；frpc 只读这一份。
FRPC_RUNTIME_CONFIG = pathlib.Path(os.environ.get(
    'DSH_FRPC_RUNTIME_CONFIG', str(pathlib.Path.home() / '.dsh' / 'frpc' / 'frpc-mac.toml')))
# Harness 本体 3080 只绑定 127.0.0.1（dsh web 拒绝 --host 0.0.0.0）；
# 局域网客户端走 harness-lan-bridge 的 3082 薄转发（launchd: com.dsh.harness-lan-bridge）。
HARNESS_LAN_PORT = int(os.environ.get('HARNESS_LAN_PORT', '3082'))
# 中继监听端口：frpc 的 Harness 代理与 tunnel-relay 共用这一权威配置。
HARNESS_RELAY_PORT = int(os.environ.get('DSH_HARNESS_RELAY_PORT', '3083'))
HARNESS_TUNNEL_HOST = os.environ.get('HARNESS_TUNNEL_HOST', '8.137.213.214')
# Harness FRP 公网入口：服务端已分配 10585，对应本机 3083 隧道中继（gzip+不可变资源缓存，
# 首屏 ~1.2MB 裸传 → ~350KB）→ 3082 桥代理——壳 app 无令牌握手机制，
# 认证须由桥读取本地凭证自动完成；3080 直拨会让壳 app 卡登录墙（2026-09-05 实测）。
HARNESS_TUNNEL_PORT = int(os.environ.get('HARNESS_TUNNEL_PORT', '10585'))

# ---- 被管服务端口（唯一来源：控制面自述、进程环境、服务表都从这里取） ----
PRACTICE_PORT = int(os.environ.get('DSH_PRACTICE_PORT', '19531'))
PRACTICE_TUNNEL_PORT = int(os.environ.get('DSH_PRACTICE_TUNNEL_PORT', '13981'))
HARNESS_LOCAL_PORT = int(os.environ.get('DSH_HARNESS_PORT', '3080'))

# ---- goose ACP 服务（守护托管的 goose serve）----
# goose 资产根已归位到 AI/GOOSE；goose serve 作为守护下的常驻 ACP 服务，供客户端/上游驱动。
GOOSE_PORT = int(os.environ.get('DSH_GOOSE_PORT', '3000'))
GOOSE_BIN = os.environ.get('DSH_GOOSE_BIN', '/opt/homebrew/bin/goose')
# 托管 goose 时注入的环境：资产根 + 常驻核心约束（MOIM）。默认指向 AI 目录，可用 GOOSE_PATH_ROOT 覆盖。
GOOSE_RUNTIME_ENV = {
    'GOOSE_PATH_ROOT': os.environ.get('GOOSE_PATH_ROOT', str(pathlib.Path.home() / 'Library' / 'Application Support' / 'DeepSeekHarness' / 'ai' / 'GOOSE')),
    'GOOSE_MOIM_MESSAGE_FILE': os.environ.get('GOOSE_MOIM_MESSAGE_FILE', str(pathlib.Path.home() / 'Library' / 'Application Support' / 'DeepSeekHarness' / 'ai' / 'AGENTS.md')),
}
# goose 各 provider 需要的 API Key 环境变量；缺失时从 Deepseek 凭据引用文件补齐。
GOOSE_API_KEYS = ('BAI_API_KEY', 'TOKENHUB_API_KEY', 'META_API_KEY', 'DEEPSEEK_API_KEY')
GOOSE_CREDENTIAL_REF = pathlib.Path(os.environ.get(
    'DSH_CREDENTIALS_FILE', str(pathlib.Path.home() / '.dsh' / '.credentials.yaml')))
# goose serve 的 ACP 密钥：环境变量优先，否则读/建一个持久密钥文件（proc 启动时补齐）。
GOOSE_SERVE_SECRET_FILE = STATE_DIR / 'goose-serve-secret'
# goose 自定义供应商目录（模型清单的投影目标）：Harness 的模型经守护模型库投影到这里，
# 只为目录下已存在的供应商文件投影，不凭空造供应商。测试用 DSH_GOOSE_PROVIDERS_DIR 覆写。
GOOSE_PROVIDERS_DIR = pathlib.Path(os.environ.get(
    'DSH_GOOSE_PROVIDERS_DIR',
    str(pathlib.Path(GOOSE_RUNTIME_ENV['GOOSE_PATH_ROOT']) / 'config' / 'custom_providers')))

# ---- 受管服务 ----
# harness 的生死由 LaunchAgent com.dsh.harness 直接保活（launchd），守护不拥有它：
# 不 spawn、不停止、退出时不杀；只做端口探测展示状态，启停控制透传 launchctl。
# tool-service（工具路由 /v1/*，随 8888 单监听）已并入守护进程本体（BUILTIN_SERVICES）：
# 不再有独立子进程，随守护启停；对其 start/stop/restart 做内置化应答。
# 这样守护程序崩溃/升级重启都不会波及 Harness 本体。
# goose 由本守护直接托管（spawn/stop/监督/日志），与 practice 同类。
MANAGED_SERVICES = ('tunnel-relay', 'practice', 'tunnel', 'goose')
EXTERNAL_SERVICES = ('harness',)
BUILTIN_SERVICES = ('tool-service',)
HARNESS_LAUNCHD_LABEL = 'com.dsh.harness'
HARNESS_LAUNCHD_PLIST = pathlib.Path.home() / 'Library' / 'LaunchAgents' / 'com.dsh.harness.plist'
COMMANDS = {
    'practice': [PRACTICE_DECL.get('interpreter', PYTHON_BIN),
                 str(PRACTICE_ROOT / PRACTICE_DECL.get('entry', 'runtime/practice_backend.py'))],
    'practice-front': ['/bin/true'],
    'tunnel': ['/opt/homebrew/bin/frpc', '-c', str(FRPC_RUNTIME_CONFIG)],
    # 隧道中继：frpc 公网流量经 3083 压缩+缓存再进 3080（壳 app 首屏 ~1.2MB 裸传 → ~350KB gzip）。
    'tunnel-relay': [PYTHON_BIN, str(pathlib.Path(__file__).with_name('tunnel_relay.py'))],
    'goose': [GOOSE_BIN, 'serve', '--host', '127.0.0.1', '--port', str(GOOSE_PORT)],
}
# 这四项是管理器的稳定服务槽位：即使进程停止或尚未监听，也必须返回。
FIXED_SERVICES = {
    # Practice 前后端目前由同一个 HTTP 进程提供，但在管理器中分别展示各自入口状态。
    'practice-front': {'name': 'Practice 前端', 'port': PRACTICE_PORT, 'process': 'python3', 'health_path': '/',
                       'health_skip': True},  # 与后端同一进程：不单独探测根路径，复用 practice 槽位结果
    'practice': {'name': 'Practice 后端', 'port': PRACTICE_PORT, 'process': 'python3',
               'health_path': PRACTICE_DECL.get('health_path', '/api/v1/health')},
    'harness': {'name': 'Harness 本体', 'port': HARNESS_LOCAL_PORT, 'process': 'node', 'health_path': '/',
                'health_reachable': True},  # 根 URL 无 cookie 永远 401：以"可达"为健康，不以 2xx 为健康
    'tool-service': {'name': 'DSH Gateway 工具面', 'port': CONTROL_PORT, 'process': 'python3', 'health_path': '/health'},
    'goose': {'name': 'Goose ACP 服务', 'port': GOOSE_PORT, 'process': 'goose', 'health_path': '/status'},
    'tunnel': {'name': '隧道', 'port': HARNESS_TUNNEL_PORT, 'process': 'frpc', 'health_path': '/',
               'health_url': f'http://{HARNESS_TUNNEL_HOST}:{HARNESS_TUNNEL_PORT}/', 'listener_only': True},
    'tunnel-relay': {'name': '隧道中继', 'port': HARNESS_RELAY_PORT, 'process': 'python3', 'health_path': '/'},
}
# 管理界面/客户端可能用运行时别名请求控制，统一映射到真实服务 id。
CONTROL_IDS = {
    'practice-front': 'practice', 'practice': 'practice', 'python3-19531': 'practice',
    'harness': 'harness', 'harness-core': 'harness', 'node-3080': 'harness', 'node-3082': 'harness',
    'tool-service': 'tool-service', 'gateway-tools': 'tool-service',
    'goose': 'goose', 'goose-serve': 'goose', f'goose-{GOOSE_PORT}': 'goose',
    'tunnel': 'tunnel',
    'tunnel-relay': 'tunnel-relay', 'python3-3083': 'tunnel-relay',
}

# ---- 运行时文件（DSH_STATE_DIR 下） ----
# 并跑演练（临时端口起新实例）时用 DSH_INSTANCE_LOCK 覆盖锁路径，避免与真守护互斥。
INSTANCE_LOCK_PATH = pathlib.Path(os.environ.get(
    'DSH_INSTANCE_LOCK', str(STATE_DIR / 'unified-daemon.lock')))
# 设备允许清单路径的唯一真相是 DEVICE_ALLOWLIST（支持 DSH_DEVICE_ALLOWLIST 覆盖）；
# 这里曾有第二份写死副本，谁接上谁绕过演练开关（2026-09-14 审计后删除）。
# Android 繁忙设备清单：标记后构建安装入口对该设备一律止步（不装包、不跑测试），保护设备稳定。
# 测试用 DSH_DEVICE_BUSY_PATH 指到临时文件，产物不污染线上状态。
DEVICE_BUSY_PATH = _env_dir('DSH_DEVICE_BUSY_PATH', str(STATE_DIR / 'device-busy.json'))
# 自动拉起总开关持久化（守护 App 首页保活开关）：测试用 DSH_AUTO_RELAUNCH_PATH 覆写。
AUTO_RELAUNCH_PATH = _env_dir('DSH_AUTO_RELAUNCH_PATH', str(STATE_DIR / 'auto-relaunch.json'))
# 低吸自选股库（守护 App「低吸」页）：SQLite 单表，测试用 DSH_LOWXI_DB_PATH 指到临时文件。
LOWXI_DB_PATH = _env_dir('DSH_LOWXI_DB_PATH', str(STATE_DIR / 'lowxi.db'))
# 模型库（Harness 与 Goose 模型清单的唯一真相源）：SQLite 单表，测试用 DSH_MODELS_DB_PATH 覆写。
MODELS_DB_PATH = _env_dir('DSH_MODELS_DB_PATH', str(STATE_DIR / 'models.db'))
# 静默播放（创作者任务自循环）运行目录：state/meta/持久浏览器登录档都在这，测试用
# DSH_NETEASE_LOOP_DIR 指到临时目录；引擎与登录目录必须留在 ~/.dsh——launchd 读 Documents 撞 TCC（09-05 实录）。
LOOP_DIR = _env_dir('DSH_NETEASE_LOOP_DIR', str(STATE_DIR / 'netease-loop'))
LOOP_PLAYER_DIR = PROJECT_ROOT / 'player'
LOOP_ENGINE = PROJECT_ROOT / 'player' / 'loop.mjs'
# 已知设备身份（守护 App 首页设备卡 + 繁忙开关数据源）：
# - DEVICE_ALIASES（上节）值 = adb 物理序列号，是繁忙清单的键；
# - DEVICE_MODELS / DEVICE_TOKENS：营销型号与 X-Android-ID 身份令牌。注意 Android 8+ 每个
#   应用签名各自有独立 ANDROID_ID，`adb shell settings get secure android_id` 读到的是
#   shell 值（38bbbe16b994c569 / b03a66d85b6472f0），与 App 实际发送的令牌不同——真相以
#   /status 回显 androidId 的审计行为准（8888.log，via=lan/tunnel 行）：
#   守护 App 实测 手机=7a5162abc530f941、平板=6b8f0f5ac0c7c504（与 Practice 隧道日志一致，
#   均在允许清单内）。/status 用请求头与 DEVICE_TOKENS 比对，命中的设备标 self=true（本机）。
DEVICE_MODELS = {'tablet': 'Xiaomi Pad 7', 'phone': 'Redmi K80 Ultra'}
DEVICE_TOKENS = {'tablet': '6b8f0f5ac0c7c504', 'phone': '7a5162abc530f941'}

# ---- Agent 插件预设根 ----
# 默认写线上预设；演练/测试写插件时用 DSH_PRESET_ROOT 指到临时目录，产物不污染真实预设。
PRESET_ROOT = pathlib.Path(os.environ.get(
    'DSH_PRESET_ROOT', str(pathlib.Path.home() / '.dsh' / '.agent-presets')))

# ---- 工具面配置存档（模型提供商/模型 API Key + 隧道重要信息）----
# 唯一路径定义在文首「配置库（vault）只读回落」一节（VAULT_FILE）；此处曾重复定义一份。

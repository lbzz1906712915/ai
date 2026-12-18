"""全局配置：环境变量优先，未设置时用本机默认值。

约定：
- 可迁移路径（机器无关）走 `GUARD_*` 环境变量，未设置时回落到本机默认值；
- 本模块只放常量与顶层目录初始化，不产生业务行为；
- 所有其他模块通过 `from . import config` 引用。
"""
import json
import os
import pathlib
import re
import tempfile
import time


def _env_dir(name, default):
    value = os.environ.get(name)
    return pathlib.Path(value) if value else pathlib.Path(default)


# ---- 基础路径（GUARD_* 可覆盖） ----
BASE = _env_dir('GUARD_BASE_DIR', str(pathlib.Path.home() / 'Documents'))
# AI 资产根（2026-10-25 从已删除的 macOS Harness 安装目录迁出）。业务数据不随程序走：
# 默认仍指 ~/AI，解压到别处或另一台机器时用 GUARD_AI_ROOT 指过去（2026-11-15 P6 打包）。
AI_ROOT = _env_dir('GUARD_AI_ROOT', str(pathlib.Path.home() / 'AI'))
# 守护运行时状态（日志/锁/签到）：唯一实体路径在 AI 资产仓库内（2026-11-06 从 ~/.guard 迁入），
# 旧的 ~/.guard 只当兼容别名。GUARD_STATE_DIR 仍是测试覆写口
STATE_DIR = _env_dir('GUARD_STATE_DIR', str(AI_ROOT / 'Core' / 'state'))
# 允许从公网读取文件的设备清单：文件管理与状态面共用同一份。
DEVICE_ALLOWLIST = _env_dir('GUARD_DEVICE_ALLOWLIST', str(STATE_DIR / 'device-allowlist'))
# 隧道逐接口放行表（不是 frpc 节点路由）：一条接口一个开关，见 guard/tunnel_access.py。
TUNNEL_ACCESS_FILE = pathlib.Path(_env_dir(
    'GUARD_TUNNEL_ACCESS_FILE', str(STATE_DIR / 'tunnel-routes.json')))
# 抓取缓存（行情/情绪等）：一个 sqlite 文件取代各脚本目录下各自的 .cache/
CACHE_DB = pathlib.Path(_env_dir('GUARD_CACHE_DB', str(STATE_DIR / 'cache.sqlite')))
# 托管服务统一日志目录（unified-*.log）
LOGS = STATE_DIR / 'logs'
LOGS.mkdir(parents=True, exist_ok=True)
API_LOGS = _env_dir('GUARD_API_LOGS_DIR', str(STATE_DIR / 'api-logs'))
API_LOGS.mkdir(parents=True, exist_ok=True)
# H5 扩展插件目录：每个子目录一个插件（index.html + 资源），守护静态托管在 /h5/<插件名>/。
# 常驻功能（文件/额度/接口文档/定时任务）走 App 原生页；TTS/手指跟踪等扩展功能做成 H5，
# 页面里的 JS 直接调用现有 /api/v1/* 接口，新增插件只放目录、不改 App。
H5_ROOT = _env_dir('GUARD_H5_ROOT', str(pathlib.Path(__file__).resolve().parent.parent / 'h5'))
# ---- 兜底临时目录（每天 0 点后清掉隔夜未动的条目；单位是自然日，1 = 只留当天） ----
# 出网 HTTPS 的补充证书包（守护自带 Python 的默认校验路径是 macOS 那套 LibreSSL
# 证书包，缺部分新根：Cloudflare→SSL.com 这类新链会报 unable to get local issuer
# certificate，站点明明可达却下载/取数失败）。进程启动时就把 SSL_CERT_FILE 指到
# 完整那份，所有 urllib/http.client 的默认上下文一起生效，不一处处改调用方。
# GUARD_CA_BUNDLE 优先，其次 macOS 上 Homebrew 装的 CA 包。
CA_BUNDLES = tuple(
    pathlib.Path(p) for p in (
        os.environ.get('GUARD_CA_BUNDLE') or '',
        '/opt/homebrew/etc/ca-certificates/cert.pem',
        '/opt/homebrew/etc/openssl@3/cert.pem',
    ) if p
)


def _prefer_full_ca_bundle():
    """把解释器默认的 CA 包换成本机完整那份（只加环境变量，不动解释器文件）。"""
    if not os.environ.get('GUARD_CA_BUNDLE'):
        for bundle in CA_BUNDLES:
            if bundle.is_file():
                os.environ.setdefault('SSL_CERT_FILE', str(bundle))
                break


_prefer_full_ca_bundle()

TMP_DIR = _env_dir('GUARD_TMP_DIR', str(AI_ROOT / '.tmp'))
TMP_MAX_AGE_DAYS = int(os.environ.get('GUARD_TMP_MAX_AGE_DAYS', '1'))

# SVG 预览位图缓存（guard/imaging.py 用无头浏览器截出来的 PNG）：按源文件 mtime/大小/宽度做键，
# 改图自动失效；纯缓存，删掉只会让下次重新渲一遍。
SVG_PREVIEW_DIR = _env_dir('GUARD_SVG_PREVIEW_DIR', str(STATE_DIR / 'svg-preview'))
# 安装包公开下载目录：静态托管在 /dl/<文件名>，与 /h5/ 同构、同样免设备鉴权。
# 两者语义分开——h5/ 只放网页插件资源，dl/ 只放构建产物（<project>-latest.apk + versions.json）。
# 免鉴权意味着任何人拿到地址都能下，所以这里只留安装包，不放任何业务数据。
DL_ROOT = _env_dir('GUARD_DL_ROOT', str(pathlib.Path(__file__).resolve().parent.parent / 'dl'))

# VAULT_FILE / 凭据读取函数见文末「配置库（vault）只读回落」一节。
# b.ai 只放行推理路径与 /v1/balance，其余 /v1/* 一律 403：额度走 API Key 直读，不用网页账号密码。
BAI_API_BASE = os.environ.get('GUARD_BAI_API_BASE', 'https://api.b.ai')
# Command Code（GOAT 订阅）：额度走同一 host 下的 /alpha/billing/credits（命令行客户端 /usage 用的就是这条），
# 推理走 /provider/v1。两者同域，故只下发一个 base，App 自己拼路径。
CMD_API_BASE = os.environ.get('GUARD_CMD_API_BASE', 'https://api.commandcode.ai')
# TokenHub 套餐额度在控制台站（不是推理域名 api.tokenhub.market）：GET /api/me/packages 用同一把
# master key 鉴权，回包第一张卡就是当前套餐（total_quota / remaining_quota）。
TOKENHUB_API_BASE = os.environ.get('GUARD_TOKENHUB_API_BASE', 'https://tokenhub.cash')
# 额度页里 api.b.ai 手机直连不到（2026-09-18 实测：DNS 被投毒成 Facebook/Twitter 段地址，三档 IP 全部 TLS 握手失败），
# 必须借这台 Mac 上 Clash Verge 的混合端口。守护把代理地址随凭证一起下发，App 只对这几家走代理，其余仍直连。
QUOTA_PROXY_PORT = int(os.environ.get('GUARD_QUOTA_PROXY_PORT', '7897'))
QUOTA_PROXY_PROVIDERS = ('bai',)
# 额度页 b.ai 的定向转发口（见 quota_relay.py）：守护常驻监听，只放行 api.b.ai:443 的 CONNECT
# 转给上面的 QUOTA_PROXY_PORT。存在理由不是替代 Clash，而是不再赌 Clash Verge 那个会被它自己
# 写回 false 的 allow-lan——Clash 只留环回也行，手机连的是守护这一口。
QUOTA_RELAY_PORT = int(os.environ.get('GUARD_QUOTA_RELAY_PORT', '8899'))
# 单条隧道字节上限与同时在途隧道数：转发口对局域网开着，这两条把蹭出口的空间压掉
QUOTA_RELAY_MAX_BYTES = int(os.environ.get('GUARD_QUOTA_RELAY_MAX_BYTES', str(8 * 1024 * 1024)))
QUOTA_RELAY_MAX_TUNNELS = int(os.environ.get('GUARD_QUOTA_RELAY_MAX_TUNNELS', '4'))

_PROXY_EGRESS_CACHE = [0.0, QUOTA_PROXY_PORT]


def proxy_egress_port():
    """本机代理的实时出口端口；QUOTA_PROXY_PORT 只是回落值。

    代理软件更新的预案：换代理后端口可能跟着变（2026-11-03 实测：更新代理软件后
    7897 一度不再监听，写死拨它的链路整条挂掉）。代理软件切换时一定会重写
    macOS 系统代理设置（scutil --proxy 所见），那才是实时真相——拨号前读它，
    读不到或系统没配代理就回落到配置值。缓存 15 秒，免得每个请求都查系统设置。
    """
    now = time.time()
    if now - _PROXY_EGRESS_CACHE[0] < 15:
        return _PROXY_EGRESS_CACHE[1]
    port = QUOTA_PROXY_PORT
    try:
        import urllib.request
        for scheme in ('https', 'http'):
            url = urllib.request.getproxies().get(scheme) or ''
            hostport = url.rsplit('://', 1)[-1].rsplit('@', 1)[-1]
            if ':' in hostport and hostport.rsplit(':', 1)[1].isdigit():
                port = int(hostport.rsplit(':', 1)[1])
                break
    except (OSError, ValueError, ImportError):
        pass
    _PROXY_EGRESS_CACHE[0] = now
    _PROXY_EGRESS_CACHE[1] = port
    return port

# Bridge（opencode）侧的 b.ai 转发口（见 bai_proxy.py）：api.b.ai 的 DNS 被污染，Node 客户端直连永远握手失败，
# 而 opencode 不读 macOS 系统代理（只有 Python 读），所以守护在自己回环上开一条窄转发口，
# opencode.json 里 bai provider 的 baseUrl 指到这里。只绑 127.0.0.1。
BAI_PROXY_PORT = int(os.environ.get('GUARD_BAI_PROXY_PORT', '8898'))

# TokenHub 的定向转发口（见 tokenhub_proxy.py）：api.tokenhub.market 的权威 DNS 只回
# 159.75.184.200，那台证书 2026-12-07 02:26 UTC 起过期；同域名 82.157.103.235 证书有效。
# 证书只签域名，baseURL 填 IP 会 ALTNAME 失败，所以本机开一条口、SNI 仍用原域名。
TOKENHUB_PROXY_PORT = int(os.environ.get('GUARD_TOKENHUB_PROXY_PORT', '8896'))

# OpenCode Go 分组的本地可见白名单（2026-11-06 用户定案）。
# 起因：用户在 OpenCode 网页端手动关掉了一批模型分组，但网页版的开关状态本地读不到
# （引擎 /config、/api/model、opencode.db 三处都没有分组级 enable/disable 字段），
# 每次配置一变就得回网页端抓一遍。用户定案：不去网页端取，直接在守护侧本地写死名单。
# 名单口径：只留国产三家——阿里千问、智谱 GLM、DeepSeek；国外厂商（OpenAI/Anthropic/xAI/
# Meta/Google 等）在本机不可用，免费目录也一并去掉。
# 写死的是「厂商分组」这一层，不是模型 id：上游以后新增同厂商模型会自动出现，
# 新增别的厂商则默认不显示（要显示就往这个列表里加一条 vendor key）。
# 2026-11-10 曾加过 tencent（上游 Go 目录的混元组有 hy3 / hy4-preview / hy4），同日用户
# 嫌贵撤回：hy4 输入 0.834、输出 2.501，是 hy3 的六倍；hy3 便宜但 DeepSWE 只有 28.0，
# 长程改代码不如在用的 flash 档。要再放行，往这个元组加回 'tencent' 一条即可。
# 2026-11-14 用户要求隐藏智谱与千问，只剩 DeepSeek 一家可见（要放行就加回 vendor key）。
OPENGO_VISIBLE_VENDORS = ('deepseek',)

# OpenCode 内置免费目录是否显示。2026-11-06 用户定案不显示；2026-11-08 用户定向修订：
# 免费模型单独做成 Free 分组好让 App 选择，但同样只收国产三家——目录重新可见，
# 组内按 OPENCODE_FREE_VENDOR_PREFIXES 前缀过滤（内置免费目录的模型 id 无厂商段，
# 已实测：免费档只有 deepseek-v4.1-flash-free 与 glm-5.3-flash-free 两条国产模型，
# qwen 没有免费版；iceman/inkling/mimo 等不在国产三家，不进组）。
# 2026-11-10 复核：腾讯混元在内置免费目录里没有 -free 条目（opencode models 实测只有
# deepseek/glm/iceman/inkling/longcat/mimo/minimax 的 -free），所以不加 hy 前缀——
# 没有免费档就不进组，不在这里猜。
OPENCODE_FREE_VISIBLE = True
OPENCODE_FREE_VENDOR_PREFIXES = (('deepseek', 'deepseek'), ('glm', 'zhipuai'), ('qwen', 'alibaba'))


# 模型库（models.db）的供应商 id → Bridge（opencode）侧 provider id。
# App 的聊天页与额度页共用同一份模型库（守卫同一口径：能选的就是额度页里开着的那几个），
# 但 opencode 的 provider 命名不同：模型库 deepseek-official 在 opencode.json 里叫 deepseek
# （TokenHub 分组 2026-11-14 按用户要求整组删除，别名一并移除）。选中的模型按这张表翻译后再传入 prompt。
BRIDGE_PROVIDER_ALIAS = {
    'deepseek-official': 'deepseek',
    'bai': 'bai',
}


def bridge_provider_for(provider):
    """模型页/模型库的 provider id → opencode 侧 provider id。

    除静态别名表外，OpenGo 与 OpenCode 免费目录在模型页是「分组 id」：
    opengo-<vendor> 一律归到 opencode-go，opencode-free 归到 opencode。
    """
    pid = (provider or '').strip()
    if pid.startswith('opengo-'):
        return 'opencode-go'
    if pid == 'opencode-free':
        return 'opencode'
    return BRIDGE_PROVIDER_ALIAS.get(pid, pid)

# ---- 配置库（vault）只读回落（2026-09-14 审计：三处硬编码副本收敛） ----
# 旧写法三家凭据各抄一份 Path.home()/'.guard' 硬路径：无视 GUARD_STATE_DIR/GUARD_VAULT_FILE
# 覆盖（演练指向临时目录仍会读真实密钥库），且 import 时快照一次，vault 改了要重启才生效。
# 现在路径只定义一次、调用时读。唯一写入口是工具面 /v1/secret（tools 持锁原子写），本模块只读。
VAULT_FILE = _env_dir('GUARD_VAULT_FILE', str(STATE_DIR / 'config-vault.json'))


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
    legacy_env = {'deepseek': 'DEEPSEEK_API_KEY', 'bai': 'BAI_API_KEY'}
    env_name = next((p.get('apiKeyEnv') for p in entries if isinstance(p.get('apiKeyEnv'), str) and p['apiKeyEnv']),
                    legacy_env.get(provider_id))
    if env_name and os.environ.get(env_name):
        return os.environ[env_name]
    for p in entries:
        key = p.get('apiKey')
        if isinstance(key, str) and key:
            return key
    return ''


def provider_api_keys_by_env():
    """{环境变量名: 密钥}：配置库里的供应商密钥，按各自 apiKeyEnv 归位。

    opencode.json 用 {env:NAME} 引用密钥，opencode 是 Node 子进程、不读配置库，
    所以拉起它时把这张表注入环境（密钥不落在 agent 目录里）。
    """
    out = {}
    for p in _provider_entries(vault_data()):
        if not isinstance(p, dict):
            continue
        env_name = p.get('apiKeyEnv')
        key = p.get('apiKey')
        if isinstance(env_name, str) and env_name and isinstance(key, str) and key:
            out[env_name] = key
    return out  # opencode.json 用 {env:NAME} 引用密钥，拉起 serve 前把这张表注入环境


# ---- 88FRP 面板（https://88frp.com/）：签到与流量额度查询 ----
PANEL_BASE = 'https://api.88frp.com/api'
PANEL_ACCOUNT_FILE = pathlib.Path(os.environ.get(
    'GUARD_PANEL_ACCOUNT_FILE', str(STATE_DIR / '88frp-account.json')))
# 面板 token 缓存已迁往 frp88.PANEL_AUTH：config 只放常量，运行态归属主模块（2026-09-14 审计）。
# 面板没有"是否已签到"的查询接口（官方网页靠浏览器本地存储），把当天签到结果落盘记忆。
CHECKIN_STATE_FILE = STATE_DIR / '88frp-checkin-state.json'
# 隧道选路状态：上次自动换节点的时刻与已确认不可达的节点（换节点冷却、避免反复切）。
TUNNEL_ROUTE_STATE_FILE = STATE_DIR / '88frp-route.json'
# 官方总用量只有两位小数；锚定（官方值+当日字节增量）推算精确用量，锚点落盘跨重启。
TUNNEL_USED_ANCHOR_FILE = STATE_DIR / '88frp-used-anchor.json'

# b.ai 上游只给余额、没有"今日用量"（/v1/* 除推理路径与 /v1/balance 一律 403），今日消耗只能做差值：
# 每天 0 点记一次余额当基线，App 读到的当前余额减基线就是今天花的（见 bai_quota.py）。
BAI_BASELINE_FILE = _env_dir('GUARD_BAI_BASELINE_FILE', str(STATE_DIR / 'bai-quota-baseline.json'))
BAI_BASELINE_TIME = os.environ.get('GUARD_BAI_BASELINE_TIME', '00:00')

# ---- 长期记忆真相源（engramory 管辖；工具面 /v1/memory 检索与归档校验） ----
MEMORY_ROOT = _env_dir('GUARD_MEMORY_DIR', str(AI_ROOT / 'knowledge'))

# ---- 技能库真相源（工具面 /v1/skill 按技能名 CRUD；测试用 GUARD_SKILL_DIR 覆写） ----
SKILL_ROOT = _env_dir('GUARD_SKILL_DIR', str(AI_ROOT / 'assets' / 'skill'))
# 接口文档的静态正文（2026-11-15 用户定）：守护从 OpenAPI 生成，放 assets/api-docs/，
# 是生成物而不是手写规范。
API_DOC_ROOT = _env_dir('GUARD_API_DOC_DIR', str(AI_ROOT / 'assets' / 'api-docs'))
# 组件库索引（2026-11-16 用户定）：组件库不再写成 md，组件本体只在 FathomCatalog 与这份
# 生成索引里各一份；工具面 /v1/components 读它，App 组件页读登记表：
# 同一份数据、两个消费者，不会再出现「文档里一份、页面里一份」的重复。
COMPONENT_INDEX = _env_dir('GUARD_COMPONENT_INDEX', str(AI_ROOT / 'assets' / 'components.json'))
# 内容标签登记（2026-11-16 用户要求）：统一检索的精确收窄靠标签。
# 一份文件登记「全源里的谁带哪些标签」，加标签改文件即可，不发版；缺文件＝没有标签。
SEARCH_TAGS_FILE = _env_dir('GUARD_SEARCH_TAGS', str(AI_ROOT / 'assets' / 'search-tags.json'))

# ---- 归档链路（/v1/archive：正文提炼 digest 与提炼台账；记忆写入 write 与校验 verify 在 memory.py） ----
# 会话正文与提炼台账的默认落点；台账是"这个会话已被提炼过"的临时账本，不是长期事实源。
SESSIONS_ROOT = _env_dir('GUARD_SESSIONS_DIR', str(STATE_DIR / 'sessions'))
# 台账只为一件事存在：提炼成功但没删掉的会话，留到下一班补删（不重复提炼）。
# 会话删掉后台账条目就是墓碑、没人再查，所以放临时目录由每日清理自然淘汰——
# 每班只写当天条目，隔夜即清，不再无限膨胀，也不进 Git。
ARCHIVE_LEDGER_FILE = _env_dir('GUARD_ARCHIVE_LEDGER',
                               str(TMP_DIR / 'archive-ledger.json'))
# OpenCode 会话库（季度升级后双布局并存：v1 session/message/part + v2 session_v2/*，同一库文件）。
# 解析与删除在 guard/opencode_sessions.py；serve 监督与鉴权在 guard/opencode_bridge.py。
def _opencode_db_file():
    """会话库落点：POSIX 在 ~/.local/share/opencode，Windows 在 %LOCALAPPDATA%\\opencode。

    两边都列出来，取第一个真实存在的库；都不存在时按当前平台给默认值——
    这样同一份代码在哪台机器上都能读到本机 OpenCode 写的库，不用改环境变量。
    """
    home = pathlib.Path.home()
    candidates = [home / '.local' / 'share' / 'opencode' / 'opencode.db']
    if os.name == 'nt':
        local = pathlib.Path(os.environ.get('LOCALAPPDATA') or home / 'AppData' / 'Local')
        candidates += [local / 'opencode' / 'opencode.db',
                       pathlib.Path(os.environ.get('APPDATA') or home / 'AppData' / 'Roaming') / 'opencode' / 'opencode.db']
    for path in candidates:
        if path.exists():
            return str(path)
    return str(candidates[1] if os.name == 'nt' else candidates[0])


OPENCODE_DB_FILE = os.environ.get('GUARD_OPENCODE_DB_FILE', _opencode_db_file())
# 用户锁住的会话 id（侧栏右键/右滑锁上）：每日深夜记忆提炼跑完照旧删其余会话，
# 这些一律留着（2026-11-30 用户定）。是用户的长期选择，所以放 STATE_DIR 不进 .tmp。
OPENCODE_LOCK_FILE = _env_dir('GUARD_OPENCODE_LOCK_FILE',
                              str(STATE_DIR / 'opencode-locks.json'))
# 自装运行时根目录（版本目录登记在 assets/runtime/runtime.json）：2026-11-19 起本机所有
# 解释器与工具链都从这里取，不再依赖 Homebrew 路径（brew 升级会换 Cellar 目录）。
RUNTIME_ROOT = _env_dir('GUARD_RUNTIME_ROOT', str(AI_ROOT / 'assets' / 'runtime'))
_IS_WINDOWS = os.name == 'nt'
# 运行时登记表写入口：mac 写共用的 runtime.json（入库），Windows 写本机私有的
# runtime.local.json（不入库）——两台机器各装各的二进制，共用一份表会互相覆盖 bin 路径。
RUNTIME_TABLE_PATH = RUNTIME_ROOT / ('runtime.local.json' if _IS_WINDOWS else 'runtime.json')


def runtime_table():
    """合并后的登记表：runtime.json 打底，runtime.local.json 按 id 覆盖。"""
    return _runtime_table()


def _runtime_table():
    """登记表：runtime.json 入库共用，runtime.local.json（本机私有、不入库）按 id 覆盖。

    两台机器共用同一个仓库时，runtime.json 里的 bin 是各自平台的路径；本机装了什么写进
    runtime.local.json，就不会互相覆盖，也不会把 mac 的路径带到 Windows 上。
    """
    table = {}
    for name in ('runtime.json', 'runtime.local.json'):
        try:
            data = json.loads((RUNTIME_ROOT / name).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        for item in data.get('runtimes') or []:
            if item.get('id'):
                key = str(item['id'])
                # 逐键合并：本机表只覆盖它写了的字段，共用表里的说明/来源不丢。
                table[key] = {**table.get(key, {}), **item}
    return table


def _runtime_bin(unit_id, env_name, mac_rel, win_rel):
    """环境变量 > runtime.json 登记 > 平台默认值。

    runtime.json 是版本控制器的真相源；克隆到新机器（尤其 Windows）后由
    `python -m guard.bootstrap` 装运行时并改写它，业务代码不用知道装在哪。
    Windows 只认 binWindows，不看 mac 那条 bin——否则会拿 mac 的路径去执行。
    """
    override = os.environ.get(env_name)
    if override:
        return override
    entry = _runtime_table().get(unit_id) or {}
    rel = win_rel if _IS_WINDOWS else mac_rel
    if _IS_WINDOWS:
        if entry.get('binWindows'):
            return str(AI_ROOT / entry['binWindows'])
    elif entry.get('bin'):
        return str(AI_ROOT / entry['bin'])
    return str(RUNTIME_ROOT / rel)


# 会话正文是 zstd 压缩的 JSONL；解压工具走 assets 版真身（CommandLineTools 无 zstd）。
ZSTD_BIN = _runtime_bin('zstd', 'GUARD_ZSTD_BIN', 'zstd/1.5.7/zstd', 'zstd/1.5.7/zstd.exe')


def _chrome_bin():
    """无头浏览器：图表导出（SVG）与 SVG 预览（PNG）共用。

    assets/runtime 里没登记浏览器（体积大、且各平台自带），所以按「环境变量 →
    Playwright 缓存 → 系统安装」找，找不到就回空串，由调用方报「渲染引擎不在位」。
    """
    override = os.environ.get('GUARD_CHROME_BIN') or os.environ.get('ARCHIFY_CHROME')
    if override and pathlib.Path(override).is_file():
        return override
    homes = [pathlib.Path.home() / 'Library' / 'Caches' / 'ms-playwright',
             pathlib.Path(os.environ.get('LOCALAPPDATA', '')) / 'ms-playwright']
    for cache in homes:
        if not cache.is_dir():
            continue
        for name in sorted((p.name for p in cache.glob('chromium-*')), reverse=True):
            for rel in ('chrome-mac/Chromium.app/Contents/MacOS/Chromium',
                        'chrome-win/chrome.exe', 'chrome-linux/chrome'):
                cand = cache / name / rel
                if cand.is_file():
                    return str(cand)
    for cand in ('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
                 '/Applications/Chromium.app/Contents/MacOS/Chromium',
                 '/usr/bin/google-chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser',
                 r'C:\Program Files\Google\Chrome\Application\chrome.exe',
                 r'C:\Program Files (x86)\Google\Chrome\Application\chrome.exe',
                 r'C:\Program Files\Microsoft\Edge\Application\msedge.exe',
                 r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'):
        if pathlib.Path(cand).is_file():
            return cand
    return ''


CHROME_BIN = _chrome_bin()

# ---- 定时任务统一调度（schedule.py：任务清单、开关、触发时刻与运行记录的唯一真相源）----
# 环境变量只给默认值；守护 App 改过的开关/点分落在 SCHEDULE_STATE_PATH，优先级高于环境变量，
# 改完即时生效（调度线程被唤醒重算，不等守护重启）。测试用 GUARD_SCHEDULE_STATE_PATH 指到临时文件。
SCHEDULE_STATE_PATH = _env_dir('GUARD_SCHEDULE_STATE_PATH', str(STATE_DIR / 'schedule-state.json'))
MORNING_AUDIO_TIME = os.environ.get('GUARD_MORNING_AUDIO_TIME', '09:00')
# 2026-12-06 用户定：早听只播到 12 号，那一班播完排班自毁（App 里仍可恢复）
MORNING_AUDIO_RETIRES_ON = os.environ.get('GUARD_MORNING_AUDIO_RETIRES_ON', '2026-12-12')
MORNING_AUDIO_FILE = os.environ.get('GUARD_MORNING_AUDIO_FILE',
                                    str(AI_ROOT / 'output' / '时政早听.mp3'))
OPENCODE_DISTILL_TIME = os.environ.get('GUARD_OPENCODE_DISTILL_TIME', '03:00')
# 提炼专用会话用哪几档模型（2026-12-15 用户定：不固定一家，不能用了就往下换一家）。
# 顺序：OpenCode free → OpenCode Go → Command Code；bai 不进候选。
# 免费档放最前是为省额度，耗尽就换付费档，付费档也挂才去 Command Code。
# 格式 "provider/model"（模型 id 里带斜杠就多切一刀，按第一刀分家）；聊天页当时选哪档与夜里无关。
OPENCODE_DISTILL_MODELS = tuple(spec.strip() for spec in os.environ.get(
    'GUARD_OPENCODE_DISTILL_MODELS',
    'opencode/deepseek-v4.1-flash-free,'
    'opencode-go/deepseek-v4.1-flash,'
    'cmd/deepseek/deepseek-v4.1-flash').split(',') if spec.strip())
# 夜间固定链（2026-11-26 用户定）：临时目录清理 → 换新 → 隧道巡检 → 隧道签到 → 记忆巩固 →
# 代码推送合成一条，六步共用这一个排班点，顺序固定。清理放最前：先把隔夜临时文件丢掉再做别的。
# 巩固会合并/归档记忆文件，必须排在推送之前，
# 让当晚落档的记忆一起被带走；提炼（03:00，最长跑过 20 分钟）还在跑时，链里的
# 换新/巩固/推送按既有互斥让路，15 分钟后只补没交差的步骤。守护自己换新放最后。
NIGHTLY_TIME = os.environ.get('GUARD_NIGHTLY_TIME', '04:00')
# 反思节拍：距上次反思满 7 天才再开一班（按自然日算，状态文件里记上次日期）。
DREAM_REFLECT_DAYS = int(os.environ.get('GUARD_DREAM_REFLECT_DAYS', '7'))
DREAM_STATE_PATH = _env_dir('GUARD_DREAM_STATE_PATH', str(STATE_DIR / 'dream-state.json'))
# OpenCode 引擎换新（2026-11-15 用户定）：把 serve 停掉、等几秒再拉起。
# 长跑实例的内存只涨不落，凌晨换新比白天手动重启安全；停与起之间留出的秒数
# 让旧进程把日志和会话文件落完，不要压成 0 秒的硬替换。
SERVE_RESTART_WAIT_SEC = float(os.environ.get('GUARD_SERVE_RESTART_WAIT_SEC', '5'))
# 凌晨进程换新的名单（2026-11-16 用户定）：serve 换新之后再逐个换掉"代码改了不重启就
# 一直在跑旧版本"的常驻进程。bridge 最先——它是独立常驻进程，只重启守护主进程不会带上
# 它的新代码（2026-11-16 提问卡片只显示标题就是这么漏的）；guard 放最后，
# 由 launchd 换新自己（先编译自检、有任务在跑就跳过）。留空串表示只换 serve。
STACK_RESTART_TARGETS = tuple(
    x.strip() for x in os.environ.get(
        'GUARD_STACK_RESTART_TARGETS', 'bridge,guard').split(',') if x.strip())
# 守护自换新的延时：先让定时任务的运行记录落盘，再让 launchd 杀进程。
STACK_RESTART_SELF_DELAY_SEC = float(os.environ.get('GUARD_STACK_RESTART_SELF_DELAY_SEC', '5'))

# ---- 项目内资产（契约与脚本随实现同项目） ----
PROJECT_ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPTS_DIR = PROJECT_ROOT / 'scripts'
GIT_SYNC_SCRIPT = SCRIPTS_DIR / 'git' / 'asset-sync.py'      # Git 资产盘点/推送脚本
CONTRACT_VALIDATOR = SCRIPTS_DIR / 'validate-contract.py'
TOOLPLANE_DIR = PROJECT_ROOT / 'toolplane'                  # 工具面契约所在

# ---- 服务身份（一个进程、两个监听面共用） ----
GATEWAY_NAME = 'guard'
GATEWAY_VERSION = '2.0.0'

# ---- 服务发现路径 ----
# 规范路径是 /.well-known/guard.json。旧名 /.well-known/dsh.json 作为兼容别名保留：
# 已安装的旧版 App 硬编码了旧路径，删掉会让它们发现不到网关。App 侧改完后（需重装 APK）才能移除别名。
WELL_KNOWN_PATH = '/.well-known/guard.json'
WELL_KNOWN_COMPAT_PATHS = ('/.well-known/dsh.json',)

# ---- 控制面 ----
CONTROL_HOST = '0.0.0.0'
CONTROL_PORT = int(os.environ.get('GUARD_CONTROL_PORT', '8888'))

# ---- 工具面（原独立 tool-service.js 已并入本进程；2026-09-06 起与管理面共用 8888 单监听，
#      /v1/* 工具路由仅本机回环可调，见 tools.GatewayHandler） ----
# 单监听下不存在第二个端口：自述与访问日志的端口真相只有 CONTROL_PORT。
# 双监听时代遗留的 GUARD_TOOL_SERVICE_PORT 旋钮已删除——它曾让 /help、/health、访问日志
# 报出一个从未监听的幽灵端口（2026-09-14 审计）。
TOOL_PORT = CONTROL_PORT

# 本机回环地址：自述里的 base_url、来源闸门的网段判断都从这里取，不在代码里写死字面量。
LOOPBACK = os.environ.get('GUARD_LOOPBACK', '127.0.0.1')
LOOPBACK_V4_PREFIX = '127.'                                 # IPv4 回环整段（127.0.0.0/8）

# ---- 构建工具链（统一走 assets/runtime 的自装版本） ----
# 路径真相 = assets/runtime/runtime.json 的 bin（版本控制器写的同一份）；
# 没登记时才回落硬编码默认值。Windows 上可执行文件带 .exe、node/python 在包根目录，
# 所以回落值按平台分开写——克隆到 Windows 后 bootstrap 装上运行时就改写 runtime.json。
NODE_BIN = _runtime_bin('node', 'GUARD_NODE_BIN',
                        'node/v26.13.1/bin/node', 'node/v26.13.1/node.exe')
ADB_BIN = _runtime_bin('android-sdk', 'GUARD_ADB_BIN',
                       'android-sdk/15641748/platform-tools/adb',
                       'android-sdk/15641748/platform-tools/adb.exe')
GRADLE_BIN = _runtime_bin('gradle', 'GUARD_GRADLE_BIN',
                          'gradle/8.14.4/bin/gradle', 'gradle/8.14.4/bin/gradle.bat')
JAVA_HOME_DEFAULT = os.environ.get('GUARD_JAVA_HOME',
                                   str(pathlib.Path(_runtime_bin(
                                       'jdk', 'GUARD_JAVA_BIN',
                                       'jdk/temurin-17.0.21+9/Contents/Home/bin/java',
                                       'jdk/temurin-17.0.21+9/bin/java.exe')).parent.parent))
ANDROID_HOME_DEFAULT = os.environ.get('GUARD_ANDROID_HOME',
                                      str(pathlib.Path(ADB_BIN).parent.parent))
# 音视频与包管理器：ffmpeg 供抽音轨/转码，uv 供临时 venv 与 pip 安装，都走自装真身。
# 调用方一律取这两个常量，不裸调 `ffmpeg`/`uv`（PATH 里没有它们，见 BIN_PATH_DIRS）。
FFMPEG_BIN = _runtime_bin('ffmpeg', 'GUARD_FFMPEG_BIN',
                          'ffmpeg/9.0.2-arm64/bin/ffmpeg',
                          'ffmpeg/9.0.2-win64/bin/ffmpeg.exe')
UV_BIN = _runtime_bin('uv', 'GUARD_UV_BIN', 'uv/0.13.9/uv', 'uv/0.13.9/uv.exe')
# 子进程 PATH 追加的工具目录（adb、node、ffmpeg 的兄弟命令）：不再挂 Homebrew 前缀/bin。
BIN_PATH_DIRS = [str(pathlib.Path(ADB_BIN).parent), str(pathlib.Path(NODE_BIN).parent),
                 str(pathlib.Path(FFMPEG_BIN).parent)]


def child_env(extra=None):
    """子进程环境：PATH 末尾追加自装工具目录（ffmpeg 被 mlx/yt-dlp 内部直接 exec，必须可见）。

    `extra` 里的键覆盖同名环境变量；不给就只补 PATH。
    """
    env = dict(os.environ)
    env['PATH'] = os.pathsep.join([p for p in [env.get('PATH', ''), *BIN_PATH_DIRS] if p])
    env.update(extra or {})
    return env

# ---- Python 解释器（统一走 assets/runtime 自装的 3.14 真身，不用 /usr/bin/python3 的 xcode 壳）----
# macOS 自带的 /usr/bin/python3 是 xcode-select 壳，TCC 完整磁盘访问授权不稳定（曾导致守护读不了
# ~/Documents）。launchd plist 用 GUARD_PYTHON_BIN 指向同一真身：授权目标 = 启动器 = 责任进程
# 三者一致，一次授权覆盖整个守护进程树；换版本时改这一处（以及 plist 里的真身路径）。
PYTHON_BIN = _runtime_bin('python', 'GUARD_PYTHON_BIN',
                          'python/cpython-3.14.10/bin/python3.14',
                          'python/cpython-3.14.10/python.exe')

# ---- 本机语音转写（B 站视频等长音频 → 文字稿）----
# 解释器单独钉 3.12：mlx-whisper 依赖 torch，上游还没有 3.14 的轮子；这里给的是 `uv run --python`
# 的版本号（uv 自己找/装对应解释器），不是 PYTHON_BIN 路径。
ASR_PYTHON = os.environ.get('GUARD_ASR_PYTHON', '3.12')
ASR_MODEL = os.environ.get('GUARD_ASR_MODEL', 'mlx-community/whisper-large-v3-turbo')
# 直连 huggingface.co 本机不通（12 秒超时），镜像 0.8 秒；换网络时用环境变量覆盖。
ASR_HF_ENDPOINT = os.environ.get('GUARD_ASR_HF_ENDPOINT', 'https://hf-mirror.com')
# 整段转写上限：一小时视频实测约 8 分钟，840 秒留足余量（MCP 桥的调用超时同为 900 秒）。
ASR_TIMEOUT = int(os.environ.get('GUARD_ASR_TIMEOUT', '840'))

# ---- 扫描增强（guard/ports/scan.py + guard/scan_runner.py） ----
# 增强算法的依赖（numpy/opencv）不进守护 venv：靠 uv 现拉，缓存命中后每次约 0.1 秒。
# 一张 A4 拍照（4000x3000）实测 1~3 秒，超时按最坏情况留到 120 秒。
SCAN_TIMEOUT = int(os.environ.get('GUARD_SCAN_TIMEOUT', '120'))
# 成品落这里，与 .tmp 分开：.tmp 每天清，成品是要留的
SCAN_OUTPUT_DIR = _env_dir('GUARD_SCAN_OUTPUT_DIR', str(AI_ROOT / 'output' / 'scan'))

# ---- 扫描王原生引擎（guard/ports/scan_engine.py） ----
# 主路径：把扫描全能王的 arm64 原生库 + harness.dex 推到手机上，走 app_process 加载，
# 跑与它 `ImageProgressClient` 相同的顺序（EXIF 摆正 → 抠边 → 透视 → 增强 → 出图）。
# Mac 上没有 bionic，dlopen 不了这些 so，只能借设备执行。关闭后退回本机 uv+opencv 算法。
SCAN_ENGINE_ENABLED = os.environ.get('GUARD_SCAN_ENGINE', '1').strip().lower() not in (
    '0', 'false', 'no', 'off')
# 资产目录：8 个 so（30MB）+ harness.dex，已被 .gitignore 排除，不入库。
SCAN_ENGINE_ASSETS = _env_dir('GUARD_SCAN_ENGINE_ASSETS',
                              str(AI_ROOT / 'assets' / 'runtime' / 'camscanner'))
# 指定设备（adb 传输名，如 192.168.1.64:33195）；留空就取 adb devices 的第一台。
SCAN_ENGINE_SERIAL = os.environ.get('GUARD_SCAN_ENGINE_SERIAL', '')

# ---- 隧道 ----
# 两台机器各跑各的 frpc：Mac 占 16178（守护），Windows 精简版占面板上的「子机」57313。
# 只有一个区别：Mac 那台有 WiFi 可直连，Windows 那台只能从公网进。
FRPC_NAME = 'frpc-windows.toml' if os.name == 'nt' else 'frpc-mac.toml'
FRPC_CONFIG = pathlib.Path(os.environ.get(
    'GUARD_FRPC_CONFIG', str(PROJECT_ROOT / 'config' / FRPC_NAME)))
# frpc 运行时配置必须落在 Documents 之外：launchd 环境里 frpc 自己打开 Documents 内的文件
# 会撞 TCC 同意墙（弹窗无法送达，open 永久挂起，2026-09-05 实测根因）。
# 源配置仍在项目 config/ 下，守护拉起隧道前渲染成本文件；frpc 只读这一份。
FRPC_RUNTIME_CONFIG = pathlib.Path(os.environ.get(
    'GUARD_FRPC_RUNTIME_CONFIG', str(STATE_DIR / 'frpc' / FRPC_NAME)))
FRPC_BIN = _runtime_bin('frpc', 'GUARD_FRPC_BIN', 'frpc/0.72.0/frpc', 'frpc/0.72.0/frpc.exe')
# frp 服务器公网地址的兜底值：运行时以 frpc 配置里的 serverAddr 为准（见 frp_server_host）。
# 面板换节点后 frpc 配置会被自动改写，跨站白名单、健康探测、发现接口都必须现读，
# 否则仍会盯着旧节点探测（2026-11-23 成都节点整机失联后暴露）。
FRP_SERVER_HOST = os.environ.get('GUARD_FRP_SERVER_HOST', '8.137.212.122')


def frp_server_host():
    """当前隧道服务器地址：运行时 frpc 配置里的 serverAddr，读不到才回落到 FRP_SERVER_HOST。"""
    try:
        text = FRPC_RUNTIME_CONFIG.read_text(encoding='utf-8')
    except OSError:
        text = ''
    m = re.search(r'^serverAddr\s*=\s*"([^"]+)"', text, re.M)
    return m.group(1) if m else FRP_SERVER_HOST


def daemon_remote_port():
    """管理面的公网端口：frpc 配置里拨 localPort=CONTROL_PORT 那条代理的 remotePort。

    Mac 16178、Windows 精简版 57313（面板「子机」）。写死一份会让另一台设备在
    discovery 里报到别人的入口上，App 切过去就串台。
    """
    for path in (FRPC_RUNTIME_CONFIG, FRPC_CONFIG):
        try:
            text = path.read_text(encoding='utf-8')
        except OSError:
            continue
        for block in re.split(r'(?=^\[\[proxies\]\])', text, flags=re.M):
            if re.search(rf'^localPort\s*=\s*{CONTROL_PORT}\b', block, re.M):
                m = re.search(r'^remotePort\s*=\s*(\d+)', block, re.M)
                if m:
                    return int(m.group(1))
    return None
# 隧道日志键：/api/v1/logs?port=10585 读 frpc 运行日志。10585 曾是已删除的 Harness 公网
# 代理的 remotePort，现在只是守护 App 沿用的日志槽位标识，本机与 frps 都不再监听它。
TUNNEL_LOG_PORT = int(os.environ.get('GUARD_TUNNEL_LOG_PORT', '10585'))
# frpc 运行日志文件（路径唯一真相）：必须落在 TCC 同意墙之外，所以不在 STATE_DIR 下。
TUNNEL_LOG_PATH = os.environ.get('GUARD_TUNNEL_LOG_PATH',
                                 str(pathlib.Path(tempfile.gettempdir()) / 'unified-tunnel.log'))

# ---- Bridge 聊天桥（CLI 无关命名：底层当前是 OpenCode，以后换别的 CLI 不改名字）----
# 架构：guard/opencode_bridge.py 常驻 HTTP 服务（BRIDGE_HOST:BRIDGE_PORT），
# 内部拉起并监督 `opencode serve`（只绑回环 BRIDGE_SERVE_PORT），对客户端透明代理。
# 配置真相源：~/AI/agents/opencode/opencode.json（~/.config/opencode 是它的软链）。
BRIDGE_BIN = _runtime_bin('opencode', 'GUARD_BRIDGE_BIN',
                          'opencode/2.3.2/bin/opencode', 'opencode/2.3.2/bin/opencode.exe')
BRIDGE_AGENT_DIR = pathlib.Path(os.environ.get(
    'GUARD_BRIDGE_AGENT_DIR', str(AI_ROOT / 'agents' / 'opencode')))
BRIDGE_SERVE_PORT = int(os.environ.get('GUARD_BRIDGE_SERVE_PORT', '4096'))

# ---- 受管服务 ----
# 联网搜索（open-websearch daemon）：多引擎免密钥搜索 + 正文抓取的常驻本地服务。
# 与 Bridge 同级进管理器槽位，但只绑 127.0.0.1——对外一律经管理面 /api/v1/websearch/*
# 转发（日志、白名单、Envelope 都在守护这一侧，与 finger/gaze 算法进程同一口径）。
# 上游零鉴权（README 明写"无需 API 密钥或身份验证"），因此绝不绑 0.0.0.0、不进隧道端口表。
WEBSEARCH_ROOT = _env_dir('GUARD_WEBSEARCH_ROOT', str(
    pathlib.Path(__file__).resolve().parent.parent / 'websearch'))
WEBSEARCH_NODE = os.environ.get('GUARD_WEBSEARCH_NODE', NODE_BIN)
WEBSEARCH_ENTRY = WEBSEARCH_ROOT / 'node_modules' / 'open-websearch' / 'build' / 'index.js'
WEBSEARCH_PORT = int(os.environ.get('GUARD_WEBSEARCH_PORT', '18893'))
# 引擎白名单：本机网络面实测——baidu 相关度最好、bing 可用（长中文 query 易跑题）、
# sogou 返 0 条、duckduckgo/brave 直连不通。放开无效引擎只会让 AI 选错引擎。
WEBSEARCH_DEFAULT_ENGINE = os.environ.get('GUARD_WEBSEARCH_DEFAULT_ENGINE', 'baidu')
WEBSEARCH_ALLOWED_ENGINES = os.environ.get('GUARD_WEBSEARCH_ALLOWED_ENGINES', 'baidu,bing')
# 工具面（/v1/*）与管理面是同一进程同一端口，不再单列成服务（2026-11-13 用户定）。
# tunnel/bridge/websearch 由本守护直接托管（spawn/stop/监督/日志）；
# opencode-serve 是外部进程，只认领与探活，不托管。
MANAGED_SERVICES = ('tunnel', 'bridge', 'websearch')
# 并跑演练 / 打包自检（2026-11-15 P6）：置 1 时只起 HTTP 面，不碰真在跑的子服务。
# 起因：打包验收在备用端口起了第二个守护，它按同一端口认领进程，把线上 tunnel
# 当成自家子进程收掉了。自检必须与线上互不干扰，所以给一条显式跳过通道。
SKIP_MANAGED_SERVICES = os.environ.get('GUARD_SKIP_MANAGED_SERVICES') == '1'
# 守护停机不回收的服务：设计为跨守护重启存活，守护只监督、不拥有其生命周期。
# bridge 在此列：守护重启不得打断进行中的对话轮次（2026-10-29「打开TRAE」会话中断事故教训）。
# websearch 同理：一次搜索可能在端上有排队，守护自身重启不该把在途请求砍掉。
DETACHED_SERVICES = ('bridge', 'websearch')
BUILTIN_SERVICES = ()
# 自愈策略（2026-11-13 用户定案）：托管服务异常断开（非人工停止、非守护停机）后，
# 第一次隔 SELF_HEAL_RETRY_SEC 秒拉起；仍失败就按 SELF_HEAL_BACKOFF_FACTOR 倍递增
# （5s → 15s → 45s → 135s → 300s），单次等待上限 SELF_HEAL_MAX_DELAY_SEC。
# 拉起来活不过 SELF_HEAL_STABLE_SEC 秒算这次重试失败（崩溃循环），继续下一档；
# 连续 SELF_HEAL_MAX_ATTEMPTS 次都拉不起才放弃，监督线程挂起不再重启，
# 避免无限重启刷爆日志和 CPU。放弃后恢复只靠显式动作：start/restart（走 spawn）
# 或把自动拉起总开关关掉再打开（set_auto_relaunch）。
SELF_HEAL_RETRY_SEC = 5
SELF_HEAL_BACKOFF_FACTOR = 3
SELF_HEAL_MAX_DELAY_SEC = 300
SELF_HEAL_MAX_ATTEMPTS = 5
SELF_HEAL_STABLE_SEC = 60
# 单个服务接口日志上限：超过就滚一份 .1 覆盖旧的，避免像 8888.log 那样长到 300MB
# 让日志页每次都要整份读（2026-11-13 用户报「点开守护没日志」的根因之一）。
API_LOG_MAX_BYTES = int(os.environ.get('GUARD_API_LOG_MAX_BYTES', str(32 * 1024 * 1024)))
# Bridge 桥 HTTP 口（guard/opencode_bridge.py 监听；bridge.py 按此地址找桥）。
BRIDGE_HOST = os.environ.get('GUARD_BRIDGE_HOST', '0.0.0.0')
BRIDGE_PORT = int(os.environ.get('GUARD_BRIDGE_PORT', '8897'))
COMMANDS = {
    'tunnel': [FRPC_BIN, '-c', str(FRPC_RUNTIME_CONFIG)],
    # Bridge 聊天桥：独立常驻 HTTP 服务，内部监督 opencode serve（守护重启不连坐）。
    'bridge': [PYTHON_BIN, '-m', 'guard.opencode_bridge'],
    # 联网搜索：固定版本的上游 daemon（open-websearch），只绑 127.0.0.1，
    # 对外由守护管理面 /api/v1/websearch/* 转发（引擎与端口在 proc.spawn 注入环境变量）。
    'websearch': [WEBSEARCH_NODE, str(WEBSEARCH_ENTRY), 'serve', '--port', str(WEBSEARCH_PORT)],
}
# 这些是管理器的稳定服务槽位：即使进程停止或尚未监听，也必须返回。
FIXED_SERVICES = {
    # 隧道的槽位端口是 frpc 日志键（TUNNEL_LOG_PORT），不是真实监听端口：
    # frpc 的 remotePort 只存在于远端 frps，本机不监听；健康以 frpc 进程存活为准（listener_only）。
    'tunnel': {'name': '隧道', 'port': TUNNEL_LOG_PORT, 'process': 'frpc', 'health_path': '/',
               'health_url': f'http://{FRP_SERVER_HOST}:{TUNNEL_LOG_PORT}/', 'listener_only': True},
    'bridge': {'name': 'Bridge 聊天桥', 'port': BRIDGE_PORT, 'process': 'python3', 'health_path': '/health'},
    'websearch': {'name': '联网搜索', 'port': WEBSEARCH_PORT, 'process': 'node', 'health_path': '/health'},
    # 无线设备保活不再是服务（2026-11-19 用户定）：它本质是排班里的一个运维脚本，
    # 没有监听端口也没有独立进程，展示与启停统一归定时任务页（schedule 任务 android_keepalive）。
    # OpenCode 引擎：桥的上游本体，独立进程、不属于守护托管（external=True，不 spawn、不 stop），
    # 守护只按 4096 端口认领并探活，死了在列表里就能看见（2026-11-13 用户定：该监控的都要监控上）。
    'opencode-serve': {'name': 'OpenCode 引擎', 'port': BRIDGE_SERVE_PORT, 'process': 'opencode',
                       'health_path': '/', 'external': True},
    # MCP 中枢（AI 的唯一入口）：stdio 型服务、没有监听端口，按命令行匹配判存活。
    # 2026-11-15（P3.5）：桥从 Node（mcp-hub/server.mjs）改为 Python（guard/mcp_hub.py）。
    'mcp-hub': {'name': 'MCP 中枢', 'port': 0, 'process': 'python3', 'health_path': '/',
                'process_only': True, 'cmd_match': 'scripts/mcp_hub.py'},
}
# 管理界面/客户端可能用运行时别名请求控制，统一映射到真实服务 id。
CONTROL_IDS = {
    'tunnel': 'tunnel',
    'bridge': 'bridge', f'python3-{BRIDGE_PORT}': 'bridge',
    'opencode-serve': 'opencode-serve', f'opencode-{BRIDGE_SERVE_PORT}': 'opencode-serve',
    'mcp-hub': 'mcp-hub', 'mcp': 'mcp-hub',
    'websearch': 'websearch', f'node-{WEBSEARCH_PORT}': 'websearch',
}

# ---- 运行时文件（GUARD_STATE_DIR 下） ----
# 并跑演练（临时端口起新实例）时用 GUARD_INSTANCE_LOCK 覆盖锁路径，避免与真守护互斥。
INSTANCE_LOCK_PATH = pathlib.Path(os.environ.get(
    'GUARD_INSTANCE_LOCK', str(STATE_DIR / 'guard.lock')))
# 设备允许清单路径的唯一真相是 DEVICE_ALLOWLIST（支持 GUARD_DEVICE_ALLOWLIST 覆盖）；
# 这里曾有第二份写死副本，谁接上谁绕过演练开关（2026-09-14 审计后删除）。
# 无线调试端口记忆：每台设备最近一次成功 adb connect 的 endpoint（键 = mDNS 实例名）。
# Mac 的 Bonjour 缓存可能长期挂着死记录（设备换端口后广播不到 Mac），mDNS 被拒时先试这里。
# 测试用 GUARD_ANDROID_ENDPOINTS_PATH 指到临时文件，产物不污染线上状态。
ANDROID_ENDPOINTS_PATH = _env_dir('GUARD_ANDROID_ENDPOINTS_PATH', str(STATE_DIR / 'android-endpoints.json'))
# 无线保活目标：平板（c43806ba，固定 IP）+ 手机（7PZHLB6DQKXWYDJN），不足两台都要补。
ANDROID_KEEPALIVE_DEVICES = (
    ('平板', 'c43806ba', '192.168.1.64'),
    ('手机', '7PZHLB6DQKXWYDJN', '192.168.1.60'),
)
# 正常几小时不用不至断（实测约半天不动仍在线）；2026-11-10 用户定改为每 1.5 小时巡检一次。
ANDROID_KEEPALIVE_INTERVAL = 5400
# 自动拉起总开关持久化（守护 App 首页保活开关）：测试用 GUARD_AUTO_RELAUNCH_PATH 覆写。
AUTO_RELAUNCH_PATH = _env_dir('GUARD_AUTO_RELAUNCH_PATH', str(STATE_DIR / 'auto-relaunch.json'))
# 模型库（守护侧模型清单的唯一真相源，额度页数据源）：SQLite 单表，测试用 GUARD_MODELS_DB_PATH 覆写。
MODELS_DB_PATH = _env_dir('GUARD_MODELS_DB_PATH', str(STATE_DIR / 'models.db'))
# 已知设备身份（守护 App 首页设备卡数据源）：
# - DEVICE_ALIASES（上节）值 = adb 物理序列号；
# - DEVICE_MODELS / DEVICE_TOKENS：营销型号与 X-Device-ID 身份令牌。注意 Android 8+ 每个
#   应用签名各自有独立 ANDROID_ID，`adb shell settings get secure android_id` 读到的是
#   shell 值（38bbbe16b994c569 / b03a66d85b6472f0），与 App 实际发送的令牌不同——真相以
#   /status 回显 androidId 的审计行为准（8888.log，via=lan/tunnel 行）：
#   守护 App 实测 手机=7a5162abc530f941、平板=6b8f0f5ac0c7c504（均在允许清单内）。
# 桌面端（Mac/Windows 的 Tauri 客户端）固定 d35c70a1b2e4f689；Windows 子机固定
# f1020b1190a44f07。两者都要在这里登记——state/device-allowlist 每次启动按本表重建，
# 只往文件里 append 会被覆盖。
DEVICE_MODELS = {'tablet': 'Xiaomi Pad 7', 'phone': 'Redmi K80 Ultra'}
DEVICE_TOKENS = {
    'tablet': '6b8f0f5ac0c7c504',
    'phone': '7a5162abc530f941',
    'desktop': 'd35c70a1b2e4f689',
    'windows': 'f1020b1190a44f07',
}

# ---- 工具面配置存档（模型提供商/模型 API Key + 隧道重要信息）----
# 唯一路径定义在文首「配置库（vault）只读回落」一节（VAULT_FILE）；此处曾重复定义一份。

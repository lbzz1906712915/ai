"""HTTP 控制面：路由、单服务启停与 /help 接口说明。

这是守护程序对外的**唯一沟通入口**：所有外部操作（查询/启停/日志/签到）都走这里，
包内实现不向外部暴露任何直接调用。
接口清单以 GET /help 为准（与 Practice 的 /help 同风格），路由见 control_help()。
"""
import http.server
import json
import mimetypes
import pathlib
import re
import threading
import time
import urllib.parse

from . import (api_usage, bai_quota, config, documents, files, frp88, h5_assets, health, log,
               model_catalog, proc, repair, runtime, schedule, snapshot, stock_quote,
               tool_manifest, tunnel, util)


# ---- 浏览器跨站防线（管理面与工具面共用，2026-09-14 审计） ----
# 回环免鉴权是有意设计（原生 App/curl 都没有 Origin 头），但通配 CORS 会让用户浏览器里
# 打开的任意网页跨站读写 8888。凡带 Origin 的请求，必须属于本机自有来源：
# 回环、局域网地址、frp 隧道公网地址。
_OWN_ORIGIN_RE = re.compile(
    r'^https?://(?:127\.0\.0\.1|localhost|\[::1\]|192\.168\.[0-9]{1,3}\.[0-9]{1,3}|'
    + re.escape(config.FRP_SERVER_HOST) + r')(?::[0-9]{1,5})?$')

# 单个定时任务的执行情况：GET /api/v1/schedule/tasks/{id}。只匹配到尾段为止，
# 带 enabled/time/run/remove/restore 后缀的写路由由 do_POST 自己 fullmatch，不共用自己的清单。
_sched_detail_re = re.compile(r'^/api/v1/schedule/tasks/([^/]+)$')


# ---- bridge/prompt 的 requestId 幂等闸 ----
# 2026-11-06 实证（api-logs/8888.log + serve 双会话 ses_e507d58…）：App 端测量到首次
# 失败后，同一 requestId 4edab41d-… 在 56ms 内两 POST，守护两次都当新消息处理，
# 同一句话开出两个会话。App 已带幂等键，守护此前没用它——这里按 requestId 去重：
# 同键重发不再碰 serve，直接回放第一次的响应；首次失败则把坑位退掉让重试真发。
_PROMPT_IDEM: dict = {}          # requestId → _PromptIdemEntry
_PROMPT_IDEM_LOCK = threading.Lock()
_PROMPT_IDEM_TTL = 600.0         # 秒：同 requestId 10 分钟内重发都算重复
_PROMPT_IDEM_WAIT = 30.0         # 秒：并发同键最多等首次落账这么久，超时放行（尾部竞态兜底）


class _LimitedBody:
    """只允许读 Content-Length 字节的请求体视图：不会把长连接里后续请求的字节读进来。

    files.store_upload 用 shutil.copyfileobj 一路读到 EOF——裸的 rfile 在 keep-alive
    连接上永远等不到 EOF，会把挂在同一连接上的下一个请求当正文吞掉，这里在边界上锁死。
    """

    def __init__(self, raw, remaining):
        self._raw = raw
        self._left = remaining

    def read(self, size=-1):
        if self._left <= 0:
            return b''
        want = self._left if size is None or size < 0 else min(size, self._left)
        chunk = self._raw.read(want)
        self._left -= len(chunk)
        return chunk


class _PromptIdemEntry:
    __slots__ = ('t', 'done', 'payload', 'failed')

    def __init__(self):
        self.t = time.monotonic()
        self.done = threading.Event()
        self.payload = None
        self.failed = False


def _prompt_idem_enter(key):
    """幂等闸登记。返回 (回放payload | None, entry)：
    (payload, entry) → 命中重复，调用方直接 send_json 回放，不碰 serve；
    (None, entry) → 放行真发，完成时必须 _prompt_idem_settle（成功）或 _prompt_idem_fail（失败）。
    首次还在跑时同键再来：等落账（≤ _PROMPT_IDEM_WAIT）后回放；超时放行按兜底处理。
    首次失败后同键再来：坑位已退，重新登记真发（失败允许重试）。"""
    while True:
        now = time.monotonic()
        with _PROMPT_IDEM_LOCK:
            for k in [k for k, e in _PROMPT_IDEM.items() if now - e.t > _PROMPT_IDEM_TTL]:
                del _PROMPT_IDEM[k]
            e = _PROMPT_IDEM.get(key)
            if e is None:
                e = _PromptIdemEntry()
                _PROMPT_IDEM[key] = e
                return None, e
        if e.done.wait(_PROMPT_IDEM_WAIT):
            if e.failed:
                continue      # 坑位已退，登记自己的重发
            return e.payload, e
        return None, e        # 超时兜底：放行（极端竞态，罕见）


def _prompt_idem_settle(key, entry, payload):
    with _PROMPT_IDEM_LOCK:
        entry.payload = payload
    entry.done.set()


def _prompt_idem_fail(key, entry):
    """首次真发失败：退掉坑位，让同 requestId 的重试真正重发。"""
    entry.failed = True
    with _PROMPT_IDEM_LOCK:
        if _PROMPT_IDEM.get(key) is entry:
            del _PROMPT_IDEM[key]
    entry.done.set()


def request_origin(headers):
    """None=非浏览器请求（无 Origin，放行）；''=外部站点（拒绝）；其余=自有来源（回显放行）。"""
    origin = (headers.get('Origin') or '').strip()
    if not origin:
        return None
    return origin if _OWN_ORIGIN_RE.match(origin) else ''

# 健康检查轮询是高频噪音：日志页读取时统一过滤（原始日志文件不动）。
HEALTH_LINE_RE = re.compile(r'\bGET\s+\S*health', re.IGNORECASE)

# SSE 日志流节奏：新行检测间隔与心跳周期。心跳让客户端及时感知断流并穿透空闲超时。
LOG_STREAM_TICK = 0.8
LOG_STREAM_HEARTBEAT = 15


def _log_source_path(port):
    """流式 tail 的日志文件路径；与 /api/v1/logs 同一数据源。"""
    if port == config.TUNNEL_LOG_PORT:
        # frpc 运行日志必须落在 TCC 同意墙之外（见 tunnel.py 说明），在 /private/tmp。
        return pathlib.Path('/private/tmp/unified-tunnel.log')
    return config.API_LOGS / f'{port}.log'


# 日志页只读尾部窗口：8888.log 曾长到 300MB，整份 read_text 要 2 秒且吃满内存，
# App 端等不到回包就当成「没日志」。4MB ≈ 一千多条接口记录，翻页够用。
LOG_TAIL_BYTES = 4 * 1024 * 1024


def log_port_ok(port):
    """日志接口认的端口：服务清单内的端口 + 守护自己的控制端口。

    守护行（8888）不在 FIXED_SERVICES 里——它只是控制面端口，所以旧白名单
    一律拒绝，日志页永远空白（2026-11-13 用户报「点开守护没日志」）。
    """
    if not port:
        return False
    try:
        value = int(port)
    except (TypeError, ValueError):
        return False
    if value == config.CONTROL_PORT:
        return True
    return value in {meta['port'] for meta in config.FIXED_SERVICES.values()}


def _log_entries(port):
    """日志行 + 每行的字节偏移；隧道读 frpc 自己的文件，其余读接口日志尾部窗口。"""
    if port == config.TUNNEL_LOG_PORT:
        return [(None, line) for line in tunnel.tunnel_runtime_lines()]
    return util.read_log_entries(_log_source_path(port), LOG_TAIL_BYTES)


def chunk_entries(raw, base):
    """把一段以换行结尾的字节切成 [(字节偏移, 行文本)]（实时流增量用）。"""
    entries = []
    pos = base
    for line in raw.split(b'\n')[:-1]:
        entries.append((pos, line.decode('utf-8', 'replace')))
        pos += len(line) + 1
    return entries


def service_log_pairs(entries):
    """把日志条目解析成 (展示行, 详情摘要) 列表；与 /api/v1/logs 同源同过滤。

    entries 是 [(字节偏移, 行)] 或裸行字符串。摘要只带方法/路径/状态/时间 + 定位串 n
    （文件字节偏移；行号会随追加漂移，偏移不会）；完整请求输入/输出不进列表报文，
    点开某一行时由 /api/v1/logs/detail?port&n 单独取。
    """
    pairs = []
    for index, item in enumerate(entries):
        if isinstance(item, tuple):
            locate, ln = item
        else:
            locate, ln = index, item
        rec = util.parse_api_record(ln)
        if rec:
            dis = rec.get('d') or f"{rec.get('t', '')} :{rec.get('port')} {rec.get('m')} {rec.get('p')}"
            if HEALTH_LINE_RE.search(dis):
                continue
            pairs.append((dis, {'m': rec.get('m'), 'path': rec.get('p'),
                               'status': rec.get('status'), 't': rec.get('t'), 'n': locate,
                               'via': rec.get('via')}))
        else:
            if HEALTH_LINE_RE.search(ln):
                continue
            pairs.append((ln, None))
    return pairs


def control_help():
    services = []
    for sid, meta in config.FIXED_SERVICES.items():
        aliases = sorted(k for k, v in config.CONTROL_IDS.items() if v == sid)
        if not aliases and sid == 'practice-front': aliases = ['practice-front']
        entry = {'id': sid, 'name': meta['name'], 'port': meta['port'], 'control_ids': aliases}
        if meta.get('schedule_task'):
            # 常驻能力型服务没有 start/stop 路由：启停落在排班开关上（/api/v1/schedule/tasks/{id}/enabled）
            entry['schedule_task'] = meta['schedule_task']
        services.append(entry)
    return {
        'ok': True,
        'service': config.GATEWAY_NAME,
        'name': 'Guard 管理面（supervisor）',
        'version': config.GATEWAY_VERSION,
        'base_url': f'http://127.0.0.1:{config.CONTROL_PORT}',
        'auth': (f'本机（回环）免校验；局域网与公网来源必须携带清单内 X-Android-ID（或 android_id 参数），'
                 f'清单 {config.DEVICE_ALLOWLIST} 与文件管理、Practice 共用；公网入口由 frpc 拨局域网 IP 转入，天然按非本机校验'),
        'faces': [
            {'id': 'management', 'port': config.CONTROL_PORT, 'bind': config.CONTROL_HOST,
             'purpose': '本面：局域网管理控制（状态/启停/日志/隧道），非回环来源需 X-Android-ID 白名单'},
            {'id': 'tools', 'port': config.CONTROL_PORT, 'bind': config.CONTROL_HOST,
             'routes': '/v1/*',
             'purpose': '工具路由与管理路由同监听，但仅本机回环来源可调（403 LOOPBACK_ONLY）；自述见 GET /help 的 tools 键'},
        ],
        'conventions': {
            '写操作': 'POST /api/v1/services/{id}/{operation} 只影响指定服务（自动拉起总开关开启时 stop 被 409 拒绝，先关开关才能手动停；start/restart 同时撤销该服务的自愈放弃标记）；POST /api/restart 只重启守护托管的业务服务',
            '重启': f'守护程序代码更新后只能由 launchd 重启（launchctl kickstart -k gui/$(id -u)/com.guard.daemon）；不得用 POST /api/restart 代替。工具面内嵌于守护进程同一监听（/v1/* 路由），随守护一起重启',
            '日志': '/api/v1/logs 的 port 为 10585 时读隧道 frpc 运行日志，其余读控制操作日志；健康检查轮询行不回显',
            '文档': '接口清单见本表 routes；AI 工具接口清单见本表 tools 键；工具面契约见 toolplane/openapi.yaml',
            '边界': f'守护程序内部实现（guard/ 包）不对外暴露，外部唯一入口为本监听面（{config.CONTROL_PORT}）；AI 工具路由（/v1/*）仅本机回环来源可调',
            '文件': f'文件浏览（列目录/读文本）必须携带 X-Android-ID 且该标识在允许清单 {config.DEVICE_ALLOWLIST} 内；改名与删除仅通过受保护的 POST 接口，删除只移入废纸篓',
        },
        'routes': [
            {'method': 'GET', 'path': '/help', 'aliases': ['/api/v1/help'], 'purpose': '接口自述：本表 + 调用约定（调用前先查这里）'},
            {'method': 'GET', 'path': '/status', 'aliases': ['/', '/api/status'], 'purpose': '全部服务状态快照：pid、端口、健康状态（含常驻能力型服务「无线设备保活」：taskId 指向排班开关、detail 报巡检节奏与最后一轮结果）；services[] 每条带 selfHeal（自愈口径与结果：retrySec/backoffFactor/maxDelaySec/maxAttempts/stableSec 是策略值，attempt 是当前已连续重试次数，giveUp=true 表示按 5s→15s→45s… 递进重试 maxAttempts 次仍拉不起、已放弃自动拉起，reason 与 at 说明是哪次失败，恢复要显式 start/restart 或重开自动拉起）；devices[] 返回型号/身份令牌/serial/busy/debuggable/self，并实时标明 discovered、connection、statusText、hint，区分无线调试、USB 与未发现原因；顶层 debugTarget 是「设备侧调试该用哪台」的唯一判定（设备卡开关打开且可发现的唯一设备才 usable=true，多台或没有时 usable=false 并给 reason，不猜）（注意：/health 现为工具面心跳，快照用本接口）'},
            {'method': 'GET', 'path': '/api/v1/discovery', 'aliases': ['/.well-known/guard.json', '/.well-known/dsh.json'], 'params': {'service': 'gateway|practice，默认 gateway'}, 'purpose': '服务发现：返回该服务的局域网/公网路由与健康状态（gateway 指守护网关自身；旧别名 harness 与旧路径 dsh.json 仍兼容；practice 为业务服务）'},
            {'method': 'GET', 'path': '/h5/{plugin}/{file}', 'params': {'plugin': 'h5/ 目录下的插件文件夹名（tts/stocks/finger，见 GET /api/v1/tools 的 h5 字段）', 'file': '插件目录内的相对路径（一般 index.html，也可 js/css/图片）'}, 'purpose': 'H5 扩展插件静态托管：返回插件目录内的页面/脚本/样式（壳内无数据，数据接口照旧走设备白名单；目录穿越拒绝）。App 用通用 WebView 容器打开 /h5/<插件>/index.html，页面 JS 直调本清单里的现有接口'},
            {'method': 'GET', 'path': '/dl/{file}', 'params': {'file': 'dl/ 目录下的文件名（<project>-latest.apk 或 versions.json）'}, 'purpose': '安装包公开下载：返回 dl/ 目录内的构建产物，按附件下发（手机点链接直接下载）。免设备鉴权——目录里只有安装包与版本清单，没有业务数据；构建成功后同批覆盖 `<project>-latest.apk` 并刷新 versions.json，链接保持不变。App「检查更新」读 versions.json 比 versionCode，发现新版就用系统浏览器打开对应 apk 链接。目录穿越拒绝'},
            {'method': 'GET', 'path': '/api/v1/documents', 'purpose': '「文档」页的文件板块清单：读取 AI 资产目录 Document/ 下的 *.md（`_` 开头的是草稿，不列出），回 sections[]（id、标题取首个 # 标题、bytes、updatedAt）。加板块只需丢一个 md 文件，不改 App、不重装'},
            {'method': 'GET', 'path': '/api/v1/documents/{id}', 'params': {'id': '板块 id（文件名去 .md，见清单；不接受路径）'}, 'purpose': '读一个文档板块的 Markdown 原文（title/markdown/bytes），由 App 自行渲染；单份上限 512 KB，越界 400、不存在 404'},
            {'method': 'GET', 'path': '/api/v1/api-docs/md', 'params': {'module': '模块名（可选，给了就返回整篇模块正文）', 'method': '大写方法名，与 path 同时给才按单条查', 'path': '接口路径模板（可选）'}, 'purpose': '接口文档的静态 Markdown 正文：守护把每条接口按 调用地址/入参格式/出参格式/调用示例/接口基本说明 渲染进 Document/api-docs/<模块>.md，App 只渲染；不带参数回模块清单，带 module 回整篇，带 method+path 回单条。改内容改规格或直接改 md，不用重装 App；调用热度与累计次数不写进文件，另取 /api/v1/api-docs 拼数据块'},
            {'method': 'GET', 'path': '/api/v1/overview', 'purpose': '首页收起态摘要（守护 App 首页下拉框都收起时用的轻量接口）：只回服务总数/运行数与设备在线数/离线 key，外加 autoRelaunch；不跑健康探测、不读 Mac 进程清单、不下发设备详情，比 /status 轻一个量级。展开设备或服务卡时 App 再拉 /status'},
            {'method': 'GET', 'path': '/api/v1/logs', 'aliases': ['/logs'], 'params': {'port': '必填；10585 读隧道 frpc 日志，8888 读守护自身接口日志，其余读对应服务接口日志', 'limit': '1-100，默认 20', 'before': '游标：从第 N 行往前取'}, 'purpose': '分页读取服务日志（健康检查轮询行已过滤；只读文件尾部约 4MB 窗口，大文件不整份读）；返回 lines 展示行 + details 摘要（方法/路径/状态/定位串 n，非接口行的 details 为 null；完整输入/输出不进列表报文）'},
            {'method': 'GET', 'path': '/api/v1/logs/detail', 'params': {'port': '必填，服务清单内的端口或 8888', 'n': '必填，/api/v1/logs 返回的定位串（该行在日志文件中的字节偏移）'}, 'purpose': '按需取单条接口日志的完整请求输入/输出；只有详情面板展开时才调用'},
            {'method': 'GET', 'path': '/api/v1/logs/stream', 'params': {'port': '必填；同 /api/v1/logs 的 port', 'tail': '0-100，先补发的最新行数，默认 20'}, 'purpose': 'SSE 实时日志流（text/event-stream）：连接后先补发 tail 行，之后新行亚秒级推送（data 行 JSON：line/detail）；每 15 秒一行 : ping 心跳；健康检查轮询行已过滤'},
            {'method': 'GET', 'path': '/api/v1/tunnel/quota', 'purpose': '88FRP 隧道流量额度查询'},
            {'method': 'GET', 'path': '/api/v1/providers/credentials', 'params': {}, 'purpose': '额度页密钥仓库：一次下发 DeepSeek / b.ai / OpenCode Go / Command Code 的 API Key 与基址（TokenHub 2026-11-14 按用户要求整组删除，不再下发），外加换算口径（b.ai 1 USD = 1,500,000 Credits、按本次实付 ¥75.10 / $10 = 7.51 折人民币）。App 首次进额度页取一次存内存，各家余额由手机直连供应商读取——守护不再代跑额度，也没有缓存和定时预取；守护不再代跑签到。OpenCode Go 没有余额概念（订阅制），App 拿这份 key 直连 GET https://opencode.ai/inference/go/v1/usage 读 rolling/weekly/monthly 三个周期的已用百分比与重置时间，额度页那张卡显示周额度与月额度。Command Code 是 GOAT 订阅，App 直连 GET https://api.commandcode.ai/alpha/billing/credits（命令行 /usage 同一条）读 5 小时 / 每周两个窗口的 used·cap·resetAt 与剩余月度 credits，再用 GET /alpha/usage/summary 的已用月度 credits 凑出月度百分比；卡面三段都是已用百分比加重置时刻。直连不到的家（b.ai）另带 proxy{host,port,open,via}=这台 Mac 上的借道出口：优先是守护常驻的定向转发口（quota_relay，只放行 api.b.ai:443、限流限时长，不是通用代理），探不到才退回 Clash 的局域网端口；open=false 说明两条路都没通，App 那一行显示「未代理」而不是「不可用」。回包与全管理面同闸门：回环免校验，局域网与公网必须带允许清单内 X-Android-ID'},
                {'method': 'GET', 'path': '/api/v1/h5/tools', 'params': {}, 'purpose': '扩展工具资源清点：items[] 每个 H5 插件一条（plugin/id/name/description/icon、files 文件数、bytes 插件本体字节、shared 依赖的共享算法库目录名、sharedBytes 与 totalBytes 含共享的合计、version 插件本体内容指纹）；shared[] 是 h5 根下以 _ 开头的共享库（_ort/_mp 这类，带 files/bytes/usedBy 被哪些插件用），多插件共用的库只算一份、不按插件复制。手机壳「扩展工具」列表页唯一数据源，插件名单跟着 /api/v1/tools 的 h5 字段走，新增插件不改本接口'},
            {'method': 'GET', 'path': '/api/v1/h5/pull', 'params': {'plugin': '插件目录名（见 /api/v1/h5/tools 的 items[].plugin）'}, 'purpose': '把一个扩展工具打离线包：内存里现打 zip 直接回（服务器侧不落中间文件），条目路径与 /h5/ 的 URL 路径一致（finger/index.html、_mp/wasm/…），手机端按路径原样落盘即可离线加载；包体含插件本体 + 它用到的共享算法库，响应头 X-Bundle-Files 报文件数，.DS_Store 一类噪声不入包；plugin 不在位回 404 plugin-not-found'},
                {'method': 'GET', 'path': '/api/v1/browser/bookmarks', 'params': {}, 'purpose': '内置浏览器书签清单（App 浏览器首页唯一数据源）：items[] 按 order/createdAt 排好，每条 id/url/title/order/createdAt/updatedAt；多设备共用同一份（落 state/browser-bookmarks.json，0600）'},
            {'method': 'POST', 'path': '/api/v1/browser/bookmarks/save', 'params': {'body': '{"url":"https://…","title":"可选","id":"可选，带 id 即改这条"}'}, 'purpose': '新增或修改一条书签；只收 http/https，title 缺省取域名；同名不合并，按 id 区分'},
            {'method': 'POST', 'path': '/api/v1/browser/bookmarks/delete', 'params': {'body': '{"id":"书签 id"}'}, 'purpose': '删一条书签；条目已被别的设备删掉时回 404 bookmark-not-found'},
            {'method': 'GET', 'path': '/api/v1/browser/cookies', 'params': {'host': '站点域名（不带 www.）'}, 'purpose': '取某站点的登录态（CookieManager 口径的 cookie 头），供另一台设备打开同一站点时自动补上；没有记录回空串。与密钥面同闸门：仅回环与局域网，隧道来源 403'},
            {'method': 'GET', 'path': '/api/v1/browser/storage', 'params': {'origin': '站点源，形如 https://mail.google.com'}, 'purpose': '取某源 localStorage 快照（JSON 字符串），供另一台设备打开同一站点时注入；没有记录回空串。WebView 不暴露 localStorage 接口，只能靠页面上下文 dump/注入；IndexedDB 与 CacheStorage 没有原生接口，不在同步范围。仅回环与局域网'},
            {'method': 'POST', 'path': '/api/v1/browser/storage', 'params': {'body': '{"origin":"https://example.com","data":"{\"k\":\"v\"}"}'}, 'purpose': '写入/覆盖某源的 localStorage 快照；空串或 {} 表示清除；单源上限 512 KB，超过 2000 个源按最久未更新淘汰；仅回环与局域网'},
            {'method': 'POST', 'path': '/api/v1/browser/cookies', 'params': {'body': '{"host":"example.com","cookie":"a=1; b=2"}'}, 'purpose': '写入/覆盖某站点的登录态（一台设备登录完就推上来，另一台读走）；空 cookie 表示清除该记录；单站点上限 64 KB，超出按最久未更新淘汰；仅回环与局域网'},
            {'method': 'POST', 'path': '/api/v1/browser/download', 'params': {'body': '{"url":"https://…"}'}, 'purpose': '手机点下载时由守护代抓：落 ~/AI/.tmp/（每日清扫、隔夜即删，回包 expiresDays 说明保留天数），重名加时分秒后缀；只放行 http/https 的 80/443，域名解析后必须是公网地址、重定向逐跳复检，限 128 MB / 60 s——这条防的是网页借守护访问本机管理面（SSRF）'},
            {'method': 'GET', 'path': '/api/v1/vault/items', 'params': {}, 'purpose': '密钥库平铺清单（不含值）：每条只回 id/name/kind/host/note/updatedAt，secret 与 account 一律不下发；仅回环与局域网可用，隧道来源 403（隧道是明文链路，密钥不走）'},
            {'method': 'POST', 'path': '/api/v1/vault/token', 'params': {'body': '{}'}, 'purpose': '签发密钥页一次性会话令牌（10 分钟、绑 X-Android-ID 设备、最多 20 个）；取值/存值/删除/导入都必须带它，令牌不进 URL 只进请求体；仅回环与局域网可用'},
            {'method': 'POST', 'path': '/api/v1/vault/item', 'params': {'body': '{"id":"条目 id","token":"会话令牌","device":"X-Android-ID 原值"}'}, 'purpose': '按 id 取一条密钥的完整值（含 account/secret），一次一条；缺令牌/过期/设备不符分别回 401/401/403；仅回环与局域网可用'},
            {'method': 'POST', 'path': '/api/v1/vault/item/save', 'params': {'body': '{"token":"…","id":"可选，带 id 即改","name":"必填","kind":"标签如 ssh/github/网站","host":"可选，网站域名","account":"可选","secret":"值（可放多行私钥，上限 1 MB）","note":"可选"}'}, 'purpose': '新增或修改一条平铺密钥；条目无层级，kind 只是标签；仅回环与局域网可用'},
            {'method': 'POST', 'path': '/api/v1/vault/item/delete', 'params': {'body': '{"id":"条目 id","token":"…"}'}, 'purpose': '删一条密钥条目；仅回环与局域网可用'},
            {'method': 'POST', 'path': '/api/v1/vault/import', 'params': {'body': '{"token":"…"}'}, 'purpose': '把历史分类密钥一次性摊成平铺条目（幂等，同名同 kind 跳过）：ssh/github/android 这类手工密钥搬进 items[]；llm/frp/practice 是程序读的结构化配置，一律跳过不平铺'},
            {'method': 'GET', 'path': '/api/v1/stocks/quotes', 'params': {'refresh': '1=跳过 5 秒缓存实拿最新价，缺省走缓存'}, 'purpose': '自选个股实时快照：清单里 group=stocks 的条目（symbol 字段给 6 位代码）逐条返回 id/name/symbol/price 现价/preClose 昨收/change 涨跌额/pct 涨跌幅%/time 行情时点/channel 渠道。走腾讯批量接口一条请求拿全部（实测 0.15 秒），东财单只兜底；服务端带 5 秒缓存防连点打爆上游，refresh=1 绕开缓存但仍回写。2026-11-13 起 App 无股票入口，接口保留给 AI/脚本取价；涨跌幅口径与 /v1/market?kind=quote 一致'},
            {'method': 'GET', 'path': '/api/v1/models', 'purpose': '读取守护侧模型清单：OpenCode Go 厂商分组走上游实时目录（清单里每个模型带 pricing：上游 cost 原样透出的每百万 token 输入/输出价与缓存价，带时段倍率的另标 hasTimeMultipliers；上游没给价的就不带该字段，端上不猜价），分组的可见名单写死在 config.OPENGO_VISIBLE_VENDORS（2026-11-06 用户定案：网页版开关本地读不到，起初只留国产三家 alibaba/zhipuai/deepseek；2026-11-14 用户要求隐藏智谱与千问，现只剩 deepseek 一家，要放行往名单加回对应 vendor key 即可；2026-11-10 曾加 tencent 混元、同日按用户要求撤回——hy4 单价是 flash 档的六倍、hy3 长程编码又不如在用的）；后面的模型库分组（只剩 bai；元衡、DeepSeek 官方、TokenHub 三组均按用户要求整组删除）真相源是 ~/.guard/models.db，enabled 表示该模型可选。App 的「模型」页与首页模型长条都读这一份；原路径 /api/v1/harness/models，2026-10-29 去掉 Harness 字样（App 已同步改名）'},
            {'method': 'POST', 'path': '/api/v1/models/toggle', 'params': {'body': '{"provider":"bai","model":"qwen3.8-flash","enabled":false}'}, 'purpose': '开关一个模型（只改守护库）；每组最后一个启用模型不能关，库里没有的模型要先 upsert 加进来'},
            {'method': 'POST', 'path': '/api/v1/models/upsert', 'params': {'body': '{"provider":"bai","model":"deepseek-v4.1-flash","name":"DeepSeek-Flash","contextWindow":128000,"maxTokens":131072}'}, 'purpose': '新增或改写一个模型（name/contextWindow/maxTokens/enabled 可选，未给的字段保留库中原值）；只写守护库，参数一律以厂商实时口径为准，不填不猜'},
            {'method': 'POST', 'path': '/api/v1/models/remove', 'params': {'body': '{"provider":"bai","model":"deepseek-v4-flash"}'}, 'purpose': '从守护侧模型库删除一个模型；每组最后一个启用模型不能删（要删先关掉再删）'},
            {'method': 'GET', 'path': '/api/v1/tunnel/overview', 'purpose': '88FRP 通道列表+运行状态+官方按天流量（今天/7天/30天）'},
            {'method': 'GET', 'path': '/api/v1/mac/processes', 'purpose': 'Mac 快照：processes=高占用进程（PID、CPU、内存、使用率），apps=运行程序清单（含后台挂起程序，程序粒度）'},
            {'method': 'POST', 'path': '/api/v1/mac/processes/close', 'params': {'body': '{"pid": 123}'}, 'purpose': '关闭当前用户拥有的 Mac 进程（需二次确认，禁止系统和守护进程）'},
            {'method': 'GET', 'path': '/api/v1/files', 'params': {'path': '目录绝对路径，留空=AI 目录（快捷入口见 roots：AI/下载/文稿/桌面）；支持 ~ 开头', 'hidden': '1=连隐藏项一起列', 'limit': '1-600，默认 600'}, 'purpose': '浏览本机文件：列出一个目录（只读，需 X-Android-ID）'},
            {'method': 'GET', 'path': '/api/v1/files/content', 'params': {'path': '文件绝对路径', 'limit': '1-400000 字节，默认 400000'}, 'purpose': '读取文本或网页文件内容（kind 标 text/html）；非文本只回类型（需 X-Android-ID）'},
            {'method': 'GET', 'path': '/api/v1/files/raw', 'params': {'path': '文件绝对路径'}, 'purpose': '流式回传文件原始字节（供 App 下载后走系统分享或点开 .apk 调起系统安装器，二进制不限文本；需 X-Android-ID）'},
            {'method': 'GET', 'path': '/api/v1/files/zip-list', 'params': {'path': 'zip 文件绝对路径'}, 'purpose': '预览 zip 内部：列出条目（名字/大小/目录标记），最多 2000 条，不落盘不解压（需 X-Android-ID）'},
            {'method': 'POST', 'path': '/api/v1/files/upload', 'params': {'name': '要保存的文件名（只写名字，不带路径，查询参数）', 'body': '原始二进制流（Content-Type: application/octet-stream），单文件上限 128 MB'}, 'purpose': '手机分享来的文件落库：存到 ~/AI/.tmp/（AI 资产临时区），重名自动加时分秒后缀不覆盖；需 X-Android-ID'},
            {'method': 'GET', 'path': '/api/v1/files/zip-entry', 'params': {'path': 'zip 文件绝对路径', 'entry': 'zip 内条目名（zip-list 回的名字，原样传）', 'limit': '1-400000 字节，默认 400000'}, 'purpose': '预览 zip 内部：读取指定条目的文本正文，判型规则与 files/content 一致（需 X-Android-ID）'},
            {'method': 'POST', 'path': '/api/v1/files/rename', 'params': {'path': '要改名的文件/目录绝对路径', 'name': '新名字（只写名字，不带路径）'}, 'purpose': '同目录内重命名，同名即拒绝（需 X-Android-ID）'},
            {'method': 'POST', 'path': '/api/v1/files/delete', 'params': {'path': '要删除的文件/目录绝对路径'}, 'purpose': '移到 macOS 废纸篓，不做不可恢复抹除（需 X-Android-ID）'},
            {'method': 'POST', 'path': '/api/v1/files/write', 'params': {'path': '要保存的文本文件绝对路径', 'content': '整篇新正文（UTF-8 文本）'}, 'purpose': '把编辑后的正文整篇覆盖回原文件，只限已存在的文本类文件（需 X-Android-ID）'},
            {'method': 'POST', 'path': '/api/v1/files/compress', 'params': {'path': '要压缩的文件/目录绝对路径'}, 'purpose': '打包成 <原名>.zip 放在源的同一目录；同名 zip 已存在即拒绝不覆盖，源超过 512 MB 或 2 万个文件也拒绝（需 X-Android-ID）'},
            {'method': 'POST', 'path': '/api/v1/services/{id}/{operation}', 'aliases': ['/api/v1/discovered/{id}/{operation}'], 'params': {'operation': 'start|stop|restart', 'id': '服务 id 或别名，见 services[].control_ids'}, 'purpose': '单服务启停控制（推荐：只影响该服务）；自动拉起开启时 stop 被 409 拒绝；start/restart 会撤销该服务的自愈放弃标记'},
            {'method': 'POST', 'path': '/api/v1/services/auto-relaunch', 'params': {'body': '{"enabled": true|false}'}, 'purpose': '自动拉起总开关（守护 App 首页保活开关）：开=托管服务异常断开后第一次隔 5 秒拉起，仍失败则按 3 倍递增（5s→15s→45s→135s→300s）重试，最多 5 次；拉起来活不过 60 秒算失败继续下一档，5 次都拉不起才放弃；关=退出不拉起、启停按钮生效；当前值见 /status.autoRelaunch，放弃与否见 services[].selfHeal.giveUp，重开开关会撤销全部放弃标记'},
            {'method': 'POST', 'path': '/api/v1/tunnel/checkin', 'purpose': '88FRP 面板手动签到（自动那一路是定时任务 frp88_checkin，时刻与开关在 /api/v1/schedule/tasks 管理）'},
            {'method': 'GET', 'path': '/api/v1/quota/baseline', 'params': {}, 'purpose': 'b.ai 今日消耗的差值基准：b.ai 上游只放行推理路径与 /v1/balance，回包里只有余额、没有"今日用量"（/v1/usage 等一律 403），所以"今天花了多少"只能拿当天最早一次余额减当前余额。守护每天 0 点（定时任务 bai_baseline）读一次余额记成当天基线，回包 date/at/source/credits/data，data 是上游原样回包、怎么折算 credits 由 App 决定（与读实时余额同一套派生）；今天还没有基线时 date/credits 为 null，App 那行就不显示今日消耗'},
            {'method': 'POST', 'path': '/api/v1/quota/baseline', 'params': {'body': '{"credits": 13979053}'}, 'purpose': '0 点那一班没跑成时（Mac 睡了、代理不通、任务被停用）由 App 补锚：App 读到余额顺手报一次，守护只在当天还没有基线时落笔，已有基线就原样回它——基线的定义是当天最早一次余额，晚到的值不许覆盖更早的，否则今日消耗会算少；补锚记 source=first-read，App 那行会标"自 HH:MM 起算"（自动那一路是定时任务 bai_baseline）'},
            {'method': 'GET', 'path': '/api/v1/schedule/tasks', 'purpose': '定时任务清单（守护 App「定时任务」页）：tasks[] 逐个给 id、名称、用途、开关、触发时刻与计划描述、下次触发时刻、上次运行时间/结果；**这张表就是排班本身**——删除掉的任务不在这张表里（也不在状态文件的排班行里，只在 deleted 清单留一个 id），调用方不必再自己过滤 removed；常驻能力型任务（无线设备保活 android_keepalive）也不在表里，它在 /status.services 里当服务展示，但按 id 仍可查详情/改开关/手动跑；要看或恢复已删除的按 id 走下面两条；只读本地排班与运行记录，绝不打上游'},
            {'method': 'GET', 'path': '/api/v1/schedule/tasks/{id}', 'params': {'id': '任务 id，见 tasks[].id；已删除的要按 id 点名'}, 'purpose': '单个定时任务的执行情况：task=排班状态（同清单），runs=最近最多 20 次运行流水（时间、触发方式、成败、耗时、结果摘要，新→旧），runStats=流水里成功/失败条数；已删除的任务也仍可按 id 查到（task.removed=true、流水已被清空），恢复靠这条认得它；只读本地记录，绝不打上游；未知 id 404'},
            {'method': 'POST', 'path': '/api/v1/schedule/tasks/{id}/enabled', 'params': {'id': '任务 id，见 tasks[].id', 'body': '{"enabled": true|false}'}, 'purpose': '定时任务开关：停用=到点不再跑（已在跑的那一班不中断，手动运行也不受影响）；改完即时生效，调度线程被唤醒重算，不等守护重启；未知 id 404'},
            {'method': 'POST', 'path': '/api/v1/schedule/tasks/{id}/time', 'params': {'id': '任务 id', 'body': '{"time": "HH:MM"}'}, 'purpose': '改定时任务的触发时刻（24 小时制，只到分钟）；持久化后立即按新时刻重排；格式不合法 400'},
            {'method': 'POST', 'path': '/api/v1/schedule/tasks/{id}/run', 'params': {'id': '任务 id'}, 'purpose': '立刻手动跑一次（不受开关限制，与定时那一班共用同一把任务锁，绝不双跑）；同步等跑完再回包，情绪面抓取约 30-60 秒，客户端读超时要给足；回包 seconds=本次耗时、task=最新状态（成功与否看 task.lastOk）'},
            {'method': 'POST', 'path': '/api/v1/schedule/tasks/{id}/remove', 'params': {'id': '任务 id'}, 'purpose': '删除定时任务：任务定义是代码登记的，删的是这台守护的这条排班——立即止住排班与启动补跑，并把它的行从排班表里整条拿掉（个性化时刻/开关与运行流水一起抹掉，状态文件只在 deleted 清单留一个 id 作凭据）；清单接口从此不再返回它，找回按 id 调 restore'},
            {'method': 'POST', 'path': '/api/v1/schedule/tasks/{id}/restore', 'params': {'id': '任务 id（不在清单里，只能按 id 点名）'}, 'purpose': '恢复被删除的定时任务：把 id 从 deleted 清单摘掉，重新按代码默认时刻与默认开关排班并回到清单里（删除时清掉的状态不回流）；调度线程立刻被唤醒重算，不等守护重启；未删除时调用幂等'},
            {'method': 'POST', 'path': '/api/v1/websearch/search', 'purpose': '联网搜索：body {"q":"搜索词","limit":1-50,"engines":["baidu"]}（engines 也可给逗号串，省略用默认引擎）。守护转给本机托管的 open-websearch 上游（只绑 127.0.0.1、免密钥爬公开结果页），回 {ok,data:{query,engines,count,seconds,results[],partialFailures}}；参数非法 400（search_bad_request/search_engine_not_allowed），上游没起 503（search_upstream_unreachable 等），超时 504；每次调用按服务端口落一行接口日志，守护 App「联网搜索」服务卡的日志页读这条流'},
            {'method': 'POST', 'path': '/api/v1/websearch/fetch', 'purpose': '网页正文抓取：body {"url":"https://…","maxChars":1000-200000,"renderMode":"request|auto|browser"}；与 /api/v1/websearch/search 配套（先搜链接再取全文）。本机未装 Playwright，browser 与 auto 的浏览器兜底都回 search_browser_unavailable，不静默降级'},
            {'method': 'GET', 'path': '/api/v1/websearch/status', 'purpose': '联网搜索服务自述：上游版本/能力/生效引擎与搜索模式 + 守护侧端口与允许引擎；用来区分"搜索没结果是站点问题"还是"服务没起"（上游没起回 503）'},
            {'method': 'GET', 'path': '/api/v1/bridge/sessions', 'params': {'limit': '1-200，默认 50'}, 'purpose': 'Bridge 最近会话列表（需 X-Android-ID）：经 Bridge 聊天桥读会话清单（serve 侧管理会话；OpenCode 会话按项目隔离，这里合并 serve 上所有项目目录的会话再按 id 去重）；排序：正常会话在前（按更新时间倒序），subagent 子会话（serve 会话行带 parentID，回包带 sub=true）整体垫底，不把派发子任务的探索会话挤出首屏；回包 Envelope（ok/requestId/data.sessions[]，每条 id/name/updatedAt/messageCount、子会话另带 sub=true——只管名字与时间，工作中/最后一轮状态不在这里，从 GET /api/v1/bridge/events 实时拿，避免二手快照的滞后与谎言）；桥不可达或读取失败 502 BRIDGE_SESSIONS_FAILED'},
            {'method': 'POST', 'path': '/api/v1/bridge/abort', 'params': {'body': '{"sessionId": "会话 id"}'}, 'purpose': '打断某会话在跑的轮次（需 X-Android-ID）：经桥向 opencode serve 发 abort；轮次随事件流的 session.idle 与会话历史如实收尾，「工作中」标记随之消失；幂等——没有在跑的轮次也回 200'},
            {'method': 'GET', 'path': '/api/v1/bridge/session', 'params': {'id': '会话 id，必填，见 GET /api/v1/bridge/sessions', 'limit': '1-500，默认 200', 'rounds': '可选，只回最近 N 轮（按用户提问切轮）', 'keepRunning': '可选，1/true=允许守护把在跑轮次的未完成 assistant 正文裁掉、保留 thought/tool 过程（端上确信该会话在跑时才带，跑完的会话不带；守护按引擎完成标记兜底，已完成内容不裁）'}, 'purpose': 'Bridge 单会话历史（需 X-Android-ID）：经桥读会话历史；Envelope 回包 data={session, messages[], totalMessages}（role/text/createdAt，user/assistant 正文外还回放 thought 思考与 tool 动态，时间正序，取最近 limit 条；带 rounds=N 时只回最近 N 轮，totalMessages 是整段对话的消息总数，供端上说明"更早的记录未加载"）；另带 pendingQuestions=该会话此刻挂着的待答提问[{sessionID,requestID,questions}]（空数组＝确认没有，字段缺省＝serve 拉不到＝未知）——提问是一次性事件不在历史里，端上打开会话据此立刻补卡，不用等事件流快照 ticker（2026-11-08 用户报"点进等回答的会话弹窗过很久才出"）；缺 id 400 INVALID_REQUEST；会话不存在 404 NOT_FOUND；桥读取失败 502 BRIDGE_SESSION_FAILED'},
            {'method': 'GET', 'path': '/api/v1/bridge/models', 'purpose': 'Bridge 可用模型清单（需 X-Android-ID）：Envelope 回包 data.models[]（每条 provider/id/name），数据源是经桥问 opencode serve 的已配置供应商（GET /provider 的 connected）；桥服务未就绪时经托管机制懒拉起，失败 502 BRIDGE_MODELS_FAILED；App 聊天页模型选择器的数据源'},
            {'method': 'GET', 'path': '/api/v1/bridge/model', 'purpose': '读取用户当前聊天模型选择（App 模型页推的、聊天请求顺手记的）：回包 data.selection={provider,model} 或 null；提炼等定时任务按它执行'},
            {'method': 'POST', 'path': '/api/v1/bridge/model', 'params': {'body': '{"provider": "供应商 id", "model": "模型 id"}（见 GET /api/v1/models，两者非空）'}, 'purpose': '记录用户当前聊天模型选择：App 模型页换模型时推一次，聊天请求带 provider/model 时守护也顺手记；持久化到 ~/.guard/bridge_model_selection.json，提炼等无人值守任务跟着它选模型'},
            {'method': 'POST', 'path': '/api/v1/bridge/prompt', 'params': {'body': '{"text": "用户消息（带附件时可为空）", "sessionId": "可选，省略=新会话", "provider": "可选，Bridge 模型清单里的 provider", "model": "可选，与 provider 成对", "files": [{"uri": "file://电脑侧绝对路径", "name": "可选，上传接口回包里的 name"}], "agent": "可选，build=直接执行 | plan=只读规划（OpenCode 内置两个 agent），省略=沿用会话当前 agent"}'}, 'purpose': 'Bridge 发消息（需 X-Android-ID）：守护把消息转发 serve 的 prompt_async（轮次本体在 OpenCode 里跑）立刻回 Envelope data={sessionId}；files 是聊天附件（2026-11-10 加号上传）：uri 用 POST /api/v1/files/upload 回包里的 path，serve 收理后按文件字节读入转给模型（图片要走支持视觉的模型；file:// 必须指向这台 Mac 上真实存在的文件，一批最多 8 个、单个 20 MiB 内）；输出与状态走 GET /api/v1/bridge/events（端上自己解析，无二次加工流）；同会话已在跑（桥旁路 busy）直接 409 BRIDGE_SESSION_BUSY 一句话说明，不同会话并行互不阻塞；会话不存在/桥失败 502 BRIDGE_PROMPT_FAILED'},
            {'method': 'GET', 'path': '/api/v1/bridge/events', 'purpose': 'OpenCode 原生事件流 SSE（需 X-Android-ID，text/event-stream）：serve 的 /event 事件原样转发（守护零加工、零过滤），端上状态与实时输出的唯一来源；event 名固定 raw，data 是 serve 事件原样 JSON {type, properties}，代表性 type：session.status（properties.status.type=busy|idle）、session.idle、session.deleted、合成快照 bridge.status.snapshot、message.part.updated（part{id,type,tool,state}）、message.part.delta（partID/field/delta）、message.updated、question.asked/replied/rejected；守护在读 serve 事件流每次（重）连后先补一条合成事件 bridge.status.snapshot（properties.active=当前真忙的会话清单，properties.pending=serve 上此刻挂着的待答提问清单[{sessionID,requestID,questions}]，空数组＝确认没有、字段缺省＝未知，端上据此清或保持「等待」标记）用于端上自愈错过的终态与错过的 question.asked（提问无重放、漏了会话就永远等不到答案，2026-11-08 用户报），且每个有订阅者的时段每 15 秒再广播一次同款快照（终态在任何一跳静默丢失时最迟一个周期内校正），之后每 5 秒注入 : ping 心跳；断开重连不重放（没收到的事件去 GET /api/v1/bridge/session 历史补）；守护进程与 serve 都不因本连接断开受影响'},
            {'method': 'GET', 'path': '/api/v1/chat/events', 'params': {'since': '可选，上一条收到事件的 seq；从环形缓冲（最近 500 条）续传，太旧则先回一条 type=resync'}, 'purpose': '聊天域事件流（需 X-Android-ID，text/event-stream）：守护把 serve 原始事件归类成端无关契约，端上不必再自己解析引擎形状。事件名固定 chat，data 每条带 contractVersion/seq/at/sessionId/turnId/type；type=status（busy|idle|retry|error，轮次起止的唯一真相）、tool（toolId/name/raw/state=running|done|error/detail，已翻成中文动作名）、message（partId/part/delta，正文与思考的增量）、question（requestId/questions/state=asked|answered|rejected，reason=snapshot 表示由校准补发）、permission、session（action=deleted）；type=resync 时去 GET /api/v1/chat/snapshot 重建本地状态。终态丢失由桥的 15 秒真忙闲快照校准（reason=snapshot）。连接每 15 秒写 : ping 心跳；GET /api/v1/bridge/events 原样转发照旧可用'},
            {'method': 'GET', 'path': '/api/v1/chat/snapshot', 'purpose': '聊天域状态快照（需 X-Android-ID）：Envelope 回包 data={contractVersion, seq, sessions[{sessionId,turnId,status,tools[],pendingCount,updatedAt}], pending[{sessionId,requestId,questions}]}；seq 对齐事件流，端上先取快照再带 ?since=<seq> 订阅，断线重连同理。只读、不触发 serve 写操作'},
            {'method': 'POST', 'path': '/api/v1/bridge/question/reply', 'params': {'body': '{"requestID": "question 事件里的 requestID（que…）", "answers": [["已选项 label，可追加自定义补充文本..."], ...]（外层每项对应一道题，按 questions 顺序）}'}, 'purpose': '回答模型的提问请求（需 X-Android-ID）：经桥透传 serve POST /question/{requestID}/reply（请求体 {answers}，每题是"已选项 label"字符串数组，自定义输入的补充文本按条追加）；成功回 {requestID, replied:true}，问题随即被 question_closed 事件落成已答终态；缺 requestID 400；问题不存在/已回答 502 BRIDGE_QUESTION_FAILED'},
            {'method': 'POST', 'path': '/api/v1/bridge/question/reject', 'params': {'body': '{"requestID": "question 事件里的 requestID（que…）"}'}, 'purpose': '拒绝（跳过）模型的提问请求（需 X-Android-ID）：经桥透传 serve POST /question/{requestID}/reject；成功回 {requestID, rejected:true}，问题随即被 question_closed{rejected:true} 事件落成已拒绝终态；缺 requestID 400；问题不存在/已处理 502 BRIDGE_QUESTION_FAILED'},
            {'method': 'POST', 'path': '/api/v1/bridge/permission/reply', 'params': {'body': '{"sessionId": "权限框所属会话 id", "permissionID": "permission.asked 事件里的 id（per…）", "response": "once=允许一次|always=允许并记住|reject=拒绝"}'}, 'purpose': '应答权限确认框（需 X-Android-ID）：serve 在等人工放行时（permission.asked），App 封装此接口代答，透传 serve POST /session/{id}/permission/{permissionID}/reply（v2.2.6 契约：单数 permission、请求体 decision=once|always|reject，serve 回 204 空体）；成功回 {sessionID, permissionID, replied:true}，终态由 permission.replied 事件落；缺字段 400；框不存在/已处理 502 BRIDGE_PERMISSION_FAILED'},
            {'method': 'POST', 'path': '/api/v1/bridge/session/delete', 'params': {'body': '{"id": "会话 id（见 GET /api/v1/bridge/sessions）"}'}, 'purpose': '删除 Bridge 会话（需 X-Android-ID）：经桥删会话（DELETE /session/:id，serve 侧清理；OpenCode 多会话并存，无"桥当前会话"顾虑）；手机端长按会话气泡点“删除”后调它，无需二次确认；幂等——会话已不存在返回 deleted=false（200），真删掉返回 deleted=true；缺 id 400 INVALID_REQUEST；删除失败 502 BRIDGE_DELETE_FAILED'},
            {'method': 'POST', 'path': '/api/v1/bridge/session/fork', 'params': {'body': '{"id": "要分叉的会话 id（见 GET /api/v1/bridge/sessions）"}'}, 'purpose': '会话分叉（需 X-Android-ID）：经桥调 serve POST /session/:id/fork——serve 原生分身，新会话携带与原会话到此刻为止的同一段上下文，之后两边各自对话互不影响；标题自动「原标题 (fork #N)」；手机端长按会话气泡点「分支」后调它，回包 data={sessionID, title}，端上刷新会话清单并切到分身；缺 id 400 INVALID_REQUEST；会话不存在/桥失败 502 BRIDGE_FORK_FAILED'},
            {'method': 'POST', 'path': '/api/v1/bridge/compact', 'params': {'body': '{"id": "要压缩的会话 id（见 GET /api/v1/bridge/sessions）"}'}, 'purpose': '主动压缩上下文（需 X-Android-ID）：经桥调 serve POST /session/:id/compact（OpenCode 原生端点，摘要由会话模型自写，旧对话换摘要、最近约 1.5 万 token 原样保留）；回包只代表已受理（data={sessionID, requested:true}），真正完成以事件流 session.compaction 为准——App 长按会话气泡、用量到阈值时展示「压缩上下文」调它；缺 id 400 INVALID_REQUEST；会话不存在/桥失败 502 BRIDGE_COMPACT_FAILED'},
            {'method': 'POST', 'path': '/api/v1/voice/generate', 'params': {'body': '{"text": "待合成文本（必填输入框，≤2000字）", "voice": "下拉 9 选 1：serena温柔女|vivian女|uncle_fu沉稳男|ryan英男|aiden英男|ono_anna日女|sohee韩女|eric川腔男|dylan京腔男，默认 serena", "instruct": "语气指令文本（可选），默认「语气轻松亲切，像给朋友讲重点，自然口语化」", "speed": "语速滑条 0.5-2.0，默认 1.0", "lang_code": "下拉 zh|en，默认 zh"}'}, 'purpose': '音色试听（语音合成）：守护在本机跑 mlx_audio.tts.generate（模型已缓存，离线可用），产物落 ~/AI/.tmp/tts/ 按时间戳命名；同步等合成完成（短句约 10-30 秒，客户端读超时给足 120 秒），同一时刻只跑一个合成、撞锁回 409 busy；回包 {ok, name, seconds, size, url}，url 是相对路径，App 用自己的守护基址拼绝对地址播放'},
            {'method': 'GET', 'path': '/api/v1/voice/audio', 'params': {'name': 'generate 回包的文件名（形如 tts-20261028-223000-serena.wav，只认 tts 目录内该形状）'}, 'purpose': '回传合成音频（audio/wav 流式，与 /api/v1/apk 同一 send_file 模式）：App 播放器直接吃这个地址；文件不存在或名字不合法 404'},
            {'method': 'POST', 'path': '/api/v1/voice/stop', 'purpose': '停止播放：局域网让小爱音箱退出投播（Stop + 空 URI 顶掉挂着的当前项 + 再 Stop；只发 Stop 那台音箱只是暂停，文件和灯都还挂着），并终止本机 afplay 回退进程；幂等，没在播也回 ok，result 里如实说动了哪几处'},
            {'method': 'GET', 'path': '/api/v1/script-audio', 'purpose': 'TTS 逐句音频整包状态（守护 App「TTS」页数据源）：title、tone（总体基调——只有用户自己输入并保存的那一句，对每一句生效，无预设列表）、defaults（默认音色/语气指令/语速）、voices（音色表）、sentences[]（每句 id/text/status missing|ready|failed、已合成句带 seconds 时长与 url 单句音频地址、error）、ready/total/duration（已合成句数、总句数、合计时长）、job（批量生成进度 running/current/done/total）；每句音频独立，App 按句序连续播放、高亮=正在播的句；只读本地状态文件，绝不打上游'},
            {'method': 'GET', 'path': '/api/v1/script-audio/file', 'params': {'name': '回包 url 里的文件名（sNNN.wav）'}, 'purpose': '回传单句音频（send_file 流式，与 /api/v1/voice/audio 同一模式）；名字不合法或文件不存在 404'},
            {'method': 'POST', 'path': '/api/v1/script-audio/text', 'params': {'body': '{"text": "整篇朗读文案（必填，按行与句读自动拆句）", "title": "可选，页面标题"}'}, 'purpose': '导入/更换文案：拆成句子清单；文本没变的句子保留已合成音频不重跑，新句标 missing；文案任何改动实时同步写 ~/AI/output/TTS/文案/文案.txt（一句一行）；回最新整包 payload'},
            {'method': 'POST', 'path': '/api/v1/script-audio/sentence', 'params': {'body': '{"id": 句子id（必填）, 可选 text（改这句文案）/instruct/speed/lang_code（这句的语气调试；音色走全局，不再按句传）}'}, 'purpose': '合成/重生成一句：走音色试听同一套 CLI 与全局合成锁（撞锁 409 busy），产物自动裁掉首尾静音后落 ~/AI/output/TTS/音频/ sNNN.wav（每句独立，产物目录在 output 下不被凌晨清理删掉；导出时才合并）；本句用过的 voice/instruct/speed 记在句上，下次重生成默认沿用（逐句语气互不影响）；同步等合成完成（短句 10-30 秒，客户端读超时给足 150 秒）；回最新整包 payload，失败 502'},
            {'method': 'POST', 'path': '/api/v1/script-audio/generate-all', 'params': {'body': '可选 {"all": true}：true=连已合成的也重跑（改总体基调后用），不传/ false=只补未合成句'}, 'purpose': '批量生成：后台线程逐句跑（与单句共用合成锁），立刻回包不等合成；进度看 GET /api/v1/script-audio 的 job 字段（current=正在合成的句 id）；已在跑时幂等；异常中断（如守护被重启）后再点一次即断点续跑——合成输入指纹没变且文件还在的已合成句直接跳过，改了基调/文案/语气的句子指纹失配才真重跑'},
            {'method': 'POST', 'path': '/api/v1/script-audio/tone', 'params': {'body': '{"tone": "总体基调文本（必填，≤200字，对每一句生效）", "voice": "可选，全局音色（整篇统一，见回包 voices 表）", "regenerate": "可选 true=保存后立刻全部重合成（走批量任务）"}'}, 'purpose': '设置总体基调与全局音色：基调拼在每句语气指令前面一起合成，用来压句与句之间的语气差；音色只在顶部这一处选，整篇一个声音，句子级不再单独改音色（前后句风格不统一的根源就是句级音色覆盖）；句子自己存的语气指令保持原样，不会被基调反复叠加；保存时自动掐断正在跑的批量任务（旧参数继续跑没有意义），regenerate=true 会等旧任务停干净后按新基调重开全部重合成；回最新整包 payload'},
            {'method': 'POST', 'path': '/api/v1/script-audio/stop', 'purpose': '停掉批量生成：当前句跑完后不再继续；已在跑的单句/整轨合成不受影响'},
            {'method': 'POST', 'path': '/api/v1/script-audio/insert', 'params': {'body': '{"afterId": 在哪句之后插入（0=插到最前，最后一句 id=末尾追加）, "text": "要插入的文案（按句读可一次多句）"}'}, 'purpose': '在句子清单中间/末尾插入新句：靠后的句子整体向下补位（id 与已合成音频文件同步改名，不重跑合成）；新句标 missing 等生成；批量生成在跑时自动请停（当前句合成完就落笔，请不下来 409）；回最新整包 payload'},
            {'method': 'POST', 'path': '/api/v1/script-audio/delete', 'params': {'body': '{"id": 要删除的句子id}'}, 'purpose': '删除一句并删其音频文件：靠后的句子向上补位（id 与文件同步改名）；批量生成在跑时自动请停（当前句合成完就落笔，请不下来 409）；回最新整包 payload'},
            {'method': 'POST', 'path': '/api/v1/script-audio/export', 'purpose': '现场按句序合并整轨并直接覆盖定时任务在播的 ~/AI/output/时政早听.mp3（固定文件名整轨覆盖：在 TTS 页调完某些句的发音后点导出即发布，第二天定时任务播的就是新版）；无 ffmpeg 时如实降级成 .wav、旧 .mp3 原样保留；回 {path, seconds, bytes, missing}；没有任何已合成句 400'},
            {'method': 'GET', 'path': '/api/v1/tools', 'params': {}, 'purpose': '工具清单（守护 App 工具宫格唯一数据源，登记表 guard/tool_manifest.py）：tools[] 每条含 id、name、description、icon；服务端工具带执行端点 endpoint{method,path} 与参数声明 params[]（每项 key/label/type select|slider|text|textarea、options 或 min/max/step、default、required），App 按声明自动生成表单、提交即调端点，无参数工具直接执行；App 页面入口带 client 路由 id；分组工具带 group 不进宫格；带 homeStrip 的入口（模型）固定在首页 Mac 指标下方；带 core=true 的条目是守护核心功能，App 从常用工具宫格提到首页顶部核心坞渲染（dockRow 字段决定坞内第几排，缺省第一排；当前是文件/定时任务/接口文档/书签四格）。清单有多少 App 就展示多少，新增服务端工具只加登记数据，App 零改动'},
            {'method': 'GET', 'path': '/api/v1/api/top', 'params': {'limit': '取前几条，1-10，默认 3'}, 'purpose': '接口热度概况（首页「接口文档」卡数据源）：heat.levels[] 六档（冰点/过冷/微冷/微热/过热/沸点）各有多少接口、heat.total 与 total=两面已登记接口总数；items[] 仍按近 7 天次数降序给前 limit 条（首页卡已不收 Top 列表，留给别的使用方）；分档阈值归 api_usage.HEAT_LEVELS 单一口径；口径与 /api/v1/api-docs 完全一致（同一份 usage_for 聚合），只读本地用量统计，不打上游'},
            {'method': 'GET', 'path': '/api/v1/api-docs', 'purpose': '接口文档（守护 App「接口文档」页数据源）：按功能模块聚合管理面+工具面全部接口，每条带调用热度（heat 0..1，蓝=冷清、红=红温）、累计次数、最近调用日与近 7 天次数；另带 spec=入参 params、请求体 body、出参 response、curl 示例 example 与本机基址 baseUrl，由 guard/api_spec.py 即时解析 openapi.yaml 与 toolplane/openapi.yaml 生成，规格没登记的接口不带 spec；App 按 地址/入参/出参/示例/基本说明/调用情况 六段渲染'},
            {'method': 'POST', 'path': '/api/restart', 'aliases': ['/restart'], 'purpose': '重启全部服务（慎用：所有服务短暂中断）'},
        ],
        'dict': {
            # 接口翻译词典：客户端（守护 APP）从这里拉取，单一真相源，改词典不需要发版 APP
            'paths': {
                '/': '首页',
                '/status': '守护状态',
                '/help': '接口自述',
                '/api/v1/tunnel/overview': '隧道总览',
                '/api/v1/tunnel/checkin': '隧道签到',
                '/api/v1/tunnel/quota': '隧道配额',
                '/api/v1/providers/credentials': '额度密钥',
                '/api/v1/quota/baseline': 'b.ai 基线',
                '/api/v1/discovery': '路由探测',
                '/api/v1/services/auto-relaunch': '自动拉起开关',
                '/api/v1/schedule/tasks': '定时任务清单',
                '/api/v1/websearch/search': '联网搜索',
                '/api/v1/websearch/fetch': '网页正文抓取',
                '/api/v1/websearch/status': '联网搜索服务自述',
                '/api/v1/bridge/sessions': 'Bridge 会话列表',
                '/api/v1/bridge/session': 'Bridge 会话历史',
                '/api/v1/bridge/session/delete': '删除 Bridge 会话',
                '/api/v1/bridge/session/fork': '会话分叉',
                '/api/v1/bridge/compact': '主动压缩上下文',
                '/api/v1/bridge/prompt': 'Bridge 发消息',
                '/api/v1/bridge/events': 'Bridge 事件流',
                '/api/v1/chat/events': '聊天事件流',
                '/api/v1/chat/snapshot': '聊天状态快照',
                '/api/v1/bridge/abort': '打断 Bridge 轮次',
                '/api/v1/bridge/question/reply': '回答 AI 提问',
                '/api/v1/bridge/question/reject': '拒绝 AI 提问',
                '/api/v1/bridge/permission/reply': '应答权限框',
                '/api/v1/bridge/models': 'Bridge 模型清单',
                '/api/v1/bridge/model': '当前聊天模型选择',
                '/api/v1/voice/generate': '音色合成',
                '/api/v1/voice/audio': '音色音频',
                '/api/v1/voice/stop': '音色停止',
                '/api/v1/script-audio': 'TTS 状态',
                '/api/v1/script-audio/file': 'TTS 单句音频',
                '/api/v1/script-audio/text': 'TTS 导入文案',
                '/api/v1/script-audio/sentence': 'TTS 单句合成',
                '/api/v1/script-audio/generate-all': 'TTS 批量补齐',
                '/api/v1/script-audio/stop': 'TTS 停批量',
                '/api/v1/script-audio/insert': 'TTS 插入句',
                '/api/v1/script-audio/delete': 'TTS 删除句',
                '/api/v1/script-audio/tone': 'TTS 设置总体基调',
                '/api/v1/script-audio/export': 'TTS 导出整轨',
                '/api/v1/tools': '工具清单',
                '/api/v1/api/top': '接口调用 Top',
                '/api/v1/h5/tools': '扩展工具清点',
                '/api/v1/h5/pull': '扩展工具离线包',
                '/api/v1/stocks/quotes': '自选股实时行情',
            },
            'segments': {
                'memory': '记忆', 'search': '检索', 'doc': '文档',
                'android': '安卓', 'build': '构建安装',
                'services': '服务', 'start': '启动', 'stop': '停止', 'restart': '重启',
                'logs': '日志', 'detail': '详情', 'stream': '实时流',
                'files': '文件', 'content': '内容', 'rename': '重命名',
                'delete': '删除', 'write': '写入', 'snapshot': '快照',
                'fork': '分叉',
                'auto-relaunch': '自动拉起',
                'health': '健康', 'sentiment': '情绪', 'decision': '决策',
                'announcement': '公告',
                'catalog': '能力清单', 'capabilities': '能力清单',
                'market': '行情', 'quote': '行情', 'global': '全球指数', 'gold': '上海金',
                'sox': '费城半导体', 'stock': '个股',
                'quota': '配额', 'overview': '总览', 'checkin': '签到',
                'schedule': '定时任务', 'tasks': '任务清单', 'enabled': '开关', 'time': '时刻',
                'run': '立即运行', 'remove': '删除排班', 'restore': '恢复排班',
                'learner': '记忆提炼', 'cleanup': '临时清理',
                'bridge': 'Bridge 聊天', 'sessions': '会话列表', 'session': '会话',
                'models': '模型清单', 'prompt': '发消息',
                'voice': '音色', 'generate': '合成', 'audio': '音频',
                'script-audio': 'TTS 音频', 'script': '文案', 'sentence': '单句',
                'generate-all': '批量补齐', 'insert': '插入', 'export': '导出',
                'tools': '工具清单',
                'frp88_checkin': '隧道签到',
                'status': '状态', 'help': '帮助', 'discovery': '路由探测',
                'static': '静态文件', 'assets': '静态文件', 'staticfiles': '静态文件',
                'img': '静态文件', 'images': '静态文件', 'media': '静态文件',
                'dashboard': '仪表盘', 'latest': '最新', 'wrong-answers': '错题',
                'answers': '答案', 'history': '历史', 'login': '登录', 'auth': '登录',
            },
            'skip': ['public', 'vendor', 'dist', 'node_modules'],
        },
        'services': services,
    }


# ---- 接口文档（GET /api/v1/api-docs）：功能模块归类 + 调用热度 ----
# 键 (面, 方法, 路径模板)：mgmt=管理面（control_help），tools=工具面（tool_help）。
# 模块名按用户口径直白命名（记忆/安卓/密钥…），新接口漏归类会落进「其他」，补表即可。
_API_MODULE_ORDER = ['状态', '日志', '服务控制', '隧道', '额度', '模型', '文件',
                     '定时任务', '指尖跟踪', '音色试听', 'Bridge 聊天', '行情', '记忆', '安卓',
                     '真题转录', 'B站提取', '联网搜索', 'Git', '密钥', '浏览器', '系统']
_API_MODULES = {}
for _m, _rs in {
    '状态': [('mgmt', 'GET', '/status'), ('mgmt', 'GET', '/api/v1/discovery')],
    '概览': [('mgmt', 'GET', '/api/v1/overview')],
    '文档': [('mgmt', 'GET', '/api/v1/documents'), ('mgmt', 'GET', '/api/v1/documents/{id}'),
             ('mgmt', 'GET', '/api/v1/api-docs/md')],
    '日志': [('mgmt', 'GET', '/api/v1/logs'), ('mgmt', 'GET', '/api/v1/logs/detail'),
             ('mgmt', 'GET', '/api/v1/logs/stream')],
    '服务控制': [('mgmt', 'POST', '/api/v1/services/{id}/{operation}'),
                ('mgmt', 'POST', '/api/v1/services/auto-relaunch'), ('mgmt', 'POST', '/api/restart')],
    '隧道': [('mgmt', 'GET', '/api/v1/tunnel/quota'), ('mgmt', 'GET', '/api/v1/tunnel/overview'),
             ('mgmt', 'POST', '/api/v1/tunnel/checkin')],
    '额度': [('mgmt', 'GET', '/api/v1/providers/credentials'),
             ('mgmt', 'GET', '/api/v1/quota/baseline'), ('mgmt', 'POST', '/api/v1/quota/baseline')],
    '模型': [('mgmt', 'GET', '/api/v1/models'),
             ('mgmt', 'POST', '/api/v1/models/toggle'),
             ('mgmt', 'POST', '/api/v1/models/upsert'),
             ('mgmt', 'POST', '/api/v1/models/remove')],
    '文件': [('mgmt', 'GET', '/api/v1/files'), ('mgmt', 'GET', '/api/v1/files/content'),
             ('mgmt', 'GET', '/api/v1/files/raw'),
             ('mgmt', 'GET', '/api/v1/files/zip-list'), ('mgmt', 'GET', '/api/v1/files/zip-entry'),
             ('mgmt', 'POST', '/api/v1/files/rename'), ('mgmt', 'POST', '/api/v1/files/delete'),
             ('mgmt', 'POST', '/api/v1/files/write'), ('mgmt', 'POST', '/api/v1/files/compress'),
             ('mgmt', 'POST', '/api/v1/files/upload')],
    '定时任务': [('mgmt', 'GET', '/api/v1/schedule/tasks'), ('mgmt', 'GET', '/api/v1/schedule/tasks/{id}'),
                ('tools', 'GET', '/v1/schedule/tasks'), ('tools', 'GET', '/v1/schedule/tasks/{id}'),
                ('mgmt', 'POST', '/api/v1/schedule/tasks/{id}/enabled'),
                ('mgmt', 'POST', '/api/v1/schedule/tasks/{id}/time'),
                ('mgmt', 'POST', '/api/v1/schedule/tasks/{id}/run'),
                ('mgmt', 'POST', '/api/v1/schedule/tasks/{id}/remove'),
                ('mgmt', 'POST', '/api/v1/schedule/tasks/{id}/restore')],
    '联网搜索': [('mgmt', 'POST', '/api/v1/websearch/search'), ('mgmt', 'POST', '/api/v1/websearch/fetch'),
                ('mgmt', 'GET', '/api/v1/websearch/status'),
                ('tools', 'GET', '/v1/search'), ('tools', 'GET', '/v1/search/fetch'),
                ('tools', 'GET', '/v1/search/status')],
    '音色试听': [('mgmt', 'POST', '/api/v1/voice/generate'), ('mgmt', 'GET', '/api/v1/voice/audio'),
                ('mgmt', 'POST', '/api/v1/voice/stop'),
                ('mgmt', 'GET', '/api/v1/script-audio'), ('mgmt', 'GET', '/api/v1/script-audio/file'),
                ('mgmt', 'POST', '/api/v1/script-audio/text'),
                ('mgmt', 'POST', '/api/v1/script-audio/sentence'),
                ('mgmt', 'POST', '/api/v1/script-audio/generate-all'),
                ('mgmt', 'POST', '/api/v1/script-audio/stop'),
                ('mgmt', 'POST', '/api/v1/script-audio/insert'),
                ('mgmt', 'POST', '/api/v1/script-audio/delete'),
                ('mgmt', 'POST', '/api/v1/script-audio/tone'),
                ('mgmt', 'POST', '/api/v1/script-audio/export'),
                ('tools', 'POST', '/v1/tts/synthesize'), ('tools', 'GET', '/v1/tts/job'),
                ('tools', 'POST', '/v1/tts/analyze')],
    'Bridge 聊天': [('mgmt', 'GET', '/api/v1/bridge/sessions'), ('mgmt', 'GET', '/api/v1/bridge/session'),
                ('mgmt', 'GET', '/api/v1/bridge/models'),
                ('mgmt', 'GET', '/api/v1/bridge/events'),
                ('mgmt', 'GET', '/api/v1/chat/events'),
                ('mgmt', 'GET', '/api/v1/chat/snapshot'),
                ('mgmt', 'GET', '/api/v1/bridge/model'), ('mgmt', 'POST', '/api/v1/bridge/model'),
                ('mgmt', 'POST', '/api/v1/bridge/session/delete'),
                ('mgmt', 'POST', '/api/v1/bridge/session/fork'),
                ('mgmt', 'POST', '/api/v1/bridge/compact'),
                ('mgmt', 'POST', '/api/v1/bridge/prompt'),
                ('mgmt', 'POST', '/api/v1/bridge/abort'),
                ('mgmt', 'POST', '/api/v1/bridge/question/reply'),
                ('mgmt', 'POST', '/api/v1/bridge/question/reject'),
                ('mgmt', 'POST', '/api/v1/bridge/permission/reply')],
    '行情': [('tools', 'GET', '/v1/market')],
    '记忆': [('tools', 'GET', '/v1/memory'), ('tools', 'POST', '/v1/memory/dupcheck'),
             ('tools', 'POST', '/v1/memory/verify'), ('tools', 'GET', '/v1/archive/digest'),
             ('tools', 'GET', '/v1/archive/ledger'), ('tools', 'POST', '/v1/archive/ledger'),
             ('tools', 'GET', '/v1/opencode/sessions'),
             ('tools', 'GET', '/v1/opencode/session/digest'),
             ('tools', 'POST', '/v1/opencode/session/delete')],
    '安卓': [('tools', 'POST', '/v1/android/pair'), ('tools', 'POST', '/v1/android/reconnect'),
             ('tools', 'POST', '/v1/android/build'), ('tools', 'GET', '/v1/android/busy'),
             ('tools', 'POST', '/v1/android/busy')],
    '真题转录': [('tools', 'POST', '/v1/practice/exam/inspect'),
                ('tools', 'POST', '/v1/practice/exam/page-images'),
                ('tools', 'POST', '/v1/practice/exam/parse')],
    'B站提取': [('tools', 'GET', '/v1/bili')],
    'Git': [('tools', 'POST', '/v1/git/sync')],
    '密钥': [('tools', 'GET', '/v1/secret'), ('tools', 'GET', '/v1/secret/{category}'),
             ('tools', 'POST', '/v1/secret/{category}'),
             ('mgmt', 'GET', '/api/v1/vault/items'),
             ('mgmt', 'POST', '/api/v1/vault/token'),
             ('mgmt', 'POST', '/api/v1/vault/item'),
             ('mgmt', 'POST', '/api/v1/vault/item/save'),
             ('mgmt', 'POST', '/api/v1/vault/item/delete'),
             ('mgmt', 'POST', '/api/v1/vault/import')],
    '浏览器': [('mgmt', 'GET', '/api/v1/browser/bookmarks'),
               ('mgmt', 'GET', '/api/v1/browser/cookies'),
               ('mgmt', 'GET', '/api/v1/browser/storage'),
               ('mgmt', 'POST', '/api/v1/browser/storage'),
               ('mgmt', 'POST', '/api/v1/browser/cookies'),
               ('mgmt', 'POST', '/api/v1/browser/bookmarks/save'),
               ('mgmt', 'POST', '/api/v1/browser/bookmarks/delete'),
               ('mgmt', 'POST', '/api/v1/browser/download')],
    '技能': [('tools', 'GET', '/v1/skill'), ('tools', 'GET', '/v1/skill/{name}'),
             ('tools', 'POST', '/v1/skill/{name}'), ('tools', 'POST', '/v1/skill/{name}/delete')],
    '系统': [('mgmt', 'GET', '/help'), ('mgmt', 'GET', '/api/v1/mac/processes'),
             ('mgmt', 'POST', '/api/v1/mac/processes/close'), ('mgmt', 'GET', '/api/v1/api-docs'),
             ('mgmt', 'GET', '/api/v1/api/top'),
             ('mgmt', 'GET', '/api/v1/tools'),
             ('mgmt', 'GET', '/api/v1/h5/tools'), ('mgmt', 'GET', '/api/v1/h5/pull'),
             ('mgmt', 'GET', '/api/v1/stocks/quotes'),
             ('tools', 'GET', '/health'), ('tools', 'GET', '/help'),
             ('tools', 'GET', '/v1/catalog'),
             ('mgmt', 'GET', '/h5/{plugin}/{file}'), ('mgmt', 'GET', '/dl/{file}')],
}.items():
    for _r in _rs:
        _API_MODULES[_r] = _m


def api_module_for(plane, method, path):
    """某条接口归在哪个功能模块；归类表只在 _API_MODULES 一处，文档生成也读它。"""
    return _API_MODULES.get((plane, str(method or '').upper(), path), '其他')


def _api_docs_payload():
    """合并两面接口清单 + 调用热度，按功能模块分组（守护 App「接口文档」页数据源）。

    `spec` 是这条接口在 OpenAPI 规格里的入参/出参/示例（[api_spec]）：文档页按
    「地址 → 入参 → 出参 → 示例 → 说明 → 调用情况」的书写顺序渲染，字段类型这类
    机械信息只在规格里，App 不另抄一份。规格没登记的接口不带 spec，端上退回接口自述。
    """
    from . import api_spec as _api_spec  # 延迟导入：PyYAML 只是文档页的增强，缺了不影响主体
    from . import tools as _tools  # tools 依赖 control，只能函数内延迟导入避免循环
    help_mgmt = control_help()
    help_tools = _tools.tool_help()
    bases = {'mgmt': help_mgmt.get('base_url') or '', 'tools': help_tools.get('base_url') or ''}
    grouped = {}
    for plane, routes in (('mgmt', help_mgmt['routes']), ('tools', help_tools['routes'])):
        for r in routes:
            mod = api_module_for(plane, r['method'], r['path'])
            u = api_usage.usage_for(r['method'], r['path'])
            item = {'method': r['method'], 'path': r['path'], 'plane': plane,
                    'purpose': r.get('purpose', ''), 'params': r.get('params') or {},
                    'heat': u['heat'], 'total': u['total'],
                    'lastUsed': u['lastUsed'], 'recent7': u['recent7'], 'recent': u['recent']}
            spec = _api_spec.spec_for(plane, r['method'], r['path'], bases[plane])
            if spec:
                item['spec'] = spec
            grouped.setdefault(mod, []).append(item)
    modules = [{'name': m, 'routes': grouped.pop(m)} for m in _API_MODULE_ORDER if m in grouped]
    modules.extend({'name': m, 'routes': rs} for m, rs in grouped.items())
    return {'ok': True, 'modules': modules}


def _api_top_payload(limit=3):
    """首页「接口文档」卡的数据源：近 7 天调用次数最高的几个接口（两面合并）。

    名字优先用接口词典（App 拉的那份单一真相源），词典没收录就退回 path。
    口径与「接口文档」页完全一致（同一个 usage_for 聚合），卡片只做截断，不再另算一套。
    """
    docs = _api_docs_payload()
    rows = []
    names = (control_help().get('dict') or {}).get('paths') or {}
    for m in docs['modules']:
        for r in m['routes']:
            n = int(r.get('recent7') or 0)
            if n <= 0:
                continue
            rows.append({'name': names.get(r['path']) or r['path'],
                         'method': r['method'], 'path': r['path'],
                         'module': m['name'], 'count': n})
    rows.sort(key=lambda x: (-x['count'], x['path']))
    limit = max(1, min(int(limit or 3), 10))
    total = sum(len(m['routes']) for m in docs['modules'])
    # 首页卡收紧成一排后只报概况：六档热度分布（分档阈值归 api_usage，别在别处再写一遍）
    heats = [r.get('heat') or 0 for m in docs['modules'] for r in m['routes']]
    return {'ok': True, 'days': 7, 'limit': limit, 'total': total,
            'heat': {'levels': api_usage.heat_counts(heats), 'total': total},
            'items': rows[:limit]}


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_):
        return

    def handle_one_request(self):
        # HTTP/1.1 长连接会在同一个 handler 实例上连续处理多个请求：
        # 每个请求开头清掉上一请求的请求体缓存，否则第二个 POST 会读到第一个 POST 的 body
        # （2026-10-28 实测：删除会话的 {"id":...} 串进了同连接后续的 /bridge/prompt，回 400）。
        self.__dict__.pop('_body_cache', None)
        super().handle_one_request()

    def record_api_call(self):
        # 8888 是控制面，不属于任何业务服务；控制面请求不写入服务日志。
        return

    def record_service_control(self, service_id, operation):
        # 已由 _flush_api_call 写结构化记录（见 send_json）；保留该方法仅为向后兼容。
        return

    def _net_via(self):
        """请求来源通道：回环=本机，frpc 转发地址=隧道，其余=局域网。写进接口记录（via 字段）。"""
        return util.peer_via(self.client_address[0] if self.client_address else '')

    def _src_label(self):
        """调用来源设备：X-Android-ID 命中 DEVICE_TOKENS 就标营销型号（日志一眼看出哪台设备在调），
        带了令牌但不在册标「未登记设备」，没带令牌返回空（本机回环等）。"""
        token = self.headers.get('X-Android-ID', '')
        if not token:
            return ''
        for key, tok in config.DEVICE_TOKENS.items():
            if tok == token:
                return config.DEVICE_MODELS.get(key, key)
        return '未登记设备'

    def _flush_api_call(self):
        """send_json 后调用：若该请求命中某服务（_target_port），写一条输入/输出记录。"""
        api_usage.record(getattr(self, 'command', 'GET'), self.path,
                         self._src_label() or ('本机' if self._net_via() == 'local' else self._net_via()))
        port = getattr(self, '_target_port', None)
        resp = getattr(self, '_resp', {}) or {}
        req_in = getattr(self, '_req_in', {}) or {}
        if not port:
            # 管理面请求不落服务日志（既有纪律）；但非本机来源（守护 App 走局域网/隧道）
            # 记一条审计行——否则 App 实际携带的 X-Android-ID 无从核对（/status 回显的
            # androidId 就在这里看）。本机回环噪音（健康轮询等）仍不记。
            if self._net_via() != 'local':
                try:
                    util.write_api_record(config.CONTROL_PORT, getattr(self, 'command', 'GET'),
                                          self.path, req_in, resp.get('status'), resp.get('out'),
                                          via=self._net_via(), src=self._src_label())
                except Exception:
                    pass
            return
        util.write_api_record(port, getattr(self, 'command', 'GET'), self.path,
                              req_in, resp.get('status'), resp.get('out'), via=self._net_via(),
                              src=self._src_label())
        self._target_port = None

    def send_json(self, data, code=200):
        raw = json.dumps(data, ensure_ascii=False).encode()
        self._resp = {'status': code, 'out': data}
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(raw)))
        _cors = request_origin(self.headers)
        if _cors:
            self.send_header('Access-Control-Allow-Origin', _cors)
            self.send_header('Vary', 'Origin')
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(raw)
        try:
            self._flush_api_call()
        except Exception:
            pass

    def send_file(self, path, content_type='application/octet-stream', attachment_name=None,
                  code=200, allow_range=True):
        """流式发送本机文件（APK、安装包等）。走设备白名单（由调用方 _device_denied 前置）。"""
        p = pathlib.Path(path)
        if not p.is_file():
            self.send_json({'ok': False, 'error': 'not-found',
                            'message': f'文件不存在: {path}'}, 404)
            return
        try:
            size = p.stat().st_size
        except OSError as exc:
            self.send_json({'ok': False, 'error': 'stat-failed', 'message': str(exc)}, 500)
            return
        self._resp = {'status': code, 'file': str(p)}
        self.send_response(code)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(size))
        if attachment_name:
            # 头必须 latin-1 可编码：中文名直接塞进去会在 send_header 抛 UnicodeEncodeError、
            # 响应体整个发不出来（2026-10-29 files/raw 中文 mp3 实测 0 字节）。
            # 按 RFC 5987：filename 给 ASCII 兜底，filename* 给百分号编码的 UTF-8 原名。
            fb = ''.join(ch for ch in attachment_name if 32 <= ord(ch) < 127)
            fb = fb.replace('"', '').replace('\\', '').strip() or 'download'
            self.send_header('Content-Disposition',
                             "attachment; filename=\"%s\"; filename*=UTF-8''%s"
                             % (fb, urllib.parse.quote(attachment_name)))
        if allow_range:
            self.send_header('Accept-Ranges', 'bytes')
        self.send_header('Cache-Control', 'no-cache')
        _cors = request_origin(self.headers)
        if _cors:
            self.send_header('Access-Control-Allow-Origin', _cors)
            self.send_header('Vary', 'Origin')
        self.end_headers()
        try:
            with p.open('rb') as fh:
                while True:
                    chunk = fh.read(64 * 1024)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            self.close_connection = True
        try:
            self._flush_api_call()
        except Exception:
            pass

    def send_bytes(self, data, content_type='application/octet-stream', attachment_name=None,
                   code=200, extra_headers=None):
        """发送内存里的字节（现打的 zip 等），不经过临时文件。

        与 send_file 同一套头：CORS 回显、no-store（每次现打包，缓存没有意义）、
        文件名按 RFC 5987 编码——中文名直接塞进 header 会在 send_header 抛
        UnicodeEncodeError，整个响应发不出去。"""
        self._resp = {'status': code, 'bytes': len(data)}
        self.send_response(code)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(data)))
        if attachment_name:
            fb = ''.join(ch for ch in attachment_name if 32 <= ord(ch) < 127)
            fb = fb.replace('"', '').replace('\\', '').strip() or 'download'
            self.send_header('Content-Disposition',
                             "attachment; filename=\"%s\"; filename*=UTF-8''%s"
                             % (fb, urllib.parse.quote(attachment_name)))
        for k, v in (extra_headers or {}).items():
            self.send_header(k, str(v))
        _cors = request_origin(self.headers)
        if _cors:
            self.send_header('Access-Control-Allow-Origin', _cors)
            self.send_header('Vary', 'Origin')
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(data)

    def _cross_origin_denied(self):
        # 语义：None=非浏览器（放行）；''=外部站点（拒绝）；其余=自有来源（放行）。
        # 写成 != '' 会把无 Origin 的原生 App/curl 全灭、反放外部站（2026-09-14 实测回归）。
        if request_origin(self.headers) == '':
            self.send_json({'ok': False, 'error': 'cross-origin-forbidden',
                            'message': '浏览器跨站请求被拒绝：只允许本机自有页面来源'}, 403)
            return True
        return False

    def do_GET(self):
        # 管理面兜底：任何异常都要回 JSON，不能让连接凭空中断（与工具面同一纪律）
        try:
            if self._cross_origin_denied():
                return
            self._handle_get()
        except Exception as exc:
            try:
                self.send_json({'ok': False, 'error': 'internal-error', 'message': str(exc)}, 500)
            except OSError:
                pass

    def _vault_denied(self):
        """密钥面专用闸门：只允许回环与局域网，隧道来源一律 403。

        隧道那一路是 http 明文（frpc 的 use_encryption 只保护 Mac↔VPS 隧道，
        手机→VPS:16178 是裸 TCP），密钥不走明文链路；要远程取用先在 VPS 上做 TLS 终结。
        """
        peer = self.client_address[0] if self.client_address else ''
        if util.peer_via(peer) != 'tunnel':
            return False
        self.send_json({'ok': False, 'error': 'tunnel-forbidden',
                        'message': '密钥接口只允许局域网内使用，隧道来源已拒绝'}, 403)
        return True

    def _device_denied(self, params=None):
        """管理面统一设备白名单校验：本机回环免校验；局域网/公网来源需清单内标识。
        公网流量由 frpc 拨局域网 IP 转入（见 frpc-mac.toml），来源非回环，自然落入本校验。"""
        peer = self.client_address[0] if self.client_address else ''
        if peer.startswith('127.') or peer in ('::1', '[::1]'):
            return False
        device = self.headers.get('X-Android-ID', '') or (params or {}).get('android_id', [''])[0]
        if files.allowed_device(device):
            return False
        self.send_json({'ok': False, 'error': 'device-not-allowed',
                        'message': '这台设备不在允许清单内，请求已拒绝。本机标识 %s' % (device or '未发送')}, 401)
        return True

    def _stream_logs(self, params):
        """SSE 实时日志流：先补发 tail 行，再按字节增量 tail 文件推送新行。

        相比客户端轮询：新行亚秒级可见、不重复拉整份日志；断开由客户端重连。
        事件格式：data: {"line": 展示行, "detail": 请求输入/输出或 null}\n\n
        心跳是 SSE 注释行（: ping），客户端无需解析。
        """
        try:
            port = int(params.get('port', ['0'])[0])
        except (TypeError, ValueError):
            port = 0
        if not log_port_ok(port):
            self.send_json({'ok': False, 'error': 'bad-request',
                            'message': 'port 必须是服务清单内的端口（或守护控制端口）'}, 400)
            return
        try:
            tail = max(0, min(100, int(params.get('tail', ['20'])[0])))
        except (TypeError, ValueError):
            tail = 20
        path = _log_source_path(port)
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
        self.send_header('Cache-Control', 'no-cache')
        _cors = request_origin(self.headers)
        if _cors:
            self.send_header('Access-Control-Allow-Origin', _cors)
            self.send_header('Vary', 'Origin')
        self.send_header('Connection', 'close')
        self.end_headers()
        self.close_connection = True

        def emit(payload):
            self.wfile.write(b'data: ' + json.dumps(payload, ensure_ascii=False).encode('utf-8') + b'\n\n')
            self.wfile.flush()

        try:
            # 客户端僵死时写超时抛错，线程得以退出，不随连接泄漏。
            self.connection.settimeout(60)
            if tail:
                for dis, det in service_log_pairs(_log_entries(port))[-tail:]:
                    emit({'line': dis, 'detail': det})
            self.wfile.write(b': connected\n\n')
            self.wfile.flush()
            offset = path.stat().st_size if path.exists() else 0
            last_beat = time.monotonic()
            while True:
                now = time.monotonic()
                if now - last_beat >= LOG_STREAM_HEARTBEAT:
                    self.wfile.write(b': ping\n\n')
                    self.wfile.flush()
                    last_beat = now
                try:
                    size = path.stat().st_size
                except OSError:
                    size = offset
                if size < offset:  # 文件被截断重建：跳过旧内容，避免整段重放
                    offset = size
                if size > offset:
                    with path.open('rb') as fh:
                        fh.seek(offset)
                        chunk = fh.read(size - offset)
                    nl = chunk.rfind(b'\n')
                    if nl >= 0:  # 只消费完整行，半行留到下一轮
                        fresh = chunk[:nl + 1]
                        if port == config.TUNNEL_LOG_PORT:
                            raw = util.strip_ansi(fresh.decode('utf-8', errors='replace'))
                            entries = [ln.strip() for ln in raw.splitlines() if ln.strip()]
                        else:
                            entries = chunk_entries(fresh, offset)
                        offset += nl + 1
                        for dis, det in service_log_pairs(entries):
                            emit({'line': dis, 'detail': det})
                time.sleep(LOG_STREAM_TICK)
        except (OSError, ValueError):
            pass  # 客户端断开/写超时：正常结束流

    def _bridge_rid(self):
        """聊天接口的请求号：带 X-Request-Id 就沿用，非法也照常出流（管理面不靠它拒人）。"""
        from . import tools as toolplane
        try:
            return toolplane.request_id(self.headers)
        except toolplane.ToolError:
            return toolplane.new_request_id()

    def _bridge_sessions(self, params):
        """Bridge 最近会话列表（经聊天桥读会话）：Envelope 回包；桥不可达或读取失败 502 BRIDGE_SESSIONS_FAILED。"""
        from . import bridge, tools as toolplane
        rid = self._bridge_rid()
        try:
            limit = max(1, min(200, int(params.get('limit', ['50'])[0])))
        except (TypeError, ValueError):
            limit = 50
        try:
            sessions = bridge.list_sessions(limit=limit)
        except Exception as exc:
            self.send_json(toolplane.fail(
                'GET /api/v1/bridge/sessions', rid,
                toolplane.ToolError('BRIDGE_SESSIONS_FAILED', str(exc) or exc.__class__.__name__, 502)), 502)
            return
        # 只管会话的名字与时间：working/state 不在这里（那是事件流的职责，
        # App 从 GET /api/v1/bridge/events 实时拿，避免二手快照的滞后与谎言）。
        # 上下文水位：tokens 由桥折算，窗口先取 serve 实时目录（limit.context）、
        # 再用守护模型库兜底——都没有则不带 contextPct，端上画不了水位就保持原样；
        # compactThreshold：App 端「压缩上下文」入口阈值，10%（2026-11-11 用户定）；
        # OpenCode 自动压缩仍在窗口 85% 触发，与此无关。
        windows = {}
        try:
            windows.update(bridge.model_windows())
        except Exception:  # noqa: BLE001 — serve 目录拿不到就走模型库兜底
            pass
        try:
            from . import model_store
            for m in model_store.list_models():
                windows.setdefault((m.get('provider'), m.get('id')), m.get('contextWindow'))
        except Exception:  # noqa: BLE001 — 模型库读不到只是水位缺省，列表照回
            pass
        for s in sessions:
            ctx = s.get('context') or {}
            window = windows.get((ctx.get('providerId'), ctx.get('modelId')))
            if s.get('compacted'):
                # 压缩完成到下一轮 assistant 消息之间：serve 里没有任何消息带压缩后的真实用量，
                # 照旧读只会显示压缩前的旧百分比（用户 2026-11-11 报"压完还占四十几"）。
                # 这段空窗按 0 显示（水位空、压缩入口收起），下一轮一到就回真实值。
                s['contextPct'] = 0
                continue
            if window and ctx.get('tokens'):
                s['contextPct'] = min(100, round(ctx['tokens'] * 100 / window))
        self.send_json(toolplane.envelope('GET /api/v1/bridge/sessions', rid,
                                          {'sessions': sessions, 'compactThreshold': 10}))

    def _bridge_session(self, params):
        """Bridge 单会话历史：id 必填；缺 id 400、会话不存在 404 NOT_FOUND、桥读取失败 502。"""
        from . import bridge, tools as toolplane
        rid = self._bridge_rid()
        sid = (params.get('id', [''])[0] or '').strip()
        if not sid:
            self.send_json(toolplane.fail(
                'GET /api/v1/bridge/session', rid,
                toolplane.ToolError('INVALID_REQUEST', '缺少 id（会话 id 见 GET /api/v1/bridge/sessions）',
                                    400)), 400)
            return
        try:
            limit = max(1, min(500, int(params.get('limit', ['200'])[0])))
        except (TypeError, ValueError):
            limit = 200
        # rounds=N：只回最近 N 轮（按用户提问切轮），配合 totalMessages 告知还差多少
        try:
            rounds = int(params.get('rounds', [''])[0])
            if rounds < 1:
                rounds = 0
        except (TypeError, ValueError):
            rounds = 0
        # roundPage=k（k>=1）：再往前翻的轮页——page1=倒数第 rounds+1..2*rounds 轮，
        # 端上「加载更早」按钮按页翻更早历史用（2026-11-08）
        try:
            round_page = max(0, int(params.get('roundPage', ['0'])[0]))
        except (TypeError, ValueError):
            round_page = 0
        try:
            data = bridge.get_session(sid, limit=limit, rounds=rounds or None, round_page=round_page,
                                      keep_running=params.get('keepRunning', [''])[0] in ('1', 'true'))
        except Exception as exc:
            self.send_json(toolplane.fail(
                'GET /api/v1/bridge/session', rid,
                toolplane.ToolError('BRIDGE_SESSION_FAILED', str(exc) or exc.__class__.__name__, 502)), 502)
            return
        if data is None:
            self.send_json(toolplane.fail(
                'GET /api/v1/bridge/session', rid,
                toolplane.ToolError('NOT_FOUND', f'会话不存在: {sid}', 404)), 404)
            return
        self.send_json(toolplane.envelope('GET /api/v1/bridge/session', rid, data))

    def _bridge_models(self):
        """Bridge 可用模型清单：经桥问 opencode serve 的已配置供应商；失败 502 BRIDGE_MODELS_FAILED。"""
        from . import bridge, tools as toolplane
        rid = self._bridge_rid()
        try:
            out = bridge.models()
        except Exception as exc:
            self.send_json(toolplane.fail(
                'GET /api/v1/bridge/models', rid,
                toolplane.ToolError('BRIDGE_MODELS_FAILED', str(exc) or exc.__class__.__name__, 502)), 502)
            return
        self.send_json(toolplane.envelope('GET /api/v1/bridge/models', rid, {'models': out}))

    def _stream_bridge_sse(self, events):
        """Bridge 事件流统一 SSE 出口：`: ok` 起手，ping 写注释行，其余逐条 event/data。

        事件源由调用方给（生成器）：events 逐项 (event, data)，ping 项写注释行心跳。
        """
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
        self.send_header('Cache-Control', 'no-cache')
        _cors = request_origin(self.headers)
        if _cors:
            self.send_header('Access-Control-Allow-Origin', _cors)
            self.send_header('Vary', 'Origin')
        self.send_header('Connection', 'close')
        self.end_headers()
        self.close_connection = True
        try:
            # 立刻回一字节：桥启动、切会话可能要几秒，别让手机连接干等被网络层掐掉
            self.wfile.write(b': ok\n\n')
            self.wfile.flush()
        except OSError:
            return

        def emit(event, payload):
            self.wfile.write(f'event: {event}\n'.encode('utf-8') + b'data: '
                             + json.dumps(payload, ensure_ascii=False).encode('utf-8') + b'\n\n')
            self.wfile.flush()

        try:
            # 客户端僵死时写超时抛错，线程得以退出，不随连接泄漏（与日志流同一纪律）。
            self.connection.settimeout(120)
            for event, data in events:
                if event == 'ping':
                    self.wfile.write(b': ping\n\n')
                    self.wfile.flush()
                else:
                    emit(event, data)
        except (OSError, ValueError):
            pass  # 客户端断开/写超时：正常结束流（轮次本体不受影响）
        except Exception as exc:
            # 桥失败等异常必须转成 error 事件回给端上；让它穿透到外层会拿 500 往
            # 已发送头的 SSE 连接里写，连接被直接掐断，手机只能看到"连接中断"没有原因。
            # 文案统一走 bridge.friendly_error：端上只显示人话，原始报文留在 detail 里排查。
            try:
                from . import bridge
                emit('error', {'message': bridge.friendly_error(str(exc) or exc.__class__.__name__),
                               'detail': str(exc)})
            except (OSError, ImportError):
                pass

    def _stream_bridge_events(self):
        """GET /api/v1/bridge/events 全量事件流：serve /event 原样转发（text/event-stream）。

        端上实时-状态同步的数据源：busy/idle/deleted 翻状态、message/question 系列
        做展示。守护零加工（单一真相源就是 serve），断开后轮次照跑、重连不在契约内
        （端上重开一条即可）。
        """
        import queue
        from . import bridge
        q = bridge.watch_events()

        def events():
            try:
                while True:
                    try:
                        item = q.get(timeout=5)
                    except queue.Empty:
                        yield ('ping', {})
                        continue
                    if item is None:
                        yield ('error', {'message': bridge.friendly_error('bridge 进程已退出')})
                        return
                    yield ('raw', item)
            finally:
                bridge.unwatch_events(q)
        self._stream_bridge_sse(events())

    def _stream_chat_events(self, params):
        """GET /api/v1/chat/events：聊天域事件流（契约见 guard/chat_contract.py）。

        `?since=<seq>` 从环形缓冲续传，比缓冲最旧一条还旧就回一条 resync 让端上重建，
        不去猜断线间隙里发生了什么。事件名固定 chat，data 是域事件 JSON。
        """
        import queue
        from . import chat_contract
        since = None
        raw_since = (params.get('since') or [None])[0]
        if raw_since not in (None, ''):
            try:
                since = int(raw_since)
            except (TypeError, ValueError):
                since = None
        h = chat_contract.hub()
        sub, replay, resync = h.subscribe(since)

        def events():
            try:
                if resync:
                    yield ('chat', {'contractVersion': chat_contract.CONTRACT_VERSION,
                                   'type': 'resync', 'reason': 'since-too-old'})
                for ev in replay:
                    yield ('chat', ev)
                while True:
                    try:
                        item = sub.get(timeout=15)
                    except queue.Empty:
                        yield ('ping', {})
                        continue
                    yield ('chat', item)
            finally:
                h.unsubscribe(sub)
        self._stream_bridge_sse(events())

    def _chat_snapshot(self):
        """GET /api/v1/chat/snapshot：此刻每个会话的真状态 + 序号（端上重建本地状态的唯一依据）。"""
        from . import chat_contract, tools as toolplane
        rid = self._bridge_rid()
        self.send_json(toolplane.envelope('GET /api/v1/chat/snapshot', rid,
                                          chat_contract.hub().snapshot()))

    def _handle_voice_generate(self, body):
        """音色试听：管理面只做参数校验与错误映射，合成在 voice_tts（本机 CLI，全局一把锁）。
        同步等跑完：短句 10-30 秒，客户端读超时要给足（清单里已注明 120 秒）。"""
        from . import voice_tts
        try:
            params = voice_tts.validate(body if body is not None else {})
        except ValueError as exc:
            self.send_json({'ok': False, 'error': 'bad-request', 'message': str(exc)}, 400)
            return
        result = voice_tts.generate(params)
        if result.get('ok'):
            self.send_json(result)
        elif result.get('error') == 'busy':
            self.send_json(result, 409)
        else:
            self.send_json(result, 502)

    def _handle_voice_stop(self):
        """停止播放：局域网让音箱退出投播（Stop + 顶掉当前项）并杀本机 afplay；幂等，没在播也回 ok。"""
        from . import morning_audio
        self.send_json(morning_audio.stop_playback())

    def _handle_script_audio(self, action, body):
        """TTS 逐句音频的写入口：text 换文案 / sentence 单句合成 / generate-all 批量补齐 / stop 停批量。

        错误映射固定三档：参数不合法 400、合成撞锁 409、合成失败 502；成功一律回最新整包 payload。
        """
        from . import script_audio
        try:
            if action == 'text':
                if not isinstance(body, dict) or not isinstance(body.get('text'), str) \
                        or not body['text'].strip():
                    raise ValueError('请求体要是一段 JSON：{"text": "整篇朗读文案", "title": 可选}')
                result = script_audio.set_text(body['text'], title=body.get('title'))
            elif action == 'sentence':
                if not isinstance(body, dict):
                    raise ValueError('请求体要是一段 JSON：{"id": 句子id, 可选 text/voice/instruct/speed}')
                sid, overrides = script_audio.validate_overrides(body)
                result = script_audio.synth_sentence(sid, overrides)
            elif action == 'insert':
                if not isinstance(body, dict) or not isinstance(body.get('text'), str) \
                        or not body['text'].strip():
                    raise ValueError('请求体要是一段 JSON：{"afterId": 句子id（0=插到最前）, "text": "要插入的文案"}')
                result = script_audio.insert_sentence(body.get('afterId', 0), body['text'])
            elif action == 'delete':
                if not isinstance(body, dict):
                    raise ValueError('请求体要是一段 JSON：{"id": 要删除的句子id}')
                result = script_audio.delete_sentence(body.get('id'))
            elif action == 'export':
                result = script_audio.export_audio()
            elif action == 'tone':
                if not isinstance(body, dict) or not isinstance(body.get('tone'), str):
                    raise ValueError('请求体要是一段 JSON：{"tone": "总体基调文本（对每一句生效）", "regenerate": 可选 true=立刻全部重合成}')
                result = script_audio.set_tone(body['tone'], regenerate=bool(body.get('regenerate')),
                                               voice=body.get('voice'))
            elif action == 'generate-all':
                result = {'ok': True, 'job': script_audio.start_generate_all(
                    force=bool(body.get('all')) if isinstance(body, dict) else False)}
            else:  # stop
                result = {'ok': True, 'job': script_audio.stop_generate_all()}
        except script_audio.BusyError as exc:
            self.send_json({'ok': False, 'error': 'busy', 'message': str(exc)}, 409)
            return
        except ValueError as exc:
            self.send_json({'ok': False, 'error': 'bad-request', 'message': str(exc)}, 400)
            return
        except Exception as exc:  # noqa: BLE001 — 合成失败原样回给调用方
            self.send_json({'ok': False, 'error': 'tts-failed', 'message': str(exc)[:200]}, 502)
            return
        self.send_json(result)

    def _handle_get(self):
        self.record_api_call()
        parsed = urllib.parse.urlparse(self.path)
        self._req_in = {'query': dict(urllib.parse.parse_qs(parsed.query))}
        self._target_port = None
        if parsed.path.startswith('/h5/'):
            # H5 插件壳先于设备校验返回：壳里没有任何数据（数据接口照旧走白名单），
            # 而页面子资源（js/css）由 WebView 自动请求、带不上设备标识。
            self._send_h5(parsed.path)
            return
        if parsed.path.startswith('/dl/'):
            # 安装包下载同样先于设备校验：手机点链接就能下，没有业务数据可泄露。
            self._send_dl(parsed.path)
            return
        if self._device_denied(urllib.parse.parse_qs(parsed.query)):
            return
        if parsed.path == '/api/v1/api/top':
            q = urllib.parse.parse_qs(parsed.query)
            try:
                limit = int((q.get('limit', ['3'])[0] or '3'))
            except ValueError:
                limit = 3
            self.send_json(_api_top_payload(limit))
            return
        if parsed.path == '/api/v1/api-docs':
            self.send_json(_api_docs_payload())
            return
        if parsed.path == '/api/v1/api-docs/md':
            # 接口文档正文：静态 md 切片（2026-11-15 用户定：文档一律静态文件，改内容不重装 App）。
            # 带 module 取整篇，带 method+path 取单条；都不给就只回模块清单。
            from . import api_doc_md as _doc_md
            q = urllib.parse.parse_qs(parsed.query)
            module = (q.get('module', [''])[0] or '').strip()
            method = (q.get('method', [''])[0] or '').strip()
            path = (q.get('path', [''])[0] or '').strip()
            if module:
                text = _doc_md.module_md(module)
                if text is None:
                    self.send_json({'ok': False, 'error': 'not-found',
                                    'message': f'没有这个模块：{module}'}, 404)
                    return
                self.send_json({'ok': True, 'module': module, 'markdown': text})
                return
            if method and path:
                hit = _doc_md.route_md(method, path)
                if hit is None:
                    self.send_json({'ok': False, 'error': 'not-found',
                                    'message': '静态文档里没有这条接口'}, 404)
                    return
                self.send_json({'ok': True, 'method': method.upper(), 'path': path, **hit})
                return
            self.send_json({'ok': True, 'modules': _doc_md.module_names()})
            return
        if parsed.path == '/api/v1/tools':
            self.send_json({'ok': True, 'tools': tool_manifest.tools()})
            return
        if parsed.path == '/api/v1/h5/tools':
            m = h5_assets.manifest()
            self.send_json({'ok': True, 'items': m['items'], 'shared': m['shared']})
            return
        if parsed.path == '/api/v1/browser/bookmarks':
            from . import browser
            self.send_json(browser.bookmarks())
            return
        if parsed.path == '/api/v1/browser/storage':
            if self._vault_denied():
                return
            from . import browser
            origin = urllib.parse.parse_qs(parsed.query).get('origin', [''])[0]
            try:
                self.send_json(browser.storage_get(origin))
            except browser.BrowserError as exc:
                self.send_json({'ok': False, 'error': exc.code, 'message': exc.message}, exc.status)
            return
        if parsed.path == '/api/v1/browser/cookies':
            if self._vault_denied():
                return
            from . import browser
            host = urllib.parse.parse_qs(parsed.query).get('host', [''])[0]
            try:
                self.send_json(browser.cookies_get(host))
            except browser.BrowserError as exc:
                self.send_json({'ok': False, 'error': exc.code, 'message': exc.message}, exc.status)
            return
        if parsed.path == '/api/v1/vault/items':
            if self._vault_denied():
                return
            from . import tools as _tools
            self.send_json(_tools.vault_items())
            return
        if parsed.path == '/api/v1/stocks/quotes':
            # AI/脚本取价的数据源：清单里 group=stocks 的个股，现价 + 当日涨跌（App 已无股票入口）。
            # 走腾讯批量接口一条请求拿全部（实测 0.15 秒），带 5 秒缓存防连点打爆上游；
            # ?refresh=1 跳过缓存实拿最新价。
            q = urllib.parse.parse_qs(parsed.query)
            force = (q.get('refresh', [''])[0] or '').strip() in ('1', 'true', 'yes')
            self.send_json(stock_quote.quotes(force=force))
            return
        if parsed.path == '/api/v1/h5/pull':
            plugin = urllib.parse.parse_qs(parsed.query).get('plugin', [''])[0]
            data, count = h5_assets.bundle(plugin)
            if data is None:
                self.send_json({'ok': False, 'error': 'plugin-not-found', 'plugin': plugin,
                                'message': '没有这个扩展工具，或它的资源目录不在位'}, 404)
                return
            # 包体是内存里现打的 zip，服务器侧不落中间文件
            self.send_bytes(data, 'application/zip', attachment_name=f'{plugin}.zip',
                            extra_headers={'X-Bundle-Files': str(count)})
            return
        if parsed.path in (config.WELL_KNOWN_PATH, *config.WELL_KNOWN_COMPAT_PATHS, '/api/v1/discovery'):
            service = urllib.parse.parse_qs(parsed.query).get('service', ['gateway'])[0].lower()
            if service == 'harness':
                service = 'gateway'   # 旧别名：harness 指的就是守护网关自身
            if service not in ('gateway', 'practice'):
                self.send_json({'ok': False, 'error': 'unsupported-service', 'service': service}, 400)
                return
            if service == 'practice':
                host = snapshot.lan_address()
                port = config.PRACTICE_PORT
                routes = []
                if host:
                    routes.append({'name': 'lan', 'baseUrl': f'http://{host}:{port}', 'transport': 'lan', 'priority': 10, 'healthy': False})
                # 公网入口实际由 frpc 的 13981 → 19531 提供；健康状态不能复用本机健康结果。
                tunnel_base = f'http://{config.FRP_SERVER_HOST}:{config.PRACTICE_TUNNEL_PORT}'
                routes.append({'name': 'frp', 'baseUrl': tunnel_base, 'transport': 'frp', 'priority': 20, 'healthy': False})
                # 两条路由并发探测：公网路由挂时要吃满 1.5s 超时，串行会把 /discovery 拖慢一倍。
                probed = health.probe_all([
                    ('practice', (lambda: health.healthy(f'http://127.0.0.1:{port}/api/v1/health')) if host else None),
                    ('frp', lambda: health.healthy(f'{tunnel_base}/api/v1/health')),
                ])
                for route in routes:
                    if route['name'] == 'lan':
                        route['healthy'] = probed.get('practice') is True
                    else:
                        route['healthy'] = probed.get('frp') is True
                self.send_json({'schema': 'guard.discovery.v1', 'service': 'practice', 'routes': routes, 'port': port})
            else:
                self.send_json(snapshot.daemon_discovery())
        elif parsed.path == '/api/v1/documents':
            # 「文档」页的文件板块清单（AI 资产目录 Document/*.md；接口板块不在这里）
            self.send_json(documents.sections())
        elif parsed.path.startswith('/api/v1/documents/'):
            doc_id = urllib.parse.unquote(parsed.path[len('/api/v1/documents/'):])
            try:
                self.send_json(documents.read(doc_id))
            except ValueError as exc:
                reason = str(exc)
                code = 404 if reason == 'not-found' else 400
                self.send_json({'ok': False, 'error': reason,
                                'message': {'bad-id': '板块 id 不合法',
                                            'not-found': '没有这个文档板块',
                                            'too-large': '文档超过 512 KB'}.get(reason, reason)}, code)
        elif parsed.path == '/api/v1/overview':
            # 首页收起态摘要：只报服务/设备存活计数，不跑健康探测、不读进程清单
            self.send_json(snapshot.overview())
        elif parsed.path in ('/api/v1/logs', '/logs'):
            params = urllib.parse.parse_qs(parsed.query)
            port = params.get('port', [None])[0]
            try:
                limit = max(1, min(100, int(params.get('limit', ['20'])[0])))
            except (TypeError, ValueError):
                limit = 20
            lines = []
            total = 0
            before = 0
            start = 0
            # details 必须与其余字段一并预初始化：读日志文件抛 OSError 时只留 lines 为空
            # 曾是假象——details 从未赋值，末尾 send_json 引用它直接 NameError 变 500
            # （日志文件被轮转/首启未生成即可触发，2026-09-14 审计）。
            details = []
            if log_port_ok(port):
                try:
                    # 隧道（10585）读 frpc 运行日志；其余（含守护 8888）读接口日志尾部窗口。
                    pairs = service_log_pairs(_log_entries(int(port)))
                    total = len(pairs)
                    try:
                        before = int(params.get('before', [str(total)])[0])
                    except (TypeError, ValueError):
                        before = total
                    before = max(0, min(total, before))
                    start = max(0, before - limit)
                    sel = pairs[start:before]
                    lines = [p[0] for p in sel]
                    details = [p[1] for p in sel]
                except OSError:
                    pass
            else:
                before = 0
                start = 0
                details = []
            self.send_json({'ok': True, 'port': int(port) if port and port.isdigit() else None,
                            'lines': lines, 'details': details, 'total': total, 'before': before,
                            'nextBefore': start if start > 0 else None,
                            'hasEarlier': start > 0})
        elif parsed.path == '/api/v1/logs/detail':
            # 接口详情按需查询：只有点开某一行才拉这条记录的完整输入/输出。
            # n 是日志文件里的原始行号（日志只追加，行号稳定）。
            params = urllib.parse.parse_qs(parsed.query)
            port = params.get('port', [None])[0]
            try:
                n = int(params.get('n', ['-1'])[0])
            except (TypeError, ValueError):
                n = -1
            detail = None
            # n 是列表报文里的定位串：该行在日志文件中的字节偏移（旧版是行号，行号会漂移）。
            if log_port_ok(port) and n >= 0 and int(port) != config.TUNNEL_LOG_PORT:
                line = util.read_line_at(_log_source_path(int(port)), n)
                rec = util.parse_api_record(line) if line else None
                if rec:
                    detail = {'m': rec.get('m'), 'path': rec.get('p'),
                              'in': rec.get('in'), 'status': rec.get('status'),
                              'out': rec.get('out'), 't': rec.get('t'),
                              'via': rec.get('via')}
            self.send_json({'ok': detail is not None, 'detail': detail})
        elif parsed.path == '/api/v1/logs/stream':
            self._stream_logs(urllib.parse.parse_qs(parsed.query))
        elif parsed.path in ('/api/v1/tunnel/quota',):
            self.send_json(frp88.tunnel_quota())
        elif parsed.path in ('/api/v1/tunnel/overview',):
            force = urllib.parse.parse_qs(parsed.query).get('refresh', ['0'])[0] in ('1', 'true', 'yes')
            self.send_json(frp88.tunnel_overview(force=force))
        elif parsed.path == '/api/v1/providers/credentials':
            # 额度页密钥仓库：App 首次进页面取一次，之后各家供应商接口由手机自己直连（守护不再代跑、不再缓存）
            self.send_json(snapshot.provider_credentials())
        elif parsed.path == '/api/v1/quota/baseline':
            # b.ai 今日消耗的差值基准（当天 0 点那一班记的余额）；今天还没有基线时 date/credits 为 null
            self.send_json(bai_quota.baseline())
        elif parsed.path == '/api/v1/repair/models':
            try:
                self.send_json(repair.models())
            except Exception as exc:
                self.send_json({'ok': False, 'error': 'repair-models-unavailable', 'message': str(exc)}, 502)
        elif parsed.path == '/api/v1/models':
            try:
                self.send_json(model_catalog.list_models())
            except Exception as exc:
                self.send_json({'ok': False, 'error': 'models-unavailable', 'message': str(exc)}, 502)
        elif parsed.path == '/api/v1/mac/processes':
            self.send_json({'ok': True, 'processes': snapshot.mac_processes(), 'apps': snapshot.mac_apps(), 'updatedAt': util.now_iso_utc()})
        elif parsed.path == '/api/v1/files/raw':
            # 原样字节流（分享/下载用）：鉴权已在 _handle_get 顶部 _device_denied 统一做完
            params = urllib.parse.parse_qs(parsed.query)
            target = files.resolve(params.get('path', [''])[0])
            if not target.is_file():
                self.send_json({'ok': False, 'error': 'not-a-file',
                                'message': '这个位置不是可读的文件', 'path': str(target)}, 404)
                return
            ctype = mimetypes.guess_type(target.name)[0] or 'application/octet-stream'
            self.send_file(str(target), content_type=ctype, attachment_name=target.name)
        elif parsed.path in ('/api/v1/files', '/api/v1/files/content',
                             '/api/v1/files/zip-list', '/api/v1/files/zip-entry'):
            params = urllib.parse.parse_qs(parsed.query)
            device = self.headers.get('X-Android-ID', '') or params.get('android_id', [''])[0]
            if not files.allowed_device(device):
                self.send_json({'ok': False, 'error': 'device-not-allowed',
                                'message': '这台设备不在允许清单内，文件浏览已拒绝。本机标识 %s' % (device or '未发送')}, 401)
                return
            if parsed.path == '/api/v1/files':
                payload = files.list_dir(
                    params.get('path', [''])[0],
                    show_hidden=params.get('hidden', ['0'])[0] in ('1', 'true', 'yes'),
                    limit=files.int_param(params, 'limit', files.MAX_ENTRIES, 1, files.MAX_ENTRIES))
            elif parsed.path == '/api/v1/files/content':
                payload = files.read_file(
                    params.get('path', [''])[0],
                    limit=files.int_param(params, 'limit', files.MAX_TEXT_BYTES, 1, files.MAX_TEXT_BYTES))
            elif parsed.path == '/api/v1/files/zip-list':
                payload = files.zip_list(params.get('path', [''])[0])
            else:
                payload = files.zip_read_entry(
                    params.get('path', [''])[0], params.get('entry', [''])[0],
                    limit=files.int_param(params, 'limit', files.MAX_TEXT_BYTES, 1, files.MAX_TEXT_BYTES))
            self.send_json(payload, 200 if payload.get('ok') else files.status_for(payload.get('error')))
        elif parsed.path in ('/api/v1/apks', '/api/v1/apk'):
            # 安装包分发：所有 PROJECTS 里登记的 Android 项目，经 _device_denied 统一校验。
            # （回环免校验，隧道/局域网来源需 X-Android-ID 白名单）
            from . import tools as _tools
            params = urllib.parse.parse_qs(parsed.query)
            if parsed.path == '/api/v1/apks':
                items = []
                for key, proj in _tools.PROJECTS.items():
                    apk_rel = proj.get('apk')
                    if not apk_rel:
                        continue
                    p = pathlib.Path(proj['root'], apk_rel)
                    try:
                        st = p.stat()
                    except OSError:
                        continue
                    items.append({
                        'key': key, 'name': proj.get('name', key),
                        'packageName': proj.get('packageName'),
                        'path': apk_rel, 'size': st.st_size,
                        'mtime': int(st.st_mtime),
                    })
                self.send_json({'ok': True, 'items': items})
            else:
                project = params.get('project', [''])[0]
                if not project or project not in _tools.PROJECTS:
                    self.send_json({'ok': False, 'error': 'unknown-project',
                                    'message': 'project 必须是已登记的 Android 项目名。可选：'
                                    + ', '.join(k for k, v in _tools.PROJECTS.items() if v.get('apk'))}, 400)
                    return
                proj = _tools.PROJECTS[project]
                apk_path = pathlib.Path(proj['root'], proj['apk'])
                attachment = (f"{proj.get('packageName', 'app')}-debug.apk")
                self.send_file(str(apk_path),
                               content_type='application/vnd.android.package-archive',
                               attachment_name=attachment)
        elif parsed.path == '/api/v1/voice/audio':
            # 音色试听回播：按 generate 回包的文件名流式回传 wav（与 /api/v1/apk 同一 send_file 模式）
            from . import voice_tts
            params = urllib.parse.parse_qs(parsed.query)
            name = params.get('name', [''])[0]
            path = voice_tts.audio_path(name)
            if path is None:
                self.send_json({'ok': False, 'error': 'not-found',
                                'message': '音频不存在或文件名不合法，先调 POST /api/v1/voice/generate 合成'}, 404)
            else:
                self.send_file(str(path), content_type='audio/wav', attachment_name=name)
        elif parsed.path == '/api/v1/script-audio':
            # TTS 逐句音频：整份状态（句子、时间轴、整轨、批量任务进度），只读本地文件
            from . import script_audio
            self.send_json(script_audio.payload())
        elif parsed.path == '/api/v1/script-audio/file':
            # 按文件名回传本目录音频（sNNN.wav / combined.wav / combined.mp3），同一 send_file 模式
            from . import script_audio
            params = urllib.parse.parse_qs(parsed.query)
            name = params.get('name', [''])[0]
            path = script_audio.audio_file(name)
            if path is None:
                self.send_json({'ok': False, 'error': 'not-found',
                                'message': '音频不存在或文件名不合法，url 见 GET /api/v1/script-audio 回包'}, 404)
            else:
                self.send_file(str(path),
                               content_type='audio/mpeg' if name.endswith('.mp3') else 'audio/wav',
                               attachment_name=name)
        elif parsed.path == '/api/v1/schedule/tasks':
            # 定时任务清单（守护 App「定时任务」页）：只读排班与持久运行记录，绝不打上游
            self.send_json(schedule.tasks_payload())
        elif _sched_detail_re.fullmatch(parsed.path):
            # 单个任务的执行情况：排班状态 + 最近运行流水（守护 App 点进任务卡看的那一屏）
            job_id = _sched_detail_re.fullmatch(parsed.path).group(1)
            detail = schedule.task_detail(job_id)
            if detail is None:
                self.send_json({'ok': False, 'error': 'unknown-task',
                                'message': f'没有这个定时任务：{job_id}，可选 id 见 GET /api/v1/schedule/tasks'}, 404)
            else:
                self.send_json(detail)
        elif parsed.path == '/api/v1/websearch/status':
            # 联网搜索上游自述（版本/能力/生效引擎与模式）：用来区分"站点没结果"
            # 和"服务没起"，别让端上把上游没起来渲染成"搜索失败"。
            from . import websearch
            try:
                self.send_json({'ok': True, 'data': websearch.status()})
            except websearch.WebSearchError as exc:
                self.send_json({'ok': False, 'error': f'search_{exc.code}',
                                'message': exc.message,
                                'port': config.WEBSEARCH_PORT},
                               503 if exc.code in ('upstream_unreachable', 'upstream_not_ready',
                                                   'start_failed') else 502)
        elif parsed.path == '/api/v1/bridge/sessions':
            # Bridge 会话列表（守护 App 聊天页历史区）：经聊天桥只读会话，绝不写
            self._bridge_sessions(urllib.parse.parse_qs(parsed.query))
        elif parsed.path == '/api/v1/bridge/session':
            self._bridge_session(urllib.parse.parse_qs(parsed.query))
        elif parsed.path == '/api/v1/bridge/models':
            self._bridge_models()
        elif parsed.path == '/api/v1/bridge/model':
            from . import bridge, tools as toolplane
            rid = self._bridge_rid()
            self.send_json(toolplane.envelope('GET /api/v1/bridge/model', rid,
                                              {'selection': bridge.get_model_selection()}))
        elif parsed.path == '/api/v1/bridge/events':
            # OpenCode 原生事件流（serve /event 原样转发）：端上状态与实时输出的唯一来源
            self._stream_bridge_events()
        elif parsed.path == '/api/v1/chat/events':
            # 聊天域事件流：守护侧把 serve 事件归类成端无关契约（带 seq，可续传）
            self._stream_chat_events(urllib.parse.parse_qs(parsed.query))
        elif parsed.path == '/api/v1/chat/snapshot':
            self._chat_snapshot()
        elif parsed.path in ('/help', '/api/v1/help'):
            self.send_json(control_help())
        elif parsed.path in ('/', '/status', '/api/status'):
            # '/health' 别名已摘除：经 8888 网关时 /health 一律是工具面心跳（GatewayHandler
            # 先截），管理面再保留同名分支只会造成"同一路径两种语义"的死码（2026-09-14 审计）。
            # 设备卡数据随请求头走：X-Android-ID 命中已知令牌的设备标 self（本机），
            # 并把收到的令牌原样回显（androidId），App 侧可核对实际在用的身份。
            self.send_json(snapshot.snapshot(android_id=self.headers.get('X-Android-ID', '')))
        else:
            self.send_json({'ok': False, 'error': 'not-found'}, 404)

    def _send_h5(self, path):
        """H5 扩展插件静态托管：/h5/<插件>/<文件> → config.H5_ROOT 下对应文件。

        页面壳本身不含任何数据（数据全部由页面 JS 现调 /api/v1/* 接口，那边照旧走
        设备白名单），所以这里不校验设备；跨站已由 do_GET 顶部的来源闸门挡住
        （只有回环/局域网/隧道来源的页面能发请求）。目录穿越一律拒绝。
        """
        self._send_static(path, '/h5/', config.H5_ROOT, attachment=False)

    def _send_dl(self, path):
        """安装包静态托管：/dl/<文件名> → config.DL_ROOT 下对应文件。

        同样免设备鉴权（目录里只有构建产物，没有业务数据）；目录穿越一律拒绝。
        按附件下发，手机浏览器点链接就进下载而不是在页面里打开。
        """
        self._send_static(path, '/dl/', config.DL_ROOT, attachment=True)

    def _send_static(self, path, prefix, root, attachment=False):
        """静态目录托管：<prefix><相对路径> → root 下对应文件；两个公开目录共用这一份实现。"""
        rel = urllib.parse.unquote(path[len(prefix):]).strip('/')
        root = pathlib.Path(root).resolve()
        target = (root / rel).resolve() if rel else root
        if root not in target.parents and target != root:
            self.send_json({'ok': False, 'error': 'not-found'}, 404)
            return
        if target.is_dir():
            target = target / 'index.html'
        if not target.is_file():
            self.send_json({'ok': False, 'error': 'not-found'}, 404)
            return
        base_ctype = mimetypes.guess_type(target.name)[0] or 'application/octet-stream'
        ctype = base_ctype
        if ctype.startswith('text/') or ctype.endswith('/javascript') or ctype.endswith('/json'):
            ctype += '; charset=utf-8'
        # 只有二进制产物按附件下发；versions.json 这类文本保持可直接打开（App 也是直接取正文）。
        as_attachment = (attachment and not base_ctype.startswith('text/')
                         and not base_ctype.endswith('/json') and not base_ctype.endswith('/javascript'))
        self.send_file(str(target), content_type=ctype,
                       attachment_name=target.name if as_attachment else None)

    def handle_one_request(self):
        # HTTP/1.1 长连接会复用同一个 handler 实例：每个请求开头清掉上一次的请求体缓存。
        # 不清的话，同一连接上的第二个 POST 会读到第一个 POST 的 body（2026-10-28 实测：
        # 删除会话的 body 串进了随后的 prompt 请求，回 400「text 不能为空」）。
        self.__dict__.pop('_body_cache', None)
        super().handle_one_request()

    def _handle_files_upload(self):
        """POST /api/v1/files/upload：手机分享来的文件按原始字节流落 ~/AI/.tmp/。

        正文不是 JSON，不进 read_json_body；按 Content-Length 流式落盘（128 MB
        以内），避免把大文件整块读进内存。鉴权与其余管理面 POST 一致走 _device_denied。
        """
        params = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        device = self.headers.get('X-Android-ID', '')
        if not files.allowed_device(device):
            self.send_json({'ok': False, 'error': 'device-not-allowed',
                            'message': '这台设备不在允许清单内，文件上传已拒绝。本机标识 %s' % (device or '未发送')}, 401)
            return
        name = urllib.parse.unquote(params.get('name', [''])[0])
        try:
            length = int(self.headers.get('Content-Length', '0') or 0)
        except ValueError:
            self.send_json({'ok': False, 'error': 'bad-request', 'message': 'Content-Length 非法'}, 400)
            return
        if length <= 0:
            self.send_json({'ok': False, 'error': 'bad-request', 'message': '请求体不能为空（要传原始文件字节）'}, 400)
            return
        if length > files.MAX_UPLOAD_BYTES:
            # 超限不把正文留在连接里：关掉这条连接，防止残留字节被下一个请求当请求行解析。
            self.send_json({'ok': False, 'error': 'too-large',
                            'message': '文件超过 %d MB 上限，不接收' % (files.MAX_UPLOAD_BYTES // (1024 * 1024))}, 413)
            self.close_connection = True
            return
        payload = files.store_upload(name, _LimitedBody(self.rfile, length))
        self._req_in = {'name': name, 'bytes': length}
        self.send_json(payload, 200 if payload.get('ok') else files.status_for(payload.get('error')))

    def read_json_body(self, max_bytes=64 * 1024):
        """取 POST 的 JSON 请求体；空、超限或格式错都回 None。读一次并缓存。

        文件保存（/api/v1/files/write）要整篇正文塞进 JSON，上限单独放宽到
        读文件接口同样的 400000 字节（正文 + JSON 转义余量）。
        """
        if hasattr(self, '_body_cache'):
            return self._body_cache
        try:
            length = int(self.headers.get('Content-Length', '0') or 0)
        except ValueError:
            self._body_cache = None
            return None
        if length <= 0:
            self._body_cache = None
            return None
        if length > max_bytes:
            # 超限也不能把正文留在连接里：残留字节会被下一个请求当请求行解析（长连接串包）。
            self._body_cache = None
            try:
                self.rfile.read(length)
            except OSError:
                self.close_connection = True
            return None
        try:
            data = json.loads(self.rfile.read(length).decode('utf-8'))
        except (OSError, UnicodeDecodeError, ValueError):
            self._body_cache = None
            return None
        self._body_cache = data if isinstance(data, dict) else None
        return self._body_cache

    def do_POST(self):
        try:
            if self._cross_origin_denied():
                return
            self._handle_post()
        except Exception as exc:
            try:
                self.send_json({'ok': False, 'error': 'internal-error', 'message': str(exc)}, 500)
            except OSError:
                pass

    def _handle_post(self):
        self.record_api_call()
        # 保存文件要带整篇正文，请求体上限单独放宽；其余 POST 维持原来的小上限
        _post_path = urllib.parse.urlparse(self.path).path.rstrip('/')
        if _post_path == '/api/v1/files/write':
            body_cap = 600 * 1024
        elif _post_path == '/api/v1/vault/item/save':
            # 密钥条目里可能塞多行 SSH 私钥：正文上限 1 MB，JSON 转义后留一倍余量
            body_cap = 2 * 1024 * 1024
        else:
            body_cap = 64 * 1024
        # 手机分享上传：正文是原始二进制（不是 JSON），不进 read_json_body，单独分流处理。
        # 必须按 URL 的纯路径比较——name 走查询参数，self.path 会带着 "?name=…" 尾巴
        if urllib.parse.urlparse(self.path).path.rstrip('/') == '/api/v1/files/upload':
            self._handle_files_upload()
            return
        body = self.read_json_body(body_cap)
        self._req_in = {'body': body} if body is not None else {}
        self._target_port = None
        if self._device_denied():
            return
        # 内置浏览器：书签写操作与「服务端代下」。
        _browser_path = urllib.parse.urlparse(self.path).path.rstrip('/')
        if _browser_path == '/api/v1/browser/bookmarks/save':
            from . import browser
            try:
                self.send_json(browser.bookmark_save(body))
            except browser.BrowserError as exc:
                self.send_json({'ok': False, 'error': exc.code, 'message': exc.message,
                                **exc.extra}, exc.status)
            return
        if _browser_path == '/api/v1/browser/bookmarks/delete':
            from . import browser
            try:
                self.send_json(browser.bookmark_delete(body))
            except browser.BrowserError as exc:
                self.send_json({'ok': False, 'error': exc.code, 'message': exc.message,
                                **exc.extra}, exc.status)
            return
        if _browser_path == '/api/v1/browser/storage':
            if self._vault_denied():
                return
            from . import browser
            try:
                self.send_json(browser.storage_save(body))
            except browser.BrowserError as exc:
                self.send_json({'ok': False, 'error': exc.code, 'message': exc.message,
                                **exc.extra}, exc.status)
            return
        if _browser_path == '/api/v1/browser/cookies':
            # 登录态是凭证：与密钥面同一道隧道闸门
            if self._vault_denied():
                return
            from . import browser
            try:
                self.send_json(browser.cookies_save(body))
            except browser.BrowserError as exc:
                self.send_json({'ok': False, 'error': exc.code, 'message': exc.message,
                                **exc.extra}, exc.status)
            return
        if _browser_path == '/api/v1/browser/download':
            from . import browser
            try:
                self.send_json(browser.download(body))
            except browser.BrowserError as exc:
                self.send_json({'ok': False, 'error': exc.code, 'message': exc.message,
                                **exc.extra}, exc.status)
            return
        # 密钥面：先过隧道闸门（明文链路不收密钥），再按令牌分权。
        if _browser_path.startswith('/api/v1/vault/'):
            if self._vault_denied():
                return
            from . import tools as _tools
            device = self.headers.get('X-Android-ID', '')
            payload = body if isinstance(body, dict) else {}
            payload.setdefault('device', device)
            try:
                if _browser_path == '/api/v1/vault/token':
                    self.send_json(_tools.vault_token(device))
                elif _browser_path == '/api/v1/vault/item':
                    self.send_json(_tools.vault_item_get(payload))
                elif _browser_path == '/api/v1/vault/item/save':
                    self.send_json(_tools.vault_item_save(payload))
                elif _browser_path == '/api/v1/vault/item/delete':
                    self.send_json(_tools.vault_item_delete(payload))
                elif _browser_path == '/api/v1/vault/import':
                    self.send_json(_tools.vault_import(payload))
                else:
                    self.send_json({'ok': False, 'error': 'not-found',
                                    'message': '没有这个密钥接口'}, 404)
            except _tools.ToolError as exc:
                self.send_json({'ok': False, 'error': exc.code, 'message': exc.message,
                                'retryable': exc.retryable}, exc.status)
            return
        # 指尖跟踪：平板把帧推上来（公网走隧道进管理面），同一次响应里带回标记。
        # 这样平板不必反向拉流，也就不需要 adb 链路，人在外面也能用。
        finger_path = self.path.rstrip('/')
        if finger_path in ('/api/v1/websearch/search', '/api/v1/websearch/fetch'):
            # 联网搜索：端上"搜一下/取正文"转给本机回环上游。日志由 websearch 模块
            # 按服务端口落盘（点服务卡看的就是这条流），这里不再重复记一条管理面行。
            from . import websearch
            if not isinstance(body, dict):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体要是一段 JSON：{"q": "搜索词"} 或 {"url": "https://…"}'}, 400)
                return
            try:
                if finger_path == '/api/v1/websearch/search':
                    engines = body.get('engines') or []
                    if isinstance(engines, str):
                        engines = engines.split(',')
                    data = websearch.search(body.get('q') or body.get('query') or '',
                                            limit=body.get('limit'), engines=engines)
                else:
                    data = websearch.fetch(body.get('url') or '',
                                           max_chars=body.get('maxChars'),
                                           render_mode=body.get('renderMode'))
            except websearch.WebSearchError as exc:
                if exc.code in ('bad_request', 'engine_not_allowed', 'validation_failed'):
                    code = 400
                elif exc.code in ('upstream_unreachable', 'upstream_not_ready', 'start_failed'):
                    code = 503
                else:
                    code = 502
                self.send_json({'ok': False, 'error': f'search_{exc.code}', 'message': exc.message}, code)
                return
            self.send_json({'ok': True, 'data': data})
            return
        if finger_path == '/api/v1/bridge/session/delete':
            # 删除会话：管理面只做参数校验与错误映射，真删在 bridge（经桥 DELETE /session/:id）。
            if not isinstance(body, dict) or not isinstance(body.get('id'), str) \
                    or not body['id'].strip():
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体要是一段 JSON：{"id": "会话 id"}'}, 400)
                return
            from . import bridge, tools as toolplane
            rid = self._bridge_rid()
            try:
                payload = bridge.delete_session(body['id'].strip())
            except Exception as exc:
                self.send_json(toolplane.fail(
                    'POST /api/v1/bridge/session/delete', rid,
                    toolplane.ToolError('BRIDGE_DELETE_FAILED', str(exc) or exc.__class__.__name__,
                                        502)), 502)
                return
            self.send_json(toolplane.envelope('POST /api/v1/bridge/session/delete', rid, payload))
            return
        if finger_path == '/api/v1/bridge/session/fork':
            # 会话分叉：管理面只做参数校验与错误映射，真分身在 bridge（serve 原生 /session/:id/fork）。
            if not isinstance(body, dict) or not isinstance(body.get('id'), str) \
                    or not body['id'].strip():
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体要是一段 JSON：{"id": "会话 id"}'}, 400)
                return
            from . import bridge, tools as toolplane
            rid = self._bridge_rid()
            try:
                payload = bridge.fork_session(body['id'].strip())
            except Exception as exc:
                self.send_json(toolplane.fail(
                    'POST /api/v1/bridge/session/fork', rid,
                    toolplane.ToolError('BRIDGE_FORK_FAILED', str(exc) or exc.__class__.__name__,
                                        502)), 502)
                return
            self.send_json(toolplane.envelope('POST /api/v1/bridge/session/fork', rid, payload))
            return
        if finger_path == '/api/v1/bridge/compact':
            # 主动压缩上下文：管理面只做参数校验与错误映射，真压缩在 bridge（serve 原生 /session/:id/compact）。
            if not isinstance(body, dict) or not isinstance(body.get('id'), str) \
                    or not body['id'].strip():
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体要是一段 JSON：{"id": "会话 id"}'}, 400)
                return
            from . import bridge, tools as toolplane
            rid = self._bridge_rid()
            try:
                payload = bridge.compact_session(body['id'].strip())
            except Exception as exc:
                self.send_json(toolplane.fail(
                    'POST /api/v1/bridge/compact', rid,
                    toolplane.ToolError('BRIDGE_COMPACT_FAILED', str(exc) or exc.__class__.__name__,
                                        502)), 502)
                return
            self.send_json(toolplane.envelope('POST /api/v1/bridge/compact', rid, payload))
            return
        if finger_path == '/api/v1/bridge/model':
            # 记录用户当前聊天模型选择：App 模型页换模型时推一次；
            # 提炼等定时任务按它执行（GET /api/v1/bridge/model 可读回）。
            if not isinstance(body, dict) or not isinstance(body.get('provider'), str) \
                    or not isinstance(body.get('model'), str) \
                    or not body['provider'].strip() or not body['model'].strip():
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体要是一段 JSON：{"provider": "供应商 id", "model": "模型 id"}'
                                           '（两者非空，见 GET /api/v1/models）'}, 400)
                return
            from . import bridge, tools as toolplane
            rid = self._bridge_rid()
            bridge.set_model_selection(body['provider'].strip(), body['model'].strip())
            self.send_json(toolplane.envelope(
                'POST /api/v1/bridge/model', rid,
                {'provider': body['provider'].strip(), 'model': body['model'].strip()}))
            return
        if finger_path == '/api/v1/bridge/abort':
            # 打断进行中的轮次：参数校验在管理面，真打断在 bridge（经桥向 opencode serve 发 abort）。
            # 幂等：没有进行中的轮次也回 200（aborted=false）。
            if not isinstance(body, dict):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体要是一段 JSON，可选 sessionId'}, 400)
                return
            session_id = body.get('sessionId') or ''
            if not isinstance(session_id, str):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': 'sessionId 必须是字符串'}, 400)
                return
            from . import bridge, tools as toolplane
            rid = self._bridge_rid()
            try:
                payload = bridge.abort_session(session_id=session_id.strip())
            except Exception as exc:
                self.send_json(toolplane.fail(
                    'POST /api/v1/bridge/abort', rid,
                    toolplane.ToolError('BRIDGE_ABORT_FAILED', str(exc) or exc.__class__.__name__,
                                        502)), 502)
                return
            self.send_json(toolplane.envelope('POST /api/v1/bridge/abort', rid, payload))
            return
        if finger_path == '/api/v1/bridge/question/reply':
            # 回答模型的提问请求：透传 serve POST /question/{requestID}/reply。
            # answers 校验：与题一一对应的数组，每项是"已选项 label + 自定义补充文本"的字符串数组。
            if not isinstance(body, dict) or not isinstance(body.get('requestID'), str) \
                    or not body['requestID'].strip():
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体要是一段 JSON：{"requestID": "que…", '
                                           '"answers": [["已选项 label", "自定义补充文本"...], ...]}'
                                           '（外层每项对应一道题，按 questions 顺序）'}, 400)
                return
            answers = body.get('answers')
            if not isinstance(answers, list) \
                    or not all(isinstance(a, list) and all(isinstance(x, str) for x in a)
                               for a in answers):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': 'answers 必须是与提问一一对应的数组，每项是已选项 label 的'
                                           '字符串数组（自定义输入的补充文本按条追加）'}, 400)
                return
            from . import bridge, tools as toolplane
            rid = self._bridge_rid()
            try:
                payload = bridge.question_reply(body['requestID'].strip(), answers)
            except Exception as exc:
                self.send_json(toolplane.fail(
                    'POST /api/v1/bridge/question/reply', rid,
                    toolplane.ToolError('BRIDGE_QUESTION_FAILED', str(exc) or exc.__class__.__name__,
                                        502)), 502)
                return
            self.send_json(toolplane.envelope('POST /api/v1/bridge/question/reply', rid, payload))
            return
        if finger_path == '/api/v1/bridge/question/reject':
            # 拒绝（跳过）模型的提问请求：透传 serve POST /question/{requestID}/reject。
            if not isinstance(body, dict) or not isinstance(body.get('requestID'), str) \
                    or not body['requestID'].strip():
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体要是一段 JSON：{"requestID": "que…"}'}, 400)
                return
            from . import bridge, tools as toolplane
            rid = self._bridge_rid()
            try:
                payload = bridge.question_reject(body['requestID'].strip())
            except Exception as exc:
                self.send_json(toolplane.fail(
                    'POST /api/v1/bridge/question/reject', rid,
                    toolplane.ToolError('BRIDGE_QUESTION_FAILED', str(exc) or exc.__class__.__name__,
                                        502)), 502)
                return
            self.send_json(toolplane.envelope('POST /api/v1/bridge/question/reject', rid, payload))
            return
        if finger_path == '/api/v1/bridge/permission/reply':
            # 应答权限确认框：透传 serve POST /session/{sid}/permission/{perID}/reply
            # （v2.2.6 契约：单数 permission、请求体 decision，serve 回 204 空体）。
            # serve 等人工放行时（permission.asked），App 由permission.asked封装事件视图代答，
            # response=once允许一次 / always允许并记住 / reject拒绝。
            if not isinstance(body, dict) or not isinstance(body.get('sessionId'), str) \
                    or not body['sessionId'].strip() \
                    or not isinstance(body.get('permissionID'), str) \
                    or not body['permissionID'].strip():
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体要是一段 JSON：{"sessionId": "ses…", '
                                           '"permissionID": "per…", "response": "once|always|reject"}'}, 400)
                return
            from . import bridge, tools as toolplane
            rid = self._bridge_rid()
            try:
                payload = bridge.permission_reply(body['sessionId'].strip(),
                                                  body['permissionID'].strip(),
                                                  body.get('response') or 'once')
            except Exception as exc:
                self.send_json(toolplane.fail(
                    'POST /api/v1/bridge/permission/reply', rid,
                    toolplane.ToolError('BRIDGE_PERMISSION_FAILED', str(exc) or exc.__class__.__name__,
                                        502)), 502)
                return
            self.send_json(toolplane.envelope('POST /api/v1/bridge/permission/reply', rid, payload))
            return
        if finger_path == '/api/v1/bridge/prompt':
            # Bridge 发消息：守护只转发 serve 的 prompt_async，立刻回 sessionId。
            # 输出与状态全部走 GET /api/v1/bridge/events（端上自己解析，没有二次流）。
            attach_files = body.get('files')
            if attach_files is not None and not (isinstance(attach_files, list) and all(isinstance(f, dict) for f in attach_files)):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': 'files 必须是 [{"uri": "file://…", "name": 可选}] 的数组（uri 是上传接口回包里的电脑侧绝对路径）'}, 400)
                return
            # 正文允许为空：带上附件时只发图/文件不打字也放行（2026-11-10 聊天加号上传）
            text = body.get('text') if isinstance(body, dict) else None
            has_files = isinstance(attach_files, list) and len(attach_files) > 0
            if not isinstance(text, str) or (not text.strip() and not has_files):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体要是一段 JSON：{"text": "用户消息", "sessionId": 可选, '
                                           '"files": [{"uri": "file://…"}] 可选}，text 与 files 至少有一样'}, 400)
                return
            sid = body.get('sessionId')
            if sid is not None and not isinstance(sid, str):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': 'sessionId 必须是字符串（省略=新会话）'}, 400)
                return
            provider = body.get('provider')
            if provider is not None and not isinstance(provider, str):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': 'provider 必须是字符串（见 GET /api/v1/bridge/models，省略=沿用当前模型）'}, 400)
                return
            model = body.get('model')
            if model is not None and not isinstance(model, str):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': 'model 必须是字符串（与 provider 成对，省略=沿用当前模型）'}, 400)
                return
            agent = body.get('agent')
            if agent is not None and agent not in ('build', 'plan'):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': 'agent 只认 build（直接执行）或 plan（只读规划），省略=沿用会话当前 agent'}, 400)
                return
            # 聊天带模型就顺手记为"用户当前选择"：提炼等定时任务跟着它走
            from . import bridge, tools as toolplane
            rid = self._bridge_rid()
            # 幂等闸：App 测到失败重发时会带同一个 requestId（2026-11-06 实证 56ms 双发
            # 开出两个会话）。同键重复请求在此回放第一次的响应，不再碰 serve。
            ide_key = body.get('requestId')
            ide_entry = None
            if isinstance(ide_key, str) and ide_key.strip():
                ide_key = ide_key.strip()
                replay, ide_entry = _prompt_idem_enter(ide_key)
                if replay is not None:
                    self.send_json(toolplane.envelope('POST /api/v1/bridge/prompt', rid, replay))
                    return
            bridge.set_model_selection(provider, model)
            try:
                payload = bridge.send_prompt(sid or '', body['text'], provider=provider,
                                             model=model, files=attach_files, agent=agent)
            except bridge.BridgeChatError as exc:
                if ide_entry is not None:
                    _prompt_idem_fail(ide_key, ide_entry)
                busy = '还在跑' in str(exc)
                self.send_json(toolplane.fail(
                    'POST /api/v1/bridge/prompt', rid,
                    toolplane.ToolError('BRIDGE_SESSION_BUSY' if busy else 'BRIDGE_PROMPT_FAILED',
                                        str(exc), 409 if busy else 502)),
                    409 if busy else 502)
                return
            except Exception as exc:
                if ide_entry is not None:
                    _prompt_idem_fail(ide_key, ide_entry)
                self.send_json(toolplane.fail(
                    'POST /api/v1/bridge/prompt', rid,
                    toolplane.ToolError('BRIDGE_PROMPT_FAILED',
                                        str(exc) or exc.__class__.__name__, 502)), 502)
                return
            if ide_entry is not None:
                _prompt_idem_settle(ide_key, ide_entry, payload)
            self.send_json(toolplane.envelope('POST /api/v1/bridge/prompt', rid, payload))
            return
        if finger_path == '/api/v1/voice/generate':
            self._handle_voice_generate(body)
            return
        if finger_path == '/api/v1/voice/stop':
            self._handle_voice_stop()
            return
        if finger_path in ('/api/v1/script-audio/text', '/api/v1/script-audio/sentence',
                           '/api/v1/script-audio/generate-all', '/api/v1/script-audio/stop',
                           '/api/v1/script-audio/insert', '/api/v1/script-audio/delete',
                           '/api/v1/script-audio/tone', '/api/v1/script-audio/export'):
            self._handle_script_audio(finger_path.rsplit('/', 1)[1], body)
            return
        if self.path.rstrip('/') == '/api/v1/repair/run':
            if not isinstance(body, dict):
                self.send_json({'ok': False, 'error': 'bad-request', 'message': '请求体要是一段 JSON，可选 model'}, 400)
                return
            model = body.get('model')
            if model is not None and not isinstance(model, str):
                self.send_json({'ok': False, 'error': 'bad-request', 'message': 'model 必须是字符串'}, 400)
                return
            self.send_json(repair.run(model))
            return
        # 模型管理（守护 App「模型」页 + 外部接口）：真相源是守护侧模型库，只改守护库，
        # 不投影到任何外部应用（Goose 已于 2026-10-28 删除）。
        model_action = {'/api/v1/models/toggle': 'toggle',
                        '/api/v1/models/upsert': 'upsert',
                        '/api/v1/models/remove': 'remove'}.get(self.path.rstrip('/'))
        if model_action:
            if not isinstance(body, dict):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体要是一段 JSON'}, 400)
                return
            try:
                if model_action == 'toggle':
                    if not isinstance(body.get('provider'), str) or not isinstance(body.get('model'), str) \
                            or not isinstance(body.get('enabled'), bool):
                        raise ValueError('请求体需为 {"provider":"...","model":"...","enabled":true|false}')
                    payload = model_catalog.set_enabled(body['provider'], body['model'], body['enabled'])
                elif model_action == 'upsert':
                    if not isinstance(body.get('provider'), str) or not isinstance(body.get('model'), str):
                        raise ValueError('请求体需含 provider 与 model；可选 name/contextWindow/maxTokens/enabled')
                    payload = model_catalog.upsert_model(
                        body['provider'], body['model'], name=body.get('name'),
                        context_window=body.get('contextWindow'), max_tokens=body.get('maxTokens'),
                        enabled=body.get('enabled'))
                elif model_action == 'remove':
                    if not isinstance(body.get('provider'), str) or not isinstance(body.get('model'), str):
                        raise ValueError('请求体需为 {"provider":"...","model":"..."}')
                    payload = model_catalog.remove_model(body['provider'], body['model'])
            except ValueError as exc:
                self.send_json({'ok': False, 'error': 'conflict', 'message': str(exc)}, 409)
                return
            except Exception as exc:
                self.send_json({'ok': False, 'error': 'models-unavailable', 'message': str(exc)}, 502)
                return
            self.send_json(payload)
            return
        # 定时任务管理（守护 App「定时任务」页）：清单/开关/点分/立即运行/删除/恢复。
        # 任务本体是代码登记的，删不掉定义只能删排班，所以只认这五个动作；未知 id 一律 404。
        sched = re.fullmatch(r'/api/v1/schedule/tasks/([^/]+)/(enabled|time|run|remove|restore)',
                             self.path.rstrip('/'))
        if sched:
            job_id = urllib.parse.unquote(sched.group(1)).strip().lower()
            action = sched.group(2)
            if job_id not in schedule.JOBS:
                shown = job_id or '（空）'
                self.send_json({'ok': False, 'error': 'unknown-task',
                                'message': f'没有这个定时任务：{shown}，'
                                           '可选 id 见 GET /api/v1/schedule/tasks'}, 404)
                return
            if action == 'enabled':
                if not isinstance(body, dict) or not isinstance(body.get('enabled'), bool):
                    self.send_json({'ok': False, 'error': 'bad-request',
                                    'message': '请求体需为 {"enabled": true|false}'}, 400)
                    return
                try:
                    self.send_json({'ok': True, 'task': schedule.set_enabled(job_id, body['enabled'])})
                except ValueError as exc:
                    self.send_json({'ok': False, 'error': 'conflict', 'message': str(exc)}, 409)
                return
            if action == 'time':
                if not isinstance(body, dict) or not isinstance(body.get('time'), str):
                    self.send_json({'ok': False, 'error': 'bad-request',
                                    'message': '请求体需为 {"time": "HH:MM"}，24 小时制'}, 400)
                    return
                try:
                    self.send_json({'ok': True, 'task': schedule.set_time(job_id, body['time'])})
                except ValueError as exc:
                    self.send_json({'ok': False, 'error': 'conflict' if schedule.is_removed(job_id)
                                    else 'bad-request', 'message': str(exc)},
                                   409 if schedule.is_removed(job_id) else 400)
                return
            if action == 'remove':
                self.send_json({'ok': True, 'task': schedule.remove_task(job_id)})
                return
            if action == 'restore':
                self.send_json({'ok': True, 'task': schedule.restore_task(job_id)})
                return
            # 自动信号（设备 App 的上线提示，body 带 auto=true）先过闸门：设备都在线
            # 或离线设备还在退避冷却时直接跳过，不跑任务、不写运行记录（2026-11-13）。
            # 用户手点「立即运行」不带 auto，永远真跑。
            if job_id == 'android_keepalive' and isinstance(body, dict) and body.get('auto'):
                need, why = schedule.keepalive_gate()
                if not need:
                    self.send_json({'ok': True, 'ran': None, 'skipped': why,
                                    'task': schedule.task(job_id)})
                    return
            # 手动运行：与定时那一班共用任务锁，跑完回最新状态（runNow 的 HTTP 200
            # 只代表"跑完了"，成功与否看 task.lastOk——抓取失败也是有效结果，不是接口错）。
            try:
                out = schedule.run_now(job_id)
            except ValueError as exc:
                self.send_json({'ok': False, 'error': 'conflict', 'message': str(exc)}, 409)
                return
            self.send_json({'ok': True, 'ran': job_id, 'seconds': out.get('seconds'),
                            'task': schedule.task(job_id)})
            return
        if self.path.rstrip('/') in ('/api/v1/tunnel/checkin',):
            self.send_json(frp88.tunnel_checkin())
            return
        if self.path.rstrip('/') in ('/api/v1/quota/baseline',):
            # App 读到余额顺手补锚：只在今天还没有基线时落笔（基线的定义是当天最早一次余额，
            # 晚到的值不许覆盖更早的），已经有就原样回它。credits 非法一律不落笔。
            credits = body.get('credits') if isinstance(body, dict) else None
            self.send_json(bai_quota.anchor_from_app(credits))
            return
        if self.path == '/api/v1/mac/processes/close':
            if body is None or not isinstance(body.get('pid'), int):
                self.send_json({'ok': False, 'error': 'bad-request', 'message': 'pid 必须是整数'}, 400)
                return
            ok, message = proc.stop_external_pid(body['pid'])
            self.send_json({'ok': ok, 'message': message, 'pid': body['pid']}, 200 if ok else 400)
            return
        if self.path in ('/api/v1/files/rename', '/api/v1/files/delete', '/api/v1/files/write',
                         '/api/v1/files/compress'):
            device = self.headers.get('X-Android-ID', '')
            if not files.allowed_device(device):
                self.send_json({'ok': False, 'error': 'device-not-allowed',
                                'message': '这台设备不在允许清单内，文件操作已拒绝。本机标识 %s' % (device or '未发送')}, 401)
                return
            body = self.read_json_body()
            if body is None:
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体要是一段 JSON，且带上 path'}, 400)
                return
            if self.path.endswith('/rename'):
                payload = files.rename_entry(body.get('path', ''), body.get('name', ''))
            elif self.path.endswith('/write'):
                # content 必须显式给且是字符串：旧写法 get('content','') 让漏传字段
                # 变成"把整个文件清成空"（2026-09-14 审计，静默数据丢失路径）。
                if not isinstance(body.get('content'), str):
                    self.send_json({'ok': False, 'error': 'bad-request',
                                    'message': '请求体要带 content 字段（整篇新正文，UTF-8 文本）'}, 400)
                    return
                payload = files.write_file(body.get('path', ''), body['content'])
            elif self.path.endswith('/compress'):
                payload = files.compress_entry(body.get('path', ''))
            else:
                payload = files.delete_entry(body.get('path', ''))
            self.send_json(payload, 200 if payload.get('ok') else files.status_for(payload.get('error')))
            return
        # 自动拉起总开关：/api/v1/services/{id}/{operation} 之前先按整路径精确匹配，
        # 单段 auto-relaunch 不会被当成服务 id。开关真相落守护（持久化），App 只渲染。
        if self.path.rstrip('/') == '/api/v1/services/auto-relaunch':
            if not isinstance(body, dict) or not isinstance(body.get('enabled'), bool):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体需为 {"enabled": true|false}'}, 400)
                return
            value = proc.set_auto_relaunch(body['enabled'])
            self.send_json({'ok': True, 'autoRelaunch': value, 'services': snapshot.snapshot()}, 200)
            return
        if self.path in ('/restart', '/api/restart'):
            # 这里只重启守护自己拥有的业务服务。
            # 停/起名单必须同为 MANAGED_SERVICES：旧写法硬编码三个名字，某服务停了不会
            # 被这里重新拉起（HELP 却承诺"重启全部服务"，2026-09-14 审计）。
            proc.stop_all()
            for n in config.MANAGED_SERVICES:
                try:
                    proc.spawn(n)
                except Exception as exc:
                    # 单服务起不来不能把整个重启请求炸成 500；监督线程会退避重试。
                    log.get_logger().error(f'{n} 重启拉起失败: {exc}')
            self.send_json(snapshot.snapshot())
            return
        # 所有常用服务都走同一套真实进程控制，避免把 lsof 生成的运行时 ID
        # 当成 services 配置 ID，导致管理界面点击按钮返回 404。
        prefixes = ('/api/v1/discovered/', '/api/v1/services/')
        item_id, operation = None, None
        for prefix in prefixes:
            if self.path.startswith(prefix):
                rest = self.path[len(prefix):].strip('/').split('/')
                if len(rest) == 2:
                    item_id, operation = urllib.parse.unquote(rest[0]), rest[1]
                break
        if item_id is not None and item_id in config.CONTROL_IDS:
            target = config.CONTROL_IDS[item_id]
            self._target_port = config.FIXED_SERVICES[target]['port']
            if operation not in ('start', 'stop', 'restart'):
                self.send_json({'ok': False, 'error': 'unsupported-operation', 'operation': operation}, 400)
                return
            if target in config.BUILTIN_SERVICES:
                # 内置服务（工具面）：与守护同进程，无独立生命周期，做内置化应答。
                ok, message = proc.builtin_control(operation)
                self.send_json({'ok': ok, 'id': item_id, 'target': target, 'operation': operation,
                                'managedBy': 'builtin', 'message': message, 'services': snapshot.snapshot()})
                return
            if operation == 'stop' and runtime.AUTO_RELAUNCH:
                # 保活开启时"停住"没有意义（退出即回），直接拒绝，避免用户以为停了。
                self.send_json({'ok': False, 'error': 'auto-relaunch-enabled',
                                'message': '自动拉起开启中，服务异常断开后会在 5 秒后重试拉起一次；请先关闭首页「自动拉起」再手动停止',
                                'services': snapshot.snapshot()}, 409)
                return
            if operation in ('stop', 'restart'):
                proc.stop_proc(target)
            if operation == 'restart':
                time.sleep(1)
            if operation in ('start', 'restart'):
                if operation == 'start':
                    # 幂等 start（App/前端的失败钩子打到这里）：进程活着就原样返回，绝不重复拉起。
                    with proc.START_LOCK:
                        current = runtime.PROCS.get(target)
                        if current is not None and current.poll() is None:
                            state = snapshot.snapshot()
                            self.send_json({'ok': True, 'id': item_id, 'target': target, 'operation': operation,
                                            'message': '进程存活，无需启动', 'services': state})
                            return
                        proc.spawn(target)
                else:
                    proc.spawn(target)
            state = snapshot.snapshot()
            target_state = state.get('services', {}).get(target, {})
            desired = operation == 'stop' and not target_state.get('running', False)
            if operation in ('start', 'restart'):
                desired = bool(target_state.get('running', False))
            self.send_json({'ok': desired, 'id': item_id, 'target': target, 'operation': operation,
                            'services': state})
            return
        if item_id is not None:
            self.send_json({'ok': False, 'error': 'service-not-found', 'id': item_id}, 404)
            return
        self.send_json({'ok': False, 'error': 'not-found'}, 404)

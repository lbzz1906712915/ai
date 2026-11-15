"""HTTP 控制面：路由、单服务启停与 /help 接口说明。

这是守护程序对外的**唯一沟通入口**：所有外部操作（查询/启停/日志/签到）都走这里，
包内实现不向外部暴露任何直接调用。
接口清单以 GET /help 为准（与 Practice 的 /help 同风格），路由见 control_help()。
"""
import urllib.parse

from . import api_usage, config
from .api import BridgeApi, FilesApi, LogsApi, MediaApi, ServicesApi, SystemApi
from .http_base import BaseHandler, request_origin  # noqa: F401 — 对外仍是 control.request_origin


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


class Handler(BaseHandler, SystemApi, MediaApi, FilesApi, LogsApi, ServicesApi, BridgeApi):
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

        for handle in (self._get_system, self._get_media, self._get_files,
                       self._get_logs, self._get_services, self._get_bridge):
            if handle(parsed):
                return
        self.send_json({'ok': False, 'error': 'not-found'}, 404)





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
        for handle in (self._post_system, self._post_media, self._post_files,
                       self._post_services, self._post_bridge):
            if handle(body):
                return
        self.send_json({'ok': False, 'error': 'not-found'}, 404)

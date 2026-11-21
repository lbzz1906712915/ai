"""HTTP 控制面：路由、单服务启停与 /help 接口说明。

这是守护程序对外的**唯一沟通入口**：所有外部操作（查询/启停/日志/签到）都走这里，
包内实现不向外部暴露任何直接调用。
接口清单以 GET /help 为准（与 Practice 的 /help 同风格），路由见 control_help()。
"""
import urllib.parse

from . import api_usage, config
from .api import (BridgeApi, FilesApi, LogsApi, MediaApi,
                  ServicesApi, SystemApi, UnitsApi)
from .http_base import BaseHandler, request_origin  # noqa: F401 — 对外仍是 control.request_origin


def control_help():
    services = []
    for sid, meta in config.FIXED_SERVICES.items():
        aliases = sorted(k for k, v in config.CONTROL_IDS.items() if v == sid)
        if not aliases and sid == 'practice-front': aliases = ['practice-front']
        entry = {'id': sid, 'name': meta['name'], 'port': meta['port'], 'control_ids': aliases}
        if meta.get('schedule_task'):
            # 带 schedule_task 的常驻能力型服务没有独立 start/stop：启停落在排班单元的动作上
            # （POST /api/v1/units/{id}/actions/disable），端口为 0 不占监听。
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
            '写操作': 'POST /api/v1/units/{id}/actions/{verb} 是唯一动作通道：服务 start/stop/restart、任务 run/enable/disable/set-time/remove/restore（自动拉起开启时服务 stop 被 409 拒绝，先关开关才能手动停；start/restart 同时撤销该服务的自愈放弃标记）；守护级开关走 POST /api/v1/settings；POST /api/restart 只重启守护托管的业务服务',
            '重启': f'守护程序代码更新后只能由 launchd 重启（launchctl kickstart -k gui/$(id -u)/com.guard.daemon）；不得用 POST /api/restart 代替。工具面内嵌于守护进程同一监听（/v1/* 路由），随守护一起重启',
            '日志': '/api/v1/logs 的 port 为 10585 时读隧道 frpc 运行日志，其余读控制操作日志；健康检查轮询行不回显',
            '文档': '本表默认只回一级菜单（按功能分组的菜单键），?module=某组 只回那一组的接口详情，?full=1 回全量；AI 工具接口清单在 tools 键；工具面契约见 toolplane/openapi.yaml',
            '边界': f'守护程序内部实现（guard/ 包）不对外暴露，外部唯一入口为本监听面（{config.CONTROL_PORT}）；AI 工具路由（/v1/*）仅本机回环来源可调',
            '文件': f'文件浏览（列目录/读文本）必须携带 X-Android-ID 且该标识在允许清单 {config.DEVICE_ALLOWLIST} 内；改名与删除仅通过受保护的 POST 接口，删除只移入废纸篓',
        },
        'routes': [
            {'method': 'GET', 'path': '/help', 'aliases': ['/api/v1/help'], 'params': {'module': '可选，菜单里的一组（如 资产、日志、记忆、安卓、系统）；只回这一组的接口详情，省略只回一级菜单', 'full': '可选，1/true=回全量接口（运维与契约校验用）'}, 'purpose': '接口自述：一级菜单 + 调用约定（调用前先查这里，按需点名取组）'},
            {'method': 'GET', 'path': '/api/v1/discovery', 'aliases': ['/.well-known/guard.json', '/.well-known/dsh.json'], 'params': {'service': 'gateway|practice，默认 gateway'}, 'purpose': '服务发现：返回该服务的局域网/公网路由与健康状态（gateway 指守护网关自身；旧别名 harness 与旧路径 dsh.json 仍兼容；practice 为业务服务）'},
            {'method': 'GET', 'path': '/h5/{plugin}/{file}', 'params': {'plugin': 'h5/ 目录下的插件文件夹名（chess/finger/gomoku 等，见 GET /api/v1/tools 的 h5 字段）', 'file': '插件目录内的相对路径（一般 index.html，也可 js/css/图片）'}, 'purpose': 'H5 扩展插件静态托管：返回插件目录内的页面/脚本/样式（壳内无数据，数据接口照旧走设备白名单；目录穿越拒绝）。App 用通用 WebView 容器打开 /h5/<插件>/index.html，页面 JS 直调本清单里的现有接口'},
            {'method': 'GET', 'path': '/dl/{file}', 'params': {'file': 'dl/ 目录下的文件名（<project>-latest.apk 或 versions.json）'}, 'purpose': '安装包公开下载：返回 dl/ 目录内的构建产物，按附件下发（手机点链接直接下载）。免设备鉴权——目录里只有安装包与版本清单，没有业务数据；构建成功后同批覆盖 `<project>-latest.apk` 并刷新 versions.json，链接保持不变。App「检查更新」读 versions.json 比 versionCode，发现新版就用系统浏览器打开对应 apk 链接。目录穿越拒绝'},
            {'method': 'GET', 'path': '/api/v1/documents', 'purpose': '「文档」页的文件板块清单：读取 AI 资产目录 Document/ 下的 *.md（`_` 开头的是草稿，不列出），回 sections[]（id、标题取首个 # 标题、bytes、updatedAt）。加板块只需丢一个 md 文件，不改 App、不重装'},
            {'method': 'GET', 'path': '/api/v1/documents/{id}', 'params': {'id': '板块 id（文件名去 .md，见清单；不接受路径）'}, 'purpose': '读一个文档板块的 Markdown 原文（title/markdown/bytes），由 App 自行渲染；单份上限 512 KB，越界 400、不存在 404'},
            {'method': 'GET', 'path': '/api/v1/search/all', 'params': {'q': '检索词，按空白拆成多个词（每个词都要出现）；也可写 #标签 当过滤', 'source': '只要这几类，逗号分隔：doc/memory/code/component/skill/api/tool（也认中文标签）；省略＝全源查，未知值回 400 bad-source', 'tags': '标签过滤，逗号分隔可多个且必须全部命中（AND），标签登记在 assets/search-tags.json；只给标签不给检索词回 400 bad-tags', 'perSource': '每个源最多回几条，1-10，默认 3'}, 'purpose': 'AI资产 App 首页的统一检索（管理面）：一次查全源——文档、记忆、代码、组件、技能、接口文档、工具清单，与工具面 /v1/search/all 同一实现；回 groups[]（source/label/count/hits），每条带 title、subtitle、snippet、body（命中的那一段，超 1200 字截断；接口文档单条 4000 字）、tags 与 ref，全源按同一关联度排序（标题=检索词 > 标题包含 > 副标题 > 标签 > 片段 > 正文），文档与记忆再按各自置信度砍弱命中（不到首条 40% 不回），全源查时总长度按 8000 字封顶（按源平分，每源至少 1 条），单字符英文/数字词忽略，接口命中另带 module/method/path 供 App 跳到菜单同一页；单源坏了只记 warnings，不影响其余源'},

            {'method': 'GET', 'path': '/api/v1/memory', 'params': {'kind': 'index 全目录（默认）/ doc 取原文（file 必填，可 tail=N 只取末尾几行）/ search 全文检索（q 必填）/ claims 主张级检索（q 必填，回主张＋出处＋失效状态）', 'file': 'kind=doc：记忆根内相对 .md 路径，越根一律拒绝', 'q': 'kind=search 或 claims：检索词（≤400 字符）', 'limit': 'kind=search 或 claims：返回条数 1-20，默认 5', 'tail': 'kind=doc：只取最后 N 行，1-2000'}, 'purpose': 'AI资产 App「记忆」板块的只读浏览（管理面）：与工具面 /v1/memory 同一实现，走设备白名单；index 回 count、groups（README 六类顺序）与 docs[]（file/name/description/type/scope/created/updated/bytes/lines/group＝README 的 ## 大分类），doc 回整篇 content，claims 回单条主张（title/text/file/line/status/since/kind/score）。只读——写入/查重/校验仍只在工具面开放'},
            {'method': 'GET', 'path': '/api/v1/dreams', 'params': {'limit': '返回条数 1-400，默认 60'}, 'purpose': '「梦境」页的清单：每晚巩固班次写到 ~/AI/output/dreams/<日期>.md 的报告，按日期倒序回 date/summary/metrics/bytes/updatedAt（不带正文）。报告不是可复用事实，故独立于记忆根——不进检索、不走记忆 verify'},
            {'method': 'GET', 'path': '/api/v1/dreams/{date}', 'params': {'date': 'YYYY-MM-DD'}, 'purpose': '「梦境」页的单日全文：回 summary/metrics/markdown（整篇含 frontmatter）/body；日期形状不对 400，没有这一天 404。只读，写入只由夜间班次调 dreams.write'},
            {'method': 'GET', 'path': '/api/v1/api-docs/md', 'params': {'module': '模块名（可选，给了就返回整篇模块正文）', 'method': '大写方法名，与 path 同时给才按单条查', 'path': '接口路径模板（可选）'}, 'purpose': '接口文档的静态 Markdown 正文：守护把每条接口按 调用地址/入参/出参/调用示例/说明 渲染进 assets/api-docs/<模块>.md，App 只渲染；不带参数回模块清单，带 module 回整篇，带 method+path 回单条。改内容改规格或直接改 md，不用重装 App；调用热度与累计次数不写进文件，另取 /api/v1/api-docs 拼数据块'},
            {'method': 'GET', 'path': '/api/v1/overview', 'purpose': '首页收起态摘要（守护 App 首页下拉框都收起时用的轻量接口）：只回服务总数/运行数与设备在线数/离线 key，外加 autoRelaunch；不跑健康探测、不读 Mac 进程清单、不下发设备详情，比 /api/v1/snapshot 轻一个量级。展开设备或服务卡时 App 再拉 /api/v1/snapshot'},
            {'method': 'GET', 'path': '/api/v1/logs', 'aliases': ['/logs'], 'params': {'port': '必填；10585 读隧道 frpc 日志，8888 读守护自身接口日志，其余读对应服务接口日志', 'limit': '1-100，默认 20', 'before': '游标：从第 N 行往前取'}, 'purpose': '分页读取服务日志（健康检查轮询行已过滤；只读文件尾部约 4MB 窗口，大文件不整份读）；返回 lines 展示行 + details 摘要（方法/路径/状态/定位串 n，非接口行的 details 为 null；完整输入/输出不进列表报文）'},
            {'method': 'GET', 'path': '/api/v1/logs/detail', 'params': {'port': '必填，服务清单内的端口或 8888', 'n': '必填，/api/v1/logs 返回的定位串（该行在日志文件中的字节偏移）'}, 'purpose': '按需取单条接口日志的完整请求输入/输出；只有详情面板展开时才调用'},
            {'method': 'GET', 'path': '/api/v1/logs/stream', 'params': {'port': '必填；同 /api/v1/logs 的 port', 'tail': '0-100，先补发的最新行数，默认 20'}, 'purpose': 'SSE 实时日志流（text/event-stream）：连接后先补发 tail 行，之后新行亚秒级推送（data 行 JSON：line/detail）；每 15 秒一行 : ping 心跳；健康检查轮询行已过滤'},
            {'method': 'GET', 'path': '/api/v1/tunnel/quota', 'purpose': '88FRP 隧道流量额度查询'},
            {'method': 'GET', 'path': '/api/v1/providers/credentials', 'params': {}, 'purpose': '额度页密钥仓库：一次下发 DeepSeek / b.ai / OpenCode Go / Command Code 的 API Key 与基址（TokenHub 2026-11-14 按用户要求整组删除，不再下发），外加换算口径（b.ai 1 USD = 1,500,000 Credits、按本次实付 ¥75.10 / $10 = 7.51 折人民币）。App 首次进额度页取一次存内存，各家余额由手机直连供应商读取——守护不再代跑额度，也没有缓存和定时预取；守护不再代跑签到。OpenCode Go 没有余额概念（订阅制），App 拿这份 key 直连 GET https://opencode.ai/inference/go/v1/usage 读 rolling/weekly/monthly 三个周期的已用百分比与重置时间，额度页那张卡显示周额度与月额度。Command Code 是 GOAT 订阅，App 直连 GET https://api.commandcode.ai/alpha/billing/credits（命令行 /usage 同一条）读 5 小时 / 每周两个窗口的 used·cap·resetAt 与剩余月度 credits，再用 GET /alpha/usage/summary 的已用月度 credits 凑出月度百分比，月度截止时刻取 GET /alpha/billing/subscriptions 的 currentPeriodEnd；卡面三段都是已用百分比加重置时刻。直连不到的家（b.ai）另带 proxy{host,port,open,via}=这台 Mac 上的借道出口：优先是守护常驻的定向转发口（quota_relay，只放行 api.b.ai:443、限流限时长，不是通用代理），探不到才退回 Clash 的局域网端口；open=false 说明两条路都没通，App 那一行显示「未代理」而不是「不可用」。回包与全管理面同闸门：回环免校验，局域网与公网必须带允许清单内 X-Android-ID'},
                {'method': 'GET', 'path': '/api/v1/h5/tools', 'params': {}, 'purpose': '扩展工具资源清点：items[] 每个 H5 插件一条（plugin/id/name/description/icon、files 文件数、bytes 插件本体字节、shared 依赖的共享算法库目录名、sharedBytes 与 totalBytes 含共享的合计、version 插件本体内容指纹）；shared[] 是 h5 根下以 _ 开头的共享库（_ort/_mp 这类，带 files/bytes/usedBy 被哪些插件用），多插件共用的库只算一份、不按插件复制。手机壳「扩展工具」列表页唯一数据源，插件名单跟着 /api/v1/tools 的 h5 字段走，新增插件不改本接口'},
            {'method': 'GET', 'path': '/api/v1/h5/pull', 'params': {'plugin': '插件目录名（见 /api/v1/h5/tools 的 items[].plugin）'}, 'purpose': '把一个扩展工具打离线包：内存里现打 zip 直接回（服务器侧不落中间文件），条目路径与 /h5/ 的 URL 路径一致（finger/index.html、_mp/wasm/…），手机端按路径原样落盘即可离线加载；包体含插件本体 + 它用到的共享算法库，响应头 X-Bundle-Files 报文件数，.DS_Store 一类噪声不入包；plugin 不在位回 404 plugin-not-found'},
            {'method': 'GET', 'path': '/api/v1/browser/bookmarks', 'params': {}, 'purpose': '内置浏览器书签清单（App 浏览器首页唯一数据源）：items[] 按 order/createdAt 排好，每条 id/url/title/order/createdAt/updatedAt；多设备共用同一份（落 state/browser-bookmarks.json，0600）'},
            {'method': 'POST', 'path': '/api/v1/browser/bookmarks/save', 'params': {'body': '{"url":"https://…","title":"可选","id":"可选，带 id 即改这条"}'}, 'purpose': '新增或修改一条书签；只收 http/https，title 缺省取域名；同名不合并，按 id 区分'},
            {'method': 'POST', 'path': '/api/v1/browser/bookmarks/delete', 'params': {'body': '{"id":"书签 id"}'}, 'purpose': '删一条书签；条目已被别的设备删掉时回 404 bookmark-not-found'},
            {'method': 'POST', 'path': '/api/v1/browser/download', 'params': {'body': '{"url":"https://…"}'}, 'purpose': '手机点下载时由守护代抓：落 ~/AI/.tmp/（每日清扫、隔夜即删，回包 expiresDays 说明保留天数），重名加时分秒后缀；只放行 http/https 的 80/443，域名解析后必须是公网地址、重定向逐跳复检，限 128 MB / 60 s——这条防的是网页借守护访问本机管理面（SSRF）'},
            {'method': 'GET', 'path': '/api/v1/browser/downloads', 'params': {}, 'purpose': '下载台账（App「下载管理」页数据源）：items[] 新的在前，每条 id/url/name/path/bytes/createdAt，文件已被清扫或删掉的条目带 missing=true；台账落 state/browser-downloads.json，最多 500 条'},
            {'method': 'POST', 'path': '/api/v1/browser/downloads/delete', 'params': {'body': '{"id":"下载记录 id"}'}, 'purpose': '删一条下载：只删本机 ~/AI/.tmp/ 下的文件（移进废纸篓），台账条目同步拿掉；记录不存在回 404 download-not-found'},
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
            {'method': 'GET', 'path': '/api/v1/files/preview', 'params': {'path': 'SVG 绝对路径', 'width': '320-2600，默认 2048（高按 SVG 宽高比算）', 'refresh': '1=跳过缓存重渲'}, 'purpose': '把一张 SVG 用无头浏览器截成 PNG 下发（image/png）：App 看图只有一条路，矢量图与位图共用同一个预览组件，缩小居中/捏合放大/放大拖动全都一致；按（路径、mtime、大小、宽度）缓存，改图自动失效；不是 SVG 回 400，渲染失败 502、没有可用浏览器 503（需 X-Android-ID）'},
            {'method': 'GET', 'path': '/api/v1/files/zip-list', 'params': {'path': 'zip 文件绝对路径'}, 'purpose': '预览 zip 内部：列出条目（名字/大小/目录标记），最多 2000 条，不落盘不解压（需 X-Android-ID）'},
            {'method': 'POST', 'path': '/api/v1/files/upload', 'params': {'name': '要保存的文件名（只写名字，不带路径，查询参数）', 'body': '原始二进制流（Content-Type: application/octet-stream），单文件上限 128 MB'}, 'purpose': '手机分享来的文件落库：存到 ~/AI/.tmp/（AI 资产临时区），重名自动加时分秒后缀不覆盖；需 X-Android-ID'},
            {'method': 'GET', 'path': '/api/v1/files/zip-entry', 'params': {'path': 'zip 文件绝对路径', 'entry': 'zip 内条目名（zip-list 回的名字，原样传）', 'limit': '1-400000 字节，默认 400000'}, 'purpose': '预览 zip 内部：读取指定条目的文本正文，判型规则与 files/content 一致（需 X-Android-ID）'},
            {'method': 'POST', 'path': '/api/v1/files/rename', 'params': {'path': '要改名的文件/目录绝对路径', 'name': '新名字（只写名字，不带路径）'}, 'purpose': '同目录内重命名，同名即拒绝（需 X-Android-ID）'},
            {'method': 'POST', 'path': '/api/v1/files/delete', 'params': {'path': '要删除的文件/目录绝对路径'}, 'purpose': '移到 macOS 废纸篓，不做不可恢复抹除（需 X-Android-ID）'},
            {'method': 'POST', 'path': '/api/v1/files/write', 'params': {'path': '要保存的文本文件绝对路径', 'content': '整篇新正文（UTF-8 文本）'}, 'purpose': '把编辑后的正文整篇覆盖回原文件，只限已存在的文本类文件（需 X-Android-ID）'},
            {'method': 'POST', 'path': '/api/v1/files/compress', 'params': {'path': '要压缩的文件/目录绝对路径'}, 'purpose': '打包成 <原名>.zip 放在源的同一目录；同名 zip 已存在即拒绝不覆盖，源超过 512 MB 或 2 万个文件也拒绝（需 X-Android-ID）'},
            {'method': 'POST', 'path': '/api/v1/settings', 'params': {'body': '{"autoRelaunch": true|false}'}, 'purpose': '守护级开关：自动拉起（首页保活开关）。开=托管服务异常断开后第一次隔 5 秒拉起，仍失败则按 3 倍递增（5s→15s→45s→135s→300s）重试，最多 5 次；拉起来活不过 60 秒算失败继续下一档，5 次都拉不起才放弃；关=退出不拉起、单服务 stop 按钮生效；当前值见 /api/v1/snapshot.autoRelaunch，放弃与否见单元 detail.selfHeal.giveUp，重开开关会撤销全部放弃标记'},
            {'method': 'GET', 'path': '/api/v1/settings', 'purpose': '读守护级开关当前值：{"autoRelaunch": true|false}'},
            {'method': 'POST', 'path': '/api/v1/tunnel/checkin', 'purpose': '88FRP 面板手动签到（自动那一路是定时任务 frp88_checkin，时刻与开关走 /api/v1/units/frp88_checkin/actions/{verb}）'},
            {'method': 'GET', 'path': '/api/v1/quota/baseline', 'params': {}, 'purpose': 'b.ai 今日消耗的差值基准：b.ai 上游只放行推理路径与 /v1/balance，回包里只有余额、没有"今日用量"（/v1/usage 等一律 403），所以"今天花了多少"只能拿当天最早一次余额减当前余额。守护每天 0 点（定时任务 bai_baseline）读一次余额记成当天基线，回包 date/at/source/credits/data，data 是上游原样回包、怎么折算 credits 由 App 决定（与读实时余额同一套派生）；今天还没有基线时 date/credits 为 null，App 那行就不显示今日消耗'},
            {'method': 'POST', 'path': '/api/v1/quota/baseline', 'params': {'body': '{"credits": 13979053}'}, 'purpose': '0 点那一班没跑成时（Mac 睡了、代理不通、任务被停用）由 App 补锚：App 读到余额顺手报一次，守护只在当天还没有基线时落笔，已有基线就原样回它——基线的定义是当天最早一次余额，晚到的值不许覆盖更早的，否则今日消耗会算少；补锚记 source=first-read，App 那行会标"自 HH:MM 起算"（自动那一路是定时任务 bai_baseline）'},
            {'method': 'GET', 'path': '/api/v1/websearch/status', 'purpose': '联网搜索服务自述：上游版本/能力/生效引擎与搜索模式 + 守护侧端口与允许引擎；用来区分"搜索没结果是站点问题"还是"服务没起"（上游没起回 503）。真正跑搜索走工具面 POST /v1/search（本机回环），管理面不再保留同功能转发'},
            {'method': 'GET', 'path': '/api/v1/bridge/sessions', 'params': {'limit': '1-200，默认 50'}, 'purpose': 'Bridge 最近会话列表（需 X-Android-ID）：经 Bridge 聊天桥读会话清单（serve 侧管理会话；OpenCode 会话按项目隔离，这里合并 serve 上所有项目目录的会话再按 id 去重）；排序：正常会话在前（按更新时间倒序），subagent 子会话（serve 会话行带 parentID，回包带 sub=true）整体垫底，不把派发子任务的探索会话挤出首屏；回包 Envelope（ok/requestId/data.sessions[]，每条 id/name/agent/updatedAt/messageCount、agent 是会话自己的 build/plan 模式、子会话另带 sub=true——只管名字、模式与时间，工作中/最后一轮状态不在这里，从 GET /api/v1/bridge/events 实时拿，避免二手快照的滞后与谎言）；桥不可达或读取失败 502 BRIDGE_SESSIONS_FAILED'},
            {'method': 'POST', 'path': '/api/v1/bridge/abort', 'params': {'body': '{"sessionId": "会话 id"}'}, 'purpose': '打断某会话在跑的轮次（需 X-Android-ID）：经桥向 opencode serve 发 abort；轮次随事件流的 session.idle 与会话历史如实收尾，「工作中」标记随之消失；幂等——没有在跑的轮次也回 200'},
            {'method': 'GET', 'path': '/api/v1/bridge/session', 'params': {'id': '会话 id，必填，见 GET /api/v1/bridge/sessions', 'limit': '1-500，默认 200', 'rounds': '可选，只回最近 N 轮（按用户提问切轮）；默认不带＝整段全取', 'all': '可选，1/true=整段全取（不分轮、不吃 limit，olderMessages/hasMore 恒为 0/false，2026-11-20 APP 默认走这个）', 'keepRunning': '可选，1/true=允许守护把在跑轮次的未完成 assistant 正文裁掉、保留 thought/tool 过程（端上确信该会话在跑时才带，跑完的会话不带；守护按引擎完成标记兜底，已完成内容不裁）'}, 'purpose': 'Bridge 单会话历史（需 X-Android-ID）：经桥读会话历史；Envelope 回包 data={session, messages[], totalMessages}（role/text/createdAt，user/assistant 正文外还回放 thought 思考与 tool 动态，时间正序，取最近 limit 条；带 rounds=N 时只回最近 N 轮，totalMessages 是整段对话的消息总数，供端上说明"更早的记录未加载"）；另带 pendingQuestions=该会话此刻挂着的待答提问[{sessionID,requestID,questions:[{header,question,options,multiple}]}]（header=小标题、question=问题正文，多题各占一条；空数组＝确认没有，字段缺省＝serve 拉不到＝未知）——提问是一次性事件不在历史里，端上打开会话据此立刻补卡，不用等事件流快照 ticker（2026-11-08 用户报"点进等回答的会话弹窗过很久才出"）；缺 id 400 INVALID_REQUEST；会话不存在 404 NOT_FOUND；桥读取失败 502 BRIDGE_SESSION_FAILED'},
            {'method': 'GET', 'path': '/api/v1/bridge/models', 'purpose': 'Bridge 可用模型清单（需 X-Android-ID）：Envelope 回包 data.models[]（每条 provider/id/name），数据源是经桥问 opencode serve 的已配置供应商（GET /provider 的 connected）；桥服务未就绪时经托管机制懒拉起，失败 502 BRIDGE_MODELS_FAILED；App 聊天页模型选择器的数据源'},
            {'method': 'GET', 'path': '/api/v1/bridge/model', 'purpose': '读取用户当前聊天模型选择（App 模型页推的、聊天请求顺手记的）：回包 data.selection={provider,model} 或 null；提炼等定时任务按它执行'},
            {'method': 'POST', 'path': '/api/v1/bridge/model', 'params': {'body': '{"provider": "供应商 id", "model": "模型 id"}（见 GET /api/v1/models，两者非空）'}, 'purpose': '记录用户当前聊天模型选择：App 模型页换模型时推一次，聊天请求带 provider/model 时守护也顺手记；持久化到 ~/.guard/bridge_model_selection.json，提炼等无人值守任务跟着它选模型'},
            {'method': 'POST', 'path': '/api/v1/bridge/prompt', 'params': {'body': '{"text": "用户消息（带附件时可为空）", "sessionId": "可选，省略=新会话", "provider": "可选，Bridge 模型清单里的 provider", "model": "可选，与 provider 成对", "files": [{"uri": "file://电脑侧绝对路径", "name": "可选，上传接口回包里的 name"}], "agent": "可选，build=直接执行 | plan=只读规划（OpenCode 内置两个 agent），省略=沿用会话当前 agent"}'}, 'purpose': 'Bridge 发消息（需 X-Android-ID）：守护把消息转发 serve 的 prompt_async（轮次本体在 OpenCode 里跑）立刻回 Envelope data={sessionId}；files 是聊天附件（2026-11-10 加号上传）：uri 用 POST /api/v1/files/upload 回包里的 path，serve 收理后按文件字节读入转给模型（图片要走支持视觉的模型；file:// 必须指向这台 Mac 上真实存在的文件，一批最多 8 个、单个 20 MiB 内）；输出与状态走 GET /api/v1/bridge/events（端上自己解析，无二次加工流）；同会话已在跑（桥旁路 busy）直接 409 BRIDGE_SESSION_BUSY 一句话说明，不同会话并行互不阻塞；会话不存在/桥失败 502 BRIDGE_PROMPT_FAILED'},
            {'method': 'GET', 'path': '/api/v1/bridge/events', 'purpose': 'OpenCode 原生事件流 SSE（需 X-Android-ID，text/event-stream）：serve 的 /event 事件原样转发（守护零加工、零过滤），端上状态与实时输出的唯一来源；event 名固定 raw，data 是 serve 事件原样 JSON {type, properties}，代表性 type：session.status（properties.status.type=busy|idle）、session.idle、session.deleted、合成快照 bridge.status.snapshot、message.part.updated（part{id,type,tool,state}）、message.part.delta（partID/field/delta）、message.updated、question.asked/replied/rejected；守护在读 serve 事件流每次（重）连后先补一条合成事件 bridge.status.snapshot（properties.active=当前真忙的会话清单，properties.pending=serve 上此刻挂着的待答提问清单[{sessionID,requestID,questions}]，空数组＝确认没有、字段缺省＝未知，端上据此清或保持「等待」标记）用于端上自愈错过的终态与错过的 question.asked（提问无重放、漏了会话就永远等不到答案，2026-11-08 用户报），且每个有订阅者的时段每 15 秒再广播一次同款快照（终态在任何一跳静默丢失时最迟一个周期内校正），之后每 5 秒注入 : ping 心跳；断开重连不重放（没收到的事件去 GET /api/v1/bridge/session 历史补）；守护进程与 serve 都不因本连接断开受影响'},
            {'method': 'GET', 'path': '/api/v1/chat/events', 'params': {'since': '可选，上一条收到事件的 seq；从环形缓冲（最近 500 条）续传，太旧则先回一条 type=resync'}, 'purpose': '聊天域事件流（需 X-Android-ID，text/event-stream）：守护把 serve 原始事件归类成端无关契约，端上不必再自己解析引擎形状。事件名固定 chat，data 每条带 contractVersion/seq/at/sessionId/turnId/type；type=status（busy|idle|retry|error，轮次起止的唯一真相）、tool（toolId/name/raw/state=running|done|error/detail，已翻成中文动作名）、message（partId/part/delta，正文与思考的增量）、question（requestId/questions/state=asked|answered|rejected，reason=snapshot 表示由校准补发；questions[] 每题带 header=引擎小标题、question=问题正文、options、multiple，端上两行都要显示）、permission、session（action=deleted）、fuse（执行熔断提示+reason，轮次继续）；type=resync 时去 GET /api/v1/chat/snapshot 重建本地状态。终态丢失由桥的 15 秒真忙闲快照校准（reason=snapshot）。连接每 15 秒写 : ping 心跳；GET /api/v1/bridge/events 原样转发照旧可用'},
            {'method': 'GET', 'path': '/api/v1/chat/snapshot', 'purpose': '聊天域状态快照（需 X-Android-ID）：Envelope 回包 data={contractVersion, seq, sessions[{sessionId,turnId,status,tools[],pendingCount,updatedAt}], pending[{sessionId,requestId,questions}]}（questions 与事件流同形：header/question/options/multiple）；seq 对齐事件流，端上先取快照再带 ?since=<seq> 订阅，断线重连同理。只读、不触发 serve 写操作'},
            {'method': 'POST', 'path': '/api/v1/bridge/question/reply', 'params': {'body': '{"requestID": "question 事件里的 requestID（que…）", "answers": [["已选项 label，可追加自定义补充文本..."], ...]（外层每项对应一道题，按 questions 顺序）}'}, 'purpose': '回答模型的提问请求（需 X-Android-ID）：经桥透传 serve POST /question/{requestID}/reply（请求体 {answers}，每题是"已选项 label"字符串数组，自定义输入的补充文本按条追加）；成功回 {requestID, replied:true}，问题随即被 question_closed 事件落成已答终态；缺 requestID 400；问题不存在/已回答 502 BRIDGE_QUESTION_FAILED'},
            {'method': 'POST', 'path': '/api/v1/bridge/question/reject', 'params': {'body': '{"requestID": "question 事件里的 requestID（que…）"}'}, 'purpose': '拒绝（跳过）模型的提问请求（需 X-Android-ID）：经桥透传 serve POST /question/{requestID}/reject；成功回 {requestID, rejected:true}，问题随即被 question_closed{rejected:true} 事件落成已拒绝终态；缺 requestID 400；问题不存在/已处理 502 BRIDGE_QUESTION_FAILED'},
            {'method': 'POST', 'path': '/api/v1/bridge/permission/reply', 'params': {'body': '{"sessionId": "权限框所属会话 id", "permissionID": "permission.asked 事件里的 id（per…）", "response": "once=允许一次|always=允许并记住|reject=拒绝"}'}, 'purpose': '应答权限确认框（需 X-Android-ID）：serve 在等人工放行时（permission.asked），App 封装此接口代答，透传 serve POST /session/{id}/permission/{permissionID}/reply（v2.2.6 契约：单数 permission、请求体 decision=once|always|reject，serve 回 204 空体）；成功回 {sessionID, permissionID, replied:true}，终态由 permission.replied 事件落；缺字段 400；框不存在/已处理 502 BRIDGE_PERMISSION_FAILED'},
            {'method': 'POST', 'path': '/api/v1/bridge/session/delete', 'params': {'body': '{"id": "会话 id（见 GET /api/v1/bridge/sessions）"}'}, 'purpose': '删除 Bridge 会话（需 X-Android-ID）：经桥删会话（DELETE /session/:id，serve 侧清理；OpenCode 多会话并存，无"桥当前会话"顾虑）；手机端长按会话气泡点“删除”后调它，无需二次确认；幂等——会话已不存在返回 deleted=false（200），真删掉返回 deleted=true；缺 id 400 INVALID_REQUEST；删除失败 502 BRIDGE_DELETE_FAILED'},
            {'method': 'POST', 'path': '/api/v1/bridge/session/fork', 'params': {'body': '{"id": "要分叉的会话 id（见 GET /api/v1/bridge/sessions）"}'}, 'purpose': '会话分叉（需 X-Android-ID）：经桥调 serve POST /session/:id/fork——serve 原生分身，新会话携带与原会话到此刻为止的同一段上下文，之后两边各自对话互不影响；标题自动「原标题 (fork #N)」；手机端长按会话气泡点「分支」后调它，回包 data={sessionID, title}，端上刷新会话清单并切到分身；缺 id 400 INVALID_REQUEST；会话不存在/桥失败 502 BRIDGE_FORK_FAILED'},
            {'method': 'POST', 'path': '/api/v1/bridge/compact', 'params': {'body': '{"id": "要压缩的会话 id（见 GET /api/v1/bridge/sessions）"}'}, 'purpose': '主动压缩上下文（需 X-Android-ID）：经桥调 serve POST /session/:id/compact（OpenCode 原生端点，摘要由会话模型自写，旧对话换摘要、最近约 1.5 万 token 原样保留）；回包只代表已受理（data={sessionID, requested:true}），真正完成以事件流 session.compaction 为准——App 长按会话气泡、用量到阈值时展示「压缩上下文」调它；缺 id 400 INVALID_REQUEST；会话不存在/桥失败 502 BRIDGE_COMPACT_FAILED'},
            {'method': 'POST', 'path': '/api/v1/voice/stop', 'purpose': '停止播放：局域网让小爱音箱退出投播（Stop + 空 URI 顶掉挂着的当前项 + 再 Stop；只发 Stop 那台音箱只是暂停，文件和灯都还挂着），并终止本机 afplay 回退进程；幂等，没在播也回 ok，result 里如实说动了哪几处'},
            {'method': 'GET', 'path': '/api/v1/units', 'params': {'kind': '可选，逗号分隔：service,task,runtime,knowledge,device,project,api', 'owner': '可选，如 system 或 project:fangcun', 'status': '可选，按状态精确过滤'}, 'purpose': '资产台账：把服务、定时任务、运行时、知识、设备、项目、进程内 API 收成同一套受管单元。每行给 id/kind/name/owner/status/healthy/actions/dependsOn；kind 只决定分组与可用动词，服务与任务共用同一套查询口径。别名（practice-front）不单独出行，按 id 请求时解析到真实单元'},
            {'method': 'GET', 'path': '/api/v1/units/{id}', 'params': {'id': '单元 id；别名按 canonical 解析'}, 'purpose': '单个受管单元详情：状态、可用动作、依赖、路径/版本等；kind=task 另带 runs/runStats（最近 20 次运行流水与成败计数，已删除的排班也按 id 查得到、task.removed=true）；未知 id 404（error=unit-not-found）'},
            {'method': 'POST', 'path': '/api/v1/units/{id}/actions/{verb}', 'params': {'id': '单元 id', 'verb': 'service: start|stop|restart；task: run|enable|disable|set-time|remove|restore；runtime: check|update|rollback|channel；project: build', 'body': 'runtime.update 需 {"confirm": true}；runtime.channel 需 {"channel": "stable|pinned|beta"}；task.set-time 需 {"time": "HH:MM"}；task.run 可带 {"auto": true} 走设备保活闸门'}, 'purpose': '唯一动作通道：按 kind 分派到进程控制、排班或版本控制器；单元没承诺的动词直接 400（error=unsupported-action），不静默成功。runtime.update 走下载→校验→冒烟→原子改写 runtime.json，失败清理 staging 并记录'},
            {'method': 'GET', 'path': '/api/v1/snapshot', 'purpose': '首页一次取全：按 kind 分组的单元 + 设备 + 调试目标 + 指标 + 完整磁盘访问；状态全部现算派生，不另存第二份真相'},
            {'method': 'GET', 'path': '/api/v1/records', 'params': {'unit': '可选，只看某个单元', 'limit': '1-200，默认 50'}, 'purpose': '运行记录：任务读排班流水，运行时读版本操作记录（含 from→to、耗时、失败原因）；服务类暂回空表，控制日志仍走 /api/v1/logs'},
            {'method': 'GET', 'path': '/api/v1/tools', 'params': {}, 'purpose': '工具清单（守护 App 工具宫格唯一数据源，登记表 guard/tool_manifest.py）：tools[] 每条含 id、name、description、icon；服务端工具带执行端点 endpoint{method,path} 与参数声明 params[]（每项 key/label/type select|slider|text|textarea、options 或 min/max/step、default、required），App 按声明自动生成表单、提交即调端点，无参数工具直接执行；App 页面入口带 client 路由 id；分组工具带 group 不进宫格；带 homeStrip 的入口（模型）固定在首页 Mac 指标下方；带 core=true 的条目是守护核心功能，App 从常用工具宫格提到首页顶部核心坞渲染（dockRow 字段决定坞内第几排，缺省第一排；当前是文件/定时任务/接口文档/书签四格）。清单有多少 App 就展示多少，新增服务端工具只加登记数据，App 零改动；core 条目另带 count（文件=~/AI/.tmp 待处理条目数，定时任务=在排班任务数），是请求时现算的即时值，不写回登记表'},
            {'method': 'GET', 'path': '/api/v1/api-docs', 'params': {'spec': '可选 1/true：额外带每条接口的规格（入参 params、请求体 body、出参 response、curl 示例、本机基址），默认不带——App 的接口页只读热度，正文走 /api/v1/api-docs/md'}, 'purpose': '接口文档清单（守护 App「接口文档」页数据源）：按功能模块聚合管理面+工具面全部接口，每条带调用热度（heat 0..1，蓝=冷清、红=红温）、累计次数、最近调用日与近 7 天次数；模块分组与顺序与静态 md 同一份实现（control.grouped_routes）'},
            {'method': 'POST', 'path': '/api/restart', 'aliases': ['/restart'], 'purpose': '重启全部服务（慎用：所有服务短暂中断）'},
        ],
        'dict': {
            # 接口翻译词典：客户端（守护 APP）从这里拉取，单一真相源，改词典不需要发版 APP
            'paths': {
                '/help': '接口自述',
                '/api/v1/tunnel/overview': '隧道总览',
                '/api/v1/tunnel/checkin': '隧道签到',
                '/api/v1/tunnel/quota': '隧道配额',
                '/api/v1/providers/credentials': '额度密钥',
                '/api/v1/quota/baseline': 'b.ai 基线',
                '/api/v1/discovery': '路由探测',
                '/api/v1/settings': '守护开关',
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
                '/api/v1/voice/stop': '停止播放',
                '/api/v1/tools': '工具清单',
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
_API_MODULE_ORDER = ['状态', '资产', '日志', '隧道', '额度', '模型', '文件',
                     '定时任务', '指尖跟踪', '早听', 'Bridge 聊天', '行情', '记忆', '组件', '安卓',
                     '联网搜索', 'Git', '密钥', '浏览器', '系统']
_API_MODULES = {}
for _m, _rs in {
    '状态': [('mgmt', 'GET', '/api/v1/snapshot'), ('mgmt', 'GET', '/api/v1/discovery')],
    '概览': [('mgmt', 'GET', '/api/v1/overview')],
    '文档': [('mgmt', 'GET', '/api/v1/search/all'),
             ('mgmt', 'GET', '/api/v1/documents'),
             ('mgmt', 'GET', '/api/v1/documents/{id}'),
             ('mgmt', 'GET', '/api/v1/api-docs/md'),
             ('tools', 'GET', '/v1/docs'), ('tools', 'GET', '/v1/docs/{id}'),
             ('tools', 'GET', '/v1/api-doc/{module}')],
    # 组件库没有 md：这组路由读的是登记表生成的索引，和 App 组件页同一份数据
    '组件': [('tools', 'GET', '/v1/components'), ('tools', 'GET', '/v1/components/{name}')],
    '日志': [('mgmt', 'GET', '/api/v1/logs'), ('mgmt', 'GET', '/api/v1/logs/detail'),
             ('mgmt', 'GET', '/api/v1/logs/stream')],
    '资产': [('mgmt', 'GET', '/api/v1/units'), ('mgmt', 'GET', '/api/v1/units/{id}'),
             ('mgmt', 'POST', '/api/v1/units/{id}/actions/{verb}'),
             ('mgmt', 'GET', '/api/v1/snapshot'), ('mgmt', 'GET', '/api/v1/records'),
             ('mgmt', 'GET', '/api/v1/settings'), ('mgmt', 'POST', '/api/v1/settings'),
             ('mgmt', 'POST', '/api/restart')],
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
             ('mgmt', 'GET', '/api/v1/files/preview'),
             ('mgmt', 'GET', '/api/v1/files/zip-list'), ('mgmt', 'GET', '/api/v1/files/zip-entry'),
             ('mgmt', 'POST', '/api/v1/files/rename'), ('mgmt', 'POST', '/api/v1/files/delete'),
             ('mgmt', 'POST', '/api/v1/files/write'), ('mgmt', 'POST', '/api/v1/files/compress'),
             ('mgmt', 'POST', '/api/v1/files/upload')],
    '定时任务': [('tools', 'GET', '/v1/schedule/tasks'), ('tools', 'GET', '/v1/schedule/tasks/{id}')],
    '联网搜索': [('mgmt', 'GET', '/api/v1/websearch/status'),
                ('tools', 'GET', '/v1/search'), ('tools', 'GET', '/v1/search/fetch'),
                ('tools', 'GET', '/v1/search/status')],
    '早听': [('mgmt', 'POST', '/api/v1/voice/stop')],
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
    '行情': [('tools', 'GET', '/v1/market'), ('tools', 'GET', '/v1/bili')],
    '记忆': [('mgmt', 'GET', '/api/v1/memory'),
             ('mgmt', 'GET', '/api/v1/dreams'),
             ('mgmt', 'GET', '/api/v1/dreams/{date}'),
             ('tools', 'GET', '/v1/dreams'), ('tools', 'GET', '/v1/dreams/{date}'),
             ('tools', 'GET', '/v1/memory'), ('tools', 'POST', '/v1/memory/dupcheck'),
             ('tools', 'POST', '/v1/memory/verify'), ('tools', 'POST', '/v1/memory/write'),
             ('tools', 'GET', '/v1/archive/digest'),
             ('tools', 'GET', '/v1/archive/ledger'), ('tools', 'POST', '/v1/archive/ledger'),
             ('tools', 'GET', '/v1/opencode/sessions'),
             ('tools', 'GET', '/v1/opencode/session/digest'),
             ('tools', 'POST', '/v1/opencode/session/delete')],
    '安卓': [('tools', 'POST', '/v1/android/pair'), ('tools', 'POST', '/v1/android/reconnect'),
             ('tools', 'POST', '/v1/android/build')],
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
               ('mgmt', 'POST', '/api/v1/browser/bookmarks/save'),
               ('mgmt', 'POST', '/api/v1/browser/bookmarks/delete'),
               ('mgmt', 'POST', '/api/v1/browser/download'),
               ('mgmt', 'GET', '/api/v1/browser/downloads'),
               ('mgmt', 'POST', '/api/v1/browser/downloads/delete')],
    '技能': [('tools', 'GET', '/v1/skill'), ('tools', 'GET', '/v1/skill/{name}'),
             ('tools', 'POST', '/v1/skill/{name}'), ('tools', 'POST', '/v1/skill/{name}/delete')],
    '系统': [('mgmt', 'GET', '/help'), ('mgmt', 'GET', '/api/v1/mac/processes'),
             ('mgmt', 'POST', '/api/v1/mac/processes/close'), ('mgmt', 'GET', '/api/v1/api-docs'),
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


# 一级菜单的一句概括：模型只看菜单就能决定该点名哪一组，不必先把全量接口倒出来。
_HELP_HINTS = {
    '状态': '守护自身状态、服务发现与首页快照',
    '概览': '首页收起态的轻量摘要',
    '资产': '受管单元（服务/任务/运行时）、启停动作、运行记录、保活开关',
    '日志': '控制操作日志与各服务日志、实时流',
    '隧道': '内网穿透额度、总览与签到',
    '额度': '供应商密钥读取与 b.ai 今日消耗基线',
    '模型': '模型库开关与增删',
    '文件': '目录浏览、文本读写、压缩与上传',
    '定时任务': '排班清单与单个任务的运行流水',
    '早听': '语音播放控制',
    'Bridge 聊天': '会话、事件流、发消息、提问与权限应答',
    '行情': 'A 股/全球/板块行情、买卖决策审计、B 站提取',
    '记忆': '记忆检索与写入、归档台账、梦境报告、OpenCode 会话',
    '组件': '组件库清单与单个组件说明',
    '安卓': '无线调试配对与重连、构建安装 APK',
    '联网搜索': '联网搜索、网页正文抓取、搜索服务自述',
    'Git': '资产盘点、提交与推送',
    '密钥': '密钥库分类与平铺条目',
    '浏览器': '书签、代下载与下载台账',
    '文档': '文档板块与接口文档正文',
    '技能': '技能库增删改查',
    '系统': '自述、进程管理、工具清单、接口文档索引、H5 扩展与安装包下载',
    '其他': '未归类的少量接口',
}
_PLANE_NAMES = {'mgmt': '管理面', 'tools': '工具面'}


def help_document(module=None, full=False):
    """合并自述（管理面 + 工具面）的三种取法，默认只回一级菜单。

    用户口径（2026-11-21）：调之前按需拿指定的那一组，不要一次把全部接口倒进上下文。
    改前实测 /help 37 KB，其中 25 KB 是逐条接口说明，而一次任务通常只用到一两组。

    - 默认：身份 + 约定 + 菜单（每组一句概括与条数）；
    - module=某组：只回这一组的接口详情（带 plane，管理面 mgmt / 工具面 tools）；
    - full=True：全量接口，运维与契约校验用（`control_help()` 保持全量不变）。

    未知模块抛 ValueError，由 HTTP 端点转 400、MCP 桥转 INVALID_ARGUMENT。
    """
    from . import tools as _tools  # tools 依赖本模块，只能函数内延迟导入避免循环

    mgmt = control_help()
    tool = _tools.tool_help()
    doc = {key: mgmt[key] for key in
           ('ok', 'service', 'name', 'version', 'base_url', 'auth', 'faces', 'conventions',
            'dict', 'services') if key in mgmt}
    doc['tools'] = {key: value for key, value in tool.items() if key != 'routes'}

    groups = grouped_routes(with_spec=False)
    if module:
        picked = [(name, routes) for name, routes in groups if name == module]
        if not picked:
            raise ValueError(f'没有这个模块：{module}；可选：{"、".join(n for n, _ in groups)}')
        routes = []
        for name, items in picked:
            for item in items:
                routes.append(dict(item, module=name))
        doc['module'] = module
        doc['hint'] = _HELP_HINTS.get(module, '')
        doc['routes'] = routes
        doc['howTo'] = ('全量接口传 full=true；换一组改 module。'
                        'MCP: guard(op="system.help", args={module:"…"})')
        return doc
    if full:
        doc['routes'] = [dict(item, plane='mgmt') for item in mgmt['routes']]
        doc['tools']['routes'] = tool['routes']
        return doc
    doc['menu'] = {
        name: {'routes': len(routes),
               'plane': '/'.join(_PLANE_NAMES.get(p, p) for p in
                                 sorted({r['plane'] for r in routes})),
               'hint': _HELP_HINTS.get(name, '')}
        for name, routes in groups
    }
    doc['howTo'] = ('先看菜单挑一组，再点名取那一组：GET /help?module=资产（MCP: '
                    'guard(op="system.help", args={module:"资产"})）；全量接口传 full=true。')
    return doc


def grouped_routes(with_spec=True):
    """两面全部接口按功能模块分组，模块顺序归 _API_MODULE_ORDER。

    分组只有这一处实现：接口文档正文（api_doc_md）与 App 的 /api/v1/api-docs 都读它。
    以前两处各写一遍「遍历两面 + api_module_for + 规格」的循环，模块顺序与 spec 有无
    会悄悄走岔。`spec` 是 OpenAPI 规格里的入参/出参/示例（[api_spec]）；App 的接口页
    正文走静态 md，不渲染 spec，所以默认不生成，要规格字段的调用方显式传 with_spec=True。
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
            item = {'method': r['method'], 'path': r['path'], 'plane': plane,
                    'purpose': r.get('purpose', ''), 'params': r.get('params') or {}}
            if with_spec:
                spec = _api_spec.spec_for(plane, r['method'], r['path'], bases[plane])
                if spec:
                    item['spec'] = spec
            grouped.setdefault(mod, []).append(item)
    pairs = [(m, grouped.pop(m)) for m in _API_MODULE_ORDER if m in grouped]
    pairs.extend(grouped.items())  # 归类表漏登记的模块排最后，不静默丢
    return pairs


def _api_docs_payload(with_spec=False):
    """合并两面接口清单 + 调用热度，按功能模块分组（守护 App「接口文档」页数据源）。

    App 的接口正文走 /api/v1/api-docs/md 的静态 md，这里只补热度与最近调用，所以默认
    不带 spec——以前每条都塞一份规格，310 KB 里九成是没人读的字段，进一次页就传一次。
    """
    modules = []
    for mod, routes in grouped_routes(with_spec=with_spec):
        items = []
        for r in routes:
            u = api_usage.usage_for(r['method'], r['path'])
            item = dict(r)
            item.update({'heat': u['heat'], 'total': u['total'], 'lastUsed': u['lastUsed'],
                         'recent7': u['recent7'], 'recent': u['recent']})
            items.append(item)
        modules.append({'name': mod, 'routes': items})
    return {'ok': True, 'modules': modules}


class Handler(BaseHandler, SystemApi, MediaApi, FilesApi, LogsApi, ServicesApi, BridgeApi, UnitsApi):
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
        if parsed.path == '/api/v1/api-docs':
            # spec 默认不发：App 只读热度与最近调用，正文走 /api/v1/api-docs/md 的静态 md。
            spec = (urllib.parse.parse_qs(parsed.query).get('spec', ['0'])[0] or '0').lower()
            self.send_json(_api_docs_payload(with_spec=spec in ('1', 'true', 'yes')))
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
                       self._get_logs, self._get_services, self._get_bridge,
                       self._get_units):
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
                       self._post_services, self._post_bridge, self._post_units):
            if handle(body):
                return
        self.send_json({'ok': False, 'error': 'not-found'}, 404)

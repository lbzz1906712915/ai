"""HTTP 控制面：路由、单服务启停与 /help 接口说明。

这是守护程序对外的**唯一沟通入口**：所有外部操作（查询/启停/日志/签到）都走这里，
包内实现不向外部暴露任何直接调用。
接口清单以 GET /help 为准（与 Practice 的 /help 同风格），路由见 control_help()。
"""
import http.server
import json
import pathlib
import re
import time
import urllib.parse

from . import (api_usage, bai_quota, config, files, frp88, health, log, loop, model_catalog,
               proc, repair, runtime, schedule, snapshot, tunnel, util)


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
    if port == config.GOOSE_PORT:
        return config.LOGS / 'unified-goose.log'
    return config.API_LOGS / f'{port}.log'


def service_log_pairs(lines):
    """把日志行解析成 (展示行, 详情摘要) 列表；与 /api/v1/logs 同源同过滤。

    摘要只带方法/路径/状态/时间 + 原始行号 n；完整请求输入/输出不进列表报文，
    点开某一行时由 /api/v1/logs/detail?port&n 单独取（日志只追加，行号稳定）。
    """
    pairs = []
    for n, ln in enumerate(lines):
        rec = util.parse_api_record(ln)
        if rec:
            dis = rec.get('d') or f"{rec.get('t', '')} :{rec.get('port')} {rec.get('m')} {rec.get('p')}"
            if HEALTH_LINE_RE.search(dis):
                continue
            pairs.append((dis, {'m': rec.get('m'), 'path': rec.get('p'),
                               'status': rec.get('status'), 't': rec.get('t'), 'n': n,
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
        services.append({'id': sid, 'name': meta['name'], 'port': meta['port'], 'control_ids': aliases})
    return {
        'ok': True,
        'service': config.GATEWAY_NAME,
        'name': 'DSH Gateway 管理面（supervisor）',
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
            '写操作': 'POST /api/v1/services/{id}/{operation} 只影响指定服务（自动拉起总开关开启时 stop 被 409 拒绝，先关开关才能手动停）；POST /api/restart 只重启守护托管的业务服务',
            '重启': f'守护程序代码更新后只能由 launchd 重启（launchctl kickstart -k gui/$(id -u)/com.guard.daemon）；不得用 POST /api/restart 代替。工具面内嵌于守护进程同一监听（/v1/* 路由），随守护一起重启',
            '日志': '/api/v1/logs 的 port 为 10585 时读隧道 frpc 运行日志，其余读控制操作日志；健康检查轮询行不回显',
            '文档': '接口清单见本表 routes；AI 工具接口清单见本表 tools 键；工具面契约见 toolplane/openapi.yaml',
            '边界': f'守护程序内部实现（guard/ 包）不对外暴露，外部唯一入口为本监听面（{config.CONTROL_PORT}）；AI 工具路由（/v1/*）仅本机回环来源可调',
            '文件': f'文件浏览（列目录/读文本）必须携带 X-Android-ID 且该标识在允许清单 {config.DEVICE_ALLOWLIST} 内；改名与删除仅通过受保护的 POST 接口，删除只移入废纸篓',
        },
        'routes': [
            {'method': 'GET', 'path': '/help', 'aliases': ['/api/v1/help'], 'purpose': '接口自述：本表 + 调用约定（调用前先查这里）'},
            {'method': 'GET', 'path': '/status', 'aliases': ['/', '/api/status'], 'purpose': '全部服务状态快照：pid、端口、健康状态；devices[] 返回型号/身份令牌/serial/busy/debuggable/self，并实时标明 discovered、connection、statusText、hint，区分无线调试、USB 与未发现原因；顶层 debugTarget 是「设备侧调试该用哪台」的唯一判定（设备卡开关打开且可发现的唯一设备才 usable=true，多台或没有时 usable=false 并给 reason，不猜）（注意：/health 现为工具面心跳，快照用本接口）'},
            {'method': 'GET', 'path': '/api/v1/discovery', 'aliases': ['/.well-known/dsh.json'], 'params': {'service': 'harness|practice，默认 harness'}, 'purpose': '服务发现：返回该服务的局域网/公网路由与健康状态（harness 为兼容别名，指守护网关自身；practice 为业务服务）'},
            {'method': 'GET', 'path': '/api/v1/logs', 'aliases': ['/logs'], 'params': {'port': '必填；10585 读隧道 frpc 日志，其余读控制操作日志', 'limit': '1-100，默认 20', 'before': '游标：从第 N 行往前取'}, 'purpose': '分页读取服务日志（健康检查轮询行已过滤）；返回 lines 展示行 + details 摘要（方法/路径/状态/原始行号 n，非接口行的 details 为 null；完整输入/输出不进列表报文）'},
            {'method': 'GET', 'path': '/api/v1/logs/detail', 'params': {'port': '必填，服务清单内的端口', 'n': '必填，/api/v1/logs 返回的原始行号'}, 'purpose': '按需取单条接口日志的完整请求输入/输出；只有详情面板展开时才调用'},
            {'method': 'GET', 'path': '/api/v1/logs/stream', 'params': {'port': '必填；同 /api/v1/logs 的 port', 'tail': '0-100，先补发的最新行数，默认 20'}, 'purpose': 'SSE 实时日志流（text/event-stream）：连接后先补发 tail 行，之后新行亚秒级推送（data 行 JSON：line/detail）；每 15 秒一行 : ping 心跳；健康检查轮询行已过滤'},
            {'method': 'GET', 'path': '/api/v1/tunnel/quota', 'purpose': '88FRP 隧道流量额度查询'},
            {'method': 'GET', 'path': '/api/v1/providers/credentials', 'params': {}, 'purpose': '额度页密钥仓库：一次下发 TokenHub / DeepSeek / b.ai 的 API Key 与基址、元衡的网页登录账号密码，外加换算口径（b.ai 1 USD = 1,500,000 Credits、按本次实付 ¥75.10 / $10 = 7.51 折人民币；元衡 2,500,000 点 = ¥1）。App 首次进额度页取一次存内存，四家余额由手机直连供应商读取——守护不再代跑额度，也没有缓存和定时预取；元衡每日签到仍由守护代跑（POST /api/v1/providers/meta/checkin）。直连不到的家（b.ai）另带 proxy{host,port,open,via}=这台 Mac 上的借道出口：优先是守护常驻的定向转发口（quota_relay，只放行 api.b.ai:443、限流限时长，不是通用代理），探不到才退回 Clash 的局域网端口；open=false 说明两条路都没通，App 那一行显示「未代理」而不是「不可用」。回包与全管理面同闸门：回环免校验，局域网与公网必须带允许清单内 X-Android-ID'},
            {'method': 'GET', 'path': '/api/v1/harness/models', 'purpose': '读取守护侧模型清单：真相源是守护侧模型库（~/.guard/models.db），只读本地、不访问任何供应商上游；供应商名称取 Goose 供应商文件里的 display_name（没有就用库里的 id），enabled 即库里开关。路径为冻结契约（守护 App 在用），与已卸载的旧应用无关'},
            {'method': 'POST', 'path': '/api/v1/harness/models/toggle', 'params': {'body': '{"provider":"tokenhub-gpt","model":"glm-5.3","enabled":false}'}, 'purpose': '开关一个模型（库里改 + 立刻投影到 Goose 供应商 JSON）；每组最后一个启用模型不能关，库里没有的模型要先 upsert 加进来'},
            {'method': 'POST', 'path': '/api/v1/harness/models/upsert', 'params': {'body': '{"provider":"bai","model":"deepseek-v4.1-flash","name":"DeepSeek-Flash","contextWindow":128000,"maxTokens":131072}'}, 'purpose': '新增或改写一个模型（name/contextWindow/maxTokens/enabled 可选，未给的字段保留库中原值）；写库后立刻投影到 Goose，参数一律以厂商实时口径为准，不填不猜'},
            {'method': 'POST', 'path': '/api/v1/harness/models/remove', 'params': {'body': '{"provider":"bai","model":"deepseek-v4-flash"}'}, 'purpose': '从守护侧模型库删除一个模型并同步投影到 Goose；每组最后一个启用模型不能删（要删先关掉再删）'},
            {'method': 'GET', 'path': '/api/v1/tunnel/overview', 'purpose': '88FRP 通道列表+运行状态+官方按天流量（今天/7天/30天）'},
            {'method': 'GET', 'path': '/api/v1/mac/processes', 'purpose': 'Mac 快照：processes=高占用进程（PID、CPU、内存、使用率），apps=运行程序清单（含后台挂起程序，程序粒度）'},
            {'method': 'POST', 'path': '/api/v1/mac/processes/close', 'params': {'body': '{"pid": 123}'}, 'purpose': '关闭当前用户拥有的 Mac 进程（需二次确认，禁止系统和守护进程）'},
            {'method': 'GET', 'path': '/api/v1/files', 'params': {'path': '目录绝对路径，留空=AI 目录（快捷入口见 roots：AI/下载/文稿/桌面）；支持 ~ 开头', 'hidden': '1=连隐藏项一起列', 'limit': '1-600，默认 600'}, 'purpose': '浏览本机文件：列出一个目录（只读，需 X-Android-ID）'},
            {'method': 'GET', 'path': '/api/v1/files/content', 'params': {'path': '文件绝对路径', 'limit': '1-400000 字节，默认 400000'}, 'purpose': '读取文本或网页文件内容（kind 标 text/html）；非文本只回类型（需 X-Android-ID）'},
            {'method': 'POST', 'path': '/api/v1/files/rename', 'params': {'path': '要改名的文件/目录绝对路径', 'name': '新名字（只写名字，不带路径）'}, 'purpose': '同目录内重命名，同名即拒绝（需 X-Android-ID）'},
            {'method': 'POST', 'path': '/api/v1/files/delete', 'params': {'path': '要删除的文件/目录绝对路径'}, 'purpose': '移到 macOS 废纸篓，不做不可恢复抹除（需 X-Android-ID）'},
            {'method': 'POST', 'path': '/api/v1/files/write', 'params': {'path': '要保存的文本文件绝对路径', 'content': '整篇新正文（UTF-8 文本）'}, 'purpose': '把编辑后的正文整篇覆盖回原文件，只限已存在的文本类文件（需 X-Android-ID）'},
            {'method': 'POST', 'path': '/api/v1/services/{id}/{operation}', 'aliases': ['/api/v1/discovered/{id}/{operation}'], 'params': {'operation': 'start|stop|restart', 'id': '服务 id 或别名，见 services[].control_ids'}, 'purpose': '单服务启停控制（推荐：只影响该服务）；自动拉起开启时 stop 被 409 拒绝'},
            {'method': 'POST', 'path': '/api/v1/services/auto-relaunch', 'params': {'body': '{"enabled": true|false}'}, 'purpose': '自动拉起总开关（守护 App 首页保活开关）：开=托管服务退出即自动重启、单服务 stop 拒绝；关=退出不拉起、启停按钮生效；当前值见 /status.autoRelaunch'},
            {'method': 'POST', 'path': '/api/v1/devices/{key}/busy', 'params': {'key': '设备键：tablet|phone', 'body': '{"busy": true|false}'}, 'purpose': '设备繁忙开关（守护 App 设备卡）：true 止步构建安装与落设备测试，false 恢复；回包 devices[] 为最新各设备繁忙态（设备侧调试该用哪台，看 /status 的 debugTarget）'},
            {'method': 'GET', 'path': '/api/v1/lowxi/stocks', 'purpose': '低吸自选列表（守护 App 低吸页；库存守护侧 SQLite，先加在前）'},
            {'method': 'POST', 'path': '/api/v1/lowxi/stocks', 'params': {'body': '{"symbol": "600346"}'}, 'purpose': '加自选（6 位数字代码，重复幂等）；写操作限允许清单设备'},
            {'method': 'DELETE', 'path': '/api/v1/lowxi/stocks/{symbol}', 'params': {'symbol': '6位股票代码'}, 'purpose': '删自选（不存在幂等成功）；回包 stocks 为删除后列表'},
            {'method': 'POST', 'path': '/api/v1/tunnel/checkin', 'purpose': '88FRP 面板手动签到（自动那一路是定时任务 frp88_checkin，时刻与开关在 /api/v1/schedule/tasks 管理）'},
            {'method': 'POST', 'path': '/api/v1/providers/meta/checkin', 'purpose': '元衡控制台手动签到（重复签到幂等回"今日已签到"；成功回 quotaAwarded=本次加点点数，余额本身由 App 直连读取，守护不留缓存；自动那一路是定时任务 meta_checkin）'},
            {'method': 'GET', 'path': '/api/v1/quota/baseline', 'params': {}, 'purpose': 'b.ai 今日消耗的差值基准：b.ai 上游只放行推理路径与 /v1/balance，回包里只有余额、没有"今日用量"（/v1/usage 等一律 403），所以"今天花了多少"只能拿当天最早一次余额减当前余额。守护每天 0 点（定时任务 bai_baseline）读一次余额记成当天基线，回包 date/at/source/credits/data，data 是上游原样回包、怎么折算 credits 由 App 决定（与读实时余额同一套派生）；今天还没有基线时 date/credits 为 null，App 那行就不显示今日消耗'},
            {'method': 'POST', 'path': '/api/v1/quota/baseline', 'params': {'body': '{"credits": 13979053}'}, 'purpose': '0 点那一班没跑成时（Mac 睡了、代理不通、任务被停用）由 App 补锚：App 读到余额顺手报一次，守护只在当天还没有基线时落笔，已有基线就原样回它——基线的定义是当天最早一次余额，晚到的值不许覆盖更早的，否则今日消耗会算少；补锚记 source=first-read，App 那行会标"自 HH:MM 起算"（自动那一路是定时任务 bai_baseline）'},
            {'method': 'GET', 'path': '/api/v1/schedule/tasks', 'purpose': '定时任务清单（守护 App「定时任务」页）：tasks[] 逐个给 id、名称、用途、开关、触发时刻与计划描述、下次触发时刻、上次运行时间/结果；**这张表就是排班本身**——删除掉的任务不在这张表里（也不在状态文件的排班行里，只在 deleted 清单留一个 id），调用方不必再自己过滤 removed；要看或恢复已删除的按 id 走下面两条；只读本地排班与运行记录，绝不打上游'},
            {'method': 'GET', 'path': '/api/v1/schedule/tasks/{id}', 'params': {'id': '任务 id，见 tasks[].id；已删除的要按 id 点名'}, 'purpose': '单个定时任务的执行情况：task=排班状态（同清单），runs=最近最多 20 次运行流水（时间、触发方式、成败、耗时、结果摘要，新→旧），runStats=流水里成功/失败条数；已删除的任务也仍可按 id 查到（task.removed=true、流水已被清空），恢复靠这条认得它；只读本地记录，绝不打上游；未知 id 404'},
            {'method': 'POST', 'path': '/api/v1/schedule/tasks/{id}/enabled', 'params': {'id': '任务 id，见 tasks[].id', 'body': '{"enabled": true|false}'}, 'purpose': '定时任务开关：停用=到点不再跑（已在跑的那一班不中断，手动运行也不受影响）；改完即时生效，调度线程被唤醒重算，不等守护重启；未知 id 404'},
            {'method': 'POST', 'path': '/api/v1/schedule/tasks/{id}/time', 'params': {'id': '任务 id', 'body': '{"time": "HH:MM"}'}, 'purpose': '改定时任务的触发时刻（24 小时制，只到分钟）；持久化后立即按新时刻重排；格式不合法 400'},
            {'method': 'POST', 'path': '/api/v1/schedule/tasks/{id}/run', 'params': {'id': '任务 id'}, 'purpose': '立刻手动跑一次（不受开关限制，与定时那一班共用同一把任务锁，绝不双跑）；同步等跑完再回包，情绪面抓取约 30-60 秒，客户端读超时要给足；回包 seconds=本次耗时、task=最新状态（成功与否看 task.lastOk）'},
            {'method': 'POST', 'path': '/api/v1/schedule/tasks/{id}/remove', 'params': {'id': '任务 id'}, 'purpose': '删除定时任务：任务定义是代码登记的，删的是这台守护的这条排班——立即止住排班与启动补跑，并把它的行从排班表里整条拿掉（个性化时刻/开关与运行流水一起抹掉，状态文件只在 deleted 清单留一个 id 作凭据）；清单接口从此不再返回它，找回按 id 调 restore'},
            {'method': 'POST', 'path': '/api/v1/schedule/tasks/{id}/restore', 'params': {'id': '任务 id（不在清单里，只能按 id 点名）'}, 'purpose': '恢复被删除的定时任务：把 id 从 deleted 清单摘掉，重新按代码默认时刻与默认开关排班并回到清单里（删除时清掉的状态不回流）；调度线程立刻被唤醒重算，不等守护重启；未删除时调用幂等'},
            {'method': 'GET', 'path': '/api/v1/loop/status', 'purpose': '静默播放（音乐人任务自循环）状态：engineAlive/state/count/target/songName/progressSec/progressDur/message；数据来自本机 player 引擎写的 ~/.guard/netease-loop/state.json，纯本地读不打任何上游，可放心轮询'},
            {'method': 'POST', 'path': '/api/v1/loop/resolve', 'params': {'body': '{"input":"https://163cn.tv/bh334ikI"}'}, 'purpose': '解析网易云链接 / 数字 ID → kind+songs[]：163cn.tv 短链（HEAD 跳 music.163.com）/ music.163.com 直链 / 纯数字 ID 都识别；歌单 / 歌手 / 专辑都拉全曲目并按网易云原顺序；走网易云官方未鉴权 JSON，与浏览器开发者工具一致'},
            {'method': 'POST', 'path': '/api/v1/loop/start', 'params': {'body': '{"songId":"3436855494","target":650,"gap":20}'}, 'purpose': '启动静默播放：守护在本机拉起播放器引擎（静音加载网易云**官方网页播放器**，走官方播放与上报链路，只不出声、不伪造请求）；一遍放完计一次，计数落盘、重启断点续计；需先有网易云登录态，没有时 status 回 login-required，用下面的 login 补；除 songId（单曲旧入口）外还支持 playlist（[{id,name}]，歌单循环）'},
            {'method': 'POST', 'path': '/api/v1/loop/stop', 'purpose': '停止静默播放（保留当前计数，之后可 start 续播同一首）'},
            {'method': 'POST', 'path': '/api/v1/loop/login', 'purpose': '在 Mac 屏幕上打开有头网易云登录窗口：用户用手机网易云 App 扫码一次，登录态存进持久浏览器目录（~/.guard/netease-loop/profile），之后无头引擎复用；5 分钟内有效'},
            {'method': 'POST', 'path': '/api/v1/finger/frame', 'params': {'body': '{"jpeg": "<base64 JPEG>", "frameId": 12, "captureNs": 123456789}'}, 'purpose': '指尖跟踪：平板把一帧画面推上来，同一次响应里带回指尖标记（x/y/conf/speed/frameId）。数据流是「平板推帧 → Mac 算标记 → 同一响应回标记」，平板不需要反向拉流，因此不依赖 adb 链路，人在外面通过隧道也能用。守护把帧转给独立算法进程（守护自带解释器没有 cv2，算法跑在项目自带 .venv-mp 里）。回包 ok=false 表示这一帧没检出指尖（坐标为 null）'},
            {'method': 'POST', 'path': '/api/v1/finger/algorithm', 'params': {'body': '{"enabled": true}'}, 'purpose': '启停指尖跟踪算法（关掉后推帧不再计算）'},
            {'method': 'GET', 'path': '/api/v1/finger/status', 'purpose': '指尖跟踪算法服务状态：enabled/running/frames/detections/last'},
            {'method': 'GET', 'path': '/api/v1/api-docs', 'purpose': '接口文档（守护 App「接口文档」页数据源）：按功能模块聚合管理面+工具面全部接口，每条带调用热度（heat 0..1，蓝=冷清、红=红温）、累计次数、最近调用日与近 7 天次数'},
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
                '/api/v1/providers/meta/checkin': '元衡签到',
                '/api/v1/tunnel/quota': '隧道配额',
                '/api/v1/providers/credentials': '额度密钥',
                '/api/v1/quota/baseline': 'b.ai 基线',
                '/api/v1/discovery': '路由探测',
                '/api/v1/services/auto-relaunch': '自动拉起开关',
                '/api/v1/schedule/tasks': '定时任务清单',
                '/api/v1/loop/status': '静默播放状态',
                '/api/v1/loop/resolve': '解析网易云链接 → 歌单',
                '/api/v1/loop/start': '静默播放启动',
                '/api/v1/loop/stop': '静默播放停止',
                '/api/v1/loop/login': '静默播放登录',
                '/api/v1/finger/frame': '推帧取标记',
                '/api/v1/finger/algorithm': '指尖算法开关',
                '/api/v1/finger/status': '指尖算法状态',
            },
            'segments': {
                'memory': '记忆', 'search': '检索', 'doc': '文档',
                'android': '安卓', 'build': '构建安装',
                'services': '服务', 'start': '启动', 'stop': '停止', 'restart': '重启',
                'logs': '日志', 'detail': '详情', 'stream': '实时流',
                'files': '文件', 'content': '内容', 'rename': '重命名',
                'delete': '删除', 'write': '写入', 'snapshot': '快照',
                'devices': '设备', 'busy': '繁忙开关',
                'auto-relaunch': '自动拉起',
                'health': '健康', 'sentiment': '情绪', 'decision': '决策',
                'announcement': '公告', 'bottom': '低吸',
                'catalog': '能力清单', 'capabilities': '能力清单',
                'market': '行情', 'quote': '行情', 'global': '全球指数', 'gold': '上海金',
                'sox': '费城半导体', 'stock': '个股',
                'quota': '配额', 'overview': '总览', 'checkin': '签到',
                'schedule': '定时任务', 'tasks': '任务清单', 'enabled': '开关', 'time': '时刻',
                'run': '立即运行', 'remove': '删除排班', 'restore': '恢复排班',
                'learner': '记忆提炼', 'cleanup': '临时清理',
                'loop': '静默播放', 'start': '启动',
                'finger': '指尖跟踪', 'frame': '推帧', 'algorithm': '算法',
                'frp88_checkin': '隧道签到', 'meta_checkin': '元衡签到',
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
_API_MODULE_ORDER = ['状态', '日志', '服务控制', '设备', '隧道', '额度', '模型', '文件',
                     '低吸', '定时任务', '静默播放', '指尖跟踪', '行情', '记忆', '安卓',
                     '真题转录', 'B站提取', '插件', 'Git', '密钥', '系统']
_API_MODULES = {}
for _m, _rs in {
    '状态': [('mgmt', 'GET', '/status'), ('mgmt', 'GET', '/api/v1/discovery')],
    '日志': [('mgmt', 'GET', '/api/v1/logs'), ('mgmt', 'GET', '/api/v1/logs/detail'),
             ('mgmt', 'GET', '/api/v1/logs/stream')],
    '服务控制': [('mgmt', 'POST', '/api/v1/services/{id}/{operation}'),
                ('mgmt', 'POST', '/api/v1/services/auto-relaunch'), ('mgmt', 'POST', '/api/restart')],
    '设备': [('mgmt', 'POST', '/api/v1/devices/{key}/busy')],
    '隧道': [('mgmt', 'GET', '/api/v1/tunnel/quota'), ('mgmt', 'GET', '/api/v1/tunnel/overview'),
             ('mgmt', 'POST', '/api/v1/tunnel/checkin')],
    '额度': [('mgmt', 'GET', '/api/v1/providers/credentials'),
             ('mgmt', 'POST', '/api/v1/providers/meta/checkin'),
             ('mgmt', 'GET', '/api/v1/quota/baseline'), ('mgmt', 'POST', '/api/v1/quota/baseline')],
    '模型': [('mgmt', 'GET', '/api/v1/harness/models'),
             ('mgmt', 'POST', '/api/v1/harness/models/toggle'),
             ('mgmt', 'POST', '/api/v1/harness/models/upsert'),
             ('mgmt', 'POST', '/api/v1/harness/models/remove')],
    '文件': [('mgmt', 'GET', '/api/v1/files'), ('mgmt', 'GET', '/api/v1/files/content'),
             ('mgmt', 'POST', '/api/v1/files/rename'), ('mgmt', 'POST', '/api/v1/files/delete'),
             ('mgmt', 'POST', '/api/v1/files/write')],
    '低吸': [('mgmt', 'GET', '/api/v1/lowxi/stocks'), ('mgmt', 'POST', '/api/v1/lowxi/stocks'),
             ('mgmt', 'DELETE', '/api/v1/lowxi/stocks/{symbol}')],
    '定时任务': [('mgmt', 'GET', '/api/v1/schedule/tasks'), ('mgmt', 'GET', '/api/v1/schedule/tasks/{id}'),
                ('mgmt', 'POST', '/api/v1/schedule/tasks/{id}/enabled'),
                ('mgmt', 'POST', '/api/v1/schedule/tasks/{id}/time'),
                ('mgmt', 'POST', '/api/v1/schedule/tasks/{id}/run'),
                ('mgmt', 'POST', '/api/v1/schedule/tasks/{id}/remove'),
                ('mgmt', 'POST', '/api/v1/schedule/tasks/{id}/restore')],
    '静默播放': [('mgmt', 'GET', '/api/v1/loop/status'), ('mgmt', 'POST', '/api/v1/loop/resolve'),
                ('mgmt', 'POST', '/api/v1/loop/start'), ('mgmt', 'POST', '/api/v1/loop/stop'),
                ('mgmt', 'POST', '/api/v1/loop/login')],
    '指尖跟踪': [('mgmt', 'POST', '/api/v1/finger/frame'), ('mgmt', 'POST', '/api/v1/finger/algorithm'),
                ('mgmt', 'GET', '/api/v1/finger/status')],
    '行情': [('tools', 'GET', '/v1/market')],
    '记忆': [('tools', 'GET', '/v1/memory'), ('tools', 'POST', '/v1/memory/dupcheck'),
             ('tools', 'POST', '/v1/memory/verify'), ('tools', 'GET', '/v1/archive/digest'),
             ('tools', 'GET', '/v1/archive/ledger'), ('tools', 'POST', '/v1/archive/ledger')],
    '安卓': [('tools', 'POST', '/v1/android/pair'), ('tools', 'POST', '/v1/android/reconnect'),
             ('tools', 'POST', '/v1/android/build'), ('tools', 'GET', '/v1/android/busy'),
             ('tools', 'POST', '/v1/android/busy')],
    '真题转录': [('tools', 'POST', '/v1/practice/exam/inspect'),
                ('tools', 'POST', '/v1/practice/exam/page-images'),
                ('tools', 'POST', '/v1/practice/exam/parse')],
    'B站提取': [('tools', 'GET', '/v1/bili')],
    '插件': [('tools', 'POST', '/v1/plugins/persist')],
    'Git': [('tools', 'POST', '/v1/git/sync')],
    '密钥': [('tools', 'GET', '/v1/secret'), ('tools', 'GET', '/v1/secret/{category}'),
             ('tools', 'POST', '/v1/secret/{category}')],
    '系统': [('mgmt', 'GET', '/help'), ('mgmt', 'GET', '/api/v1/mac/processes'),
             ('mgmt', 'POST', '/api/v1/mac/processes/close'), ('mgmt', 'GET', '/api/v1/api-docs'),
             ('tools', 'GET', '/health'), ('tools', 'GET', '/health/live'),
             ('tools', 'GET', '/health/ready'), ('tools', 'GET', '/help'),
             ('tools', 'GET', '/v1/system'), ('tools', 'GET', '/v1/catalog')],
}.items():
    for _r in _rs:
        _API_MODULES[_r] = _m


def _api_docs_payload():
    """合并两面接口清单 + 调用热度，按功能模块分组（守护 App「接口文档」页数据源）。"""
    from . import tools as _tools  # tools 依赖 control，只能函数内延迟导入避免循环
    grouped = {}
    for plane, routes in (('mgmt', control_help()['routes']), ('tools', _tools.tool_help()['routes'])):
        for r in routes:
            mod = _API_MODULES.get((plane, r['method'], r['path']), '其他')
            u = api_usage.usage_for(r['method'], r['path'])
            item = {'method': r['method'], 'path': r['path'], 'plane': plane,
                    'purpose': r.get('purpose', ''), 'params': r.get('params') or {},
                    'heat': u['heat'], 'total': u['total'],
                    'lastUsed': u['lastUsed'], 'recent7': u['recent7'], 'recent': u['recent']}
            grouped.setdefault(mod, []).append(item)
    modules = [{'name': m, 'routes': grouped.pop(m)} for m in _API_MODULE_ORDER if m in grouped]
    modules.extend({'name': m, 'routes': rs} for m, rs in grouped.items())
    return {'ok': True, 'modules': modules}


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_):
        return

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
            self.send_header('Content-Disposition',
                             f'attachment; filename="{attachment_name}"')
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
        if port not in {meta['port'] for meta in config.FIXED_SERVICES.values()}:
            self.send_json({'ok': False, 'error': 'bad-request',
                            'message': 'port 必须是服务清单内的端口'}, 400)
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
                for dis, det in service_log_pairs(
                        path.read_text(encoding='utf-8', errors='replace').splitlines())[-tail:]:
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
                        offset += nl + 1
                        if port == config.TUNNEL_LOG_PORT:
                            raw = util.strip_ansi(chunk[:nl + 1].decode('utf-8', errors='replace'))
                            fresh = [ln.strip() for ln in raw.splitlines() if ln.strip()]
                        else:
                            fresh = chunk[:nl + 1].decode('utf-8', errors='replace').splitlines()
                        for dis, det in service_log_pairs(fresh):
                            emit({'line': dis, 'detail': det})
                time.sleep(LOG_STREAM_TICK)
        except (OSError, ValueError):
            pass  # 客户端断开/写超时：正常结束流

    def _handle_get(self):
        self.record_api_call()
        parsed = urllib.parse.urlparse(self.path)
        self._req_in = {'query': dict(urllib.parse.parse_qs(parsed.query))}
        self._target_port = None
        if self._device_denied(urllib.parse.parse_qs(parsed.query)):
            return
        if parsed.path == '/api/v1/api-docs':
            self.send_json(_api_docs_payload())
            return
        if parsed.path in ('/.well-known/dsh.json', '/api/v1/discovery'):
            service = urllib.parse.parse_qs(parsed.query).get('service', ['harness'])[0].lower()
            if service not in ('harness', 'practice'):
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
                self.send_json({'schema': 'dsh.discovery.v1', 'service': 'practice', 'routes': routes, 'port': port})
            else:
                self.send_json(snapshot.daemon_discovery())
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
            if port and port.isdigit() and int(port) in {meta['port'] for meta in config.FIXED_SERVICES.values()}:
                try:
                    # 隧道（10585）读 frpc 运行日志；其余服务读控制操作日志。
                    if int(port) == config.TUNNEL_LOG_PORT:
                        all_lines = tunnel.tunnel_runtime_lines()
                    elif int(port) == config.GOOSE_PORT:
                        # goose：读托管进程运行日志（unified-goose.log）。
                        all_lines = (config.LOGS / 'unified-goose.log').read_text(
                            encoding='utf-8', errors='replace').splitlines()
                    else:
                        all_lines = (config.API_LOGS / f'{int(port)}.log').read_text(
                            encoding='utf-8', errors='replace').splitlines()
                    pairs = service_log_pairs(all_lines)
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
            if port and port.isdigit() and n >= 0 and \
                    int(port) in {meta['port'] for meta in config.FIXED_SERVICES.values()}:
                try:
                    lines = _log_source_path(int(port)).read_text(
                        encoding='utf-8', errors='replace').splitlines()
                    if n < len(lines):
                        rec = util.parse_api_record(lines[n])
                        if rec:
                            detail = {'m': rec.get('m'), 'path': rec.get('p'),
                                      'in': rec.get('in'), 'status': rec.get('status'),
                                      'out': rec.get('out'), 't': rec.get('t'),
                                      'via': rec.get('via')}
                except OSError:
                    pass
            self.send_json({'ok': detail is not None, 'detail': detail})
        elif parsed.path == '/api/v1/logs/stream':
            self._stream_logs(urllib.parse.parse_qs(parsed.query))
        elif parsed.path in ('/api/v1/tunnel/quota',):
            self.send_json(frp88.tunnel_quota())
        elif parsed.path in ('/api/v1/tunnel/overview',):
            force = urllib.parse.parse_qs(parsed.query).get('refresh', ['0'])[0] in ('1', 'true', 'yes')
            self.send_json(frp88.tunnel_overview(force=force))
        elif parsed.path in ('/api/v1/lowxi/stocks',):
            # 低吸自选列表（守护 App「低吸」页）：读开放，行情与信号仍实时抓 /v1/market
            from . import lowxi
            self.send_json({'ok': True, 'stocks': lowxi.list_stocks()})
        elif parsed.path == '/api/v1/providers/credentials':
            # 额度页密钥仓库：App 首次进页面取一次，之后四家供应商接口由手机自己直连（守护不再代跑、不再缓存）
            self.send_json(snapshot.provider_credentials())
        elif parsed.path == '/api/v1/quota/baseline':
            # b.ai 今日消耗的差值基准（当天 0 点那一班记的余额）；今天还没有基线时 date/credits 为 null
            self.send_json(bai_quota.baseline())
        elif parsed.path == '/api/v1/repair/models':
            try:
                self.send_json(repair.models())
            except Exception as exc:
                self.send_json({'ok': False, 'error': 'repair-models-unavailable', 'message': str(exc)}, 502)
        elif parsed.path == '/api/v1/harness/models':
            try:
                self.send_json(model_catalog.list_models())
            except Exception as exc:
                self.send_json({'ok': False, 'error': 'models-unavailable', 'message': str(exc)}, 502)
        elif parsed.path == '/api/v1/mac/processes':
            self.send_json({'ok': True, 'processes': snapshot.mac_processes(), 'apps': snapshot.mac_apps(), 'updatedAt': util.now_iso_utc()})
        elif parsed.path in ('/api/v1/files', '/api/v1/files/content'):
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
            else:
                payload = files.read_file(
                    params.get('path', [''])[0],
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
        elif parsed.path == '/api/v1/loop/status':
            # 静默播放进度（守护 App「静默播放」页轮询）：只读本机状态文件，绝不打上游
            self.send_json(loop.status())
        elif parsed.path == '/api/v1/finger/status':
            # 指尖跟踪算法服务状态（守护 App 手指跟踪页轮询）
            from . import finger
            self.send_json(finger.status())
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
        if length <= 0 or length > max_bytes:
            self._body_cache = None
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

    def do_DELETE(self):
        """DELETE 只服务低吸自选删除；错误同样必须回 JSON，不让连接凭空中断。"""
        try:
            if self._cross_origin_denied():
                return
            self._handle_delete()
        except Exception as exc:
            try:
                self.send_json({'ok': False, 'error': 'internal-error', 'message': str(exc)}, 500)
            except OSError:
                pass

    def _handle_delete(self):
        self.record_api_call()
        self._req_in = {}
        self._target_port = None
        if self._device_denied():
            return
        lowxi_del = re.fullmatch(r'/api/v1/lowxi/stocks/([0-9]{6})', self.path.rstrip('/'))
        if lowxi_del:
            from . import lowxi
            removed, stocks = lowxi.remove_stock(lowxi_del.group(1))
            self.send_json({'ok': True, 'removed': removed, 'stocks': stocks})
            return
        self.send_json({'ok': False, 'error': 'not-found',
                        'message': 'DELETE 只支持 /api/v1/lowxi/stocks/{symbol}'}, 404)

    def _handle_post(self):
        self.record_api_call()
        # 保存文件要带整篇正文，请求体上限单独放宽；其余 POST 维持原来的小上限
        body_cap = 600 * 1024 if self.path.rstrip('/') == '/api/v1/files/write' else 64 * 1024
        if self.path.rstrip('/') == '/api/v1/finger/frame':
            # 平板推来的 JPEG 帧（base64 塞在 JSON 里），正文比一般接口大得多
            body_cap = 512 * 1024
        body = self.read_json_body(body_cap)
        self._req_in = {'body': body} if body is not None else {}
        if self.path.rstrip('/') == '/api/v1/finger/frame' and body is not None:
            # 帧正文是 base64 图片，进接口记录会把日志撑爆；只留摘要
            jpeg = body.get('jpeg') if isinstance(body, dict) else None
            self._req_in = {'frameId': body.get('frameId') if isinstance(body, dict) else None,
                            'jpegBytes': len(jpeg) if isinstance(jpeg, str) else 0}
        self._target_port = None
        if self._device_denied():
            return
        # 指尖跟踪：平板把帧推上来（公网走隧道进管理面），同一次响应里带回标记。
        # 这样平板不必反向拉流，也就不需要 adb 链路，人在外面也能用。
        finger_path = self.path.rstrip('/')
        if finger_path == '/api/v1/finger/frame':
            from . import finger
            if not isinstance(body, dict):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体要是一段 JSON：{"jpeg": "<base64>", "frameId": 1}'}, 400)
                return
            if not isinstance(body.get('jpeg'), str) or not body.get('jpeg'):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': 'jpeg 必须是非空的 base64 字符串'}, 400)
                return
            self.send_json(finger.frame(body))
            return
        if finger_path == '/api/v1/finger/algorithm':
            from . import finger
            if not isinstance(body, dict) or not isinstance(body.get('enabled'), bool):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体要是一段 JSON：{"enabled": true|false}'}, 400)
                return
            self.send_json(finger.algorithm(body))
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
        # 设备繁忙开关：App 首页设备卡点击切换（tablet/phone），键折算复用工具面逻辑。
        # 本机/非本机都能控制——开关保护的是「构建安装与落设备测试」，与发起方无关。
        # tools 反向继承 control.Handler，只能在这里惰性导入（进程早已加载完，无循环成本）。
        busy_match = re.fullmatch(r'/api/v1/devices/([^/]+)/busy', self.path.rstrip('/'))
        if busy_match:
            from . import tools as toolplane
            device_key = urllib.parse.unquote(busy_match.group(1)).strip().lower()
            if device_key not in config.DEVICE_MODELS:
                self.send_json({'ok': False, 'error': 'unknown-device',
                                'message': '设备只认 tablet / phone，收到: %s' % (device_key or '空')}, 404)
                return
            if body is None:
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体要是一段 JSON，busy 字段给 true/false'}, 400)
                return
            busy = body.get('busy')
            if not isinstance(busy, bool):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': 'busy 必须是布尔值（true=繁忙，false=空闲）'}, 400)
                return
            toolplane.set_busy({'deviceSerial': device_key, 'busy': busy,
                                'note': '守护 App 设备卡开关'})
            self.send_json({'ok': True, 'device': device_key, 'applied': busy,
                            'devices': snapshot.devices()}, 200)
            return
        # 模型管理（守护 App「模型」页 + 外部接口）：真相源是守护侧模型库，
        # 每次改动只投影到 Goose（供应商 JSON + 重启）。
        model_action = {'/api/v1/harness/models/toggle': 'toggle',
                        '/api/v1/harness/models/upsert': 'upsert',
                        '/api/v1/harness/models/remove': 'remove'}.get(self.path.rstrip('/'))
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
        if self.path.rstrip('/') in ('/api/v1/providers/meta/checkin',):
            self.send_json(snapshot.meta_checkin())
            return
        # 静默播放（音乐人任务自循环）启停与登录：本路由只做进程管理与状态回包，
        # 播放与上报全在 player/loop.mjs 里走网易云官方网页播放器完成。
        # /api/v1/loop/resolve 把「163cn.tv / music.163.com / 数字 ID」拆成 kind+songs[],
        # 让 App 进页前能预览「是不是歌单 / 几首 / 哪几首」，避免「我以为是单曲结果点完才看见循环歌单」。
        loop_action = {'/api/v1/loop/resolve': 'resolve',
                       '/api/v1/loop/start': 'start',
                       '/api/v1/loop/stop': 'stop',
                       '/api/v1/loop/login': 'login'}.get(self.path.rstrip('/'))
        if loop_action:
            if loop_action == 'resolve':
                inp = body.get('input', '') if isinstance(body, dict) else ''
                payload = loop.resolve(inp)
            elif loop_action == 'start':
                playlist = body.get('playlist') if isinstance(body, dict) else None
                song = str(body.get('songId', '')).strip() if isinstance(body, dict) else ''
                kind = str(body.get('kind', '')).strip() if isinstance(body, dict) else ''
                name = str(body.get('name', '')).strip() if isinstance(body, dict) else ''
                try:
                    target = int(body.get('target', 650)) if isinstance(body, dict) else 650
                    gap = int(body.get('gap', 20)) if isinstance(body, dict) else 20
                except (TypeError, ValueError):
                    self.send_json({'ok': False, 'error': 'bad-request',
                                    'message': 'target 与 gap 必须是整数'}, 400)
                    return
                if isinstance(playlist, list) and playlist:
                    payload = loop.start('', target, gap, playlist=playlist, name=name, kind=kind)
                else:
                    payload = loop.start(song, target, gap)
            elif loop_action == 'stop':
                payload = loop.stop()
            else:
                payload = loop.login()
            code = 200 if payload.get('ok') else (400 if payload.get('error') == 'bad-request' else 409)
            self.send_json(payload, code)
            return
        if self.path.rstrip('/') in ('/api/v1/quota/baseline',):
            # App 读到余额顺手补锚：只在今天还没有基线时落笔（基线的定义是当天最早一次余额，
            # 晚到的值不许覆盖更早的），已经有就原样回它。credits 非法一律不落笔。
            credits = body.get('credits') if isinstance(body, dict) else None
            self.send_json(bai_quota.anchor_from_app(credits))
            return
        # 低吸自选增删（守护 App「低吸」页）：库在守护侧 SQLite；设备闸门已由顶部
        # _device_denied 统一过（回环免校验，局域网/公网需允许清单），此处不再重复拦。
        if self.path.rstrip('/') == '/api/v1/lowxi/stocks':
            from . import lowxi
            if body is None or not isinstance(body.get('symbol'), str):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体要是一段 JSON，symbol 字段给 6 位股票代码'}, 400)
                return
            ok, msg, stocks = lowxi.add_stock(body['symbol'])
            self.send_json({'ok': ok, 'message': msg, 'stocks': stocks},
                           200 if ok else 400)
            return
        lowxi_del = re.fullmatch(r'/api/v1/lowxi/stocks/([0-9]{6})', self.path.rstrip('/'))
        if lowxi_del:
            # POST 兼容入口：App 用 POST /api/v1/lowxi/stocks/delete 也可；这里同时收
            # DELETE 语义落在 POST 上（部分 HTTP 栈对 DELETE 带体不友好）。
            from . import lowxi
            removed, stocks = lowxi.remove_stock(lowxi_del.group(1))
            self.send_json({'ok': True, 'removed': removed, 'stocks': stocks})
            return
        if self.path == '/api/v1/mac/processes/close':
            if body is None or not isinstance(body.get('pid'), int):
                self.send_json({'ok': False, 'error': 'bad-request', 'message': 'pid 必须是整数'}, 400)
                return
            ok, message = proc.stop_external_pid(body['pid'])
            self.send_json({'ok': ok, 'message': message, 'pid': body['pid']}, 200 if ok else 400)
            return
        if self.path in ('/api/v1/files/rename', '/api/v1/files/delete', '/api/v1/files/write'):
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
            # 停/起名单必须同为 MANAGED_SERVICES：旧写法硬编码三个名字，goose 停了不会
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
                                'message': '自动拉起开启中，服务退出会立即被拉回；请先关闭首页「自动拉起」再手动停止',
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

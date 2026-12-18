"""HTTP 控制面：路由、单服务启停与 /help 接口说明。

这是守护程序对外的**唯一沟通入口**：所有外部操作（查询/启停/日志/签到）都走这里，
包内实现不向外部暴露任何直接调用。
接口清单以 GET /help 为准，路由见 control_help()。
"""
import urllib.parse

from . import api_usage, config, edition
from .api import (AsrApi, BridgeApi, DownloadApi, FilesApi, LogsApi, ManjuApi, MediaApi,
                  RulesApi, ServicesApi, SkillsApi, SystemApi, UnitsApi)
from .http_base import BaseHandler, request_origin  # noqa: F401 — 对外仍是 control.request_origin


def control_help():
    services = []
    for sid, meta in config.FIXED_SERVICES.items():
        if not edition.service_enabled(sid):
            continue  # lite 版：隧道/联网搜索在 Windows 上没有对应物，自述里也不列
        aliases = sorted(k for k, v in config.CONTROL_IDS.items() if v == sid)
        entry = {'id': sid, 'name': meta['name'], 'port': meta['port'], 'control_ids': aliases}
        if meta.get('schedule_task'):
            # 带 schedule_task 的常驻能力型服务没有独立 start/stop：启停落在排班单元的动作上
            # （POST /api/v1/units/{id}/actions/disable），端口为 0 不占监听。
            entry['schedule_task'] = meta['schedule_task']
        services.append(entry)
    doc = {
        'ok': True,
        'service': config.GATEWAY_NAME,
        'name': 'Guard 管理面（supervisor）',
        'version': config.GATEWAY_VERSION,
        'base_url': f'http://{config.LOOPBACK}:{config.CONTROL_PORT}',
        'auth': (f'本机（回环）与局域网来源免校验；只有公网隧道来源必须携带清单内 X-Device-ID（或 device_id 参数），'
                 f'清单 {config.DEVICE_ALLOWLIST} 与文件管理共用；公网入口由 frpc 拨本机局域网 IP 转入，按来源通道判成隧道。'
                 f'免设备标识的还有静态与安装包目录：/dl/*（含 versions.json 更新检查）、/h5/*、/s/* 分享链接'),
        'faces': [
            {'id': 'management', 'port': config.CONTROL_PORT, 'bind': config.CONTROL_HOST,
             'purpose': '本面：局域网管理控制（状态/启停/日志/隧道），局域网免校验，隧道来源需 X-Device-ID 白名单'},
            {'id': 'tools', 'port': config.CONTROL_PORT, 'bind': config.CONTROL_HOST,
             'routes': '/v1/*',
             'purpose': '工具路由与管理路由同监听；默认只允许本机与局域网，接口页的隧道开关打开后带 X-Device-ID 可从隧道调用（403 TUNNEL_ROUTE_DENIED）；自述见 GET /help 的 tools 键'},
        ],
        'conventions': {
            '写操作': 'POST /api/v1/units/{id}/actions/{verb} 是唯一动作通道：服务 start/stop/restart、任务 run/enable/disable/set-time/remove/restore（自动拉起开启时服务 stop 被 409 拒绝，先关开关才能手动停；start/restart 同时撤销该服务的自愈放弃标记）；守护级开关走 POST /api/v1/settings；POST /api/restart 只重启守护托管的业务服务',
            '重启': f'守护程序代码更新后只能由 launchd 重启（launchctl kickstart -k gui/$(id -u)/com.guard.daemon）；不得用 POST /api/restart 代替。工具面内嵌于守护进程同一监听（/v1/* 路由），随守护一起重启',
            '日志': '/api/v1/logs 的 port 为 10585 时读隧道 frpc 运行日志，其余读控制操作日志；健康检查轮询行不回显',
            '文档': '本表默认只回一级菜单（按功能分组的菜单键），?module=某组 只回那一组的接口详情，?full=1 回全量；AI 工具接口清单在 tools 键；工具面契约见 toolplane/openapi.yaml',
            '边界': f'守护程序内部实现（guard/ 包）不对外暴露，外部唯一入口为本监听面（{config.CONTROL_PORT}）；AI 工具路由（/v1/*）默认只允许本机回环，逐接口隧道开关打开后带 X-Device-ID 可从外网调用',
            '文件': f'文件浏览（列目录/读文本）从隧道来源访问时必须携带 X-Device-ID 且该标识在允许清单 {config.DEVICE_ALLOWLIST} 内（本机与局域网免校验）；改名与删除仅通过受保护的 POST 接口，删除只移入废纸篓',
        },
        'routes': [
            {'method': 'GET', 'path': '/help', 'aliases': ['/api/v1/help']},
            {'method': 'GET', 'path': '/api/v1/discovery', 'aliases': ['/.well-known/guard.json', '/.well-known/dsh.json']},
            {'method': 'GET', 'path': '/h5/{plugin}/{file}'},
            {'method': 'GET', 'path': '/dl/{file}'},
            {'method': 'GET', 'path': '/api/v1/share'},
            {'method': 'POST', 'path': '/api/v1/share/create'},
            {'method': 'POST', 'path': '/api/v1/share/revoke'},
            {'method': 'GET', 'path': '/s/{token}'},
            {'method': 'GET', 'path': '/api/v1/search/all'},

            {'method': 'GET', 'path': '/api/v1/memory'},
            {'method': 'GET', 'path': '/api/v1/api-docs/md'},
            {'method': 'GET', 'path': '/api/v1/overview'},
            {'method': 'GET', 'path': '/api/v1/logs', 'aliases': ['/logs']},
            {'method': 'GET', 'path': '/api/v1/logs/detail'},
            {'method': 'GET', 'path': '/api/v1/logs/stream'},
            {'method': 'GET', 'path': '/api/v1/tunnel/quota'},
            {'method': 'POST', 'path': '/api/v1/tunnel/route'},
            {'method': 'GET', 'path': '/api/v1/providers/credentials'},
                {'method': 'GET', 'path': '/api/v1/h5/tools'},
            {'method': 'GET', 'path': '/api/v1/h5/pull'},
            {'method': 'GET', 'path': '/api/v1/browser/bookmarks'},
            {'method': 'POST', 'path': '/api/v1/browser/bookmarks/save'},
            {'method': 'POST', 'path': '/api/v1/browser/bookmarks/delete'},
            {'method': 'POST', 'path': '/api/v1/browser/download'},
            {'method': 'GET', 'path': '/api/v1/browser/downloads'},
            {'method': 'POST', 'path': '/api/v1/browser/downloads/delete'},
            {'method': 'GET', 'path': '/api/v1/vault/items'},
            {'method': 'POST', 'path': '/api/v1/vault/token'},
            {'method': 'POST', 'path': '/api/v1/vault/item'},
            {'method': 'POST', 'path': '/api/v1/vault/item/save'},
            {'method': 'POST', 'path': '/api/v1/vault/item/delete'},
            {'method': 'POST', 'path': '/api/v1/vault/import'},
            {'method': 'GET', 'path': '/api/v1/stocks/quotes'},
            {'method': 'GET', 'path': '/api/v1/asset-graph'},
            {'method': 'GET', 'path': '/api/v1/models'},
            {'method': 'POST', 'path': '/api/v1/models/toggle'},
            {'method': 'POST', 'path': '/api/v1/models/upsert'},
            {'method': 'POST', 'path': '/api/v1/models/remove'},
            {'method': 'GET', 'path': '/api/v1/tunnel/overview'},
            {'method': 'GET', 'path': '/api/v1/mac/processes'},
            {'method': 'POST', 'path': '/api/v1/mac/processes/close'},
            {'method': 'GET', 'path': '/api/v1/mac/volume'},
            {'method': 'POST', 'path': '/api/v1/mac/volume'},
            {'method': 'GET', 'path': '/api/v1/files'},
            {'method': 'GET', 'path': '/api/v1/files/content'},
            {'method': 'GET', 'path': '/api/v1/files/raw'},
            {'method': 'GET', 'path': '/api/v1/files/preview'},
            {'method': 'GET', 'path': '/api/v1/files/zip-list'},
            {'method': 'POST', 'path': '/api/v1/files/upload'},
            {'method': 'GET', 'path': '/api/v1/files/zip-entry'},
            {'method': 'POST', 'path': '/api/v1/files/rename'},
            {'method': 'POST', 'path': '/api/v1/files/delete'},
            {'method': 'POST', 'path': '/api/v1/files/write'},
            {'method': 'POST', 'path': '/api/v1/files/compress'},
            {'method': 'GET', 'path': '/api/v1/rules'},
            {'method': 'GET', 'path': '/api/v1/skills'},
            {'method': 'GET', 'path': '/api/v1/skills/{name}'},
            {'method': 'POST', 'path': '/api/v1/rules/edit'},
            {'method': 'POST', 'path': '/api/v1/rules/delete'},
            {'method': 'GET', 'path': '/api/v1/scan/status'},
            {'method': 'POST', 'path': '/api/v1/scan/enhance'},
            {'method': 'POST', 'path': '/api/v1/scan/pdf'},
            {'method': 'POST', 'path': '/api/v1/settings'},
            {'method': 'GET', 'path': '/api/v1/settings'},
            {'method': 'GET', 'path': '/api/v1/update'},
            {'method': 'POST', 'path': '/api/v1/update/check'},
            {'method': 'POST', 'path': '/api/v1/update/apply'},
            {'method': 'POST', 'path': '/api/v1/tunnel/checkin'},
            {'method': 'GET', 'path': '/api/v1/websearch/status'},
            {'method': 'GET', 'path': '/api/v1/bridge/sessions'},
            {'method': 'POST', 'path': '/api/v1/bridge/abort'},
            {'method': 'POST', 'path': '/api/v1/bridge/revert'},
            {'method': 'GET', 'path': '/api/v1/bridge/session'},
            {'method': 'GET', 'path': '/api/v1/bridge/models'},
            {'method': 'GET', 'path': '/api/v1/bridge/model'},
            {'method': 'POST', 'path': '/api/v1/bridge/model'},
            {'method': 'POST', 'path': '/api/v1/bridge/prompt'},
            {'method': 'GET', 'path': '/api/v1/bridge/inbox'},
            {'method': 'POST', 'path': '/api/v1/bridge/inbox/remove'},
            {'method': 'GET', 'path': '/api/v1/bridge/events'},
            {'method': 'GET', 'path': '/api/v1/chat/events'},
            {'method': 'GET', 'path': '/api/v1/chat/snapshot'},
            {'method': 'POST', 'path': '/api/v1/bridge/question/reply'},
            {'method': 'POST', 'path': '/api/v1/bridge/question/reject'},
            {'method': 'POST', 'path': '/api/v1/bridge/permission/reply'},
            {'method': 'POST', 'path': '/api/v1/bridge/session/delete'},
            {'method': 'POST', 'path': '/api/v1/bridge/session/fork'},
            {'method': 'POST', 'path': '/api/v1/bridge/session/lock'},
            {'method': 'POST', 'path': '/api/v1/bridge/compact'},
            {'method': 'POST', 'path': '/api/v1/voice/stop'},
            {'method': 'GET', 'path': '/api/v1/units'},
            {'method': 'GET', 'path': '/api/v1/units/{id}'},
            {'method': 'POST', 'path': '/api/v1/units/{id}/actions/{verb}'},
            {'method': 'GET', 'path': '/api/v1/snapshot'},
            {'method': 'GET', 'path': '/api/v1/records'},
            {'method': 'GET', 'path': '/api/v1/manju/follows'},
            {'method': 'POST', 'path': '/api/v1/manju/follow'},
            {'method': 'POST', 'path': '/api/v1/manju/unfollow'},
            {'method': 'POST', 'path': '/api/v1/manju/ack'},
            {'method': 'POST', 'path': '/api/v1/manju/ack-all'},
            {'method': 'POST', 'path': '/api/v1/manju/check'},
            {'method': 'GET', 'path': '/api/v1/manju/discover'},
            {'method': 'GET', 'path': '/api/v1/manju/ranking'},
            {'method': 'GET', 'path': '/api/v1/manju/releases'},
            {'method': 'GET', 'path': '/api/v1/manju/search'},
            {'method': 'POST', 'path': '/api/v1/manju/covers'},
            # 手机语音输入（方寸）：默认开，出门在外也要能听写
            {'method': 'POST', 'path': '/api/v1/asr/warm'},
            {'method': 'POST', 'path': '/api/v1/asr/dictate'},
            {'method': 'GET', 'path': '/api/v1/asr/hotwords'},
            {'method': 'POST', 'path': '/api/v1/asr/hotwords'},
            # 安装包与运行时修复：只在电脑上操作，隧道开关默认关
            {'method': 'GET', 'path': '/api/v1/apks'},
            {'method': 'GET', 'path': '/api/v1/apk'},
            {'method': 'GET', 'path': '/api/v1/repair/models'},
            {'method': 'POST', 'path': '/api/v1/repair/run'},
            {'method': 'POST', 'path': '/api/v1/websearch/search'},
            {'method': 'POST', 'path': '/api/v1/websearch/fetch'},
            {'method': 'GET', 'path': '/api/v1/tools'},
            {'method': 'GET', 'path': '/api/v1/api-docs'},
            {'method': 'POST', 'path': '/api/restart', 'aliases': ['/restart']},
        ],
        'dict': {
            # 接口翻译词典：客户端（守护 APP）从这里拉取，单一真相源，改词典不需要发版 APP
            'paths': {
                '/help': '接口自述',
                '/api/v1/tunnel/overview': '隧道总览',
                '/api/v1/tunnel/checkin': '隧道签到',
                '/api/v1/tunnel/route': '接口隧道开关',
                '/api/v1/tunnel/quota': '隧道配额',
                '/api/v1/providers/credentials': '额度密钥',
                '/api/v1/discovery': '路由探测',
                '/api/v1/settings': '守护开关',
                '/api/v1/update': '守护更新状态',
                '/api/v1/update/check': '检查守护更新',
                '/api/v1/update/apply': '拉取守护更新',
                '/api/v1/websearch/status': '联网搜索服务自述',
                '/api/v1/bridge/sessions': 'Bridge 会话列表',
                '/api/v1/bridge/session': 'Bridge 会话历史',
                '/api/v1/bridge/session/delete': '删除 Bridge 会话',
                '/api/v1/bridge/session/fork': '会话分叉',
                '/api/v1/bridge/compact': '主动压缩上下文',
                '/api/v1/bridge/prompt': 'Bridge 发消息',
                '/api/v1/bridge/inbox': '排队收件箱',
                '/api/v1/bridge/inbox/remove': '撤销排队消息',
                '/api/v1/bridge/events': 'Bridge 事件流',
                '/api/v1/chat/events': '聊天事件流',
                '/api/v1/chat/snapshot': '聊天状态快照',
                '/api/v1/bridge/abort': '打断 Bridge 轮次',
                '/api/v1/bridge/revert': '撤回一条消息及之后的对话',
                '/api/v1/bridge/question/reply': '回答 AI 提问',
                '/api/v1/bridge/question/reject': '拒绝 AI 提问',
                '/api/v1/bridge/permission/reply': '应答权限框',
                '/api/v1/bridge/models': 'Bridge 模型清单',
                '/api/v1/bridge/model': '当前聊天模型选择',
                '/api/v1/voice/stop': '停止播放',
                '/api/v1/tools': '工具清单',
                '/api/v1/h5/tools': '扩展工具清点',
                '/api/v1/h5/pull': '扩展工具离线包',
                '/api/v1/stocks/quotes': 'A股实时报价',
                '/api/v1/manju/follows': '漫剧追更清单',
                '/api/v1/manju/discover': '漫剧发现（在更）',
                '/api/v1/manju/check': '漫剧立即检查更新',
                '/api/v1/manju/covers': '补漫剧封面',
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
                'health': '健康',
                'catalog': '能力清单', 'capabilities': '能力清单',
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
    # lite 版只留白名单：自述与接口清单从这张表渲染，裁在这里 App 就看不到假接口。
    doc['routes'] = edition.filter_routes('mgmt', doc['routes'])
    if edition.lite():
        # 精简版装在 Windows：launchd 那套约定不成立，照抄只会误导；隧道例外，
        # 那台机器只能从公网进，frpc 随包一起发、由守护托管。
        doc['conventions']['重启'] = ('Windows 用计划任务 FangcunGuard 重启：'
                                   'schtasks /End /TN FangcunGuard 再 /Run；或服务页点 restart')
        doc['conventions']['日志'] = '/api/v1/logs 读控制操作日志；进程日志在数据根 Core/state/guard.log'
        doc['conventions']['隧道'] = ('自带 frpc（面板「子机」，公网端口 57313），守护托管、服务页可启停；'
                                   '进程日志走 /api/v1/logs 的隧道槽位')
        doc['edition'] = edition.current()
    return doc


# ---- 接口文档（GET /api/v1/api-docs）：功能模块归类 + 调用热度 ----
# 键 (面, 方法, 路径模板)：mgmt=管理面（control_help），tools=工具面（tool_routes）。
# 模块名按用户口径直白命名（记忆/安卓/密钥…），新接口漏归类会落进「其他」，补表即可。
_API_MODULE_ORDER = ['状态', '资产', '日志', '隧道', '额度', '模型', '文件', '规则', '技能',
                     '定时任务', '指尖跟踪', '早听', 'Bridge 聊天', '行情', '记忆', '组件', '安卓',
                     '联网搜索', 'Git', '密钥', '浏览器', '系统']
_API_MODULES = {}
for _m, _rs in {
    '状态': [('mgmt', 'GET', '/api/v1/snapshot'), ('mgmt', 'GET', '/api/v1/discovery')],
    '概览': [('mgmt', 'GET', '/api/v1/overview')],
    '文档': [('mgmt', 'GET', '/api/v1/search/all'),
             ('mgmt', 'GET', '/api/v1/api-docs/md'),
             ('tools', 'GET', '/v1/api-doc/{module}')],
    # 组件库没有 md：这组路由读的是登记表生成的索引，和 App 组件页同一份数据
    '组件': [('tools', 'GET', '/v1/components/{name}')],
    '日志': [('mgmt', 'GET', '/api/v1/logs'), ('mgmt', 'GET', '/api/v1/logs/detail'),
             ('mgmt', 'GET', '/api/v1/logs/stream')],
    '资产': [('mgmt', 'GET', '/api/v1/units'), ('mgmt', 'GET', '/api/v1/units/{id}'),
             ('mgmt', 'POST', '/api/v1/units/{id}/actions/{verb}'),
             ('mgmt', 'GET', '/api/v1/asset-graph'),
             ('mgmt', 'GET', '/api/v1/snapshot'), ('mgmt', 'GET', '/api/v1/records'),
             ('mgmt', 'GET', '/api/v1/settings'), ('mgmt', 'POST', '/api/v1/settings'),
             ('mgmt', 'POST', '/api/restart')],
    '隧道': [('mgmt', 'GET', '/api/v1/tunnel/quota'), ('mgmt', 'GET', '/api/v1/tunnel/overview'),
             ('mgmt', 'POST', '/api/v1/tunnel/checkin'),
             ('mgmt', 'POST', '/api/v1/tunnel/route')],
    '额度': [('mgmt', 'GET', '/api/v1/providers/credentials')],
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
             ('mgmt', 'POST', '/api/v1/files/upload'),
             ('mgmt', 'GET', '/api/v1/share'),
             ('mgmt', 'POST', '/api/v1/share/create'),
             ('mgmt', 'POST', '/api/v1/share/revoke'),
             ('mgmt', 'GET', '/s/{token}'),
             ('tools', 'GET', '/v1/share'),
             ('tools', 'POST', '/v1/share/create'),
             ('tools', 'POST', '/v1/share/revoke')],
    '技能': [('mgmt', 'GET', '/api/v1/skills'),
             ('mgmt', 'GET', '/api/v1/skills/{name}'),
             ('tools', 'GET', '/v1/skill/{name}'),
             ('tools', 'POST', '/v1/skill/{name}'), ('tools', 'POST', '/v1/skill/{name}/delete')],
    '规则': [('mgmt', 'GET', '/api/v1/rules'),
             ('mgmt', 'POST', '/api/v1/rules/edit'),
             ('mgmt', 'POST', '/api/v1/rules/delete')],
    '定时任务': [('tools', 'GET', '/v1/schedule/tasks')],
    '联网搜索': [('mgmt', 'GET', '/api/v1/websearch/status'),
                ('tools', 'GET', '/v1/search'), ('tools', 'GET', '/v1/search/fetch')],
    '早听': [('mgmt', 'POST', '/api/v1/voice/stop')],
    'Bridge 聊天': [('mgmt', 'GET', '/api/v1/bridge/sessions'), ('mgmt', 'GET', '/api/v1/bridge/session'),
                ('mgmt', 'GET', '/api/v1/bridge/models'),
                ('mgmt', 'GET', '/api/v1/bridge/events'),
                ('mgmt', 'GET', '/api/v1/chat/events'),
                ('mgmt', 'GET', '/api/v1/chat/snapshot'),
                ('mgmt', 'GET', '/api/v1/bridge/model'), ('mgmt', 'POST', '/api/v1/bridge/model'),
                ('mgmt', 'POST', '/api/v1/bridge/session/delete'),
                ('mgmt', 'POST', '/api/v1/bridge/session/fork'),
                ('mgmt', 'POST', '/api/v1/bridge/session/lock'),
                ('mgmt', 'POST', '/api/v1/bridge/compact'),
                ('mgmt', 'POST', '/api/v1/bridge/prompt'),
                ('mgmt', 'GET', '/api/v1/bridge/inbox'),
                ('mgmt', 'POST', '/api/v1/bridge/inbox/remove'),
                ('mgmt', 'POST', '/api/v1/bridge/abort'),
                ('mgmt', 'POST', '/api/v1/bridge/revert'),
                ('mgmt', 'POST', '/api/v1/bridge/question/reply'),
                ('mgmt', 'POST', '/api/v1/bridge/question/reject'),
                ('mgmt', 'POST', '/api/v1/bridge/permission/reply')],
    '媒体': [('tools', 'GET', '/v1/bili')],
    '记忆': [('mgmt', 'GET', '/api/v1/memory'),
             ('tools', 'GET', '/v1/memory'), ('tools', 'POST', '/v1/memory/write'),
             ('tools', 'GET', '/v1/archive/digest'),
             ('tools', 'GET', '/v1/archive/ledger'), ('tools', 'POST', '/v1/archive/ledger'),
             ('tools', 'GET', '/v1/opencode/sessions'),
             ('tools', 'GET', '/v1/opencode/session/digest')],
    '安卓': [('tools', 'POST', '/v1/android/pair'), ('tools', 'POST', '/v1/android/reconnect'),
             ('tools', 'POST', '/v1/android/build'),
             ('mgmt', 'POST', '/api/v1/asr/warm'), ('mgmt', 'POST', '/api/v1/asr/dictate'),
             ('mgmt', 'GET', '/api/v1/asr/hotwords'),
             ('mgmt', 'POST', '/api/v1/asr/hotwords')],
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
    '系统': [('mgmt', 'GET', '/help'), ('mgmt', 'GET', '/api/v1/mac/processes'),
             ('mgmt', 'GET', '/api/v1/update'),
             ('mgmt', 'POST', '/api/v1/update/check'),
             ('mgmt', 'POST', '/api/v1/update/apply'),
             ('mgmt', 'POST', '/api/v1/mac/processes/close'),
             ('mgmt', 'GET', '/api/v1/mac/volume'), ('mgmt', 'POST', '/api/v1/mac/volume'),
             ('mgmt', 'GET', '/api/v1/api-docs'),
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
    '额度': '供应商密钥读取',
    '模型': '模型库开关与增删',
    '文件': '目录浏览、文本读写、压缩、上传与临时分享链接',
    '规则': 'AGENTS.md 逐条规则：清单、编辑与删除（只改点中的那一块）',
    '定时任务': '排班清单：开关、时刻、下次触发、上次结果',
    '早听': '语音播放控制',
    'Bridge 聊天': '会话、事件流、发消息、提问与权限应答',
    '行情': 'A 股/全球/板块行情、买卖决策审计、B 站提取',
    '记忆': '记忆检索与写入、归档台账、梦境报告、OpenCode 会话',
    '组件': '组件库清单与单个组件说明',
    '安卓': '无线调试配对与重连、构建安装 APK',
    '联网搜索': '联网搜索与网页正文抓取',
    'Git': '资产盘点、提交与推送',
    '密钥': '密钥库分类与平铺条目',
    '浏览器': '书签、代下载与下载台账',
    '文档': '统一检索与接口文档正文',
    '技能': 'OpenCode 自带技能与资产技能：清单（名字+描述）、单个技能正文与增删改',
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
    tool = _tools.tool_routes()
    doc = {key: mgmt[key] for key in
           ('ok', 'service', 'name', 'version', 'base_url', 'auth', 'faces', 'conventions',
            'dict', 'services', 'edition') if key in mgmt}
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
                        'AI 要调工具：这一组的路由与参数就在 routes 里，正文取 /v1/api-doc/{模块}')
        return doc
    if full:
        # 全量也走 grouped_routes：路由表本身只留 method/path，一句话说明与参数
        # 说明都在规格里，直接回 mgmt['routes'] 会给出一份没有参数的全量清单。
        doc['routes'] = [dict(item, module=name)
                         for name, items in groups for item in items if item['plane'] == 'mgmt']
        doc['tools']['routes'] = [item for _, items in groups
                                  for item in items if item['plane'] == 'tools']
        return doc
    doc['menu'] = {
        name: {'routes': len(routes),
               'plane': '/'.join(_PLANE_NAMES.get(p, p) for p in
                                 sorted({r['plane'] for r in routes})),
               'hint': _HELP_HINTS.get(name, '')}
        for name, routes in groups
    }
    doc['howTo'] = ('先看菜单挑一组，再点名取那一组：GET /help?module=资产；全量接口传 full=true。'
                    'AI 要调工具也走这一条：菜单 → 组（带参数）→ /v1/api-doc/{模块} 看正文')
    return doc


def _spec_summary(spec):
    """索引层的一句话：规格的 summary；没写就取 description 首句（到第一个句号）。"""
    if not spec:
        return ''
    summary = (spec.get('summary') or '').strip()
    if summary:
        return summary
    desc = ' '.join((spec.get('description') or '').split())
    for mark in ('。', '；'):
        if mark in desc:
            return desc.split(mark)[0] + mark
    return desc


def _spec_params(spec):
    """从规格投影入参说明：{名: 一句话}。

    参数文案只有规格一份：查询/路径参数取 parameters[].description，请求体字段取
    requestBody 的 properties 说明。同名时查询参数为准（路径参数优先于 body）。
    规格没登记的路由 spec_for 回 None，这里当作没有参数，不能让整份 /help 跟着 500。
    """
    if not spec:
        return {}
    out = {}
    for p in spec.get('params') or []:
        name = p.get('name')
        if not name:
            continue
        out[name] = (p.get('desc') or '').strip() or (p.get('type') or 'string')
    body = spec.get('body') or {}
    fields = body.get('fields') if isinstance(body, dict) else None
    for f in fields or []:
        name = f.get('name')
        if not name or name in out:
            continue
        out[name] = (f.get('desc') or '').strip() or (f.get('type') or 'string')
    return out


def grouped_routes(with_spec=True):
    """两面全部接口按功能模块分组，模块顺序归 _API_MODULE_ORDER。

    分组只有这一处实现：接口文档正文（api_doc_md）与 App 的 /api/v1/api-docs 都读它。
    以前两处各写一遍「遍历两面 + api_module_for + 规格」的循环，模块顺序与 spec 有无
    会悄悄走岔。`spec` 是 OpenAPI 规格里的入参/出参/示例（[api_spec]）；App 的接口页
    正文走静态 md，不渲染 spec，所以默认不生成，要规格字段的调用方显式传 with_spec=True。

    `summary` 是索引层的一句话（规格的 summary，没写就取 description 首句）：/help 的
    路由清单、检索命中摘要、资产图谱的路由描述读的都是它，路由表自己不再存第二份文案。
    入参说明同理：`params` 由 _spec_params 从规格投影，路由表只留 method/path/aliases。
    """
    from . import api_spec as _api_spec  # 延迟导入：PyYAML 只是文档页的增强，缺了不影响主体
    from . import tools as _tools  # tools 依赖 control，只能函数内延迟导入避免循环
    help_mgmt = control_help()
    help_tools = _tools.tool_routes()
    bases = {'mgmt': help_mgmt.get('base_url') or '', 'tools': help_tools.get('base_url') or ''}
    grouped = {}
    for plane, routes in (('mgmt', help_mgmt['routes']), ('tools', help_tools['routes'])):
        for r in routes:
            mod = api_module_for(plane, r['method'], r['path'])
            spec = _api_spec.spec_for(plane, r['method'], r['path'], bases[plane])
            item = {'method': r['method'], 'path': r['path'], 'plane': plane,
                    'summary': _spec_summary(spec), 'params': _spec_params(spec)}
            if r.get('aliases'):
                item['aliases'] = list(r['aliases'])
            if with_spec:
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
    `tunnel` 是这条接口的隧道开关状态（接口页右侧那个开关），`tunnelLocked` 表示
    连接/自述入口固定开着、不给关。
    """
    from . import tunnel_access
    modules = []
    for mod, routes in grouped_routes(with_spec=with_spec):
        items = []
        for r in routes:
            u = api_usage.usage_for(r['method'], r['path'])
            item = dict(r)
            item.update({'heat': u['heat'], 'total': u['total'], 'lastUsed': u['lastUsed'],
                         'recent7': u['recent7'], 'recent': u['recent'],
                         **tunnel_access.state_of(r['method'], r['path'])})
            items.append(item)
        modules.append({'name': mod, 'routes': items})
    return {'ok': True, 'modules': modules}


class Handler(BaseHandler, SystemApi, MediaApi, FilesApi, LogsApi, ServicesApi, BridgeApi,
              UnitsApi, AsrApi, RulesApi, SkillsApi, ManjuApi, DownloadApi):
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












    def _tunnel_route_denied(self, path):
        """管理面的逐接口闸：非回环来源只放行开了开关的 /api/*。

        /dl、/h5、/s 在调用它之前已经分流，各有各的凭据；这里只管接口。
        """
        peer = getattr(self, 'client_address', None)
        peer = peer[0] if peer else ''
        if not peer or peer.startswith('127.') or peer in ('::1', '[::1]'):
            return False
        if not str(path or '').startswith('/api/'):
            return False
        from . import tunnel_access  # 延迟导入：tools 与本模块互相引用
        if tunnel_access.allowed(self.command, path):
            return False
        self.close_connection = True
        self.send_json({'ok': False, 'error': 'tunnel-route-denied',
                        'message': '这条接口没有开隧道访问；在本机或 AI资产的接口页打开开关后再试'}, 403)
        return True

    def _handle_get(self):
        self.record_api_call()
        parsed = urllib.parse.urlparse(self.path)
        self._req_in = {'query': dict(urllib.parse.parse_qs(parsed.query))}
        self._target_port = None
        if not edition.allows('mgmt', 'GET', parsed.path):
            # lite 版裁掉的接口在这里直接 404：不读盘、不起子进程、不碰上游。
            self.send_json({'ok': False, 'error': 'not-found'}, 404)
            return
        if parsed.path.startswith('/h5/'):
            # H5 插件壳先于设备校验返回：壳里没有任何数据（数据接口照旧走白名单），
            # 而页面子资源（js/css）由 WebView 自动请求、带不上设备标识。
            self._send_h5(parsed.path)
            return
        if not edition.lite() and parsed.path.startswith('/dl/'):
            # 安装包下载同样先于设备校验：手机点链接就能下，没有业务数据可泄露。
            self._send_dl(parsed.path)
            return
        if parsed.path.startswith('/s/') or parsed.path == '/s':
            # 临时分享链接：凭 token 访问，不走设备白名单（访客设备没有标识）。
            # 只读、有时效、只覆盖被分享的那个路径；校验全在 share 模块里。
            self._send_share(parsed.path, urllib.parse.parse_qs(parsed.query))
            return
        if self._tunnel_route_denied(parsed.path):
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
                       self._get_units, self._get_asr, self._get_rules, self._get_skills,
                       self._get_manju):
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
        if not edition.allows('mgmt', 'POST', _post_path):
            self.send_json({'ok': False, 'error': 'not-found'}, 404)
            return
        if self._tunnel_route_denied(_post_path):
            return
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
        # 语音输入同理：正文是裸 PCM，不是 JSON（仅 full 版；lite 已在白名单 404）
        if not edition.lite() and urllib.parse.urlparse(self.path).path.rstrip('/') == '/api/v1/asr/dictate':
            self._handle_dictate()
            return
        body = self.read_json_body(body_cap)
        self._req_in = {'body': body} if body is not None else {}
        self._target_port = None
        if self._device_denied():
            return
        for handle in (self._post_system, self._post_media, self._post_files,
                       self._post_services, self._post_bridge, self._post_units,
                       self._post_asr, self._post_rules, self._post_manju):
            if handle(body):
                return
        self.send_json({'ok': False, 'error': 'not-found'}, 404)

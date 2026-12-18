"""版本裁剪：full（本机全量）与 lite（Windows 精简版）共用一份代码。

lite 只留方寸 App 的聊天/文件/技能/规则/模型/单元/定时任务 + 记忆/归档两域，
其余接口在入口统一 404；`/help` 与 `/api/v1/tools` 从同一张路由表渲染，所以
App 也看不到被裁掉的条目，不会出现「清单里有、调了 404」的假接口。

白名单以 (面, 方法, 路径模板) 为键，与 control._API_MODULES 同一套编号；
路径里的 `{id}` 段按任意非空段匹配（`/api/v1/units/{id}` 命中 `/api/v1/units/bridge`）。

为什么不建独立仓库、不拆模块：源码单一真相留在本仓库，Windows 只装打包产物；
裁剪点只有三处（路由、单元/排班、托管服务），都在现有结构里，不新开分支。
"""
import os
import re

FULL = 'full'
LITE = 'lite'

# 管理面保留：App 的聊天/文件/技能/规则/模型/单元/定时任务 + 记忆，以及自述与日志。
# 裁掉的：行情、B 站、搜索、分享、隧道、额度、密钥、浏览器、漫剧、语音输入、
# 安卓构建配对、Git 推送、MAC 本机控制、安装包与运行时修复。
_MGMT = (
    ('GET', '/help'),
    ('GET', '/api/v1/help'),
    ('GET', '/api/v1/discovery'),
    ('GET', '/.well-known/guard.json'),
    ('GET', '/.well-known/dsh.json'),
    ('GET', '/h5/{plugin}/{file}'),
    ('GET', '/api/v1/overview'),
    ('GET', '/api/v1/snapshot'),
    ('GET', '/api/v1/records'),
    ('GET', '/api/v1/logs'),
    ('GET', '/logs'),
    ('GET', '/api/v1/logs/detail'),
    ('GET', '/api/v1/logs/stream'),
    ('GET', '/api/v1/api-docs'),
    ('GET', '/api/v1/api-docs/md'),
    ('GET', '/api/v1/tools'),
    ('GET', '/api/v1/h5/tools'),
    ('GET', '/api/v1/h5/pull'),
    ('GET', '/api/v1/asset-graph'),
    # 模型库
    ('GET', '/api/v1/models'),
    ('POST', '/api/v1/models/toggle'),
    ('POST', '/api/v1/models/upsert'),
    ('POST', '/api/v1/models/remove'),
    # 文件
    ('GET', '/api/v1/files'),
    ('GET', '/api/v1/files/content'),
    ('GET', '/api/v1/files/raw'),
    ('GET', '/api/v1/files/preview'),
    ('GET', '/api/v1/files/zip-list'),
    ('GET', '/api/v1/files/zip-entry'),
    ('POST', '/api/v1/files/upload'),
    ('POST', '/api/v1/files/rename'),
    ('POST', '/api/v1/files/delete'),
    ('POST', '/api/v1/files/write'),
    ('POST', '/api/v1/files/compress'),
    # 规则与技能
    ('GET', '/api/v1/rules'),
    ('POST', '/api/v1/rules/edit'),
    ('POST', '/api/v1/rules/delete'),
    ('GET', '/api/v1/skills'),
    ('GET', '/api/v1/skills/{name}'),
    # 受管单元与排班（首页资产面）
    ('GET', '/api/v1/units'),
    ('GET', '/api/v1/units/{id}'),
    ('POST', '/api/v1/units/{id}/actions/{verb}'),
    ('GET', '/api/v1/settings'),
    ('POST', '/api/v1/settings'),
    # 自更新：检测 Mac 更新通道、拉包、换新重启
    ('GET', '/api/v1/update'),
    ('POST', '/api/v1/update/check'),
    ('POST', '/api/v1/update/apply'),
    # 记忆
    ('GET', '/api/v1/memory'),
    # Bridge 聊天与事件流
    ('GET', '/api/v1/bridge/sessions'),
    ('GET', '/api/v1/bridge/session'),
    ('GET', '/api/v1/bridge/models'),
    ('GET', '/api/v1/bridge/model'),
    ('POST', '/api/v1/bridge/model'),
    ('GET', '/api/v1/bridge/events'),
    ('GET', '/api/v1/bridge/inbox'),
    ('POST', '/api/v1/bridge/inbox/remove'),
    ('POST', '/api/v1/bridge/prompt'),
    ('POST', '/api/v1/bridge/abort'),
    ('POST', '/api/v1/bridge/revert'),
    ('POST', '/api/v1/bridge/compact'),
    ('POST', '/api/v1/bridge/session/delete'),
    ('POST', '/api/v1/bridge/session/fork'),
    ('POST', '/api/v1/bridge/session/lock'),
    ('POST', '/api/v1/bridge/question/reply'),
    ('POST', '/api/v1/bridge/question/reject'),
    ('POST', '/api/v1/bridge/permission/reply'),
    ('GET', '/api/v1/chat/events'),
    ('GET', '/api/v1/chat/snapshot'),
)

# 工具面保留：自述、记忆写入、归档台账、OpenCode 会话正文；其余（行情/B 站/
# 搜索/构建/配对/Git/分享/密钥/组件）不进 lite。
_TOOLS = (
    ('GET', '/help'),
    ('GET', '/health'),
    ('GET', '/v1/catalog'),
    ('GET', '/v1/schedule/tasks'),
    ('GET', '/v1/api-doc/{module}'),
    ('GET', '/v1/memory'),
    ('POST', '/v1/memory/write'),
    ('GET', '/v1/archive/digest'),
    ('GET', '/v1/archive/ledger'),
    ('POST', '/v1/archive/ledger'),
    ('GET', '/v1/opencode/sessions'),
    ('GET', '/v1/opencode/session/digest'),
)

# 托管服务：bridge / OpenCode 引擎 / MCP 中枢 + 隧道。
# Windows 精简版没有 WiFi 可直连，App 只能从公网进，所以它自带一条 frpc（面板「子机」57313）；
# 联网搜索（node）那边没有对应物，不拉起也不进单元页。
_SERVICES = ('bridge', 'opencode-serve', 'mcp-hub', 'tunnel')

# 定时任务：只留记忆精炼（平台中立）。夜间链含 launchd 换新、frp 签到、git 推送，
# 早听/额度/保活都是 Mac 本机动作，lite 下不注册。
_JOBS = ('opencode_distill',)


def _compile(template):
    parts = [r'[^/]+' if seg.startswith('{') and seg.endswith('}') else re.escape(seg)
             for seg in template.strip('/').split('/')]
    return re.compile('^/' + '/'.join(parts) + '/?$')


_ROUTES = {
    plane: [(method, template, _compile(template)) for method, template in routes]
    for plane, routes in (('mgmt', _MGMT), ('tools', _TOOLS))
}


def current():
    return (os.environ.get('GUARD_EDITION') or FULL).strip().lower()


def lite():
    return current() == LITE


def allows(plane, method, path):
    """这条请求进不进来；full 版永远放行。

    OPTIONS 是 CORS 预检：同路径只要有一个方法在册就放行，不能按 GET 的名单卡掉
    POST 接口（浏览器先发预检、预检 404 就等于接口不可用）。
    """
    if not lite():
        return True
    method = (method or '').upper()
    path = path or '/'
    if path != '/' and path.endswith('/'):
        path = path.rstrip('/')
    routes = _ROUTES.get(plane, ())
    if method == 'OPTIONS':
        return any(rx.match(path) for _m, _tpl, rx in routes)
    return any(m == method and rx.match(path) for m, _tpl, rx in routes)


def filter_routes(plane, routes):
    """过滤路由表（/help 与 /api/v1/tools 从这张表渲染）。"""
    if not lite():
        return list(routes)
    return [r for r in routes if allows(plane, r.get('method'), r.get('path'))]


def service_enabled(service_id):
    return not lite() or service_id in _SERVICES


def job_enabled(job_id):
    return not lite() or job_id in _JOBS

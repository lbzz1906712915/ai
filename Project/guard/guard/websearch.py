"""联网搜索的转发层（上游 = 守护托管的 open-websearch 本地 daemon）。

上游是固定版本装在 `Project/guard/websearch/node_modules` 下的 Node 进程，只监听
回环 WEBSEARCH_PORT，本身**零鉴权**（上游 README 明写"无需 API 密钥或身份验证"）。
所以对外一律走守护：AI 用 MCP 能力 `search.web` / `search.fetch`（工具面 /v1/search*），
App 与本机脚本用管理面 /api/v1/websearch/*。白名单、Envelope 都在守护这一侧。

日志口径：每次经本模块的调用都往 `API_LOGS/{WEBSEARCH_PORT}.log` 落一行接口记录，
与守护自带的服务日志同格式——守护 App 点"联网搜索"服务卡就能直接看这条流，
不需要 App 侧任何特例（服务槽位与端口来自 FIXED_SERVICES，本来就是动态的）。

引擎口径按本机网络实测锁死：baidu 相关度最好、bing 可用（长中文查询容易跑题）；
sogou 实测返 0 条，duckduckgo / brave 直连不通，都进不了白名单。`ALLOWED_SEARCH_ENGINES`
由 proc.spawn 注入上游，这里再做一次入站校验——AI 传了白名单外的引擎会直接被上游 400，
报错更难懂（且暴露"我们到底能不能连某个站点"这种运行时细节）。
"""
import json
import socket
import time
import urllib.error
import urllib.request

from . import config
from . import log
from . import proc
from . import util

# 搜索是"爬公开结果页 + 解析"，慢在对方站点；正文抓取更慢。给足但有限的上限：
# 宁可超时回错，也不让请求线程无限挂着。
SEARCH_TIMEOUT = 20.0
FETCH_TIMEOUT = 30.0
HEALTH_TIMEOUT = 2.0
# 懒启动后的就绪等待：daemon 冷启动约 1 秒，留出余量但绝不无限等。
READY_WAIT = 6.0
READY_INTERVAL = 0.25
# 落日志时结果只留这些字段：完整 description 动辄几 KB，日志页是给人扫的，
# 全文由调用方自己拿（Envelope 回包里有，详情面板按行号回查原始行也在 6000 字上限内截断）。
LOG_RESULT_FIELDS = ('title', 'url', 'engine')
LOG_RESULT_KEEP = 10


class WebSearchError(Exception):
    """上游不可用、超时、参数非法或返回非 JSON：带错误码回给调用方。"""

    def __init__(self, code, message):
        super().__init__(f'{code}: {message}')
        self.code = code
        self.message = str(message)[:400]


def allowed_engines():
    return tuple(e.strip() for e in config.WEBSEARCH_ALLOWED_ENGINES.split(',') if e.strip())


def _url(path):
    return f'http://127.0.0.1:{config.WEBSEARCH_PORT}{path}'


def _record(method, path, req_in, status, out):
    """服务日志一行的唯一出口：守护 App 的"联网搜索"日志页读的就是这个文件。"""
    util.write_api_record(config.WEBSEARCH_PORT, method, path, req_in, status, out,
                          via='local', src='守护转发')


def _slim_results(results):
    slim = []
    for item in results[:LOG_RESULT_KEEP]:
        if isinstance(item, dict):
            slim.append({k: item.get(k) for k in LOG_RESULT_FIELDS if item.get(k)})
    return slim


def _request(path, payload=None, timeout=SEARCH_TIMEOUT):
    """直连上游；返回解析后的 JSON dict。失败抛 WebSearchError（带 code）。"""
    data = json.dumps(payload).encode('utf-8') if payload is not None else None
    headers = {'Content-Type': 'application/json; charset=utf-8'} if data else {}
    req = urllib.request.Request(_url(path), data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as exc:
        body = exc.read().decode('utf-8', 'replace')
        try:
            parsed = json.loads(body)
        except ValueError:
            raise WebSearchError('upstream_http_error', f'HTTP {exc.code} {body[:180]}') from None
        # 上游用 {status:"error",error:{code,message}} 表达业务失败，语义原样透出
        err = parsed.get('error') or {}
        raise WebSearchError(err.get('code') or f'upstream_http_{exc.code}',
                             err.get('message') or body[:180]) from None
    except (socket.timeout, TimeoutError) as exc:
        raise WebSearchError('upstream_timeout', f'{timeout:.0f}s 内上游没回话：{exc}') from None
    except Exception as exc:
        raise WebSearchError('upstream_unreachable', str(exc)) from None
    try:
        return json.loads(body)
    except ValueError:
        raise WebSearchError('upstream_bad_json', body[:180]) from None


def healthy():
    """上游 /health 真的应答才算活着（进程在但端口没起来不算）。"""
    try:
        return _request('/health', timeout=HEALTH_TIMEOUT).get('status') == 'ok'
    except WebSearchError:
        return False


def ensure_ready():
    """懒启动 + 等待就绪：请求来了而上游没起，就拉起它并最多等 READY_WAIT 秒。"""
    if healthy():
        return
    try:
        proc.spawn('websearch')
    except Exception as exc:
        raise WebSearchError('start_failed', f'上游拉起失败：{exc}') from None
    deadline = time.time() + READY_WAIT
    while time.time() < deadline:
        if healthy():
            return
        time.sleep(READY_INTERVAL)
    raise WebSearchError('upstream_not_ready',
                         f'{config.WEBSEARCH_PORT} 在 {READY_WAIT:.0f}s 内没有就绪')


def status():
    """上游自述：版本、能力、生效引擎与模式（daemon 的 /status）+ 守护侧口径。"""
    started = time.time()
    parsed = _request('/status', timeout=HEALTH_TIMEOUT + 3.0)
    data = parsed.get('data') or {}
    data['guard'] = {
        'port': config.WEBSEARCH_PORT,
        'defaultEngine': config.WEBSEARCH_DEFAULT_ENGINE,
        'allowedEngines': list(allowed_engines()),
        'entry': str(config.WEBSEARCH_ENTRY),
    }
    _record('GET', '/api/v1/websearch/status', {}, 200,
            {'version': data.get('version'), 'runtime': data.get('runtime'),
             'engines': data['guard']['allowedEngines']})
    log.get_logger().info(f'联网搜索状态读取：{time.time() - started:.2f}s')
    return data


def _coerce_limit(value):
    """limit 来自端上/HTTP 查询串，可能是字符串也可能是垃圾值：只在 1-50 内接受，其余当没给。"""
    if value is None or value == '':
        return None
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise WebSearchError('bad_request', 'limit 必须是 1-50 的整数') from None
    if not 1 <= n <= 50:
        raise WebSearchError('bad_request', 'limit 取值 1-50')
    return n


def search(query, limit=None, engines=None):
    """多引擎网页搜索：回包 {query, engines, count, results[], partialFailures}。"""
    text = str(query or '').strip()
    if not text:
        raise WebSearchError('bad_request', 'q 不能为空')
    limit = _coerce_limit(limit)
    picked = [str(e).strip() for e in (engines or []) if str(e).strip()]
    for e in picked:
        if e not in allowed_engines():
            raise WebSearchError('engine_not_allowed',
                                 f'引擎 {e} 不在允许清单 {",".join(allowed_engines())} 内'
                                 '（按本机网络实测锁定）')
    payload = {'query': text}
    if limit is not None:
        payload['limit'] = int(limit)
    if picked:
        payload['engines'] = picked
    req_in = {'q': text[:200], 'limit': payload.get('limit'),
              'engines': picked or [config.WEBSEARCH_DEFAULT_ENGINE]}
    started = time.time()
    try:
        ensure_ready()
        parsed = _request('/search', payload, timeout=SEARCH_TIMEOUT)
    except WebSearchError as exc:
        _record('POST', '/api/v1/websearch/search', req_in, 502,
                {'code': exc.code, 'message': exc.message,
                 'seconds': round(time.time() - started, 2)})
        raise
    if parsed.get('status') != 'ok':
        err = parsed.get('error') or {}
        exc = WebSearchError(err.get('code') or 'search_failed', err.get('message') or '搜索失败')
        _record('POST', '/api/v1/websearch/search', req_in, 502,
                {'code': exc.code, 'message': exc.message})
        raise exc from None
    data = parsed.get('data') or {}
    results = data.get('results') or []
    seconds = round(time.time() - started, 2)
    if not results:
        # 空结果通常是对方站点改版或反爬，不是网络断了：如实报数量，别让它看起来像成功
        log.get_logger().warning(f'联网搜索 0 结果：{text[:40]} engines={req_in["engines"]}')
    _record('POST', '/api/v1/websearch/search', req_in, 200,
            {'count': len(results), 'seconds': seconds, 'results': _slim_results(results)})
    return {'query': text, 'engines': req_in['engines'], 'count': len(results),
            'seconds': seconds, 'results': results,
            'partialFailures': data.get('partialFailures') or []}


def fetch(url, max_chars=None, render_mode=None):
    """正文抓取：把 URL 读成结构化正文（上游 fetch-web，自带内网地址拦截）。"""
    target = str(url or '').strip()
    if not target:
        raise WebSearchError('bad_request', 'url 不能为空')
    payload = {'url': target}
    if max_chars not in (None, ''):
        try:
            chars = int(max_chars)
        except (TypeError, ValueError):
            raise WebSearchError('bad_request', 'maxChars 必须是 1000-200000 的整数') from None
        if not 1000 <= chars <= 200000:
            raise WebSearchError('bad_request', 'maxChars 取值 1000-200000')
        payload['maxChars'] = chars
    if render_mode:
        payload['renderMode'] = str(render_mode).strip()
    req_in = {'url': target[:200], 'maxChars': payload.get('maxChars'),
              'renderMode': payload.get('renderMode')}
    started = time.time()
    try:
        ensure_ready()
        parsed = _request('/fetch-web', payload, timeout=FETCH_TIMEOUT)
    except WebSearchError as exc:
        _record('POST', '/api/v1/websearch/fetch', req_in, 502,
                {'code': exc.code, 'message': exc.message,
                 'seconds': round(time.time() - started, 2)})
        raise
    if parsed.get('status') != 'ok':
        err = parsed.get('error') or {}
        exc = WebSearchError(err.get('code') or 'fetch_failed', err.get('message') or '抓取失败')
        _record('POST', '/api/v1/websearch/fetch', req_in, 502,
                {'code': exc.code, 'message': exc.message})
        raise exc from None
    data = parsed.get('data') or {}
    content = data.get('content') or data.get('text') or ''
    _record('POST', '/api/v1/websearch/fetch', req_in, 200,
            {'seconds': round(time.time() - started, 2), 'chars': len(content),
             'title': data.get('title'), 'url': data.get('url') or target})
    return data

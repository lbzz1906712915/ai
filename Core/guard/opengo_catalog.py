"""OpenCode Go（OpenGo）模型清单：实时读取上游，按厂商分组。

数据源：GET https://opencode.ai/inference/go/v1/models（公开清单，无需密钥）。
守护只做短期缓存（TTL 10 分钟）与厂商分组，不落盘、不复制成第二份清单——
App 模型页每次打开拿到的都是 OpenGo 当前的模型分组（2026-11-05 用户定案：
OpenCode 已有模型直接同步到守护 App，模型清单不写死）。

分组口径：模型带 canonical_id（形如 `deepseek/deepseek-v4.1`、`zhipuai/glm-5.3`），
取第一段当厂商；没有 canonical_id 时退化成 id 的第一段。组名映射成中文展示名，
未收录的厂商原样展示，不猜。
"""
import json
import threading
import time
import urllib.request

from . import log

OPENGO_MODELS_URL = 'https://opencode.ai/inference/go/v1/models'
CACHE_TTL = 600          # 上游清单变化不频繁，10 分钟一刷；打开模型页不每次都打上游
FETCH_TIMEOUT = 6

_VENDOR_NAMES = {
    'deepseek': 'DeepSeek',
    'zhipuai': '智谱 GLM',
    'openai': 'OpenAI',
    'anthropic': 'Anthropic',
    'xai': 'xAI Grok',
    'meta': 'Meta',
    'tencent': '腾讯混元',
    'moonshotai': 'Moonshot Kimi',
    'xiaomi': '小米 MiMo',
    'minimax': 'MiniMax',
    'meituan': '美团 LongCat',
    'stepfun': 'StepFun',
    'reflection': 'Reflection',
    'alibaba': '阿里 Qwen',
    'google': 'Google Gemini',
}

_LOCK = threading.Lock()
_CACHE = {'at': 0.0, 'groups': [], 'error': ''}


def _vendor_of(model):
    canonical = str(model.get('canonical_id') or '').strip()
    raw = canonical or str(model.get('id') or '')
    vendor = raw.split('/', 1)[0].strip().lower()
    return vendor or 'other'


def _vendor_name(vendor):
    return _VENDOR_NAMES.get(vendor, vendor)


def _fetch():
    # UA 必须给：上游前置的 Cloudflare 会 403 掉 Python-urllib 默认 UA（curl 则放行）。
    req = urllib.request.Request(OPENGO_MODELS_URL, headers={
        'Accept': 'application/json',
        'User-Agent': 'guard-opengo/1.0',
    })
    with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT) as resp:
        payload = json.loads(resp.read().decode('utf-8'))
    items = payload.get('data') if isinstance(payload, dict) else None
    if not isinstance(items, list):
        raise ValueError('上游回包没有 data 数组')
    # 组顺序按上游首次出现，模型顺序同上游；不重排、不裁剪。
    order = []
    buckets = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        mid = str(item.get('id') or '').strip()
        if not mid:
            continue
        vendor = _vendor_of(item)
        if vendor not in buckets:
            buckets[vendor] = []
            order.append(vendor)
        cost = item.get('cost') if isinstance(item.get('cost'), dict) else {}
        text_cost = cost.get('text') if isinstance(cost.get('text'), dict) else {}
        input_cost = text_cost.get('input') if isinstance(text_cost.get('input'), dict) else {}
        output_cost = text_cost.get('output') if isinstance(text_cost.get('output'), dict) else {}
        pricing = {}
        for key, value in (('inputPerMillion', input_cost.get('price')),
                           ('outputPerMillion', output_cost.get('price')),
                           ('cacheReadPerMillion', (input_cost.get('cache') or {}).get('read')
                            if isinstance(input_cost.get('cache'), dict) else None),
                           ('cacheWritePerMillion', (input_cost.get('cache') or {}).get('write')
                            if isinstance(input_cost.get('cache'), dict) else None)):
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                pricing[key] = value
        if cost.get('multipliers'):
            pricing['hasTimeMultipliers'] = True
        model = {
            'id': mid,
            'name': str(item.get('name') or mid).strip() or mid,
            'description': ' '.join(str(item.get('description') or '').split()),
        }
        if pricing:
            model['pricing'] = pricing
        buckets[vendor].append(model)
    return [{'vendor': v, 'name': _vendor_name(v), 'models': buckets[v]} for v in order]


def catalog(force=False):
    """OpenGo 当前模型分组：[{vendor, name, models:[{id,name,description}]}]。

    上游挂了就回上一次成功结果（可能为空），错误只在 error 里注明——模型页
    宁可用旧清单也不能整页空白；一开始就没成功过则返回空列表。
    """
    now = time.time()
    with _LOCK:
        fresh = _CACHE['groups'] and now - _CACHE['at'] < CACHE_TTL
        if fresh and not force:
            return list(_CACHE['groups']), ''
        try:
            groups = _fetch()
        except Exception as exc:  # 网络/解析失败都不许把模型页拖垮
            msg = f'{type(exc).__name__}: {str(exc)[:160]}'
            log.get_logger().warning('opengo catalog 读取失败：%s', msg)
            return list(_CACHE['groups']), msg
        _CACHE['groups'] = groups
        _CACHE['at'] = now
        _CACHE['error'] = ''
        return list(groups), ''


def reset_cache():
    """测试/排障用：丢掉当前缓存，下次调用重新打上游。"""
    with _LOCK:
        _CACHE['at'] = 0.0
        _CACHE['groups'] = []
        _CACHE['error'] = ''

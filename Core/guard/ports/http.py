"""出站 HTTP 的唯一实现。

以前这套东西有四个版本：三个脚本各自抄一份 `http_get`，五个脚本直接 `subprocess.run(curl)`，
各家的超时、UA、Referer、编码降级还不一样。于是"某个渠道偶尔返回乱码"要翻五个文件，
限流也是各算各的（谁都不算），被数据源掐过一次才知道。这里只留一份，行为固定为：

- 默认 12 秒超时、桌面 UA、可带 Referer；
- 默认全局最小间隔 1.2 秒（同一进程内所有请求排队，不并发打同一个数据源）；
- 编码先试 utf-8 再试 gbk（东财/新浪部分接口是 GBK）；
- 空响应直接判错（历史上"空回复"就是被限流的信号，当成正常数据会污染缓存）；
- 5xx 与网络错误重试一次，4xx 不重试（重试改不了 404）；
- 失败抛 `FetchError`，带错误码，调用方按码决定降级，不靠读文案。

只用标准库：这一步的目标是"少一份实现"，不是"多一个依赖"。真需要连接池/HTTP2 时
再换 httpx，调用方签名不用变。
"""
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_UA = ('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 '
              '(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36')
DEFAULT_TIMEOUT = 12
DEFAULT_MIN_INTERVAL = 1.2
DEFAULT_ENCODINGS = ('utf-8', 'gbk')

# 重试节奏：第一次失败后等 0.4 秒再试，避免瞬时抖动被当成渠道挂掉。
RETRY_BACKOFF = 0.4

_lock = threading.Lock()
_last_at = 0.0

# 可替换的时间源，测试里换成假时钟，免得为了验限流真睡 1.2 秒。
_clock = time.monotonic
_sleep = time.sleep


class FetchError(RuntimeError):
    """抓取失败。按 `code` 分类，不靠解析文案。"""

    def __init__(self, code, detail, url=None):
        super().__init__(f'{code}: {detail}')
        self.code = code
        self.detail = detail
        self.url = url


def reset_throttle():
    """清掉全局限流计时（测试与长驻进程换渠道时用）。"""
    global _last_at
    with _lock:
        _last_at = 0.0


def _throttle(min_interval):
    """进程内全局排队：上一个请求距现在不足 min_interval 就等够再发。"""
    global _last_at
    if min_interval <= 0:
        return
    with _lock:
        wait = min_interval - (_clock() - _last_at)
        if wait > 0:
            _sleep(wait)
        _last_at = _clock()


def _open(req, timeout):
    """单点出口：测试替换这一个函数就能脱网。"""
    return urllib.request.urlopen(req, timeout=timeout)


def _decode(raw, encodings, url):
    if not raw:
        raise FetchError('empty', '空回复（可能被限流），请稍后重试或换渠道', url)
    for enc in encodings:
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode(encodings[-1], errors='replace')


def fetch(url, *, referer=None, headers=None, timeout=DEFAULT_TIMEOUT,
          encodings=DEFAULT_ENCODINGS, min_interval=DEFAULT_MIN_INTERVAL,
          retries=1, data=None):
    """取一段文本，按顺序尝试编码后返回。

    `data` 非空即 POST（传 dict 会按表单编码，传 str/bytes 原样发）。
    """
    raw = fetch_bytes(url, referer=referer, headers=headers, timeout=timeout,
                      min_interval=min_interval, retries=retries, data=data)
    return _decode(raw.strip(), encodings, url)


def fetch_bytes(url, *, referer=None, headers=None, timeout=DEFAULT_TIMEOUT,
                min_interval=DEFAULT_MIN_INTERVAL, retries=1, data=None):
    """同上，但不解码——给 PDF 这类二进制用。空回复同样判错。"""
    hdrs = {'User-Agent': DEFAULT_UA, 'Accept': '*/*'}
    if referer:
        hdrs['Referer'] = referer
    hdrs.update(headers or {})

    body = None
    if data is not None:
        if isinstance(data, dict):
            body = urllib.parse.urlencode(data).encode()
            hdrs.setdefault('Content-Type', 'application/x-www-form-urlencoded')
        elif isinstance(data, str):
            body = data.encode()
        else:
            body = data

    last = None
    for attempt in range(retries + 1):
        _throttle(min_interval)
        req = urllib.request.Request(url, data=body, headers=hdrs)
        try:
            with _open(req, timeout) as resp:
                raw = resp.read()
            if not raw:
                raise FetchError('empty', '空回复（可能被限流），请稍后重试或换渠道', url)
            return raw
        except FetchError:
            raise
        except urllib.error.HTTPError as e:
            last = FetchError('http_status', f'HTTP {e.code}', url)
            if 400 <= e.code < 500 and e.code != 429:
                raise last
        except (urllib.error.URLError, OSError) as e:
            last = FetchError('network', str(getattr(e, 'reason', e)), url)
        if attempt < retries:
            _sleep(RETRY_BACKOFF * (attempt + 1))
    raise last


def fetch_json(url, **kw):
    """取 JSON。解不出来按 `bad_payload` 报错，不把半截文本当数据。"""
    text = fetch(url, **kw)
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        raise FetchError('bad_payload', f'不是合法 JSON：{e.msg}（前 80 字：{text[:80]!r}）', url)


def fetch_jsonp(url, **kw):
    """取 JSONP（新浪的分时/日K都套了 `var _=(...)` 外壳）。"""
    text = fetch(url, **kw)
    if '([' not in text:
        raise FetchError('bad_payload', 'JSONP 外壳缺失', url)
    seg = text[text.index('([') + 1: text.rindex('])') + 1]
    try:
        return json.loads(seg)
    except json.JSONDecodeError as e:
        raise FetchError('bad_payload', f'JSONP 内容不是合法 JSON：{e.msg}', url)


def final_url(url, *, referer=None, headers=None, timeout=DEFAULT_TIMEOUT,
              min_interval=DEFAULT_MIN_INTERVAL, retries=1):
    """跟随跳转后拿最终地址（给 b23.tv 短链展开用）。

    只发 HEAD 太依赖服务端实现，这里沿用 GET 但把响应读完就丢——短链页本身几十 KB，
    比"猜跳转规则"省事。响应头里的 `geturl()` 是 urllib 跟随 redirect 之后的地址。
    """
    hdrs = {'User-Agent': DEFAULT_UA, 'Accept': '*/*'}
    if referer:
        hdrs['Referer'] = referer
    hdrs.update(headers or {})

    last = None
    for attempt in range(retries + 1):
        _throttle(min_interval)
        req = urllib.request.Request(url, headers=hdrs)
        try:
            with _open(req, timeout) as resp:
                resp.read()
                return resp.geturl()
        except urllib.error.HTTPError as e:
            # 短链会直接 30x 到目标页；urllib 自己跟完还回 4xx 才算真失败。
            last = FetchError('http_status', f'HTTP {e.code}', url)
            if 400 <= e.code < 500 and e.code != 429:
                raise last
        except (urllib.error.URLError, OSError) as e:
            last = FetchError('network', str(getattr(e, 'reason', e)), url)
        if attempt < retries:
            _sleep(RETRY_BACKOFF * (attempt + 1))
    raise last


def download(url, path, *, referer=None, headers=None, timeout=DEFAULT_TIMEOUT,
             min_interval=DEFAULT_MIN_INTERVAL, retries=1):
    """流式落盘（音频流几十 MB，不进内存）。返回写入的字节数。

    先写 `.part` 再改名：中途断流时目标文件要么不存在要么是完整的，
    调用方不用自己判断"这半截文件能不能用"。
    """
    hdrs = {'User-Agent': DEFAULT_UA, 'Accept': '*/*'}
    if referer:
        hdrs['Referer'] = referer
    hdrs.update(headers or {})

    target = str(path)
    part = target + '.part'
    last = None
    for attempt in range(retries + 1):
        _throttle(min_interval)
        req = urllib.request.Request(url, headers=hdrs)
        try:
            written = 0
            with _open(req, timeout) as resp, open(part, 'wb') as fh:
                while True:
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    fh.write(chunk)
                    written += len(chunk)
            if not written:
                raise FetchError('empty', '下载到 0 字节', url)
            os.replace(part, target)
            return written
        except FetchError:
            _discard(part)
            raise
        except urllib.error.HTTPError as e:
            _discard(part)
            last = FetchError('http_status', f'HTTP {e.code}', url)
            if 400 <= e.code < 500 and e.code != 429:
                raise last
        except (urllib.error.URLError, OSError) as e:
            _discard(part)
            last = FetchError('network', str(getattr(e, 'reason', e)), url)
        if attempt < retries:
            _sleep(RETRY_BACKOFF * (attempt + 1))
    raise last


def _discard(path):
    """删掉没写完的临时文件；文件不存在不算错（OSError 一起吞）。"""
    try:
        os.remove(path)
    except OSError:
        pass

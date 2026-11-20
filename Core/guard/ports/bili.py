"""B 站公开接口：视频信息、播放器字幕列表、播放地址、短链展开、音频下载。

这一份端口只管"接口怎么调、字段在哪一层"，不判断业务结论（要不要转写、试看够不够用
都归 `guard/services/bili.py`）。接口的 `message` 原样往上抛：用户看到"稿件不可见"
比看到"上游失败"有用。

传输层走 `guard/ports/http.py`，不再 `subprocess curl`：以前脚本里三处 curl 的 UA、
超时、`-L` 各写一遍，证书和重定向行为没法统一测。B 站的播放地址还会校验 Referer，
所以每个请求都必须带站内来源。
"""
import re

from guard.ports import http

API = 'https://api.bilibili.com'
REFERER = 'https://www.bilibili.com/'
BV_RE = re.compile(r'(BV[0-9A-Za-z]{10})')
AV_RE = re.compile(r'/av(\d+)')
SHORT_AV_RE = re.compile(r'b23\.tv/av(\d+)')

# CDN 侧给几十 MB 的流，12 秒总超时不够；urllib 的 timeout 是"单次读阻塞"上限，
# 设 120 秒与旧 curl -m 120 一致。
DOWNLOAD_TIMEOUT = 120


def _headers(cookie):
    return {'Cookie': cookie} if cookie else None


def _api(path, cookie=''):
    """调一个 api.bilibili.com 接口，返回解析后的 JSON（可能带 `code != 0`）。

    传输失败抛 `http.FetchError`；业务错误（稿件不可见等）留给业务层读 `code/message`，
    端口不替它翻译——不同接口的 -404 含义不一样。
    """
    return http.fetch_json(API + path, referer=REFERER, headers=_headers(cookie))


def view(bvid, cookie=''):
    return _api(f'/x/web-interface/view?bvid={bvid}', cookie)


def view_by_aid(aid, cookie=''):
    return _api(f'/x/web-interface/view?aid={aid}', cookie)


def player(bvid, cid, cookie=''):
    return _api(f'/x/player/v2?bvid={bvid}&cid={cid}', cookie)


def playurl(bvid, cid, cookie=''):
    """`fnval=16` 是 DASH；老视频没有 DASH 时上游会回 `durl`，由业务层回退。"""
    return _api(f'/x/player/playurl?bvid={bvid}&cid={cid}&fnval=16', cookie)


def subtitles(player_json):
    """播放器接口 → [{lang, url}]，`//` 开头的地址补成 https。没有字幕给空列表。"""
    raw = (((player_json or {}).get('data') or {}).get('subtitle') or {}).get('subtitles') or []
    out = []
    for sub in raw:
        url = sub.get('subtitle_url') or ''
        if not url:
            continue
        if url.startswith('//'):
            url = 'https:' + url
        out.append({'lang': sub.get('lan_doc') or sub.get('lan') or '', 'url': url})
    return out


def subtitle_body(url, cookie=''):
    """字幕 JSON → 正文列表；没有正文给 None（业务层继续试下一条字幕）。"""
    return (_api_json_url(url, cookie) or {}).get('body')


def _api_json_url(url, cookie=''):
    """字幕地址不在 api.bilibili.com 上（是 i0.hdslb.com 这类对象存储），单独放行。"""
    return http.fetch_json(url, referer=REFERER, headers=_headers(cookie))


def download(url, path, cookie='', timeout=DOWNLOAD_TIMEOUT):
    """音频流落盘，返回字节数；几十 MB 不进内存。"""
    return http.download(url, path, referer=REFERER, headers=_headers(cookie),
                         timeout=timeout, min_interval=0)


def resolve_bvid(target, cookie=''):
    """BV 号 / 视频页 URL / b23.tv 短链 → BV 号；认不出来给 None。

    短链靠跟随跳转看最终地址；跳到 av 页时用 aid 换 bvid。传输失败抛 FetchError，
    由业务层决定算"目标无效"还是"上游不可用"。
    """
    target = (target or '').strip()
    m = BV_RE.search(target)
    if m:
        return m.group(1)
    if not target.lower().startswith(('http://', 'https://')):
        return None

    effective = http.final_url(target, referer=REFERER, timeout=15)
    m = BV_RE.search(effective)
    if m:
        return m.group(1)
    m = AV_RE.search(effective) or SHORT_AV_RE.search(target)
    if not m:
        return None
    view_json = view_by_aid(m.group(1), cookie)
    return ((view_json or {}).get('data') or {}).get('bvid') or None

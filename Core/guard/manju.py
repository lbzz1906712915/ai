"""红果漫剧追更：取数（openhongguo 常驻子进程）+ 追更台账 + 更新判定。

为什么在守护里做：
- 上游没有官方公共接口，只能用社区逆向的 openhongguo（Go 核心编成 wasm，自带签名）。
  wasm 加载与匿名设备注册各要几秒到十几秒，放手机端每台设备、每次开页都得重付一遍；
  放这里只付一次，且设备档案只有一份，不四处触发风控。
- 定时扫描本来就跑在 Mac 上，和手动检查共用同一条通道，结果不会两处不一样。
- 追更台账落 STATE_DIR，与书签同口径多设备共用。

两级判定（用户 2026-12-04 口径：「第几季」不是「第几集」）：
- 当前季集数涨了 → 新一集；
- 当前季集数没涨、多出一个有集数的新季 → 新一季；
- status 从「更新中」变 «已完结」单独提示，不再算新内容。
只记追更番位、不碰播放：知识库记着「不自研短剧播放链路」，播放地址与内容密钥一概不取。

失效面集中在这一处：上游改签名就改 manju-runner/index.mjs 与这里，手机上的 H5 页面不用重装。
"""

import json
import pathlib
import queue
import subprocess
import threading
import time

from . import config, log, util

FOLLOW_FILE = config.STATE_DIR / 'manju-follows.json'
RUNNER_DIR = pathlib.Path(config.__file__).resolve().parent.parent / 'manju-runner'
RUNNER_ENTRY = RUNNER_DIR / 'index.mjs'
RUNNER_START_TIMEOUT = 90          # 首次要注册匿名设备，实测 10 秒上下，留足余量
RUNNER_CALL_TIMEOUT = 90
FOLLOW_MAX = 300
BATCH_MAX = 60                      # 上游 getSeriesBatch 单批上限（index.mjs 里 slice(0, 60)）

# 哔哩派没给"番剧第几季"的直达深链，只有搜索入口；关键词带季号在它的搜索页里最准。
BILIPAI_SEARCH = 'bilipai://search?keyword={kw}'
BILIPAI_FALLBACK = 'https://search.bilibili.com/all?keyword={kw}'

_lock = threading.Lock()           # 台账读改写
_call_lock = threading.Lock()      # 子进程一行一问，必须串行


class ManjuError(Exception):
    """带 HTTP 语义的错误：调用方按 code 决定状态码。"""

    def __init__(self, code, message, status=502, extra=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.extra = extra or {}


def _now():
    return time.strftime('%Y-%m-%dT%H:%M:%S')


def _cover(url):
    """封面统一改成别家模板的 JPEG/PNG。

    上游给的是 `p3-reading-sign…~tplv-81nmtwyey9-superreso-aifit:1200:0.heic?…签名`，
    Android WebView 解不了 HEIC，而同一张图换 `p3-novel.byteimg.com` 的 shrink 模板
    免签名直出 JPEG（实测 4/4 命中，含一张 PNG），且不占签名有效期。
    """
    text = str(url or '')
    marker = '/novel-pic/'
    if marker not in text:
        return text
    fic = text.split(marker, 1)[1].split('~', 1)[0].split('?', 1)[0]
    if not fic:
        return text
    return f'https://p3-novel.byteimg.com/novel-pic/{fic}~tplv-shrink:400:0.image'


# ---------------------------------------------------------------- 取数子进程
class _Runner:
    """openhongguo 常驻子进程：一行一条 JSON 收发。

    上游偶发连不上（实测 transport failure 后重试即通），所以进程自身不重启，
    只把错误如实回给调用方；进程死了下次调用自动拉起。
    """

    def __init__(self):
        self._proc = None
        self._pending = queue.Queue()
        self._reader = None
        self._seq = 0
        self._ready = threading.Event()
        self._ready_error = ''

    def _alive(self):
        return self._proc is not None and self._proc.poll() is None

    def _start(self):
        if self._alive():
            return
        if not RUNNER_ENTRY.is_file():
            raise ManjuError('runner_missing', f'取数模块不存在：{RUNNER_ENTRY}', 500)
        env = config.child_env({'MANJU_PROFILE': str(RUNNER_DIR / 'anon.json')})
        self._proc = subprocess.Popen(
            [config.NODE_BIN, str(RUNNER_ENTRY)],
            cwd=str(RUNNER_DIR), env=env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, encoding='utf-8', bufsize=1,
        )
        self._pending = queue.Queue()
        self._ready_error = ''
        self._ready.clear()
        # 队列按进程实例传进去：旧进程的收尾只能叫醒等它的人，不能往新进程的队列里塞 exit
        self._reader = threading.Thread(target=self._read_loop, args=(self._proc, self._pending),
                                        name='manju-reader', daemon=True)
        self._reader.start()

    def _read_loop(self, proc, pending):
        try:
            for line in proc.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if msg.get('event') == 'ready':
                    # 预热失败（注册被风控、上游连不上）：如实记下，让首个真实请求带原因失败，
                    # 而不是只说"起不来"
                    if not msg.get('ok'):
                        self._ready_error = f"{msg.get('error') or 'ERROR'}: {msg.get('message') or ''}"
                    self._ready.set()
                    continue
                pending.put(msg)
        finally:
            # 进程没了：把在等的调用一律叫醒，别让请求挂满超时
            pending.put({'id': None, 'ok': False, 'error': 'runner_exit',
                         'message': '取数进程已退出'})

    def call(self, op, args=None):
        with _call_lock:
            self._start()
            if not self._ready.wait(RUNNER_START_TIMEOUT):
                raise ManjuError('runner_not_ready', '红果取数服务没起来，稍后再试', 503)
            if self._ready_error:
                # 预热失败就把这具进程扔掉：下次调用重新起一份，别让一次网络抖动锁死到守护重启
                err = self._ready_error
                try:
                    self._proc.kill()
                except Exception:  # noqa: BLE001 — 已经退出的进程 kill 会抛，无妨
                    pass
                self._proc = None
                raise ManjuError('runner_not_ready', f'红果取数服务预热失败：{err}', 503)
            self._seq += 1
            req_id = self._seq
            try:
                self._proc.stdin.write(json.dumps({'id': req_id, 'op': op, 'args': args or {}},
                                                  ensure_ascii=False) + '\n')
                self._proc.stdin.flush()
            except (BrokenPipeError, OSError) as exc:
                self._proc = None
                raise ManjuError('runner_exit', f'取数进程已断开：{exc}', 503)
            deadline = time.time() + RUNNER_CALL_TIMEOUT
            while True:
                left = deadline - time.time()
                if left <= 0:
                    raise ManjuError('timeout', '红果那边没在时限内回话', 504)
                try:
                    msg = self._pending.get(timeout=min(left, 5))
                except queue.Empty:
                    continue
                if msg.get('id') != req_id:
                    # 超时前一条请求的迟到回包：丢掉，别串到这一次
                    if msg.get('id') is not None:
                        continue
                    raise ManjuError(msg.get('error') or 'runner_exit',
                                     msg.get('message') or '取数进程已退出', 503)
                if msg.get('ok'):
                    return msg.get('data') or {}
                raise ManjuError(msg.get('error') or 'upstream',
                                 msg.get('message') or '红果取数失败')


_runner = _Runner()


def _call(op, args=None):
    """所有上游取数只从这里进：取数进程只在单例上起一次。"""
    return _runner.call(op, args)


# ---------------------------------------------------------------- 台账
def _load():
    data = util.read_json_file(FOLLOW_FILE)
    if not isinstance(data, dict):
        data = {}
    follows = data.get('follows')
    if not isinstance(follows, dict):
        follows = {}
    return {'version': 1, 'updatedAt': data.get('updatedAt') or '', 'follows': follows}


def _save(doc):
    doc['updatedAt'] = _now()
    util.write_json_file(FOLLOW_FILE, doc)


def _clean_title(text):
    """剧名统一成全角标点转空格、去重复空白：哔哩派搜索按词命中，标点留着反而搜不到。"""
    out = []
    for ch in str(text or ''):
        if ch in '，。！？、：；“”‘’（）【】《》·—…～':
            out.append(' ')
        else:
            out.append(ch)
    return ' '.join(''.join(out).split())


def _season_label(entry):
    """当前季的中文说法：第 1 季不写季号（多数漫剧只有一季，写出来是噪声）。"""
    idx = int(entry.get('seasonIndex') or 1)
    return '' if idx <= 1 else f'第{idx}季'


_CN_DIGIT = '零一二三四五六七八九'


def _season_named(title, idx):
    """剧名里已经写了季号的各种写法：Arabic（第三季/第3季/结尾 3）、中文数字（第二季 / 第十二季）。

    上游命名不统一：多数写「第三季」，也有「天黑请睁眼3」这种阿拉伯数字直接跟名后，
    两种都得认，否则会拼成「天黑请睁眼3 第3季」，哔哩派按整串搜就漏。
    """
    stripped = title.rstrip()
    tight = stripped.replace(' ', '')      # 「第 3 季」这种中间带空格的写法也算写了季号
    names = {f'第{idx}季', f'第{idx}'}
    if idx < 10:
        names.add(f'第{_CN_DIGIT[idx]}季')
    elif idx == 10:
        names.add('第十季')
    elif idx < 20:
        names.add(f'第十{_CN_DIGIT[idx - 10]}季')
    if any(n in tight for n in names):
        return True
    return stripped.endswith(str(idx)) and not stripped.endswith(f'第{idx}')


def _bilipai_keyword(entry, season_index=None):
    """哔哩派搜索词 = 剧名 + 季号；剧名里已带季号字样就不再拼。"""
    title = _clean_title(entry.get('title'))
    idx = int(season_index or entry.get('seasonIndex') or 1)
    if idx <= 1:
        return title
    if _season_named(title, idx):
        return title
    base = entry.get('albumTitle') or title
    return f'{_clean_title(base)} 第{idx}季'


def _decorate(entry):
    """台账条目 → 页面要的形状：看没看过、季/集数、哔哩派跳转。

    看没看过是独立的一件事：刚追进来的片子也是「未看」，涨了新集又变回「未看」，
    用户点开卡片才算看过。所以不能拿「有没有新集」当标记，否则没涨集的剧永远显示未看。
    """
    last_season = int(entry.get('lastSeasonIndex') or 1)
    last_eps = int(entry.get('lastEpisodeCount') or 0)
    cur_season = int(entry.get('seasonIndex') or 1)
    cur_eps = int(entry.get('episodeCount') or 0)
    has_new = bool(entry.get('hasNew'))
    viewed = bool(entry.get('viewed'))
    kind = ''
    if has_new:
        if cur_season > last_season:
            kind = 'new-season'
        elif cur_eps > last_eps:
            kind = 'new-episodes'
        else:
            kind = 'ended'
    kw = _bilipai_keyword(entry, cur_season)
    return {
        'id': entry.get('id'),
        'albumId': entry.get('albumId') or '',
        'title': entry.get('title') or '',
        'cover': _cover(entry.get('cover')),
        'seasonIndex': cur_season,
        'seasonLabel': _season_label(entry),
        'episodeCount': cur_eps,
        'lastSeasonIndex': last_season,
        'lastEpisodeCount': last_eps,
        'seasonCount': int(entry.get('seasonCount') or 1),
        'status': entry.get('status'),
        'hasNew': has_new,
        'viewed': viewed,
        'change': kind,
        'newEpisodes': max(0, cur_eps - last_eps) if cur_season == last_season else 0,
        'checkedAt': entry.get('checkedAt') or '',
        'keyword': kw,
        'bilipai': BILIPAI_SEARCH.format(kw=util_url_quote(kw)),
        'fallback': BILIPAI_FALLBACK.format(kw=util_url_quote(kw)),
    }


def util_url_quote(text):
    import urllib.parse
    return urllib.parse.quote(str(text or ''), safe='')


def follows():
    """追更清单（未看在前，其次最近检查过的在前）。只读本地文件，不打网络。"""
    with _lock:
        doc = _load()
    items = [_decorate(v) for v in doc['follows'].values() if isinstance(v, dict)]
    items.sort(key=lambda x: x['checkedAt'] or '', reverse=True)
    items.sort(key=lambda x: 0 if not x['viewed'] else 1)
    fresh = [x for x in items if x['hasNew']]
    unviewed = [x for x in items if not x['viewed']]
    return {'items': items, 'count': len(items), 'freshCount': len(fresh),
            'unviewedCount': len(unviewed),
            'updatedAt': doc.get('updatedAt') or '', 'serverTime': int(time.time() * 1000)}


def _pick_series(series):
    """一部剧 + 可选合集 → 台账里记的季/集数快照。"""
    cur_eps = int(series.get('episodeCount') or 0)
    cur_season = int(series.get('seasonIndex') or 1)
    album = series.get('album') or {}
    seasons = album.get('seasons') or []
    season_count = len(seasons) if seasons else 1
    title = series.get('title') or ''
    if seasons:
        # 合集里"有集数"的最大季号才是当前在更的那一季；没集数的季往往是刚开没上片
        live = [s for s in seasons if int(s.get('episodeCount') or 0) > 0]
        if live:
            top = max(live, key=lambda s: int(s.get('index') or 1))
            cur_season = int(top.get('index') or 1)
            cur_eps = int(top.get('episodeCount') or 0)
            # 追的那条可能是第 5 季、实际在更第 7 季：名字跟在更的那季走，
            # 否则清单写「第五季」、跳转搜「第7季」，自己都对不上
            title = top.get('title') or title
    return {
        'title': title,
        'albumTitle': album.get('title') or series.get('title') or '',
        'cover': _cover(series.get('cover')),
        'albumId': series.get('albumId') or album.get('albumId') or '',
        'seasonIndex': cur_season,
        'episodeCount': cur_eps,
        'seasonCount': season_count,
        'status': series.get('status'),
        # 合集里每一季都有自己的 id（上游叫 seriesId），记下来：搜索页只回 id 不回 albumId，
        # 判断"已追更"只能靠这套 id
        'seasonIds': [str(s.get('seriesId')) for s in seasons if s.get('seriesId')],
    }


def follow(body):
    """关注一部漫剧：首次关注以当前集数为基线，不立刻报"有更新"，但算「未看」。"""
    series_id = str(body.get('id') or '').strip()
    if not series_id:
        raise ManjuError('invalid', '缺少剧 id', 400)
    with _lock:
        doc = _load()
        if series_id in doc['follows']:
            return {'ok': True, 'item': _decorate(doc['follows'][series_id]), 'existed': True}
        if len(doc['follows']) >= FOLLOW_MAX:
            raise ManjuError('too_many', f'追更清单满了（上限 {FOLLOW_MAX} 部）', 409)
    data = _call('detail', {'ids': [series_id], 'withSeasons': True})
    items = data.get('items') or []
    if not items:
        raise ManjuError('not_found', '红果那边查不到这部剧', 404)
    snap = _pick_series(items[0])
    with _lock:
        doc = _load()
        # 同一部剧的另一季再点追更：季号本来就跟着合集走，重复入账只会出现两条一样的
        for old_id, old in doc['follows'].items():
            if snap['albumId'] and old.get('albumId') == snap['albumId']:
                return {'ok': True, 'item': _decorate(old), 'existed': True}
            if series_id in [str(x) for x in (old.get('seasonIds') or [])]:
                return {'ok': True, 'item': _decorate(old), 'existed': True}
    entry = dict(snap)
    entry.update({
        'id': series_id,
        'lastSeasonIndex': snap['seasonIndex'],
        'lastEpisodeCount': snap['episodeCount'],
        'lastStatus': snap['status'],
        'hasNew': False,
        'viewed': False,
        'checkedAt': _now(),
        'followedAt': _now(),
    })
    with _lock:
        doc = _load()
        doc['follows'][series_id] = entry
        _save(doc)
    return {'ok': True, 'item': _decorate(entry), 'existed': False}


def unfollow(body):
    series_id = str(body.get('id') or '').strip()
    if not series_id:
        raise ManjuError('invalid', '缺少剧 id', 400)
    with _lock:
        doc = _load()
        gone = doc['follows'].pop(series_id, None)
        if gone is None:
            return {'ok': True, 'removed': False}
        _save(doc)
    return {'ok': True, 'removed': True}


def _diff(entry, snap):
    """拿旧快照和这次实拿比：只改更新标记，基线留到用户点开看过再推进（见 ack）。"""
    old_season = int(entry.get('lastSeasonIndex') or 1)
    old_eps = int(entry.get('lastEpisodeCount') or 0)
    new_season = int(snap['seasonIndex'] or 1)
    new_eps = int(snap['episodeCount'] or 0)
    entry.update(snap)
    entry['checkedAt'] = _now()
    if new_season > old_season:
        entry['hasNew'] = True
    elif new_season == old_season and new_eps > old_eps:
        entry['hasNew'] = True
    # 完结提示：仍在同一季、集数没涨，但状态从更新中变成完结
    if (not entry.get('hasNew') and entry.get('status') == 1
            and entry.get('lastStatus') == 0 and new_eps == old_eps):
        entry['hasNew'] = True
    if entry.get('hasNew'):
        # 有新东西就等于没看过，重新亮成未看
        entry['viewed'] = False
    else:
        entry['lastStatus'] = entry.get('status')
    return entry


def check(ids=None):
    """扫一遍追更清单：读最新集数，标出哪些有更新。返回本轮结果（不推进基线）。"""
    with _lock:
        doc = _load()
        targets = [k for k in doc['follows'] if not ids or k in ids]
        snapshot = {k: dict(doc['follows'][k]) for k in targets}
    if not snapshot:
        return {'ok': True, 'checked': 0, 'freshCount': 0, 'items': []}
    # 上游一批最多认 60 部（实测 10 部 1.2 秒），清单可能更多：按批取全，别让第 61 部以后永远不更新。
    ids = list(snapshot)
    got = {}
    for i in range(0, len(ids), BATCH_MAX):
        data = _call('detail', {'ids': ids[i:i + BATCH_MAX], 'withSeasons': True})
        got.update({str(x.get('id')): x for x in (data.get('items') or [])})
    fresh = 0
    with _lock:
        # 取数要十几秒，期间用户可能刚点开过某一部（ack 推进了基线、标了已看）。
        # 写回时必须以磁盘上的最新条目为底只合取到的数据，拿开头的快照整条盖回去
        # 会把「已看」冲成「未看」，屏幕上就又亮回未看。
        doc = _load()
        for sid in snapshot:
            series = got.get(sid)
            live = doc['follows'].get(sid)
            if not series or not isinstance(live, dict):
                continue
            _diff(live, _pick_series(series))
            if live.get('hasNew'):
                fresh += 1
        _save(doc)
    with _lock:
        live_doc = _load()
    items = [_decorate(v) for v in live_doc['follows'].values()
             if isinstance(v, dict) and v.get('id') in set(snapshot)]
    return {'ok': True, 'checked': len(snapshot), 'freshCount': fresh, 'items': items}


def ack(body):
    """用户看过这一部了：基线推到当前、清掉更新标记，并记成已看。"""
    series_id = str(body.get('id') or '').strip()
    if not series_id:
        raise ManjuError('invalid', '缺少剧 id', 400)
    with _lock:
        doc = _load()
        entry = doc['follows'].get(series_id)
        if not entry:
            raise ManjuError('not_found', '不在追更清单里', 404)
        entry['lastSeasonIndex'] = int(entry.get('seasonIndex') or 1)
        entry['lastEpisodeCount'] = int(entry.get('episodeCount') or 0)
        entry['lastStatus'] = entry.get('status')
        entry['hasNew'] = False
        entry['viewed'] = True
        entry['viewedAt'] = _now()
        _save(doc)
    return {'ok': True, 'item': _decorate(entry)}


def ack_all():
    with _lock:
        doc = _load()
        n = 0
        for entry in doc['follows'].values():
            if entry.get('hasNew') or not entry.get('viewed'):
                entry['lastSeasonIndex'] = int(entry.get('seasonIndex') or 1)
                entry['lastEpisodeCount'] = int(entry.get('episodeCount') or 0)
                entry['lastStatus'] = entry.get('status')
                entry['hasNew'] = False
                entry['viewed'] = True
                entry['viewedAt'] = _now()
                n += 1
        if n:
            _save(doc)
    return {'ok': True, 'acked': n}


def _follow_keys():
    """追更台账的两套索引：具体某一季的 id、以及它所属合集（albumId）与全部季 id。

    发现页/榜单/搜索给出的都是「某一季」的 id，用户追的也是某一季（季号随合集变），
    所以判断"是否已追"必须两套都认：只看 id 会把同一部剧的其他季全显示成没追。
    搜索页回包里没有 albumId，只能拿季 id 集合来对上。
    """
    with _lock:
        follows = _load()['follows']
    ids = set(follows.keys())
    albums = {e.get('albumId') for e in follows.values() if e.get('albumId')}
    for e in follows.values():
        ids.update(str(x) for x in (e.get('seasonIds') or []))
    return ids, albums


def _is_followed(series, ids, albums):
    sid = str(series.get('id') or '')
    album = str(series.get('albumId') or '')
    return sid in ids or bool(album and album in albums)


def discover(limit=18, cursor='', status='creation_status_1'):
    """发现页：在更的漫剧优先（creation_status_1 实测才是「更新至 N 集」，0 全是完结）。"""
    data = _call('discover', {'limit': limit, 'cursor': cursor, 'status': status})
    ids, albums = _follow_keys()
    items = []
    for s in data.get('items') or []:
        items.append({
            'id': s.get('id'), 'title': s.get('title') or '', 'cover': _cover(s.get('cover')),
            'episodeCount': int(s.get('episodeCount') or 0),
            'seasonIndex': int(s.get('seasonIndex') or 1),
            'status': s.get('status'), 'rightText': s.get('rightText') or '',
            'multiSeason': bool(s.get('multiSeason')),
            'followed': _is_followed(s, ids, albums),
        })
    return {'items': items, 'cursor': data.get('cursor') or '',
            'hasMore': bool(data.get('hasMore'))}


def ranking():
    data = _call('ranking')
    ids, albums = _follow_keys()
    return {'items': [{
        'id': s.get('id'), 'title': s.get('title') or '', 'cover': _cover(s.get('cover')),
        'episodeCount': int(s.get('episodeCount') or 0),
        'followed': _is_followed(s, ids, albums),
    } for s in data.get('items') or []]}


def releases(date=''):
    data = _call('releases', {'date': date} if date else {})
    ids, albums = _follow_keys()
    return {'date': data.get('date') or '', 'dates': data.get('dates') or [],
            'items': [{
                'id': s.get('id'), 'title': s.get('title') or '', 'cover': _cover(s.get('cover')),
                'episodeCount': int(s.get('episodeCount') or 0),
                'followed': _is_followed(s, ids, albums),
            } for s in data.get('items') or []]}


def search(q, cursor=''):
    """按剧名搜漫剧，透传游标：上游一页最多 50 条，热门词要翻几页才给全。"""
    data = _call('search', {'q': q, 'cursor': cursor})
    ids, albums = _follow_keys()
    items = [{
        'id': s.get('id'), 'title': s.get('title') or '', 'cover': _cover(s.get('cover')),
        'episodeCount': int(s.get('episodeCount') or 0),
        'rightText': s.get('rightText') or '',
        'followed': _is_followed(s, ids, albums),
    } for s in data.get('items') or []]
    return {'items': items, 'count': len(items),
            'cursor': data.get('cursor') or '', 'hasMore': bool(data.get('hasMore'))}


def covers(ids):
    """补封面：搜索结果本身不带封面图，按 id 回上游批量取（一次最多 60 部）。"""
    wanted = [str(i) for i in (ids or []) if i][:60]
    if not wanted:
        return {'items': []}
    data = _call('covers', {'ids': wanted})
    items = [{'id': s.get('id'), 'cover': _cover(s.get('cover'))}
             for s in data.get('items') or [] if s.get('id')]
    return {'items': items}


def scan_once(logger=None):
    """手动/脚本入口：扫一轮追更，回一句话结果（页面进来时直接走 /api/v1/manju/check）。"""
    log_ = logger or log.get_logger()
    try:
        r = check()
    except ManjuError as exc:
        log_.warning(f'漫剧追更检查失败：{exc.code} {exc.message}')
        return {'ok': False, 'result': f'{exc.code}: {exc.message[:120]}'}
    if not r['checked']:
        return {'ok': True, 'result': '清单为空'}
    fresh = [i for i in r['items'] if i['hasNew']]
    if not fresh:
        return {'ok': True, 'result': f'{r["checked"]} 部，无更新'}
    names = '、'.join(f"{i['title'][:10]}（{'新季' if i['change'] == 'new-season' else '新集'}）"
                     for i in fresh[:3])
    more = '' if len(fresh) <= 3 else f' 等 {len(fresh)} 部'
    return {'ok': True, 'result': f'{names}{more}'}

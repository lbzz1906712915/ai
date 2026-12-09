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

import hashlib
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
UPCOMING_DAYS = 8                   # 待播日历往后看几天：上游日历一次给 15 天，8 天够覆盖「今晚明晚」那批预约
UPCOMING_TTL = 20 * 60              # 待播清单缓存；一次要串行打 8 页日历，不能每次搜索都重打
NAMED_LOOKUP_MAX = 10               # 只认剧名的预约每轮最多回搜几部，别让一次检查打几十趟上游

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


def _norm_title(text):
    """比名字用：去掉全部空白，全角标点已在 _clean_title 里换掉了。"""
    return _clean_title(text).replace(' ', '')


# 待播日历缓存：搜索结果里要混进「还没上线」的剧，只能从日历里拿；
# 一次要串行打八页，所以留内存缓存，过期才重打。
_upcoming_cache = {'at': 0.0, 'items': []}


def _upcoming(force=False):
    now = time.time()
    if (not force and _upcoming_cache['items']
            and now - _upcoming_cache['at'] < UPCOMING_TTL):
        return _upcoming_cache['items']
    data = _call('upcoming', {'days': UPCOMING_DAYS})
    items = [x for x in (data.get('items') or []) if x.get('id')]
    _upcoming_cache['at'] = now
    _upcoming_cache['items'] = items
    return items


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
        if last_eps <= 0 and cur_eps > 0:
            # 待播转开播：上一轮还没有任何一集，这一轮有了
            kind = 'premiere'
        elif cur_season > last_season:
            kind = 'new-season'
        elif cur_eps > last_eps:
            kind = 'new-episodes'
        else:
            kind = 'ended'
    # 看过了、当前季又没涨集，下一步等的就是合集里那个还没上片的下一季：
    # 卡片换成下一季的剧名 + 「未上线」徽标，点开也跳这一季（上线后搜索才有结果）
    next_season = int(entry.get('nextSeasonIndex') or 0)
    display_season = next_season if (viewed and next_season and not has_new) else cur_season
    kw = _bilipai_keyword(entry, display_season)
    return {
        'id': entry.get('id'),
        'albumId': entry.get('albumId') or '',
        'title': entry.get('title') or '',
        'cover': _cover(entry.get('cover')),
        'seasonIndex': cur_season,
        'seasonLabel': _season_label(entry),
        'episodeCount': cur_eps,
        'nextSeasonIndex': next_season,
        'nextSeasonLabel': f'第{next_season}季' if next_season > 1 else '',
        'nextSeasonTitle': entry.get('nextSeasonTitle') or '',
        'displaySeasonIndex': display_season,
        'lastSeasonIndex': last_season,
        'lastEpisodeCount': last_eps,
        'seasonCount': int(entry.get('seasonCount') or 1),
        'status': entry.get('status'),
        'hasNew': has_new,
        'viewed': viewed,
        'change': kind,
        'newEpisodes': max(0, cur_eps - last_eps) if cur_season == last_season else 0,
        'checkedAt': entry.get('checkedAt') or '',
        # 待播：还没上线（或只认剧名、上游还没有这号）；开播后 pending 由 check 清掉
        'pending': bool(entry.get('pending')),
        'needLookup': bool(entry.get('needLookup')),
        'premiereAt': entry.get('premiereAt') or '',
        'reserveCount': entry.get('reserveCount') or '',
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
    # 合集里已经建号但一集都没有的季，就是下一季：上游先建季再上片，实测很常见
    coming = [s for s in seasons
              if int(s.get('index') or 0) > cur_season and int(s.get('episodeCount') or 0) <= 0]
    nxt = min(coming, key=lambda s: int(s.get('index') or 1)) if coming else None
    return {
        'title': title,
        'albumTitle': album.get('title') or series.get('title') or '',
        'cover': _cover(series.get('cover')),
        'albumId': series.get('albumId') or album.get('albumId') or '',
        'seasonIndex': cur_season,
        'episodeCount': cur_eps,
        'seasonCount': season_count,
        'status': series.get('status'),
        # 下一季已经建了但还没上片：卡片据此显示「第N季 · 未上线」
        'nextSeasonIndex': int(nxt.get('index') or 0) if nxt else 0,
        'nextSeasonTitle': (nxt.get('title') or '') if nxt else '',
        # 合集里每一季都有自己的 id（上游叫 seriesId），记下来：搜索页只回 id 不回 albumId，
        # 判断"已追更"只能靠这套 id
        'seasonIds': [str(s.get('seriesId')) for s in seasons if s.get('seriesId')],
    }


def follow(body):
    """关注一部漫剧。

    两种入口：
    - 给 id：上游已经有这号（搜索/日历/榜单点进来的），首次关注以当前集数为基线；
    - 只给剧名：还没上线、上游搜不到，先在待播日历里找同名，日历里也没有就记一条
      「只认名字的预约」，等上游真的建了这号再由 check 认领。
    都不立刻报"有更新"，但算「未看」。
    """
    series_id = str(body.get('id') or '').strip()
    want_title = _clean_title(body.get('title'))
    if not series_id and not want_title:
        raise ManjuError('invalid', '缺少剧 id 或剧名', 400)
    published_at = str(body.get('premiereAt') or '')
    reserve = str(body.get('reserveCount') or '')
    if not series_id:
        hit = None
        try:
            for s in _upcoming():
                if _norm_title(s.get('title')) == _norm_title(want_title):
                    hit = s
                    break
        except ManjuError:
            hit = None
        if not hit:
            return _follow_by_title(want_title)
        series_id = str(hit.get('id'))
        published_at = str(hit.get('publishAt') or published_at)
        reserve = str(hit.get('heat') or reserve)
    with _lock:
        doc = _load()
        if series_id in doc['follows']:
            return {'ok': True, 'item': _decorate(doc['follows'][series_id]), 'existed': True}
        for old in doc['follows'].values():
            if want_title and _norm_title(old.get('title')) == _norm_title(want_title):
                return {'ok': True, 'item': _decorate(old), 'existed': True}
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
        # 0 集＝还没上线：追进来先记成待播，不上报「有更新」
        'pending': int(snap['episodeCount'] or 0) <= 0,
        'premiereAt': published_at,
        'reserveCount': reserve,
        'checkedAt': _now(),
        'followedAt': _now(),
    })
    with _lock:
        doc = _load()
        doc['follows'][series_id] = entry
        _save(doc)
    return {'ok': True, 'item': _decorate(entry), 'existed': False}


def _follow_by_title(title):
    """只认剧名的预约：上游连这号都还没有，等 check 按名字把它认领回来。"""
    key = 'wait:' + hashlib.sha1(_norm_title(title).encode('utf-8')).hexdigest()[:16]
    with _lock:
        doc = _load()
        for old in doc['follows'].values():
            if _norm_title(old.get('title')) == _norm_title(title):
                return {'ok': True, 'item': _decorate(old), 'existed': True}
        if key in doc['follows']:
            return {'ok': True, 'item': _decorate(doc['follows'][key]), 'existed': True}
        if len(doc['follows']) >= FOLLOW_MAX:
            raise ManjuError('too_many', f'追更清单满了（上限 {FOLLOW_MAX} 部）', 409)
        entry = {
            'id': key, 'title': title, 'albumTitle': title, 'cover': '',
            'albumId': '', 'seasonIndex': 1, 'episodeCount': 0, 'seasonCount': 1,
            'status': None, 'seasonIds': [],
            'lastSeasonIndex': 1, 'lastEpisodeCount': 0, 'lastStatus': None,
            'hasNew': False, 'viewed': False,
            'pending': True, 'needLookup': True,
            'premiereAt': '', 'reserveCount': '',
            'checkedAt': _now(), 'followedAt': _now(),
        }
        doc['follows'][key] = entry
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
    # 0 集＝还没上线。开播这一轮 old_eps 是 0，所以会落到「涨集」那一支。
    if new_eps > 0:
        entry['pending'] = False
    elif not entry.get('needLookup'):
        entry['pending'] = True
    if new_season > old_season:
        entry['hasNew'] = True
    elif new_season == old_season and new_eps > old_eps:
        entry['hasNew'] = True
    # 完结提示：仍在同一季、集数没涨，但状态从更新中变成完结。
    # 待播（0 集）不算完结——上游给 0 集的 right_text 是「全0集」，看起来像完结。
    if (new_eps > 0 and not entry.get('hasNew') and entry.get('status') == 1
            and entry.get('lastStatus') == 0 and new_eps == old_eps):
        entry['hasNew'] = True
    if entry.get('hasNew'):
        # 有新东西就等于没看过，重新亮成未看
        entry['viewed'] = False
    else:
        entry['lastStatus'] = entry.get('status')
    return entry


def _adopt_named(ids=None):
    """只认剧名的预约：上游一旦建了同名条目，就把预约换成真 id，之后按正常逻辑追。

    认领只在名字完全对上时发生（去空格后相等）——上游搜索是松召回，
    只挑包含词的最容易认错一部别的剧。
    """
    with _lock:
        doc = _load()
        waiting = [(k, dict(v)) for k, v in doc['follows'].items()
                   if isinstance(v, dict) and v.get('needLookup')
                   and (not ids or k in ids)]
    for key, entry in waiting[:NAMED_LOOKUP_MAX]:
        title = entry.get('title') or ''
        if not title:
            continue
        try:
            data = _call('search', {'q': title, 'cursor': ''})
        except ManjuError:
            continue
        want = _norm_title(title)
        hit = next((s for s in (data.get('items') or [])
                    if _norm_title(s.get('title')) == want and s.get('id')), None)
        if not hit:
            continue
        try:
            got = _call('detail', {'ids': [str(hit['id'])], 'withSeasons': True})
        except ManjuError:
            continue
        items = got.get('items') or []
        if not items:
            continue
        snap = _pick_series(items[0])
        with _lock:
            live_doc = _load()
            live = live_doc['follows'].pop(key, None)
            if not isinstance(live, dict):
                continue
            live.update(snap)
            live['id'] = str(hit['id'])
            live['needLookup'] = False
            live['pending'] = int(snap.get('episodeCount') or 0) <= 0
            live['foundAt'] = _now()
            live_doc['follows'][live['id']] = live
            _save(live_doc)


def check(ids=None):
    """扫一遍追更清单：读最新集数，标出哪些有更新。返回本轮结果（不推进基线）。"""
    _adopt_named(ids)
    with _lock:
        doc = _load()
        targets = [k for k in doc['follows'] if not ids or k in ids]
        snapshot = {k: dict(doc['follows'][k]) for k in targets}
    if not snapshot:
        return {'ok': True, 'checked': 0, 'freshCount': 0, 'items': []}
    # 上游一批最多认 60 部（实测 10 部 1.2 秒），清单可能更多：按批取全，别让第 61 部以后永远不更新。
    # 只认剧名、还没认领的预约没有上游 id，先跳过，等 _adopt_named 认回来。
    ids = [k for k, v in snapshot.items() if not v.get('needLookup')]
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
    """追更台账的三套索引：具体某一季的 id、它所属合集（albumId）、以及剧名。

    发现页/榜单/搜索给出的都是「某一季」的 id，用户追的也是某一季（季号随合集变），
    所以判断"是否已追"必须都认：只看 id 会把同一部剧的其他季全显示成没追。
    剧名那套是给「只认剧名的预约」用的：上游还没建这号，没有 id 可比。
    """
    with _lock:
        follows = _load()['follows']
    ids = set(follows.keys())
    albums = {e.get('albumId') for e in follows.values() if e.get('albumId')}
    titles = {_norm_title(e.get('title')) for e in follows.values() if e.get('title')}
    for e in follows.values():
        ids.update(str(x) for x in (e.get('seasonIds') or []))
    return ids, albums, titles


def _is_followed(series, ids, albums, titles=frozenset()):
    sid = str(series.get('id') or '')
    album = str(series.get('albumId') or '')
    if sid in ids or bool(album and album in albums):
        return True
    name = _norm_title(series.get('title'))
    return bool(name and name in titles)


def discover(limit=18, cursor='', status='creation_status_1'):
    """发现页：在更的漫剧优先（creation_status_1 实测才是「更新至 N 集」，0 全是完结）。"""
    data = _call('discover', {'limit': limit, 'cursor': cursor, 'status': status})
    ids, albums, titles = _follow_keys()
    items = []
    for s in data.get('items') or []:
        items.append({
            'id': s.get('id'), 'title': s.get('title') or '', 'cover': _cover(s.get('cover')),
            'episodeCount': int(s.get('episodeCount') or 0),
            'seasonIndex': int(s.get('seasonIndex') or 1),
            'status': s.get('status'), 'rightText': s.get('rightText') or '',
            'multiSeason': bool(s.get('multiSeason')),
            'followed': _is_followed(s, ids, albums, titles),
        })
    return {'items': items, 'cursor': data.get('cursor') or '',
            'hasMore': bool(data.get('hasMore'))}


def ranking():
    data = _call('ranking')
    ids, albums, titles = _follow_keys()
    return {'items': [{
        'id': s.get('id'), 'title': s.get('title') or '', 'cover': _cover(s.get('cover')),
        'episodeCount': int(s.get('episodeCount') or 0),
        'followed': _is_followed(s, ids, albums, titles),
    } for s in data.get('items') or []]}


def releases(date=''):
    data = _call('releases', {'date': date} if date else {})
    ids, albums, titles = _follow_keys()
    return {'date': data.get('date') or '', 'dates': data.get('dates') or [],
            'items': [{
                'id': s.get('id'), 'title': s.get('title') or '', 'cover': _cover(s.get('cover')),
                'episodeCount': int(s.get('episodeCount') or 0),
                'online': s.get('online'), 'premiereAt': s.get('publishAt') or '',
                'reserveCount': s.get('heat') or '',
                'followed': _is_followed(s, ids, albums, titles),
            } for s in data.get('items') or []]}


def search(q, cursor=''):
    """按剧名搜漫剧，透传游标：上游一页最多 50 条，热门词要翻几页才给全。

    搜索结果只覆盖上游已建好的剧集：还没上线、但已经排进上新日历的剧，
    在上游搜索里搜不到（实测待播剧按全名搜 0 条），只能从日历里补。
    所以第一页额外并进待播里同名的条目，放在最前面——用户要追的往往正是这些。
    """
    data = _call('search', {'q': q, 'cursor': cursor})
    ids, albums, titles = _follow_keys()
    items = [{
        'id': s.get('id'), 'title': s.get('title') or '', 'cover': _cover(s.get('cover')),
        'episodeCount': int(s.get('episodeCount') or 0),
        'rightText': s.get('rightText') or '',
        'followed': _is_followed(s, ids, albums, titles),
    } for s in data.get('items') or []]
    if not cursor:
        kw = _norm_title(q)
        have = {str(x.get('id')) for x in items}
        pending = []
        if kw:
            try:
                upcoming = _upcoming()
            except ManjuError:
                upcoming = []
            for s in upcoming:
                sid = str(s.get('id'))
                if sid in have or kw not in _norm_title(s.get('title')):
                    continue
                pending.append({
                    'id': sid, 'title': s.get('title') or '',
                    'cover': _cover(s.get('cover')),
                    'episodeCount': 0, 'rightText': '待播', 'upcoming': True,
                    'premiereAt': s.get('publishAt') or '',
                    'reserveCount': s.get('heat') or '',
                    'followed': _is_followed(s, ids, albums, titles),
                })
                have.add(sid)
        items = pending + items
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

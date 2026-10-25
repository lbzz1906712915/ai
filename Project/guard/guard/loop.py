"""静默播放（网易云音乐创作者任务自循环）：引擎进程管理与状态聚合。

引擎本体是 player/loop.mjs（Node + playwright-core，驱动本机缓存的 Chromium）：
静音加载网易云**官方网页播放器**，走官方播放与上报链路，放完一遍计一遍。
本模块只做进程管理与状态读取，不碰任何网易云接口——签名重放、伪造上报都不做。

登录态放在持久浏览器目录（LOOP_DIR/profile）：用户在 Mac 上扫码一次，之后
headless 复用。计数与进度落 LOOP_DIR/state.json，守护重启、引擎崩溃都不丢，
引擎重启时按同一首歌从上次计数继续。

入参可接收三类来源：网易云 163cn.tv 短链、music.163.com 网页直链、纯数字 ID；
playlist / artist / album 都会拉全清单 → 在清单内顺序循环（不再只播一首）。
"""
import collections
import json
import os
import pathlib
import signal
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import config, log

LOCK = threading.Lock()
# 引擎反复崩溃的重拉限流：一小时窗口内最多这么多次，超了就停手并在状态里说明。
RESTART_WINDOW = 3600.0
RESTART_MAX = 10
_restart_times = collections.deque()

NETEASE_UA = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'
NETEASE_REFERER = 'https://music.163.com/'
# 不登录也能拉的网易云官方 JSON 接口（用 UA + Referer，cookie 视工程师懒区）。任何走这条链路的
# 数据都来自网易云自己的接口、不会因本地代码而失真；上层用来做「解析短链 → 拿到歌单/歌手歌曲清单」。
NETEASE_SHORT_HOSTS = ('163cn.tv', '163.com')


def _http_json(url, timeout=8):
    """GET 一个 JSON，UA + Referer 假装网页端；2xx 解析 JSON，否则 None。"""
    req = urllib.request.Request(url, headers={'User-Agent': NETEASE_UA, 'Referer': NETEASE_REFERER, 'Accept': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if getattr(resp, 'status', 200) != 200:
                return None
            data = resp.read()
            if isinstance(data, bytes):
                data = data.decode('utf-8', errors='replace')
            return json.loads(data)
    except (urllib.error.URLError, json.JSONDecodeError, TimeoutError, OSError, ValueError):
        return None


def _short_to_long(url):
    """163cn.tv 短链 → music.163.com 长链（拿 HEAD Location）。无跳转 / 非法链接原样回。"""
    if not url.startswith(('http://', 'https://')):
        return url
    try:
        req = urllib.request.Request(url, method='HEAD', headers={'User-Agent': NETEASE_UA, 'Referer': NETEASE_REFERER})
        with urllib.request.urlopen(req, timeout=8) as resp:
            return resp.geturl() or url
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return url


def _classify_url(raw):
    """从 163cn.tv / music.163.com 长链里抽出 (kind, id, name_hint=None)。
    kind ∈ {'song','playlist','artist','album'}；其它类型（电台/MFM/主播）一律不识别。
    163 用 SPA 路由：#/artist?id=126281909 — hash 段里既有 kind 也有 query。
    直链（playlist?id=…）：query 在 path 段；hash URL：path 在 hash 段、query 在 hash 之后的子串里。
    先看 '?' 与 '#' 谁在前：hash 在前 → 路径走 hash；hash 在后（不在）→ 路径是 '?' 之前的部分。"""
    s = raw.strip()
    if s.isdigit() and len(s) >= 5:
        return 'song', s, None
    qmark = s.find('?')
    hashmark = s.find('#')
    if hashmark != -1 and (qmark == -1 or hashmark < qmark):
        # 「#/artist?id=…」形态：path 在 hash 之后，query 跟着再 '?' 拆
        rest = s[hashmark + 1:]
        path, query = ((rest.split('?', 1) + [''])[:2])
    else:
        path, query = ((s.split('?', 1) + [''])[:2])
        if '#' in path:
            path = path.split('#', 1)[1]
    qs = urllib.parse.parse_qs(query)
    kind = None
    if path.startswith('/song') or '/song' in path: kind = 'song'
    elif path.startswith('/playlist') or '/playlist' in path: kind = 'playlist'
    elif path.startswith('/artist') or '/artist' in path: kind = 'artist'
    elif path.startswith('/album') or '/album' in path: kind = 'album'
    sid = (qs.get('id') or [''])[0]
    if kind and sid.isdigit():
        return kind, sid, None
    if sid.isdigit() and len(sid) >= 5:
        return 'song', sid, None
    return None, None, None


def _songs_from_song(song_id):
    j = _http_json(f'https://music.163.com/api/v3/song/detail?ids=[{song_id}]&c=[{{"id":{song_id}}}]')
    if not j: return None, None, None
    songs = j.get('songs') or []
    if not songs: return None, None, None
    name = songs[0].get('name') or ''
    artists = songs[0].get('ar') or []
    artist_name = ' / '.join((a.get('name') or '') for a in artists if a.get('name')) or '未知'
    song = {'id': str(songs[0].get('id') or song_id), 'name': name, 'durationSec': int((songs[0].get('dt') or 0) // 1000)}
    return artist_name, name, [song]


def _songs_from_playlist(pid):
    j = _http_json(f'https://music.163.com/api/v6/playlist/detail?id={pid}')
    if not j: return None, None, None
    pl = j.get('playlist') or {}
    name = pl.get('name') or ''
    tracks = pl.get('tracks') or []
    songs = []
    for t in tracks:
        sid = t.get('id')
        if not sid: continue
        songs.append({'id': str(sid), 'name': t.get('name') or '', 'durationSec': int((t.get('dt') or 0) // 1000)})
    if not songs: return None, None, None
    return name, songs


def _songs_from_artist(aid):
    j = _http_json(f'https://music.163.com/api/v1/artist/{aid}')
    if not j: return None, None, None
    name = (j.get('artist') or {}).get('name') or ''
    songs_raw = j.get('hotSongs') or []
    songs = []
    for s in songs_raw:
        sid = s.get('id')
        if not sid: continue
        songs.append({'id': str(sid), 'name': s.get('name') or '', 'durationSec': int((s.get('duration') or s.get('dt') or 0) // 1000)})
    if not songs: return None, None, None
    return name, songs


def _songs_from_album(album_id):
    j = _http_json(f'https://music.163.com/api/v1/album/{album_id}')
    if not j: return None, None, None
    name = (j.get('album') or {}).get('name') or ''
    songs_raw = j.get('songs') or []
    songs = []
    for s in songs_raw:
        sid = s.get('id')
        if not sid: continue
        songs.append({'id': str(sid), 'name': s.get('name') or '', 'durationSec': int((s.get('dt') or 0) // 1000)})
    if not songs: return None, None, None
    return name, songs


def _extract_url(text):
    """网易云分享文案是「分享XX「歌名」 https://163cn.tv/bh334ikI (来自@网易云音乐)」形态——
    用户在 App 输入框整段粘过来时，需要先把 URL 从文本里抠出来再分类。
    没找到 URL 就原样回（让 _classify 自己兜底）。"""
    import re
    m = re.search(r'https?://[A-Za-z0-9._~:/?#@!$&\'()*+,;=%-]+', text)
    return m.group(0) if m else text.strip()


def resolve(raw):
    """把网易云链接/数字 ID 拆成 (kind, name, songs)。

    输入：163cn.tv 短链 / music.163.com 长链 / 纯 5+ 位数字 / 整段网易云分享文案（先抽 URL）。
    输出：{ok, kind, name, id, songs:[{id,name,durationSec}], source} 或 {ok:false, error, message}。
    所有「找不到 / 不是网易云链接」一律回 ok:false+message，UI 层要明确给用户看。"""
    if not isinstance(raw, str):
        return {'ok': False, 'error': 'bad-input', 'message': '需要传一个字符串（链接或数字 ID）'}
    s = _extract_url(raw).strip()
    if not s:
        return {'ok': False, 'error': 'bad-input', 'message': '空字符串'}
    # 短链先解开
    if '163cn.tv' in s or s.startswith('http://163.cn/'):
        s = _short_to_long(s)
    kind, sid, _ = _classify_url(s)
    if not kind or not sid:
        return {'ok': False, 'error': 'unrecognized',
                'message': '识别不了这个链接：只接 163cn.tv / music.163.com 的歌单/歌手/单曲/专辑页，或 5 位以上数字 ID'}
    name, songs = None, None
    artist_name = None
    if kind == 'song':
        artist_name, name, songs = _songs_from_song(sid) or (None, None, None)
        if not songs:
            return {'ok': False, 'error': 'fetch-failed',
                    'message': '拿不到这首单曲的详情（可能已下架 / 接口被风控）', 'kind': kind, 'id': sid}
        return {'ok': True, 'kind': 'song', 'name': name or '', 'id': sid,
                'songs': songs, 'source': 'song'}
    if kind == 'playlist':
        name, songs = _songs_from_playlist(sid)
    elif kind == 'artist':
        name, songs = _songs_from_artist(sid)
    elif kind == 'album':
        name, songs = _songs_from_album(sid)
    if not songs:
        return {'ok': False, 'error': 'fetch-failed',
                'message': '拿不到这个歌单的曲目清单（无登录态 / 接口被风控 / 已删除）',
                'kind': kind, 'id': sid}
    return {'ok': True, 'kind': kind, 'name': name or '', 'id': sid,
            'songs': songs, 'source': kind}


def _write_playlist(playlist):
    """把 playlist 写到 meta 旁；引擎读这个文件就能循环整张清单。"""
    p = config.LOOP_DIR / 'playlist.json'
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + '.tmp')
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump({'songs': playlist}, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)
    return p


def _read_playlist():
    p = config.LOOP_DIR / 'playlist.json'
    try:
        return json.loads(pathlib.Path(p).read_text(encoding='utf-8')).get('songs') or []
    except (OSError, ValueError):
        return []


def _paths():
    d = config.LOOP_DIR
    return d, d / 'state.json', d / 'meta.json', config.LOGS / 'netease-loop.log'


def _read_json(p):
    try:
        data = json.loads(pathlib.Path(p).read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_json(p, data):
    p = pathlib.Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, p)


def _pid_alive(pid, needle):
    """按 pid + 命令行特征判存活：光 os.kill(pid,0) 会被 pid 复用骗到。"""
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:
        out = subprocess.run(['ps', '-p', str(pid), '-o', 'command='],
                             capture_output=True, text=True, timeout=3).stdout
        return needle in out
    except Exception:
        return False


def _engine_cmd(mode, song='', target=650, gap=20, playlist_path=''):
    node = config.NODE_BIN if os.path.exists(config.NODE_BIN) else 'node'
    cmd = [node, str(config.LOOP_ENGINE)]
    if mode == 'auth':
        cmd += ['--auth']
    else:
        cmd += ['--run', '--target', str(int(target)), '--gap', str(int(gap)),
                '--state', str(_paths()[1]), '--profile', str(config.LOOP_DIR / 'profile')]
        if playlist_path:
            cmd += ['--playlist', playlist_path]
        elif song:
            # 单曲兼容：老接口没传 playlist 就退到「单曲循环」模式
            cmd += ['--song', str(song)]
    # run 模式一跑按天计：用 caffeinate 顶住系统休眠（登录窗口不需要，人在屏幕前）
    if mode == 'run' and os.path.exists('/usr/bin/caffeinate'):
        cmd = ['/usr/bin/caffeinate', '-i'] + cmd
    return cmd


def _spawn(mode, song='', target=650, gap=20, playlist_path=''):
    """无头/有头拉起引擎；日志追加到 LOGS/netease-loop.log。返回 pid。"""
    _, _, _, logpath = _paths()
    logpath.parent.mkdir(parents=True, exist_ok=True)
    config.LOOP_DIR.mkdir(parents=True, exist_ok=True)
    fh = open(logpath, 'ab')
    proc = subprocess.Popen(_engine_cmd(mode, song, target, gap, playlist_path),
                            stdout=fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                            cwd=str(config.LOOP_PLAYER_DIR), start_new_session=True)
    fh.close()
    return proc.pid


def _engine_alive(meta):
    return _pid_alive(meta.get('enginePid'), 'loop.mjs')


def _auth_alive(meta):
    return _pid_alive(meta.get('authPid'), 'loop.mjs')


def validate(song='', target=650, gap=20, playlist=None):
    """入参校验：返回 (ok, 错误说明)。song 与 playlist 至少一个；都传以 playlist 为准（歌单优先）。"""
    if not isinstance(target, int) or not (1 <= target <= 10000):
        return False, 'target 需要是 1-10000 的整数（目标循环遍数，达标自动收尾）'
    if not isinstance(gap, int) or not (0 <= gap <= 600):
        return False, 'gap 需要是 0-600 的整数（每遍播完整张歌单后的间隔秒数）'
    if playlist is not None:
        if not isinstance(playlist, list) or not playlist:
            return False, 'playlist 需要是非空数组（[{id,name}, ...]）'
        for s in playlist:
            if not isinstance(s, dict) or not str(s.get('id') or '').isdigit():
                return False, 'playlist 里每项必须是 {id:"数字字符串", name:"..."}'
        return True, ''
    s = str(song or '').strip()
    if not (s.isdigit() and len(s) >= 5):
        return False, '需要 songId（5 位以上数字）或 playlist（[{id,name}, ...]）；都不传，没法解释。'
    return True, ''


def start(song='', target=650, gap=20, playlist=None, name='', kind=''):
    """启引擎。优先 playlist；只有 songId 时回退到单曲循环（兼容旧入口）。
    playlist 形如 [{id, name, durationSec?}, ...]，会被写到 playlist.json 给引擎读。"""
    target = int(target); gap = int(gap)
    use_playlist = isinstance(playlist, list) and len(playlist) > 0
    ok, err = validate(song if not use_playlist else '', target, gap, playlist if use_playlist else None)
    if not ok:
        return {'ok': False, 'error': 'bad-request', 'message': err}
    with LOCK:
        d, state_p, meta_p, _ = _paths()
        meta = _read_json(meta_p)
        if _engine_alive(meta):
            return {'ok': False, 'error': 'already-running',
                    'message': '引擎已在跑（pid %s），先停止再改参数' % meta.get('enginePid')}
        if not config.LOOP_ENGINE.exists():
            return {'ok': False, 'error': 'engine-missing',
                    'message': f'找不到引擎 {config.LOOP_ENGINE}（player/loop.mjs 没随守护部署）'}
        playlist_path = ''
        head_song = ''
        if use_playlist:
            playlist_path = _write_playlist(playlist)
            head_song = str(playlist[0]['id'])
            display_name = name or f'歌单 {len(playlist)} 首'
            meta_kind = kind or 'playlist'
        else:
            display_name = ''
            head_song = str(song).strip()
            meta_kind = 'song'
        try:
            pid = _spawn('run', head_song, target, gap, playlist_path)
        except OSError as exc:
            return {'ok': False, 'error': 'spawn-failed', 'message': f'拉起引擎失败：{exc}'}
        _restart_times.clear()
        meta.update({
            'active': True, 'songId': head_song, 'target': int(target), 'gap': int(gap),
            'kind': meta_kind, 'name': display_name,
            'playlistSize': len(playlist) if use_playlist else 1,
            'enginePid': pid, 'startedAt': int(time.time()), 'manualStop': False,
        })
        _write_json(meta_p, meta)
        init_state = {
            'state': 'starting',
            'songId': head_song, 'target': int(target), 'gap': int(gap),
            'kind': meta_kind, 'name': display_name,
            'playlistSize': len(playlist) if use_playlist else 1,
            'playlistIndex': 0, 'playlistRound': 0,
            'count': _read_json(state_p).get('count', 0) if (use_playlist and _read_json(state_p).get('kind') == meta_kind and _read_json(state_p).get('name') == display_name) else 0,
            'message': '引擎已拉起，等待页面加载',
        }
        _write_json(state_p, init_state)
        return {'ok': True, 'message': '静默播放已启动', 'enginePid': pid,
                'kind': meta_kind, 'name': display_name,
                'playlistSize': init_state['playlistSize']}


def stop():
    with LOCK:
        _, state_p, meta_p, _ = _paths()
        meta = _read_json(meta_p)
        pid = meta.get('enginePid')
        killed = False
        if _pid_alive(pid, 'loop.mjs'):
            try:
                os.killpg(pid, signal.SIGTERM)
                killed = True
            except OSError:
                pass
        state = _read_json(state_p)
        count = state.get('count', 0)
        _write_json(state_p, {**state, 'state': 'stopped', 'message': f'已手动停止（保留计数 {count}）'})
        meta.update({'active': False, 'manualStop': True, 'enginePid': None})
        _write_json(meta_p, meta)
        return {'ok': True, 'killed': killed, 'count': count, 'message': '已停止'}


def login():
    """在 Mac 屏幕上有头开一个网易云窗口，用户扫码登录一次（登录态存持久目录）。"""
    with LOCK:
        _, _, meta_p, _ = _paths()
        meta = _read_json(meta_p)
        if _auth_alive(meta):
            return {'ok': True, 'message': '登录窗口已经开着，请在 Mac 屏幕上扫码', 'reused': True}
        if not config.LOOP_ENGINE.exists():
            return {'ok': False, 'error': 'engine-missing', 'message': '引擎未部署'}
        pid = _spawn('auth')
        meta.update({'authPid': pid, 'authStartedAt': int(time.time())})
        _write_json(meta_p, meta)
        return {'ok': True, 'message': '已在 Mac 上打开登录窗口（5 分钟内扫码有效）', 'authPid': pid}


def status():
    d, state_p, meta_p, log_p = _paths()
    meta = _read_json(meta_p)
    state = _read_json(state_p)
    engine_alive = _engine_alive(meta)
    auth_alive = _auth_alive(meta)
    tail_msg = ''
    if state.get('message'):
        tail_msg = state['message']
    playlist = _read_playlist()
    return {
        'ok': True,
        'active': bool(meta.get('active')) and engine_alive,
        'engineAlive': engine_alive,
        'authWindowOpen': auth_alive,
        'state': state.get('state', 'idle'),
        'kind': state.get('kind') or meta.get('kind') or ('playlist' if (state.get('playlistSize') or meta.get('playlistSize') or 0) > 1 else 'song'),
        'name': state.get('name') or meta.get('name') or '',
        'songId': state.get('songId') or meta.get('songId'),
        'songName': state.get('songName'),
        'playlistSize': int(state.get('playlistSize') or meta.get('playlistSize') or (len(playlist) if playlist else 1)),
        'playlistIndex': int(state.get('playlistIndex') or 0),
        'playlistRound': int(state.get('playlistRound') or 0),
        'playlistName': state.get('name') or meta.get('name') or '',
        'songs': playlist,
        'count': int(state.get('count') or 0),
        'target': int(state.get('target') or meta.get('target') or 650),
        'gap': int(state.get('gap') or meta.get('gap') or 20),
        'progressSec': state.get('progressSec'),
        'progressDur': state.get('progressDur'),
        'message': tail_msg,
        'tickAt': state.get('tickAt'),
        'lastProgressAt': state.get('lastProgressAt'),
        'startedAt': meta.get('startedAt'),
        'enginePid': meta.get('enginePid'),
        'stateFile': str(state_p),
        'engineLog': str(log_p),
    }


def supervisor_once():
    """监督一步：显式启动过（active）且引擎死了、但状态还自认在跑 → 重拉；限流防疯狂重启。"""
    with LOCK:
        _, state_p, meta_p, _ = _paths()
        meta = _read_json(meta_p)
        if not meta.get('active') or meta.get('manualStop'):
            return
        state = _read_json(state_p)
        if _engine_alive(meta):
            return
        st = state.get('state')
        if st in ('done', 'stopped', 'login-required', 'error', 'auth-open'):
            meta['active'] = False
            _write_json(meta_p, meta)
            return
        now = time.time()
        while _restart_times and now - _restart_times[0] > RESTART_WINDOW:
            _restart_times.popleft()
        if len(_restart_times) >= RESTART_MAX:
            _write_json(state_p, {**state, 'state': 'error',
                                  'message': f'引擎一小时内崩溃 {RESTART_MAX} 次，已停止自动重拉'})
            meta.update({'active': False, 'enginePid': None})
            _write_json(meta_p, meta)
            log.get_logger().warning('[loop] 引擎反复崩溃，停止自动重拉')
            return
        _restart_times.append(now)
        try:
            ppath = ''
            if (meta.get('kind') or 'song') != 'song':
                pp = config.LOOP_DIR / 'playlist.json'
                if pp.exists():
                    ppath = str(pp)
            pid = _spawn('run', state.get('songId') or meta.get('songId'),
                         int(meta.get('target') or 650), int(meta.get('gap') or 20), ppath)
        except OSError as exc:
            _write_json(state_p, {**state, 'state': 'error', 'message': f'重拉失败：{exc}'})
            meta['active'] = False
            _write_json(meta_p, meta)
            return
        meta['enginePid'] = pid
        _write_json(meta_p, meta)
        log.get_logger().info(f'[loop] 引擎意外退出（状态 {st}），已重拉 pid={pid}')


def supervisor_forever(stop_event):
    while not stop_event.wait(30):
        try:
            supervisor_once()
        except Exception as exc:  # 监督线程绝不因一次异常退出
            log.get_logger().warning(f'[loop] 监督异常：{exc}')

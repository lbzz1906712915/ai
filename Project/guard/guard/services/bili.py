"""B 站视频内容提取：字幕优先，没字幕才下音频转写；输出只有一个正文一段。

口径（旧 `scripts/bili/bili_extract.py` 原样搬）：
- 字幕取播放器接口给的第一条有正文的（不管语种顺序，上游按语言优先级排好了）；
- 没字幕就下音频：DASH 多档取带宽最高那条；老视频没有 DASH 时回退 `durl` 多段顺序拼接；
- 转写先变速再识别（`GUARD_BILI_ASR_SPEED`，默认 1.5 倍），时间轴再乘回去；
- 试看片段不做推测，用覆盖时长硬校验：不足视频 90% 在 warnings 标明已覆盖比例；
- 分段上限 2000、全文上限 12 万字，超出置 `truncated` 再截断。

失败一律 `BiliError`，由外壳翻成 `{"ok": false, ...}` 信封；设计好的失败也是退出码 0。
"""
import os
import pathlib
import re
import shutil
import tempfile

from guard.ports import asr, bili as bili_port
from guard.ports import http

DESC_MAX = 500
SEGMENT_CAP = 2000
TRANSCRIPT_MAX = 120000
STAT_KEYS = ('view', 'danmaku', 'reply', 'favorite', 'coin', 'share', 'like')
CJK_RE = re.compile(r'[\u4e00-\u9fff]')
TMP_DIR = os.environ.get('GUARD_TMP_DIR') or None
MIN_AUDIO_BYTES = 10240
MIN_SEGMENT_BYTES = 1024


class BiliError(Exception):
    """带错误码的失败。外壳按 `envelope()` 输出，调用方按 `errorCode` 分支。"""

    def __init__(self, code, message, status=502, retryable=True):
        super().__init__(f'{code}: {message}')
        self.code = code
        self.message = message
        self.status = status
        self.retryable = retryable

    def envelope(self):
        return {'ok': False, 'errorCode': self.code, 'message': self.message,
                'status': self.status, 'retryable': self.retryable}


def _cookie():
    return os.environ.get('GUARD_BILI_COOKIE', '').strip()


def _asr_speed():
    try:
        value = float(os.environ.get('GUARD_BILI_ASR_SPEED') or 1.5)
    except ValueError:
        value = 1.5
    return max(0.5, min(4.0, value))


def collapse_cjk_spaces(text):
    """whisper 对中文常输出字间空格；只在汉字之间去空格，保留英文单词间隔。"""
    return re.sub(r'(?<=' + CJK_RE.pattern + r')\s+(?=' + CJK_RE.pattern + r')', '', text or '')


def join_transcript(segments):
    texts = [s['text'] for s in segments]
    joined = ''.join(texts)
    if joined and len(CJK_RE.findall(joined)) * 5 < len(re.sub(r'\s', '', joined)):
        joined = ' '.join(t.strip() for t in texts if t.strip())
    return joined


def parse_srt(text):
    """srt → [{from, to, text}]；时间戳解析不出的整块跳过，不猜。"""
    def ts(stamp):
        h, m, rest = stamp.strip().split(':')
        sec, ms = rest.split(',')
        return int(h) * 3600 + int(m) * 60 + int(sec) + int(ms) / 1000

    segments, block = [], []
    for line in text.splitlines() + ['']:
        line = line.strip()
        if not line:
            time_line = next((b for b in block if '-->' in b), None)
            if time_line:
                content = ' '.join(block[block.index(time_line) + 1:]).strip()
                if content:
                    start, end = [x.strip() for x in time_line.split('-->')]
                    try:
                        segments.append({'from': ts(start), 'to': ts(end),
                                         'text': collapse_cjk_spaces(content)})
                    except ValueError:
                        pass
            block = []
        else:
            block.append(line)
    return segments


def audio_urls(play_json):
    """播放地址 → 音频流列表。DASH 取带宽最高一档；没有 DASH 就用 `durl` 各段。"""
    data = (play_json or {}).get('data') or {}
    audios = ((data.get('dash') or {}).get('audio') or [])
    if audios:
        best = max(audios, key=lambda a: a.get('bandwidth') or a.get('id') or 0)
        url = best.get('baseUrl') or best.get('base_url')
        return [url] if url else []
    urls = []
    for seg in data.get('durl') or []:
        url = seg.get('url') or (seg.get('backup_url') or [None])[0]
        if url:
            urls.append(url)
    return urls


def _call(label, fn, *args):
    """端口抛 FetchError 时统一翻成"上游不可用"，把中文标签补进 detail。"""
    try:
        return fn(*args)
    except http.FetchError as exc:
        raise BiliError('BILI_UPSTREAM', f'{label}失败：{exc}', 502, True)


def _resolve(target, cookie):
    try:
        return bili_port.resolve_bvid(target, cookie)
    except http.FetchError as exc:
        # 短链本身 404 是"目标无效"；断网/超时才是上游不可用。
        if exc.code == 'http_status' and 'HTTP 404' in exc.detail:
            raise BiliError('INVALID_TARGET', '短链无法解析：目标不存在', 400, False)
        raise BiliError('BILI_UPSTREAM', f'短链展开失败：{exc}', 502, True)


def _subtitles(bvid, cid, cookie):
    """播放器字幕 → (segments, meta, warnings)；没有字幕返回 (None, None, [])。"""
    if not cid:
        return None, None, []
    player_json = _call('播放器信息', bili_port.player, bvid, cid, cookie)
    for sub in bili_port.subtitles(player_json):
        body = _call('字幕内容', bili_port.subtitle_body, sub['url'], cookie)
        if not body:
            continue
        segments = [{'from': it.get('from'), 'to': it.get('to'),
                     'text': collapse_cjk_spaces(it.get('content', ''))}
                    for it in body if isinstance(it, dict) and it.get('content')]
        return segments, {'engine': 'cc', 'model': sub['lang']}, []
    return None, None, []


def _download_audio(urls, work, cookie):
    """下载音频流；多段就顺序拼成一个 m4s。返回拼好的文件路径。"""
    m4s = work / 'audio.m4s'
    if len(urls) == 1:
        written = _call('音频下载', bili_port.download, urls[0], m4s, cookie)
        if written < MIN_AUDIO_BYTES:
            raise BiliError('BILI_UPSTREAM', f'音频流下载失败（仅 {written} 字节）')
        return m4s

    parts = []
    for i, url in enumerate(urls):
        part = work / f'part{i}.m4s'
        written = _call('音频下载', bili_port.download, url, part, cookie)
        if written < MIN_SEGMENT_BYTES:
            raise BiliError('BILI_UPSTREAM', f'音频分段下载失败（第{i + 1}段，仅 {written} 字节）')
        parts.append(part)
    m4s.write_bytes(b''.join(p.read_bytes() for p in parts))
    for part in parts:
        part.unlink(missing_ok=True)
    return m4s


def _transcribe(bvid, cid, work, duration_sec, cookie):
    """音频 → wav → whisper；返回 (segments, meta, warnings)。"""
    if not pathlib.Path(asr.MODEL).exists():
        raise BiliError('BILI_TRANSCRIBE_FAILED',
                        f'whisper 模型文件不存在: {asr.MODEL}（GUARD_WHISPER_MODEL 可覆写）',
                        500, False)

    play_json = _call('播放地址', bili_port.playurl, bvid, cid, cookie)
    urls = audio_urls(play_json)
    if not urls:
        raise BiliError('BILI_UPSTREAM', '没有可下载的音频流（试看/区域限制或接口风控）')

    m4s = _download_audio(urls, work, cookie)
    speed = _asr_speed()
    wav = work / 'audio.wav'
    try:
        asr.to_wav(m4s, wav, speed, work)
        srt = asr.transcribe(wav, work / 'asr', work)
    except asr.AsrError as exc:
        if exc.kind == 'timeout':
            raise BiliError('UPSTREAM_TIMEOUT', exc.detail, 504, True)
        raise BiliError('BILI_TRANSCRIBE_FAILED', exc.detail, 500, False)

    segments = parse_srt(srt)
    if not segments:
        raise BiliError('BILI_TRANSCRIBE_FAILED', '转写完成但没有识别出语音内容', 500, False)
    if speed != 1.0:
        # srt 时间轴是加速后的（时长 = 原时长 / 倍速），真实时间 = 加速时间 × 倍速
        for seg in segments:
            seg['from'] = round((seg['from'] or 0) * speed, 3)
            seg['to'] = round((seg['to'] or 0) * speed, 3)

    meta = {'engine': 'whisper.cpp', 'model': pathlib.Path(asr.MODEL).name,
            'language': 'zh', 'speed': speed}
    warnings = []
    # 试看片段硬校验：转写覆盖时长不足视频 90% 时在 warnings 标记，coverage 记录实际比例
    if duration_sec and segments:
        covered = (segments[-1]['to'] or 0) / duration_sec
        meta['coverage'] = round(covered, 2)
        if covered < 0.9:
            hint = '' if cookie else '；配置 GUARD_BILI_COOKIE（登录态）后重试'
            warnings.insert(0, f'bili-audio-partial: 音频疑似试看片段，仅覆盖视频约 {round(covered * 100)}%'
                               f'（{round(segments[-1]["to"])}s/{duration_sec}s），transcript 不完整{hint}')
    return segments, meta, warnings


def extract(target):
    """一次完整提取；成功返回正文，失败抛 `BiliError`。"""
    target = (target or '').strip()
    cookie = _cookie()

    bvid = _resolve(target, cookie)
    if not bvid:
        raise BiliError('INVALID_TARGET', '无法解析 BV 号：支持 BV 号、视频页 URL 或 b23.tv 短链',
                        400, False)

    view_json = _call('视频信息', bili_port.view, bvid, cookie)
    data = view_json.get('data') if isinstance(view_json, dict) else None
    if not isinstance(view_json, dict) or view_json.get('code') != 0 or not isinstance(data, dict):
        api_msg = view_json.get('message') if isinstance(view_json, dict) else None
        raise BiliError('BILI_VIDEO_NOT_FOUND',
                        f'视频信息获取失败: {api_msg or "接口无数据"}（可能已删除/仅自见/风控）',
                        404, False)

    pages = data.get('pages') or []
    cid = (pages[0] or {}).get('cid') if pages else None

    segments, source_meta, warnings = _subtitles(bvid, cid, cookie)
    work = pathlib.Path(tempfile.mkdtemp(prefix='bili-', dir=TMP_DIR))
    try:
        if segments is None:
            if not cid:
                raise BiliError('BILI_UPSTREAM', '视频缺少 cid，无法下载音频')
            segments, source_meta, warnings = _transcribe(
                bvid, cid, work, data.get('duration') or 0, cookie)
    finally:
        shutil.rmtree(work, ignore_errors=True)

    transcript = join_transcript(segments)
    truncated = len(segments) > SEGMENT_CAP or len(transcript) > TRANSCRIPT_MAX
    stat = data.get('stat') or {}
    return {
        'ok': True,
        'video': {
            'bvid': data.get('bvid'), 'aid': data.get('aid'), 'title': data.get('title'),
            'owner': (data.get('owner') or {}).get('name'),
            'ownerMid': (data.get('owner') or {}).get('mid'),
            'durationSec': data.get('duration'), 'pubdate': data.get('pubdate'),
            'tname': data.get('tname'), 'desc': (data.get('desc') or '')[:DESC_MAX],
            'pages': len(pages), 'cid': cid,
            'stat': {k: stat.get(k) for k in STAT_KEYS},
            'url': f"https://www.bilibili.com/video/{data.get('bvid') or bvid}",
        },
        'transcriptSource': source_meta,
        'segmentCount': len(segments),
        'truncated': truncated,
        'warnings': warnings,
        'transcript': transcript[:TRANSCRIPT_MAX],
        'segments': segments[:SEGMENT_CAP],
    }

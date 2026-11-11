#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""B 站视频内容提取（工具面 GET /v1/bili 的执行体）。

流程：解析 BV 号 → view 元数据 → CC 字幕优先；无字幕则下载音频流，
ffmpeg 转 16k 单声道 wav，本机 whisper.cpp（small 模型）转写。
约定：
- stdout 只输出一行 UTF-8 JSON；成功 {"ok": true, ...}，失败 {"ok": false, errorCode, message, status, retryable}；
- 中间产物（音频/模型输出）默认落系统临时目录（GUARD_TMP_DIR 可覆盖），进程退出即删；
  不建议指到 ~/Documents 下：守护进程树里的 ffmpeg/whisper-cli 无 Documents 授权会挂起；
- 网络与外部工具全部走 curl/ffmpeg/whisper-cli 子进程，与 market 脚本同一套本机依赖。
"""
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

AI_ROOT = os.environ.get('AI_ROOT') or str(pathlib.Path(__file__).resolve().parents[2])

UA = ('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/124.0 Safari/537.36')
REFERER = 'https://www.bilibili.com/'
# 可选登录态：部分视频未登录只发 60 秒试看流，配置 SESSDATA Cookie 后拿全量
BILI_COOKIE = os.environ.get('GUARD_BILI_COOKIE', '').strip()
WHISPER_BIN = os.environ.get('GUARD_WHISPER_BIN', '/opt/homebrew/bin/whisper-cli')
# 模型文件在守护状态区（2026-10 起真相源，与 config.STATE_DIR 同源）；旧 ~/.guard/models 已不存在
WHISPER_MODEL = os.environ.get('GUARD_WHISPER_MODEL',
                               str(pathlib.Path(AI_ROOT) / 'state' / 'models' / 'ggml-small.bin'))
FFMPEG_BIN = os.environ.get('GUARD_FFMPEG_BIN', '/opt/homebrew/bin/ffmpeg')
TMP_DIR = os.environ.get('GUARD_TMP_DIR') or None
# 转写加速：whisper 耗时 ∝ 音频时长，先变速再转写（1.5 倍对中文 small 模型精度影响很小）。
ASR_SPEED = max(0.5, min(4.0, float(os.environ.get('GUARD_BILI_ASR_SPEED', '1.5') or 1.5)))
DESC_MAX = 500
SEGMENT_CAP = 2000       # 输出给调用方的分段上限（转写全文仍在 transcript）
TRANSCRIPT_MAX = 120000  # transcript 字符上限，超出截断并标记
STAT_KEYS = ('view', 'danmaku', 'reply', 'favorite', 'coin', 'share', 'like')
CJK_RE = re.compile(r'[\u4e00-\u9fff]')


def fail(code, message, status=502, retryable=True):
    print(json.dumps({'ok': False, 'errorCode': code, 'message': message,
                      'status': status, 'retryable': retryable}, ensure_ascii=False))
    raise SystemExit(0)


def curl_text(url, timeout=20, out=None):
    """curl 抓取；out 给定时下载到文件，返回 ('', rc)，否则返回 (text, rc)。"""
    cmd = ['curl', '-LfsS', '-m', str(timeout), '-A', UA, '-H', 'Referer: ' + REFERER]
    if BILI_COOKIE:
        cmd += ['-H', 'Cookie: ' + BILI_COOKIE]
    if out:
        cmd += ['-o', out]
    cmd.append(url)
    p = subprocess.run(cmd, capture_output=True)
    if out:
        return '', p.returncode
    return p.stdout.decode('utf-8', 'replace'), p.returncode


def curl_json(url, timeout=20):
    text, rc = curl_text(url, timeout)
    if rc:
        return None
    try:
        return json.loads(text)
    except ValueError:
        return None


def resolve_bvid(target):
    """从 BV 号 / 视频页 URL / b23.tv 短链里解析 BV 号；短链跟随 302。

    b23.tv 分享码跳到 BV 页直接取 BV；跳到 av 页（b23.tv/av<aid> 也如此）时用 aid 换 bvid。
    """
    target = (target or '').strip()
    m = re.search(r'(BV[0-9A-Za-z]{10})', target)
    if m:
        return m.group(1)
    if target.lower().startswith(('http://', 'https://')):
        p = subprocess.run(['curl', '-LfsS', '-m', '15', '-A', UA, '-o', '/dev/null',
                            '-w', '%{url_effective}', target], capture_output=True)
        if p.returncode == 0:
            effective = p.stdout.decode('utf-8', 'replace')
            m = re.search(r'(BV[0-9A-Za-z]{10})', effective)
            if m:
                return m.group(1)
            m = re.search(r'/av(\d+)', effective) or re.search(r'b23\.tv/av(\d+)', target)
            if m:
                view = curl_json(f'https://api.bilibili.com/x/web-interface/view?aid={m.group(1)}')
                bvid = ((view or {}).get('data') or {}).get('bvid')
                if bvid:
                    return bvid
    return None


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


def transcribe(bvid, cid, work, duration_sec=0):
    """下载音频（DASH 优先，旧版 durl 回退）→ wav → whisper；返回 (segments, meta, warnings)。"""
    if not pathlib.Path(WHISPER_MODEL).exists():
        fail('BILI_TRANSCRIBE_FAILED', f'whisper 模型文件不存在: {WHISPER_MODEL}（GUARD_WHISPER_MODEL 可覆写）', 500, False)
    play = curl_json(f'https://api.bilibili.com/x/player/playurl?bvid={bvid}&cid={cid}&fnval=16')
    playdata = (play or {}).get('data') or {}
    warnings = []
    urls = []
    dash = playdata.get('dash') or {}
    audios = dash.get('audio') or []
    if audios:
        audio = max(audios, key=lambda a: a.get('bandwidth') or a.get('id') or 0)
        url = audio.get('baseUrl') or audio.get('base_url')
        if url:
            urls.append(url)
    else:
        # 旧版 durl（mp4 直链，可能多段顺序拼接），fnval=16 未给 DASH 时回退；
        # 是否试看片段由下方 coverage 硬校验判定，这里不做推测
        for seg in playdata.get('durl') or []:
            u = seg.get('url') or (seg.get('backup_url') or [None])[0]
            if u:
                urls.append(u)
    if not urls:
        fail('BILI_UPSTREAM', '没有可下载的音频流（试看/区域限制或接口风控）')
    m4s = work / 'audio.m4s'
    if len(urls) == 1:
        _, rc = curl_text(urls[0], 120, out=str(m4s))
        if rc or not m4s.exists() or m4s.stat().st_size < 10240:
            fail('BILI_UPSTREAM', f'音频流下载失败（curl rc={rc}）')
    else:
        parts = []
        for i, u in enumerate(urls):
            part = work / f'part{i}.m4s'
            _, rc = curl_text(u, 120, out=str(part))
            if rc or not part.exists() or part.stat().st_size < 1024:
                fail('BILI_UPSTREAM', f'音频分段下载失败（第{i+1}段，curl rc={rc}）')
            parts.append(part)
        with open(m4s, 'wb') as w:
            for part in parts:
                w.write(part.read_bytes())
        for part in parts:
            part.unlink(missing_ok=True)

    wav = work / 'audio.wav'
    # cwd 一律用临时工作目录：守护进程树里的 ffmpeg/whisper-cli 没有 ~/Documents 的 TCC 授权，
    # 工作目录落在 Documents 下时它们会在 getcwd 等系统调用上被隐私层无限挂起（直跑终端有授权看不到）。
    conv = subprocess.run([FFMPEG_BIN, '-y', '-loglevel', 'error', '-i', str(m4s),
                           '-ac', '1', '-ar', '16000',
                           '-filter:a', f'atempo={ASR_SPEED}', str(wav)],
                          capture_output=True, cwd=str(work))
    if conv.returncode or not wav.exists() or wav.stat().st_size < 10240:
        tail = (conv.stderr or b'').decode('utf-8', 'replace')[-200:]
        fail('BILI_TRANSCRIBE_FAILED', f'音频转码失败: {tail}', 500, False)

    prefix = work / 'asr'
    try:
        asr = subprocess.run([WHISPER_BIN, '-m', WHISPER_MODEL, '-l', 'zh', '-np',
                              '-osrt', '-of', str(prefix), str(wav)],
                             capture_output=True, timeout=780, cwd=str(work))
    except subprocess.TimeoutExpired:
        fail('UPSTREAM_TIMEOUT', '语音转写超时（whisper 780s 上限）', 504, True)
    srt = pathlib.Path(str(prefix) + '.srt')
    if asr.returncode or not srt.exists():
        tail = (asr.stderr or b'').decode('utf-8', 'replace')[-200:]
        fail('BILI_TRANSCRIBE_FAILED', f'语音转写失败: {tail or "无输出文件"}', 500, False)
    segments = parse_srt(srt.read_text(encoding='utf-8', errors='replace'))
    if not segments:
        fail('BILI_TRANSCRIBE_FAILED', '转写完成但没有识别出语音内容', 500, False)
    if ASR_SPEED != 1.0:
        # srt 时间轴是加速后的（时长=原时长/倍速），真实时间 = 加速时间 × 倍速
        for seg in segments:
            seg['from'] = round((seg['from'] or 0) * ASR_SPEED, 3)
            seg['to'] = round((seg['to'] or 0) * ASR_SPEED, 3)
    meta = {'engine': 'whisper.cpp', 'model': pathlib.Path(WHISPER_MODEL).name,
            'language': 'zh', 'speed': ASR_SPEED}
    # 试看片段硬校验：转写覆盖时长不足视频 90% 时在 warnings 标记，coverage 记录实际比例
    if duration_sec and segments:
        covered = (segments[-1]['to'] or 0) / duration_sec
        meta['coverage'] = round(covered, 2)
        if covered < 0.9:
            hint = '' if BILI_COOKIE else '；配置 GUARD_BILI_COOKIE（登录态）后重试'
            warnings.insert(0, f'bili-audio-partial: 音频疑似试看片段，仅覆盖视频约 {round(covered * 100)}%'
                               f'（{round(segments[-1]["to"])}s/{duration_sec}s），transcript 不完整{hint}')
    return segments, meta, warnings


def main():
    argv = sys.argv[1:]
    target = argv[0] if argv else ''
    bvid = resolve_bvid(target)
    if not bvid:
        fail('INVALID_TARGET', '无法解析 BV 号：支持 BV 号、视频页 URL 或 b23.tv 短链', 400, False)

    view = curl_json(f'https://api.bilibili.com/x/web-interface/view?bvid={bvid}')
    if not isinstance(view, dict) or view.get('code') != 0 or not isinstance(view.get('data'), dict):
        api_msg = (view or {}).get('message') if isinstance(view, dict) else None
        fail('BILI_VIDEO_NOT_FOUND', f'视频信息获取失败: {api_msg or "接口无数据"}（可能已删除/仅自见/风控）',
             404, False)
    d = view['data']
    pages = d.get('pages') or []
    cid = (pages[0] or {}).get('cid') if pages else None

    segments, source_meta, warnings = None, None, []
    player = curl_json(f'https://api.bilibili.com/x/player/v2?bvid={bvid}&cid={cid}') if cid else None
    subtitles = (((player or {}).get('data') or {}).get('subtitle') or {}).get('subtitles') or []
    for sub in subtitles:
        sub_url = sub.get('subtitle_url') or ''
        if sub_url.startswith('//'):
            sub_url = 'https:' + sub_url
        body = (curl_json(sub_url) or {}).get('body') if sub_url else None
        if body:
            segments = [{'from': it.get('from'), 'to': it.get('to'),
                         'text': collapse_cjk_spaces(it.get('content', ''))}
                        for it in body if isinstance(it, dict) and it.get('content')]
            source_meta = {'engine': 'cc', 'model': sub.get('lan_doc') or sub.get('lan') or ''}
            break

    work = pathlib.Path(tempfile.mkdtemp(prefix='bili-', dir=TMP_DIR))
    try:
        if segments is None:
            if not cid:
                fail('BILI_UPSTREAM', '视频缺少 cid，无法下载音频')
            segments, source_meta, warnings = transcribe(bvid, cid, work, d.get('duration') or 0)
    finally:
        shutil.rmtree(work, ignore_errors=True)

    transcript = join_transcript(segments)
    truncated = len(segments) > SEGMENT_CAP or len(transcript) > TRANSCRIPT_MAX
    stat = d.get('stat') or {}
    payload = {
        'ok': True,
        'video': {
            'bvid': d.get('bvid'), 'aid': d.get('aid'), 'title': d.get('title'),
            'owner': (d.get('owner') or {}).get('name'), 'ownerMid': (d.get('owner') or {}).get('mid'),
            'durationSec': d.get('duration'), 'pubdate': d.get('pubdate'),
            'tname': d.get('tname'), 'desc': (d.get('desc') or '')[:DESC_MAX],
            'pages': len(pages), 'cid': cid,
            'stat': {k: stat.get(k) for k in STAT_KEYS},
            'url': f"https://www.bilibili.com/video/{d.get('bvid') or bvid}",
        },
        'transcriptSource': source_meta,
        'segmentCount': len(segments),
        'truncated': truncated,
        'warnings': warnings,
        'transcript': transcript[:TRANSCRIPT_MAX],
        'segments': segments[:SEGMENT_CAP],
    }
    print(json.dumps(payload, ensure_ascii=False))


if __name__ == '__main__':
    main()

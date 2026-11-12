"""整篇朗读合成（AI 侧接口）：一次调用产出一条整轨，句间音高/响度对齐，听感像同一个人一口气念完。

为什么另起一条链路（而不是复用 App 的逐句 TTS 页）：
- 逐句合成每次都从零起步，说话人基频会随机漂——实测 22 句的句间音高中值极差 5.5 个半音，
  听感是"每句换个人"，不是"一个人念稿"。用户 2026-11-12 的验收口径就是"像一个人在念"。
- 修法有两件事：**少切分**（chunkChars 大一点，接缝从几十个降到十几个）+ **合成后按测量值
  把每块基频拉回同一条线**（rubberband 保留共振峰，±2 半音内不改变音色）。
- 起伏不需要大：句内 2~3 半音的语调轮廓保留原样，只动块与块之间的中值差。

接口形态（工具面 /v1/*，AI 走 MCP guard_tts_*）：
- POST /v1/tts/synthesize 起任务（后台跑，立刻回 jobId；81 条约十几到二十几分钟）
- GET  /v1/tts/job        查进度与结果
- POST /v1/tts/analyze    量一段音频的语气波动（基频起伏/句间漂移/响度/静音比），产出质量验收用

真相源：任务清单落 state/tts/jobs.json（守护重启后仍能查到结果），音频产物落
out 指定的绝对路径（默认覆盖定时任务在播的 ~/AI/output/时政早听.mp3）。
"""
import json
import math
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import threading
import time
import wave

import numpy as np

from . import config, util, voice_tts

RUBBERBAND_BIN = os.environ.get('GUARD_RUBBERBAND_BIN', '/opt/homebrew/bin/rubberband')
FFMPEG_BIN = os.environ.get('GUARD_FFMPEG_BIN', '/usr/local/bin/ffmpeg')
SAMPLE_RATE = 24000            # Qwen3-TTS 输出 24k 单声道
JOIN_SILENCE_MS = 320          # 块间接缝的静音，够一个自然停顿，不拖沓
CHUNK_CHARS_DEFAULT = 500      # 每块目标字数：越大接缝越少，太大则单块容易截断/走调
CHUNK_CHARS_MIN, CHUNK_CHARS_MAX = 80, 600
PITCH_LIMIT = 2.5              # 单块最大音高修正量（半音）：再大就改音色了，宁可不修
PITCH_TOLERANCE = 0.8          # 与目标基频差小于此值不动（避免无谓处理）
JOB_DIR_NAME = 'tts'

_LOCK = threading.Lock()       # 与 voice_tts 共用同一台机器的合成串行语义
_RUN = {'job': None, 'thread': None, 'cancel': False}

_SENT_SPLIT = re.compile(r'(?<=[。！？!?；])')
_NOISE_LINE = re.compile(r'(领取更多文职资料|学员专用|请勿外传|第\s*\d+\s*页|身正为红|学高为师)')
_SUBTITLE_LINE = re.compile(r'^\s*\d{4}\s*文职|^\s*\d{4}\s*年.*招录考试')


# ---------------------------------------------------------------- 文本准备
def clean_text(text):
    """去掉 PDF 抓下来的水印/页码/重复行，合并换行；不改编内容本身。"""
    out = []
    for line in str(text).splitlines():
        line = line.strip()
        if not line or _NOISE_LINE.search(line) or _SUBTITLE_LINE.match(line):
            continue
        line = re.sub(r'\s+', ' ', line)
        # 上一行没到句末就被 PDF 折断：接回同一句，不插空格
        if out and not re.search(r'[。！？!?；：:”"]$', out[-1]):
            out[-1] += line
        else:
            out.append(line)
    return '\n'.join(out)


def split_units(text):
    units = []
    for line in clean_text(text).splitlines():
        for part in _SENT_SPLIT.split(line):
            part = part.strip()
            if part:
                units.append(part)
    return units


def chunk_units(units, target):
    """把句子拼成目标字数的块：块内尽量成句，块间不切断句子。"""
    chunks, buf = [], ''
    for u in units:
        if buf and len(buf) + len(u) > target:
            chunks.append(buf)
            buf = u
        else:
            buf = buf + u if buf else u
    if buf:
        chunks.append(buf)
    return chunks


# ---------------------------------------------------------------- 声学测量
def _decode(path, sr=SAMPLE_RATE):
    tmp = tempfile.NamedTemporaryFile(suffix='.wav', delete=False).name
    subprocess.run([_ffmpeg(), '-v', 'quiet', '-y', '-i', str(path), '-ac', '1',
                    '-ar', str(sr), tmp], check=True)
    try:
        with wave.open(tmp, 'rb') as w:
            n, ch, sw = w.getnframes(), w.getnchannels(), w.getsampwidth()
            raw = w.readframes(n)
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass
    if sw != 2:
        raise ValueError(f'只支持 16bit PCM，当前 {sw * 8}bit')
    data = np.frombuffer(raw, dtype='<i2').astype('float32') / 32768.0
    if ch > 1:
        data = data.reshape(-1, ch).mean(axis=1)
    return data, sr


def _ffmpeg():
    for cand in (FFMPEG_BIN, '/opt/homebrew/bin/ffmpeg'):
        if pathlib.Path(cand).is_file():
            return cand
    found = shutil.which('ffmpeg')
    if not found:
        raise RuntimeError('找不到 ffmpeg，无法转码')
    return found


def _f0_track(y, sr, frame_ms=40, hop_ms=10, fmin=60.0, fmax=400.0):
    frame, hop = int(sr * frame_ms / 1000), int(sr * hop_ms / 1000)
    if len(y) < frame:
        return np.zeros(0), np.zeros(0)
    n = (len(y) - frame) // hop + 1
    lag_min, lag_max = int(sr / fmax), int(sr / fmin)
    win = np.hanning(frame).astype('float32')
    f0, rms = np.zeros(n), np.zeros(n)
    for i in range(n):
        x = y[i * hop:i * hop + frame] * win
        rms[i] = float(np.sqrt(np.mean(x ** 2)))
        if rms[i] < 1e-4:
            continue
        x = x - x.mean()
        ac = np.correlate(x, x, 'full')[frame - 1:]
        ac = ac / (ac[0] + 1e-12)
        seg = ac[lag_min:lag_max]
        if seg.size == 0:
            continue
        k = int(np.argmax(seg))
        if seg[k] > 0.3:
            f0[i] = sr / (lag_min + k)
    return _fix_octave(f0), rms


def _fix_octave(f0):
    """倍频纠错：与本段中值差接近整数个八度的帧拉回来，拉不回来的丢弃不参与统计。"""
    out = f0.copy()
    idx = np.where(out > 0)[0]
    if idx.size < 5:
        return out
    for _ in range(2):
        med = float(np.median(out[idx]))
        for i in idx:
            st = 12 * np.log2(out[i] / med)
            if abs(st) < 6:
                continue
            for shift in (12, 19, 24, -12, -19, -24):
                cand = out[i] * 2 ** (-shift / 12)
                if abs(12 * np.log2(cand / med)) < 3.5:
                    out[i] = cand
                    break
            else:
                out[i] = 0
        idx = np.where(out > 0)[0]
        if idx.size < 5:
            break
    return out


def _segments(rms, sr, hop_ms=10, gap_s=0.25):
    thr = max(float(np.percentile(rms, 20)) * 1.8, 1e-3)
    voiced = rms > thr
    segs, start, gap = [], None, 0
    for i, v in enumerate(voiced):
        if v:
            if start is None:
                start = i
            gap = 0
        elif start is not None:
            gap += 1
            if gap * hop_ms / 1000 > gap_s:
                segs.append((start, i - gap))
                start = None
    if start is not None:
        segs.append((start, len(voiced) - 1))
    return segs, thr


def measure(path):
    """量一段音频的语气波动：句内起伏、句间漂移、响度与静音比。

    判读口径（2026-11-12 实测）：
    - 句内起伏 2~3 半音 = 正常语调轮廓；≤1.5 = 播报机（Edge 那种平的）
    - 说话人一致性看 **分钟级窗口极差**（between_window_range_semitone）：<1.5 听着是同一个人；
      旧逐句链路 5.5、修复后整轨 1.15
    - 句级极差（between_segment_range_semitone）天然有 6~8 半音，是句尾下压/句首上扬，不是换人
      ——别拿它当验收指标
    """
    y, sr = _decode(path)
    f0, rms = _f0_track(y, sr)
    segs, thr = _segments(rms, sr)
    voiced = f0[f0 > 0]
    if voiced.size < 10:
        return {'file': str(path), 'duration_s': round(len(y) / sr, 1),
                'error': '读不到清晰基频（可能不是人声或静音过多）'}
    med = float(np.median(voiced))
    st_all = 12 * np.log2(voiced / med)
    seg_medians = []
    within = []
    for a, b in segs:
        f = f0[a:b + 1]
        f = f[f > 0]
        if f.size < 5 or (b - a) * 160 / sr < 0.4:
            continue
        seg_medians.append(float(np.median(f)))
        within.append(float(np.std(12 * np.log2(f / np.median(f)))))
    seg_st = np.array([12 * np.log2(m / med) for m in seg_medians]) if seg_medians else np.array([])
    # 粗口径：按 30 秒窗口取中值。句级极差天然大（句尾下压、句首上扬），
    # 判"是不是同一个人"要看分钟级——2026-11-12 实测整轨 23 分钟窗口极差 1.15 半音。
    hop_s = 0.01
    span = max(int(30 / hop_s), 1)
    win_medians = []
    for i in range(0, len(f0), span):
        w = f0[i:i + span]
        w = w[w > 0]
        if w.size > 50:
            win_medians.append(float(np.median(w)))
    win_st = np.array([12 * np.log2(m / med) for m in win_medians]) if len(win_medians) > 1 else np.array([])
    db = 20 * np.log10(np.maximum(rms[rms > thr], 1e-9))
    p5, p95 = np.percentile(voiced, 5), np.percentile(voiced, 95)
    return {
        'file': str(path),
        'duration_s': round(len(y) / sr, 1),
        'segments': len(seg_medians),
        'f0_median_hz': round(med, 1),
        'f0_std_semitone': round(float(np.std(st_all)), 2),
        'f0_range_p5_p95_semitone': round(float(12 * np.log2(p95 / p5)), 2),
        'within_segment_std_semitone': round(float(np.mean(within)), 2) if within else None,
        'between_segment_std_semitone': round(float(np.std(seg_st)), 2) if seg_st.size > 1 else None,
        'between_segment_range_semitone': round(float(np.max(seg_st) - np.min(seg_st)), 2) if seg_st.size > 1 else None,
        'between_window_range_semitone': round(float(np.max(win_st) - np.min(win_st)), 2) if win_st.size else None,
        'loudness_std_db': round(float(np.std(db)), 2),
        'silence_pct': round(float(np.mean(rms < thr) * 100), 1),
    }


# ---------------------------------------------------------------- 合成
def _synth_chunk(text, params, workdir, index):
    args = [voice_tts.CLI_BIN, '--model', voice_tts.MODEL, '--text', text,
            '--voice', params['voice'], '--instruct', params['instruct'],
            '--speed', str(params['speed']), '--lang_code', params['lang_code'],
            '--output_path', str(workdir), '--file_prefix', f'c{index:03d}',
            '--audio_format', 'wav']
    proc = subprocess.run(args, cwd=str(workdir), capture_output=True,
                          timeout=max(voice_tts.TIMEOUT_S, 300), input=b'')
    wavs = sorted(pathlib.Path(workdir).glob(f'c{index:03d}_*.wav'))
    if proc.returncode != 0 or not wavs:
        tail = (proc.stderr or b'').decode('utf-8', errors='replace')[-300:]
        raise RuntimeError(f'第 {index} 块合成失败（exit={proc.returncode}）：{tail or "无输出文件"}')
    return wavs[0]


def _trim_silence(path, thresh_db=-45.0, pad_ms=60):
    """裁掉首尾静音（合成自带半秒静音头尾，块间接缝会变闷）。"""
    y, sr = _decode(path)
    if y.size == 0:
        return
    env = np.abs(y)
    thr = 10 ** (thresh_db / 20)
    idx = np.where(env > thr)[0]
    if idx.size < 10:
        return
    pad = int(sr * pad_ms / 1000)
    a, b = max(int(idx[0]) - pad, 0), min(int(idx[-1]) + pad, y.size)
    _write_wav(path, y[a:b], sr)


def _write_wav(path, y, sr):
    data = np.clip(y, -1.0, 1.0)
    with wave.open(str(path), 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((data * 32767).astype('<i2').tobytes())


def _pitch_shift(src, dst, semitones):
    """rubberband 保留共振峰做音高微调，避免"换音色"。"""
    if not pathlib.Path(RUBBERBAND_BIN).is_file():
        shutil.copyfile(str(src), str(dst))
        return False
    proc = subprocess.run([RUBBERBAND_BIN, '-q', '--formant', '-p', f'{semitones:.3f}',
                           str(src), str(dst)], capture_output=True)
    if proc.returncode != 0:
        shutil.copyfile(str(src), str(dst))
        return False
    return True


def _normalize_gain(path, target_db):
    y, sr = _decode(path)
    if y.size == 0:
        return
    rms = float(np.sqrt(np.mean(y ** 2))) or 1e-9
    target = 10 ** (target_db / 20)
    _write_wav(path, y * (target / rms), sr)


def summarize(path):
    """给回包用的短摘要：不把整张测量表塞进结果。"""
    m = measure(path)
    if m.get('error'):
        return m
    return {k: m[k] for k in ('duration_s', 'segments', 'f0_median_hz',
                              'within_segment_std_semitone', 'between_segment_range_semitone',
                              'between_window_range_semitone', 'loudness_std_db')}


# ---------------------------------------------------------------- 任务
def _job_dir():
    d = config.STATE_DIR / JOB_DIR_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def _job_path():
    return _job_dir() / 'jobs.json'


def _load_jobs():
    doc = util.read_json_file(_job_path())
    return doc if isinstance(doc, dict) else {'jobs': []}


def _save_jobs(doc):
    util.write_json_file(_job_path(), doc)


def _update_job(job_id, **fields):
    doc = _load_jobs()
    for job in doc.get('jobs', []):
        if job.get('id') == job_id:
            job.update(fields)
            job['updatedAt'] = int(time.time() * 1000)
            break
    _save_jobs(doc)


def _tail_log(path, limit=6):
    try:
        lines = pathlib.Path(path).read_text(encoding='utf-8', errors='replace').splitlines()
    except OSError:
        return []
    return [ln for ln in lines[-40:] if ln.strip()][-limit:]


def validate(body):
    if not isinstance(body, dict):
        raise ValueError('请求体要是一段 JSON')
    text = body.get('text')
    source = body.get('path')
    if not isinstance(text, str) or not text.strip():
        if not isinstance(source, str) or not source.strip():
            raise ValueError('text（朗读稿正文）或 path（朗读稿文件路径）必须给一个')
        p = pathlib.Path(source).expanduser()
        if not p.is_file():
            raise ValueError(f'文件不存在：{p}')
        text = p.read_text(encoding='utf-8', errors='replace')
    text = text.strip()
    if len(text) > 200000:
        raise ValueError('朗读稿过长（>20 万字），先精简再合成')
    voice = body.get('voice', voice_tts.DEFAULT_VOICE)
    if voice not in voice_tts.VOICES:
        raise ValueError('voice 必须是：' + '、'.join(voice_tts.VOICES))
    instruct = body.get('instruct', '平稳叙述，句尾收音干脆，不拖长音')
    if not isinstance(instruct, str) or not instruct.strip():
        raise ValueError('instruct 不能为空')
    if len(instruct) > voice_tts.INSTRUCT_MAX:
        raise ValueError(f'instruct 最长 {voice_tts.INSTRUCT_MAX} 字符')
    try:
        speed = float(body.get('speed', 1.0))
    except (TypeError, ValueError):
        raise ValueError('speed 必须是 0.5-2.0 的数字')
    if not 0.5 <= speed <= 2.0:
        raise ValueError('speed 超出范围 0.5-2.0')
    lang = body.get('lang_code', 'zh')
    if lang not in voice_tts.LANGS:
        raise ValueError('lang_code 必须是 zh 或 en')
    try:
        chunk_chars = int(body.get('chunkChars', CHUNK_CHARS_DEFAULT))
    except (TypeError, ValueError):
        raise ValueError('chunkChars 必须是整数')
    chunk_chars = max(CHUNK_CHARS_MIN, min(CHUNK_CHARS_MAX, chunk_chars))
    out = body.get('out') or str(config.MORNING_AUDIO_FILE)
    out = str(pathlib.Path(out).expanduser())
    if not out.lower().endswith(('.mp3', '.wav')):
        raise ValueError('out 只能是 .mp3 或 .wav')
    return {'text': text, 'voice': voice, 'instruct': instruct.strip(), 'speed': speed,
            'lang_code': lang, 'chunkChars': chunk_chars, 'out': out,
            'alignPitch': bool(body.get('alignPitch', True))}


def _run_job(job_id, params):
    workdir = pathlib.Path(tempfile.mkdtemp(prefix='tts-job-', dir=str(_job_dir())))
    log_path = workdir / 'job.log'
    t0 = time.time()
    try:
        units = split_units(params['text'])
        if not units:
            raise ValueError('朗读稿拆不出句子')
        chunks = chunk_units(units, params['chunkChars'])
        _update_job(job_id, state='running', total=len(chunks), done=0,
                    startedAt=int(t0 * 1000), log=str(log_path))
        parts, metas = [], []
        with log_path.open('a', encoding='utf-8') as log:
            log.write(f'共 {len(units)} 句 / {len(chunks)} 块，音色 {params["voice"]}\n')
            log.flush()
            for i, chunk in enumerate(chunks, 1):
                if _RUN.get('cancel'):
                    raise RuntimeError('任务被取消')
                _update_job(job_id, current=i, message=f'合成第 {i}/{len(chunks)} 块')
                log.write(f'[{i}/{len(chunks)}] {len(chunk)} 字 {chunk[:24]}…\n')
                log.flush()
                with _LOCK:
                    wav = _synth_chunk(chunk, params, workdir, i)
                _trim_silence(wav)
                m = measure(wav)
                if m.get('error'):
                    raise RuntimeError(f'第 {i} 块音频读不出基频')
                parts.append(wav)
                metas.append({'index': i, 'chars': len(chunk), 'seconds': m['duration_s'],
                              'f0': m['f0_median_hz']})
                _update_job(job_id, done=i, message=f'已完成 {i}/{len(chunks)} 块')

            shifts = []
            if params['alignPitch'] and len(parts) > 1:
                target = float(np.median([m['f0'] for m in metas]))
                for p, m in zip(parts, metas):
                    st = 12 * math.log2(m['f0'] / target)
                    applied = 0.0
                    if abs(st) > PITCH_TOLERANCE:
                        applied = max(-PITCH_LIMIT, min(PITCH_LIMIT, -st))
                        shifted = p.with_name(p.stem + '-shift.wav')
                        if _pitch_shift(p, shifted, applied):
                            p.unlink()
                            shifted.rename(p)
                    shifts.append(round(applied, 2))
                _update_job(job_id, message='音高已对齐', pitchShifts=shifts)

            _update_job(job_id, message='统一响度并拼接')
            gains = []
            src_rms = []
            for p in parts:
                y, _ = _decode(p)
                src_rms.append(float(np.sqrt(np.mean(y ** 2))) or 1e-9)
            target_rms = float(np.median(src_rms))
            for p, rms in zip(parts, src_rms):
                _normalize_gain(p, 20 * np.log10(target_rms))
                gains.append(round(20 * np.log10(rms / target_rms), 2))

            with _LOCK:
                out = _concat(parts, params['out'])
            result = {'out': str(out), 'seconds': _wav_seconds(out),
                      'bytes': pathlib.Path(out).stat().st_size,
                      'blocks': len(parts), 'chars': sum(len(c) for c in chunks),
                      'pitchShifts': shifts, 'gainsDb': gains,
                      'elapsed_s': round(time.time() - t0, 1),
                      'quality': summarize(out)}
            log.write(json.dumps(result, ensure_ascii=False) + '\n')
            log.flush()
        _update_job(job_id, state='done', done=len(chunks), message='完成',
                    result=result, finishedAt=int(time.time() * 1000))
    except Exception as exc:  # noqa: BLE001 — 任务失败要如实落状态，不能让线程静默死掉
        _update_job(job_id, state='failed', message=str(exc)[:400],
                    finishedAt=int(time.time() * 1000), log=str(log_path))
    finally:
        _RUN['job'] = None


def _wav_seconds(path):
    """时长：wav 读头；mp3 等压缩格式用 ffprobe（-v quiet 会把进度行一起吞掉，别拿它算时长）。"""
    try:
        with wave.open(str(path), 'rb') as w:
            return round(w.getnframes() / float(w.getframerate()), 1)
    except Exception:
        pass
    probe = str(pathlib.Path(_ffmpeg()).with_name('ffprobe'))
    if not pathlib.Path(probe).is_file():
        probe = shutil.which('ffprobe')
    if probe:
        try:
            out = subprocess.run([probe, '-v', 'error', '-show_entries', 'format=duration',
                                  '-of', 'default=nw=1:nk=1', str(path)],
                                 capture_output=True)
            val = (out.stdout or b'').decode('utf-8', errors='replace').strip()
            if val:
                return round(float(val), 1)
        except (OSError, ValueError):
            pass
    return None


def _concat(parts, out_path):
    """拼接成一条整轨：先合成 wav，再按扩展名转码（.mp3 走 libmp3lame，.wav 直接落）。"""
    out_path = pathlib.Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    y0, sr = _decode(parts[0])
    gap = np.zeros(int(sr * JOIN_SILENCE_MS / 1000), dtype='float32')
    buf = [y0]
    for p in parts[1:]:
        y, _ = _decode(p)
        buf.extend([gap, y])
    merged = np.concatenate(buf)
    wav_tmp = out_path.with_name(out_path.stem + '-merged.wav')
    _write_wav(wav_tmp, merged, sr)
    if out_path.suffix.lower() == '.mp3':
        proc = subprocess.run([_ffmpeg(), '-v', 'quiet', '-y', '-i', str(wav_tmp),
                               '-codec:a', 'libmp3lame', '-b:a', '128k', str(out_path)],
                              capture_output=True)
        if proc.returncode != 0:
            raise RuntimeError('mp3 转码失败：' + (proc.stderr or b'').decode('utf-8', 'replace')[-300:])
        wav_tmp.unlink()
    else:
        wav_tmp.rename(out_path)
    return out_path


def start(body):
    params = validate(body)
    doc = _load_jobs()
    running = [j for j in doc.get('jobs', []) if j.get('state') in ('queued', 'running')]
    if running:
        raise RuntimeError(f'已有任务在跑：{running[0]["id"]}（先查 GET /v1/tts/job）')
    job_id = 'tts-' + time.strftime('%Y%m%d-%H%M%S')
    doc.setdefault('jobs', []).append({
        'id': job_id, 'state': 'queued', 'createdAt': int(time.time() * 1000),
        'voice': params['voice'], 'out': params['out'], 'chunkChars': params['chunkChars'],
        'total': 0, 'done': 0, 'message': '排队中'})
    doc['jobs'] = doc['jobs'][-20:]
    _save_jobs(doc)
    _RUN['cancel'] = False
    th = threading.Thread(target=_run_job, args=(job_id, params), daemon=True,
                          name='tts-job')
    _RUN['job'] = job_id
    _RUN['thread'] = th
    th.start()
    return {'jobId': job_id, 'out': params['out'], 'state': 'queued',
            'message': '已开始合成，查 GET /v1/tts/job 看进度'}


def job_status(job_id=None):
    doc = _load_jobs()
    jobs = doc.get('jobs', [])
    if not job_id:
        return {'jobs': [{k: j.get(k) for k in ('id', 'state', 'done', 'total', 'message',
                                                'out', 'createdAt', 'updatedAt')} for j in jobs[-5:]]}
    for j in jobs:
        if j.get('id') == job_id:
            return j
    raise ValueError(f'没有这个任务：{job_id}')


def cancel():
    _RUN['cancel'] = True
    return {'cancelling': True, 'message': '下一块合成结束后停下（已合成块保留）'}

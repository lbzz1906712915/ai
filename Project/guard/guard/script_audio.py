"""逐句朗读音频（TTS）：文案按句拆开、逐句独立合成，App 播放时按句连续播。

为什么不用"预拼整轨 + 时间轴高亮"：拼接要按句累计偏移，任何一句重生成、插入或删除
都得整体重算时间轴，偏移一漂就出现音画不同步（实测 37 句能漂近 2 秒），而且旧流缓存
让重生成的音色听不出来。现在每句一个独立文件、各存自己的时长，播放靠句序推进，
高亮=当前正在播的那句，不存在偏移；插入/删除只动清单，不改任何音频。

真相源 = STATE_DIR/script-audio/script.json（文案、每句参数与产物索引）；
用户可见的落盘在 ~/AI/output/TTS/（可用 GUARD_TTS_DIR 覆盖；不放 .tmp——
凌晨兜底清理会把隔夜未动的逐句音频整个删掉，2026-11-08 实测翻车）：
- 文案/文案.txt：一句一行，任何文案改动（导入/插入/删除/改句）实时同步写；
- 音频/sNNN.wav：每句的产物（合成走 voice_tts，产物从 tts 临时目录挪进来，共用同一把合成锁，
  落盘前裁掉首尾静音——合成输出自带约半秒的静音头尾，不裁就会句与句之间出现割裂的空档）；
- 整轨只在点「导出」时用 merge_to() 现场拼一份；2026-11-08 起导出即发布：直接覆盖定时任务
  在播的 ~/AI/output/时政早听.mp3（固定文件名，调完发音导出后第二天到点就播新版）。
"""
import array
import hashlib
import os
import pathlib
import re
import shutil
import subprocess
import threading
import time
import wave

from . import config, util, voice_tts

# 每句末尾的切分点：只认句末标点（；不切——切开会得到无头无尾的半句）；空行只作段落分隔不产句。
_SENT_SPLIT = re.compile(r'(?<=[。！？!?])')
# 回传文件名白名单：只认本目录里的 sNNN.wav / combined.wav / combined.mp3，杜绝路径穿越
FILE_NAME_RE = re.compile(r'^(?:s\d{3}|combined)\.(?:wav|mp3)$')

DEFAULT_TITLE = '时政纪念日早间记忆'
# TTS 默认：川腔男声（用户 2026-10-28 指定），短句逐句合成后语气指令收紧，防拖音
DEFAULT_INSTRUCT = '干脆利落，短句播报，句尾收音要短，不拖长音'
# 总体基调：对每一句都生效，合成时拼在每句语气指令前面，专门压句与句之间的语气差。
# 基调只有用户自己输入并保存的那一句（存状态里），不再提供预设候选列表。
DEFAULT_TONE = '平稳叙述，语速音量前后一致，像一镜到底连续播报，句尾收音干脆，不留长停顿'
TONE_MAX = 200
STATUS_MISSING = 'missing'
STATUS_READY = 'ready'
STATUS_FAILED = 'failed'

_LOCK = threading.Lock()          # 本模块级：同一时刻只跑一个句子合成/整轨重建
_JOB = {'running': False, 'current': None, 'done': 0, 'total': 0, 'stop': False}
_JOB_LOCK = threading.Lock()      # 批量生成线程的启停


def tts_dir():
    """TTS 用户可见产物目录（文案 + 逐句音频）：~/AI/output/TTS/；可用 GUARD_TTS_DIR 覆盖。

    2026-11-08 起住在 output 下：逐句音频是要长期留的成品（状态文件一直引用它们），
    之前放 ~/AI/.tmp/TTS/ 被凌晨兜底清理当隔夜文件整个删掉过（2026-11-08 实测 24 句全灭）。
    """
    env = os.environ.get('GUARD_TTS_DIR')
    if env:
        return pathlib.Path(env)
    return pathlib.Path.home() / 'AI' / 'output' / 'TTS'


def text_dir():
    return tts_dir() / '文案'


def audio_dir():
    """每句音频产物目录（sNNN.wav 都在这，导出时才合并）。"""
    return tts_dir() / '音频'


def _state_path():
    return config.STATE_DIR / 'script-audio' / 'script.json'


_MIGRATED = False
# 旧版默认基调措辞：状态文件里存的还是这句时，换成新的连贯措辞
_OLD_DEFAULT_TONE = '平稳叙述，句句音量语速一致，不忽高忽低，句尾干脆'


def _migrate():
    """一次性迁移：旧目录的 sNNN.wav 挪进新音频目录、旧整轨删掉；首轮把存量句子裁掉
    首尾静音并同步时长，状态里还是旧默认基调的换成新措辞。完成标记落音频目录，幂等。"""
    global _MIGRATED
    if _MIGRATED:
        return
    _MIGRATED = True
    old = config.STATE_DIR / 'script-audio'
    new = audio_dir()
    new.mkdir(parents=True, exist_ok=True)
    if old.is_dir():
        for p in old.glob('s*.wav'):
            dest = new / p.name
            if not dest.is_file():
                shutil.move(str(p), str(dest))
        for name in ('combined.wav', 'combined.mp3'):
            p = old / name
            if p.is_file():
                p.unlink()
    marker = new / '.migrated'
    if marker.is_file():
        return
    doc = util.read_json_file(_state_path())
    if isinstance(doc, dict) and isinstance(doc.get('sentences'), list):
        changed = False
        if str(doc.get('tone') or '').strip() == _OLD_DEFAULT_TONE:
            doc['tone'] = DEFAULT_TONE
            changed = True
        for s in doc['sentences']:
            if not s.get('audio'):
                continue
            p = new / s['audio']
            if not p.is_file():
                continue
            before = _wav_seconds(p)
            _trim_silence(p)
            after = _wav_seconds(p)
            if abs(after - before) > 0.05:
                s['seconds'] = after
                changed = True
        if changed:
            doc['updated_at'] = int(time.time() * 1000)
            _save(doc)
    marker.write_text('ok', encoding='utf-8')


def _load():
    _migrate()
    data = util.read_json_file(_state_path())
    if not isinstance(data, dict) or not isinstance(data.get('sentences'), list):
        return None
    return data


def _save(doc):
    audio_dir().mkdir(parents=True, exist_ok=True)
    util.write_json_file(_state_path(), doc)
    _sync_text_file(doc)


def _sync_text_file(doc):
    """文案实时同步：一句一行写 ~/AI/output/TTS/文案/文案.txt，App 改哪句这里就跟着变哪句。"""
    d = text_dir()
    d.mkdir(parents=True, exist_ok=True)
    lines = [str(s.get('text') or '') for s in doc.get('sentences', []) if s.get('text')]
    (d / '文案.txt').write_text('\n'.join(lines) + ('\n' if lines else ''), encoding='utf-8')


def split_text(text):
    """朗读文案 → 句子清单：按行再按句读切；空行、纯空白段丢弃。"""
    units = []
    for raw in str(text or '').splitlines():
        line = raw.strip()
        if not line:
            continue
        for part in _SENT_SPLIT.split(line):
            part = part.strip()
            if part:
                units.append(part)
    return units


def _defaults(doc=None):
    base = {'voice': 'eric', 'instruct': DEFAULT_INSTRUCT, 'speed': voice_tts.DEFAULT_SPEED,
            'lang_code': voice_tts.DEFAULT_LANG}
    if doc and isinstance(doc.get('defaults'), dict):
        for k in base:
            v = doc['defaults'].get(k)
            if v is not None:
                base[k] = v
    return base


def _wav_seconds(path):
    return voice_tts._wav_seconds(path)


def set_text(text, title=None):
    """整篇换文案：逐句拆开后重建句子清单；文本没变的句子保留已合成音频（不重跑）。"""
    units = split_text(text)
    if not units:
        raise ValueError('文案拆不出任何句子（检查是否只填了空白）')
    with _LOCK:
        doc = _load()
        old_by_text = {}
        if doc:
            for s in doc['sentences']:
                if s.get('status') == STATUS_READY and s.get('audio') \
                        and (audio_dir() / s['audio']).is_file():   # 文件没了的不保：音频早被清掉的就是死账
                    old_by_text.setdefault(s.get('text'), s)
        sentences = []
        for i, u in enumerate(units, 1):
            carry = old_by_text.get(u)
            if carry:
                sentences.append({'id': i, 'text': u, 'status': STATUS_READY,
                                  'audio': carry['audio'], 'seconds': carry.get('seconds'),
                                  'voice': carry.get('voice'), 'instruct': carry.get('instruct'),
                                  'speed': carry.get('speed'), 'error': None})
            else:
                sentences.append({'id': i, 'text': u, 'status': STATUS_MISSING,
                                  'audio': None, 'seconds': None,
                                  'voice': None, 'instruct': None, 'speed': None, 'error': None})
        doc = {'title': (title or (doc or {}).get('title') or DEFAULT_TITLE),
               'tone': _tone(doc), 'defaults': _defaults(doc), 'sentences': sentences,
               'updated_at': int(time.time() * 1000)}
        _save(doc)
    return payload()


def _find(doc, sid):
    for s in doc['sentences']:
        if s['id'] == sid:
            return s
    raise ValueError(f'句子不存在：id={sid}')


def _tone(doc):
    """这份文案的总体基调；老状态文件没有该字段就用默认基调。"""
    tone = str((doc or {}).get('tone') if (doc or {}).get('tone') is not None else DEFAULT_TONE)
    return tone.strip()


def _params_for(doc, sentence, overrides):
    """本句合成参数：句上存过的 > 全局默认；请求里的覆盖值最后压上。

    返回 (合成用参数, 未经基调修饰的语气指令)：存的指令保持原样，基调只在合成那一刻拼上去，
    这样改基调重生成时不会把基调反复叠加。
    """
    base = _defaults(doc)
    p = {'voice': base['voice'], 'instruct': base['instruct'],
         'speed': base['speed'], 'lang_code': base['lang_code']}
    # 音色只认全局默认（顶部基调区选一次，整篇统一）——句子级音色覆盖是前后句
    # 风格不统一的根源，已移除；语气指令/语速/语种仍可按句微调。
    for k in ('instruct', 'speed', 'lang_code'):
        if sentence.get(k) is not None:
            p[k] = sentence[k]
    for k in ('instruct', 'speed', 'lang_code', 'text'):
        if overrides.get(k) is not None:
            p[k] = overrides[k]
    p['text'] = str(p.get('text') or sentence['text']).strip()
    if not p['text']:
        raise ValueError('text 不能为空')
    raw_instruct = str(p.get('instruct') or '').strip()
    tone = _tone(doc)
    if tone:
        p['instruct'] = f'{tone}；{raw_instruct}' if raw_instruct else tone
    p['instruct'] = p['instruct'][:voice_tts.INSTRUCT_MAX]
    # 走 voice_tts.validate 同一套枚举/区间校验，杜绝两处口径漂移
    return voice_tts.validate(p), raw_instruct


def _synth_sig(params):
    """合成输入指纹（文本+语气+音色+语速+语种，语气里已含基调）：批量重跑时用来断点续跑——
    守护进程被外部重启会掐断后台批量线程，指纹没变的句子直接跳过，不从第 1 句重头再来。"""
    payload = {k: params.get(k) for k in ('text', 'voice', 'instruct', 'speed', 'lang_code')}
    return hashlib.md5(repr(sorted(payload.items())).encode('utf-8')).hexdigest()


def _skip_on_resume(sentence, sid):
    """force 重跑时的断点续跑判定：文件在、名字对、合成输入指纹没变 → 跳过。"""
    if sentence.get('status') != STATUS_READY:
        return False
    name = f"s{sid:03d}.wav"
    if sentence.get('audio') != name or not (audio_dir() / name).is_file():
        return False
    if not sentence.get('sig'):
        return False
    try:
        params, _ = _params_for(_load() or {}, sentence, {})
    except Exception:  # noqa: BLE001 — 参数算不出来就老老实实重跑
        return False
    return sentence['sig'] == _synth_sig(params)


def _trim_silence(path, keep_ms=80, tail_ms=300, threshold=300):
    """裁掉 wav 首尾静音：头部留 keep_ms 垫底，尾部留 tail_ms 当句间停顿。

    逐句合成的输出自带约半秒静音头尾，直接拼起来句间就是大空档（割裂感的主要来源）；
    全裁光又太急促。按帧找首个/末个超过阈值的样本，掐掉两端静音后：头部只留 80 毫秒，
    尾部留 300 毫秒——连续播放和导出合并时每句之间就是约 0.3~0.4 秒的自然停顿。
    整文件都是静音或格式不是 16-bit PCM 就原样放过，不冒然改坏产物。
    """
    try:
        with wave.open(str(path), 'rb') as w:
            nch, sw, fr = w.getnchannels(), w.getsampwidth(), w.getframerate()
            raw = w.readframes(w.getnframes())
    except Exception:  # noqa: BLE001 — 读不动就不裁
        return
    if sw != 2 or not raw:
        return
    samples = array.array('h', raw)
    total = len(samples) // nch
    if total == 0:
        return
    first = last = None
    for i in range(total):
        base = i * nch
        peak = max(abs(samples[base + c]) for c in range(nch))
        if peak >= threshold:
            first = i
            break
    if first is None:
        return
    for i in range(total - 1, first - 1, -1):
        base = i * nch
        peak = max(abs(samples[base + c]) for c in range(nch))
        if peak >= threshold:
            last = i
            break
    pad = max(1, int(fr * keep_ms / 1000))
    pad_tail = max(1, int(fr * tail_ms / 1000))
    start = max(0, first - pad)
    end = min(total, last + 1 + pad_tail)
    if start == 0 and end == total:
        return
    byte_w = start * nch * sw
    byte_e = end * nch * sw
    tmp = path.with_name(path.stem + '-trim.wav')
    with wave.open(str(tmp), 'wb') as w:
        w.setnchannels(nch)
        w.setsampwidth(sw)
        w.setframerate(fr)
        w.writeframes(raw[byte_w:byte_e])
    os.replace(str(tmp), str(path))


def synth_sentence(sid, overrides=None):
    """合成/重生成一句：裁掉首尾静音后挪进音频目录 sNNN.wav（不碰整轨）；返回最新整包 payload。"""
    overrides = overrides or {}
    with _LOCK:
        doc = _load()
        if not doc:
            raise ValueError('还没有文案，先 POST /api/v1/script-audio/text 导入文案')
        sentence = _find(doc, sid)
        params, raw_instruct = _params_for(doc, sentence, overrides)
        result = voice_tts.generate(params)
        if not result.get('ok'):
            sentence['status'] = STATUS_FAILED
            sentence['error'] = (result.get('message') or result.get('error') or '合成失败')[:200]
            doc['updated_at'] = int(time.time() * 1000)
            _save(doc)
            if result.get('error') == 'busy':
                raise BusyError('已有一个合成在跑，等它完成再试')
            raise RuntimeError(sentence['error'])
        src = result.get('path')
        name = f"s{sid:03d}.wav"
        dest = audio_dir() / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(src, str(dest))
        _trim_silence(dest)
        sentence.update({'status': STATUS_READY, 'audio': name,
                         'seconds': _wav_seconds(dest), 'error': None,
                         'voice': params['voice'], 'instruct': raw_instruct,
                         'speed': params['speed'], 'lang_code': params['lang_code'],
                         'sig': _synth_sig(params)})
        if overrides.get('text') is not None:
            sentence['text'] = params['text']
        doc['updated_at'] = int(time.time() * 1000)
        _save(doc)
    return payload()


class BusyError(Exception):
    pass


def insert_sentence(after_id, text, drain_timeout=300.0):
    """在 after_id 句之后插入新句（after_id=0 插到最前；after_id=最后一句即末尾追加）。

    插入的文本仍按句读拆分，一次可插多句；靠后的句子整体向下补位（id 与音频文件同步改名）。
    批量任务在跑不直接拒绝：先自动请停并等当前句合成完，实在停不下来才回 409。
    """
    units = split_text(text)
    if not units:
        raise ValueError('插入的文案拆不出任何句子')
    try:
        after_id = int(after_id)
    except (TypeError, ValueError):
        raise ValueError('afterId 必须是句子 id（整数；0=插到最前）')
    _stop_and_drain(float(drain_timeout))
    with _LOCK:
        if _JOB['running']:
            raise BusyError('批量生成又起来了，稍后再插入文案')
        doc = _load()
        if not doc:
            raise ValueError('还没有文案，先 POST /api/v1/script-audio/text 导入文案')
        ids = [s['id'] for s in doc['sentences']]
        if after_id != 0 and after_id not in ids:
            raise ValueError(f'句子不存在：id={after_id}')
        pos = ids.index(after_id) + 1 if after_id != 0 else 0
        base = max(ids) if ids else 0
        fresh = [{'id': base + 1 + k, 'text': u, 'status': STATUS_MISSING, 'audio': None,
                  'seconds': None, 'voice': None, 'instruct': None,
                  'speed': None, 'error': None} for k, u in enumerate(units)]
        doc['sentences'][pos:pos] = fresh
        _renumber_after_insert(doc, pos, len(units))
        doc['updated_at'] = int(time.time() * 1000)
        _save(doc)
    return payload()


def _renumber_after_insert(doc, pos, count):
    """插入专用：pos 之后的旧句子 id 整体 +count，文件从大到小改名补位。"""
    tail = doc['sentences'][pos + count:]
    for s in sorted(tail, key=lambda x: -x['id']):
        old = s['id']
        new = old + count
        s['id'] = new
        if s.get('audio'):
            src = audio_dir() / s['audio']
            if src.is_file():
                new_name = f"s{new:03d}.wav"
                src.rename(audio_dir() / new_name)
                s['audio'] = new_name
    head = doc['sentences'][:pos + count]
    for k, s in enumerate(head, 1):
        s['id'] = k


def delete_sentence(sid, drain_timeout=300.0):
    """删掉一句并删其音频；靠后的句子向上补位（id 与文件同步改名）。

    批量任务在跑不直接拒绝：先自动请停并等当前句合成完（2026-11-07 用户报点叉删不掉），
    实在停不下来才抛 BusyError 回 409。
    """
    try:
        sid = int(sid)
    except (TypeError, ValueError):
        raise ValueError('id 必须是句子 id（整数，见 GET /api/v1/script-audio）')
    _stop_and_drain(float(drain_timeout))
    with _LOCK:
        if _JOB['running']:
            raise BusyError('批量生成又起来了，稍后再删')
        doc = _load()
        if not doc:
            raise ValueError('还没有文案，先导入文案')
        target = _find(doc, sid)
        if target.get('audio'):
            p = audio_dir() / target['audio']
            if p.is_file():
                p.unlink()
        doc['sentences'].remove(target)
        if not doc['sentences']:
            doc['updated_at'] = int(time.time() * 1000)
            _save(doc)
            return payload()
        for s in sorted(doc['sentences'], key=lambda x: x['id']):  # 正序往上挪不撞名
            old = s['id']
            new = old if old < sid else old - 1
            s['id'] = new
            if s.get('audio'):
                src = audio_dir() / f"s{old:03d}.wav"
                if src.is_file():
                    new_name = f"s{new:03d}.wav"
                    if new_name != s['audio']:
                        src.rename(audio_dir() / new_name)
                        s['audio'] = new_name
        doc['updated_at'] = int(time.time() * 1000)
        _save(doc)
    return payload()


def _ffmpeg():
    """launchd 起的守护进程 PATH 里没有 homebrew：ffmpeg 按候选绝对路径找，找不到返回 None。"""
    return next((c for c in ('/opt/homebrew/bin/ffmpeg', '/usr/local/bin/ffmpeg',
                             shutil.which('ffmpeg')) if c and os.path.exists(c)), None)


def merge_to(dest):
    """按句子顺序现场合并成一条整轨（只在导出时调用），不落任何中间状态。

    只拼已合成句；缺句如实列在 missing 里。目标 .mp3 走 ffmpeg 转码，没有 ffmpeg 就退成 .wav。
    """
    doc = _load()
    if not doc:
        raise ValueError('还没有文案，先导入朗读文案')
    dest = pathlib.Path(dest)
    ready, missing = [], []
    for s in doc['sentences']:
        if s.get('status') == STATUS_READY and s.get('audio') \
                and (audio_dir() / s['audio']).is_file():
            ready.append(s)
        else:
            missing.append(s['id'])
    if not ready:
        raise ValueError('还没有任何已合成的句子，先把句子生成出来再导出')
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.stem + '-merge.wav')
    first, frames, seconds = None, [], 0.0
    for s in ready:
        try:
            with wave.open(str(audio_dir() / s['audio']), 'rb') as w:
                fmt = (w.getnchannels(), w.getsampwidth(), w.getframerate())
                if first is None:
                    first = fmt
                elif fmt != first:
                    raise ValueError('采样格式与首句不一致')
                data = w.readframes(w.getnframes())
        except Exception as exc:  # noqa: BLE001 — 单句文件坏了不拖垮导出，记入 missing
            missing.append(s['id'])
            s['error'] = f'合并跳过：{str(exc)[:120]}'
            continue
        frames.append(data)
        seconds += len(data) / (first[2] * first[1] * first[0])
    if not frames:
        raise ValueError('已合成的句子文件全部不可读，无法合并')
    with wave.open(str(tmp), 'wb') as w:
        w.setnchannels(first[0])
        w.setsampwidth(first[1])
        w.setframerate(first[2])
        for part in frames:
            w.writeframes(part)
    if dest.suffix.lower() == '.mp3':
        exe = _ffmpeg()
        if exe:
            subprocess.run([exe, '-y', '-loglevel', 'error', '-i', str(tmp),
                            '-codec:a', 'libmp3lame', '-qscale:a', '4', str(dest)],
                           timeout=300, capture_output=True)
        if not dest.is_file():   # 没 ffmpeg 或转码失败：如实降级成 wav
            dest = dest.with_suffix('.wav')
            shutil.move(str(tmp), str(dest))
    else:
        shutil.move(str(tmp), str(dest))
    if tmp.exists():
        tmp.unlink()
    return {'ok': True, 'path': str(dest), 'seconds': round(seconds, 1),
            'bytes': dest.stat().st_size, 'missing': missing}


def export_audio():
    """导出整轨：直接覆盖定时任务链路在播的整轨 ~/AI/output/时政早听.mp3。

    2026-11-08 起口径：在 TTS 页调完某些句的发音/语气后，点「导出」即发布——
    现场按句序合并、固定文件名整轨覆盖旧版，第二天定时任务到点播的就是新音频；
    不再另写 ~/AI/.tmp/ 时间戳副本。无 ffmpeg 时如实降级成 .wav（定时任务只认
    时政早听.mp3，旧整轨原样保留不被破坏，回包 path 会显示降级后的落点）。
    """
    info = merge_to(pathlib.Path(config.MORNING_AUDIO_FILE))
    return {'ok': True, 'path': info['path'], 'seconds': info['seconds'],
            'bytes': info['bytes'], 'missing': info['missing']}


def set_tone(tone, regenerate=False, voice=None):
    """设置总体基调（对每一句生效，压在每句语气指令前面）；可同时设全局音色。

    voice 是全局音色（整篇统一，句子级不再单独选音色）；regenerate=True 时立刻把
    全部句子按新基调/新音色重合成——不改不重跑，改了才重跑，听得到才算数。
    """
    if not isinstance(tone, str):
        raise ValueError('tone 必须是字符串（总体基调文本）')
    tone = tone.strip()
    if len(tone) > TONE_MAX:
        raise ValueError(f'总体基调最长 {TONE_MAX} 字符')
    if voice is not None:
        voice = str(voice).strip()
        if voice and voice not in voice_tts.VOICES:
            raise ValueError(f'音色不存在：{voice}（可选：{"、".join(voice_tts.VOICES)}）')
    with _LOCK:
        doc = _load()
        if not doc:
            raise ValueError('还没有文案，先导入朗读文案')
        doc['tone'] = tone
        if voice:
            defaults = doc.get('defaults') if isinstance(doc.get('defaults'), dict) else {}
            defaults['voice'] = voice
            doc['defaults'] = defaults
        doc['updated_at'] = int(time.time() * 1000)
        _save(doc)
    # 基调/音色一改，旧批量任务继续跑就是在用旧参数合成，必须掐断（当前句跑完即停）。
    stopped = _request_stop()
    if regenerate:
        # 等旧任务真停下来再按新基调重开；放后台线程，接口不阻塞（旧任务可能还要跑几十秒）。
        threading.Thread(target=_restart_after_stop, args=(stopped,), daemon=True,
                         name='guard-tts-rejob').start()
    return payload()


def _request_stop():
    """有批量任务在跑就置停；返回是否真的掐断了一个任务。"""
    with _JOB_LOCK:
        if _JOB['running']:
            _JOB['stop'] = True
            return True
    return False


def _stop_and_drain(drain_timeout=300.0):
    """批量任务在跑就请停，并等正在合成的这一句跑完（上限 drain_timeout 秒）再返回。

    供插入/删除改清单用：id 与音频文件会补位改名，必须等批量线程歇手，不然它手里的
    旧 id 清单会合到错句上（2026-11-07 用户报「点叉删不掉文案与音频」的根因就是撞上批量在跑）。
    到点还没停干净（worker 的合成重试死缠着锁）就抛 BusyError，不硬改状态。
    """
    if not _request_stop():
        return False
    end = time.time() + drain_timeout
    while _JOB['running'] and time.time() < end:
        time.sleep(0.3)
    if _JOB['running']:
        raise BusyError('批量生成没能停下来（正在合成的句子还占着锁），稍后再改文案')
    return True


def _restart_after_stop(wait_old):
    if wait_old:
        end = time.time() + 300   # 当前句最长等 5 分钟（1.7B 单句约 20-40 秒）
        while _JOB['running'] and time.time() < end:
            time.sleep(0.5)
    try:
        start_generate_all(force=True)
    except Exception:  # noqa: BLE001 — 重开失败不炸线程，状态里能看到没在跑
        pass


def start_generate_all(force=False):
    """批量补齐所有未合成句：后台线程逐句跑（共用合成锁），进度看 job 字段。

    force=True 时连已合成的句子一起重跑（改总体基调后用，确保每句都吃上新基调）；
    但合成输入指纹没变、文件还在的句子会跳过——守护进程被外部重启会掐断本线程，
    断点续跑让中断不归零，改了参数（基调/文案/语气）的句子指纹失配才真重跑。
    """
    with _JOB_LOCK:
        if _JOB['running']:
            return dict(_JOB)
        doc = _load()
        if not doc:
            raise ValueError('还没有文案，先导入文案')
        todo = [s['id'] for s in doc['sentences']
                if not _skip_on_resume(s, s['id'])] if force else \
            [s['id'] for s in doc['sentences'] if s.get('status') != STATUS_READY]
        if not todo:
            return {'running': False, 'current': None, 'done': 0, 'total': 0}
        _JOB.update({'running': True, 'current': None, 'done': 0, 'total': len(todo),
                     'stop': False})
    threading.Thread(target=_generate_worker, args=(todo,), daemon=True,
                     name='guard-script-audio-job').start()
    return dict(_JOB)


def _generate_worker(todo):
    from . import log
    logger = log.get_logger()
    for sid in todo:
        if _JOB['stop']:
            break
        _JOB['current'] = sid
        tries = 0
        while True:
            try:
                synth_sentence(sid)
                break
            except BusyError:
                tries += 1
                if tries > 40:   # 一直被别的合成占着锁（约 20 分钟），认输
                    break
                time.sleep(30)
            except Exception as exc:  # noqa: BLE001 — 单句失败记下继续跑
                logger.warning(f'TTS 逐句合成 s{sid:03d} 失败：{str(exc)[:150]}')
                break
        _JOB['done'] += 1
    _JOB['running'] = False
    _JOB['current'] = None


def stop_generate_all():
    with _JOB_LOCK:
        _JOB['stop'] = True
    return dict(_JOB)


def _file_url(name):
    return f'/api/v1/script-audio/file?name={name}'


def payload():
    """GET 回包：整份状态（句子、每句时长、默认参数、音色表、批量任务进度）。"""
    doc = _load()
    if not doc:
        return {'ok': True, 'title': DEFAULT_TITLE, 'tone': DEFAULT_TONE,
                'sentences': [], 'ready': 0, 'total': 0,
                'duration': 0.0, 'defaults': _defaults(), 'voices': voice_tts.VOICES,
                'job': dict(_JOB),
                'hint': '还没有文案：POST /api/v1/script-audio/text 导入朗读稿'}
    sentences = []
    duration = 0.0
    for s in doc['sentences']:
        row = {'id': s['id'], 'text': s['text'], 'status': s.get('status', STATUS_MISSING),
               'seconds': s.get('seconds'), 'error': s.get('error'),
               'voice': s.get('voice'), 'instruct': s.get('instruct'), 'speed': s.get('speed')}
        if s.get('status') == STATUS_READY and s.get('audio'):
            row['url'] = _file_url(s['audio'])
            duration += float(s.get('seconds') or 0)
        sentences.append(row)
    ready = sum(1 for x in sentences if x['status'] == STATUS_READY)
    return {'ok': True, 'title': doc.get('title') or DEFAULT_TITLE,
            'tone': _tone(doc),
            'defaults': _defaults(doc), 'voices': voice_tts.VOICES,
            'sentences': sentences, 'ready': ready, 'total': len(sentences),
            'duration': round(duration, 1), 'job': dict(_JOB),
            'updatedAt': doc.get('updated_at')}


def audio_file(name):
    """按文件名定位本目录音频；形状不合法或不存在返回 None。"""
    if not isinstance(name, str) or not FILE_NAME_RE.match(name):
        return None
    p = audio_dir() / name
    return p if p.is_file() else None


def validate_overrides(body):
    """句子接口的请求体归一：id 必填；text/voice/instruct/speed/lang_code 可选覆盖。"""
    if not isinstance(body, dict):
        raise ValueError('请求体要是一段 JSON：{"id": 句子id, 可选 text/voice/instruct/speed}')
    try:
        sid = int(body.get('id'))
    except (TypeError, ValueError):
        raise ValueError('id 必须是句子 id（整数，见 GET /api/v1/script-audio）')
    overrides = {}
    for k in ('text', 'instruct', 'speed', 'lang_code'):
        if body.get(k) is not None:
            overrides[k] = body[k]
    return sid, overrides

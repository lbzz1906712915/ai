"""手机麦克风短语音转写：PCM 进来，文字出去，识别全在电脑上跑。

为什么搬到电脑端（2026-12-02 用户定）：手机上跑 sherpa 只能挑两百兆的小模型，
英语和专有名词明显更差，还得单独再下一个标点模型；手机只负责录音和上传
（10 秒约 320KB），模型都放在电脑上。

为什么换成 Fun-ASR-Nano-2512-4bit（2026-12-04 实测后定）：原 Qwen3-ASR 的热词
通道是死的——热词原文确实进了 system prompt，但改词、加强指令、换四种写法，输出
一律不动，只有强制语言那段生效（上游 QwenLM/Qwen3-ASR issue #62 同样未解）。
Fun-ASR 认官方那段中文热词块，同一批句子「会话/紫胧阁/OpenCode/CommandCode」
从全错变成全对，每句 0.5~0.9 秒，中英混说和标点与原来相当。

为什么自己接手采样循环：热词块折进 system prompt，库每句都重 prefill 整段，
100 条要 1.9 秒；这里把热词段算一次存进 KV，之后每句只算音频段，100 条回到
1 秒以内（换词后第一句重建，0.7 秒）。见 [_RUNNER]。

为什么先过一道能量关：Fun-ASR 遇到底噪会顺着热词编「嗯，对，方寸呢…」并一路
重复到 token 上限（实测 24 秒）。语音段的有声时长实测 240ms 起，各类噪声恒为 0，
所以先判有声时长再进模型，噪声那一句直接返回空。

为什么用常驻子进程：一次 `uv run` 起解释器再读 1.3GB 权重得好几秒，一句十秒的话
不能每句都先等加载。第一次用到时拉起，之后每句只发一个 WAV 路径。

对外只有三个函数：[warm]、[status]、[transcribe]。接口见 `guard/api/asr.py`。
"""
import json
import pathlib
import select
import shutil
import subprocess
import tempfile
import threading
import time
import wave

from .. import config

# 两个引擎同一批 6 个专名实测都全中，差别在取向（2026-12-04 实测后定）：
# Fun-ASR 0.8B 更新快、中文指令通道最听话；GLM-ASR 1.5B 主打粤语等方言与极小声。
# 默认仍用 Fun-ASR，GLM 作为设置页可切的第二档。
ENGINES = {
    'funasr': {'label': 'Fun-ASR', 'model': 'mlx-community/Fun-ASR-Nano-2512-4bit',
               'size': '0.8B', 'hint': '中文最快，热词最听话'},
    'glm': {'label': 'GLM-ASR', 'model': 'mlx-community/GLM-ASR-Nano-2512-4bit',
            'size': '1.5B', 'hint': '方言与极小声更稳，慢一点'},
}
DEFAULT_ENGINE = 'funasr'
ENGINE_FILE = pathlib.Path(config.STATE_DIR) / 'asr-engine.json'
# 库在 PyPI 上是 mlx-audio-plus（mlx-audio 不认 funasr 结构，会报 addmm 维度错）。
ASR_PACKAGE = 'mlx-audio-plus==0.1.8'
SAMPLE_RATE = 16_000
MAX_SECONDS = 60
MAX_PCM_BYTES = MAX_SECONDS * SAMPLE_RATE * 2
# 热词表存在电脑上（`state/hotwords.json`，2026-12-02 用户定）：手机只负责编辑，
# 识别端自己读，省得每句都从手机带一份、也不会有两边不一致。
HOTWORDS_FILE = pathlib.Path(config.STATE_DIR) / 'hotwords.json'
# 上限 100 条（2026-12-02 用户定）：热词段走前缀缓存，条数不再线性加时间，
# 只受 prompt 长度与干扰的限制。简短的专名、术语才值得占位，别放常用词。
MAX_HOTWORDS = 100
MAX_HOTWORD_CHARS = 16
# 首次包含从 HuggingFace 拉权重的时间；拉过之后就是加载 5~10 秒。
WARM_TIMEOUT = 600
# 一句话的硬上限（2026-12-02 用户定）：常见一句 4~8 秒，20 秒还没结果就是卡住了，
# 宁可如实报超时并把子进程重起，也不让手机那边一直转写圈着等。
REQUEST_TIMEOUT = 20
# 松手那一刻模型还在加载（首用/刚重启）时最多等这么久；超过就回「还没准备好」，
# 让用户重按一次，而不是把这条请求挂在模型加载后面等上十分钟。
READY_WAIT = 15

# 子进程只认 JSON 行：进来 `{"wav": "...", "hotwords": [...]}`，
# 出去 `{"ok": true, "text": "..."}`。
#
# 为什么自己接手采样循环（2026-12-04 实测后定）：热词块折进 system prompt，
# 库每句都重 prefill 整段——100 条要 1.9 秒。这段每句一字不差，把它算一次存进
# KV，之后每句只 prefill 音频段，100 条回到 1 秒内；换词后首句重建（0.7 秒）。
# 采样是贪心（库里 temperature 默认 0），与库的原路逐字一致。
_RUNNER = r'''
import contextlib
import json
import os
import pathlib
import sys
import wave

# 权重已经在本地缓存里就按离线起：hf-mirror 的元数据校验一次要七十多秒，
# 而这 77 秒正好落在「松手到出字」之间，表现出来就是一直转写、不出字。
_engine = sys.argv[1]
_model = sys.argv[2]
_snap = (pathlib.Path(os.environ.get('HF_HOME') or pathlib.Path.home() / '.cache' / 'huggingface')
         / 'hub' / ('models--' + _model.replace('/', '--')) / 'snapshots')
if _snap.is_dir() and any(_snap.iterdir()):
    os.environ.setdefault('HF_HUB_OFFLINE', '1')

import mlx.core as mx
import numpy as np

# 有声时长的下限：实测最短单字「好」240ms，各类噪声（静音、白噪声、嗡声、
# 音乐）一律 0ms，取 120ms 留一倍余量。
MIN_VOICED_MS = 120
FRAME_MS = 30

BASE_PROMPT = ('You are a speech recognition assistant. Transcribe the audio accurately. '
               'Output only the transcription, nothing else.')
# Fun-ASR 官方热词模板（2026-12-04 实测）：只有这一段认，换成逗号串或纯列表都无效。
#
# 两个改动是准确率的全部来源（2026-12-05 三套 31 句实测，CER 6~9% → 2% 左右）：
# 1. 删掉官方的「如果没有相关信息，我们会留空」——它让模型把不在热词里的内容也省掉，
#    句尾整段丢失（「上证指数今天收盘涨了百分之零点八」只剩前半句）。换成束搜索也救不回来。
# 2. 热词块放到 BASE_PROMPT 之后：热词在前时模型更容易顺着热词表编。
# 顺带实测：8bit/fp16 与 4bit 输出逐字相同（只是慢一倍），Whisper-large-v3-turbo 中文
# 差得多（CER 8.5%），GLM 6bit 不如 4bit。没有更准的档可换，就这么改。
HOTWORD_HEAD = '请结合上下文信息，更加准确地完成语音转写任务。'


def voiced_ms(wav):
    """有声时长：按 30ms 帧算能量，取相对底噪与峰值的阈值，说话帧累加毫秒。"""
    with wave.open(str(wav), 'rb') as handle:
        if handle.getnchannels() != 1 or handle.getsampwidth() != 2:
            return None
        frames = handle.readframes(handle.getnframes())
        rate = handle.getframerate()
    pcm = np.frombuffer(frames, dtype='<i2').astype(np.float64) / 32768.0
    size = max(1, rate * FRAME_MS // 1000)
    count = len(pcm) // size
    if count < 3:
        return 0
    blocks = pcm[:count * size].reshape(count, size)
    db = 20.0 * np.log10(np.maximum(np.sqrt((blocks ** 2).mean(axis=1)), 1e-9))
    floor, peak = float(np.percentile(db, 20)), float(np.percentile(db, 95))
    threshold = max(peak - 20.0, floor + 6.0)
    return int((db > threshold).sum()) * FRAME_MS


def _funasr():
    from mlx_audio.stt.models.funasr import Model

    with contextlib.redirect_stdout(sys.stderr):
        model = Model.from_pretrained(_model)
    tokenizer = model._tokenizer
    CFG = model.config
    SOS_ID = model._sos_token_id
    EOS_ID = model._eos_token_id
    STOP_IDS = set(model._eos_token_ids)
    # 库的默认上限；噪声那类跑飞已被能量关拦住，这里只防极端长句被截断。
    MAX_TOKENS = 512

    # 前缀缓存：键是热词元组（换词才重建），值是填好的 KV、切分位置
    prefix = {'key': None, 'ids': None, 'cut': 0, 'tail_start': 0, 'cache': None}

    def system(hotwords):
        if not hotwords:
            return BASE_PROMPT
        block = ('%s\n\n**上下文信息：**\n\n\n热词列表：[%s]\n语音转写成zh：'
                 % (HOTWORD_HEAD, ', '.join(hotwords)))
        return BASE_PROMPT + '\n\n' + block

    def prompt_ids(hotwords):
        """按库自己的拼法出 prompt，并算出声学段的位置。

        照抄库的 `_merge_embeddings`：`text[:sos+1]` + 音频 + `text[eos:]`，其中
        sos/eos 各取「该 id 首次出现」的位置。这个模型里两个占位符共用一个 id，
        所以前缀末尾那个 token 与尾部起点是同一个，少算一个就会多吐 "By" 之类。
        """
        text = (f'{CFG.im_start_token}system\n{system(hotwords)}{CFG.im_end_token}'
                f'{CFG.im_start_token}user\n'
                f'{CFG.sos_token}{CFG.eos_token}{CFG.im_end_token}'
                f'{CFG.im_start_token}assistant\n')
        ids = tokenizer.encode(text)
        return ids, ids.index(SOS_ID) + 1, ids.index(EOS_ID)

    def prefix_for(hotwords):
        key = tuple(hotwords or ())
        if prefix['cache'] is not None and prefix['key'] == key:
            return prefix
        ids, cut, tail_start = prompt_ids(hotwords)
        emb = model.llm.get_input_embeddings()(mx.array([ids[:cut]]))
        _, cache = model.llm(input_embeddings=emb, cache=None)
        mx.eval([part for pair in cache for part in pair])
        prefix.update(key=key, ids=ids, cut=cut, tail_start=tail_start, cache=cache)
        return prefix

    def causal(length, offset, dtype):
        """接上前缀后得自己给掩码：库只在 cache 为空时造 (L,L)，带上 offset 会错位。"""
        rows = mx.arange(length)[:, None]
        cols = mx.arange(offset + length)[None, :]
        return mx.where(cols <= rows + offset, 0.0, -mx.inf).astype(dtype)

    def transcribe(wav, hotwords):
        p = prefix_for(hotwords)
        ids, cut, cache = p['ids'], p['cut'], p['cache']
        audio = model.encode_audio(str(wav))
        if audio.ndim == 3:
            audio = audio[0]
        # 音频插在「文本前缀末尾」与「eos 之后」之间，与库 _merge_embeddings 一致
        tail = model.llm.get_input_embeddings()(mx.array([ids[p['tail_start']:]]))[0]
        merged = mx.concatenate([audio, tail], axis=0)[None]
        logits, current = model.llm(input_embeddings=merged,
                                    mask=causal(merged.shape[1], cut, merged.dtype),
                                    cache=cache)
        tokens = []
        try:
            for _ in range(MAX_TOKENS):
                token = int(mx.argmax(logits[:, -1, :], axis=-1).item())
                if token in STOP_IDS:
                    break
                tokens.append(token)
                emb = model.llm.get_input_embeddings()(mx.array([[token]]))
                logits, current = model.llm(input_embeddings=emb, cache=current)
        finally:
            mx.clear_cache()
        raw = tokenizer.decode(tokens, skip_special_tokens=True)
        return model._clean_output(raw).strip()

    return transcribe, prefix_for


def _glm():
    from mlx_audio.stt.models.glmasr import Model
    from mlx_lm.models.cache import make_prompt_cache

    with contextlib.redirect_stdout(sys.stderr):
        model = Model.from_pretrained(_model)
    tokenizer = model._tokenizer
    LM = model.language_model
    STOP_IDS = set(model.config.lm_config.eos_token_id)
    MAX_TOKENS = 256
    PRE = tokenizer.encode('<|user|>\n<|begin_of_audio|>')
    PRE_EMB = model.get_input_embeddings()(mx.array([PRE]))

    def instruction(hotwords):
        # GLM 没有热词字段，热词折进它自己的指令句里（2026-12-04 实测同 5 句 4/6 → 6/6）。
        if not hotwords:
            return BASE_PROMPT
        return BASE_PROMPT + '\n热词（尽量按这些写法）：' + ', '.join(hotwords)

    def prefix_for(_hotwords):
        # GLM 的缓存没法复用：KV 是原地追加的，要复用得先切片再回填。
        # 前缀只有 3 个 token、热词又在音频之后的指令句里，省下的时间不值得出错。
        return None

    def transcribe(wav, hotwords):
        mel = model._preprocess_audio(str(wav))
        embeds, length = model.audio_encoder(mel)
        mx.eval(embeds)
        tail_ids = tokenizer.encode(
            f'<|end_of_audio|>\n{instruction(hotwords)}<|assistant|>\n')
        tail = model.get_input_embeddings()(mx.array([tail_ids]))[0]
        merged = mx.concatenate([PRE_EMB[0], embeds[0][:length], tail], axis=0)[None]
        # 第一个位置参数是 token ids，嵌入必须走关键字（否则浮点被当索引 gather）
        cache = make_prompt_cache(LM.model)
        logits = LM(input_embeddings=merged, cache=cache)
        tokens = []
        try:
            for _ in range(MAX_TOKENS):
                token = int(mx.argmax(logits[:, -1, :], axis=-1).item())
                if token in STOP_IDS:
                    break
                tokens.append(token)
                emb = model.get_input_embeddings()(mx.array([[token]]))
                logits = LM(input_embeddings=emb, cache=cache)
        finally:
            mx.clear_cache()
        return tokenizer.decode(tokens, skip_special_tokens=True).strip()

    return transcribe, prefix_for


transcribe, prefix_for = {'funasr': _funasr, 'glm': _glm}[_engine]()
print(json.dumps({'ready': True}), flush=True)


def run(wav, hotwords):
    elapsed = voiced_ms(wav)
    if elapsed is not None and elapsed < MIN_VOICED_MS:
        # 没说话：直接给空，别把噪声送进模型顺着热词编一大串
        return ''
    return transcribe(wav, hotwords)


for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    try:
        request = json.loads(line)
        if request.get('prewarm'):
            # 热词刚改完：只重建前缀，不出文字
            with contextlib.redirect_stdout(sys.stderr):
                prefix_for(request.get('hotwords') or None)
            print(json.dumps({'ok': True}), flush=True)
            continue
        # 库会往 stdout 打进度，协议行只占 stdout，其余借给 stderr
        with contextlib.redirect_stdout(sys.stderr):
            text = run(request['wav'], request.get('hotwords') or None)
        print(json.dumps({'ok': True, 'text': text}, ensure_ascii=False), flush=True)
    except Exception as exc:  # noqa: BLE001 — 一句话失败不能把常驻进程带走
        print(json.dumps({'ok': False, 'error': str(exc)[-300:]}, ensure_ascii=False),
              flush=True)
'''


class DictationError(RuntimeError):
    """`kind`：`warming`（模型还没准备好）、`timeout`（超时）、`failed`（其它失败）。"""

    def __init__(self, kind, message):
        super().__init__(f'{kind}: {message}')
        self.kind = kind
        self.message = message


_lock = threading.Lock()
_call_lock = threading.Lock()
_ready_event = threading.Event()
_proc = None
_log = None
_ready = False
_starting = False
_error = None


def _supported():
    import platform
    return platform.system() == 'Darwin' and platform.machine() == 'arm64'


def _spawn():
    """起子进程并等它把模型读进来。调用方持有 [_lock]。"""
    global _log
    work = pathlib.Path(config.TMP_DIR)
    work.mkdir(parents=True, exist_ok=True)
    runner = work / 'dictation_runner.py'
    runner.write_text(_RUNNER, encoding='utf-8')
    _log = open(pathlib.Path(config.STATE_DIR) / 'dictation-worker.log', 'ab', buffering=0)
    # PATH 由 child_env 统一补齐（ffmpeg 等自装工具要能被 mlx-audio 内部直接 exec）
    env = config.child_env({'HF_ENDPOINT': config.ASR_HF_ENDPOINT})
    engine = load_engine()
    argv = [config.UV_BIN, 'run', '--no-project', '--quiet',
            '--with', ASR_PACKAGE, '--python', config.ASR_PYTHON,
            str(runner), engine, ENGINES[engine]['model']]
    return subprocess.Popen(
        argv,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=_log,
        text=True,
        bufsize=1,
        cwd=str(work),
        env=env,
    )


def _kill_locked():
    """收掉子进程与日志句柄。调用方持有 [_lock]。"""
    global _proc, _log, _ready
    proc, log = _proc, _log
    _proc = None
    _log = None
    _ready = False
    _ready_event.clear()
    if proc is not None:
        try:
            proc.kill()
            proc.wait(timeout=5)
        except Exception:  # noqa: BLE001
            pass
    if log is not None:
        try:
            log.close()
        except Exception:  # noqa: BLE001
            pass


def _readline(proc, timeout):
    """从子进程读一行，超时就抛；stdout 是文本流，用 select 等可读。"""
    ready, _, _ = select.select([proc.stdout], [], [], timeout)
    if not ready:
        raise DictationError('timeout', f'语音转写超时（{timeout:.0f} 秒）')
    line = proc.stdout.readline()
    if not line:
        raise DictationError('failed', '语音转写进程退出了')
    return line.strip()


def _read_json(proc, timeout):
    """读一行 JSON；库偶尔往 stdout 打提示行，跳过它们而不是让整句失败。"""
    deadline = time.monotonic() + timeout
    while True:
        left = deadline - time.monotonic()
        if left <= 0:
            raise DictationError('timeout', f'语音转写超时（{timeout:.0f} 秒）')
        line = _readline(proc, left)
        if not line.startswith('{'):
            continue
        try:
            return json.loads(line)
        except ValueError:
            continue


def _ensure_ready():
    """拉起模型；已经在起或已就绪就直接返回。"""
    global _proc, _ready, _starting, _error
    with _lock:
        if _ready or _starting:
            return
        _starting = True
        _error = None
    proc = None
    try:
        if not _supported():
            raise DictationError('failed', '语音转写仅支持 macOS + Apple Silicon')
        with _lock:
            proc = _spawn()
            _proc = proc
        payload = _read_json(proc, WARM_TIMEOUT)
        if not payload.get('ready'):
            raise DictationError('failed', payload.get('error') or '模型没有报就绪')
        with _lock:
            _ready = True
            _ready_event.set()
    except Exception as exc:  # noqa: BLE001
        with _lock:
            _error = str(exc)[-300:]
            _kill_locked()
    finally:
        with _lock:
            _starting = False


def warm():
    """后台把模型准备好，立刻返回（第一次可能要几十秒到几分钟）。"""
    threading.Thread(target=_ensure_ready, name='dictation-warm', daemon=True).start()


def status():
    with _lock:
        return {'ready': _ready, 'starting': _starting, 'error': _error,
                'engine': load_engine()}


def _await_ready(timeout):
    """等模型就绪：第一次用只多等几秒，别让用户白说一句再重按。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with _lock:
            if _ready:
                return True
            error = _error
        if error:
            raise DictationError('failed', error)
        _ready_event.wait(0.2)
    return False


def _clean(items):
    """规整一份热词表：去首尾空白、截到上限长度、忽略大小写去重、最多 MAX_HOTWORDS 条。"""
    words, seen = [], set()
    for item in items or []:
        word = str(item).strip()[:MAX_HOTWORD_CHARS].strip()
        key = word.casefold()
        if not word or key in seen:
            continue
        seen.add(key)
        words.append(word)
        if len(words) >= MAX_HOTWORDS:
            break
    return words


def load_engine():
    """读电脑上选的引擎；文件不存在或写坏了都回默认档——识别不能因此失败。"""
    try:
        name = str(json.loads(ENGINE_FILE.read_text(encoding='utf-8')).get('engine') or '')
    except (OSError, ValueError, AttributeError):
        return DEFAULT_ENGINE
    return name if name in ENGINES else DEFAULT_ENGINE


def save_engine(name):
    """换引擎：落盘并立刻收掉旧子进程，下一次按新模型重起（各自权重都不一样）。"""
    if name not in ENGINES:
        raise DictationError('failed', f'没有这个引擎：{name}')
    ENGINE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = ENGINE_FILE.with_suffix('.json.tmp')
    tmp.write_text(json.dumps({'engine': name}, ensure_ascii=False), encoding='utf-8')
    tmp.replace(ENGINE_FILE)
    with _lock:
        _kill_locked()
    warm()
    return name


def engines():
    """设置页要的那份清单：名字、大小、一句话说明。"""
    current = load_engine()
    return [{'id': key, 'label': item['label'], 'size': item['size'],
             'hint': item['hint'], 'active': key == current}
            for key, item in ENGINES.items()]


def load_hotwords():
    """读电脑上的热词表。文件不存在或写坏了都当没有热词——识别不能因此失败。"""
    try:
        items = json.loads(HOTWORDS_FILE.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    return _clean(items if isinstance(items, list) else [])


def _prewarm_hotwords(words):
    """后台把新热词的前缀算好；子进程没起来或正忙都不影响这次保存。"""
    with _call_lock:
        with _lock:
            proc = _proc
        if proc is None:
            return
        try:
            proc.stdin.write(json.dumps({'prewarm': list(words)}, ensure_ascii=False) + '\n')
            proc.stdin.flush()
            _read_json(proc, 30)
        except Exception:  # noqa: BLE001 — 预热失败，下一句识别时自己会重建
            pass


def save_hotwords(items):
    """整表替换（手机设置页整份提交）：规整后原子落盘，返回真正存下的那份。"""
    words = _clean(items)
    HOTWORDS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = HOTWORDS_FILE.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(words, ensure_ascii=False, indent=1), encoding='utf-8')
    tmp.replace(HOTWORDS_FILE)
    # 换词后第一句不该多等 1 秒：先在后台把前缀算好（用户编辑完不会立刻说话）
    threading.Thread(target=_prewarm_hotwords, args=(words,), daemon=True).start()
    return words


def transcribe(pcm, rate=SAMPLE_RATE, timeout=REQUEST_TIMEOUT, hotwords=None):
    """PCM16LE 单声道 → 文字。没准备好时先等模型，等不到才提示再试。

    [hotwords] 不给就用电脑上存的这份（手机设置页维护）：识别前喂给模型做偏置。
    这段提示词走前缀缓存，热词多少都不影响每句耗时（只有换词后第一句要重建缓存）。
    """
    if hotwords is None:
        hotwords = load_hotwords()
    if not pcm:
        raise DictationError('failed', '没有录到声音')
    if rate != SAMPLE_RATE:
        raise DictationError('failed', f'只收 {SAMPLE_RATE}Hz 单声道，收到 {rate}Hz')
    if len(pcm) > MAX_PCM_BYTES:
        raise DictationError('failed', f'一段最长 {MAX_SECONDS} 秒')

    with _lock:
        proc = _proc
        ready = _ready
    if not ready:
        warm()
        if not _await_ready(READY_WAIT):
            raise DictationError('warming', '电脑还在准备语音模型，几秒后再按一次')
        with _lock:
            proc = _proc
    if proc is None:
        raise DictationError('warming', '电脑正在准备语音模型，十几秒后再试')

    work = tempfile.mkdtemp(prefix='dictate-', dir=config.TMP_DIR)
    wav = pathlib.Path(work) / 'mic.wav'
    try:
        with wave.open(str(wav), 'wb') as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(rate)
            handle.writeframes(pcm)
        with _call_lock:
            try:
                request = {'wav': str(wav)}
                if hotwords:
                    request['hotwords'] = list(hotwords)
                proc.stdin.write(json.dumps(request, ensure_ascii=False) + '\n')
                proc.stdin.flush()
            except (BrokenPipeError, OSError):
                with _lock:
                    _kill_locked()
                warm()
                raise DictationError('warming', '语音转写进程退出了，正在重新准备') from None
            try:
                payload = _read_json(proc, timeout)
            except DictationError:
                # 超时或进程没了：杀掉重来，别把一条卡死的连接留给下一句
                with _lock:
                    _kill_locked()
                warm()
                raise
        if not payload.get('ok'):
            raise DictationError('failed', payload.get('error') or '语音转写失败')
        return str(payload.get('text') or '').strip()
    finally:
        shutil.rmtree(work, ignore_errors=True)

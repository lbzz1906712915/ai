"""手机麦克风短语音转写：PCM 进来，文字出去，识别全在电脑上跑。

为什么搬到电脑端（2026-12-02 用户定）：手机上跑 sherpa 只能挑两百兆的小模型，
英语和专有名词明显更差，还得单独再下一个标点模型；手机只负责录音和上传
（10 秒约 320KB），模型都放在电脑上。

为什么是 Qwen3-ASR-1.7B（2026-12-02 三模型同音频对比后定）：同一批中英混说、
纯英文、专名句子，它 0.7 秒一句（whisper 3.2 秒），标点完整，`Redis`、`timeout`、
`Docker` 这类词更稳；静音与纯噪声返回空，不像 whisper 会编一句 "Thank you." —
语音输入最怕的就是把噪声当话发出去。Fun-ASR-Nano 同场会截断、专名更差，淘汰。

为什么用常驻子进程：一次 `uv run` 起解释器再读 1GB 权重得好几秒，一句十秒的话
不能每句都先等加载。第一次用到时拉起，之后每句只发一个 WAV 路径。

热词（2026-12-02 用户定）折进 system prompt 做偏置，同时把这段固定前缀的 KV
缓存下来——每句只 prefill 音频段，一百条热词和零条一样快。见 [_RUNNER]。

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

# 4bit 约 1GB（8bit 1.8GB）；8GB 内存的机器与其它常驻服务同住没问题。
MODEL = 'mlx-community/Qwen3-ASR-1.7B-4bit'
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
# 为什么自己接手解码循环（2026-12-02 用户定）：热词是折进 system prompt 的，
# 而库每次调用都会把整段 prompt 重新 prefill 一遍——热词越多越慢（30 条 +0.2 秒，
# 100 条 +0.7 秒），可这段每句一字不差。这里把它算一次存进 KV 缓存，之后每句
# 只 prefill 音频段，100 条与 0 条同速。采样循环仍是库自己的 `generate_step`，
# 与原来逐字一致；换词后首句重建缓存（约 0.5 秒），之后一直复用。
_RUNNER = r'''
import contextlib
import json
import os
import pathlib
import sys

# 权重已经在本地缓存里就按离线起：hf-mirror 的元数据校验一次要七十多秒
# （2026-12-02 实测 77.5s ↔ 离线 2.5s），而这 77 秒正好落在「松手到出字」之间，
# 表现出来就是一直转写、不出字。缓存没了才联网下（第一次用仍会慢）。
_model = sys.argv[1]
_snap = (pathlib.Path(os.environ.get('HF_HOME') or pathlib.Path.home() / '.cache' / 'huggingface')
         / 'hub' / ('models--' + _model.replace('/', '--')) / 'snapshots')
if _snap.is_dir() and any(_snap.iterdir()):
    os.environ.setdefault('HF_HUB_OFFLINE', '1')

import mlx.core as mx
import numpy as np
from mlx_audio.lm.generate import generate_step
from mlx_audio.stt.utils import load_model, merge_hotwords

model_id = sys.argv[1]
with contextlib.redirect_stdout(sys.stderr):
    model = load_model(model_id)
# `load_model` 给的是个纯转发壳（`Model`），它的 `__call__` 是 `*args, **kwargs`；
# `generate_step` 靠签名判断「能不能直接喂 embedding」，所以要把里面那层交出去。
asr = model._model
# 就绪握手：父进程靠这一行决定「模型准备好了」，少了它每句都会等到超时
print(json.dumps({'ready': True}), flush=True)

tokenizer = model._tokenizer
PAD_ID = int(model.config.audio_token_id)
EOS_IDS = model._eos_token_ids()

# 前缀缓存：键是 system prompt 原文（热词变了才重建），值是填好的 KV 与它的长度
_prefix = {'key': None, 'cache': None, 'length': 0}


def _split_prompt(num_audio_tokens, system_prompt):
    """按库自己的拼法出完整 prompt，再以第一个 audio_pad 为界切成「前缀 / 音频段」。

    用切出来的 id 而不是自己拼字符串：分词边界（BPE 合并、特殊 token）才不会错位。
    """
    full = model._build_prompt(num_audio_tokens, None, system_prompt)
    ids = full[0] if full.ndim > 1 else full
    hits = np.array(ids == PAD_ID).nonzero()[0]
    return full, (int(hits[0]) if len(hits) else 0)


def _prefix_cache(system_prompt, cut, full):
    """取（或重建）前缀缓存，返回 (cache, 前缀长度)。"""
    reuse = (_prefix['cache'] is not None
             and _prefix['key'] == system_prompt
             and _prefix['length'] == cut)
    if reuse:
        return _prefix['cache'], _prefix['length']
    cache = model.make_cache()
    ids = full[0][:cut]
    if len(ids):
        model(ids[None], cache=cache)
        mx.eval([layer.state for layer in cache])
    _prefix.update(key=system_prompt, cache=cache, length=int(len(ids)))
    return cache, int(len(ids))


def prewarm(hotwords):
    """热词改完立刻把前缀算好（2026-12-02 用户定）：不然重建的 1 秒要用户第一句来等。

    这里拼的是纯文本前缀，没有音频 token 可切，所以单独走一遍；长度对不上时
    [_prefix_cache] 会自己重建，不会因为两处拼法不同而算错。
    """
    system_prompt = merge_hotwords(None, hotwords) or ''
    text = (f"<|im_start|>system\n{system_prompt}<|im_end|>\n"
            f"<|im_start|>user\n<|audio_start|>")
    ids = tokenizer.encode(text)
    cache = model.make_cache()
    model(mx.array([ids]), cache=cache)
    mx.eval([layer.state for layer in cache])
    _prefix.update(key=system_prompt, cache=cache, length=int(len(ids)))


def transcribe(wav, hotwords):
    system_prompt = merge_hotwords(None, hotwords) or ''
    input_features, feature_attention_mask, num_audio_tokens = model._preprocess_audio(wav)
    full, cut = _split_prompt(num_audio_tokens, system_prompt)
    if not cut:
        # 静音等边角（没有音频 token 可切）：走库的原路，别在这里耍聪明
        result = model.generate(wav, hotwords=hotwords)
        return str(getattr(result, 'text', result) or '').strip()

    cache, prefix_len = _prefix_cache(system_prompt, cut, full)
    audio_features = model.get_audio_features(input_features, feature_attention_mask)
    tail_ids = full[0][cut:]
    embeddings = model._build_inputs_embeds(tail_ids[None], audio_features)[0]
    mx.eval(embeddings)

    tokens = []
    try:
        for token, _ in generate_step(
            prompt=tail_ids,
            input_embeddings=embeddings,
            model=asr,
            prompt_cache=cache,
            # 一分钟语音也就三百来个 token：8192 只会让模型跑飞时白烧满整条超时预算
            max_tokens=512,
        ):
            if int(token) in EOS_IDS:
                break
            tokens.append(int(token))
    finally:
        # 回到前缀末尾：下一句从同一位置接着算，缓存只留热词那段
        for layer in cache:
            layer.trim(max(0, layer.offset - prefix_len))
    raw = tokenizer.decode(tokens, skip_special_tokens=True)
    # 模型会先吐 `language Chinese<asr_text>`，库的 generate 也是这么剥的
    _, text = model.extract_language(raw)
    return text.strip()


for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    try:
        request = json.loads(line)
        if request.get('prewarm'):
            # 热词刚改完：只重建前缀，不出文字
            with contextlib.redirect_stdout(sys.stderr):
                prewarm(request.get('hotwords') or None)
            print(json.dumps({'ok': True}), flush=True)
            continue
        # 模型自己读路径；库会往 stdout 打进度，协议行只占 stdout，其余借给 stderr
        with contextlib.redirect_stdout(sys.stderr):
            text = transcribe(request['wav'], request.get('hotwords') or None)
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
    argv = [config.UV_BIN, 'run', '--no-project', '--quiet',
            '--with', 'mlx-audio', '--python', config.ASR_PYTHON,
            str(runner), MODEL]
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
        return {'ready': _ready, 'starting': _starting, 'error': _error}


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

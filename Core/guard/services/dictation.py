"""手机麦克风短语音转写：PCM 进来，文字出去，识别全在电脑上跑。

为什么搬到电脑端（2026-12-02 用户定）：手机上跑 sherpa 只能挑两百兆的小模型，
英语和专有名词明显更差，还得单独再下一个标点模型；手机只负责录音和上传
（10 秒约 320KB），模型都放在电脑上。

为什么只留 Qwen3-ASR-1.7B（2026-12-10 用户定）：同批 51 句实测靠热词 token 偏置
做到 CER 0.00%，比更大权重更管用；Fun-ASR 档已删，设置页不再给选择，识别固定
走这一份权重。采样循环自己接管，热词改完只需重建一次处理器。见 [_RUNNER]。

为什么先过一道能量关：底噪会被模型顺着热词编成「嗯，对，方寸呢…」并一路重复到
token 上限（实测 24 秒）。语音段的有声时长实测 240ms 起，各类噪声恒为 0，
所以先判有声时长再进模型，噪声那一句直接返回空。

为什么用常驻子进程：一次 `uv run` 起解释器再读 1.3GB 权重得好几秒，一句十秒的话
不能每句都先等加载。第一次用到时拉起，之后每句只发一个 WAV 路径。

对外只有三个函数：[warm]、[status]、[transcribe]。接口见 `guard/api/asr.py`。
"""
import json
import os
import pathlib
import select
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import wave

from .. import config

# 一档（2026-12-10 用户定）：只留 Qwen3-ASR 1.7B；Fun-ASR 已删，设置页不再选引擎。
ENGINE = {'label': 'Qwen3-ASR', 'model': 'mlx-community/Qwen3-ASR-1.7B-8bit',
          'size': '1.7B', 'hint': '更大更稳，热词最听话'}
# 库在 PyPI 上是 mlx-audio-plus，但它没有 qwen3_asr 目录，Qwen3 只认主线 mlx-audio。
ASR_PACKAGE = 'mlx-audio==0.6.9'
SAMPLE_RATE = 16_000
MAX_SECONDS = 60
MAX_PCM_BYTES = MAX_SECONDS * SAMPLE_RATE * 2
# 热词表存在电脑上（`state/hotwords.json`，2026-12-02 用户定）：手机只负责编辑，
# 识别端自己读，省得每句都从手机带一份、也不会有两边不一致。
HOTWORDS_FILE = pathlib.Path(config.STATE_DIR) / 'hotwords.json'
# 上限 100 条（2026-12-02 用户定）：热词写进提示词并建 logits 偏置处理器，
# 换词后只重建处理器；简短的专名、术语才值得占位，别放常用词。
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
_model = sys.argv[1]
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


def _qwen3():
    """Qwen3-ASR（1.7B）：热词既折进 system_prompt，也给热词的 token 加 logits 偏置。

    为什么两样都要（2026-12-06 实测定）：system_prompt 只是软提示，压不住同音字——
    「会话」已经写在提示里，模型照样吐「绘画」（51 句合成语音，不加偏置 CER 0.59%，
    两处错全是会话→绘画）。偏置必须按整词编出来的 token 加，只加首字无效。

    三道闸门是 51 句全对（CER 0.00%）与防跑飞的来源，缺一则出已知反例：
    - 偏置 +8：+5/+6 仍有 1 句「绘画」，+8 才清零；再大（+9 起）会零散地冒出
      「方方型」「组件库库存」这类叠字。
    - 更长 token 优先：要给「方」加偏置时，先看「方形/方案/方向」这些以「方」
      开头的 token 是否本来就更高分，高就不加。否则「方形桌子」被压成「方型」。
    - 每个词只加一次（提示词里那次不算）：坏音频（合成语音坏掉的样本）上持续
      加偏置会一路复读「会话会话会话…」到 token 上限，实测 CER 直接冲出 800%。
    """
    import mlx.core as mx
    from mlx_audio.lm.sample_utils import make_sampler
    from mlx_audio.stt.utils import load_model

    with contextlib.redirect_stdout(sys.stderr):
        model = load_model(_model)
    tokenizer = model._tokenizer
    sampler = make_sampler(0.0)
    HOTWORD_BIAS = 8.0

    # 词表文本整份解一次（15 万条约 0.3 秒），取出「以热词 token 开头」的候选就扔，
    # 不留常驻副本（全存要几十 MB，这台 8G 机器没必要）。
    def _extensions(base_texts):
        ids = sorted({int(i) for i in tokenizer.get_vocab().values()})
        found = {i: [] for i in base_texts}
        for j, text in zip(ids, tokenizer.decode([[i] for i in ids])):
            if not text or len(text) > 6:
                continue
            for i, base in base_texts.items():
                if j != i and text.startswith(base):
                    found[i].append(j)
        return found

    def _processor(words):
        ids = sorted({int(i) for word in words for i in tokenizer.encode(word)})
        base_texts = {i: tokenizer.decode([i]) for i in ids}
        found = _extensions(base_texts)
        rows = []
        for i in ids:
            # 没有更长的候选时补自己：自己的分数不会高于自己，等价于不设这道关。
            rows.append(found[i] or [i])
        width = max(len(row) for row in rows)
        ext = mx.array([row + [row[-1]] * (width - len(row)) for row in rows],
                       dtype=mx.int32)
        want = mx.array(ids, dtype=mx.int32)
        # 第一次调用看到的就是整段提示词（提示词里本来就有热词），拿它当基线扣掉。
        baseline = {}

        def apply(tokens, logits):
            row = logits.reshape(-1, logits.shape[-1])[-1]
            hist = {}
            for token in tokens.tolist():
                token = int(token)
                hist[token] = hist.get(token, 0) + 1
            if not baseline:
                baseline.update({i: hist.get(i, 0) for i in ids})
            scores = mx.stack([mx.take(row, want), mx.max(mx.take(row, ext), axis=1)],
                              axis=1).tolist()
            allowed = [i for k, i in enumerate(ids)
                       if hist.get(i, 0) <= baseline[i] and not scores[k][1] > scores[k][0]]
            if allowed:
                logits[..., allowed] = logits[..., allowed] + HOTWORD_BIAS
            return logits

        return apply

    # 只留当前这份热词的处理器：换词后首句重建（词表已缓存，剩几十毫秒）。
    cached = {}

    def transcribe(wav, hotwords):
        prompt = None
        processors = None
        if hotwords:
            prompt = ('请结合上下文信息，更加准确地完成语音转写任务。'
                      '下面是常见专有名词的固定写法，发音相同也按这个写法：[%s]'
                      % ', '.join(hotwords))
            key = tuple(hotwords)
            processor = cached.get(key)
            if processor is None:
                processor = cached[key] = _processor(hotwords)
            processors = [processor]
        tokens = []
        with contextlib.redirect_stdout(sys.stderr):
            for token, _ in model.stream_generate(
                    str(wav), sampler=sampler, logits_processors=processors,
                    language='Chinese', system_prompt=prompt):
                tokens.append(int(token))
        _, text = model.extract_language(tokenizer.decode(tokens, skip_special_tokens=True))
        return text.strip()

    def prefix_for(hotwords):
        if hotwords:
            # 没有 KV 可建，但把处理器先建好：词表要解一遍 15 万条（约 0.5 秒），
            # 放在预热里做，用户改完热词再说话就不用等这一步。
            key = tuple(hotwords)
            if cached.get(key) is None:
                cached[key] = _processor(hotwords)
        return None

    return transcribe, prefix_for


transcribe, prefix_for = _qwen3()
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
    # 上一轮没收干净的 worker 先清掉：它们各自把模型留在内存里，
    # 几个一起跑会互相抢到全部超时（2026-12-09 用户报转写失败就是这么堆出来的）
    _reap_stray(runner)
    _log = open(pathlib.Path(config.STATE_DIR) / 'dictation-worker.log', 'ab', buffering=0)
    # PATH 由 child_env 统一补齐（ffmpeg 等自装工具要能被 mlx-audio 内部直接 exec）
    env = config.child_env({'HF_ENDPOINT': config.ASR_HF_ENDPOINT})
    argv = [config.UV_BIN, 'run', '--no-project', '--quiet',
            '--with', ASR_PACKAGE, '--python', config.ASR_PYTHON,
            str(runner), ENGINE['model']]
    return subprocess.Popen(
        argv,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=_log,
        text=True,
        bufsize=1,
        cwd=str(work),
        env=env,
        # 自成进程组：uv 只是外壳，模型跑在它的子进程里，收的时候要连子进程一起收
        start_new_session=True,
    )


def _reap_stray(runner):
    """按命令行收掉没被本进程记录的旧 worker（含 uv 外壳）。"""
    try:
        out = subprocess.run(['pgrep', '-f', str(runner)], capture_output=True,
                             text=True, timeout=5).stdout
    except Exception:  # noqa: BLE001 — 清残留失败不能挡着开新进程
        return
    for pid in out.split():
        if not pid.isdigit():
            continue
        try:
            os.kill(int(pid), signal.SIGKILL)
        except Exception:  # noqa: BLE001
            pass


def _kill_tree(proc):
    """连进程组一起收：只 kill uv 会把 python 留下，它一直占着模型。"""
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except Exception:  # noqa: BLE001
        try:
            proc.kill()
        except Exception:  # noqa: BLE001
            pass
    try:
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass


def _kill_locked():
    """收掉子进程与日志句柄。调用方持有 [_lock]。"""
    global _proc, _log, _ready
    proc, log = _proc, _log
    _proc = None
    _log = None
    _ready = False
    _ready_event.clear()
    if proc is not None:
        _kill_tree(proc)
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
        if _alive_locked() or _starting:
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


def _alive_locked():
    """子进程还活着才算真就绪。调用方持有 [_lock]。

    子进程自己退出时 _ready 不会被清，warm 会一直报 ready；按录音那一刻才发现没进程、
    提示「正在准备」。集中在读状态时校正一次，避免两处各写一遍。
    """
    global _ready
    if _ready and (_proc is None or _proc.poll() is not None):
        _ready = False
        _ready_event.clear()
    return _ready


def status():
    with _lock:
        return {'ready': _alive_locked(), 'starting': _starting, 'error': _error}


def _await_ready(timeout):
    """等模型就绪：第一次用只多等几秒，别让用户白说一句再重按。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with _lock:
            if _alive_locked():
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

    [hotwords] 不给就用电脑上存的这份（手机设置页维护）：识别前写进提示词并给
    热词 token 加偏置；换词后第一句重建处理器，之后每句直接用。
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
        ready = _alive_locked()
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

"""音色试听（语音合成）：守护 App 工具页的 Mac 侧算法模块。

合成引擎是本机 CLI（mlx_audio.tts.generate，模型已缓存离线可用），守护只做参数校验、
进程执行与产物落位：CLI 无稳定的输出目录约定，统一在临时工作目录里跑，产物按时间戳
挪到 ~/AI/.tmp/tts/（GUARD_TMP_DIR 可覆写根目录），不污染 AI/output。
音频回传走管理面 GET /api/v1/voice/audio（send_file 流式回传，与 /api/v1/apk 同一模式），
url 只给相对路径——App 按自己手上的守护基址（局域网/隧道）拼绝对地址，不赌本机 IP。
一把全局锁：同一时刻只跑一个合成，撞锁如实回 busy，绝不双跑抢 GPU。
"""
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import threading
import time
import wave

from . import config

CLI_BIN = os.environ.get('GUARD_TTS_BIN',
                         str(pathlib.Path.home() / '.local' / 'bin' / 'mlx_audio.tts.generate'))
MODEL = os.environ.get('GUARD_TTS_MODEL', 'mlx-community/Qwen3-TTS-12Hz-1.7B-CustomVoice-6bit')

# 可选音色：键=CLI 参数值（下拉选项），值=展示名（APP 直接渲染用）
VOICES = {
    'serena': '温柔女', 'vivian': '女', 'uncle_fu': '沉稳男',
    'ryan': '英男', 'aiden': '英男', 'ono_anna': '日女',
    'sohee': '韩女', 'eric': '川腔男', 'dylan': '京腔男',
}
DEFAULT_VOICE = 'serena'
DEFAULT_INSTRUCT = '语气轻松亲切，像给朋友讲重点，自然口语化'
DEFAULT_SPEED = 1.0
SPEED_MIN, SPEED_MAX = 0.5, 2.0
DEFAULT_LANG = 'zh'
LANGS = ('zh', 'en')
DEFAULT_TEXT = '八月一日，建军节，一九二七年南昌起义。'
TEXT_MAX = 2000
INSTRUCT_MAX = 200
TIMEOUT_S = 120  # 短句实测 10-30 秒，给足余量；HTTP 侧客户端读超时要大于这个数

# 产物文件名：tts-<日期>-<时刻>-<音色>[-序号].wav；GET 回读只认这个形状，杜绝路径穿越
AUDIO_NAME_RE = re.compile(r'^tts-\d{8}-\d{6}-[a-z_]+(-\d+)?\.wav$')

_LOCK = threading.Lock()


def out_dir():
    """合成产物目录（~/AI/.tmp/tts/）；测试用 GUARD_TMP_DIR 指到临时位置。"""
    return pathlib.Path(config.TMP_DIR) / 'tts'


def validate(body):
    """请求体 → 合成参数；不合法抛 ValueError（管理面映射成 400 bad-request）。

    下拉（voice/lang_code）按枚举拒绝，滑条（speed）按区间拒绝，输入框（text/instruct）
    限长；未给的字段一律落默认值，APP 侧不必先拼全参数。
    """
    if not isinstance(body, dict):
        raise ValueError('请求体要是一段 JSON：{"text": "要合成的文字", 可选 voice/instruct/speed/lang_code}')
    text = body.get('text')
    text = text.strip() if isinstance(text, str) else ''
    if not text:
        raise ValueError(f'text 必填且不能为空（默认测试文本可用：{DEFAULT_TEXT}）')
    if len(text) > TEXT_MAX:
        raise ValueError(f'text 最长 {TEXT_MAX} 字符，当前 {len(text)}')
    voice = body.get('voice', DEFAULT_VOICE)
    if not isinstance(voice, str) or voice not in VOICES:
        raise ValueError('voice 必须是：' + '、'.join(VOICES) + f'（默认 {DEFAULT_VOICE}）')
    instruct = body.get('instruct', DEFAULT_INSTRUCT)
    if not isinstance(instruct, str):
        raise ValueError('instruct 必须是字符串（语气指令文本）')
    instruct = instruct.strip()
    if len(instruct) > INSTRUCT_MAX:
        raise ValueError(f'instruct 最长 {INSTRUCT_MAX} 字符')
    speed = body.get('speed', DEFAULT_SPEED)
    try:
        speed = float(speed)
    except (TypeError, ValueError):
        raise ValueError(f'speed 必须是 {SPEED_MIN}-{SPEED_MAX} 之间的数（默认 {DEFAULT_SPEED}）')
    if not SPEED_MIN <= speed <= SPEED_MAX:
        raise ValueError(f'speed 超出范围：{SPEED_MIN}-{SPEED_MAX}')
    lang = body.get('lang_code', DEFAULT_LANG)
    if lang not in LANGS:
        raise ValueError('lang_code 必须是：' + '、'.join(LANGS) + f'（默认 {DEFAULT_LANG}）')
    return {'text': text, 'voice': voice, 'instruct': instruct,
            'speed': speed, 'lang_code': lang}


def _unique_target(voice):
    """按时间戳命名；同一秒内撞名（连点）追加序号，绝不覆盖旧产物。"""
    base = out_dir()
    stem = f"tts-{time.strftime('%Y%m%d-%H%M%S')}-{voice}"
    n = 0
    while True:
        name = f'{stem}.wav' if n == 0 else f'{stem}-{n}.wav'
        if not (base / name).exists():
            return base / name
        n += 1


def generate(params):
    """跑 CLI 合成一帧音频并落位；返回 {ok, name, seconds, size, url} 或 {ok:false, error}。"""
    if not os.access(CLI_BIN, os.X_OK):
        return {'ok': False, 'error': 'tts-unavailable',
                'message': f'合成引擎不存在：{CLI_BIN}'}
    if not _LOCK.acquire(blocking=False):
        return {'ok': False, 'error': 'busy', 'message': '已有一个合成在跑，请等它完成再试'}
    workdir = None
    try:
        workdir = tempfile.mkdtemp(prefix='tts-run-', dir=str(config.TMP_DIR))
        args = [CLI_BIN, '--model', MODEL, '--text', params['text'],
                '--voice', params['voice'], '--instruct', params['instruct'],
                '--speed', str(params['speed']), '--lang_code', params['lang_code']]
        proc = subprocess.run(args, cwd=workdir, capture_output=True,
                              timeout=TIMEOUT_S, input=b'')
        wavs = sorted(pathlib.Path(workdir).glob('audio_*.wav'))
        if proc.returncode != 0 or not wavs:
            tail = (proc.stderr or b'').decode('utf-8', errors='replace')[-400:]
            return {'ok': False, 'error': 'tts-failed',
                    'message': f'合成失败（exit={proc.returncode}）：{tail or "无输出文件"}'}
        dest = _unique_target(params['voice'])
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(wavs[0]), str(dest))
        return {'ok': True, 'name': dest.name, 'path': str(dest),
                'seconds': _wav_seconds(dest), 'size': dest.stat().st_size,
                'voice': params['voice'], 'speed': params['speed'],
                'lang_code': params['lang_code'],
                'url': f'/api/v1/voice/audio?name={dest.name}'}
    except subprocess.TimeoutExpired:
        return {'ok': False, 'error': 'tts-timeout',
                'message': f'合成超时（>{TIMEOUT_S} 秒），CLI 可能卡在模型加载'}
    except OSError as exc:
        return {'ok': False, 'error': 'tts-failed', 'message': str(exc)}
    finally:
        if workdir:
            shutil.rmtree(workdir, ignore_errors=True)
        _LOCK.release()


def _wav_seconds(path):
    """读 wav 头算时长；非 PCM 头读不出就回 null，不猜。"""
    try:
        with wave.open(str(path), 'rb') as w:
            return round(w.getnframes() / float(w.getframerate()), 1)
    except Exception:
        return None


def audio_path(name):
    """按文件名定位 tts 目录内的音频；名字形状不合法或文件不存在返回 None。"""
    if not isinstance(name, str) or not AUDIO_NAME_RE.match(name):
        return None
    p = out_dir() / name
    return p if p.is_file() else None

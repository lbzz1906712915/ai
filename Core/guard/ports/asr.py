"""本机音频转写：ffmpeg 转 16k 单声道 → mlx-whisper 出分段。

外部工具端口，和 `ports/http.py` 同级：命令怎么拼、超时多少、失败怎么归类只写这一处，
业务层只拿分段文本，不关心 ffmpeg / mlx 的参数。

为什么用 `uv run --with mlx-whisper` 而不是把依赖装进 Core/.venv：
- mlx-whisper 拖着 torch/mlx 共 1.1 GB，进主环境会让依赖锁与 Windows 打包一起变重；
- uv 解析出的环境缓存在 `~/.cache/uv`：首次约 25 秒，之后每次约 1 秒，不需要自己维护 venv 生命周期；
- 模型走 HuggingFace 缓存（默认 `mlx-community/whisper-large-v3-turbo`），本机已有则离线可用。

只支持 macOS + Apple Silicon：mlx 没有别的后端，其它平台按「本机工具不可用」报 `failed`。

`cwd` 一律由调用方给临时目录：守护进程树里的 ffmpeg 没有 ~/Documents 的 TCC 授权，
工作目录落在 Documents 下时会在 getcwd 等系统调用上被隐私层无限挂起。
"""
import json
import pathlib
import platform
import subprocess

from .. import config

MIN_WAV_BYTES = 10240
# 转写耗时 ∝ 音频时长：按 1.5 倍速与 large-v3-turbo 的实测，一小时视频约 8 分钟。
TRANSCRIBE_TIMEOUT = config.ASR_TIMEOUT
WAV_TIMEOUT = 600

# 实际执行转写的脚本：写进调用方的临时目录再交给 `uv run`，不依赖项目里的任何路径。
_RUNNER = '''import json, sys
import mlx_whisper
audio, model = sys.argv[1], sys.argv[2]
result = mlx_whisper.transcribe(audio, path_or_hf_repo=model, language='zh', verbose=False)
segments = [{'from': s['start'], 'to': s['end'], 'text': (s.get('text') or '').strip()}
            for s in result.get('segments') or []]
sys.stdout.write(json.dumps({'text': result.get('text') or '', 'segments': segments},
                            ensure_ascii=False))
'''


class AsrError(RuntimeError):
    """`kind` 只有两个值：`timeout`（上游超时，可重试）与 `failed`（本机工具失败，不可重试）。"""

    def __init__(self, kind, detail):
        super().__init__(f'{kind}: {detail}')
        self.kind = kind
        self.detail = detail


def _tail(raw):
    return (raw or b'').decode('utf-8', 'replace').strip()[-300:]


def _supported():
    return platform.system() == 'Darwin' and platform.machine() == 'arm64'


def to_wav(src, dst, speed, work, timeout=WAV_TIMEOUT):
    """转 16k 单声道并变速（`atempo`）。产物小于 10 KB 视为失败——空 wav 转写只会更绕。"""
    try:
        proc = subprocess.run([config.FFMPEG_BIN, '-y', '-loglevel', 'error', '-i', str(src),
                               '-ac', '1', '-ar', '16000',
                               '-filter:a', f'atempo={speed}', str(dst)],
                              capture_output=True, cwd=str(work), timeout=timeout)
    except subprocess.TimeoutExpired:
        raise AsrError('timeout', f'音频转码超时（{timeout}s 上限）') from None
    if proc.returncode:
        raise AsrError('failed', f'音频转码失败: {_tail(proc.stderr)}')
    target = pathlib.Path(dst)
    if not target.exists() or target.stat().st_size < MIN_WAV_BYTES:
        raise AsrError('failed', '音频转码失败: 产物为空')
    return target


def transcribe(wav, work, timeout=TRANSCRIBE_TIMEOUT):
    """wav → [{from, to, text}]（wav 时间轴，调用方自己按倍速还原真实时间）。"""
    if not _supported():
        raise AsrError('failed', '本机语音转写仅支持 macOS + Apple Silicon（mlx-whisper）')
    runner = pathlib.Path(work) / 'asr_runner.py'
    runner.write_text(_RUNNER, encoding='utf-8')
    env = config.child_env({'HF_ENDPOINT': config.ASR_HF_ENDPOINT})
    argv = [config.UV_BIN, 'run', '--no-project', '--quiet',
            '--with', 'mlx-whisper', '--python', config.ASR_PYTHON,
            str(runner), str(wav), config.ASR_MODEL]
    try:
        proc = subprocess.run(argv, capture_output=True, timeout=timeout,
                              cwd=str(work), env=env)
    except subprocess.TimeoutExpired:
        raise AsrError('timeout', f'语音转写超时（{timeout}s 上限）') from None
    if proc.returncode:
        raise AsrError('failed', f'语音转写失败: {_tail(proc.stderr) or "无输出"}')
    payload = None
    for line in reversed((proc.stdout or b'').decode('utf-8', 'replace').splitlines()):
        line = line.strip()
        if line.startswith('{'):
            try:
                payload = json.loads(line)
            except ValueError:
                continue
            break
    if not isinstance(payload, dict):
        raise AsrError('failed', f'语音转写失败: 输出不是 JSON（{_tail(proc.stdout)}）')
    segments = []
    for item in payload.get('segments') or []:
        if not isinstance(item, dict):
            continue
        text = str(item.get('text') or '')
        if not text:
            continue
        try:
            start = float(item.get('from') or 0)
            end = float(item.get('to') or 0)
        except (TypeError, ValueError):
            continue
        segments.append({'from': round(start, 3), 'to': round(end, 3), 'text': text})
    if not segments:
        raise AsrError('failed', '语音转写完成但没有识别出语音内容')
    return segments

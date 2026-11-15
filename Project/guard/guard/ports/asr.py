"""本机音频转写：ffmpeg 转 16k 单声道 wav，whisper.cpp 出 srt。

这是外部工具端口，和 `ports/http.py` 同级：命令怎么拼、超时多少、失败怎么归类只写这一处。
业务层只拿 srt 文本，不关心 ffmpeg 参数。

`cwd` 一律由调用方给临时目录：守护进程树里的 ffmpeg/whisper-cli 没有 ~/Documents 的
TCC 授权，工作目录落在 Documents 下时会在 getcwd 等系统调用上被隐私层无限挂起
（直跑终端有授权，看不到这个现象）。
"""
import os
import pathlib
import subprocess

AI_ROOT = os.environ.get('AI_ROOT') or str(pathlib.Path(__file__).resolve().parents[2])

FFMPEG = os.environ.get('GUARD_FFMPEG_BIN', '/opt/homebrew/bin/ffmpeg')
WHISPER = os.environ.get('GUARD_WHISPER_BIN', '/opt/homebrew/bin/whisper-cli')
# 模型文件在守护状态区（与 config.STATE_DIR 同源）；旧 ~/.guard/models 已不存在。
MODEL = os.environ.get('GUARD_WHISPER_MODEL',
                       str(pathlib.Path(AI_ROOT) / 'state' / 'models' / 'ggml-small.bin'))

# 转写耗时 ∝ 音频时长：13 分钟的超时对应"一小时视频按 1.5 倍速"的量级。
WHISPER_TIMEOUT = 780
MIN_WAV_BYTES = 10240


class AsrError(RuntimeError):
    """`kind` 只有两个值：`timeout`（上游超时，可重试）与 `failed`（本机工具失败，不可重试）。"""

    def __init__(self, kind, detail):
        super().__init__(f'{kind}: {detail}')
        self.kind = kind
        self.detail = detail


def _tail(raw):
    return (raw or b'').decode('utf-8', 'replace')[-200:]


def to_wav(src, dst, speed, work, timeout=600):
    """转 16k 单声道并变速（`atempo`）。产物小于 10 KB 视为失败——空 wav 转写只会更绕。"""
    try:
        proc = subprocess.run([FFMPEG, '-y', '-loglevel', 'error', '-i', str(src),
                               '-ac', '1', '-ar', '16000',
                               '-filter:a', f'atempo={speed}', str(dst)],
                              capture_output=True, cwd=str(work), timeout=timeout)
    except subprocess.TimeoutExpired:
        raise AsrError('timeout', f'音频转码超时（{timeout}s 上限）')
    if proc.returncode:
        raise AsrError('failed', f'音频转码失败: {_tail(proc.stderr)}')
    target = pathlib.Path(dst)
    if not target.exists() or target.stat().st_size < MIN_WAV_BYTES:
        raise AsrError('failed', '音频转码失败: 产物为空')
    return target


def transcribe(wav, prefix, work, timeout=WHISPER_TIMEOUT):
    """whisper.cpp 出 srt，返回文本；没出文件或退出码非零都算失败。"""
    try:
        proc = subprocess.run([WHISPER, '-m', MODEL, '-l', 'zh', '-np',
                               '-osrt', '-of', str(prefix), str(wav)],
                              capture_output=True, timeout=timeout, cwd=str(work))
    except subprocess.TimeoutExpired:
        raise AsrError('timeout', f'语音转写超时（whisper {timeout}s 上限）')
    srt = pathlib.Path(str(prefix) + '.srt')
    if proc.returncode or not srt.exists():
        raise AsrError('failed', f'语音转写失败: {_tail(proc.stderr) or "无输出文件"}')
    return srt.read_text(encoding='utf-8', errors='replace')

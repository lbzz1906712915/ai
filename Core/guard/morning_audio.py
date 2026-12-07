"""时政早听：用本机扬声器播放晨读音频。

2026-12-07 用户定：不再用局域网（DLNA）推小爱音箱。那条链路只能证明 SOAP 动作送达，
这台音箱对每个动作都回 200、却可能一声不出，结果照样报「已推送」——当天早上就是
这样"成功"了一场没声音的播报。改回本机 afplay：出声与否由本机扬声器自己保证
（轮次提醒音走的是同一条路，launchd 会话里能放），放完进程自己退出。
"""
import os

from . import config, log, platform as host


def stop_playback():
    """停止播放：杀掉本机 afplay。幂等，没在播也回 ok。"""
    killed = host.stop_audio()
    return {'ok': True,
            'result': '已终止本机播放进程' if killed else '当前没有在播放'}


def play_once(logger=None):
    """播一次早听；后台放、放完自己结束，不占调度线程。"""
    logger = logger or log.get_logger()
    audio = config.MORNING_AUDIO_FILE
    if not os.path.exists(audio):
        return {'ok': False, 'result': f'音频文件不存在：{audio}'}
    try:
        host.play_audio(audio)
    except (OSError, host.Unsupported) as exc:
        logger.warning(f'早听：本机扬声器没起来：{exc}')
        return {'ok': False, 'result': f'本机扬声器播放失败：{exc}'}
    return {'ok': True, 'result': '已用本机扬声器播放（放完自动结束）'}
